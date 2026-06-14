"""
Handler de la Etapa 2 — interacción con el LLM y persistencia de cards.

Funciones "grandes" que el worker invoca por batch. Toda la lógica pesada
vive aquí: reintentos, validación Pydantic, mapeo DTO→Entidad, persistencia.

Reglas de negocio implementadas:
  * Si el LLM NO devuelve un JSON `{}` parseable → 1 reintento con el mismo payload.
  * Si el 2do intento también falla → batch descartado, 0 cards creadas.
  * Si el JSON raíz es válido pero 1+ cards internas fallan validación Pydantic
    → esas cards se descartan individualmente, el resto se persiste.
"""
import asyncio
from typing import Any

from loguru import logger
from pydantic import ValidationError

from src.dto.llm_card_dto import LLMResponseDTO
from src.entities.enums.cards import CardDifficulty, CardType
from src.repositories.interfaces.Icard_repository import ICardRepository
from src.providers.interfaces.Ixiaomi_mimo_provider import IXiaomiMimoProvider
from src.utils.pdf_batch_utils import BatchContent

# ── Constantes del handler ───────────────────────────────────
BATCH_TIMEOUT_SECONDS: int = 1200   # 20 min por batch (acordado)
LLM_MAX_RETRIES: int = 2            # intento inicial + 1 redimirse = 2 totales


# ─────────────────────────────────────────────────────────────
#  Mapper: LLMCardDTO → campos de la entidad Card
# ─────────────────────────────────────────────────────────────

def _map_difficulty(value: str) -> CardDifficulty:
    """Mapea 'Easy'|'Medium'|'Hard' → enum."""
    mapping = {
        "Easy": CardDifficulty.EASY,
        "Medium": CardDifficulty.MEDIUM,
        "Hard": CardDifficulty.HARD,
    }
    return mapping[value]


def _map_question_type(value: str) -> CardType:
    """
    Mapea 'boolean'|'multiple' (lowercase, lo que devuelve el LLM)
    → CardType.BOOLEAN | CardType.MULTIPLE (PascalCase, lo que guarda la entidad).
    """
    mapping = {
        "boolean": CardType.BOOLEAN,
        "multiple": CardType.MULTIPLE,
    }
    return mapping[value]


def _llm_card_to_entity_fields(llm_card) -> dict:
    """
    Convierte una LLMCardDTO validada en el dict de campos para CardRepository.create().

    Columnas propias de la entidad Card: question, difficulty, question_type.
    El resto (answer, options, pista, feedback) va dentro de data (JSON).
    """
    return {
        "question": llm_card.question,
        "difficulty": _map_difficulty(llm_card.difficult),
        "question_type": _map_question_type(llm_card.type),
        "data": {
            "answer": llm_card.answer,
            "options": llm_card.options,
            "pista": llm_card.pista,
            "feedback": llm_card.feedback,
        },
    }


# ─────────────────────────────────────────────────────────────
#  Llamada al LLM con reintento
# ─────────────────────────────────────────────────────────────

