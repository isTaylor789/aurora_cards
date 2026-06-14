import json
from typing import Optional

from src.providers.interfaces.IRedisQueue import IRedisQueue


# ─────────────────────────────────────────────────────────────
# Priority algorithm constants
# ─────────────────────────────────────────────────────────────
# Lower final score = Higher priority (ZPOPMIN pops lowest first)
#
# Page weights (estimated processing complexity):
#   TEXT_WEIGHT  = 1.0  → fitz.get_text() es casi instantáneo (~50ms)
#   IMG_WEIGHT   = 5.0  → pdf2image + JPEG + base64 es ~10x más lento
#   PAGE_OVERHEAD = 0.1 → small penalty per total page (tiebreaker)
#
# Example scores (propuestos):
#   80 txt + 15 img + 5 blank : 80×1.0 + 15×5.0 + 100×0.1 = 80+75+10 = 165
#   10 txt + 90 img           : 10×1.0 + 90×5.0 + 100×0.1 = 10+450+10 = 470
#   100 txt                   : 100×1.0 + 100×0.1 = 110
TEXT_WEIGHT = 1.0
IMG_WEIGHT = 5.0
PAGE_OVERHEAD = 0.1

# Redis key for the sorted set
QUEUE_KEY = "pdf:queue"


def _calculate_priority(*, total_pages: int, img_pages: int, text_pages: int) -> float:
    """
    Calcula el priority score para el Sorted Set de Redis.

    A menor score, mayor prioridad (se procesa primero con ZPOPMIN).

    La fórmula balancea tiempo de procesamiento real:
    - Texto: casi instantáneo (fitz.get_text).
    - Imágenes: ~10x más lentas (pdf2image + compresión + base64).
    - Penalización leve por tamaño total (desempate).
    """
    return (text_pages * TEXT_WEIGHT) + (img_pages * IMG_WEIGHT) + (total_pages * PAGE_OVERHEAD)


class RedisQueue(IRedisQueue):
    """
    Cola de prioridad para procesamiento de PDFs usando Redis Sorted Sets.

    Cada tarea es un JSON almacenado como miembro del sorted set,
    con su priority score como score. ZPOPMIN extrae las tareas
    de mayor prioridad (menor score).
    """

    def __init__(self, redis_client):
        self._redis = redis_client

    # ───────────────────────────
    #  ENQUEUE
    # ───────────────────────────
    def enqueue_pdf(
        self,
        *,
        data_source_id: int,
        total_pages: int,
        img_pages: int,
        text_pages: int,
        file_path: str,
        topic_id: int | None = None,
    ) -> None:
        """Inserta una tarea PDF en la cola con su priority calculado."""
        priority = _calculate_priority(
            total_pages=total_pages,
            img_pages=img_pages,
            text_pages=text_pages,
        )

        payload = {
            "data_source_id": data_source_id,
            "total_pages": total_pages,
            "img_pages": img_pages,
            "text_pages": text_pages,
            "file_path": file_path,
            "priority": priority,
        }
        if topic_id is not None:
            payload["topic_id"] = topic_id

        pdf_id = str(data_source_id)

        self._redis.zadd(QUEUE_KEY, {pdf_id: priority})
        self._redis.hset(f"pdf:meta:{pdf_id}", mapping=payload)

    # ───────────────────────────
    #  GET NEXT TASKS  (Top 20)
    # ───────────────────────────
    def get_next_tasks(self, count: int = 20) -> list[dict]:
        """
        Obtiene los `count` tasks de mayor prioridad (menor score)
        usando ZPOPMIN y los devuelve como lista de dicts.
        """
        raw = self._redis.zpopmin(QUEUE_KEY, count)
        if not raw:
            return []

        tasks = []
        for pdf_id, score in raw:
            meta = self._redis.hgetall(f"pdf:meta:{pdf_id}")
            if meta:
                # Convertir campos numéricos
                meta["data_source_id"] = int(meta["data_source_id"])
                meta["total_pages"] = int(meta["total_pages"])
                meta["img_pages"] = int(meta["img_pages"])
                meta["text_pages"] = int(meta["text_pages"])
                meta["priority"] = float(meta["priority"])
                if "topic_id" in meta:
                    meta["topic_id"] = int(meta["topic_id"])
                meta["id"] = pdf_id
                tasks.append(meta)

        return tasks

    # ───────────────────────────
    #  UPDATE PRIORITY  (descuento por rezagados)
    # ───────────────────────────
    def update_priority(self, *, data_source_id: int, discount: int) -> None:
        """
        Descuenta `discount` puntos del score para evitar inanición.

        Si un PDF lleva mucho tiempo en la cola, su prioridad sube
        (score baja) para que no se quede rezagado.
        """
        key = str(data_source_id)
        current = self._redis.zscore(QUEUE_KEY, key)
        if current is None:
            return  # no existe

        new_score = max(0, current - discount)
        self._redis.zadd(QUEUE_KEY, {key: new_score})

        # Actualizar también el meta
        self._redis.hincrbyfloat(f"pdf:meta:{key}", "priority", -discount)
    # ───────────────────────────
    #  DELETE TASK
    # ───────────────────────────
    def delete_task(self, *, data_source_id: int) -> None:
        """Elimina una tarea de la cola y sus metadatos."""
        key = str(data_source_id)
        self._redis.zrem(QUEUE_KEY, key)
        self._redis.delete(f"pdf:meta:{key}")

    # ───────────────────────────
    #  SEMAPHORE
    # ───────────────────────────
    def acquire_semaphore(self, *, key: str, ttl: int) -> bool:
        """Adquiere semáforo distribuido vía SETNX."""
        return bool(
            self._redis.set(key, "locked", nx=True, ex=ttl)
        )

    def release_semaphore(self, *, key: str) -> None:
        """Libera el semáforo distribuido."""
        self._redis.delete(key)
