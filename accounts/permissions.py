"""Gestion des rôles : Bibliothécaire et Lecteur (Groupes Django)."""
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import PermissionDenied

LIBRARIAN_GROUP = "Bibliothécaire"
READER_GROUP = "Lecteur"


def is_librarian(user):
    """Vrai si l'utilisateur appartient au rôle Bibliothécaire."""
    return user.is_authenticated and not user.is_superuser and user.groups.filter(
        name=LIBRARIAN_GROUP
    ).exists()


def is_admin(user):
    """Vrai si l'utilisateur est un super-utilisateur Django."""
    return user.is_authenticated and user.is_superuser


def is_visitor(user):
    """Vrai si l'utilisateur connecté n'est ni administrateur ni bibliothécaire."""
    return user.is_authenticated and not is_admin(user) and not is_librarian(user)


def admin_required(view_func):
    """Connexion obligatoire et rôle administrateur."""

    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not is_admin(request.user):
            raise PermissionDenied
        return view_func(request, *args, **kwargs)

    return login_required(wrapper)


def librarian_or_admin_required(view_func):
    """Connexion obligatoire pour les opérations de soumission de livres."""

    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not (is_librarian(request.user) or is_admin(request.user)):
            raise PermissionDenied
        return view_func(request, *args, **kwargs)

    return login_required(wrapper)


def visitor_or_admin_required(view_func):
    """Connexion obligatoire pour les lecteurs ou les administrateurs."""

    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not (is_visitor(request.user) or is_admin(request.user)):
            raise PermissionDenied
        return view_func(request, *args, **kwargs)

    return login_required(wrapper)


def librarian_required(view_func):
    """Décorateur : connexion obligatoire + rôle bibliothécaire (sinon erreur 403)."""

    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not is_librarian(request.user):
            raise PermissionDenied
        return view_func(request, *args, **kwargs)

    return login_required(wrapper)


class LibrarianRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Même règle que le décorateur, pour les vues basées sur des classes."""

    def test_func(self):
        return is_librarian(self.request.user)


class AdminRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Même règle que le décorateur, pour les vues basées sur des classes."""

    def test_func(self):
        return is_admin(self.request.user)
