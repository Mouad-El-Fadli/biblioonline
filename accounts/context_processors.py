from library.models import Book, Loan

from .permissions import is_admin, is_librarian


def biblio(request):
    """Variables disponibles dans tous les templates (rôle + nombre de retards)."""
    context = {
        "is_admin": False,
        "is_librarian": False,
        "role_label": "Visiteur",
        "role_i18n_key": "role.reader",
        "dashboard_url_name": "reader_dashboard",
        "dashboard_label": "Tableau de bord",
        "dashboard_label_key": "nav.dashboard",
        "dashboard_active": False,
        "show_overdue_bell": True,
        "overdue_count": 0,
        "pending_submissions_count": 0,
    }
    user = request.user
    if user.is_authenticated:
        context["is_admin"] = is_admin(user)
        context["is_librarian"] = is_librarian(user)
        if context["is_admin"]:
            context.update(
                role_label="Administrateur",
                role_i18n_key="role.admin",
                dashboard_url_name="admin_dashboard",
                dashboard_label="Administration",
                dashboard_label_key="nav.admin_dashboard",
            )
        elif context["is_librarian"]:
            context.update(
                role_label="Bibliothécaire",
                role_i18n_key="role.librarian",
                dashboard_url_name="librarian_dashboard",
                show_overdue_bell=False,
            )
            context["pending_submissions_count"] = Book.objects.filter(
                review_status=Book.ReviewStatus.PENDING
            ).count()
        context["dashboard_active"] = getattr(
            getattr(request, "resolver_match", None), "url_name", None
        ) in {"admin_dashboard", "librarian_dashboard", "reader_dashboard"}
        overdue = Loan.objects.overdue()
        if not context["is_admin"] and not context["is_librarian"]:
            overdue = overdue.filter(user=user)
        if context["is_admin"] or not context["is_librarian"]:
            context["overdue_count"] = overdue.count()
    return context
