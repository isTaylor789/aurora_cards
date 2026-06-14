from loguru import logger

from src.dto.data_source_dtos import (
    DataSourceResponseDTO,
)
from src.providers.interfaces.IRedisQueue import IRedisQueue
from src.repositories.interfaces.Idata_source_repository import IDataSourceRepository
from src.services.interfaces.Idata_source_service import IDataSourceService


class DataSourceService(IDataSourceService):
    def __init__(
        self,
        data_source_repository: IDataSourceRepository,
        redis_queue: IRedisQueue,
    ):
        self._data_source_repository = data_source_repository
        self._redis_queue = redis_queue


    async def generate_cards(
        self,
        *,
        user_id: int,
        data_source_id: int,
    ) -> dict:
        """
        FLUJO: GENERACIÓN DE CARTAS.

        1. Validar que el data source exista para el usuario
        2. Leer metadatos del PDF desde file_metadata (sin descargar)
        3. Encolar en Redis para procesamiento por el scheduler
        4. Retornar mensaje de inicio de proceso
        """
        # ── 1. Validar existencia del data source ──
        data_source = await self._data_source_repository.get_by_id(
            data_source_id=data_source_id,
            user_id=user_id,
        )
        logger.info("✅ DataSource encontrado — id:{} path:{}", data_source.id, data_source.file_path)

        # ── 2. Leer metadatos ya almacenados (sin descargar ni analizar) ──
        metadata = data_source.file_metadata or {}
        total_pages = metadata.get("total_pages", 0)
        img_pages = metadata.get("image_pages", 0)
        text_pages = metadata.get("text_pages", 0)

        logger.info(
            "📄 {} — txt:{} img:{} total:{} (desde file_metadata)",
            data_source.file_name,
            text_pages,
            img_pages,
            total_pages,
        )

        # ── 3. Encolar en Redis ──
        self._redis_queue.enqueue_pdf(
            data_source_id=data_source.id,
            total_pages=total_pages,
            img_pages=img_pages,
            text_pages=text_pages,
            file_path=data_source.file_path,
            topic_id=data_source.topic_id,
        )
        logger.info(
            "🔴 Encolado en Redis — ds_id:{} topic_id:{}",
            data_source.id,
            data_source.topic_id,
        )

        # ── 4. Retornar respuesta ──
        return {
            "data_source_id": data_source.id,
            "topic_id": data_source.topic_id,
            "file_name": data_source.file_name,
            "total_pages": total_pages,
            "text_pages": text_pages,
            "image_pages": img_pages,
            "message": (
                "Se ha iniciado el proceso de creación de cartas. "
                "El PDF será procesado en la cola de procesos interna."
            ),
        }
