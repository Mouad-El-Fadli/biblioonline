from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.messages.views import SuccessMessageMixin
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.db.models.deletion import ProtectedError
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.utils.text import slugify
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST
from django.views.generic import CreateView, DeleteView, ListView, UpdateView

from accounts.permissions import (
    READER_GROUP,
    AdminRequiredMixin,
    admin_required,
    is_admin,
    is_librarian,
    librarian_or_admin_required,
    visitor_or_admin_required,
)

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


def book_queryset(*, include_unapproved=False):
    books = Book.objects.select_related("category").prefetch_related("authors")
    if not include_unapproved:
        books = books.filter(review_status=Book.ReviewStatus.APPROVED)
    return books


# ======================================================== pages publiques

def home(request):
    refresh_overdue_statuses()
    approved_books = Book.objects.filter(review_status=Book.ReviewStatus.APPROVED)
    context = {
        "recent_books": book_queryset().order_by("-created_at")[:4],
        "total_books": approved_books.count(),
        "total_authors": Author.objects.filter(books__review_status=Book.ReviewStatus.APPROVED).distinct().count(),
        "total_categories": Category.objects.filter(books__review_status=Book.ReviewStatus.APPROVED).distinct().count(),
    }
    return render(request, "home.html", context)


def catalogue(request):
    """Catalogue : recherche, filtres et pagination (8 livres par page)."""
    refresh_overdue_statuses()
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
        "categories": Category.objects.filter(
            books__review_status=Book.ReviewStatus.APPROVED
        ).distinct(),
        "resource_types": Book.ResourceType.choices,
        "q": q, "selected_category": category,
        "selected_type": resource_type, "selected_availability": availability,
    }
    return render(request, "library/catalogue.html", context)


def book_detail(request, pk):
    refresh_overdue_statuses()
    book = get_object_or_404(
        book_queryset(include_unapproved=is_admin(request.user)),
        pk=pk,
    )
    context = {"book": book}
    if is_admin(request.user):
        context["active_loans"] = book.loans.active().select_related("user")
    elif request.user.is_authenticated:
        context["my_active_loan"] = book.loans.active().filter(user=request.user).first()
    return render(request, "library/book_detail.html", context)


@visitor_or_admin_required
@require_GET
def book_pdf(request, pk):
    book = get_object_or_404(
        book_queryset(include_unapproved=is_admin(request.user)),
        pk=pk,
    )
    if not book.pdf_file:
        raise Http404("Aucun fichier PDF n'est associé à ce livre.")
    response = FileResponse(
        book.pdf_file.open("rb"),
        as_attachment=False,
        filename=f"{slugify(book.title) or 'livre'}.pdf",
        content_type="application/pdf",
    )
    response["X-Content-Type-Options"] = "nosniff"
    return response


@visitor_or_admin_required
@require_POST
def borrow(request, pk):
    """Un visiteur emprunte un livre pour 14 jours."""
    book = get_object_or_404(Book, pk=pk, review_status=Book.ReviewStatus.APPROVED)
    try:
        loan = borrow_book(request.user, book)
    except LoanError as error:
        messages.error(request, str(error))
        return redirect("book_detail", pk=pk)
    else:
        messages.success(request, f"Emprunt confirmé : à rendre avant le {loan.due_date:%d/%m/%Y}.")
        if book.pdf_file:
            return redirect("book_pdf", pk=pk)
        return redirect("book_detail", pk=pk)








# ======================================================== tableaux de bord

@login_required
def dashboard(request):
    """Redirige chacun vers son tableau de bord selon son rôle."""
    if is_admin(request.user):
        return redirect("admin_dashboard")
    return redirect("librarian_dashboard" if is_librarian(request.user) else "reader_dashboard")


def _staff_dashboard_context():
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
        "pending_submissions_count": Book.objects.filter(
            review_status=Book.ReviewStatus.PENDING
        ).count(),
    }
    return context


@librarian_or_admin_required
def librarian_dashboard(request):
    submissions = Book.objects.filter(submitted_by__isnull=False).select_related(
        "submitted_by", "category"
    ).prefetch_related("authors")
    context = {
        "shared_submission_count": submissions.count(),
        "pending_submission_count": submissions.filter(
            review_status=Book.ReviewStatus.PENDING
        ).count(),
        "recent_submissions": submissions.order_by("-created_at")[:6],
    }
    return render(request, "library/librarian_dashboard.html", context)


@admin_required
def admin_dashboard(request):
    return render(request, "library/admin_dashboard.html", _staff_dashboard_context())


@librarian_or_admin_required
def librarian_submissions(request):
    submissions = Book.objects.filter(submitted_by__isnull=False).select_related(
        "submitted_by", "category"
    ).prefetch_related("authors")
    status = request.GET.get("status", "")
    if status in Book.ReviewStatus.values:
        submissions = submissions.filter(review_status=status)
    return render(
        request,
        "library/librarian_submissions.html",
        {
            "page_obj": paginate(request, submissions.order_by("-created_at"), 12),
            "selected_status": status,
            "review_statuses": Book.ReviewStatus.choices,
        },
    )


