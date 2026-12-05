from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.permissions import LIBRARIAN_GROUP, READER_GROUP

from .isbn import is_valid_isbn
from .models import Author, Book, Category, Loan
from .services.book_importer import import_book, normalize_result, parse_publication_date, search_books
from .services.exceptions import BookAPIError, DuplicateBookError, ImportValidationError
from .services.loans import LoanError, borrow_book, refresh_overdue_statuses, return_loan

User = get_user_model()


def make_user(username, group):
    user = User.objects.create_user(username, f"{username}@test.com", "Motdepasse@123")
    user.groups.add(Group.objects.get(name=group))
    return user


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
    librarian_urls = [
        "librarian_dashboard", "manage_books", "book_create", "author_list", "category_list",
        "loan_list", "loan_create", "return_list", "overdue_list", "import_search", "reader_list",
    ]

    def test_anonymous_redirected_to_login(self):
        for name in self.librarian_urls:
            response = self.client.get(reverse(name))
            self.assertEqual(response.status_code, 302, name)
            self.assertIn("/connexion/", response["Location"])

    def test_reader_gets_403_on_librarian_pages(self):
        self.client.force_login(self.reader)
        for name in self.librarian_urls:
            self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)

    def test_reader_cannot_return_a_book(self):
        loan = borrow_book(self.reader, self.book)
        self.client.force_login(self.reader)
        response = self.client.post(reverse("loan_return", args=[loan.pk]))
        self.assertEqual(response.status_code, 403)
        loan.refresh_from_db()
        self.assertIsNone(loan.return_date)

    def test_librarian_can_access_pages(self):
        self.client.force_login(self.librarian)
        for name in self.librarian_urls:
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


class LibrarianFlowTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.librarian)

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
        self.assertRedirects(response, reverse("book_detail", args=[book.pk]))
        self.assertEqual(book.title, "Fluent Python (2e éd.)")  # modifié avant l'import
        again = self.client.post(reverse("import_preview", args=[0]), form)
        self.assertEqual(again.status_code, 200)  # doublon refusé
        self.assertEqual(Book.objects.count(), 2)

    def test_import_rejects_invalid_quantity_and_distinguishes_author_first_names(self):
        with self.assertRaises(ImportValidationError):
            import_book(self.import_data(quantity=0))
        import_book(self.import_data(isbn="", title="Histoire", authors=["Victor Hugo"]))
        other = import_book(self.import_data(isbn="", title="Histoire", authors=["Abel Hugo"]))
        self.assertEqual(other.authors.get().first_name, "Abel")
