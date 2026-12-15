from django.urls import path
from . import views
urlpatterns = [
    path("", views.index, name="index"),
    path("api/v1/routes/", views.CreateRouteView.as_view(), name="create-route"),
    path("api/v1/routes/<uuid:plan_id>/", views.PlanJSONView.as_view(), name="plan-json"),
    path("maps/<uuid:plan_id>/", views.plan_map, name="plan-map"),
    path("ready/", views.ReadyView.as_view(), name="ready"),
    path("health/", views.HealthView.as_view(), name="health"),
    path("openapi.yaml", views.openapi, name="openapi"),
]
