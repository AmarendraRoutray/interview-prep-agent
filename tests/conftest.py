import pytest
from django.contrib.auth import get_user_model

from jobs.models import Application, JobDescription
from resumes.models import Resume


@pytest.fixture
def user(db):
    return get_user_model().objects.create_user(
        username="amar", email="amar@example.com", password="pass12345"
    )


@pytest.fixture
def other_user(db):
    return get_user_model().objects.create_user(
        username="other", email="other@example.com", password="pass12345"
    )


@pytest.fixture
def resume(user):
    return Resume.objects.create(user=user, title="Backend resume", raw_text="Python, Django, DRF")


@pytest.fixture
def jd(user):
    return JobDescription.objects.create(
        user=user,
        company="Acme",
        role_title="Python Developer",
        raw_text="We need Python, Django and PostgreSQL.",
    )


@pytest.fixture
def application(user, jd, resume):
    return Application.objects.create(user=user, jd=jd, resume=resume)
