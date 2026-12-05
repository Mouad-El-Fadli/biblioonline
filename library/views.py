from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.messages.views import SuccessMessageMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.db.models.deletion import ProtectedError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, DeleteView, ListView, UpdateView

from accounts.permissions import READER_GROUP, LibrarianRequiredMixin, is_librarian, librarian_required

from .forms import AuthorForm, BookForm, CategoryForm, ImportBookForm, ImportSearchForm, LoanForm
from .isbn import normalize_isbn
from .models import Author, Book, Category, Loan
from .services.book_importer import import_book, search_books
from .services.exceptions import BookAPIError, DuplicateBookError, ImportValidationError
from .services.loans import LoanError, borrow_book, refresh_overdue_statuses, return_loan

User = get_user_model()
CATALOGUE_PAGE_SIZE = 8
IMPORT_SESSION_KEY = "import_results"


def paginate(request, queryset, per_page=10):
    return Paginator(queryset, per_page).get_page(request.GET.get("page"))


def book_queryset():
    return Book.objects.select_related("category").prefetch_related("authors")


# ======================================================== pages publiques

def home(request):
    context = {
        "recent_books": book_queryset().order_by("-created_at")[:4],
        "total_books": Book.objects.count(),
        "total_authors": Author.objects.count(),
        "total_categories": Category.objects.count(),
    }
    return render(request, "home.html", context)


def catalogue(request):
    """Catalogue : recherche, filtres et pagination (8 livres par page)."""
    books = book_queryset()
    q = request.GET.get("q", "").strip()
    category = request.GET.get("category", "")
    resource_type = request.GET.get("type", "")
    availability = request.GET.get("availability", "")

    if q:
        search = (
            Q(title__icontains=q) | Q(description__icontains=q) | Q(publisher__icontains=q)
            | Q(authors__first_name__icontains=q) | Q(authors__last_name__icontains=q)
            | Q(category__name__icontains=q)
        )
        isbn_part = normalize_isbn(q)
        if isbn_part:
            search |= Q(isbn__icontains=isbn_part)
        books = books.filter(search).distinct()
    if category.isdigit():
        books = books.filter(category_id=category)
    if resource_type in Book.ResourceType.values:
        books = books.filter(resource_type=resource_type)
    if availability == "available":
        books = books.filter(available_quantity__gt=0)
    elif availability == "unavailable":
        books = books.filter(available_quantity=0)

    context = {
        "page_obj": paginate(request, books, CATALOGUE_PAGE_SIZE),
        "categories": Category.objects.all(),
        "resource_types": Book.ResourceType.choices,
        "q": q, "selected_category": category,
        "selected_type": resource_type, "selected_availability": availability,
    }
    return render(request, "library/catalogue.html", context)


# def book_detail(request, pk):
#     book = get_object_or_404(book_queryset(), pk=pk)
#     context = {"book": book}
#     if is_librarian(request.user):
#         context["active_loans"] = book.loans.active().select_related("user")
#     return render(request, "library/book_detail.html", context)


def book_detail(request, pk):
    book = get_object_or_404(book_queryset(), pk=pk)
    context = {"book": book}
    if is_librarian(request.user):
        context["active_loans"] = book.loans.active().select_related("user")
    elif request.user.is_authenticated:
        context["my_active_loan"] = book.loans.active().filter(user=request.user).first()
    return render(request, "library/book_detail.html", context)


@login_required
@require_POST
def borrow(request, pk):
    """Un lecteur emprunte un livre pour 14 jours."""
    if is_librarian(request.user):
        raise PermissionDenied
    book = get_object_or_404(Book, pk=pk)
    try:
        loan = borrow_book(request.user, book)
    except LoanError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"Emprunt confirmé : à rendre avant le {loan.due_date:%d/%m/%Y}.")
    return redirect("book_detail", pk=pk)








# ======================================================== tableaux de bord

@login_required
def dashboard(request):
    """Redirige chacun vers son tableau de bord selon son rôle."""
    return redirect("librarian_dashboard" if is_librarian(request.user) else "reader_dashboard")


