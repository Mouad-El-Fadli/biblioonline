from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import Group
from django.contrib.auth.views import LoginView
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.db.models.deletion import ProtectedError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .forms import (
    AdminUserRoleForm,
    LibrarianCreateForm,
    LibrarianUpdateForm,
    LoginForm,
    ProfileForm,
    ReaderUpdateForm,
    RegisterForm,
    UserUpdateForm,
)
from .models import Profile
from .permissions import LIBRARIAN_GROUP, READER_GROUP, admin_required, is_librarian

User = get_user_model()


class AuthLoginView(LoginView):
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["form"].auto_id = "login_%s"
        context["login_form"] = context["form"]
        context["register_form"] = RegisterForm(auto_id="register_%s")
        return context


def register(request):
    """Inscription publique : le nouvel utilisateur devient Lecteur."""
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = RegisterForm(request.POST or None)
    form.auto_id = "register_%s"
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user)
        messages.success(request, "Bienvenue sur BIBLIO ! Votre compte a été créé.")
        return redirect("dashboard")
    login_form = LoginForm(auto_id="login_%s")
    return render(
        request,
        "accounts/register.html",
        {"form": form, "login_form": login_form, "register_form": form},
    )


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


# ---------------- Gestion des adhérents (administrateur) ----------------

def _get_reader(pk):
    return get_object_or_404(User, pk=pk, groups__name=READER_GROUP)


@admin_required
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


@admin_required
def reader_create(request):
    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        messages.success(request, f"L'adhérent « {user.username} » a été créé.")
        return redirect("reader_list")
    return render(request, "accounts/reader_create.html", {"form": form})


@admin_required
def reader_detail(request, pk):
    reader = _get_reader(pk)
    loans = reader.loans.select_related("book")
    return render(request, "accounts/reader_detail.html", {"reader": reader, "loans": loans})


@admin_required
def reader_update(request, pk):
    reader = _get_reader(pk)
    form = ReaderUpdateForm(request.POST or None, instance=reader)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "L'adhérent a été modifié.")
        return redirect("reader_list")
    return render(request, "accounts/reader_update.html", {"form": form})


@admin_required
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
    return render(request, "accounts/reader_delete.html", {"reader": reader})


def _get_librarian(pk):
    return get_object_or_404(
        User.objects.filter(groups__name=LIBRARIAN_GROUP, is_superuser=False).distinct(),
        pk=pk,
    )


@admin_required
def librarian_list(request):
    librarians = User.objects.filter(
        groups__name=LIBRARIAN_GROUP,
        is_superuser=False,
    ).distinct().order_by("last_name", "first_name", "username")
    q = request.GET.get("q", "").strip()
    if q:
        librarians = librarians.filter(
            Q(username__icontains=q) | Q(first_name__icontains=q)
            | Q(last_name__icontains=q) | Q(email__icontains=q)
        )
    page_obj = Paginator(librarians, 10).get_page(request.GET.get("page"))
    return render(request, "accounts/librarian_list.html", {"page_obj": page_obj, "q": q})


@admin_required
def librarian_create(request):
    form = LibrarianCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        librarian = form.save()
        messages.success(request, f"Le compte « {librarian.username} » a été créé.")
        return redirect("librarian_list")
    return render(
        request,
        "accounts/librarian_form.html",
        {"form": form, "page_title": "Ajouter un bibliothécaire"},
    )


@admin_required
def librarian_update(request, pk):
    librarian = _get_librarian(pk)
    form = LibrarianUpdateForm(
        request.POST or None,
        instance=librarian,
        current_user=request.user,
    )
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Le compte a été modifié.")
        return redirect("librarian_list")
    return render(
        request,
        "accounts/librarian_form.html",
        {"form": form, "page_title": "Modifier le compte"},
    )