@admin_required
def admin_book_reviews(request):
    books = Book.objects.filter(review_status=Book.ReviewStatus.PENDING).select_related(
        "submitted_by", "category"
    ).prefetch_related("authors")
    pending_count = books.count()
    return render(
        request,
        "library/admin_book_reviews.html",
        {"page_obj": paginate(request, books.order_by("created_at"), 12), "pending_count": pending_count},
    )


@admin_required
@require_POST
def admin_book_review_action(request, pk):
    book = get_object_or_404(Book, pk=pk)
    if book.review_status != Book.ReviewStatus.PENDING:
        messages.error(request, "Ce livre a déjà été examiné.")
        return redirect("admin_book_reviews")
    decision = request.POST.get("decision")
    if decision not in {Book.ReviewStatus.APPROVED, Book.ReviewStatus.REJECTED}:
        messages.error(request, "Décision de validation invalide.")
        return redirect("admin_book_reviews")
    book.review_status = decision
    book.reviewed_by = request.user
    book.reviewed_at = timezone.now()
    book.rejection_reason = (
        request.POST.get("rejection_reason", "").strip()
        if decision == Book.ReviewStatus.REJECTED
        else ""
    )
    book.save(
        update_fields=[
            "review_status",
            "reviewed_by",
            "reviewed_at",
            "rejection_reason",
        ]
    )
    if decision == Book.ReviewStatus.APPROVED:
        messages.success(request, f"« {book.title} » est approuvé et visible dans le catalogue.")
    else:
        messages.success(request, f"« {book.title} » a été refusé.")
    return redirect("admin_book_reviews")


@visitor_or_admin_required
def reader_dashboard(request):
    refresh_overdue_statuses()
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

@admin_required
def manage_books(request):
    books = book_queryset(include_unapproved=True)
    q = request.GET.get("q", "").strip()
    if q:
        books = books.filter(
            Q(title__icontains=q) | Q(authors__last_name__icontains=q) | Q(isbn__icontains=normalize_isbn(q) or q)
        ).distinct()
    return render(request, "library/book_list.html", {"page_obj": paginate(request, books, 10), "q": q})


@librarian_or_admin_required
def book_create(request):
    form = BookForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        form.instance.submitted_by = request.user
        if is_admin(request.user):
            form.instance.review_status = Book.ReviewStatus.APPROVED
            form.instance.reviewed_by = request.user
            form.instance.reviewed_at = timezone.now()
        else:
            form.instance.review_status = Book.ReviewStatus.PENDING
            form.instance.reviewed_by = None
            form.instance.reviewed_at = None
        book = form.save()
        if is_admin(request.user):
            messages.success(request, f"« {book.title} » a été ajouté au catalogue.")
            return redirect("book_detail", pk=book.pk)
        messages.success(request, f"« {book.title} » a été envoyé à l'administrateur pour validation.")
        return redirect("librarian_submissions")
    return render(request, "library/book_create.html", {"form": form})


@admin_required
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
    return render(request, "library/book_update.html", {"form": form, "book": book})


@admin_required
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
    return render(request, "library/book_delete.html", {"book": book})


# ======================================================== auteurs et catégories

class DeleteMessageMixin:
    success_message = ""

    def form_valid(self, form):
        messages.success(self.request, self.success_message)
        return super().form_valid(form)


class AuthorListView(AdminRequiredMixin, ListView):
    template_name = "library/author_list.html"
    context_object_name = "authors"
    paginate_by = 10

    def get_queryset(self):
        authors = Author.objects.annotate(book_count=Count("books")).order_by("last_name", "first_name")
        q = self.request.GET.get("q", "").strip()
        if q:
            authors = authors.filter(Q(first_name__icontains=q) | Q(last_name__icontains=q))
        return authors


class AuthorCreateView(AdminRequiredMixin, SuccessMessageMixin, CreateView):
    model = Author
    form_class = AuthorForm
    template_name = "library/author_create.html"
    success_url = reverse_lazy("author_list")
    success_message = "L'auteur a été ajouté."


class AuthorUpdateView(AdminRequiredMixin, SuccessMessageMixin, UpdateView):
    model = Author
    form_class = AuthorForm
    template_name = "library/author_update.html"
    success_url = reverse_lazy("author_list")
    success_message = "L'auteur a été modifié."


class AuthorDeleteView(AdminRequiredMixin, DeleteMessageMixin, DeleteView):
    model = Author
    template_name = "library/author_delete.html"
    success_url = reverse_lazy("author_list")
    success_message = "L'auteur a été supprimé."


class CategoryListView(AdminRequiredMixin, ListView):
    template_name = "library/category_list.html"
    context_object_name = "categories"
    paginate_by = 10

    def get_queryset(self):
        categories = Category.objects.annotate(book_count=Count("books")).order_by("name")
        q = self.request.GET.get("q", "").strip()
        if q:
            categories = categories.filter(name__icontains=q)
        return categories


