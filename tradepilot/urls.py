from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularRedocView, SpectacularSwaggerView
from rest_framework.permissions import AllowAny, IsAuthenticated

# API docs are open in DEBUG and need a login otherwise.
docs_permissions = [AllowAny] if settings.DEBUG else [IsAuthenticated]

api_v1_patterns = [
    path("auth/", include("tradepilot_apps.accounts.urls")),
    path("companies/", include("tradepilot_apps.companies.urls")),
    path("dictionary/", include("tradepilot_apps.dictionary.urls")),
    path("", include("tradepilot_apps.evidence.urls")),  # profile/ and evidence/
    path("research/", include("tradepilot_apps.research.urls")),
    path("notes-actions/", include("tradepilot_apps.notes_actions.urls")),
    path("scoring/", include("tradepilot_apps.scoring.urls")),
    path("tanshu/", include("tradepilot_apps.tanshu.urls")),
    path("intake/", include("tradepilot_apps.intake.urls")),
]

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/schema/", SpectacularAPIView.as_view(permission_classes=docs_permissions), name="schema"),
    path(
        "api/schema/swagger-ui/",
        SpectacularSwaggerView.as_view(url_name="schema", permission_classes=docs_permissions),
        name="swagger-ui",
    ),
    path(
        "api/schema/redoc/",
        SpectacularRedocView.as_view(url_name="schema", permission_classes=docs_permissions),
        name="redoc",
    ),
    path("api/v1/", include(api_v1_patterns)),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
