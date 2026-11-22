"""Smoke test for the LLM setup: `python manage.py llm_check`."""

from django.core.management.base import BaseCommand, CommandError
from pydantic import BaseModel

from agent.llm import LLMError, generate_structured
from agent.models import LLMCallLog


class Greeting(BaseModel):
    greeting: str
    favorite_number: int


class Command(BaseCommand):
    help = "Send one tiny request to the configured LLM and show the validated result."

    def handle(self, *args, **options):
        try:
            result = generate_structured(
                purpose="llm_check",
                system="You are a test assistant. Follow the schema exactly.",
                prompt="Say hello in one short sentence and pick a favorite number.",
                schema=Greeting,
                prompt_version="check_v1",
            )
        except LLMError as exc:
            raise CommandError(str(exc)) from exc

        log = LLMCallLog.objects.filter(purpose="llm_check").first()
        self.stdout.write(self.style.SUCCESS("LLM call worked."))
        self.stdout.write(f"Greeting: {result.greeting}")
        self.stdout.write(f"Favorite number: {result.favorite_number}")
        if log:
            self.stdout.write(
                f"Model: {log.model} | tokens in/out: {log.input_tokens}/{log.output_tokens} "
                f"| latency: {log.latency_ms} ms"
            )