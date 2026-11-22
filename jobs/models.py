from django.conf import settings
from django.db import models


class JobDescription(models.Model):
    """A pasted job description. `analysis_json` is filled by the JD analyzer (Day 4)."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="job_descriptions"
    )
    company = models.CharField(max_length=200, blank=True)
    role_title = models.CharField(max_length=200, blank=True)
    raw_text = models.TextField()
    analysis_json = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        label = " at ".join(part for part in (self.role_title, self.company) if part)
        return label or f"JD #{self.pk}"


class Application(models.Model):
    class Status(models.TextChoices):
        SAVED = "saved", "Saved"
        APPLIED = "applied", "Applied"
        INTERVIEWING = "interviewing", "Interviewing"
        REJECTED = "rejected", "Rejected"
        OFFER = "offer", "Offer"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="applications"
    )
    jd = models.ForeignKey(JobDescription, on_delete=models.CASCADE, related_name="applications")
    # Keep the application history even if the resume is later deleted.
    resume = models.ForeignKey(
        "resumes.Resume",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="applications",
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.SAVED)
    applied_on = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.jd} [{self.status}]"


class GapReport(models.Model):
    """Resume vs JD comparison. Several reports can exist per application (re-runs, new prompts)."""

    application = models.ForeignKey(
        Application, on_delete=models.CASCADE, related_name="gap_reports"
    )
    matched_skills = models.JSONField(default=list, blank=True)
    missing_skills = models.JSONField(default=list, blank=True)
    weak_areas = models.JSONField(default=list, blank=True)
    summary = models.TextField(blank=True)
    model_name = models.CharField(max_length=100, blank=True)
    prompt_version = models.CharField(max_length=50, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Gap report for application #{self.application_id}"
