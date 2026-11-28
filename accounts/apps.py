from django.apps import AppConfig
from django.db.models.signals import post_migrate


def create_default_roles(sender, **kwargs):
    """Crée les groupes "Bibliothécaire" et "Lecteur" après chaque migrate.

    Le groupe Bibliothécaire reçoit toutes les permissions Django de l'app library.
    """
    from django.apps import apps
    from django.contrib.auth.management import create_permissions
    from django.contrib.auth.models import Group, Permission

    from .permissions import LIBRARIAN_GROUP, READER_GROUP

    library_config = apps.get_app_config("library")
    create_permissions(library_config, verbosity=0)

    librarians, _ = Group.objects.get_or_create(name=LIBRARIAN_GROUP)
    Group.objects.get_or_create(name=READER_GROUP)
    librarians.permissions.set(Permission.objects.filter(content_type__app_label="library"))


class AccountsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "accounts"

    def ready(self):
        post_migrate.connect(create_default_roles, sender=self)
