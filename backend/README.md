# Mosaic RAG API

FastAPI backend for PDF ingestion and document-grounded chat. It stores document metadata, extracted chunks, embeddings, and conversations in SQLite. Embeddings and answers use a configurable OpenAI-compatible API; no provider key is included in this project.

## Run locally

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements-dev.txt
cp .env.example .env
# Set MODEL_API_BASE_URL, CHAT_MODEL, EMBEDDING_MODEL, and MODEL_API_KEY as needed.
uvicorn app.main:app --reload --port 8000
```

The API docs are at `http://localhost:8000/docs`. The app starts without model credentials so `/health` and document listing remain available. Upload and chat return `503` until the embedding and chat models are configured. A local OpenAI-compatible provider may omit the API key if it does not require one.

## API routes

- `GET /health` — API, database, and model-configuration status.
- `GET /api/documents` — list uploaded document metadata.
- `POST /api/documents` — multipart upload using the `file` field; accepts PDFs up to `MAX_UPLOAD_MB`.
- `DELETE /api/documents/{document_id}` — remove a document and its chunks.
- `POST /api/chat` — JSON `{ "message": "...", "conversation_id": "optional UUID" }`; returns an answer, conversation ID, and ranked source pages.
- `GET /api/conversations` — list saved conversations.
- `DELETE /api/conversations/{conversation_id}` — delete a conversation and its messages.
- `GET /api/conversations/{conversation_id}/messages` — retrieve saved messages and assistant citations.

The upload path checks the extension, content type, size, PDF signature, parseability, encryption, and extractable text. It chunks extracted text with page metadata, requests embeddings, and stores the vectors. Chat embeds the question, ranks chunks by cosine similarity, sends the top passages and recent conversation history to the chat model, and saves the exchange.

## Tests

```bash
python -m pytest
```

API tests use a temporary SQLite database and a fake model client. They do not call a model provider or change user data.

## Notes

- SQLite is intended for local development. Use a persistent disk for deployments, or replace the repository adapter for a managed relational/vector database.
- Configure CORS with the exact frontend origins in `CORS_ORIGINS`.
- Authentication, rate limiting, OCR for scanned PDFs, and background processing are not included yet. Do not expose this API publicly until access controls are added.
- The frontend currently uses its browser-only preview behavior; it is not yet connected to this API.
