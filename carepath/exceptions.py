from rest_framework.response import Response
from rest_framework.views import exception_handler

from carepath.fhir.validator import FHIRValidationError


def api_exception_handler(exc, context):
    response = exception_handler(exc, context)
    if response is None:
        if isinstance(exc, FHIRValidationError):
            detail = [err.to_dict() for err in exc.errors] if exc.errors else exc.message
            return Response(
                {
                    "error": {
                        "status": 400,
                        "code": exc.default_code,
                        "detail": detail,
                    }
                },
                status=400,
            )
        return None

    detail = response.data
    response.data = {
        "error": {
            "status": response.status_code,
            "code": getattr(exc, "default_code", "api_error"),
            "detail": detail,
        }
    }
    return response
