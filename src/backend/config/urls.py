"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.0/topics/http/urls/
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

from typing import Any

from allauth.account.decorators import secure_admin_login
from django.contrib import admin
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import resolve_url
from django.urls import URLPattern, URLResolver, include, path
from django.conf import settings
from django.conf.urls.static import static

from literev.urls import (
    api_urlpatterns as project_api_urlpatterns,
)

URL = URLPattern | URLResolver

# The admin signs in through the app's sign-in page (settings.LOGIN_URL, the
# React page served at /accounts/login/), so staff get the same login, rate
# limits and second factor (allauth.mfa) as everyone else.
_secure_admin_login = secure_admin_login(admin.site.login)


def _admin_login(
    request: HttpRequest, extra_context: dict[str, Any] | None = None
) -> HttpResponse:
    """Sign staff in to the admin; send other signed-in users home.

    allauth answers a bare 403 to a signed-in user who is not active staff
    (for example a lawyer following an admin link); the research page is
    more useful.
    """
    user = request.user
    if user.is_authenticated and not (user.is_active and user.is_staff):
        return HttpResponseRedirect(resolve_url(settings.LOGIN_REDIRECT_URL))
    return _secure_admin_login(request, extra_context)


admin.site.login = _admin_login  # type: ignore[method-assign]

urlpatterns: list[URL] = [
    path("", include("literev.urls")),
    # allauth's JSON API for the React account pages (HEADLESS_ONLY).
    path("_allauth/", include("allauth.headless.urls")),
    path("admin/", admin.site.urls),
    path("api/project/", include(project_api_urlpatterns)),
]

if settings.DEBUG:
    urlpatterns += static(
        settings.STATIC_URL, document_root=settings.STATIC_ROOT
    )

if "debug_toolbar" in settings.INSTALLED_APPS:
    import debug_toolbar

    urlpatterns = [
        path("__debug__/", include(debug_toolbar.urls)),
        *urlpatterns,
    ]

handler404 = "literev.views_public.page_not_found"
