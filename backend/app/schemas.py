from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=10_000)
    conversation_id: str | None = None


class Source(BaseModel):
    document_id: str
    filename: str
    page_number: int
    score: float


class ChatResponse(BaseModel):
    conversation_id: str
    answer: str
    sources: list[Source]
