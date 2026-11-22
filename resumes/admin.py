from django.contrib import admin

from resumes.models import Resume


@admin.register(Resume)
class ResumeAdmin(admin.ModelAdmin):
    list_display = ("title", "user", "is_active", "created_at")
    list_filter = ("is_active",)
    search_fields = ("title", "user__username")
