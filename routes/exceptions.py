from rest_framework.exceptions import APIException
from rest_framework.views import exception_handler


class RoutingProviderError(APIException):
    status_code = 502
    default_detail = "The routing provider is temporarily unavailable."
    default_code = "routing_provider_error"


class LocationNotFound(APIException):
    status_code = 422
    default_detail = "A location could not be resolved within the United States."
    default_code = "location_not_found"


class FuelPlanUnavailable(APIException):
    status_code = 503
    default_detail = "No usable fuel stations were found along this route."
    default_code = "fuel_plan_unavailable"


def api_exception_handler(exc, context):
    response = exception_handler(exc, context)
    if response is not None:
        detail = response.data.get("detail") if isinstance(response.data, dict) else None
        if detail is not None:
            response.data = {
                "error": {"code": getattr(detail, "code", "error"), "detail": str(detail)}
            }
    return response
