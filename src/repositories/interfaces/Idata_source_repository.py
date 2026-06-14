from typing import Dict, List, Optional, Protocol

from src.entities.data_source import DataSource
from src.entities.enums.data_sources import DataSourceStatus


class IDataSourceRepository(Protocol):
    
    async def get_by_id(
        self, *, data_source_id: int, user_id: int
    ) -> DataSource:
        ...