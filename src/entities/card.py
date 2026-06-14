from sqlalchemy import ForeignKey, Integer, String, Text, DateTime, JSON, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.conf.db import Base
from src.entities.enums.cards import CardDifficulty, CardType


class Card(Base):
    __tablename__ = "cards"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    topic_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("topics.id", ondelete="CASCADE"), nullable=False
    )
    data_source_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False
    )
    question: Mapped[str] = mapped_column(String(2000), nullable=False)
    difficulty: Mapped[str] = mapped_column(
        String(10), nullable=False, default=CardDifficulty.MEDIUM.value
    )
    data: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    question_type: Mapped[str] = mapped_column(
        "type", String(10), nullable=False, default=CardType.MULTIPLE.value
    )
    created_at: Mapped[str] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Relaciones
    data_source = relationship("DataSource", back_populates="cards")
    topic = relationship("Topic", back_populates="cards")
