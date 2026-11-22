from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """Custom user model from day one, so it can be extended later without painful migrations."""

    email = models.EmailField(unique=True)

    def __str__(self):
        return self.username
