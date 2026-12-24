from django.urls import path

from .management_views import AuditView, BranchChoicesView, ClientsView, ClientView, OverviewView, RevokeView, RotateView, SyncView

urlpatterns = [
    path("overview/", OverviewView.as_view()),
    path("clients/", ClientsView.as_view()),
    path("clients/<str:client_id>/", ClientView.as_view()),
    path("clients/<str:client_id>/rotate/<str:kind>/", RotateView.as_view()),
    path("clients/<str:client_id>/revoke/", RevokeView.as_view()),
    path("audit/", AuditView.as_view()),
    path("synchronization/", SyncView.as_view()),
    path("branch-choices/", BranchChoicesView.as_view()),
]
