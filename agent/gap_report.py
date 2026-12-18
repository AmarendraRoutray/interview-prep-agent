"""Gap report: compares a job description with a resume.

IMPORTANT DESIGN IDEA: the matched / missing lists are computed in plain Python, NOT by the LLM.
Python is exact and repeatable, and every match comes with the resume line that proves it.
The LLM only writes the human-readable summary and the list of topics to prepare, and it is
told that it may not change the lists.

Flow:  JD analysis + resume text -> match each JD skill -> (optional) LLM summary -> GapReport row
"""

import json
import re
from datetime import date

from agent.grounding import is_grounded, tokenize
from agent.llm import LLMProvider, generate_structured, get_provider
from agent.prompt_loader import load_prompt
from agent.schemas import GapSummary
from jobs.models import Application, GapReport

PROMPT_NAME = "gap_report_v3"
MAX_EVIDENCE_CHARS = 200  # keep the saved evidence line short
_CLOSING_TAG = "</gap_data>"

# Importance of a JD skill, strongest first. The same skill can appear in several JD lists;
# the first (strongest) importance wins.
_JD_LISTS = (
    ("must_have_skills", "must_have"),
    ("nice_to_have_skills", "nice_to_have"),
    ("technologies_in_responsibilities", "named_in_duties"),
)

# Skills that a resume often proves with a DIFFERENT word. Key = the JD skill, value = phrases
# that count as "related" evidence. Keys are written the way tokenize() normalizes text
# (lowercase, plurals removed, punctuation dropped). Keep this list short and honest: a match
# found this way is labeled "related", never "exact".
SKILL_ALIASES = {
    "sql": ["postgresql", "mysql", "sqlite"],
    "rest api": ["restful api", "rest architecture"],
    "rest api design": ["restful api", "rest architecture"],
    "ci cd": ["github actions"],
    "drf": ["django rest framework"],
    "django rest framework": ["drf"],
    "postgres": ["postgresql"],
    "postgresql": ["postgres"],
    "javascript": ["js", "es6"],
}


class GapReportError(Exception):
    """A gap report cannot be built yet (for example the JD was not analyzed)."""


def _norm(skill: str) -> str:
    """Normalized form used to compare skill names: 'REST APIs' -> 'rest api'."""
    return " ".join(tokenize(skill))


def collect_jd_skills(analysis: dict) -> list[tuple[str, str]]:
    """Return [(skill, importance), ...] from a JD analysis, without duplicates."""
    pairs: list[tuple[str, str]] = []
    seen: set[str] = set()
    for key, importance in _JD_LISTS:  # strongest importance first, so it wins on duplicates
        for skill in analysis.get(key, []):
            norm = _norm(skill)
            if norm and norm not in seen:
                seen.add(norm)
                pairs.append((skill.strip(), importance))
    return pairs


def find_evidence(skill: str, resume_text: str) -> tuple[str, str] | None:
    """Look for proof of `skill` in the resume. Returns (resume line, match_type) or None.

    match_type is "exact" when the skill itself appears on a line of the resume, or "related"
    when only an alias from SKILL_ALIASES does. Checking line by line (not the whole text)
    stops unrelated words from different parts of the resume from combining into a false match.
    """
    lines = [line.strip() for line in resume_text.splitlines() if line.strip()]
    for line in lines:
        if is_grounded(skill, line):
            return line[:MAX_EVIDENCE_CHARS], "exact"
    for alias in SKILL_ALIASES.get(_norm(skill), []):
        for line in lines:
            if is_grounded(alias, line):
                return line[:MAX_EVIDENCE_CHARS], "related"
    return None


_MONTHS = {
    name: number
    for number, name in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"],
        start=1,
    )
}
_PRESENT_WORDS = {"present", "current", "now", "ongoing", "till date", "to date"}

def _to_year_month(text: str | None, today: date) -> tuple[int, int] | None:
    """Turn 'Apr 2024', 'April 2024', '2019' or 'Present' into (year, month); None if unclear."""
    if not text:
        return None
    cleaned = text.strip().lower()
    if cleaned in _PRESENT_WORDS:
        return today.year, today.month  # "Present" means up to today
    # "Apr 2024" or "April 2024": only the first three letters of the month are used.
    month_year = re.match(r"^([a-z]{3,9})\.?\s+(\d{4})$", cleaned)
    if month_year and month_year.group(1)[:3] in _MONTHS:
        return int(month_year.group(2)), _MONTHS[month_year.group(1)[:3]]
    # A bare year such as "2019" counts as January of that year.
    year_only = re.match(r"^(\d{4})$", cleaned)
    if year_only:
        return int(year_only.group(1)), 1
    return None

def duration_months(start: str | None, end: str | None, today: date) -> int | None:
    """Whole months between two resume dates, counted conservatively (Apr 2024 to Aug 2025 = 16).

    Returns None when either date cannot be read, so the model is told "cannot be checked"
    instead of being handed a guess.
    """
    first, last = _to_year_month(start, today), _to_year_month(end, today)
    if first is None or last is None:
        return None
    # (year difference x 12) + month difference; never negative.
    return max((last[0] - first[0]) * 12 + (last[1] - first[1]), 0)

def experience_entries(parsed: dict, today: date) -> list[dict]:
    """The candidate's jobs from the parsed resume, each with a Python-calculated duration."""
    return [
        {
            "company": job.get("company"),
            "title": job.get("title"),
            "start": job.get("start"),
            "end": job.get("end"),
            "duration_months": duration_months(job.get("start"), job.get("end"), today),
            "technologies": job.get("technologies", []),
        }
        for job in parsed.get("experience", [])
    ]
    
