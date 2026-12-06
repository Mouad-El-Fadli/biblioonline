from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.db.models.deletion import ProtectedError
from django.shortcuts import get_object_or_404, redirect, render

from .forms import (
    LibrarianCreateForm,
    LibrarianUpdateForm,
    ProfileForm,
    ReaderUpdateForm,
    RegisterForm,
    UserUpdateForm,
)
from .models import Profile
from .permissions import LIBRARIAN_GROUP, READER_GROUP, librarian_required

User = get_user_model()


def register(request):
    """Inscription publique : le nouvel utilisateur devient Lecteur."""
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user)
        messages.success(request, "Bienvenue sur BIBLIO ! Votre compte a été créé.")
        return redirect("dashboard")
    return render(request, "accounts/register.html", {"form": form})


@login_required
def profile(request):
    """Profil / paramètres de l'utilisateur connecté."""
    profile_obj, _ = Profile.objects.get_or_create(user=request.user)
    user_form = UserUpdateForm(request.POST or None, instance=request.user)
    profile_form = ProfileForm(request.POST or None, instance=profile_obj)
    if request.method == "POST" and user_form.is_valid() and profile_form.is_valid():
        user_form.save()
        profile_form.save()
        messages.success(request, "Votre profil a été mis à jour.")
        return redirect("profile")
    loans = request.user.loans
    context = {
        "user_form": user_form,
        "profile_form": profile_form,
        "total_loans": loans.count(),
        "active_loans": loans.filter(return_date__isnull=True).count(),
    }
    return render(request, "accounts/profile.html", context)


# ---------------- Gestion des adhérents (bibliothécaire) ----------------

def _get_reader(pk):
    return get_object_or_404(User, pk=pk, groups__name=READER_GROUP)


@librarian_required
def reader_list(request):
    readers = User.objects.filter(groups__name=READER_GROUP).annotate(
        active_loans=Count("loans", filter=Q(loans__return_date__isnull=True), distinct=True)
    ).order_by("last_name", "first_name", "username")
    q = request.GET.get("q", "").strip()
    if q:
        readers = readers.filter(
            Q(username__icontains=q) | Q(first_name__icontains=q)
            | Q(last_name__icontains=q) | Q(email__icontains=q)
        )
    page_obj = Paginator(readers, 10).get_page(request.GET.get("page"))
    return render(request, "accounts/reader_list.html", {"page_obj": page_obj, "q": q})


@librarian_required
def reader_create(request):
    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        messages.success(request, f"L'adhérent « {user.username} » a été créé.")
        return redirect("reader_list")
    return render(request, "accounts/reader_form.html", {"form": form, "page_title": "Ajouter un adhérent"})


@librarian_required
def reader_detail(request, pk):
    reader = _get_reader(pk)
    loans = reader.loans.select_related("book")
    return render(request, "accounts/reader_detail.html", {"reader": reader, "loans": loans})


@librarian_required
def reader_update(request, pk):
    reader = _get_reader(pk)
    form = ReaderUpdateForm(request.POST or None, instance=reader)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "L'adhérent a été modifié.")
        return redirect("reader_list")
    return render(request, "accounts/reader_form.html", {"form": form, "page_title": "Modifier l'adhérent"})


@librarian_required
def reader_delete(request, pk):
    reader = _get_reader(pk)
    if request.method == "POST":
        if reader == request.user:
            messages.error(request, "Vous ne pouvez pas supprimer votre propre compte.")
        elif reader.loans.exists():
            messages.error(
                request,
                "Cet adhérent a un historique d'emprunts : désactivez son compte au lieu de le supprimer.",
            )
        else:
            try:
                reader.delete()
            except ProtectedError:
                messages.error(
                    request,
                    "Cet adhérent a un historique d'emprunts : désactivez son compte au lieu de le supprimer.",
                )
            else:
                messages.success(request, "L'adhérent a été supprimé.")
        return redirect("reader_list")
    return render(request, "accounts/reader_confirm_delete.html", {"reader": reader})


# ---------------- Gestion des bibliothécaires ----------------

def _get_librarian(pk):
    return get_object_or_404(User, Q(groups__name=LIBRARIAN_GROUP) | Q(is_superuser=True), pk=pk)


@librarian_required
def librarian_list(request):
    librarians = (
        User.objects.filter(Q(groups__name=LIBRARIAN_GROUP) | Q(is_superuser=True))
        .distinct()
        .order_by("-is_superuser", "last_name", "first_name", "username")
    )
    q = request.GET.get("q", "").strip()
    if q:
        librarians = librarians.filter(
            Q(username__icontains=q) | Q(first_name__icontains=q)
            | Q(last_name__icontains=q) | Q(email__icontains=q)
        )
    page_obj = Paginator(librarians, 10).get_page(request.GET.get("page"))
    return render(request, "accounts/librarian_list.html", {"page_obj": page_obj, "q": q})


@librarian_required
def librarian_create(request):
    form = LibrarianCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        messages.success(request, f"Le compte bibliothécaire « {user.username} » a été créé.")
        return redirect("librarian_list")
    return render(
        request,
        "accounts/librarian_form.html",
        {"form": form, "page_title": "Ajouter un bibliothécaire"},
    )


@librarian_required
def librarian_update(request, pk):
    librarian = _get_librarian(pk)
    if librarian.is_superuser and not request.user.is_superuser:
        raise PermissionDenied
    form = LibrarianUpdateForm(request.POST or None, instance=librarian, current_user=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Le bibliothécaire a été modifié.")
        return redirect("librarian_list")
    return render(
        request,
        "accounts/librarian_form.html",
        {"form": form, "page_title": "Modifier le bibliothécaire"},
    )


@librarian_required
def librarian_delete(request, pk):
    librarian = _get_librarian(pk)
    if librarian.is_superuser:
        messages.error(request, "Un compte superutilisateur ne peut pas être supprimé depuis cette interface.")
        return redirect("librarian_list")
    if request.method == "POST":
        if librarian == request.user:
            messages.error(request, "Vous ne pouvez pas supprimer votre propre compte.")
        else:
            try:
                librarian.delete()
            except ProtectedError:
                messages.error(
                    request,
                    "Ce compte possède un historique d'emprunts : désactivez-le au lieu de le supprimer.",
                )
            else:
                messages.success(request, "Le compte bibliothécaire a été supprimé.")
        return redirect("librarian_list")
    return render(request, "accounts/librarian_confirm_delete.html", {"librarian": librarian})