async def call_llm_with_retry(
    *,
    provider: IXiaomiMimoProvider,
    system_prompt: str,
    content_parts: list[dict[str, Any]],
    batch_index: int,
    ds_id: int,
) -> dict | None:
    """
    Llama al LLM con hasta 2 intentos. Devuelve el dict parseado o None si falla.

    Args:
        provider: DeepSeekProvider inyectado.
        system_prompt: Prompt del sistema (CARD_GENERATION_SYSTEM_PROMPT).
        content_parts: Lista multimodal extraída del batch.
        batch_index: Índice del batch (logging).
        ds_id: data_source_id (logging).

    Returns:
        dict | None: JSON parseado del LLM, o None si ambos intentos fallan.
    """
    last_error: Exception | None = None

    for attempt in range(1, LLM_MAX_RETRIES + 1):
        logger.info(
            "🤖 ds_id:{} | batch:{} | intento {}/{} al LLM",
            ds_id, batch_index, attempt, LLM_MAX_RETRIES,
        )

        try:
            raw_dict = await provider.generate(
                system_prompt=system_prompt,
                content_parts=content_parts,
                ds_id=ds_id,
                batch_idx=batch_index,
                attempt=attempt,
            )
            logger.success(
                "✅ ds_id:{} | batch:{} | LLM respondió JSON válido en intento {}",
                ds_id, batch_index, attempt,
            )
            return raw_dict

        except json.JSONDecodeError as e:
            last_error = e
            logger.warning(
                "⚠️  ds_id:{} | batch:{} | intento {}/{} — JSON malformado: {}",
                ds_id, batch_index, attempt, LLM_MAX_RETRIES, e,
            )
            # El raw content ya fue dumpeado por el provider antes de fallar el json.loads
        except ValueError as e:
            last_error = e
            logger.warning(
                "⚠️  ds_id:{} | batch:{} | intento {}/{} — contenido vacío: {}",
                ds_id, batch_index, attempt, LLM_MAX_RETRIES, e,
            )
            # El dump de contenido vacío ya fue escrito por el provider
        except Exception as e:
            last_error = e
            logger.warning(
                "⚠️  ds_id:{} | batch:{} | intento {}/{} — error inesperado: {}",
                ds_id, batch_index, attempt, LLM_MAX_RETRIES, e,
            )

        # Pequeño respiro entre reintentos para no martillar la API
        if attempt < LLM_MAX_RETRIES:
            await asyncio.sleep(2)

    logger.error(
        "❌ ds_id:{} | batch:{} | LLM falló tras {} intentos. Último error: {}",
        ds_id, batch_index, LLM_MAX_RETRIES, last_error,
    )
    return None


# ─────────────────────────────────────────────────────────────
#  Validación + persistencia de un batch
# ─────────────────────────────────────────────────────────────

async def persist_llm_cards(
    *,
    card_repo: ICardRepository,
    raw_dict: dict,
    topic_id: int | None,
    data_source_id: int,
    batch_index: int,
) -> tuple[int, int]:
    """
    Valida el dict del LLM con LLMResponseDTO y persiste TODAS las cards
    válidas en UNA sola transacción (bulk insert).

    Args:
        card_repo: Repositorio de cards inyectado.
        raw_dict: Dict parseado del LLM (ya pasó el retry).
        topic_id: FK a topics.
        data_source_id: FK a data_sources.
        batch_index: Para logging.

    Returns:
        (created_count, failed_cards_count)
    """
    # 1. Validar con Pydantic — JSON raíz es válido, pero las cards internas pueden fallar
    try:
        validated = LLMResponseDTO.model_validate(raw_dict)
    except ValidationError as e:
        logger.error(
            "❌ ds_id:{} | batch:{} | JSON válido pero NO cumple schema: {}",
            data_source_id, batch_index, e,
        )
        return 0, 0

    if topic_id is None:
        logger.error(
            "❌ ds_id:{} | batch:{} | topic_id=None — no se puede persistir",
            data_source_id, batch_index,
        )
        return 0, 0

    total = len(validated.cards)
    logger.info(
        "📋 ds_id:{} | batch:{} | LLM devolvió {} cards",
        data_source_id, batch_index, total,
    )

    # 2. Coleccionar SOLO las cards válidas como dicts planos
    valid_rows: list[dict] = []
    failed = 0

    for i, llm_card in enumerate(validated.cards):
        try:
            fields = _llm_card_to_entity_fields(llm_card)
            valid_rows.append(fields)
            logger.debug(
                "   card {}/{} | ✅ válida | q:{}",
                i + 1, total, llm_card.question[:50],
            )
        except Exception as e:
            failed += 1
            logger.warning(
                "   card {}/{} | ❌ fallida '{}' | {}",
                i + 1, total, llm_card.question[:50], e,
            )

    # 3. Bulk insert en UNA sola transacción
    if valid_rows:
        try:
            inserted = await card_repo.bulk_create(
                topic_id=topic_id,
                data_source_id=data_source_id,
                cards_list=valid_rows,
            )
            created = len(inserted)
        except Exception as e:
            logger.error(
                "💥 ds_id:{} | batch:{} | error en bulk_create: {}",
                data_source_id, batch_index, e,
            )
            created = 0
            failed += len(valid_rows)
    else:
        created = 0

    logger.info(
        "💾 ds_id:{} | batch:{} | persistidas={} | fallidas={}",
        data_source_id, batch_index, created, failed,
    )
    return created, failed


