"""Gestion des rôles : Bibliothécaire et Lecteur (Groupes Django)."""
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import PermissionDenied

LIBRARIAN_GROUP = "Bibliothécaire"
READER_GROUP = "Lecteur"


def is_librarian(user):
    """Vrai si l'utilisateur est bibliothécaire (groupe) ou super-utilisateur."""
    return user.is_authenticated and (
        user.is_superuser or user.groups.filter(name=LIBRARIAN_GROUP).exists()
    )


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
