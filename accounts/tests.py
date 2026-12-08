from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse

from library.models import Book
from library.services.loans import borrow_book

from .permissions import LIBRARIAN_GROUP, READER_GROUP, is_admin, is_librarian, is_visitor

User = get_user_model()


class AccountTests(TestCase):
    def test_auth_pages_render_both_forms_with_distinct_field_ids(self):
        response = self.client.get(reverse("login"))
        self.assertTemplateUsed(response, "accounts/login.html")
        self.assertContains(response, 'data-auth-mode="login"')
        self.assertContains(response, 'id="login_username"')
        self.assertContains(response, 'id="register_username"')
        self.assertContains(response, 'data-auth-panel="register"')

        response = self.client.get(reverse("register"))
        self.assertTemplateUsed(response, "accounts/register.html")
        self.assertContains(response, 'data-auth-mode="register"')
        self.assertContains(response, 'id="register_password1"')
        self.assertContains(response, 'id="login_password"')

    def test_short_auth_urls_render_standalone_pages(self):
        pages = [
            ("login_alias", "accounts/login.html", "login"),
            ("register_alias", "accounts/register.html", "register"),
        ]
        for route_name, template_name, mode in pages:
            with self.subTest(route=route_name):
                response = self.client.get(reverse(route_name))
                self.assertEqual(response.status_code, 200)
                self.assertTemplateUsed(response, template_name)
                self.assertContains(response, "<!DOCTYPE html>")
                self.assertContains(response, f'data-auth-mode="{mode}"')
                self.assertContains(response, 'id="login-auth-form"')
                self.assertContains(response, 'id="register-auth-form"')
                self.assertContains(response, "static/css/auth.css")
                self.assertContains(response, "static/js/auth.js")
                self.assertContains(response, 'data-language="ar"')
                self.assertContains(response, "static/js/biblio.js")

    def test_registration_creates_reader_and_logs_in(self):
        response = self.client.post(reverse("register"), {
            "username": "nouveau", "first_name": "Nour", "last_name": "Amrani", "email": "nour@test.com",
            "password1": "Motdepasse@2026", "password2": "Motdepasse@2026",
        })
        self.assertRedirects(response, reverse("dashboard"), fetch_redirect_response=False)
        user = User.objects.get(username="nouveau")
        self.assertTrue(user.groups.filter(name=READER_GROUP).exists())
        self.assertFalse(is_librarian(user))
        self.assertTrue(is_visitor(user))

    def test_weak_password_rejected(self):
        response = self.client.post(reverse("register"), {
            "username": "faible", "email": "f@test.com", "password1": "12345678", "password2": "12345678",
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-auth-mode="register"')
        self.assertFalse(User.objects.filter(username="faible").exists())

    def test_login_logout(self):
        User.objects.create_user("jean", password="Motdepasse@2026")
        self.assertTrue(self.client.login(username="jean", password="Motdepasse@2026"))
        response = self.client.post(reverse("logout"))
        self.assertEqual(response.status_code, 302)

    def test_superuser_is_admin_not_librarian_or_visitor(self):
        admin = User.objects.create_superuser("root", "r@test.com", "Motdepasse@2026")
        self.assertFalse(is_librarian(admin))
        self.assertTrue(is_admin(admin))
        self.assertFalse(is_visitor(admin))

    def test_librarian_is_not_admin(self):
        librarian = User.objects.create_user("biblio", password="Motdepasse@2026")
        librarian.groups.add(Group.objects.get(name=LIBRARIAN_GROUP))
        self.assertTrue(is_librarian(librarian))
        self.assertFalse(is_admin(librarian))
        self.assertFalse(is_visitor(librarian))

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

    def test_admin_manages_users_and_librarian_is_forbidden(self):
        admin = User.objects.create_superuser("chef", "c@test.com", "Motdepasse@2026")
        self.client.force_login(admin)
        response = self.client.get(reverse("reader_create"))
        self.assertTemplateUsed(response, "accounts/reader_create.html")
        self.client.post(reverse("reader_create"), {
            "username": "adherent", "first_name": "A", "last_name": "B", "email": "a@test.com",
            "password1": "Motdepasse@2026", "password2": "Motdepasse@2026",
        })
        reader = User.objects.get(username="adherent")
        self.assertEqual(self.client.get(reverse("reader_list")).status_code, 200)
        self.assertEqual(self.client.get(reverse("reader_detail", args=[reader.pk])).status_code, 200)
        response = self.client.get(reverse("reader_update", args=[reader.pk]))
        self.assertTemplateUsed(response, "accounts/reader_update.html")
        response = self.client.get(reverse("reader_delete", args=[reader.pk]))
        self.assertTemplateUsed(response, "accounts/reader_delete.html")
        self.client.post(reverse("reader_delete", args=[reader.pk]))
        self.assertFalse(User.objects.filter(username="adherent").exists())

        librarian = User.objects.create_user("biblio", password="Motdepasse@2026")
        librarian.groups.add(Group.objects.get(name=LIBRARIAN_GROUP))
        self.client.force_login(librarian)
        self.assertEqual(self.client.get(reverse("reader_list")).status_code, 403)
        self.assertEqual(self.client.get(reverse("admin_user_list")).status_code, 403)
        self.assertEqual(self.client.get(reverse("librarian_list")).status_code, 403)
        self.assertEqual(self.client.get(reverse("librarian_create")).status_code, 403)
        self.assertEqual(self.client.get(reverse("librarian_update", args=[librarian.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("librarian_delete", args=[librarian.pk])).status_code, 403)

    def test_admin_can_manage_librarians(self):
        admin = User.objects.create_superuser("chef", "c@test.com", "Motdepasse@2026")
        self.client.force_login(admin)

        self.assertEqual(self.client.get(reverse("librarian_list")).status_code, 200)
        response = self.client.post(reverse("librarian_create"), {
            "username": "biblio",
            "first_name": "Amina",
            "last_name": "Rami",
            "email": "amina@test.com",
            "password1": "Motdepasse@2026",
            "password2": "Motdepasse@2026",
        })
        self.assertRedirects(response, reverse("librarian_list"))
        librarian = User.objects.get(username="biblio")
        self.assertTrue(is_librarian(librarian))

        response = self.client.post(reverse("librarian_update", args=[librarian.pk]), {
            "first_name": "Amal",
            "last_name": "Rami",
            "email": "amal@test.com",
            "is_active": "on",
        })
        self.assertRedirects(response, reverse("librarian_list"))
        librarian.refresh_from_db()
        self.assertEqual(librarian.first_name, "Amal")

    def test_admin_can_change_roles_but_cannot_remove_or_demote_self(self):
        admin = User.objects.create_superuser("chef", "c@test.com", "Motdepasse@2026")
        visitor = User.objects.create_user("reader", password="Motdepasse@2026")
        self.client.force_login(admin)

        response = self.client.post(
            reverse("admin_user_update_role", args=[visitor.pk]),
            {"role": "librarian"},
        )
        self.assertRedirects(response, reverse("admin_user_list"))
        visitor.refresh_from_db()
        self.assertTrue(is_librarian(visitor))

        response = self.client.post(
            reverse("admin_user_update_role", args=[admin.pk]),
            {"role": "visitor"},
        )
        self.assertEqual(response.status_code, 200)
        admin.refresh_from_db()
        self.assertTrue(is_admin(admin))

        response = self.client.post(reverse("admin_user_remove", args=[admin.pk]))
        self.assertRedirects(response, reverse("admin_user_list"))
        admin.refresh_from_db()
        self.assertTrue(admin.is_active)

    def test_removing_user_with_loans_deactivates_account_and_preserves_history(self):
        admin = User.objects.create_superuser("chef", "c@test.com", "Motdepasse@2026")
        visitor = User.objects.create_user("reader", password="Motdepasse@2026")
        book = Book.objects.create(title="Livre emprunté", quantity=1, available_quantity=1)
        loan = borrow_book(visitor, book)
        self.client.force_login(admin)

        response = self.client.post(reverse("admin_user_remove", args=[visitor.pk]))

        self.assertRedirects(response, reverse("admin_user_list"))
        visitor.refresh_from_db()
        self.assertFalse(visitor.is_active)
        self.assertTrue(visitor.loans.filter(pk=loan.pk).exists())
