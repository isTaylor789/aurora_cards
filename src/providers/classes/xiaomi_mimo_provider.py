import json
import re
from typing import Any

from loguru import logger
from openai import AsyncOpenAI

from src.conf.externals import API_KEY, MODEL, OPENAI_API_BASE_URL
from src.providers.interfaces.Ixiaomi_mimo_provider import IXiaomiMimoProvider


# ── Defaults del provider ──────────────────────────
_DEFAULT_TEMPERATURE: float = 0.3
_DEFAULT_MAX_TOKENS: int = 40000
_HTTP_TIMEOUT: float = 600.0  # 10 min


# ── Parseo JSON robusto ────────────────────────────
def _parse_json_safe(raw_text: str) -> dict:
    """
    Limpieza defensiva antes de json.loads:
    - Reemplaza espacios no-separación (\xa0) y tabulaciones raras.
    - Extrae el objeto JSON más externo '{ ... }' ignorando markdown fences.
    """
    cleaned = raw_text.replace('\xa0', ' ').replace('\t', ' ')

    match = re.search(r'\{.*\}', cleaned, re.DOTALL)
    if match:
        cleaned = match.group(0)

    return json.loads(cleaned)


class XiaomiMimoProvider(IXiaomiMimoProvider):
    """
    Implementación del provider para Xiaomi MiMo V2.5 vía OpenRouter.

    Diferencias clave vs DeepSeekProvider:
      - Habilita reasoning detrás de escena (extra_body).
      - Parseo JSON robusto con fallback (regex) si el modelo responde con
        markdown fences o caracteres raros.
    """

    def __init__(self):
        self._client = AsyncOpenAI(
            api_key=API_KEY,
            base_url=OPENAI_API_BASE_URL,
            timeout=_HTTP_TIMEOUT,
        )
        self._model = MODEL

    async def generate(
        self,
        *,
        system_prompt: str,
        content_parts: list[dict[str, Any]],
        temperature: float = _DEFAULT_TEMPERATURE,
        max_tokens: int = _DEFAULT_MAX_TOKENS,
        ds_id: int | None = None,
        batch_idx: int | None = None,
        attempt: int | None = None,
    ) -> dict:
        """
        Envía una request no-streaming con JSON Output, reasoning habilitado
        y parseo JSON robusto.

        Returns:
            dict: JSON parseado de la respuesta del modelo.
        """
        response = await self._client.chat.completions.create(
            model=self._model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": content_parts},
            ],
            response_format={"type": "json_object"},
            temperature=temperature,
            max_tokens=max_tokens,
            extra_body={
                "reasoning": {"enabled": True},
            },
        )

        raw_content = response.choices[0].message.content

        if not raw_content:
            raise ValueError("El modelo devolvió contenido vacío")

        # ── Parseo robusto con fallback ──
        try:
            return json.loads(raw_content)
        except json.JSONDecodeError:
            logger.warning(
                "⚠️  ds_id:{} | batch:{} | intento {} — "
                "json.loads directo falló, intentando parseo robusto",
                ds_id, batch_idx, attempt,
            )
            return _parse_json_safe(raw_content)