@librarian_required
def librarian_dashboard(request):
    refresh_overdue_statuses()
    stats = [
        {"label": "Total des ressources", "value": Book.objects.count(), "icon": "bi-collection"},
        {"label": "Ressources disponibles", "value": Book.objects.filter(available_quantity__gt=0).count(), "icon": "bi-check2-circle"},
        {"label": "Emprunts actifs", "value": Loan.objects.active().count(), "icon": "bi-arrow-left-right"},
        {"label": "Emprunts en retard", "value": Loan.objects.overdue().count(), "icon": "bi-exclamation-triangle", "alert": True},
        {"label": "Adhérents", "value": User.objects.filter(groups__name=READER_GROUP).count(), "icon": "bi-people"},
    ]
    context = {
        "stats": stats,
        "recent_books": book_queryset().order_by("-created_at")[:4],
        "overdue_loans": Loan.objects.overdue().select_related("user", "book").order_by("due_date")[:5],
        "recent_loans": Loan.objects.select_related("user", "book")[:5],
    }
    return render(request, "library/librarian_dashboard.html", context)


@login_required
def reader_dashboard(request):
    loans = Loan.objects.filter(user=request.user)
    active = loans.active().select_related("book").order_by("due_date")
    stats = [
        {"label": "Emprunts en cours", "value": active.count(), "icon": "bi-book"},
        {"label": "En retard", "value": loans.overdue().count(), "icon": "bi-exclamation-triangle", "alert": True},
        {"label": "Livres déjà empruntés", "value": loans.count(), "icon": "bi-clock-history"},
    ]
    context = {
        "stats": stats,
        "active_loans": active[:5],
        "next_due": active.first(),
        "recent_books": book_queryset().order_by("-created_at")[:4],
    }
    return render(request, "library/reader_dashboard.html", context)


# ======================================================== gestion des livres

@librarian_required
def manage_books(request):
    books = book_queryset()
    q = request.GET.get("q", "").strip()
    if q:
        books = books.filter(
            Q(title__icontains=q) | Q(authors__last_name__icontains=q) | Q(isbn__icontains=normalize_isbn(q) or q)
        ).distinct()
    return render(request, "library/book_manage.html", {"page_obj": paginate(request, books, 10), "q": q})


@librarian_required
def book_create(request):
    form = BookForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        book = form.save()
        messages.success(request, f"Le livre « {book.title} » a été ajouté.")
        return redirect("book_detail", pk=book.pk)
    return render(request, "library/book_form.html", {"form": form, "page_title": "Ajouter un livre"})


@librarian_required
def book_update(request, pk):
    book = get_object_or_404(Book, pk=pk)
    form = BookForm(request.POST or None, request.FILES or None, instance=book)
    if request.method == "POST" and form.is_valid():
        try:
            form.save()
        except ValidationError as error:
            form.add_error("quantity", error)
        else:
            messages.success(request, "Le livre a été modifié.")
            return redirect("book_detail", pk=book.pk)
    return render(request, "library/book_form.html", {"form": form, "page_title": "Modifier le livre", "book": book})


@librarian_required
def book_delete(request, pk):
    book = get_object_or_404(Book, pk=pk)
    if request.method == "POST":
        try:
            book.delete()
        except ProtectedError:
            messages.error(request, "Impossible de supprimer ce livre : il possède un historique d'emprunts.")
            return redirect("book_detail", pk=pk)
        messages.success(request, "Le livre a été supprimé.")
        return redirect("manage_books")
    return render(request, "library/book_confirm_delete.html", {"book": book})


# ======================================================== auteurs et catégories

class DeleteMessageMixin:
    success_message = ""

    def form_valid(self, form):
        messages.success(self.request, self.success_message)
        return super().form_valid(form)


class AuthorListView(LibrarianRequiredMixin, ListView):
    template_name = "library/author_list.html"
    context_object_name = "authors"
    paginate_by = 10

    def get_queryset(self):
        authors = Author.objects.annotate(book_count=Count("books")).order_by("last_name", "first_name")
        q = self.request.GET.get("q", "").strip()
        if q:
            authors = authors.filter(Q(first_name__icontains=q) | Q(last_name__icontains=q))
        return authors


