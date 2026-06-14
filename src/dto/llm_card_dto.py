"""
DTO de lo que devuelve el LLM (DeepSeek) y DTO para validación/mapeo a la entidad Card.
"""
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator


class LLMCardDTO(BaseModel):
    """DTO de una sola flashcard generada por el LLM."""
    question: str = Field(..., max_length=2000, description="Pregunta de la flashcard")
    type: str = Field(..., pattern="^(boolean|multiple)$")
    difficult: str = Field(..., pattern="^(Easy|Medium|Hard)$")
    answer: bool | int = Field(...,
        description="boolean para type=boolean, int (index 0-based) para type=multiple"
    )
    pista: str = Field(..., max_length=1000, description="Pista sin revelar la respuesta")
    feedback: str = Field(..., description="Explicación detallada")
    options: Optional[List[str]] = Field(None,
        description="Solo para type=multiple. Array de opciones."
    )

    @field_validator("options")
    @classmethod
    def validate_options(cls, v, info):
        type_value = info.data.get("type")
        if type_value == "multiple" and not v:
            raise ValueError("options es requerido cuando type='multiple'")
        if type_value == "boolean" and v is not None:
            raise ValueError("options debe ser null cuando type='boolean'")
        return v

    @field_validator("answer")
    @classmethod
    def validate_answer(cls, v, info):
        type_value = info.data.get("type")
        if type_value == "boolean" and not isinstance(v, bool):
            raise ValueError("answer debe ser booleano cuando type='boolean'")
        if type_value == "multiple":
            if not isinstance(v, int):
                raise ValueError("answer debe ser entero cuando type='multiple'")
            options = info.data.get("options")
            if options and (v < 0 or v >= len(options)):
                raise ValueError(
                    f"answer index {v} fuera de rango para options con {len(options)} elementos"
                )
        return v


class LLMResponseDTO(BaseModel):
    """DTO del response completo del LLM."""
    cards: List[LLMCardDTO]