@admin_required
def librarian_delete(request, pk):
    librarian = _get_librarian(pk)
    if request.method == "POST":
        if librarian == request.user:
            messages.error(request, "Vous ne pouvez pas supprimer votre propre compte.")
        elif librarian.loans.exists():
            librarian.is_active = False
            librarian.save(update_fields=["is_active"])
            messages.success(
                request,
                "Le compte a été désactivé afin de préserver son historique d'emprunts.",
            )
        else:
            try:
                librarian.delete()
            except ProtectedError:
                librarian.is_active = False
                librarian.save(update_fields=["is_active"])
                messages.success(request, "Le compte a été désactivé.")
            else:
                messages.success(request, "Le compte a été supprimé.")
        return redirect("librarian_list")
    return render(
        request,
        "accounts/librarian_confirm_delete.html",
        {"librarian": librarian},
    )


def _role_for_user(user):
    if user.is_superuser:
        return "admin"
    if is_librarian(user):
        return "librarian"
    return "visitor"


@admin_required
def admin_user_list(request):
    users = User.objects.annotate(loan_count=Count("loans", distinct=True)).order_by(
        "username"
    )
    query = request.GET.get("q", "").strip()
    if query:
        users = users.filter(
            Q(username__icontains=query)
            | Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
            | Q(email__icontains=query)
        )
    page_obj = Paginator(users, 15).get_page(request.GET.get("page"))
    for target in page_obj:
        target.role_label = {
            "visitor": "Visiteur",
            "librarian": "Bibliothécaire",
            "admin": "Administrateur",
        }[_role_for_user(target)]
    return render(
        request,
        "accounts/admin_user_list.html",
        {"page_obj": page_obj, "q": query},
    )


@admin_required
def admin_user_update_role(request, pk):
    target = get_object_or_404(User, pk=pk)
    form = AdminUserRoleForm(
        request.POST or None,
        initial={"role": _role_for_user(target)},
    )
    if request.method == "POST" and form.is_valid():
        role = form.cleaned_data["role"]
        if target == request.user and role != "admin":
            form.add_error("role", "Vous ne pouvez pas retirer votre propre rôle administrateur.")
        elif (
            target.is_superuser
            and target.is_active
            and role != "admin"
            and not User.objects.filter(is_superuser=True, is_active=True).exclude(pk=target.pk).exists()
        ):
            form.add_error("role", "Le dernier administrateur actif ne peut pas être rétrogradé.")
        else:
            with transaction.atomic():
                target.groups.remove(
                    *Group.objects.filter(name__in=[LIBRARIAN_GROUP, READER_GROUP])
                )
                if role == "admin":
                    target.is_superuser = True
                    target.is_staff = True
                else:
                    target.is_superuser = False
                    target.is_staff = False
                    group_name = LIBRARIAN_GROUP if role == "librarian" else READER_GROUP
                    group, _ = Group.objects.get_or_create(name=group_name)
                    target.groups.add(group)
                target.save(update_fields=["is_superuser", "is_staff"])
            messages.success(request, f"Le rôle de « {target.username} » a été modifié.")
            return redirect("admin_user_list")
    return render(
        request,
        "accounts/admin_user_role.html",
        {"form": form, "target_user": target},
    )


@admin_required
@require_POST
def admin_user_remove(request, pk):
    target = get_object_or_404(User, pk=pk)
    if target == request.user:
        messages.error(request, "Vous ne pouvez pas supprimer votre propre compte.")
    elif (
        target.is_superuser
        and target.is_active
        and not User.objects.filter(is_superuser=True, is_active=True).exclude(pk=target.pk).exists()
    ):
        messages.error(request, "Le dernier administrateur actif ne peut pas être supprimé.")
    elif target.loans.exists():
        target.is_active = False
        target.save(update_fields=["is_active"])
        messages.success(
            request,
            f"Le compte « {target.username} » a été désactivé pour préserver son historique d'emprunts.",
        )
    else:
        try:
            target.delete()
        except ProtectedError:
            target.is_active = False
            target.save(update_fields=["is_active"])
            messages.success(request, f"Le compte « {target.username} » a été désactivé.")
        else:
            messages.success(request, f"Le compte « {target.username} » a été supprimé.")
    return redirect("admin_user_list")
