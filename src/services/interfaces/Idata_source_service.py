from typing import Dict, List, Optional, Protocol

from src.dto.data_source_dtos import (
    DataSourceResponseDTO,
)


class IDataSourceService(Protocol):

    async def generate_cards(
        self,
        *,
        user_id: int,
        data_source_id: int,
    ) -> dict:
        ...

  