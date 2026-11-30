from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("mmt_motm", "0021_extraction_priority")]

    operations = [
        migrations.AddField(
            model_name="timespan",
            name="label",
            field=models.CharField(blank=True, default="", max_length=200),
        )
    ]