class AuthorCreateView(LibrarianRequiredMixin, SuccessMessageMixin, CreateView):
    model = Author
    form_class = AuthorForm
    template_name = "library/crud_form.html"
    success_url = reverse_lazy("author_list")
    success_message = "L'auteur a été ajouté."
    extra_context = {"page_title": "Ajouter un auteur", "back_url": reverse_lazy("author_list")}


class AuthorUpdateView(LibrarianRequiredMixin, SuccessMessageMixin, UpdateView):
    model = Author
    form_class = AuthorForm
    template_name = "library/crud_form.html"
    success_url = reverse_lazy("author_list")
    success_message = "L'auteur a été modifié."
    extra_context = {"page_title": "Modifier l'auteur", "back_url": reverse_lazy("author_list")}


class AuthorDeleteView(LibrarianRequiredMixin, DeleteMessageMixin, DeleteView):
    model = Author
    template_name = "library/crud_confirm_delete.html"
    success_url = reverse_lazy("author_list")
    success_message = "L'auteur a été supprimé."
    extra_context = {"back_url": reverse_lazy("author_list")}


class CategoryListView(LibrarianRequiredMixin, ListView):
    template_name = "library/category_list.html"
    context_object_name = "categories"
    paginate_by = 10

    def get_queryset(self):
        categories = Category.objects.annotate(book_count=Count("books")).order_by("name")
        q = self.request.GET.get("q", "").strip()
        if q:
            categories = categories.filter(name__icontains=q)
        return categories


class CategoryCreateView(LibrarianRequiredMixin, SuccessMessageMixin, CreateView):
    model = Category
    form_class = CategoryForm
    template_name = "library/crud_form.html"
    success_url = reverse_lazy("category_list")
    success_message = "La catégorie a été ajoutée."
    extra_context = {"page_title": "Ajouter une catégorie", "back_url": reverse_lazy("category_list")}


class CategoryUpdateView(LibrarianRequiredMixin, SuccessMessageMixin, UpdateView):
    model = Category
    form_class = CategoryForm
    template_name = "library/crud_form.html"
    success_url = reverse_lazy("category_list")
    success_message = "La catégorie a été modifiée."
    extra_context = {"page_title": "Modifier la catégorie", "back_url": reverse_lazy("category_list")}


class CategoryDeleteView(LibrarianRequiredMixin, DeleteMessageMixin, DeleteView):
    model = Category
    template_name = "library/crud_confirm_delete.html"
    success_url = reverse_lazy("category_list")
    success_message = "La catégorie a été supprimée (les livres associés restent dans le catalogue)."
    extra_context = {"back_url": reverse_lazy("category_list")}


# ======================================================== emprunts (bibliothécaire)

def _render_loans(request, loans, *, title, subtitle, mode, show_user):
    q = request.GET.get("q", "").strip()
    if q:
        search = Q(book__title__icontains=q)
        if show_user:
            search |= (
                Q(user__username__icontains=q) | Q(user__first_name__icontains=q) | Q(user__last_name__icontains=q)
            )
        loans = loans.filter(search)
    context = {
        "page_obj": paginate(request, loans.select_related("user", "book"), 10),
        "title": title, "subtitle": subtitle, "mode": mode,
        "show_user": show_user, "can_return": show_user, "q": q,
        "status": request.GET.get("status", ""),
    }
    return render(request, "library/loan_list.html", context)


@librarian_required
def loan_list(request):
    refresh_overdue_statuses()
    loans = Loan.objects.all()
    status = request.GET.get("status", "")
    if status == "ongoing":
        loans = loans.active().exclude(pk__in=Loan.objects.overdue())
    elif status == "late":
        loans = loans.overdue()
    elif status == "returned":
        loans = loans.filter(return_date__isnull=False)
    return _render_loans(request, loans, title="Emprunts", subtitle="Tous les emprunts de la bibliothèque.",
                         mode="all", show_user=True)


@librarian_required
def return_list(request):
    return _render_loans(request, Loan.objects.active(), title="Retours",
                         subtitle="Livres actuellement empruntés : enregistrez leur retour.",
                         mode="returns", show_user=True)


@librarian_required
def overdue_list(request):
    refresh_overdue_statuses()
    return _render_loans(request, Loan.objects.overdue().order_by("due_date"), title="Emprunts en retard",
                         subtitle="Échéance dépassée, livre non retourné.", mode="overdue", show_user=True)


