from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.permissions import LIBRARIAN_GROUP, READER_GROUP

from .isbn import is_valid_isbn
from .forms import BookForm
from .models import Author, Book, Category, Loan
from .services.book_importer import import_book, normalize_result, parse_publication_date, search_books
from .services.exceptions import BookAPIError, DuplicateBookError, ImportValidationError
from .services.loans import LoanError, borrow_book, refresh_overdue_statuses, return_loan

User = get_user_model()


def make_user(username, group):
    user = User.objects.create_user(username, f"{username}@test.com", "Motdepasse@123")
    user.groups.add(Group.objects.get(name=group))
    return user


class TemplateDocumentTests(TestCase):
    def test_every_template_is_a_standalone_html_document(self):
        template_root = Path(__file__).resolve().parent.parent / "templates"
        required_markup = (
            "<!DOCTYPE html>", "<html", "</html>", "<head>", "</head>", "<body", "</body>",
            'data-language="fr"', 'data-language="en"', 'data-language="ar"',
        )
        forbidden_tags = ("{% extends", "{% include", "{% block", "{% endblock")

        for template_path in sorted(template_root.rglob("*.html")):
            source = template_path.read_text(encoding="utf-8")
            with self.subTest(template=template_path.relative_to(template_root)):
                for markup in required_markup:
                    self.assertIn(markup, source)
                for tag in forbidden_tags:
                    self.assertNotIn(tag, source)

    def test_homepage_copy_is_marked_for_language_switching(self):
        response = self.client.get(reverse("home"))

        self.assertEqual(response.status_code, 200)
        for key in (
            "nav.login",
            "nav.register",
            "home.eyebrow",
            "home.hero_title",
            "home.description",
            "home.browse",
            "home.register",
            "home.resources",
            "home.authors",
            "home.categories",
            "home.latest_additions",
            "home.view_all",
            "home.empty_catalogue",
        ):
            with self.subTest(key=key):
                self.assertContains(response, f'data-i18n="{key}"')


class BaseTestCase(TestCase):
    def setUp(self):
        self.librarian = make_user("biblio", LIBRARIAN_GROUP)
        self.reader = make_user("lecteur", READER_GROUP)
        self.other_reader = make_user("autre", READER_GROUP)
        self.book = Book.objects.create(title="Clean Code", quantity=2, available_quantity=2)


