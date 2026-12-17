import uuid

from django.conf import settings
from django.db import models


class RecipeDraft(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    space = models.ForeignKey('cookbook.Space', on_delete=models.CASCADE)
    revision = models.PositiveIntegerField(default=1)
    preview = models.JSONField()
    questions = models.JSONField(default=list)
    # Retain the save receipt when the native recipe is deleted.
    saved_recipe_id = models.PositiveBigIntegerField(null=True, editable=False)
