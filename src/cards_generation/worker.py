"""
Worker de generación de cartas — orquesta el pipeline completo (Etapas 1 + 2).

Etapa 1: prepara el PDF (clasifica, filtra blanks, extrae multimodal por batches).
Etapa 2: por cada batch llama al LLM y persiste las cards resultantes.

Inyecciones:
  - seaweed_fs:        descarga el PDF desde SeaweedFS
  - llm_provider:          genera cards a partir del contenido multimodal
  - card_repository:   persiste las cards validadas
"""
import tempfile
import os
from typing import Any

import httpx
from loguru import logger

from src.cards_generation.handler.card_prompt import CARD_GENERATION_SYSTEM_PROMPT
from src.cards_generation.handler.llm_handler import process_batch
from src.repositories.interfaces.Icard_repository import ICardRepository
from src.providers.interfaces.Ixiaomi_mimo_provider import IXiaomiMimoProvider
from src.providers.interfaces.IseaweedFS import ISeaweedFS
from src.utils.pdf_batch_utils import (
    classify_all_pages,
    build_keep_map,
    extract_all_batches,
)


class CardWorker:
    """
    Worker de generación de cartas.

    Pipeline:
      1. Descarga PDF desde SeaweedFS
      2. Clasifica páginas (detecta blanks vía entropía)
      3. Filtra blanks del PDF en memoria
      4. Divide en batches de 10 y extrae contenido multimodal
      5. Por cada batch → LLM con retry → persistir cards
      6. Loggea contadores finales
    """

    def __init__(
        self,
        seaweed_fs: ISeaweedFS,
        llm_provider: IXiaomiMimoProvider,
        card_repository: ICardRepository,
    ):
        self._seaweed_fs = seaweed_fs
        self._llm_provider = llm_provider
        self._card_repository = card_repository

    async def handle(self, winner: dict) -> None:
        """
        Procesa la tarea ganadora asignada por el scheduler.

        Args:
            winner: Dict del scheduler con:
                - data_source_id, file_path, total_pages, img_pages, text_pages, topic_id
        """
        ds_id = winner["data_source_id"]
        file_path = winner["file_path"]
        total_pages = winner["total_pages"]
        raw_topic = winner.get("topic_id")
        topic_id: int | None = int(raw_topic) if raw_topic is not None else None

        logger.info(
            "🔽 Worker — ds_id:{} | topic_id:{} | págs:{} | path:{}",
            ds_id, topic_id, total_pages, file_path,
        )

        # ── 1. Descargar PDF desde SeaweedFS ──
        pdf_bytes = self._seaweed_fs.get_file(file_path=file_path)
        logger.info("📥 PDF descargado — {} bytes", len(pdf_bytes))

        # ── 2. Guardar a temp para análisis ──
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            tmp.write(pdf_bytes)
            tmp_path = tmp.name

        try:
            # ── 3. Clasificar páginas (detecta blanks vía entropía) ──
            classifications = classify_all_pages(tmp_path)
            keep_pages = build_keep_map(classifications)
            blank_count = total_pages - len(keep_pages)

            if blank_count > 0:
                logger.info(
                    "🧹 {} páginas blank eliminadas ({} → {} útiles)",
                    blank_count, total_pages, len(keep_pages),
                )
            else:
                logger.info("📄 Sin blanks — {} págs conservadas", len(keep_pages))

            # ── 4. Si no quedan páginas, abortar ──
            if not keep_pages:
                logger.warning("⚠️  ds_id:{} — 0 págs tras filtrar blanks. Abortando.", ds_id)
                return

            # ── 5. Dividir en batches y extraer contenido ──
            # Usamos tmp_path (PDF original) porque keep_pages ya filtra blanks.
            # No hace falta reindexar — extract_batch_content itera sobre keep_pages.
            if len(keep_pages) <= 10:
                logger.info("📄 PDF ≤ 10 págs — batch único directo")

            batches = extract_all_batches(
                pdf_path=tmp_path,
                classifications=classifications,
                keep_pages=keep_pages,
                batch_size=10,
            )

            logger.info(
                "✅ Worker Etapa 1 — ds_id:{} | {} batches | text/img/mixed",
                ds_id, len(batches),
            )

            for batch in batches:
                logger.debug(
                    "   Batch {} | tipo:{} | págs:{} | partes:{}",
                    batch.batch_index,
                    batch.batch_type,
                    batch.pages,
                    len(batch.content_parts),
                )

            # ─────────────────────────────────────────────────────
            #  Etapa 2: enviar batches a DeepSeek (secuencial)
            # ─────────────────────────────────────────────────────
            summary = await self._process_batches_with_llm(
                batches=batches,
                topic_id=topic_id,
                data_source_id=ds_id,
            )

            # ── Notificar al orquestador que las cartas están listas ──
            try:
                async with httpx.AsyncClient() as client:
                    resp = await client.post(
                        "http://localhost:15002/api/v1/messages/cards",
                        json={
                            "data_source_id": ds_id,
                            "message": "Se generaron nuevas cards a partir de tu documento",
                            "num_cards": summary["total_cards_created"],
                        },
                        timeout=10,
                    )
                    logger.info(
                        "📨 Notificación cards lista → ds_id:{} status:{}",
                        ds_id, resp.status_code,
                    )
            except httpx.ConnectError:
                logger.warning(
                    "⚠️  Orquestador no disponible en localhost:15002 — ds_id:{}",
                    ds_id,
                )
            except Exception:
                logger.exception(
                    "⚠️  Error inesperado notificando al orquestador — ds_id:{}", ds_id,
                )

        finally:
            os.unlink(tmp_path)

    # ─────────────────────────────────────────────────────────
    #  Etapa 2 — orquestada por el handler
    # ─────────────────────────────────────────────────────────

    async def _process_batches_with_llm(
        self,
        *,
        batches: list,
        topic_id: int | None,
        data_source_id: int,
    ) -> dict[str, Any]:
        """
        Procesa los batches SECUENCIALMENTE (uno a la vez), cada uno con timeout
        de 20 min desde el handler.

        Devuelve y loggea el resumen final con contadores.
        """
        logger.info(
            "🎬 Etapa 2 — ds_id:{} | {} batches secuenciales",
            data_source_id, len(batches),
        )

        total_batches = len(batches)
        ok_batches = 0
        failed_batches = 0
        total_cards_created = 0
        total_failed_cards = 0

        for batch in batches:
            logger.info(
                "▶️  Procesando batch {}/{} — ds_id:{} | tipo:{} | págs:{}",
                batch.batch_index + 1, total_batches,
                data_source_id, batch.batch_type, batch.pages,
            )

            result = await process_batch(
                provider=self._llm_provider,
                card_repo=self._card_repository,
                system_prompt=CARD_GENERATION_SYSTEM_PROMPT,
                batch=batch,
                topic_id=topic_id,
                data_source_id=data_source_id,
            )

            if result["ok"]:
                ok_batches += 1
                logger.success(
                    "🟢 batch {}/{} OK — ds_id:{} | cards:{}",
                    batch.batch_index + 1, total_batches,
                    data_source_id, result["created_cards"],
                )
            else:
                failed_batches += 1
                logger.error(
                    "🔴 batch {}/{} FALLÓ — ds_id:{} | error:{}",
                    batch.batch_index + 1, total_batches,
                    data_source_id, result["error"],
                )

            total_cards_created += result["created_cards"]
            total_failed_cards += result["failed_cards"]

            logger.info(
                "📊 Progreso ds_id:{} | batch {}/{} | ok:{}/{} | cards:{} | fallidas:{}",
                data_source_id, batch.batch_index + 1, total_batches,
                ok_batches, total_batches,
                total_cards_created, total_failed_cards,
            )

        summary = {
            "data_source_id": data_source_id,
            "topic_id": topic_id,
            "total_batches": total_batches,
            "ok_batches": ok_batches,
            "failed_batches": failed_batches,
            "total_cards_created": total_cards_created,
            "failed_cards": total_failed_cards,
        }

        logger.success(
            "🏆 RESUMEN FINAL — ds_id:{} | batches ok:{}/{} | cards creadas:{} | cards fallidas:{} | batches fallidos:{}",
            data_source_id, ok_batches, total_batches,
            total_cards_created, total_failed_cards, failed_batches,
        )

        return summary
