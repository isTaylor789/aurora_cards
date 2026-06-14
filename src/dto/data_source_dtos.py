from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field


# ─────────────────────────────── INPUT DTOs ────────────────────────────────

class GenerateCardsDTO(BaseModel):
    """DTO para iniciar la generación de cartas desde un data source"""
    user_id: int = Field(..., gt=0, description="ID del usuario")
    data_source_id: int = Field(..., gt=0, description="ID del data source")

# ────────────────────────────── OUTPUT DTOs ────────────────────────────────

class DataSourceResponseDTO(BaseModel):
    """DTO de salida del data source."""

    id: int
    topic_id: Optional[int] = None
    file_name: str
    file_path: str
    file_metadata: Optional[dict] = None
    status: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