class CategoryCreateView(AdminRequiredMixin, SuccessMessageMixin, CreateView):
    model = Category
    form_class = CategoryForm
    template_name = "library/category_create.html"
    success_url = reverse_lazy("category_list")
    success_message = "La catégorie a été ajoutée."


class CategoryUpdateView(AdminRequiredMixin, SuccessMessageMixin, UpdateView):
    model = Category
    form_class = CategoryForm
    template_name = "library/category_update.html"
    success_url = reverse_lazy("category_list")
    success_message = "La catégorie a été modifiée."


class CategoryDeleteView(AdminRequiredMixin, DeleteMessageMixin, DeleteView):
    model = Category
    template_name = "library/category_delete.html"
    success_url = reverse_lazy("category_list")
    success_message = "La catégorie a été supprimée (les livres associés restent dans le catalogue)."


# ======================================================== gestion des emprunts (administrateur)

def _render_loans(request, loans, *, template_name):
    q = request.GET.get("q", "").strip()
    if q:
        search = Q(book__title__icontains=q)
        search |= (
            Q(user__username__icontains=q) | Q(user__first_name__icontains=q) | Q(user__last_name__icontains=q)
        )
        loans = loans.filter(search)
    context = {
        "page_obj": paginate(request, loans.select_related("user", "book"), 10),
        "show_user": True, "can_return": True, "q": q,
        "status": request.GET.get("status", ""),
    }
    return render(request, template_name, context)


@admin_required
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
    return _render_loans(request, loans, template_name="library/loan_list.html")


@admin_required
def return_list(request):
    refresh_overdue_statuses()
    return _render_loans(request, Loan.objects.active(), template_name="library/return_list.html")


@admin_required
def overdue_list(request):
    refresh_overdue_statuses()
    return _render_loans(
        request, Loan.objects.overdue().order_by("due_date"), template_name="library/overdue_list.html"
    )


@admin_required
def loan_create(request):
    refresh_overdue_statuses()
    form = LoanForm(request.POST or None, initial={"book": request.GET.get("book")})
    if request.method == "POST" and form.is_valid():
        try:
            loan = borrow_book(form.cleaned_data["reader"], form.cleaned_data["book"], form.cleaned_data["days"])
        except LoanError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, f"Emprunt enregistré : retour attendu le {loan.due_date:%d/%m/%Y}.")
            return redirect("loan_list")
    return render(request, "library/loan_create.html", {"form": form})


@admin_required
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

def _render_my_loans(request, loans, *, template_name, can_return=False):
    refresh_overdue_statuses()
    context = {
        "page_obj": paginate(request, loans.select_related("book"), 10),
        "show_user": False, "can_return": can_return,
    }
    return render(request, template_name, context)


@visitor_or_admin_required
def my_loans(request):
    loans = Loan.objects.filter(user=request.user).active().order_by("due_date")
    return _render_my_loans(request, loans, template_name="library/my_loans.html", can_return=True)


@visitor_or_admin_required
def my_history(request):
    loans = Loan.objects.filter(user=request.user)
    return _render_my_loans(request, loans, template_name="library/my_history.html")


@visitor_or_admin_required
def my_overdue(request):
    loans = Loan.objects.filter(user=request.user).overdue().order_by("due_date")
    return _render_my_loans(request, loans, template_name="library/my_overdue.html", can_return=True)


@visitor_or_admin_required
@require_POST
def my_loan_return(request, pk):
    loan = get_object_or_404(Loan, pk=pk, user=request.user, return_date__isnull=True)
    try:
        loan = return_loan(loan.pk)
    except LoanError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"Emprunt clôturé : « {loan.book.title} ».")
    return redirect("my_loans")


# ======================================================== importateur de livres

@librarian_or_admin_required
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


@librarian_or_admin_required
def import_preview(request, index):
    """Étape 2 : le personnel autorisé vérifie les informations puis confirme l'import."""
    results = request.session.get(IMPORT_SESSION_KEY, [])
    if not 0 <= index < len(results):
        messages.error(request, "Résultat introuvable : relancez la recherche.")
        return redirect("import_search")
    result = results[index]
    duplicate = None

    if request.method == "POST":
        form = ImportBookForm(request.POST)
        if form.is_valid():
            admin_submission = is_admin(request.user)
            try:
                book = import_book(
                    form.cleaned_data,
                    submitted_by=request.user,
                    review_status=(
                        Book.ReviewStatus.APPROVED
                        if admin_submission
                        else Book.ReviewStatus.PENDING
                    ),
                    reviewed_by=request.user if admin_submission else None,
                    reviewed_at=timezone.now() if admin_submission else None,
                )
            except DuplicateBookError as error:
                duplicate = error.book
                form.add_error(None, str(error))
            except ImportValidationError as error:
                form.add_error(None, str(error))
            else:
                if admin_submission:
                    messages.success(request, f"« {book.title} » a été importé dans le catalogue.")
                    return redirect("book_detail", pk=book.pk)
                messages.success(request, f"« {book.title} » a été envoyé à l'administrateur pour validation.")
                return redirect("librarian_submissions")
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
    return render(request, "library/import_preview.html", context)
