from typing import Any, Optional, TypeVar

from src.mappers.succes_response import SuccessResponse

T = TypeVar("T")
U = TypeVar("U")


def _to_response(
    status: int,
    message: str,
    data: Optional[T] = None,
    meta: Optional[U] = None,
) -> SuccessResponse[Optional[T], Optional[U]]:
    return SuccessResponse(
        status=status,
        message=message,
        data=data,
        meta=meta,
    )


def to_success_response(
    data: T,
    message: str = "Operation successful",
) -> SuccessResponse[T, Optional[Any]]:
    return _to_response(status=200, message=message, data=data)


def to_created_response(
    data: T,
    message: str = "Resource created successfully",
) -> SuccessResponse[T, Optional[Any]]:
    return _to_response(status=201, message=message, data=data)


def to_accepted_response(
    data: Optional[T] = None,
    message: str = "Request accepted for processing",
) -> SuccessResponse[Optional[T], Optional[Any]]:
    return _to_response(status=202, message=message, data=data)


def to_no_content_response(
    message: str = "Operation completed successfully",
) -> SuccessResponse[Optional[Any], Optional[Any]]:
    return _to_response(status=204, message=message)


def to_response_with_meta(
    data: T,
    meta: U,
    message: str = "Operation successful",
    status: int = 200,
) -> SuccessResponse[T, U]:
    return _to_response(status=status, message=message, data=data, meta=meta)