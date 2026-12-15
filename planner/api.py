"""Shared DRF response policy and the application's stable error envelope."""
import logging
import uuid
from django.core.exceptions import RequestDataTooBig
from rest_framework.exceptions import ParseError, UnsupportedMediaType, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView, exception_handler as drf_exception_handler
from .domain.errors import PlanningError

logger = logging.getLogger(__name__)


class JSONAPIView(APIView):
    schema = None  # The existing /openapi.yaml is the explicit API contract.

    def initialize_request(self, request, *args, **kwargs):
        request = super().initialize_request(request, *args, **kwargs)
        request.request_id = str(uuid.uuid4())
        return request

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        response["X-Request-ID"] = request.request_id
        return response


def exception_handler(exc, context):
    request_id = getattr(context.get("request"), "request_id", None) or str(uuid.uuid4())
    details = {}
    if isinstance(exc, PlanningError):
        status, code, message, details = exc.status, exc.code, exc.message, exc.details
        response = Response(status=status)
    elif isinstance(exc, RequestDataTooBig):
        response = Response(status=413)
        code, message = "request_too_large", "Request bodies are limited to 16 KiB."
    else:
        response = drf_exception_handler(exc, context)
        if response is None:
            logger.error("api_request_failed request_id=%s", request_id,
                         exc_info=(type(exc), exc, exc.__traceback__))
            response = Response(status=500)
            code, message = "internal_error", "Unable to process this request."
        elif isinstance(exc, ParseError):
            code, message = "invalid_json", "Provide a valid JSON object with finite numbers."
        elif isinstance(exc, UnsupportedMediaType):
            code, message = "unsupported_media_type", "Use application/json."
        elif isinstance(exc, ValidationError):
            code, message = "invalid_input", "One or more request fields are invalid."
            details = {"fields": exc.detail}
        else:
            code = getattr(exc, "default_code", "not_found" if response.status_code == 404 else "api_error")
            message = str(response.data.get("detail", "Unable to process this request."))
    response.data = {"error": {"code": code, "message": message, "details": details},
                     "request_id": request_id}
    if response.status_code == 503:
        response["Retry-After"] = "5"
    return response
