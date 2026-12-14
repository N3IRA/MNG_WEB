from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('App', '0004_modificacionreserva'),
    ]

    operations = [
        migrations.AddField(
            model_name='reserva',
            name='motivo_resolucion_cancelacion',
            field=models.TextField(blank=True, verbose_name='Motivo administrativo de la resolución'),
        ),
    ]
