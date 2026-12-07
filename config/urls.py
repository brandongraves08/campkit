from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.http import FileResponse
from django.urls import include, path
from pathlib import Path

from apps.households import views

BASE_DIR = Path(__file__).resolve().parent.parent


def pwa_manifest(request):
    return FileResponse(
        (BASE_DIR / "static/pwa/manifest.webmanifest").open("rb"),
        content_type="application/manifest+json",
        headers={"Cache-Control": "public, max-age=3600"},
    )


def pwa_service_worker(request):
    return FileResponse(
        (BASE_DIR / "static/pwa/service-worker.js").open("rb"),
        content_type="application/javascript",
        headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"},
    )

urlpatterns = [
    path("manifest.webmanifest", pwa_manifest, name="pwa_manifest"),
    path("service-worker.js", pwa_service_worker, name="pwa_service_worker"),
    path("admin/", admin.site.urls),
    path(
        "accounts/login/",
        views.CampKitLoginView.as_view(template_name="registration/login.html"),
        name="login",
    ),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("accounts/signup/", views.signup_without_invitation, name="signup"),
    path(
        "accounts/signup/<uuid:token>/",
        views.accept_invitation,
        name="accept_invitation",
    ),
    path(
        "accounts/households/select/", views.select_household, name="select_household"
    ),
    path("accounts/invitations/", views.create_invitation, name="create_invitation"),
    path("", views.dashboard, name="dashboard"),
    path("recommendations/", views.recommendations, name="recommendations"),
    path("inventory/", include("apps.inventory.urls")),
    path("trips/", include("apps.trips.urls")),
    path("meals/", include("apps.meals.urls")),
    path("intake/", include("apps.intake.urls")),
    path("api/v1/", include("apps.api.urls")),
    path("api/mobile/v1/", include("apps.mobile_api.urls")),
    path("o/", include("apps.mobile_api.oauth_urls", namespace="oauth2_provider")),
]
