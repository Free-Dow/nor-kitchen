from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('nor_kitchen', '0001_recipe_draft'),
    ]

    operations = [
        migrations.AddField(
            model_name='recipedraft',
            name='saved_recipe_id',
            field=models.PositiveBigIntegerField(editable=False, null=True),
        ),
    ]
