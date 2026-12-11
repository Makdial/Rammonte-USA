from django.contrib import admin

from .models import Orator


@admin.register(Orator)
class OratorAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "order")
    list_editable = ("order",)
    search_fields = ("name", "slug", "tagline", "summary")
    prepopulated_fields = {"slug": ("name",)}
    filter_horizontal = ("videos",)
