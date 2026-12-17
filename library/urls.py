from django.urls import path

from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("catalogue/", views.catalogue, name="catalogue"),
    path("livres/<int:pk>/", views.book_detail, name="book_detail"),
    path("livres/<int:pk>/pdf/", views.book_pdf, name="book_pdf"),

    path("livres/<int:pk>/emprunter/", views.borrow, name="borrow"),

    # Tableaux de bord
    path("tableau-de-bord/", views.dashboard, name="dashboard"),
    path("tableau-de-bord/administrateur/", views.admin_dashboard, name="admin_dashboard"),
    path("tableau-de-bord/bibliothecaire/", views.librarian_dashboard, name="librarian_dashboard"),
    path("tableau-de-bord/lecteur/", views.reader_dashboard, name="reader_dashboard"),
    path("gestion/soumissions/", views.librarian_submissions, name="librarian_submissions"),
    path("administration/livres/a-valider/", views.admin_book_reviews, name="admin_book_reviews"),
    path(
        "administration/livres/<int:pk>/decision/",
        views.admin_book_review_action,
        name="admin_book_review_action",
    ),
    # Gestion des livres
    path("gestion/livres/", views.manage_books, name="manage_books"),
    path("gestion/livres/ajouter/", views.book_create, name="book_create"),
    path("gestion/livres/<int:pk>/modifier/", views.book_update, name="book_update"),
    path("gestion/livres/<int:pk>/supprimer/", views.book_delete, name="book_delete"),
    # Auteurs
    path("gestion/auteurs/", views.AuthorListView.as_view(), name="author_list"),
    path("gestion/auteurs/ajouter/", views.AuthorCreateView.as_view(), name="author_create"),
    path("gestion/auteurs/<int:pk>/modifier/", views.AuthorUpdateView.as_view(), name="author_update"),
    path("gestion/auteurs/<int:pk>/supprimer/", views.AuthorDeleteView.as_view(), name="author_delete"),
    # Catégories
    path("gestion/categories/", views.CategoryListView.as_view(), name="category_list"),
    path("gestion/categories/ajouter/", views.CategoryCreateView.as_view(), name="category_create"),
    path("gestion/categories/<int:pk>/modifier/", views.CategoryUpdateView.as_view(), name="category_update"),
    path("gestion/categories/<int:pk>/supprimer/", views.CategoryDeleteView.as_view(), name="category_delete"),
    # Gestion des emprunts (administrateur)
    path("gestion/emprunts/", views.loan_list, name="loan_list"),
    path("gestion/emprunts/nouveau/", views.loan_create, name="loan_create"),
    path("gestion/emprunts/<int:pk>/retour/", views.loan_return, name="loan_return"),
    path("gestion/retours/", views.return_list, name="return_list"),
    path("gestion/retards/", views.overdue_list, name="overdue_list"),
    # Importateur
    path("gestion/importer/", views.import_search, name="import_search"),
    path("gestion/importer/<int:index>/", views.import_preview, name="import_preview"),
    # Espace lecteur
    path("mes-emprunts/", views.my_loans, name="my_loans"),
    path("mes-emprunts/<int:pk>/retour/", views.my_loan_return, name="my_loan_return"),
    path("historique/", views.my_history, name="my_history"),
    path("mes-retards/", views.my_overdue, name="my_overdue"),
]
