from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from backup.views import generar_sql_respaldo, probar_conexion


class Command(BaseCommand):
    """Genera una copia de seguridad SQL automática con rotación de archivos."""

    help = 'Genera una copia de seguridad automática de la base de datos y rota respaldos antiguos.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--output-dir',
            dest='output_dir',
            default=str(Path(settings.BASE_DIR) / 'backups' / 'automaticos'),
            help='Directorio donde se guardarán las copias automáticas.',
        )
        parser.add_argument(
            '--keep',
            type=int,
            default=7,
            help='Cantidad máxima de respaldos automáticos a conservar (0 desactiva la rotación).',
        )

    def handle(self, *args, **options):
        keep = options['keep']
        if keep < 0:
            raise CommandError('El parámetro --keep debe ser mayor o igual a 0.')

        if not probar_conexion():
            raise CommandError('No fue posible conectar con la base de datos activa.')

        try:
            motor, contenido_sql = generar_sql_respaldo()
        except Exception as exc:
            raise CommandError(f'Error generando respaldo automático: {exc}') from exc

        if not contenido_sql or not contenido_sql.strip():
            raise CommandError('El respaldo SQL generado está vacío.')

        carpeta_salida = Path(options['output_dir'])
        carpeta_salida.mkdir(parents=True, exist_ok=True)

        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
        nombre_archivo = f'auto_backup_{motor}_{timestamp}.sql'
        ruta_archivo = carpeta_salida / nombre_archivo
        ruta_archivo.write_text(contenido_sql, encoding='utf-8')

        eliminados = []
        if keep > 0:
            archivos = sorted(carpeta_salida.glob('auto_backup_*.sql'))
            for archivo_viejo in archivos[:-keep]:
                try:
                    archivo_viejo.unlink()
                    eliminados.append(archivo_viejo.name)
                except OSError:
                    pass

        tamano = ruta_archivo.stat().st_size
        self.stdout.write(
            self.style.SUCCESS(
                f'Respaldo automático generado: {ruta_archivo} ({tamano} bytes, motor={motor}).'
            )
        )
        if eliminados:
            self.stdout.write(f'Rotación aplicada: eliminados {len(eliminados)} respaldos antiguos.')
