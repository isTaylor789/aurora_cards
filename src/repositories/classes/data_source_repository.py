from typing import Dict, List, Optional

from sqlalchemy import select, func
from sqlalchemy.orm import joinedload
from sqlalchemy.ext.asyncio import AsyncSession

from src.entities.data_source import DataSource
from src.entities.enums.data_sources import DataSourceStatus
from src.repositories.interfaces.Idata_source_repository import IDataSourceRepository


class DataSourceRepository(IDataSourceRepository):
    def __init__(self, session_factory):
        self._session_factory = session_factory


    async def get_by_id(
        self, *, data_source_id: int, user_id: int
    ) -> DataSource:
        """Obtiene un data source por su ID y user_id (solo lectura)."""
        async with self._session_factory() as session:  # type AsyncSession
            try:
                result = await session.execute(
                    select(DataSource).where(
                        DataSource.id == data_source_id,
                        DataSource.user_id == user_id,
                    )
                )
                data_source = result.scalar_one_or_none()

                if not data_source:
                    raise ValueError(
                        f"DataSource con id {data_source_id} no encontrado "
                        f"para el usuario {user_id}"
                    )

                return data_source

            except Exception:
                raise
