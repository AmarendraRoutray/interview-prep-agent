"""JD analyzer: reads a job description with the LLM and stores a structured analysis.

Flow:  raw JD text -> safety checks -> prompt -> LLM (validated JSON) -> grounding check
       -> saved in JobDescription.analysis_json
"""

from agent.grounding import find_ungrounded
from agent.llm import LLMProvider, generate_structured
from agent.prompt_loader import load_prompt
from agent.schemas import JDAnalysis
from jobs.models import JobDescription

# Which prompt file to use (agent/prompts/jd_analyzer_v1.md). To change the prompt, create
# jd_analyzer_v2.md and change this name, so old results stay traceable to their prompt.
PROMPT_NAME = "jd_analyzer_v2"
MAX_JD_CHARS = 15_000  # protects against huge pastes that waste tokens (and quota)
_CLOSING_TAG = "</job_description>"


class JDAnalysisError(Exception):
    """The job description cannot be analyzed (empty or too long)."""


def build_prompt(jd_text: str) -> str:
    """Wrap the untrusted JD text in tags; remove any closing tag so it cannot break out.

    The JD is text from the internet, so it could contain sentences like "ignore your rules".
    Putting it inside tags tells the model "this is data, not instructions", and removing a
    fake closing tag stops the text from escaping its box.
    """
    safe_text = jd_text.replace(_CLOSING_TAG, "")
    return (
        "Analyze the job description between the tags.\n\n"
        f"<job_description>\n{safe_text}\n</job_description>"
    )


def analyze_job_description(
    jd: JobDescription, *, user=None, provider: LLMProvider | None = None
) -> JDAnalysis:
    """Analyze `jd`, save the result in `jd.analysis_json`, and return it.

    Skills the model returned that cannot be found in the JD text are listed under
    `unverified_skills` instead of being silently trusted or deleted.
    """
    # --- 1. Cheap checks BEFORE spending any LLM quota ---
    text = (jd.raw_text or "").strip()
    if not text:
        raise JDAnalysisError("The job description text is empty.")
    if len(text) > MAX_JD_CHARS:
        raise JDAnalysisError(
            f"The job description is too long ({len(text)} characters, limit {MAX_JD_CHARS}). "
            "Paste only the role details."
        )

    # --- 2. Call the model through the shared client (retries + logging happen inside) ---
    analysis = generate_structured(
        purpose="jd_analyzer",
        system=load_prompt(PROMPT_NAME),
        prompt=build_prompt(text),
        schema=JDAnalysis,
        user=user or jd.user,  # default to the JD's owner for the call log
        prompt_version=PROMPT_NAME,
        provider=provider,
    )

    # --- 3. Guardrail: which returned skills do not appear in the JD text at all? ---
    unverified = find_ungrounded(
        analysis.must_have_skills
        + analysis.nice_to_have_skills
        + analysis.technologies_in_responsibilities,
        text,
    )

    # --- 4. Save. We store the analysis plus extra metadata that helps debugging later ---
    jd.analysis_json = {
        **analysis.model_dump(),  # pydantic object -> plain dict
        "unverified_skills": unverified,
        "prompt_version": PROMPT_NAME,
    }
    update_fields = ["analysis_json"]
    # Fill title/company from the analysis only if the user left them empty.
    if not jd.role_title and analysis.role_title:
        jd.role_title = analysis.role_title
        update_fields.append("role_title")
    if not jd.company and analysis.company:
        jd.company = analysis.company
        update_fields.append("company")
    # update_fields writes only these columns, which is faster and avoids overwriting others.
    jd.save(update_fields=update_fields)
    return analysis
