from __future__ import annotations

import hashlib
import io
import json
import sqlite3
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, File, HTTPException, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from pypdf import PdfReader

from app.database import Database
from app.rag import OpenAICompatibleModelClient, cosine_similarity, split_into_chunks
from app.schemas import ChatRequest, ChatResponse, Source
from app.settings import Settings, get_settings


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def extract_pdf_pages(data: bytes) -> list[str]:
    try:
        reader = PdfReader(io.BytesIO(data), strict=True)
        if reader.is_encrypted:
            raise HTTPException(status_code=422, detail="Password-protected PDFs are not supported.")
        pages = [(page.extract_text() or "").replace("\x00", " ").strip() for page in reader.pages]
    except HTTPException:
        raise
    except Exception as error:
        raise HTTPException(status_code=422, detail="The PDF could not be parsed.") from error
    if not pages or not any(pages):
        raise HTTPException(status_code=422, detail="No extractable text was found in this PDF.")
    return pages


def make_page_chunks(pages: list[str], size: int, overlap: int) -> list[dict[str, Any]]:
    chunks: list[dict[str, Any]] = []
    for page_number, page_text in enumerate(pages, start=1):
        chunks.extend(
            {"page_number": page_number, "content": chunk}
            for chunk in split_into_chunks(page_text, size, overlap)
        )
    return chunks


