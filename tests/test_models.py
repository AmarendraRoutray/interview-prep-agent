import pytest
from django.db import IntegrityError

from agent.models import LLMCallLog
from jobs.models import Application, GapReport, JobDescription
from resumes.models import Resume


def test_email_must_be_unique(user, django_user_model):
    with pytest.raises(IntegrityError):
        django_user_model.objects.create_user(
            username="dup", email=user.email, password="pass12345"
        )


def test_resume_defaults(resume):
    assert resume.parsed_json == {}
    assert resume.is_active is True
    assert str(resume) == "Backend resume (amar)"


def test_jd_analysis_is_empty_until_analyzed(jd):
    assert jd.analysis_json is None
    assert str(jd) == "Python Developer at Acme"


def test_jd_str_falls_back_to_id(user):
    jd = JobDescription.objects.create(user=user, raw_text="text only")
    assert str(jd) == f"JD #{jd.pk}"


def test_application_defaults_to_saved(application):
    assert application.status == Application.Status.SAVED
    assert application.applied_on is None


def test_deleting_resume_keeps_application(application, resume):
    resume.delete()
    application.refresh_from_db()
    assert application.resume is None


def test_deleting_jd_removes_application(application, jd):
    jd.delete()
    assert not Application.objects.filter(pk=application.pk).exists()


def test_application_can_have_multiple_gap_reports(application):
    GapReport.objects.create(application=application, summary="first", prompt_version="v1")
    GapReport.objects.create(application=application, summary="second", prompt_version="v2")
    assert application.gap_reports.count() == 2
    assert application.gap_reports.first().summary == "second"  # newest first


def test_gap_report_json_fields_default_to_lists(application):
    report = GapReport.objects.create(application=application)
    assert report.matched_skills == []
    assert report.missing_skills == []
    assert report.weak_areas == []


def test_deleting_user_removes_their_data(user, application):
    user.delete()
    assert not Resume.objects.exists()
    assert not JobDescription.objects.exists()
    assert not Application.objects.exists()


def test_llm_call_log_survives_user_deletion(user):
    log = LLMCallLog.objects.create(user=user, purpose="jd_analyzer", model="test-model")
    user.delete()
    log.refresh_from_db()
    assert log.user is None
    assert log.success is True
    assert str(log) == "jd_analyzer / test-model (ok)"
