from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models


class Migration(migrations.Migration):
    atomic = False
    dependencies = [("calllogs", "0008_missedcallreminder")]
    operations = [
        AddIndexConcurrently(model_name="calllog", index=models.Index(fields=["-call_time", "-id"], name="call_api_time_id_idx")),
    ]
