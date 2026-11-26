"""Boundary guards for retained, disabled feature code and historical models."""
from functools import wraps
from django.core.management.base import CommandError
from rest_framework.exceptions import APIException
from rest_framework.response import Response


class FeatureDisabled(APIException):
    status_code = 410
    default_detail = "This feature is disabled."
    default_code = "disabled"


def require_feature(policy, *, command=False):
    def decorate(function):
        @wraps(function)
        def guarded(*args, **kwargs):
            if not policy():
                if command:
                    raise CommandError("This feature is disabled.")
                raise FeatureDisabled()
            return function(*args, **kwargs)
        guarded.feature_policy = policy
        return guarded
    return decorate


class DisabledFeatureAPIMixin:
    """Authenticate first; never reach feature querysets when disabled."""
    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if not self.feature_policy():
            raise FeatureDisabled()

    def handle_exception(self, exc):
        if isinstance(exc, FeatureDisabled):
            if self.request.method in ("GET", "HEAD") and getattr(self, "action", None) in ("list", "available", "mine", "claimed"):
                if self.request.query_params.get("all", "").lower() == "true":
                    return Response([])
                return Response({"count": 0, "next": None, "previous": None, "results": []})
            return Response({"status": "disabled", "detail": str(exc.detail)}, status=410)
        return super().handle_exception(exc)


class DisabledFeatureAdminMixin:
    def has_add_permission(self, request):
        return self.feature_policy() and super().has_add_permission(request)

    def has_change_permission(self, request, obj=None):
        return self.feature_policy() and super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return self.feature_policy() and super().has_delete_permission(request, obj)

    def get_actions(self, request):
        return super().get_actions(request) if self.feature_policy() else {}

    def _require_enabled(self):
        if not self.feature_policy():
            from django.core.exceptions import PermissionDenied
            raise PermissionDenied("This feature is disabled.")

    def save_model(self, *args, **kwargs):
        self._require_enabled()
        return super().save_model(*args, **kwargs)

    def save_related(self, *args, **kwargs):
        self._require_enabled()
        return super().save_related(*args, **kwargs)

    def delete_model(self, *args, **kwargs):
        self._require_enabled()
        return super().delete_model(*args, **kwargs)

    def delete_queryset(self, *args, **kwargs):
        self._require_enabled()
        return super().delete_queryset(*args, **kwargs)
