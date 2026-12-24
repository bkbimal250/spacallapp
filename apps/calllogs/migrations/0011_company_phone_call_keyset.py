from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models


class Migration(migrations.Migration):
    atomic = False
    dependencies = [("calllogs", "0010_company_branch_call_keyset")]
    operations = [
        AddIndexConcurrently(model_name="calllog", index=models.Index(
            models.Func("phone_number", models.Value("[^0-9]"), models.Value(""), models.Value("g"),
                        function="regexp_replace", output_field=models.CharField()),
            models.F("call_time").desc(), models.F("id").desc(), name="call_api_phone_time_idx",
        )),
    ]
