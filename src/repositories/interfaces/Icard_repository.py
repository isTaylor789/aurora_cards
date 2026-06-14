from typing import Protocol

from src.entities.card import Card
from src.entities.enums.cards import CardDifficulty, CardType


class ICardRepository(Protocol):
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
        ...

    async def bulk_create(
        self,
        *,
        topic_id: int,
        data_source_id: int,
        cards_list: list[dict],
    ) -> list[Card]:
        """Inserta un lote de cards en UNA sola transacción (bulk insert)."""
        ...
