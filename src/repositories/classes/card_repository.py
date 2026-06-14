from typing import Any

from loguru import logger
from sqlalchemy import insert, ChunkedIteratorResult
from sqlalchemy.ext.asyncio import AsyncSession

from src.entities.card import Card
from src.entities.enums.cards import CardDifficulty, CardType
from src.repositories.interfaces.Icard_repository import ICardRepository

# Postgres soporta ~32767 parámetros por query.
# 6 columnas × 500 filas = 3000 → bajo y seguro.
_BULK_CHUNK_SIZE: int = 500


class CardRepository(ICardRepository):
    def __init__(self, session_factory):
        self._session_factory = session_factory

    async def create(
        self,
        *,
        topic_id: int,
        data_source_id: int,
        question: str,
        difficulty: CardDifficulty,
        data: dict,
        question_type: CardType,
    ) -> Card:
        """Crea un nuevo registro de card."""
        async with self._session_factory() as session:  # type AsyncSession
            card = Card(
                topic_id=topic_id,
                data_source_id=data_source_id,
                question=question,
                difficulty=difficulty.value,
                data=data,
                question_type=question_type.value,
            )
            session.add(card)
            await session.commit()

            if not card.id:
                raise RuntimeError("Card creation failed at persistence layer")

            return card

    async def bulk_create(
        self,
        *,
        topic_id: int,
        data_source_id: int,
        cards_list: list[dict[str, Any]],
    ) -> list[Card]:
        """
        Inserta un lote de cards en UNA sola transacción.

        Usa insert().values() de SQLAlchemy 2.0 con chunking para
        respetar el límite de parámetros de Postgres.

        Args:
            topic_id: FK al topic.
            data_source_id: FK al data_source.
            cards_list: Lista de dicts CADA UNO con las keys:
                - question: str
                - difficulty: CardDifficulty (enum)
                - question_type: CardType (enum)
                - data: dict (JSON)

        Returns:
            list[Card]: Cards insertadas con IDs generados por Postgres.
        """
        if not cards_list:
            return []

        # Preparar dicts planos para el bulk insert
        rows = [
            {
                "topic_id": topic_id,
                "data_source_id": data_source_id,
                "question": c["question"],
                "difficulty": c["difficulty"].value
                if isinstance(c["difficulty"], CardDifficulty)
                else c["difficulty"],
                "type": c["question_type"].value
                if isinstance(c["question_type"], CardType)
                else c["question_type"],
                "data": c["data"],
            }
            for c in cards_list
        ]

        stmt = insert(Card).returning(Card.id, Card.created_at)

        inserted: list[Card] = []

        async with self._session_factory() as session:  # type: AsyncSession
            # Chunking: dividir en trozos por si el lote es enorme
            for i in range(0, len(rows), _BULK_CHUNK_SIZE):
                chunk = rows[i : i + _BULK_CHUNK_SIZE]
                result: ChunkedIteratorResult = await session.execute(stmt, chunk)
                for row in result.all():
                    inserted.append(row)

            # UN SOLO COMMIT para todo el batch
            await session.commit()

        logger.info(
            "✅ bulk_create — {} cards insertadas en UNA transacción",
            len(inserted),
        )
        return inserted
