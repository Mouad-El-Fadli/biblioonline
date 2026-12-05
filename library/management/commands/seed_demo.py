from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand
from django.utils import timezone

from accounts.models import Profile
from accounts.permissions import LIBRARIAN_GROUP, READER_GROUP
from library.models import Author, Book, Category, Loan
from library.services.book_importer import download_cover, search_books, split_author_name
from library.services.exceptions import BookAPIError
from library.services.loans import borrow_book, return_loan

User = get_user_model()
PASSWORD = "Biblio@2026"

BOOKS = [
    ("Les Misérables", "Victor Hugo", "Roman", None, 3, "Le grand roman de la misère et de la rédemption."),
    ("L'Étranger", "Albert Camus", "Roman", "9782070360024", 2, "Meursault, un homme indifférent face à son destin."),
    ("Le Pays des autres", "Leïla Slimani", "Roman", None, 2, "Saga familiale dans le Maroc des années 1950."),
    ("Clean Code", "Robert C. Martin", "Informatique", "9780132350884", 2, "Écrire du code propre et maintenable."),
    ("Effective Java", "Joshua Bloch", "Informatique", "9780134685991", 1, "Bonnes pratiques du langage Java."),
    ("Python Crash Course", "Eric Matthes", "Informatique", "9781593279288", 2, "Introduction pratique à Python."),
    ("Sapiens", "Yuval Noah Harari", "Histoire", None, 2, "Une brève histoire de l'humanité."),
    ("Cosmos", "Carl Sagan", "Sciences", None, 1, "Voyage à travers l'univers."),
    ("Une brève histoire du temps", "Stephen Hawking", "Sciences", None, 2, "Des origines de l'univers aux trous noirs."),
    ("Le Petit Prince", "Antoine de Saint-Exupéry", "Roman", None, 4, "Le conte poétique le plus lu au monde."),
]


class Command(BaseCommand):
    help = "Crée des données de démonstration : comptes, livres et emprunts."

    def handle(self, *args, **options):
        librarians, _ = Group.objects.get_or_create(name=LIBRARIAN_GROUP)
        readers, _ = Group.objects.get_or_create(name=READER_GROUP)

        accounts = [
            ("bibliothecaire", "Salma", "Bennani", librarians),
            ("lecteur1", "Youssef", "El Idrissi", readers),
            ("lecteur2", "Meryem", "Alaoui", readers),
        ]
        users = {}
        for username, first, last, group in accounts:
            user, created = User.objects.get_or_create(
                username=username,
                defaults={"first_name": first, "last_name": last, "email": f"{username}@biblio.test"},
            )
            if created:
                user.set_password(PASSWORD)
                user.save()
            user.groups.add(group)
            Profile.objects.get_or_create(user=user)
            users[username] = user

        books = {}
        for title, author_name, category_name, isbn, quantity, description in BOOKS:
            category, _ = Category.objects.get_or_create(name=category_name)
            first, last = split_author_name(author_name)
            author, _ = Author.objects.get_or_create(first_name=first, last_name=last)
            book, created = Book.objects.get_or_create(
                title=title,
                defaults={"isbn": isbn, "quantity": quantity, "available_quantity": quantity,
                          "category": category, "description": description},
            )
            if created:
                book.authors.add(author)
            if not book.cover and not book.cover_url:
                try:
                    results, _ = search_books(isbn or f"{title} {author_name}", "isbn" if isbn else "keyword")
                    cover_url = next((r["cover_url"] for r in results if r.get("cover_url")), "")
                    if cover_url:
                        book.cover_url = cover_url
                        cover = download_cover(cover_url, title)
                        if cover:
                            book.cover.save(cover[0], cover[1], save=False)
                        book.save(update_fields=["cover_url", "cover"])
                except BookAPIError:
                    pass
            books[title] = book

        if not Loan.objects.exists():
            today = timezone.localdate()
            borrow_book(users["lecteur1"], books["Clean Code"], days=14)
            late = borrow_book(users["lecteur1"], books["Python Crash Course"], days=14)
            Loan.objects.filter(pk=late.pk).update(
                borrow_date=today - timedelta(days=30), due_date=today - timedelta(days=16),
                status=Loan.Status.LATE,
            )
            done = borrow_book(users["lecteur2"], books["L'Étranger"], days=14)
            return_loan(done.pk)
            Loan.objects.filter(pk=done.pk).update(
                borrow_date=today - timedelta(days=20), due_date=today - timedelta(days=6),
                return_date=today - timedelta(days=8),
            )
            borrow_book(users["lecteur2"], books["Effective Java"], days=10)

        self.stdout.write(self.style.SUCCESS("Données de démonstration créées."))
        self.stdout.write(f"Comptes : bibliothecaire / lecteur1 / lecteur2 — mot de passe : {PASSWORD}")
