"""
Scheduler asíncrono para generación de cartas.

Corre en el mismo event loop que uvicorn.
Despierta periódicamente, adquiere semáforo, consulta Redis ZSET,
aplica rerank, y ejecuta el handler directamente.
"""
import asyncio
import json
import time

from loguru import logger

from src.providers.interfaces.IRedisQueue import IRedisQueue
from src.cards_generation.worker import CardWorker

SEMAPHORE_KEY = "cards:semaphore"
SEMAPHORE_TTL = 3600
RERANK_DISCOUNT = 2
POLL_INTERVAL = 5


class CardScheduler:
    """
    Réferi del tráfico de generación de cartas — async, corre en el event loop principal.

    Flujo:
      1. Intenta adquirir semáforo (SETNX)
      2. Saca el Top 20 de Redis (ZPOPMIN)
      3. Reenca los perdedores con descuento (rerank)
      4. Ejecuta el handler directamente con la tarea ganadora
      5. Limpia el registro de Redis y libera semáforo
    """

    def __init__(self, redis_queue: IRedisQueue, worker: CardWorker):
        self._redis_queue = redis_queue
        self._worker = worker
        self._running = False

    async def _acquire_semaphore(self) -> bool:
        return await asyncio.to_thread(
            self._redis_queue.acquire_semaphore,
            key=SEMAPHORE_KEY,
            ttl=SEMAPHORE_TTL,
        )

    async def _release_semaphore(self) -> None:
        await asyncio.to_thread(
            self._redis_queue.release_semaphore,
            key=SEMAPHORE_KEY,
        )

    async def _rerank_losers(self, winner: dict, losers: list[dict]) -> None:
        for task in losers:
            await asyncio.to_thread(
                self._redis_queue.enqueue_pdf,
                data_source_id=task["data_source_id"],
                total_pages=task["total_pages"],
                img_pages=task["img_pages"],
                text_pages=task["text_pages"],
                file_path=task["file_path"],
            )
            await asyncio.to_thread(
                self._redis_queue.update_priority,
                data_source_id=task["data_source_id"],
                discount=RERANK_DISCOUNT,
            )
        if losers:
            logger.info(
                "🔄 Rerank — {} rezagados recibieron -{} descuento",
                len(losers), RERANK_DISCOUNT,
            )

    async def _cleanup(self, data_source_id: int) -> None:
        await asyncio.to_thread(
            self._redis_queue.delete_task,
            data_source_id=data_source_id,
        )
        logger.debug("🧹 Registro ds_id:{} eliminado de Redis", data_source_id)

    async def run(self) -> None:
        """
        Loop principal asíncrono.
        Corre en el mismo event loop que uvicorn.
        """
        self._running = True
        logger.info("📡 CardScheduler iniciado — polling cada {}s", POLL_INTERVAL)

        while self._running:
            acquired = False
            try:
                if not await self._acquire_semaphore():
                    await asyncio.sleep(POLL_INTERVAL)
                    continue

                acquired = True
                logger.debug("🔒 Semáforo adquirido")

                tasks = await asyncio.to_thread(
                    self._redis_queue.get_next_tasks, count=20,
                )
                if not tasks:
                    logger.debug("📭 Cola vacía")
                    await asyncio.sleep(POLL_INTERVAL)
                    continue

                winner = tasks[0]
                losers = tasks[1:] if len(tasks) > 1 else []

                if losers:
                    logger.info(
                        "🟡 Tráfico — ganador ds_id:{} ({} págs) | {} rezagados",
                        winner["data_source_id"], winner["total_pages"], len(losers),
                    )
                    await self._rerank_losers(winner, losers)
                else:
                    logger.info(
                        "🟢 Carretera vacía — ds_id:{} ({} págs)",
                        winner["data_source_id"], winner["total_pages"],
                    )

                logger.info(
                    "▶️  Ejecutando worker — ds_id:{}", winner["data_source_id"],
                )
                await self._worker.handle(winner)
                logger.info(
                    "✅ Worker completado — ds_id:{}", winner["data_source_id"],
                )

                await self._cleanup(winner["data_source_id"])

            except asyncio.CancelledError:
                logger.info("🛑 CardScheduler cancelado")
                break
            except Exception:
                logger.exception("💥 CardScheduler error")
            finally:
                if acquired:
                    await self._release_semaphore()
                await asyncio.sleep(POLL_INTERVAL)

        logger.info("📡 CardScheduler terminado")

    async def stop(self) -> None:
        """Detiene el scheduler."""
        self._running = False
        logger.info("🛑 Señal de parada enviada al CardScheduler")
