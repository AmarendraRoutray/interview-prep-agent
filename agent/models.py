from django.conf import settings
from django.db import models


class LLMCallLog(models.Model):
    """One row per LLM call. Gives you cost, latency and prompt-version data for interviews."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="llm_calls",
    )
    purpose = models.CharField(max_length=100)  # e.g. "jd_analyzer", "gap_summary"
    model = models.CharField(max_length=100)
    prompt_version = models.CharField(max_length=50, blank=True)
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    latency_ms = models.PositiveIntegerField(default=0)
    cost_estimate = models.DecimalField(max_digits=10, decimal_places=6, default=0)
    success = models.BooleanField(default=True)
    error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["purpose", "created_at"])]

    def __str__(self):
        status = "ok" if self.success else "failed"
        return f"{self.purpose} / {self.model} ({status})"
