from django.contrib.auth import views as auth_views
from django.urls import path, reverse_lazy

from . import views
from .forms import BootstrapPasswordChangeForm, LoginForm

urlpatterns = [
    path(
        "connexion/",
        views.AuthLoginView.as_view(
            template_name="accounts/login.html",
            authentication_form=LoginForm,
            redirect_authenticated_user=True,
        ),
        name="login",
    ),
    path("deconnexion/", auth_views.LogoutView.as_view(), name="logout"),
    path("inscription/", views.register, name="register"),
    path("profil/", views.profile, name="profile"),
    path("administration/utilisateurs/", views.admin_user_list, name="admin_user_list"),
    path(
        "administration/utilisateurs/<int:pk>/role/",
        views.admin_user_update_role,
        name="admin_user_update_role",
    ),
    path(
        "administration/utilisateurs/<int:pk>/supprimer/",
        views.admin_user_remove,
        name="admin_user_remove",
    ),
    path("administration/bibliothecaires/", views.librarian_list, name="librarian_list"),
    path(
        "administration/bibliothecaires/ajouter/",
        views.librarian_create,
        name="librarian_create",
    ),
    path(
        "administration/bibliothecaires/<int:pk>/modifier/",
        views.librarian_update,
        name="librarian_update",
    ),
    path(
        "administration/bibliothecaires/<int:pk>/supprimer/",
        views.librarian_delete,
        name="librarian_delete",
    ),
    path(
        "mot-de-passe/",
        auth_views.PasswordChangeView.as_view(
            template_name="accounts/password_change.html",
            form_class=BootstrapPasswordChangeForm,
            success_url=reverse_lazy("profile"),
        ),
        name="password_change",
    ),
    # Adhérents (administrateur)
    path("adherents/", views.reader_list, name="reader_list"),
    path("adherents/ajouter/", views.reader_create, name="reader_create"),
    path("adherents/<int:pk>/", views.reader_detail, name="reader_detail"),
    path("adherents/<int:pk>/modifier/", views.reader_update, name="reader_update"),
    path("adherents/<int:pk>/supprimer/", views.reader_delete, name="reader_delete"),
]