@librarian_required
def loan_create(request):
    form = LoanForm(request.POST or None, initial={"book": request.GET.get("book")})
    if request.method == "POST" and form.is_valid():
        try:
            loan = borrow_book(form.cleaned_data["reader"], form.cleaned_data["book"], form.cleaned_data["days"])
        except LoanError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, f"Emprunt enregistré : retour attendu le {loan.due_date:%d/%m/%Y}.")
            return redirect("loan_list")
    return render(request, "library/loan_form.html", {"form": form})


@librarian_required
@require_POST
def loan_return(request, pk):
    try:
        loan = return_loan(pk)
    except LoanError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"Retour enregistré : « {loan.book.title} ».")
    next_url = request.POST.get("next", "")
    if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        return redirect(next_url)
    return redirect("loan_list")


# ======================================================== emprunts (lecteur)

def _render_my_loans(request, loans, *, title, subtitle, mode):
    context = {
        "page_obj": paginate(request, loans.select_related("book"), 10),
        "title": title, "subtitle": subtitle, "mode": mode, "show_user": False, "can_return": False,
    }
    return render(request, "library/loan_list.html", context)


@login_required
def my_loans(request):
    loans = Loan.objects.filter(user=request.user).active().order_by("due_date")
    return _render_my_loans(request, loans, title="Mes emprunts", subtitle="Livres actuellement empruntés.", mode="current")


@login_required
def my_history(request):
    loans = Loan.objects.filter(user=request.user)
    return _render_my_loans(request, loans, title="Historique", subtitle="Tous vos emprunts passés et en cours.", mode="history")


@login_required
def my_overdue(request):
    loans = Loan.objects.filter(user=request.user).overdue().order_by("due_date")
    return _render_my_loans(request, loans, title="Mes retards", subtitle="Livres à rapporter au plus vite.", mode="overdue")


# ======================================================== importateur de livres

@librarian_required
def import_search(request):
    """Étape 1 : recherche sur Internet. Rien n'est enregistré en base."""
    form = ImportSearchForm(request.GET or None)
    results, notes = [], []
    if request.GET and form.is_valid():
        try:
            results, notes = search_books(
                form.cleaned_data["query"], form.cleaned_data["search_type"], form.cleaned_data["source"]
            )
        except BookAPIError as error:
            messages.error(request, str(error))
        else:
            for index, result in enumerate(results):
                result["index"] = index
            request.session[IMPORT_SESSION_KEY] = results
            request.session["import_query"] = request.GET.urlencode()
            if not results:
                notes.append("Aucun résultat pour cette recherche.")
    return render(request, "library/import_search.html", {"form": form, "results": results, "notes": notes})


@librarian_required
def import_preview(request, index):
    """Étape 2 : le bibliothécaire vérifie/modifie les informations puis confirme l'import."""
    results = request.session.get(IMPORT_SESSION_KEY, [])
    if not 0 <= index < len(results):
        messages.error(request, "Résultat introuvable : relancez la recherche.")
        return redirect("import_search")
    result = results[index]
    duplicate = None

    if request.method == "POST":
        form = ImportBookForm(request.POST)
        if form.is_valid():
            try:
                book = import_book(form.cleaned_data)
            except DuplicateBookError as error:
                duplicate = error.book
                form.add_error(None, str(error))
            except ImportValidationError as error:
                form.add_error(None, str(error))
            else:
                messages.success(request, f"« {book.title} » a été importé dans le catalogue.")
                return redirect("book_detail", pk=book.pk)
    else:
        form = ImportBookForm(initial={
            "title": result["title"],
            "authors": ", ".join(result["authors"]),
            "description": result["description"],
            "isbn": result["isbn"],
            "publication_date": result["publication_date"] or None,
            "publisher": result["publisher"],
            "category": result["categories"][0] if result["categories"] else "",
            "cover_url": result["cover_url"],
            "preview_link": result["preview_link"],
            "resource_type": Book.ResourceType.PHYSICAL,
            "quantity": 1,
        })
    context = {
        "form": form, "result": result, "duplicate": duplicate,
        "back_query": request.session.get("import_query", ""),
    }
    return render(request, "library/import_form.html", context)
