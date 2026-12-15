from datetime import timedelta
import uuid
from django.conf import settings
from django.core.exceptions import RequestDataTooBig
from django.http import HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET
from rest_framework.exceptions import UnsupportedMediaType
from rest_framework.response import Response
from .api import JSONAPIView
from .domain.errors import PlanningError
from .models import SavedPlan
from .serializers import RouteRequestSerializer
from .services import build_route


@require_GET
@ensure_csrf_cookie
def index(request):
    return render(request, "planner/index.html", {"demo_mode": getattr(settings, "DEMO_MODE", False)})


class CreateRouteView(JSONAPIView):
    http_method_names = ["post", "options"]

    def post(self, request):
        # Stateless, unauthenticated computation: no session/cookie credentials.
        # Reading body before parsing also covers oversized bodies with no declared length.
        if self.get_content_negotiator().select_parser(request, self.get_parsers()) is None:
            raise UnsupportedMediaType(request.content_type)
        if len(request.body) > settings.DATA_UPLOAD_MAX_MEMORY_SIZE:
            raise RequestDataTooBig
        serializer = RouteRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = build_route(serializer.to_route_input())
        if getattr(settings, "DEMO_MODE", False):
            from .demo.fixture import mark_synthetic
            mark_synthetic(result, framework_executed=True)
        plan_id = uuid.uuid4()
        result.update({"id": str(plan_id), "request_id": request.request_id,
                       "map_url": reverse("plan-map", args=[plan_id]),
                       "result_url": reverse("plan-json", args=[plan_id])})
        expires = timezone.now() + timedelta(seconds=settings.PLAN_TTL_SECONDS)
        result["expires_at"] = expires.isoformat()
        SavedPlan.objects.create(id=plan_id, payload=result, expires_at=expires)
        return Response(result, status=201, headers={"Location": result["result_url"]})


def _get_plan(plan_id):
    return SavedPlan.objects.filter(id=plan_id, expires_at__gt=timezone.now()).first()


class PlanJSONView(JSONAPIView):
    http_method_names = ["get", "head", "options"]

    def get(self, request, plan_id):
        plan = _get_plan(plan_id)
        if not plan:
            raise PlanningError("plan_not_found", "This plan does not exist or has expired.", 404)
        return Response(plan.payload)


@require_GET
def plan_map(request, plan_id):
    plan = _get_plan(plan_id)
    if not plan:
        return HttpResponse("This route plan does not exist or has expired.", status=404,
                            content_type="text/plain")
    response = render(request, "planner/map.html", {
        "plan": plan.payload,
        "tile_config": {"url": settings.TILE_URL, "attribution": settings.TILE_ATTRIBUTION},
    })
    response["Cache-Control"] = "no-store"
    return response


class HealthView(JSONAPIView):
    """Liveness deliberately does not depend on database or data readiness."""
    http_method_names = ["get", "head", "options"]

    def get(self, request):
        return Response({"status": "ok", "readiness_url": "/ready/"})


class ReadyView(JSONAPIView):
    http_method_names = ["get", "head", "options"]

    def get(self, request):
        from .readiness import readiness_report
        result = readiness_report()
        return Response(result, status=200 if result["ready"] else 503)


@require_GET
def openapi(request):
    return HttpResponse((settings.BASE_DIR / "docs/openapi.yaml").read_text(),
                        content_type="application/yaml")
