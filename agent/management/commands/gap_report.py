"""Compare an analyzed job description with a parsed resume.

Examples:
    python manage.py gap_report --jd 1 --resume 1
    python manage.py gap_report --jd 1 --resume 1 --skip-summary   # no LLM call, no quota used
"""

from django.core.management.base import BaseCommand, CommandError

from agent.gap_report import GapReportError, build_gap_report, coverage
from agent.llm import LLMError
from jobs.models import Application, JobDescription
from resumes.models import Resume


class Command(BaseCommand):
    help = "Build a gap report for one job description and one resume."

    def add_arguments(self, parser):
        parser.add_argument("--jd", type=int, required=True, help="JobDescription id")
        parser.add_argument("--resume", type=int, required=True, help="Resume id")
        parser.add_argument(
            "--skip-summary",
            action="store_true",  # a flag: present = True, absent = False
            help="Only do the exact matching; do not call the LLM",
        )

    def handle(self, *args, **options):
        # 1. Load both records.
        try:
            jd = JobDescription.objects.get(pk=options["jd"])
            resume = Resume.objects.get(pk=options["resume"])
        except (JobDescription.DoesNotExist, Resume.DoesNotExist) as exc:
            raise CommandError(f"Not found: {exc}") from exc
        if jd.user_id != resume.user_id:
            raise CommandError("That job description and resume belong to different users.")

        # 2. One Application per (JD, resume) pair; reuse it if it already exists.
        application, _ = Application.objects.get_or_create(user=jd.user, jd=jd, resume=resume)

        # 3. Build the report.
        try:
            report = build_gap_report(application, with_summary=not options["skip_summary"])
        except (GapReportError, LLMError) as exc:
            raise CommandError(str(exc)) from exc

        # 4. Print it.
        stats = coverage(report)
        self.stdout.write(self.style.SUCCESS(f"Gap report #{report.pk} for: {jd}"))
        self.stdout.write(
            f"Must-have skills covered: {stats['must_have_matched']}/{stats['must_have_total']} "
            f"| All JD skills covered: {stats['matched']}/{stats['total']}"
        )
        self.stdout.write("\nMatched (with the resume line that proves it):")
        for item in report.matched_skills or [{"skill": "(none)"}]:
            if "evidence" in item:
                self.stdout.write(
                    f"  + [{item['importance']}] {item['skill']} ({item['match_type']}): "
                    f"{item['evidence']}"
                )
            else:
                self.stdout.write(f"  {item['skill']}")
        self.stdout.write("\nMissing:")
        for item in report.missing_skills or [{"skill": "(none)", "importance": "-"}]:
            self.stdout.write(f"  - [{item['importance']}] {item['skill']}")
        self.stdout.write("\nWeak areas to prepare:")
        for area in report.weak_areas or ["(none)"]:
            self.stdout.write(f"  - {area}")
        if report.summary:
            self.stdout.write(f"\nSummary:\n{report.summary}")