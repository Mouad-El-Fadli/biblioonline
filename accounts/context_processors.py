from library.models import Loan

from .permissions import is_librarian


def biblio(request):
    """Variables disponibles dans tous les templates (rôle + nombre de retards)."""
    context = {"is_librarian": False, "overdue_count": 0}
    user = request.user
    if user.is_authenticated:
        context["is_librarian"] = is_librarian(user)
        overdue = Loan.objects.overdue()
        if not context["is_librarian"]:
            overdue = overdue.filter(user=user)
        context["overdue_count"] = overdue.count()
    return context
