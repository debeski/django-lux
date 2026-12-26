import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('document_files_app', '0005_ware'),
    ]

    operations = [
        migrations.CreateModel(
            name='WareLine',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('label', models.CharField(max_length=50)),
                ('ware', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='lines', to='document_files_app.ware')),
            ],
        ),
    ]
