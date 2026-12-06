from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .permissions import LIBRARIAN_GROUP, READER_GROUP, is_librarian

User = get_user_model()


class AccountTests(TestCase):
    def test_registration_creates_reader_and_logs_in(self):
        response = self.client.post(reverse("register"), {
            "username": "nouveau", "first_name": "Nour", "last_name": "Amrani", "email": "nour@test.com",
            "password1": "Motdepasse@2026", "password2": "Motdepasse@2026",
        })
        self.assertRedirects(response, reverse("dashboard"), fetch_redirect_response=False)
        user = User.objects.get(username="nouveau")
        self.assertTrue(user.groups.filter(name=READER_GROUP).exists())
        self.assertFalse(is_librarian(user))

    def test_weak_password_rejected(self):
        response = self.client.post(reverse("register"), {
            "username": "faible", "email": "f@test.com", "password1": "12345678", "password2": "12345678",
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username="faible").exists())

    def test_login_logout(self):
        User.objects.create_user("jean", password="Motdepasse@2026")
        self.assertTrue(self.client.login(username="jean", password="Motdepasse@2026"))
        response = self.client.post(reverse("logout"))
        self.assertEqual(response.status_code, 302)

    def test_superuser_is_librarian(self):
        admin = User.objects.create_superuser("root", "r@test.com", "Motdepasse@2026")
        self.assertTrue(is_librarian(admin))

    def test_librarian_group_has_library_permissions(self):
        from django.contrib.auth.models import Group
        group = Group.objects.get(name=LIBRARIAN_GROUP)
        self.assertTrue(group.permissions.filter(codename="add_book").exists())

    def test_profile_update(self):
        user = User.objects.create_user("marie", password="Motdepasse@2026")
        self.client.force_login(user)
        response = self.client.post(reverse("profile"), {
            "first_name": "Marie", "last_name": "Curie", "email": "m@test.com", "phone": "0600000000", "address": "Rabat",
        })
        self.assertRedirects(response, reverse("profile"))
        user.refresh_from_db()
        self.assertEqual(user.last_name, "Curie")
        self.assertEqual(user.profile.phone, "0600000000")

    def test_profile_and_reader_update_enforce_unique_email(self):
        User.objects.create_user("autre", email="pris@test.com", password="Motdepasse@2026")
        user = User.objects.create_user("marie", email="marie@test.com", password="Motdepasse@2026")
        self.client.force_login(user)
        response = self.client.post(reverse("profile"), {
            "first_name": "Marie", "last_name": "Curie", "email": "PRIS@test.com", "phone": "", "address": "",
        })
        self.assertEqual(response.status_code, 200)
        user.refresh_from_db()
        self.assertEqual(user.email, "marie@test.com")

    def test_librarian_manages_readers(self):
        librarian = User.objects.create_superuser("chef", "c@test.com", "Motdepasse@2026")
        self.client.force_login(librarian)
        self.client.post(reverse("reader_create"), {
            "username": "adherent", "first_name": "A", "last_name": "B", "email": "a@test.com",
            "password1": "Motdepasse@2026", "password2": "Motdepasse@2026",
        })
        reader = User.objects.get(username="adherent")
        self.assertEqual(self.client.get(reverse("reader_list")).status_code, 200)
        self.assertEqual(self.client.get(reverse("reader_detail", args=[reader.pk])).status_code, 200)
        self.client.post(reverse("reader_delete", args=[reader.pk]))
        self.assertFalse(User.objects.filter(username="adherent").exists())

    def test_librarian_management_and_permissions(self):
        reader = User.objects.create_user("lecteur", password="Motdepasse@2026")
        self.client.force_login(reader)
        self.assertEqual(self.client.get(reverse("librarian_list")).status_code, 403)
        self.assertEqual(self.client.get(reverse("librarian_create")).status_code, 403)

        superuser = User.objects.create_superuser("chef", "c@test.com", "Motdepasse@2026")
        self.client.force_login(superuser)
        response = self.client.post(reverse("librarian_create"), {
            "username": "nouvelle_biblio", "first_name": "Nadia", "last_name": "Tazi",
            "email": "nadia@biblio.test", "password1": "Motdepasse@2026", "password2": "Motdepasse@2026",
        })
        self.assertRedirects(response, reverse("librarian_list"))
        new_lib = User.objects.get(username="nouvelle_biblio")
        self.assertTrue(is_librarian(new_lib))
        self.assertFalse(new_lib.is_superuser)
        self.assertFalse(new_lib.is_staff)

        # Un bibliothécaire ne peut pas modifier un superutilisateur ni désactiver/supprimer son propre compte
        self.client.force_login(new_lib)
        self.assertEqual(self.client.get(reverse("librarian_update", args=[superuser.pk])).status_code, 403)
        self.client.post(reverse("librarian_update", args=[new_lib.pk]), {
            "first_name": "Nadia", "last_name": "Tazi", "email": "nadia@biblio.test", "is_active": False,
        })
        new_lib.refresh_from_db()
        self.assertTrue(new_lib.is_active)
        self.client.post(reverse("librarian_delete", args=[new_lib.pk]))
        self.assertTrue(User.objects.filter(pk=new_lib.pk).exists())