class LoanRulesTests(BaseTestCase):
    def test_borrow_decreases_available_quantity(self):
        borrow_book(self.reader, self.book)
        self.book.refresh_from_db()
        self.assertEqual(self.book.available_quantity, 1)

    def test_borrow_redirects_to_pdf_when_book_has_one(self):
        self.book.pdf_file = "book_pdfs/test.pdf"
        self.book.save(update_fields=["pdf_file"])
        self.client.force_login(self.reader)

        response = self.client.post(reverse("borrow", args=[self.book.pk]))

        self.assertRedirects(
            response,
            reverse("book_pdf", args=[self.book.pk]),
            fetch_redirect_response=False,
        )

    def test_borrow_without_pdf_redirects_to_detail(self):
        self.client.force_login(self.reader)

        response = self.client.post(reverse("borrow", args=[self.book.pk]))

        self.assertRedirects(
            response,
            reverse("book_detail", args=[self.book.pk]),
            fetch_redirect_response=False,
        )

    def test_cannot_borrow_unavailable_book(self):
        Book.objects.filter(pk=self.book.pk).update(available_quantity=0)
        with self.assertRaises(LoanError):
            borrow_book(self.reader, self.book)
        self.assertEqual(Loan.objects.count(), 0)

    def test_cannot_borrow_same_book_twice(self):
        borrow_book(self.reader, self.book)
        with self.assertRaises(LoanError):
            borrow_book(self.reader, self.book)

    def test_return_increases_available_quantity(self):
        loan = borrow_book(self.reader, self.book)
        return_loan(loan.pk)
        self.book.refresh_from_db()
        loan.refresh_from_db()
        self.assertEqual(self.book.available_quantity, 2)
        self.assertEqual(loan.status, Loan.Status.RETURNED)
        self.assertIsNotNone(loan.return_date)

    def test_returned_loan_cannot_be_returned_twice(self):
        loan = borrow_book(self.reader, self.book)
        return_loan(loan.pk)
        with self.assertRaises(LoanError):
            return_loan(loan.pk)
        self.book.refresh_from_db()
        self.assertEqual(self.book.available_quantity, 2)  # pas de double incrément

    def test_available_quantity_never_negative(self):
        borrow_book(self.reader, self.book)
        borrow_book(self.other_reader, self.book)
        third = make_user("troisieme", READER_GROUP)
        with self.assertRaises(LoanError):
            borrow_book(third, self.book)
        self.book.refresh_from_db()
        self.assertEqual(self.book.available_quantity, 0)

    def test_overdue_detection(self):
        loan = borrow_book(self.reader, self.book)
        self.assertEqual(Loan.objects.overdue().count(), 0)
        Loan.objects.filter(pk=loan.pk).update(
            borrow_date=timezone.localdate() - timedelta(days=30),
            due_date=timezone.localdate() - timedelta(days=2),
        )
        loan.refresh_from_db()
        self.assertEqual(Loan.objects.overdue().count(), 1)
        self.assertEqual(loan.current_status, Loan.Status.LATE)
        self.assertEqual(loan.days_late, 2)
        self.assertEqual(refresh_overdue_statuses(), 1)
        loan.refresh_from_db()
        self.assertEqual(loan.status, Loan.Status.LATE)
        self.assertTrue(loan.stock_released)
        self.book.refresh_from_db()
        self.assertEqual(self.book.available_quantity, 2)
        self.assertEqual(refresh_overdue_statuses(), 0)
        self.book.refresh_from_db()
        self.assertEqual(self.book.available_quantity, 2)
        next_loan = borrow_book(self.other_reader, self.book)
        self.book.refresh_from_db()
        self.assertEqual(self.book.available_quantity, 1)
        return_loan(loan.pk)
        self.book.refresh_from_db()
        self.assertEqual(self.book.available_quantity, 1)
        return_loan(next_loan.pk)
        self.book.refresh_from_db()
        self.assertEqual(self.book.available_quantity, 2)

    def test_returned_loan_is_never_overdue(self):
        loan = borrow_book(self.reader, self.book)
        return_loan(loan.pk)
        Loan.objects.filter(pk=loan.pk).update(
            borrow_date=timezone.localdate() - timedelta(days=30),
            due_date=timezone.localdate() - timedelta(days=2),
        )
        self.assertEqual(Loan.objects.overdue().count(), 0)

    def test_inactive_user_cannot_borrow(self):
        self.reader.is_active = False
        self.reader.save(update_fields=["is_active"])
        with self.assertRaises(LoanError):
            borrow_book(self.reader, self.book)

    def test_librarian_cannot_self_borrow_via_borrow_view(self):
        self.client.force_login(self.librarian)
        response = self.client.post(reverse("borrow", args=[self.book.pk]))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Loan.objects.count(), 0)


