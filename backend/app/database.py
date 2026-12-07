from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


class Database:
    def __init__(self, path: str) -> None:
        self.path = path

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        connection = self.connect()
        try:
            yield connection
        finally:
            connection.close()

    def initialize(self) -> None:
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self.read() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS documents (
                    id TEXT PRIMARY KEY,
                    filename TEXT NOT NULL,
                    checksum TEXT NOT NULL UNIQUE,
                    page_count INTEGER NOT NULL,
                    chunk_count INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS chunks (
                    id TEXT PRIMARY KEY,
                    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
                    page_number INTEGER NOT NULL,
                    content TEXT NOT NULL,
                    embedding TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS chunks_document_id_idx ON chunks(document_id);
                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY,
                    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    sources_json TEXT NOT NULL DEFAULT '[]'
                );
                CREATE INDEX IF NOT EXISTS messages_conversation_idx
                    ON messages(conversation_id, created_at);
                """
            )

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        connection = self.connect()
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def list_documents(self) -> list[dict[str, Any]]:
        with self.read() as connection:
            rows = connection.execute(
                "SELECT id, filename, page_count, chunk_count, created_at "
                "FROM documents ORDER BY created_at DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    def get_chunks(self) -> list[dict[str, Any]]:
        with self.read() as connection:
            rows = connection.execute(
                "SELECT chunks.id, chunks.document_id, chunks.page_number, chunks.content, "
                "chunks.embedding, documents.filename "
                "FROM chunks JOIN documents ON documents.id = chunks.document_id"
            ).fetchall()
        return [
            {
                "id": row["id"],
                "document_id": row["document_id"],
                "page_number": row["page_number"],
                "content": row["content"],
                "embedding": json.loads(row["embedding"]),
                "filename": row["filename"],
            }
            for row in rows
        ]

    def delete_document(self, document_id: str) -> bool:
        with self.transaction() as connection:
            result = connection.execute("DELETE FROM documents WHERE id = ?", (document_id,))
            return result.rowcount > 0

    def conversation_exists(self, conversation_id: str) -> bool:
        with self.read() as connection:
            row = connection.execute(
                "SELECT 1 FROM conversations WHERE id = ?", (conversation_id,)
            ).fetchone()
        return row is not None

    def list_conversations(self) -> list[dict[str, Any]]:
        with self.read() as connection:
            rows = connection.execute(
                "SELECT conversations.id, conversations.title, conversations.created_at, "
                "conversations.updated_at, COUNT(messages.id) AS message_count "
                "FROM conversations LEFT JOIN messages ON messages.conversation_id = conversations.id "
                "GROUP BY conversations.id ORDER BY conversations.updated_at DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    def delete_conversation(self, conversation_id: str) -> bool:
        with self.transaction() as connection:
            result = connection.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
            return result.rowcount > 0

    def get_history(self, conversation_id: str, limit: int = 12) -> list[dict[str, str]]:
        with self.read() as connection:
            rows = connection.execute(
                "SELECT role, content FROM messages WHERE conversation_id = ? "
                "ORDER BY created_at DESC LIMIT ?",
                (conversation_id, limit),
            ).fetchall()
        return [{"role": row["role"], "content": row["content"]} for row in reversed(rows)]

    def get_messages(self, conversation_id: str) -> list[dict[str, str]]:
        with self.read() as connection:
            rows = connection.execute(
                "SELECT id, role, content, created_at, sources_json FROM messages "
                "WHERE conversation_id = ? ORDER BY created_at, rowid",
                (conversation_id,),
            ).fetchall()
        return [
            {**dict(row), "sources": json.loads(row["sources_json"])}
            for row in rows
        ]
