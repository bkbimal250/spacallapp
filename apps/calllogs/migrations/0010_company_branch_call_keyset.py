from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models


class Migration(migrations.Migration):
    atomic = False
    dependencies = [("calllogs", "0009_company_call_keyset")]
    operations = [
        AddIndexConcurrently(model_name="calllog", index=models.Index(fields=["branch", "-call_time", "-id"], name="call_api_branch_time_id_idx")),
    ]