class PermissionTests(BaseTestCase):
    admin_urls = [
        "admin_dashboard", "admin_book_reviews", "admin_user_list", "manage_books",
        "author_list", "category_list", "loan_list", "loan_create", "return_list",
        "overdue_list", "reader_list",
    ]
    librarian_urls = [
        "librarian_dashboard", "librarian_submissions", "book_create", "import_search",
    ]

    def test_anonymous_redirected_to_login(self):
        for name in self.admin_urls + self.librarian_urls:
            response = self.client.get(reverse(name))
            self.assertEqual(response.status_code, 302, name)
            self.assertIn("/connexion/", response["Location"])

    def test_reader_cannot_access_staff_pages(self):
        self.client.force_login(self.reader)
        for name in self.admin_urls + self.librarian_urls:
            self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)
        self.assertEqual(self.client.get(reverse("my_loans")).status_code, 200)

    def test_reader_cannot_return_a_book(self):
        loan = borrow_book(self.reader, self.book)
        self.client.force_login(self.reader)
        response = self.client.post(reverse("loan_return", args=[loan.pk]))
        self.assertEqual(response.status_code, 403)
        loan.refresh_from_db()
        self.assertIsNone(loan.return_date)

    def test_reader_can_close_own_loan_and_restore_stock(self):
        loan = borrow_book(self.reader, self.book)
        self.client.force_login(self.reader)

        page = self.client.get(reverse("my_loans"))
        self.assertContains(page, 'data-i18n="loan.cancel_action"')
        response = self.client.post(reverse("my_loan_return", args=[loan.pk]))

        self.assertRedirects(response, reverse("my_loans"))
        loan.refresh_from_db()
        self.book.refresh_from_db()
        self.assertEqual(loan.status, Loan.Status.RETURNED)
        self.assertIsNotNone(loan.return_date)
        self.assertTrue(loan.stock_released)
        self.assertEqual(self.book.available_quantity, 2)

    def test_reader_cannot_close_another_readers_loan(self):
        loan = borrow_book(self.other_reader, self.book)
        self.client.force_login(self.reader)

        response = self.client.post(reverse("my_loan_return", args=[loan.pk]))

        self.assertEqual(response.status_code, 404)
        loan.refresh_from_db()
        self.book.refresh_from_db()
        self.assertIsNone(loan.return_date)
        self.assertEqual(self.book.available_quantity, 1)

    def test_librarian_can_submit_books_but_cannot_manage_library(self):
        self.client.force_login(self.librarian)
        for name in self.librarian_urls:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        for name in self.admin_urls:
            self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)
        for name in ("my_loans", "my_history", "my_overdue"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)

    def test_admin_has_full_access_and_separate_dashboard(self):
        admin = User.objects.create_superuser("admin", "admin@test.com", "Motdepasse@123")
        self.client.force_login(admin)
        response = self.client.get(reverse("admin_dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "library/admin_dashboard.html")
        self.assertContains(response, "Administrateur")
        self.assertContains(response, "Administration")
        self.assertContains(response, reverse("admin_dashboard"))
        for name in self.admin_urls + self.librarian_urls:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)

    def test_reader_sees_only_own_loans(self):
        borrow_book(self.reader, self.book)
        other_book = Book.objects.create(title="Autre livre", quantity=1, available_quantity=1)
        borrow_book(self.other_reader, other_book)
        self.client.force_login(self.reader)
        response = self.client.get(reverse("my_history"))
        titles = [loan.book.title for loan in response.context["page_obj"]]
        self.assertEqual(titles, ["Clean Code"])

    def test_dashboard_redirects_by_role(self):
        self.client.force_login(self.reader)
        self.assertRedirects(self.client.get(reverse("dashboard")), reverse("reader_dashboard"))
        self.client.force_login(self.librarian)
        self.assertRedirects(self.client.get(reverse("dashboard")), reverse("librarian_dashboard"))
        admin = User.objects.create_superuser("root", "root@test.com", "Motdepasse@123")
        self.client.force_login(admin)
        self.assertRedirects(self.client.get(reverse("dashboard")), reverse("admin_dashboard"))


class LibrarianSubmissionTests(BaseTestCase):
    def test_librarian_can_type_author_category_and_upload_private_pdf(self):
        storage = Book._meta.get_field("pdf_file").storage
        original_location = storage._location
        existing_author = Author.objects.create(first_name="Jane", last_name="Austen")
        existing_category = Category.objects.create(name="Classique")
        pdf_content = b"%PDF-1.4\nsample book content"

        with TemporaryDirectory() as upload_dir:
            storage._location = upload_dir
            storage.__dict__.pop("location", None)
            try:
                self.client.force_login(self.librarian)
                form_page = self.client.get(reverse("book_create"))
                self.assertContains(form_page, 'name="author_names"')
                self.assertContains(form_page, 'name="category_name"')
                self.assertContains(form_page, 'name="pdf_file"')
                response = self.client.post(
                    reverse("book_create"),
                    {
                        "title": "Livre numérique",
                        "author_names": "JANE AUSTEN, Toni Morrison",
                        "category_name": "classique",
                        "resource_type": Book.ResourceType.DIGITAL,
                        "quantity": 1,
                        "pdf_file": SimpleUploadedFile(
                            "livre.pdf", pdf_content, content_type="application/pdf"
                        ),
                    },
                )
                book = Book.objects.get(title="Livre numérique")
                self.assertRedirects(response, reverse("librarian_submissions"))
                self.assertEqual(book.review_status, Book.ReviewStatus.PENDING)
                self.assertEqual(book.category, existing_category)
                self.assertEqual(
                    set(book.authors.values_list("pk", flat=True)),
                    {
                        existing_author.pk,
                        Author.objects.get(last_name="Morrison").pk,
                    },
                )
                self.assertTrue(storage.exists(book.pdf_file.name))
                self.assertEqual(
                    self.client.get(f"/media/{book.pdf_file.name}").status_code,
                    404,
                )

                self.client.force_login(self.reader)
                self.assertEqual(
                    self.client.get(reverse("book_pdf", args=[book.pk])).status_code,
                    404,
                )

                admin = User.objects.create_superuser(
                    "pdf_admin", "pdf-admin@test.com", "Motdepasse@123"
                )
                self.client.force_login(admin)
                pending_pdf = self.client.get(reverse("book_pdf", args=[book.pk]))
                self.assertEqual(pending_pdf.status_code, 200)
                self.assertEqual(b"".join(pending_pdf.streaming_content), pdf_content)
                self.client.post(
                    reverse("admin_book_review_action", args=[book.pk]),
                    {"decision": Book.ReviewStatus.APPROVED},
                )

                self.client.force_login(self.reader)
                approved_pdf = self.client.get(reverse("book_pdf", args=[book.pk]))
                self.assertEqual(approved_pdf.status_code, 200)
                self.assertEqual(approved_pdf["Content-Type"], "application/pdf")
                self.assertEqual(b"".join(approved_pdf.streaming_content), pdf_content)
                self.client.force_login(self.librarian)
                self.assertEqual(
                    self.client.get(reverse("book_pdf", args=[book.pk])).status_code,
                    403,
                )
            finally:
                storage._location = original_location
                storage.__dict__.pop("location", None)

    def test_book_form_rejects_non_pdf_uploads(self):
        form = BookForm(
            data={
                "title": "Fichier incorrect",
                "resource_type": Book.ResourceType.DIGITAL,
                "quantity": 1,
            },
            files={
                "pdf_file": SimpleUploadedFile(
                    "not-a-book.pdf", b"not a pdf", content_type="application/pdf"
                )
            },
        )

        self.assertFalse(form.is_valid())
        self.assertIn("pdf_file", form.errors)

    def test_librarian_submission_is_pending_and_hidden_until_approved(self):
        self.client.force_login(self.librarian)
        response = self.client.post(
            reverse("book_create"),
            {"title": "Soumission en attente", "resource_type": "physical", "quantity": 1},
        )
        book = Book.objects.get(title="Soumission en attente")
        self.assertRedirects(response, reverse("librarian_submissions"))
        self.assertEqual(book.review_status, Book.ReviewStatus.PENDING)
        self.assertEqual(
            self.client.get(reverse("catalogue")).context["page_obj"].paginator.count,
            1,
        )
        self.assertEqual(self.client.get(reverse("book_detail", args=[book.pk])).status_code, 404)

        admin = User.objects.create_superuser("admin", "admin@test.com", "Motdepasse@123")
        self.client.force_login(admin)
        response = self.client.post(
            reverse("admin_book_review_action", args=[book.pk]),
            {"decision": Book.ReviewStatus.APPROVED},
        )
        self.assertRedirects(response, reverse("admin_book_reviews"))
        book.refresh_from_db()
        self.assertEqual(book.review_status, Book.ReviewStatus.APPROVED)
        self.assertEqual(
            self.client.get(reverse("catalogue")).context["page_obj"].paginator.count,
            2,
        )
        self.assertEqual(self.client.get(reverse("book_detail", args=[book.pk])).status_code, 200)

    def test_rejected_submission_is_retained_and_stays_hidden(self):
        book = Book.objects.create(
            title="Livre refusé",
            quantity=1,
            available_quantity=1,
            submitted_by=self.librarian,
            review_status=Book.ReviewStatus.PENDING,
        )
        admin = User.objects.create_superuser("admin", "admin@test.com", "Motdepasse@123")
        self.client.force_login(admin)
        self.client.post(
            reverse("admin_book_review_action", args=[book.pk]),
            {"decision": Book.ReviewStatus.REJECTED, "rejection_reason": "ISBN à vérifier"},
        )
        book.refresh_from_db()
        self.assertEqual(book.review_status, Book.ReviewStatus.REJECTED)
        self.assertEqual(book.rejection_reason, "ISBN à vérifier")
        self.assertTrue(Book.objects.filter(pk=book.pk).exists())
        self.assertEqual(
            self.client.get(reverse("catalogue")).context["page_obj"].paginator.count,
            1,
        )
        self.client.force_login(self.librarian)
        response = self.client.get(reverse("librarian_submissions"))
        self.assertContains(response, "ISBN à vérifier")


class AdminFlowTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.admin = User.objects.create_superuser("admin", "admin@test.com", "Motdepasse@123")
        self.client.force_login(self.admin)

    def test_book_management_has_an_explicit_view_action(self):
        response = self.client.get(reverse("manage_books"))
        detail_url = reverse("book_detail", args=[self.book.pk])
        self.assertContains(
            response,
            f'href="{detail_url}" class="btn btn-sm btn-outline-biblio" title="Voir le livre"',
        )
        self.assertContains(response, f'aria-label="Voir {self.book.title}"')
        self.assertContains(response, 'class="bi bi-eye"')

    def test_pages_use_route_specific_templates(self):
        author = Author.objects.create(first_name="Victor", last_name="Hugo")
        category = Category.objects.create(name="Roman")
        pages = [
            ("manage_books", (), "library/book_list.html"),
            ("book_create", (), "library/book_create.html"),
            ("book_update", (self.book.pk,), "library/book_update.html"),
            ("book_delete", (self.book.pk,), "library/book_delete.html"),
            ("author_list", (), "library/author_list.html"),
            ("author_create", (), "library/author_create.html"),
            ("author_update", (author.pk,), "library/author_update.html"),
            ("author_delete", (author.pk,), "library/author_delete.html"),
            ("category_list", (), "library/category_list.html"),
            ("category_create", (), "library/category_create.html"),
            ("category_update", (category.pk,), "library/category_update.html"),
            ("category_delete", (category.pk,), "library/category_delete.html"),
            ("loan_list", (), "library/loan_list.html"),
            ("return_list", (), "library/return_list.html"),
            ("overdue_list", (), "library/overdue_list.html"),
            ("loan_create", (), "library/loan_create.html"),
            ("import_search", (), "library/import_search.html"),
            ("admin_book_reviews", (), "library/admin_book_reviews.html"),
            ("admin_user_list", (), "accounts/admin_user_list.html"),
        ]
        for route_name, args, template_name in pages:
            with self.subTest(route=route_name):
                response = self.client.get(reverse(route_name, args=args))
                self.assertEqual(response.status_code, 200, route_name)
                self.assertTemplateUsed(response, template_name)
                self.assertContains(response, "<!DOCTYPE html>")
                self.assertContains(response, 'data-language="ar"')

        session = self.client.session
        session["import_results"] = [{
            "title": "Test", "authors": [], "description": "", "isbn": "",
            "publication_date": "", "publisher": "", "categories": [],
            "cover_url": "", "preview_link": "", "source": "Test",
        }]
        session.save()
        response = self.client.get(reverse("import_preview", args=[0]))
        self.assertEqual(response.status_code, 200, "import_preview")
        self.assertTemplateUsed(response, "library/import_preview.html")
        self.assertContains(response, "<!DOCTYPE html>")
        self.assertContains(response, 'data-language="ar"')

        self.client.force_login(self.reader)
        reader_pages = [
            ("reader_dashboard", "library/reader_dashboard.html"),
            ("my_loans", "library/my_loans.html"),
            ("my_history", "library/my_history.html"),
            ("my_overdue", "library/my_overdue.html"),
        ]
        for route_name, template_name in reader_pages:
            with self.subTest(route=route_name):
                response = self.client.get(reverse(route_name))
                self.assertEqual(response.status_code, 200)
                self.assertTemplateUsed(response, template_name)
                self.assertContains(response, "<!DOCTYPE html>")
                self.assertContains(response, 'data-language="ar"')

    def test_create_loan_and_return_through_views(self):
        response = self.client.post(reverse("loan_create"), {"reader": self.reader.pk, "book": self.book.pk, "days": 14})
        self.assertRedirects(response, reverse("loan_list"))
        loan = Loan.objects.get()
        self.client.post(reverse("loan_return", args=[loan.pk]))
        loan.refresh_from_db()
        self.assertEqual(loan.status, Loan.Status.RETURNED)

    def test_book_crud(self):
        data = {"title": "Nouveau", "resource_type": "physical", "quantity": 3}
        response = self.client.post(reverse("book_create"), data)
        book = Book.objects.get(title="Nouveau")
        self.assertRedirects(response, reverse("book_detail", args=[book.pk]))
        self.assertEqual(book.available_quantity, 3)
        data["quantity"] = 5
        self.client.post(reverse("book_update", args=[book.pk]), data)
        book.refresh_from_db()
        self.assertEqual(book.available_quantity, 5)
        data["quantity"] = 3
        self.client.post(reverse("book_update", args=[book.pk]), data)
        book.refresh_from_db()
        self.assertEqual(book.quantity, 3)
        self.assertEqual(book.available_quantity, 3)
        self.client.post(reverse("book_delete", args=[book.pk]))
        self.assertFalse(Book.objects.filter(pk=book.pk).exists())

    def test_quantity_cannot_go_below_borrowed_copies(self):
        borrow_book(self.reader, self.book)
        borrow_book(self.other_reader, self.book)
        data = {"title": "Clean Code", "resource_type": "physical", "quantity": 1}
        response = self.client.post(reverse("book_update", args=[self.book.pk]), data)
        self.assertEqual(response.status_code, 200)  # formulaire réaffiché avec erreur
        self.book.refresh_from_db()
        self.assertEqual(self.book.quantity, 2)

    def test_cannot_delete_book_with_loans(self):
        borrow_book(self.reader, self.book)
        self.client.post(reverse("book_delete", args=[self.book.pk]))
        self.assertTrue(Book.objects.filter(pk=self.book.pk).exists())

    def test_author_and_category_crud(self):
        self.client.post(reverse("author_create"), {"first_name": "Victor", "last_name": "Hugo", "biography": ""})
        self.client.post(reverse("category_create"), {"name": "Roman", "description": ""})
        self.assertEqual(Author.objects.count(), 1)
        self.assertEqual(Category.objects.count(), 1)
        self.client.post(reverse("author_delete", args=[Author.objects.get().pk]))
        self.assertEqual(Author.objects.count(), 0)


class CatalogueTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        category = Category.objects.create(name="Informatique")
        for i in range(10):
            Book.objects.create(title=f"Python volume {i}", quantity=1, available_quantity=1, category=category)

    def test_book_cards_link_to_the_complete_detail_page(self):
        book = Book.objects.get(title="Python volume 0")
        detail_url = reverse("book_detail", args=[book.pk])
        response = self.client.get(reverse("catalogue"))
        self.assertContains(response, f'href="{detail_url}" class="book-card-link"')
        self.assertContains(response, f'aria-label="Voir les informations de {book.title}"')

    def test_detail_page_displays_book_information(self):
        book = Book.objects.get(title="Python volume 0")
        book.description = "Guide pratique pour apprendre Python."
        book.publisher = "Éditions Exemple"
        book.save()
        response = self.client.get(reverse("book_detail", args=[book.pk]))
        self.assertContains(response, book.title)
        self.assertContains(response, book.description)
        self.assertContains(response, book.publisher)
        self.assertContains(response, "Description")
        self.assertContains(response, 'data-i18n="book.read_book"')
        self.assertContains(response, 'data-i18n="book.read_here"')
        self.assertContains(response, 'data-i18n="book.open_new_page"')
        self.assertContains(response, 'data-i18n="book.no_digital_copy"')
        self.assertContains(response, 'disabled aria-disabled="true"')

    def test_catalogue_releases_expired_loan_to_stock(self):
        loan = borrow_book(self.reader, self.book)
        Loan.objects.filter(pk=loan.pk).update(
            borrow_date=timezone.localdate() - timedelta(days=30),
            due_date=timezone.localdate() - timedelta(days=1),
        )

        response = self.client.get(reverse("catalogue"))

        self.assertEqual(response.status_code, 200)
        loan.refresh_from_db()
        self.book.refresh_from_db()
        self.assertEqual(loan.status, Loan.Status.LATE)
        self.assertTrue(loan.stock_released)
        self.assertEqual(self.book.available_quantity, 2)

    def test_detail_page_offers_pdf_and_preview_read_options(self):
        book = Book.objects.get(title="Python volume 0")
        book.preview_link = "https://example.com/preview"
        book.pdf_file = "book_pdfs/test.pdf"
        book.save(update_fields=["preview_link", "pdf_file"])

        self.client.force_login(self.reader)
        response = self.client.get(reverse("book_detail", args=[book.pk]))

        self.assertContains(response, "Options de lecture")
        self.assertContains(response, "Lire le livre")
        self.assertContains(response, "Lire dans cette page")
        self.assertContains(response, "Ouvrir dans une nouvelle page")
        self.assertContains(response, "Ouvrir l’aperçu dans une nouvelle page")
        self.assertContains(response, "data-open-book-reader")

    def test_catalogue_uses_category_chips_without_category_cards(self):
        response = self.client.get(reverse("catalogue"))
        self.assertContains(response, 'class="category-chips"')
        self.assertNotContains(response, "category-grid")

    def test_pagination_8_per_page_and_keeps_filters(self):
        response = self.client.get(reverse("catalogue"), {"q": "Python"})
        self.assertEqual(len(response.context["page_obj"]), 8)
        self.assertContains(response, "q=Python")  # les filtres restent dans les liens de page
        page2 = self.client.get(reverse("catalogue"), {"q": "Python", "page": 2})
        self.assertEqual(len(page2.context["page_obj"]), 2)

    def test_search_by_author_category_isbn(self):
        book = Book.objects.create(title="Les Misérables", isbn="9782070360024", quantity=1, available_quantity=1)
        book.authors.add(Author.objects.create(first_name="Victor", last_name="Hugo"))
        self.assertEqual(self.client.get(reverse("catalogue"), {"q": "Hugo"}).context["page_obj"].paginator.count, 1)
        self.assertEqual(self.client.get(reverse("catalogue"), {"q": "978-2-07-036002-4"}).context["page_obj"].paginator.count, 1)
        self.assertEqual(self.client.get(reverse("catalogue"), {"q": "Informatique"}).context["page_obj"].paginator.count, 10)

    def test_availability_filter(self):
        Book.objects.filter(title="Python volume 0").update(available_quantity=0)
        response = self.client.get(reverse("catalogue"), {"availability": "unavailable"})
        self.assertEqual(response.context["page_obj"].paginator.count, 1)


RAW_RESULT = {
    "title": "Fluent Python", "authors": ["Luciano Ramalho"], "description": "Python avancé",
    "isbns": ["1491946008", "9781491946008"], "published": "2015-08", "publisher": "O'Reilly",
    "categories": ["Computers"], "cover_url": "http://example.com/c.jpg", "preview_link": "http://example.com/p",
    "source": "Google Books",
}


class ImporterTests(BaseTestCase):
    def test_isbn_validation(self):
        self.assertTrue(is_valid_isbn("978-0-13-468599-1"))
        self.assertTrue(is_valid_isbn("0306406152"))
        self.assertFalse(is_valid_isbn("1234567890123"))
        self.assertFalse(is_valid_isbn("abc"))

    def test_parse_publication_date(self):
        self.assertEqual(str(parse_publication_date("2019")), "2019-01-01")
        self.assertEqual(str(parse_publication_date("2019-05")), "2019-05-01")
        self.assertEqual(str(parse_publication_date("May 12, 2019")), "2019-01-01")
        self.assertIsNone(parse_publication_date(""))

    def test_normalize_result_prefers_isbn13_and_https(self):
        result = normalize_result(RAW_RESULT)
        self.assertEqual(result["isbn"], "9781491946008")
        self.assertEqual(result["publication_date"], "2015-08-01")
        self.assertTrue(result["cover_url"].startswith("https://"))
        self.assertIsNone(normalize_result({"title": ""}))

    @patch("library.services.book_importer.search_google_books")
    def test_search_does_not_save_anything(self, mock_google):
        mock_google.return_value = [RAW_RESULT]
        results, notes = search_books("python")
        self.assertEqual(len(results), 1)
        self.assertEqual(Book.objects.filter(title="Fluent Python").count(), 0)

    @patch("library.services.book_importer.search_open_library")
    @patch("library.services.book_importer.search_google_books", side_effect=BookAPIError("quota"))
    def test_fallback_to_open_library(self, mock_google, mock_ol):
        mock_ol.return_value = [dict(RAW_RESULT, source="Open Library")]
        results, notes = search_books("python")
        self.assertEqual(results[0]["source"], "Open Library")
        self.assertTrue(notes)

    def test_invalid_isbn_search_rejected(self):
        with self.assertRaises(BookAPIError):
            search_books("1234567890123", search_type="isbn")

    def import_data(self, **overrides):
        data = {
            "title": "Fluent Python", "authors": ["Luciano Ramalho"], "description": "", "isbn": "9781491946008",
            "publication_date": None, "publisher": "", "category": "Informatique", "cover_url": "",
            "preview_link": "", "resource_type": "physical", "quantity": 1,
        }
        data.update(overrides)
        return data

    def test_import_creates_book_author_category(self):
        book = import_book(self.import_data())
        self.assertEqual(book.quantity, 1)
        self.assertEqual(book.available_quantity, 1)
        self.assertEqual(book.authors.get().last_name, "Ramalho")
        self.assertEqual(book.category.name, "Informatique")

    def test_import_reuses_existing_author_and_category(self):
        import_book(self.import_data())
        import_book(self.import_data(title="Autre livre", isbn="9780134685991"))
        self.assertEqual(Author.objects.filter(last_name="Ramalho").count(), 1)
        self.assertEqual(Category.objects.filter(name="Informatique").count(), 1)

    def test_duplicate_detected_by_isbn(self):
        import_book(self.import_data())
        with self.assertRaises(DuplicateBookError):
            import_book(self.import_data(title="Titre différent"))

    def test_duplicate_detected_by_title_and_author_without_isbn(self):
        import_book(self.import_data(isbn=""))
        with self.assertRaises(DuplicateBookError):
            import_book(self.import_data(isbn="", title="fluent python"))
        self.assertEqual(Book.objects.filter(title__iexact="fluent python").count(), 1)

    def test_import_through_views(self):
        self.client.force_login(self.librarian)
        with patch("library.views.search_books", return_value=([normalize_result(RAW_RESULT)], [])):
            response = self.client.get(reverse("import_search"), {"query": "python", "search_type": "keyword", "source": "google"})
        self.assertContains(response, "Fluent Python")
        self.assertEqual(Book.objects.filter(title="Fluent Python").count(), 0)  # pas d'enregistrement automatique
        form = {
            "title": "Fluent Python (2e éd.)", "authors": "Luciano Ramalho", "isbn": "9781491946008",
            "category": "Informatique", "resource_type": "physical", "quantity": 1,
        }
        response = self.client.post(reverse("import_preview", args=[0]), form)
        book = Book.objects.get(isbn="9781491946008")
        self.assertRedirects(response, reverse("librarian_submissions"))
        self.assertEqual(book.title, "Fluent Python (2e éd.)")  # modifié avant l'import
        self.assertEqual(book.review_status, Book.ReviewStatus.PENDING)
        self.assertEqual(book.submitted_by, self.librarian)
        self.assertEqual(self.client.get(reverse("book_detail", args=[book.pk])).status_code, 404)
        again = self.client.post(reverse("import_preview", args=[0]), form)
        self.assertEqual(again.status_code, 200)  # doublon refusé
        self.assertEqual(Book.objects.count(), 2)

    def test_admin_import_is_approved_on_creation(self):
        admin = User.objects.create_superuser("admin", "admin@test.com", "Motdepasse@123")
        self.client.force_login(admin)
        session = self.client.session
        session["import_results"] = [normalize_result(RAW_RESULT)]
        session.save()

        response = self.client.post(
            reverse("import_preview", args=[0]),
            {
                "title": "Fluent Python",
                "authors": "Luciano Ramalho",
                "isbn": "9781491946008",
                "category": "Informatique",
                "resource_type": "physical",
                "quantity": 1,
            },
        )

        book = Book.objects.get(isbn="9781491946008")
        self.assertRedirects(response, reverse("book_detail", args=[book.pk]))
        self.assertEqual(book.review_status, Book.ReviewStatus.APPROVED)
        self.assertEqual(book.submitted_by, admin)
        self.assertEqual(book.reviewed_by, admin)
        self.assertIsNotNone(book.reviewed_at)

    def test_import_rejects_invalid_quantity_and_distinguishes_author_first_names(self):
        with self.assertRaises(ImportValidationError):
            import_book(self.import_data(quantity=0))
        import_book(self.import_data(isbn="", title="Histoire", authors=["Victor Hugo"]))
        other = import_book(self.import_data(isbn="", title="Histoire", authors=["Abel Hugo"]))
        self.assertEqual(other.authors.get().first_name, "Abel")
