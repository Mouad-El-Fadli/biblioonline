from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.db.models.deletion import ProtectedError
from django.shortcuts import get_object_or_404, redirect, render

from .forms import ProfileForm, ReaderUpdateForm, RegisterForm, UserUpdateForm
from .models import Profile
from .permissions import READER_GROUP, librarian_required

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
