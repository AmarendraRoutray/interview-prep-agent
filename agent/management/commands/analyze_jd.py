"""Analyze a job description from the terminal.

Examples:
    python manage.py analyze_jd samples/acme_python.txt --company "Acme"
    python manage.py analyze_jd --id 3
"""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from agent.jd_analyzer import JDAnalysisError, analyze_job_description
from agent.llm import LLMError
from jobs.models import JobDescription


class Command(BaseCommand):
    help = "Analyze a job description (from a text file, or an existing one by --id)."

    def add_arguments(self, parser):
        # Declares the options you can type after the command name.
        parser.add_argument("file", nargs="?", help="Path to a text file with the JD")
        parser.add_argument("--id", type=int, help="Analyze an existing JobDescription by id")
        parser.add_argument("--username", help="Owner of the new JD (default: first superuser)")
        parser.add_argument("--company", default="", help="Company name for the new JD")
        parser.add_argument("--title", default="", help="Role title for the new JD")

    def handle(self, *args, **options):
        # 1. Get a JobDescription (new from a file, or existing by id).
        jd = self._get_or_create_jd(options)

        # 2. Run the analyzer. Turn expected errors into a clean one-line message.
        try:
            analysis = analyze_job_description(jd)
        except (JDAnalysisError, LLMError) as exc:
            raise CommandError(str(exc)) from exc

        # 3. Print the result in a readable form.
        jd.refresh_from_db()  # reload, because the analyzer saved new values
        self.stdout.write(self.style.SUCCESS(f"Analyzed JD #{jd.pk}: {jd}"))
        self.stdout.write(f"Seniority: {analysis.seniority} | Experience: "
                          f"{analysis.years_experience_required or 'not stated'}")
        self.stdout.write(f"Location: {analysis.location or 'not stated'} "
                          f"| Work mode: {analysis.work_mode}")
        self._section("Must-have skills", analysis.must_have_skills)
        self._section("Nice-to-have skills", analysis.nice_to_have_skills)
        self._section("Technologies named in responsibilities",
                      analysis.technologies_in_responsibilities)
        self._section("Responsibilities", analysis.responsibilities)
        self._section("Likely interview topics", analysis.likely_interview_topics)
        self._section("Red flags", analysis.red_flags)
        # Show the grounding check result: skills the model returned that the JD never mentions.
        unverified = jd.analysis_json.get("unverified_skills", [])
        if unverified:
            self.stdout.write(self.style.WARNING(
                "Not found in the JD text (check these): " + ", ".join(unverified)
            ))

    def _section(self, title, items):
        """Print a title and a bulleted list ("(none)" when the list is empty)."""
        self.stdout.write(f"\n{title}:")
        for item in items or ["(none)"]:
            self.stdout.write(f"  - {item}")

    def _get_or_create_jd(self, options):
        # Option A: an existing JD by id.
        if options["id"]:
            try:
                return JobDescription.objects.get(pk=options["id"])
            except JobDescription.DoesNotExist as exc:
                raise CommandError(f"No JobDescription with id {options['id']}.") from exc

        # Option B: read a text file and create a new JD from it.
        if not options["file"]:
            raise CommandError("Give a text file path, or use --id.")
        try:
            with open(options["file"], encoding="utf-8") as handle:
                text = handle.read()
        except OSError as exc:
            raise CommandError(f"Cannot read file: {exc}") from exc

        return JobDescription.objects.create(
            user=self._get_user(options["username"]),
            company=options["company"],
            role_title=options["title"],
            raw_text=text,
        )

    def _get_user(self, username):
        """The owner of a new JD: the named user, or else the first superuser."""
        users = get_user_model().objects
        if username:
            try:
                return users.get(username=username)
            except get_user_model().DoesNotExist as exc:
                raise CommandError(f"No user named '{username}'.") from exc
        user = users.filter(is_superuser=True).order_by("id").first()
        if user is None:
            raise CommandError("No superuser found. Run createsuperuser or pass --username.")
        return user
