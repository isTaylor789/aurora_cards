from abc import ABC, abstractmethod
from typing import Any


class IXiaomiMimoProvider(ABC):
    """
    Proveedor abstracto para el modelo Xiaomi MiMo V2.5 vía OpenRouter.
    """

    @abstractmethod
    async def generate(
        self,
        *,
        system_prompt: str,
        content_parts: list[dict[str, Any]],
        temperature: float = 0.1,
        max_tokens: int = 4096,
        ds_id: int | None = None,
        batch_idx: int | None = None,
        attempt: int | None = None,
    ) -> dict:
        """
        Envía una request no-streaming con soporte multimodal + JSON Output.

        Args:
            system_prompt: Instrucciones + schema JSON para el modelo.
            content_parts: Array de {"type": "text" | "image_url", ...}.
            temperature: Control de creatividad (0.0 - 2.0).
            max_tokens: Máximo de tokens en la respuesta.
            ds_id, batch_idx, attempt: Solo para dump de debug (opcional).

        Returns:
            dict: JSON parseado de la respuesta del modelo.
        """
        raise NotImplementedError
