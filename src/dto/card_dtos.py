from datetime import datetime

from pydantic import BaseModel


class CardResponseDTO(BaseModel):
    """DTO de salida para card (sin populated fields)."""

    id: int
    topic_id: int
    data_source_id: int
    question: str
    difficulty: str
    data: dict
    question_type: str
    created_at: datetime

    model_config = {"from_attributes": True}
