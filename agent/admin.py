from django.contrib import admin

from agent.models import LLMCallLog


@admin.register(LLMCallLog)
class LLMCallLogAdmin(admin.ModelAdmin):
    list_display = (
        "purpose",
        "model",
        "prompt_version",
        "input_tokens",
        "output_tokens",
        "latency_ms",
        "success",
        "created_at",
    )
    list_filter = ("purpose", "model", "success")
