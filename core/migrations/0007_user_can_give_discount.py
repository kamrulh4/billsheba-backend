from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0006_user_permissions'),
    ]

    operations = [
        migrations.AddField(
            model_name='user',
            name='can_give_discount',
            field=models.BooleanField(default=False, help_text='May waive part of a bill when collecting (admins and managers always may).'),
        ),
    ]
