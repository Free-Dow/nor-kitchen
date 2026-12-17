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
    ai_provider_id = models.PositiveBigIntegerField(null=True, editable=False)
    provider = models.CharField(max_length=8, default='direct', editable=False)
    paperclip_issue_id = models.UUIDField(null=True, unique=True, editable=False)
    shef_agent_id = models.UUIDField(null=True, editable=False)


class ShefTurn(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    draft = models.ForeignKey(RecipeDraft, on_delete=models.CASCADE, related_name='shef_turns')
    revision = models.PositiveIntegerField()
    kind = models.CharField(max_length=4)
    payload = models.JSONField()
    attempted_at = models.DateTimeField(null=True)
    comment_id = models.UUIDField(null=True)
    reply_id = models.UUIDField(null=True, unique=True)
    reply = models.TextField(blank=True)
    error = models.CharField(max_length=32, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['draft', 'revision', 'kind'], name='nor_unique_shef_turn'),
        ]
