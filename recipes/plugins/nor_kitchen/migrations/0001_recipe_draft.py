import uuid

from django.conf import settings
from django.db import migrations, models
from django.db.models import CASCADE


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ('cookbook', '0243_auto_20261018_1149'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='RecipeDraft',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('revision', models.PositiveIntegerField(default=1)),
                ('preview', models.JSONField()),
                ('questions', models.JSONField(default=list)),
                ('owner', models.ForeignKey(on_delete=CASCADE, to=settings.AUTH_USER_MODEL)),
                ('space', models.ForeignKey(on_delete=CASCADE, to='cookbook.space')),
            ],
        ),
    ]
