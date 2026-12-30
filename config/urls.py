"""
URL configuration for calllog_system project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""

from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from drf_spectacular.views import SpectacularAPIView, SpectacularRedocView, SpectacularSwaggerView
from apps.webLead.views import WidgetScriptView
from apps.monitoring.views import PlatformHealthView

urlpatterns = [
    path("api/internal/v1/", include("apps.internal_api.urls")),
    path("api/admin/internal-api/", include("apps.internal_api.management_urls")),
    path("admin/", admin.site.urls),
    path("health/", PlatformHealthView.as_view(), name="health"),
    # Swagger API Documentation
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    path("api/redoc/", SpectacularRedocView.as_view(url_name="schema"), name="redoc"),
    
    path("api/v1/auth/", include("apps.accounts.urls")),
    path("api/v1/branches/", include("apps.branches.urls")),
    path("api/v1/devices/", include("apps.devices.urls")),
    path("api/v1/calllogs/", include("apps.calllogs.urls")),
    path("api/v1/callrouting/", include("apps.callrouting.urls")),
    path("api/v1/analytics/", include("apps.analytics.urls")),
    path("api/v1/exports/", include("apps.exports.urls")),
    path("api/v1/monitoring/", include("apps.monitoring.urls")),
    path("api/v1/dashboard/", include("apps.dashboard.urls")),
    path("api/v2/dashboard/", include("apps.dashboard.urls_v2")),
    path("api/v1/contacts/", include("apps.contacts.urls")),
    path("api/v1/leadmanagement/", include("apps.leadmanagement.urls")),
    path("api/v1/notifications/", include("apps.notifications.urls")),
    path("api/v1/doubletick/", include("apps.doubletick.urls")),
    path("api/v1/bots/", include("apps.bots.urls")),
    path("api/v1/locations/", include("apps.locations.urls")),
    path("api/v1/web-leads/", include("apps.webLead.urls")),
    path("api/v1/cmfeedback/", include("apps.cmfeedback.urls")),
    path("forms/widget.js", WidgetScriptView.as_view(), name="web-lead-widget-js"),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
