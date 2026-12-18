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

class ExperienceEntry(BaseModel):
    """One job from the resume. Values are copied from the text, not rewritten."""
    
    company: str = Field(description="Company name exactly as written")
    title: str | None = Field(description="Job title exactly as written, or null")
    start: str | None = Field(description="Start date as written, for example 'Apr 2024', or null")
    end: str | None = Field(description="End date as written, or 'Present', or null")
    summary: str = Field(description="One short sentence describing the role, from the text")
    technologies: list[str] = Field(description="Tools named in THIS role's text, short names")

class ProjectEntry(BaseModel):
    """A project the resume describes (usually a personal or academic project)."""

    name: str = Field(description="Project name as written")
    description: str = Field(description="One short sentence from the text")
    technologies: list[str] = Field(description="Tools named for this project, short names")

class EducationEntry(BaseModel):
    institution: str = Field(description="School or university name as written")
    degree: str | None = Field(description="Degree or course as written, or null")
    period: str | None = Field(description="Years as written, for example '2019 - 2023', or null")

class ResumeProfile(BaseModel):
    """Structured reading of one resume. Contact details are deliberately NOT part of it."""

    headline: str | None = Field(description="Title or one-line headline under the name, or null")
    total_experience_stated: str | None = Field(
        description="Experience the resume states about itself, for example '2.5 years', or null"
    )
    skills: list[str] = Field(description="Skills as short names, one per item, no duplicates")
    skills_in_progress: list[str] = Field(
        description="Skills the resume says the candidate is currently learning, short names"
    )
    experience: list[ExperienceEntry] = Field(description="Jobs in the order they appear")
    projects: list[ProjectEntry] = Field(description="Projects, or an empty list if none")
    education: list[EducationEntry] = Field(description="Education entries in the order given")

class GapSummary(BaseModel):
    """What the model writes for a gap report. The skill lists themselves are NOT written by
    the model: they are computed in plain Python (see agent/gap_report.py)."""

    summary: str = Field(description="3 to 5 plain sentences based only on the data provided")
    weak_areas: list[str] = Field(description="Up to 5 topics to prepare, most important first")