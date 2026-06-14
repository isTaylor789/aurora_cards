from fastapi import APIRouter, Depends, status

from src.conf.container import container
from src.dto.data_source_dtos import (
    GenerateCardsDTO,
)
from src.mappers.response_mappers import to_success_response
from src.middlewares.validation_middleware import create_validation_dependency

router = APIRouter(
    prefix="/api/v1/card",
    tags=["Cards"],
)

@router.post(
    "/creation",
    status_code=status.HTTP_201_CREATED,
    summary="Iniciar generación de cartas desde un data source",
    description="Toma un data source registrado, descarga el PDF desde SeaweedFS, "
    "analiza su composición y encola el proceso de generación de cartas.",
)
async def generate_cards(
    dto: GenerateCardsDTO = Depends(
        create_validation_dependency(GenerateCardsDTO, "body")
    ),
):
    result = await container.data_source_service.generate_cards(
        user_id=dto.user_id,
        data_source_id=dto.data_source_id,
    )

    return to_success_response(
        data=result,
        message="Proceso de creación de cartas iniciado correctamente",
    )
