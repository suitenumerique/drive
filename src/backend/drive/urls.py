"""URL configuration for the drive project"""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.staticfiles.urls import staticfiles_urlpatterns
from django.urls import include, path, re_path

from drf_spectacular.views import (
    SpectacularJSONAPIView,
    SpectacularRedocView,
    SpectacularSwaggerView,
)

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("core.urls")),
    path("", include("wopi.urls")),
]

if settings.DEBUG:
    from debug_toolbar.toolbar import debug_toolbar_urls

    urlpatterns = (
        urlpatterns
        + staticfiles_urlpatterns()
        + static(settings.MEDIA_URL, item_root=settings.MEDIA_ROOT)
        + debug_toolbar_urls()
    )

# Serve the Prometheus metrics only when they are enabled for this environment.
# Outside of /api/ on purpose, so that the ingress of the application does not
# publish them, and behind a bearer token (core.middleware.PrometheusAuthMiddleware).
if settings.PROMETHEUS_METRICS_ENABLED:
    from core.metrics.views import metrics_view
    from core.middleware import METRICS_PATH

    urlpatterns += [path(METRICS_PATH.lstrip("/"), metrics_view, name="prometheus-metrics")]

# MCP server and the OAuth authorization server of its AI clients, only on instances
# that enable it. Clients look the metadata up at the root of the site.
if settings.MCP_ENABLED:
    from lasuite.future.mcp.urls import urlpatterns as mcp_urls
    from lasuite.future.oauth_server.urls import api_urlpatterns as oauth_api_urls
    from lasuite.future.oauth_server.urls import urlpatterns as oauth_urls

    urlpatterns += [
        *oauth_urls,
        *mcp_urls,
        path(f"api/{settings.API_VERSION}/", include(oauth_api_urls)),
    ]

if settings.LOAD_E2E_URLS:
    urlpatterns += [path("", include("e2e.urls"))]


if settings.USE_SWAGGER or settings.DEBUG:
    urlpatterns += [
        path(
            f"api/{settings.API_VERSION}/swagger.json",
            SpectacularJSONAPIView.as_view(
                api_version=settings.API_VERSION,
                urlconf="core.urls",
            ),
            name="client-api-schema",
        ),
        path(
            f"api/{settings.API_VERSION}/swagger/",
            SpectacularSwaggerView.as_view(url_name="client-api-schema"),
            name="swagger-ui-schema",
        ),
        re_path(
            f"api/{settings.API_VERSION}/redoc/",
            SpectacularRedocView.as_view(url_name="client-api-schema"),
            name="redoc-schema",
        ),
    ]