# ─────────────────────────────────────────────────────────────
#  Orquestador público: procesa 1 batch con timeout
# ─────────────────────────────────────────────────────────────

async def process_batch(
    *,
    provider: IXiaomiMimoProvider,
    card_repo: ICardRepository,
    system_prompt: str,
    batch: BatchContent,
    topic_id: int | None,
    data_source_id: int,
    timeout_seconds: int = BATCH_TIMEOUT_SECONDS,
) -> dict:
    """
    Procesa UN batch completo: LLM con retry + persistencia.

    Reglas:
      * Timeout global de `timeout_seconds` (default 20 min).
      * Si el LLM falla los 2 intentos → batch failed, 0 cards.
      * Si el LLM responde pero 0 cards se persisten → batch failed (a nivel lógico).
      * Si responde y se persisten ≥1 → batch ok.

    Returns:
        dict con métricas del batch:
            {
                "batch_index": int,
                "batch_type": str,
                "pages": list[int],
                "ok": bool,
                "created_cards": int,
                "failed_cards": int,
                "error": str | None,
            }
    """
    logger.info(
        "🚀 ds_id:{} | batch:{} | INICIO | tipo:{} | págs:{} | partes:{}",
        data_source_id, batch.batch_index, batch.batch_type,
        batch.pages, len(batch.content_parts),
    )

    try:
        # 1. Llamada al LLM con retry (dentro del timeout global)
        raw_dict = await asyncio.wait_for(
            call_llm_with_retry(
                provider=provider,
                system_prompt=system_prompt,
                content_parts=batch.content_parts,
                batch_index=batch.batch_index,
                ds_id=data_source_id,
            ),
            timeout=timeout_seconds,
        )

        if raw_dict is None:
            return {
                "batch_index": batch.batch_index,
                "batch_type": batch.batch_type,
                "pages": batch.pages,
                "ok": False,
                "created_cards": 0,
                "failed_cards": 0,
                "error": "LLM devolvió respuesta inválida tras 2 intentos",
            }

        # 2. Validar y persistir (también bajo el mismo timeout)
        created, failed_cards = await asyncio.wait_for(
            persist_llm_cards(
                card_repo=card_repo,
                raw_dict=raw_dict,
                topic_id=topic_id,
                data_source_id=data_source_id,
                batch_index=batch.batch_index,
            ),
            timeout=timeout_seconds,
        )

        # 3. ¿El batch fue exitoso? → al menos 1 card persistida
        ok = created > 0
        return {
            "batch_index": batch.batch_index,
            "batch_type": batch.batch_type,
            "pages": batch.pages,
            "ok": ok,
            "created_cards": created,
            "failed_cards": failed_cards,
            "error": None if ok else "0 cards persistidas del batch",
        }

    except asyncio.TimeoutError:
        logger.error(
            "⏱️  ds_id:{} | batch:{} | TIMEOUT tras {}s",
            data_source_id, batch.batch_index, timeout_seconds,
        )
        return {
            "batch_index": batch.batch_index,
            "batch_type": batch.batch_type,
            "pages": batch.pages,
            "ok": False,
            "created_cards": 0,
            "failed_cards": 0,
            "error": f"Timeout {timeout_seconds}s",
        }
    except Exception as e:
        logger.exception(
            "💥 ds_id:{} | batch:{} | error inesperado",
            data_source_id, batch.batch_index,
        )
        return {
            "batch_index": batch.batch_index,
            "batch_type": batch.batch_type,
            "pages": batch.pages,
            "ok": False,
            "created_cards": 0,
            "failed_cards": 0,
            "error": str(e),
        }
    finally:
        logger.info(
            "🏁 ds_id:{} | batch:{} | FIN",
            data_source_id, batch.batch_index,
        )
