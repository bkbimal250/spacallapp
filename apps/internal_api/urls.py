from django.urls import path

from .views import gateway


urlpatterns = [
    path("countries/", gateway, {"endpoint": "countries"}),
    path("states/", gateway, {"endpoint": "states"}),
    path("cities/", gateway, {"endpoint": "cities"}),
    path("areas/", gateway, {"endpoint": "areas"}),
    path("branches/", gateway, {"endpoint": "branches"}),
    path("call-logs/", gateway, {"endpoint": "call-logs"}),
    path("call-logs/summary/", gateway, {"endpoint": "call-logs-summary"}),
    path("call-logs/<uuid:detail>/", gateway, {"endpoint": "call-logs"}),
    path("unique-numbers/", gateway, {"endpoint": "unique-numbers"}),
    path("unique-numbers/history/", gateway, {"endpoint": "unique-numbers-history"}),
    path("analytics/daily/", gateway, {"endpoint": "analytics-daily"}),
    path("search/", gateway, {"endpoint": "search"}),
    path("health/", gateway, {"endpoint": "health"}),
]
