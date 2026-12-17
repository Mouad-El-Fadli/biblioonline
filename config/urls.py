from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from accounts.forms import LoginForm
from accounts.views import AuthLoginView, register

urlpatterns = [
    path("admin/", admin.site.urls),
    path(
        "login/",
        AuthLoginView.as_view(
            template_name="accounts/login.html",
            authentication_form=LoginForm,
            redirect_authenticated_user=True,
        ),
        name="login_alias",
    ),
    path("register/", register, name="register_alias"),
    path("comptes/", include("accounts.urls")),
    path("", include("library.urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