def create_app(
    settings: Settings | None = None,
    model_client: Any | None = None,
) -> FastAPI:
    app_settings = settings or get_settings()
    database = Database(app_settings.database_path)
    model = model_client or OpenAICompatibleModelClient(app_settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        database.initialize()
        yield

    app = FastAPI(
        title="Mosaic RAG API",
        version="0.1.0",
        description="PDF ingestion and document-grounded chat for the Mosaic frontend.",
        lifespan=lifespan,
    )
    app.state.settings = app_settings
    app.state.database = database
    app.state.model = model

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(app_settings.cors_origins),
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization"],
    )

    @app.get("/health")
    def health() -> dict[str, Any]:
        try:
            with database.read() as connection:
                connection.execute("SELECT 1")
        except sqlite3.Error as error:
            raise HTTPException(status_code=503, detail="Database is unavailable.") from error
        return {
            "status": "ok",
            "database": "ok",
            "model_provider_configured": app_settings.model_configured,
        }

    @app.get("/api/documents")
    def list_documents() -> list[dict[str, Any]]:
        return database.list_documents()

    @app.post("/api/documents", status_code=status.HTTP_201_CREATED)
    async def upload_document(file: UploadFile = File(...)) -> dict[str, Any]:
        filename = (file.filename or "").replace("\\", "/").split("/")[-1].strip()
        if not filename.lower().endswith(".pdf"):
            raise HTTPException(status_code=415, detail="Only PDF files are supported.")
        if file.content_type not in {"application/pdf", "application/octet-stream"}:
            raise HTTPException(status_code=415, detail="The uploaded file must have a PDF content type.")

        data = await file.read(app_settings.max_upload_bytes + 1)
        await file.close()
        if not data:
            raise HTTPException(status_code=400, detail="The uploaded file is empty.")
        if len(data) > app_settings.max_upload_bytes:
            raise HTTPException(status_code=413, detail="The PDF exceeds the configured upload limit.")
        if not data.startswith(b"%PDF-"):
            raise HTTPException(status_code=422, detail="The file does not have a valid PDF header.")

        checksum = hashlib.sha256(data).hexdigest()
        with database.read() as connection:
            existing = connection.execute(
                "SELECT id FROM documents WHERE checksum = ?", (checksum,)
            ).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail="This PDF has already been uploaded.")

        pages = extract_pdf_pages(data)
        chunks = make_page_chunks(pages, app_settings.chunk_size, app_settings.chunk_overlap)
        embeddings = await model.embed([chunk["content"] for chunk in chunks])
        if len(embeddings) != len(chunks):
            raise HTTPException(status_code=502, detail="The embedding provider returned the wrong number of vectors.")

        document_id = str(uuid.uuid4())
        created_at = utc_now()
        try:
            with database.transaction() as connection:
                dimension_row = connection.execute("SELECT embedding FROM chunks LIMIT 1").fetchone()
                if dimension_row:
                    stored_vector = json.loads(dimension_row["embedding"])
                    if len(stored_vector) != len(embeddings[0]):
                        raise HTTPException(
                            status_code=409,
                            detail="The embedding model dimensions differ from those already stored.",
                        )
                connection.execute(
                    "INSERT INTO documents (id, filename, checksum, page_count, chunk_count, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (document_id, filename, checksum, len(pages), len(chunks), created_at),
                )
                connection.executemany(
                    "INSERT INTO chunks (id, document_id, page_number, content, embedding) "
                    "VALUES (?, ?, ?, ?, ?)",
                    [
                        (
                            str(uuid.uuid4()),
                            document_id,
                            chunk["page_number"],
                            chunk["content"],
                            json.dumps(embedding),
                        )
                        for chunk, embedding in zip(chunks, embeddings)
                    ],
                )
        except sqlite3.IntegrityError as error:
            raise HTTPException(status_code=409, detail="This PDF has already been uploaded.") from error

        return {
            "id": document_id,
            "filename": filename,
            "page_count": len(pages),
            "chunk_count": len(chunks),
            "created_at": created_at,
        }

    @app.delete("/api/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_document(document_id: str) -> None:
        try:
            document_id = str(uuid.UUID(document_id))
        except ValueError as error:
            raise HTTPException(status_code=422, detail="Invalid document ID.") from error
        if not database.delete_document(document_id):
            raise HTTPException(status_code=404, detail="Document not found.")

    @app.post("/api/chat", response_model=ChatResponse)
    async def chat(request: ChatRequest) -> ChatResponse:
        question = request.message.strip()
        if not question:
            raise HTTPException(status_code=422, detail="Message must not be blank.")
        if request.conversation_id:
            try:
                conversation_id = str(uuid.UUID(request.conversation_id))
            except ValueError as error:
                raise HTTPException(status_code=422, detail="Invalid conversation ID.") from error
            if not database.conversation_exists(conversation_id):
                raise HTTPException(status_code=404, detail="Conversation not found.")
            history = database.get_history(conversation_id)
        else:
            conversation_id = str(uuid.uuid4())
            history = []

        chunks = database.get_chunks()
        if not chunks:
            raise HTTPException(status_code=409, detail="Upload a PDF before asking a question.")

        query_embedding = (await model.embed([question]))[0]
        ranked: list[tuple[float, dict[str, Any]]] = []
        try:
            for chunk in chunks:
                score = cosine_similarity(query_embedding, chunk["embedding"])
                ranked.append((score, chunk))
        except ValueError as error:
            raise HTTPException(
                status_code=503,
                detail="Stored embeddings are incompatible with the configured embedding model.",
            ) from error
        ranked.sort(key=lambda item: item[0], reverse=True)
        selected = [
            {**chunk, "score": score}
            for score, chunk in ranked[: app_settings.retrieval_top_k]
            if score > 0
        ]
        if not selected:
            raise HTTPException(status_code=404, detail="No relevant document passages were found.")

        answer = await model.answer(question, selected, history)
        now = utc_now()
        sources = [
            Source(
                document_id=chunk["document_id"],
                filename=chunk["filename"],
                page_number=chunk["page_number"],
                score=round(chunk["score"], 6),
            )
            for chunk in selected
        ]
        sources_json = json.dumps([source.model_dump() for source in sources])
        with database.transaction() as connection:
            if not request.conversation_id:
                connection.execute(
                    "INSERT INTO conversations (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
                    (conversation_id, question[:80], now, now),
                )
            connection.executemany(
                "INSERT INTO messages (id, conversation_id, role, content, created_at, sources_json) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (str(uuid.uuid4()), conversation_id, "user", question, now, "[]"),
                    (str(uuid.uuid4()), conversation_id, "assistant", answer, now, sources_json),
                ],
            )
            connection.execute(
                "UPDATE conversations SET updated_at = ? WHERE id = ?", (now, conversation_id)
            )

        return ChatResponse(conversation_id=conversation_id, answer=answer, sources=sources)

    @app.get("/api/conversations")
    def list_conversations() -> list[dict[str, Any]]:
        return database.list_conversations()

    @app.delete("/api/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_conversation(conversation_id: str) -> None:
        try:
            conversation_id = str(uuid.UUID(conversation_id))
        except ValueError as error:
            raise HTTPException(status_code=422, detail="Invalid conversation ID.") from error
        if not database.delete_conversation(conversation_id):
            raise HTTPException(status_code=404, detail="Conversation not found.")

    @app.get("/api/conversations/{conversation_id}/messages")
    def get_conversation_messages(conversation_id: str) -> list[dict[str, Any]]:
        try:
            conversation_id = str(uuid.UUID(conversation_id))
        except ValueError as error:
            raise HTTPException(status_code=422, detail="Invalid conversation ID.") from error
        if not database.conversation_exists(conversation_id):
            raise HTTPException(status_code=404, detail="Conversation not found.")
        return database.get_messages(conversation_id)

    return app


app = create_app()
