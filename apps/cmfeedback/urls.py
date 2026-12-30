from django.urls import path

from .android_views import AndroidFeedbackEditView, AndroidFeedbackView
from .crm_views import FeedbackBranchReportView, FeedbackDetailView, FeedbackManagersView, FeedbackRecordsView


app_name = "cmfeedback"

urlpatterns = [
    path("android/", AndroidFeedbackView.as_view(), name="android"),
    path("android/<uuid:pk>/", AndroidFeedbackEditView.as_view(), name="android-edit"),
    path("records/", FeedbackRecordsView.as_view(), name="records"),
    path("records/<uuid:pk>/", FeedbackDetailView.as_view(), name="detail"),
    path("managers/", FeedbackManagersView.as_view(), name="managers"),
    path("branches/", FeedbackBranchReportView.as_view(), name="branches"),
]
