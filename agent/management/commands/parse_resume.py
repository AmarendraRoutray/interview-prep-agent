"""Parse a resume from the terminal.

Examples:
    python manage.py parse_resume samples/resume.txt --title "Backend resume"
    python manage.py parse_resume --id 2
"""

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from agent.cli_helpers import get_owner
from agent.llm import LLMError
from agent.resume_parser import ResumeParseError, parse_resume
from resumes.models import Resume


class Command(BaseCommand):
    help = "Parse a resume (from a text file, or an existing one by --id)."

    def add_arguments(self, parser):
        parser.add_argument("file", nargs="?", help="Path to a text file with the resume")
        parser.add_argument("--id", type=int, help="Parse an existing Resume by id")
        parser.add_argument("--username", help="Owner of the new resume (default: first superuser)")
        parser.add_argument("--title", default="", help="Title for the new resume")

    def handle(self, *args, **options):
        # 1. Get a Resume (new from a file, or existing by id).
        resume = self._get_or_create_resume(options)

        # 2. Run the parser. Turn expected errors into a clean one-line message.
        try:
            profile = parse_resume(resume)
        except (ResumeParseError, LLMError) as exc:
            raise CommandError(str(exc)) from exc

        # 3. Print the result in a readable form.
        resume.refresh_from_db()
        self.stdout.write(self.style.SUCCESS(f"Parsed resume #{resume.pk}: {resume.title}"))
        self.stdout.write(f"Headline: {profile.headline or 'not stated'}")
        self.stdout.write(f"Experience stated: {profile.total_experience_stated or 'not stated'}")
        self._section("Skills", profile.skills)
        self._section("Currently learning (not counted as experience)", profile.skills_in_progress)
        self._section(
            "Experience",
            [
                f"{job.company} - {job.title or 'title not stated'} "
                f"({job.start or '?'} to {job.end or '?'}): {', '.join(job.technologies)}"
                for job in profile.experience
            ],
        )
        self._section("Projects", [f"{p.name}: {p.description}" for p in profile.projects])
        self._section(
            "Education",
            [f"{e.institution} - {e.degree or 'degree not stated'} ({e.period or '?'})"
             for e in profile.education],
        )
        # Show the guardrail results: things the model returned that the resume never says.
        saved = resume.parsed_json
        for key, label in (
            ("unverified_skills", "Skills not found in the resume text"),
            ("unverified_entities", "Names not found in the resume text"),
        ):
            if saved.get(key):
                self.stdout.write(self.style.WARNING(f"{label}: " + ", ".join(saved[key])))

    def _section(self, title, items):
        """Print a title and a bulleted list ("(none)" when the list is empty)."""
        self.stdout.write(f"\n{title}:")
        for item in items or ["(none)"]:
            self.stdout.write(f"  - {item}")

    def _get_or_create_resume(self, options):
        if options["id"]:
            try:
                return Resume.objects.get(pk=options["id"])
            except Resume.DoesNotExist as exc:
                raise CommandError(f"No Resume with id {options['id']}.") from exc

        if not options["file"]:
            raise CommandError("Give a text file path, or use --id.")
        try:
            with open(options["file"], encoding="utf-8") as handle:
                text = handle.read()
        except OSError as exc:
            raise CommandError(f"Cannot read file: {exc}") from exc

        return Resume.objects.create(
            user=get_owner(options["username"]),
            title=options["title"] or Path(options["file"]).stem,  # default: the file name
            raw_text=text,
        )