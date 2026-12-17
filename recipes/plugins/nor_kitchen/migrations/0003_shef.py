import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('nor_kitchen', '0002_recipe_draft_save_receipt')]

    operations = [
        migrations.AddField(
            model_name='recipedraft', name='ai_provider_id',
            field=models.PositiveBigIntegerField(editable=False, null=True),
        ),
        migrations.AddField(
            model_name='recipedraft', name='provider',
            field=models.CharField(default='direct', editable=False, max_length=8),
        ),
        migrations.AddField(
            model_name='recipedraft', name='paperclip_issue_id',
            field=models.UUIDField(editable=False, null=True, unique=True),
        ),
        migrations.AddField(
            model_name='recipedraft', name='shef_agent_id',
            field=models.UUIDField(editable=False, null=True),
        ),
        migrations.CreateModel(
            name='ShefTurn',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('revision', models.PositiveIntegerField()),
                ('kind', models.CharField(max_length=4)),
                ('payload', models.JSONField()),
                ('attempted_at', models.DateTimeField(null=True)),
                ('comment_id', models.UUIDField(null=True)),
                ('reply_id', models.UUIDField(null=True, unique=True)),
                ('reply', models.TextField(blank=True)),
                ('error', models.CharField(blank=True, max_length=32)),
                ('draft', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name='shef_turns', to='nor_kitchen.recipedraft',
                )),
            ],
            options={
                'constraints': [models.UniqueConstraint(fields=['draft', 'revision', 'kind'], name='nor_unique_shef_turn')],
            },
        ),
    ]
