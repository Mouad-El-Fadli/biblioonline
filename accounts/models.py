from django.conf import settings
from django.db import models


class Profile(models.Model):
    """Informations complémentaires d'un utilisateur (le User de Django reste inchangé)."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    phone = models.CharField("Téléphone", max_length=20, blank=True)
    address = models.CharField("Adresse", max_length=255, blank=True)

    def __str__(self):
        return f"Profil de {self.user}"
