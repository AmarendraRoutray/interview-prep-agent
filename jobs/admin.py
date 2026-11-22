from django.contrib import admin

from jobs.models import Application, GapReport, JobDescription


@admin.register(JobDescription)
class JobDescriptionAdmin(admin.ModelAdmin):
    list_display = ("role_title", "company", "user", "created_at")
    search_fields = ("role_title", "company")


@admin.register(Application)
class ApplicationAdmin(admin.ModelAdmin):
    list_display = ("jd", "user", "status", "applied_on")
    list_filter = ("status",)


@admin.register(GapReport)
class GapReportAdmin(admin.ModelAdmin):
    list_display = ("application", "model_name", "prompt_version", "created_at")
