from django.contrib.auth import views as auth_views
from django.urls import path, reverse_lazy

from . import views
from .forms import BootstrapPasswordChangeForm, LoginForm

urlpatterns = [
    path(
        "connexion/",
        auth_views.LoginView.as_view(
            template_name="accounts/login.html",
            authentication_form=LoginForm,
            redirect_authenticated_user=True,
        ),
        name="login",
    ),
    path("deconnexion/", auth_views.LogoutView.as_view(), name="logout"),
    path("inscription/", views.register, name="register"),
    path("profil/", views.profile, name="profile"),
    path(
        "mot-de-passe/",
        auth_views.PasswordChangeView.as_view(
            template_name="accounts/password_change.html",
            form_class=BootstrapPasswordChangeForm,
            success_url=reverse_lazy("profile"),
        ),
        name="password_change",
    ),
    # Adhérents (bibliothécaire)
    path("adherents/", views.reader_list, name="reader_list"),
    path("adherents/ajouter/", views.reader_create, name="reader_create"),
    path("adherents/<int:pk>/", views.reader_detail, name="reader_detail"),
    path("adherents/<int:pk>/modifier/", views.reader_update, name="reader_update"),
    path("adherents/<int:pk>/supprimer/", views.reader_delete, name="reader_delete"),
    # Bibliothécaires
    path("bibliothecaires/", views.librarian_list, name="librarian_list"),
    path("bibliothecaires/ajouter/", views.librarian_create, name="librarian_create"),
    path("bibliothecaires/<int:pk>/modifier/", views.librarian_update, name="librarian_update"),
    path("bibliothecaires/<int:pk>/supprimer/", views.librarian_delete, name="librarian_delete"),
]