def required_months(years_text: str | None) -> int | None:
    """Months of experience a JD asks for: '2+ years' -> 24, '2-4 years' -> 24, '5 years' -> 60.

    Takes the first number in the text (the lower bound of a range). None if there is no number.
    """
    match = re.search(r"\d+(?:\.\d+)?", years_text or "")
    return round(float(match.group()) * 12) if match else None


def experience_check(analysis: dict, parsed: dict, today: date) -> dict:
    """The experience facts the model needs, all calculated here in Python.

    months_by_required_skill: for each must-have skill, the total months spent in jobs whose
    technologies name that skill. This stops "total years" from hiding that only part of the
    experience used the skill the job asks for. Skills no job names are left out.
    """
    jobs = experience_entries(parsed, today)
    months_by_skill = {}
    for skill in analysis.get("must_have_skills", []):
        # A job counts once for a skill, even if it names the skill twice (Django + DRF).
        months = sum(
            job["duration_months"] or 0
            for job in jobs
            if any(is_grounded(skill, tech) for tech in job["technologies"])
        )
        if months:
            months_by_skill[skill] = months
    return {
        "required_months": required_months(analysis.get("years_experience_required")),
        "total_months_all_jobs": sum(job["duration_months"] or 0 for job in jobs),
        "months_by_required_skill": months_by_skill,
    }

def build_prompt(
    analysis: dict, parsed: dict, matched: list, missing: list, today: date | None = None
) -> str:
    """Build the data block for the summary call. The lists are included as FINAL facts."""
    today = today or date.today()  # tests pass a fixed date so results never change
    data = {
        "role_title": analysis.get("role_title"),
        "seniority": analysis.get("seniority"),
        "years_experience_required": analysis.get("years_experience_required"),
        "as_of": today.isoformat(),
        "candidate_experience_stated": parsed.get("total_experience_stated"),
        "candidate_experience": experience_entries(parsed, today),
        "experience_check": experience_check(analysis, parsed, today),  # facts, from Python
        "candidate_skills": parsed.get("skills", []),
        "candidate_skills_in_progress": parsed.get("skills_in_progress", []),
        "matched": matched,
        "missing": missing,
    }
    # The values came from earlier model output, so remove any fake closing tag.
    payload = json.dumps(data, ensure_ascii=False, indent=2).replace(_CLOSING_TAG, "")
    return (
        "Write the gap summary for the data between the tags.\n\n"
        f"<gap_data>\n{payload}\n</gap_data>"
    )


def build_gap_report(
    application: Application,
    *,
    user=None,
    provider: LLMProvider | None = None,
    with_summary: bool = True,
    today: date | None = None,
) -> GapReport:
    """Create and return a GapReport for `application`.

    with_summary=False skips the LLM completely (no quota used): you still get the exact
    matched / missing lists, and weak_areas is simply the missing must-have skills.
    """
    jd, resume = application.jd, application.resume

    # --- 1. Make sure everything needed exists ---
    if resume is None:
        raise GapReportError("This application has no resume attached.")
    if jd.user_id != resume.user_id:
        raise GapReportError("The job description and the resume belong to different users.")
    if not jd.analysis_json:
        raise GapReportError("The job description is not analyzed yet. Run analyze_jd first.")
    if not resume.parsed_json:
        raise GapReportError("The resume is not parsed yet. Run parse_resume first.")
    skills = collect_jd_skills(jd.analysis_json)
    if not skills:
        raise GapReportError("The job description analysis contains no skills to compare.")

    # --- 2. Exact, repeatable matching in plain Python ---
    matched: list[dict] = []
    missing: list[dict] = []
    for skill, importance in skills:
        found = find_evidence(skill, resume.raw_text)
        if found:
            evidence, match_type = found
            matched.append(
                {
                    "skill": skill,
                    "importance": importance,
                    "match_type": match_type,
                    "evidence": evidence,
                }
            )
        else:
            missing.append({"skill": skill, "importance": importance})

    # Default (no LLM): topics to prepare = required skills that are missing.
    weak_areas = [item["skill"] for item in missing if item["importance"] == "must_have"]
    summary, model_name, prompt_version = "", "", ""

    # --- 3. Optional: let the LLM write the summary and the prepare-topics ---
    if with_summary:
        provider = provider or get_provider()
        result = generate_structured(
            purpose="gap_report",
            system=load_prompt(PROMPT_NAME),
            prompt=build_prompt(jd.analysis_json, resume.parsed_json, matched, missing, today),
            schema=GapSummary,
            user=user or application.user,
            prompt_version=PROMPT_NAME,
            provider=provider,
        )
        summary, weak_areas = result.summary, result.weak_areas
        model_name, prompt_version = provider.model, PROMPT_NAME

    # --- 4. Save. The lists come from Python; only summary/weak_areas may come from the LLM ---
    return GapReport.objects.create(
        application=application,
        matched_skills=matched,
        missing_skills=missing,
        weak_areas=weak_areas,
        summary=summary,
        model_name=model_name,
        prompt_version=prompt_version,
    )


def coverage(report: GapReport) -> dict:
    """Simple numbers for display: how many JD skills (and must-haves) the resume covers."""

    def count(items, importance=None):
        return sum(1 for item in items if importance is None or item["importance"] == importance)

    must_matched = count(report.matched_skills, "must_have")
    must_missing = count(report.missing_skills, "must_have")
    return {
        "must_have_matched": must_matched,
        "must_have_total": must_matched + must_missing,
        "matched": count(report.matched_skills),
        "total": count(report.matched_skills) + count(report.missing_skills),
    }