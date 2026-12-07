from django.contrib import admin
from django.urls import include, path

# /healthz and /metrics are served by ims.operability.OperabilityEndpointsMiddleware,
# ahead of host validation, sessions and authentication, so they are not routed here.
urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/", include("django.contrib.auth.urls")),
    path("", include("inventory.urls")),
]
