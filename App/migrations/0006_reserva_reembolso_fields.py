from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('App', '0005_reserva_motivo_resolucion_cancelacion'),
    ]

    operations = [
        migrations.AddField(model_name='reserva', name='monto_reembolsable', field=models.DecimalField(decimal_places=2, default=0, max_digits=12, verbose_name='Monto reembolsable')),
        migrations.AddField(model_name='reserva', name='estado_reembolso', field=models.CharField(blank=True, choices=[('pendiente', 'Pendiente'), ('nota_credito', 'Nota de crédito / saldo a favor'), ('pagado', 'Reembolsado / pagado')], default='pendiente', max_length=20, verbose_name='Estado del reembolso')),
        migrations.AddField(model_name='reserva', name='banco_reembolso', field=models.CharField(blank=True, max_length=100, verbose_name='Banco del reembolso')),
        migrations.AddField(model_name='reserva', name='referencia_reembolso', field=models.CharField(blank=True, max_length=100, verbose_name='Referencia del reembolso')),
        migrations.AddField(model_name='reserva', name='fecha_reembolso', field=models.DateTimeField(blank=True, null=True, verbose_name='Fecha del reembolso')),
    ]
