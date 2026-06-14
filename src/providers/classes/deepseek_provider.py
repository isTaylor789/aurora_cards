import json
from typing import Any

from loguru import logger
from openai import AsyncOpenAI

from src.conf.externals import API_KEY, MODEL, OPENAI_API_BASE_URL
from src.providers.interfaces.Ideepseek_provider import IDeepSeekProvider


# ── Defaults del provider ──────────────────────────
_DEFAULT_TEMPERATURE: float = 0.3
_DEFAULT_MAX_TOKENS: int = 40096
_HTTP_TIMEOUT: float = 600.0  # 10 min — evita que el cliente cuelgue indefinidamente


class DeepSeekProvider(IDeepSeekProvider):
    """
    Implementación del provider para DeepSeek V4 Flash vía OpenRouter.
    Soporta multimodal (texto + imágenes base64) y JSON Output.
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
        Envía una request no-streaming con JSON Output y soporte multimodal.

        Args:
            system_prompt: Instrucciones + schema JSON para el modelo.
            content_parts: Array multimodal.
            temperature: Control de creatividad (0.0 - 2.0).
            max_tokens: Límite de tokens en la respuesta.
            ds_id, batch_idx, attempt: Solo para el dump de debug.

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
        )

        raw_content = response.choices[0].message.content

        if not raw_content:
            raise ValueError("El modelo devolvió contenido vacío")

        return json.loads(raw_content)


# ─────────────────────────────────────────────────────
# EJEMPLO DE USO:
# ─────────────────────────────────────────────────────
# from src.providers.classes.deepseek_provider import DeepSeekProvider
#
# provider = DeepSeekProvider()
#
# system_prompt = """
# Eres un generador de flashcards académicas.
# Responde ÚNICAMENTE con JSON siguiendo este schema:
#
# {
#   "cards": [
#     {
#       "question": "string (max 1200 chars)",
#       "answer": "string",
#       "difficulty": "Easy" | "Medium" | "Hard",
#       "type": "Multiple" | "Boolean",
#       "options": ["string", ...] | null,
#       "explanation": "string | null"
#     }
#   ]
# }
# """
#
# # Solo texto
# result = await provider.generate(
#     system_prompt=system_prompt,
#     content_parts=[{"type": "text", "text": "contenido aquí..."}],
# )
#
# # Solo imágenes
# result = await provider.generate(
#     system_prompt=system_prompt,
#     content_parts=[
#         {"type": "image_url", "image_url": {"url": "data:image/png;base64,..."}}
#     ],
# )
#
# # Mixto
# result = await provider.generate(
#     system_prompt=system_prompt,
#     content_parts=[
#         {"type": "text", "text": "texto de página 1"},
#         {"type": "image_url", "image_url": {"url": "data:image/png;base64,..."}},
#     ],
# )
#
# cards = result["cards"]  # → lista de dicts
