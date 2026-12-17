from django.contrib import admin

from .models import Author, Book, Category, Loan


@admin.register(Author)
class AuthorAdmin(admin.ModelAdmin):
    list_display = ("last_name", "first_name")
    search_fields = ("last_name", "first_name")


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "description")
    search_fields = ("name",)


@admin.register(Book)
class BookAdmin(admin.ModelAdmin):
    list_display = ("title", "isbn", "category", "resource_type", "quantity", "available_quantity")
    list_filter = ("category", "resource_type")
    search_fields = ("title", "isbn", "authors__last_name")
    filter_horizontal = ("authors",)
    exclude = ("pdf_file",)


@admin.register(Loan)
class LoanAdmin(admin.ModelAdmin):
    list_display = ("book", "user", "borrow_date", "due_date", "return_date", "status")
    list_filter = ("status",)
    search_fields = ("book__title", "user__username")
