"""Pydantic schemas for structured LLM output. The model must return JSON matching these.

A schema is the "contract" with the model: which fields exist, their types, and which values
are allowed. We pass it to Gemini (so it shapes its output) AND use it again to validate the
reply (never trust the model blindly).
"""

from typing import Literal

from pydantic import BaseModel, Field

# Literal = only these exact strings are valid. Anything else (e.g. "wizard") fails validation.
Seniority = Literal["intern", "junior", "mid", "senior", "lead", "unspecified"]
WorkMode = Literal["onsite", "hybrid", "remote", "unspecified"]


class JDAnalysis(BaseModel):
    """Structured reading of one job description. Every field must come from the text.

    `str | None` means "a string or null". We allow null so the model can honestly say
    "not stated" instead of inventing a value. The Field(description=...) text is sent to the
    model along with the schema, so it works like extra instructions for each field.
    """

    role_title: str | None = Field(description="Job title exactly as stated, or null")
    company: str | None = Field(description="Company name if stated, or null")
    seniority: Seniority = Field(description="Level implied by the title or stated years")
    years_experience_required: str | None = Field(
        description="Stated experience requirement as short text, for example '2-4 years', or null"
    )
    must_have_skills: list[str] = Field(description="Required skills, short names, one per item")
    nice_to_have_skills: list[str] = Field(description="Preferred or bonus skills, short names")
    technologies_in_responsibilities: list[str] = Field(
        description="Tools or technologies named only in the responsibilities, short names"
    )
    responsibilities: list[str] = Field(description="Up to 8 short responsibilities")
    domain: str | None = Field(description="Industry or product area if stated, or null")
    location: str | None = Field(description="Job location if stated, or null")
    work_mode: WorkMode = Field(description="onsite, hybrid or remote if stated")
    red_flags: list[str] = Field(description="Concrete issues visible in the text, often empty")
    likely_interview_topics: list[str] = Field(
        description="Up to 8 topics based on the required skills and responsibilities"
    )
