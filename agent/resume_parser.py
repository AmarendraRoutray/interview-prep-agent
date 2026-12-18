"""Resume parser: reads a resume with the LLM and stores a structured profile.

Flow:  raw resume text -> safety checks -> prompt -> LLM (validated JSON) -> grounding checks
       -> saved in Resume.parsed_json

Same pattern as agent/jd_analyzer.py, so once you understand one you understand both.
"""

from agent.grounding import find_ungrounded
from agent.llm import LLMProvider, generate_structured
from agent.prompt_loader import load_prompt
from agent.schemas import ResumeProfile
from resumes.models import Resume

PROMPT_NAME = "resume_parser_v2"
MAX_RESUME_CHARS = 20_000  # a normal resume is 3,000-8,000 characters
_CLOSING_TAG = "</resume>"


class ResumeParseError(Exception):
    """The resume cannot be parsed (empty or too long)."""


def build_prompt(resume_text: str) -> str:
    """Wrap the resume text in tags and remove any fake closing tag (prompt-injection guard)."""
    safe_text = resume_text.replace(_CLOSING_TAG, "")
    return (
        "Extract the information from the resume between the tags.\n\n"
        f"<resume>\n{safe_text}\n</resume>"
    )


def parse_resume(
    resume: Resume, *, user=None, provider: LLMProvider | None = None
) -> ResumeProfile:
    """Parse `resume`, save the result in `resume.parsed_json`, and return it.

    Two things the model returned are double-checked against the original text:
      * skills        -> `unverified_skills` lists any that cannot be found in the resume
      * company and school names -> `unverified_entities` lists any that cannot be found
    """
    # --- 1. Cheap checks before spending any LLM quota ---
    text = (resume.raw_text or "").strip()
    if not text:
        raise ResumeParseError("The resume text is empty.")
    if len(text) > MAX_RESUME_CHARS:
        raise ResumeParseError(
            f"The resume is too long ({len(text)} characters, limit {MAX_RESUME_CHARS}). "
            "Paste plain text without images or long attachments."
        )

    # --- 2. Call the model through the shared client (retries + logging happen inside) ---
    profile = generate_structured(
        purpose="resume_parser",
        system=load_prompt(PROMPT_NAME),
        prompt=build_prompt(text),
        schema=ResumeProfile,
        user=user or resume.user,
        prompt_version=PROMPT_NAME,
        provider=provider,
    )

    # --- 3. Guardrails: is everything the model returned really in the resume? ---
    unverified_skills = find_ungrounded(profile.skills + profile.skills_in_progress, text)
    entities = [job.company for job in profile.experience]
    entities += [school.institution for school in profile.education]
    unverified_entities = find_ungrounded(entities, text)

    # --- 4. Save the profile plus the guardrail results ---
    resume.parsed_json = {
        **profile.model_dump(),
        "unverified_skills": unverified_skills,
        "unverified_entities": unverified_entities,
        "prompt_version": PROMPT_NAME,
    }
    # updated_at has auto_now=True, but it only refreshes if we list it in update_fields.
    resume.save(update_fields=["parsed_json", "updated_at"])
    return profile