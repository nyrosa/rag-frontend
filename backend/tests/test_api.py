from __future__ import annotations

import asyncio
from collections.abc import Iterator

import httpx
import pytest

from app.main import create_app
from app.settings import Settings


class FakeModelClient:
    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0] for _ in texts]

    async def answer(self, question, contexts, history) -> str:
        assert contexts
        return f"Found in the uploaded notes: {contexts[0]['content']}"


class APIClient:
    """Small synchronous wrapper around HTTPX's in-process ASGI transport."""

    def __init__(self, app) -> None:
        self.app = app

    def request(self, method: str, path: str, **kwargs) -> httpx.Response:
        async def send() -> httpx.Response:
            transport = httpx.ASGITransport(app=self.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                return await client.request(method, path, **kwargs)

        return asyncio.run(send())

    def get(self, path: str, **kwargs) -> httpx.Response:
        return self.request("GET", path, **kwargs)

    def post(self, path: str, **kwargs) -> httpx.Response:
        return self.request("POST", path, **kwargs)

    def delete(self, path: str, **kwargs) -> httpx.Response:
        return self.request("DELETE", path, **kwargs)


@pytest.fixture
def client(tmp_path) -> Iterator[APIClient]:
    settings = Settings(
        database_path=str(tmp_path / "test.sqlite3"),
        model_api_base_url="http://model.invalid/v1",
        model_api_key="",
        chat_model="test-chat",
        embedding_model="test-embedding",
        max_upload_bytes=4096,
        chunk_size=10,
        chunk_overlap=2,
        retrieval_top_k=2,
        model_timeout_seconds=1,
        cors_origins=("http://localhost:3000",),
    )
    app = create_app(settings=settings, model_client=FakeModelClient())
    async def run_lifespan() -> None:
        async with app.router.lifespan_context(app):
            pass

    asyncio.run(run_lifespan())
    yield APIClient(app)


def make_pdf(text: str = "The project deadline is Friday. The review meeting starts at noon.") -> bytes:
    content = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET\n".encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 4 0 R >> >> "
        b"/MediaBox [0 0 612 792] /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(content)} >>\nstream\n".encode("ascii") + content + b"endstream",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for object_id, body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{object_id} 0 obj\n".encode("ascii") + body + b"\nendobj\n")
    xref_offset = len(pdf)
    pdf.extend(b"xref\n0 6\n0000000000 65535 f \n")
    for offset in offsets:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode("ascii")
    )
    return bytes(pdf)


def upload_valid_pdf(client: APIClient, filename: str = "notes.pdf") -> dict:
    response = client.post(
        "/api/documents",
        files={"file": (filename, make_pdf(), "application/pdf")},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_health_and_empty_document_list(client: APIClient) -> None:
    health = client.get("/health")

    assert health.status_code == 200
    assert health.json() == {
        "status": "ok",
        "database": "ok",
        "model_provider_configured": True,
    }
    assert client.get("/api/documents").json() == []


def test_upload_duplicate_list_and_delete(client: APIClient) -> None:
    document = upload_valid_pdf(client)
    assert document["filename"] == "notes.pdf"
    assert document["page_count"] == 1
    assert document["chunk_count"] >= 1
    assert client.get("/api/documents").json()[0]["id"] == document["id"]

    duplicate = client.post(
        "/api/documents",
        files={"file": ("renamed.pdf", make_pdf(), "application/pdf")},
    )
    assert duplicate.status_code == 409

    deleted = client.delete(f"/api/documents/{document['id']}")
    assert deleted.status_code == 204
    assert client.get("/api/documents").json() == []
    assert client.delete(f"/api/documents/{document['id']}").status_code == 404


@pytest.mark.parametrize(
    ("filename", "content", "content_type", "expected_status"),
    [
        ("notes.txt", b"some text", "text/plain", 415),
        ("empty.pdf", b"", "application/pdf", 400),
        ("broken.pdf", b"not a PDF", "application/pdf", 422),
        ("malformed.pdf", b"%PDF-1.4 not a valid PDF structure", "application/pdf", 422),
        ("large.pdf", b"%PDF-" + b"x" * 5000, "application/pdf", 413),
    ],
)
def test_upload_validation(
    client: APIClient,
    filename: str,
    content: bytes,
    content_type: str,
    expected_status: int,
) -> None:
    response = client.post(
        "/api/documents", files={"file": (filename, content, content_type)}
    )

    assert response.status_code == expected_status
    assert "detail" in response.json()


def test_upload_requires_file(client: APIClient) -> None:
    response = client.post("/api/documents")

    assert response.status_code == 422


def test_chat_persists_messages_and_sources(client: APIClient) -> None:
    upload_valid_pdf(client)
    response = client.post("/api/chat", json={"message": "When is the deadline?"})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["conversation_id"]
    assert "Friday" in body["answer"]
    assert body["sources"][0]["filename"] == "notes.pdf"
    assert body["sources"][0]["page_number"] == 1

    history = client.get(f"/api/conversations/{body['conversation_id']}/messages")
    assert history.status_code == 200
    assert [message["role"] for message in history.json()] == ["user", "assistant"]
    assert history.json()[1]["sources"][0]["filename"] == "notes.pdf"

    follow_up = client.post(
        "/api/chat",
        json={"message": "And when is the review?", "conversation_id": body["conversation_id"]},
    )
    assert follow_up.status_code == 200
    assert len(client.get(f"/api/conversations/{body['conversation_id']}/messages").json()) == 4
    conversations = client.get("/api/conversations").json()
    assert conversations[0]["id"] == body["conversation_id"]
    assert conversations[0]["message_count"] == 4
    assert client.delete(f"/api/conversations/{body['conversation_id']}").status_code == 204
    assert client.get(f"/api/conversations/{body['conversation_id']}/messages").status_code == 404


def test_chat_validates_empty_input_and_conversation_ids(client: APIClient) -> None:
    assert client.post("/api/chat", json={"message": "   "}).status_code == 422
    assert client.post("/api/chat", json={"message": "hello", "conversation_id": "bad-id"}).status_code == 422


def test_chat_requires_documents_and_rejects_unknown_conversation(client: APIClient) -> None:
    no_documents = client.post("/api/chat", json={"message": "Question"})
    assert no_documents.status_code == 409

    upload_valid_pdf(client)
    missing_conversation = client.post(
        "/api/chat",
        json={"message": "Question", "conversation_id": "00000000-0000-4000-8000-000000000000"},
    )
    assert missing_conversation.status_code == 404
