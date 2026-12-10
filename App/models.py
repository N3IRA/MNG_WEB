from decimal import Decimal
from django.db import models
from django.db.models.functions import Lower
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, MaxValueValidator
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
import re
import os
import json
import urllib.request
import logging
import ssl
from django.urls import reverse
from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.templatetags.static import static
from datetime import datetime, time, timedelta


class PositiveTinyIntegerField(models.PositiveSmallIntegerField):
    def db_type(self, connection):
        if connection.settings_dict['ENGINE'] == 'django.db.backends.mysql':
            return 'tinyint unsigned'
        return 'integer'

logger = logging.getLogger(__name__)

# ==============================================================================
# USUARIO
# ==============================================================================

class Usuario(AbstractUser):
    """
    Modelo de usuario personalizado que extiende AbstractUser con campos adicionales
    como rol, tipo de documento, teléfono e imagen de perfil.
    """
    id = models.BigAutoField(primary_key=True)

    class Roles(models.IntegerChoices):
        ADMIN = 1, 'Administrador'
        CLIENTE = 2, 'Cliente'
        GUIA = 3, 'Guía Turístico'

    class TipoDocumento(models.TextChoices):
        CC = 'CC', 'Cédula de Ciudadanía'
        CE = 'CE', 'Cédula de Extranjería'
        PASAPORTE = 'PASAPORTE', 'Pasaporte'

    username = models.CharField(max_length=50, unique=True, verbose_name='Nombre de Usuario')
    email = models.EmailField(max_length=254, unique=True, error_messages={'unique': 'Ya existe un usuario registrado con este correo electrónico.'}, verbose_name='Correo Electrónico')
    last_login = models.DateTimeField(blank=True, null=True, verbose_name='Último inicio de sesión')
    rol = models.PositiveSmallIntegerField(choices=Roles.choices, default=Roles.CLIENTE, verbose_name='Rol')
    tipo_documento = models.CharField(max_length=20, choices=TipoDocumento.choices, verbose_name='Tipo de Documento')
    numero_documento = models.CharField(max_length=20, unique=True, verbose_name='Número de Documento')
    telefono = models.CharField(max_length=15, verbose_name='Teléfono')
    residencia = models.CharField(max_length=100, blank=True, verbose_name='Residencia de Origen')
    imagen_perfil = models.ImageField(upload_to='perfiles/', null=True, blank=True, verbose_name='Imagen de Perfil')
    pais = models.CharField(max_length=3, blank=True, verbose_name='País')
    departamento = models.IntegerField(null=True, blank=True, verbose_name='Departamento')
    ciudad = models.IntegerField(null=True, blank=True, verbose_name='Ciudad')
    numero_tarjeta_profesional = models.CharField(max_length=50, blank=True, null=True, verbose_name='Licencia de Turismo')
    experiencia_anos = models.PositiveIntegerField(null=True, blank=True, verbose_name='Años de Experiencia')
    experiencia_fecha = models.DateField(null=True, blank=True, verbose_name='Fecha de Inicio de Experiencia')
    descripcion_experiencia = models.TextField(blank=True, null=True, verbose_name='Descripción de la Experiencia')
    entidad_salud = models.CharField(max_length=100, blank=True, null=True, verbose_name='Entidad de Salud')
    saldo_favor = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        verbose_name='Saldo a Favor'
    )

    REQUIRED_FIELDS = ['email', 'tipo_documento', 'numero_documento', 'telefono']

    def clean(self):
        super().clean()

    def save(self, *args, **kwargs):
        if self.username:
            self.username = self.username.strip()
        if self.email:
            self.email = self.email.strip().lower()
        if self.telefono is not None:
            self.telefono = self.telefono.strip()
        if self.numero_documento is not None:
            self.numero_documento = self.numero_documento.strip()
        if self.numero_tarjeta_profesional is not None:
            self.numero_tarjeta_profesional = self.numero_tarjeta_profesional.strip() or None

        # Garantiza que si es superusuario de Django, tome automáticamente el rol ADMIN
        if self.is_superuser and self.rol != self.Roles.ADMIN:
            self.rol = self.Roles.ADMIN

        super().save(*args, **kwargs)

    # --- PROPIEDADES ---

    @property
    def nombre_completo(self):
        """Retorna el nombre completo del usuario."""
        return f"{self.first_name} {self.last_name}".strip() or self.username

    @property
    def es_admin(self):
        """Retorna si el usuario tiene el rol de Administrador o permisos de staff."""
        return bool(self.is_staff or self.rol == self.Roles.ADMIN)

    @property
    def es_guia(self):
        """Retorna si el usuario tiene el rol de Guía Turístico."""
        return self.rol == self.Roles.GUIA

    @property
    def es_turista(self):
        """Retorna si el usuario tiene el rol de Cliente / Turista."""
        return self.rol == self.Roles.CLIENTE

    @property
    def cliente(self):
        """Retorna la instancia de usuario como cliente para compatibilidad con plantillas."""
        return self

    @property
    def guia(self):
        """Retorna la instancia de usuario como guía para compatibilidad con plantillas."""
        return self

    @property
    def nombre_pais(self):
        """Retorna el nombre legible del país según dr5hn."""
        if not self.pais:
            return ""
        from autenticacion.views.geografia import get_nombre_pais
        return get_nombre_pais(self.pais)

    @property
    def nombre_departamento(self):
        """Retorna el nombre legible del departamento según dr5hn."""
        if not self.departamento:
            return ""
        from autenticacion.views.geografia import get_nombre_departamento
        return get_nombre_departamento(self.departamento)

    @property
    def nombre_ciudad(self):
        """Retorna el nombre legible de la ciudad o municipio según dr5hn."""
        if not self.ciudad:
            return ""
        from autenticacion.views.geografia import get_nombre_ciudad
        return get_nombre_ciudad(self.ciudad)

    @property
    def avatar_url(self):
        """Retorna la URL de la imagen de perfil o el avatar por defecto."""
        if self.imagen_perfil and hasattr(self.imagen_perfil, 'url'):
            try:
                return self.imagen_perfil.url
            except Exception:
                pass
        return "/static/img/avatar_pred.webp"


    class Meta:
        verbose_name = 'Usuario'
        verbose_name_plural = 'Usuarios'
        constraints = [
            models.UniqueConstraint(
                fields=['telefono'],
                condition=~models.Q(telefono=''),
                name='unique_usuario_telefono_no_vacio',
            ),
            models.UniqueConstraint(
                fields=['numero_tarjeta_profesional'],
                condition=models.Q(numero_tarjeta_profesional__isnull=False) & ~models.Q(numero_tarjeta_profesional=''),
                name='unique_usuario_tarjeta_profesional',
            ),
        ]

    def __str__(self):
        """Retorna el nombre de usuario y su rol como representación textual."""
        return f"{self.username} - {self.rol}"

# ==============================================================================
# TEMPORADA
# ==============================================================================
class Temporada(models.Model):
    """
    Representa una temporada turística con fechas de inicio y fin.
    """
    id = models.AutoField(primary_key=True)

    nombre = models.CharField(max_length=50, verbose_name='Nombre de la Temporada')
    descripcion = models.TextField(verbose_name='Descripción de la Temporada', null=True, blank=True)
    fecha_inicio = models.DateField(verbose_name='Fecha de Inicio')
    fecha_fin = models.DateField(verbose_name='Fecha de Fin')
    estado = models.BooleanField(default=True, verbose_name='¿Está Activa?')

    class Meta:
        verbose_name = 'Temporada'
        verbose_name_plural = 'Temporadas'

    def clean(self):
        super().clean()
        if self.fecha_inicio and self.fecha_fin:
            if self.fecha_fin < self.fecha_inicio:
                raise ValidationError({
                    'fecha_fin': 'La fecha de fin no puede ser anterior a la fecha de inicio.'
                })

    def __str__(self):
        """Retorna el nombre de la temporada como representación textual."""
        return self.nombre
    
# ==============================================================================
# CATEGORIA
# ==============================================================================


class Categoria(models.Model):
    """
    Categoría que agrupa paquetes turísticos similares (ej. Aventura, Cultura).
    """
    id = models.AutoField(primary_key=True)
    nombre = models.CharField(max_length=100, unique=True, verbose_name='Nombre de la Categoría')
    descripcion = models.TextField(verbose_name='Descripción', null=True, blank=True)
    estado = models.BooleanField(default=True, verbose_name='¿Está Activa?')

    class Meta:
        verbose_name = 'Categoría'
        verbose_name_plural = 'Categorías'

    def __str__(self):
        """Retorna el nombre de la categoría como representación textual."""
        return self.nombre

# ==============================================================================
#  ACTIVIDADES
# ==============================================================================

class Actividades(models.Model):
    """
    Actividad turística que puede ser incluida en uno o varios paquetes.
    """
    id = models.AutoField(primary_key=True)
    nombre = models.CharField(max_length=100, verbose_name='Nombre de la Actividad')
    descripcion = models.TextField(verbose_name='Descripción', null=True, blank=True)
    equipo_requerimiento = models.TextField(verbose_name='Equipo Requerido', null=True, blank=True)
    recomendaciones = models.TextField(verbose_name='Recomendaciones', null=True, blank=True)
    estado = models.BooleanField(default=True, blank=True, verbose_name='¿Está Activa?')
    apto_menores = models.BooleanField(default=True, verbose_name='¿Apto para menores?')

    class Meta:
        verbose_name = 'Actividad'
        verbose_name_plural = 'Actividades'

    def __str__(self):
        """Retorna el nombre de la actividad como representación textual."""
        return self.nombre

def validar_punto_encuentro(value):
    val_str = str(value).strip()
    if val_str.isdigit():
        raise ValidationError("El punto de encuentro no puede ser solo números. Ingresa un lugar o dirección válida.")
    if not re.search(r'[a-zA-ZáéíóúÁÉÍÓÚñÑ]', val_str):
        raise ValidationError("El punto de encuentro debe incluir texto o el nombre de un lugar.")
    
# ==============================================================================
# PAQUETE
# ==============================================================================
class Paquete(models.Model):
    """
    Paquete turístico ofrecido por Monagua, conformado por actividades y con tarifas por temporada.
    """
    id = models.AutoField(primary_key=True)
    imagen = models.ImageField(upload_to='destinos/', verbose_name='Imagen del Destino')
    nombre = models.CharField(max_length=100, verbose_name='Nombre del Paquete')
    descripcion = models.TextField(verbose_name='Descripción')
    dias_duracion = models.PositiveIntegerField(
        verbose_name='Días de Duración',
        default=1,
        validators=[
            MinValueValidator(1, message="Los días de duración deben ser al menos 1."),
            MaxValueValidator(15, message="Los días de duración no pueden superar los 15 días."),
        ],
    )
    noches_duracion = models.PositiveIntegerField(
        verbose_name='Noches de Duración',
        default=0,
        validators=[
            MinValueValidator(0, message="Las noches de duración no pueden ser negativas."),
            MaxValueValidator(14, message="Las noches de duración no pueden superar las 14 noches."),
        ],
    )
    punto_encuentro = models.CharField(max_length=150, validators=[validar_punto_encuentro], verbose_name='Punto de Encuentro')
    hora_encuentro = models.TimeField()
    categoria = models.ForeignKey(Categoria, models.CASCADE, related_name='paquetes')
    actividades = models.ManyToManyField('Actividades', through='PaqueteActividad')
    estado = models.BooleanField(default=True, verbose_name='¿Está Activo?')
    promociones = models.ManyToManyField('Promocion', through='PaquetePromocion', blank=True, verbose_name='Promociones')

    def __str__(self):
        return self.nombre

    def cupos_ocupados_fecha(self, fecha):
        """Retorna el total de cupos (adultos + menores) ocupados en reservas activas para una fecha dada."""
        if not fecha:
            return 0
        from django.db.models import Sum
        agg = self.reservas.filter(
            fecha_inicio=fecha
        ).exclude(
            estado_reserva='cancelada'
        ).aggregate(
            adultos=Sum('numero_adultos'),
            menores=Sum('numero_menores'),
        )
        return (agg.get('adultos') or 0) + (agg.get('menores') or 0)

    @property
    def precio_minimo(self):
        """
        Retorna el precio por adulto vigente del paquete.
        Prioridad: 1) temporada activa que cubre la fecha de hoy,
        2) temporada activa más reciente, 3) cualquier tarifa activa.
        """
        fecha_hoy = timezone.now().date()
        all_tarifas = list(self.tarifas.all())

        def _es_vigente(t):
            return (
                getattr(t, 'estado', False)
                and getattr(t, 'temporada', None)
                and getattr(t.temporada, 'estado', False)
                and (getattr(t, 'precio_adulto', 0) or 0) > 0
            )

        # 1. Tarifa de temporada activa que cubre la fecha actual
        vigentes = [
            t for t in all_tarifas
            if _es_vigente(t)
            and t.temporada.fecha_inicio <= fecha_hoy <= t.temporada.fecha_fin
        ]
        if vigentes:
            return min(t.precio_adulto for t in vigentes)

        # 2. Tarifa de la temporada activa más reciente (inicio más cercano a hoy por debajo)
        activas = [t for t in all_tarifas if _es_vigente(t)]
        if activas:
            activas.sort(key=lambda t: abs((t.temporada.fecha_inicio - fecha_hoy).days))
            return activas[0].precio_adulto

        # 3. Cualquier tarifa con precio válido
        con_precio = [t for t in all_tarifas if (getattr(t, 'precio_adulto', 0) or 0) > 0]
        if con_precio:
            return min(t.precio_adulto for t in con_precio)

        return Decimal('0.00')

    @property
    def apto_para_menores(self):
        all_actividades = list(self.actividades.all())
        if all_actividades:
            return not any(not getattr(a, 'apto_menores', True) for a in all_actividades)
        return True

    @property
    def paquete_promocion_activo(self):
        from django.utils import timezone
        hoy = timezone.localdate()
        # Promoción activa y vigente dentro del rango de fechas
        for pp in self.paquetepromocion_set.select_related('promocion').all():
            p = getattr(pp, 'promocion', None)
            if p and getattr(p, 'activa', False):
                if p.fecha_inicio and p.fecha_fin:
                    if p.fecha_inicio <= hoy <= p.fecha_fin:
                        return pp
                elif not p.fecha_fin or p.fecha_fin >= hoy:
                    return pp
        return None

    @property
    def promocion_activa(self):
        pp = self.paquete_promocion_activo
        return pp.promocion if pp else None

    @property
    def tiene_promocion(self):
        return self.promocion_activa is not None

    @property
    def precio_final(self):
        pp = self.paquete_promocion_activo
        precio_base = Decimal(str(self.precio_minimo or 0))
        if pp and self.tiene_promocion:
            p = pp.promocion
            if p and p.porcentaje_descuento and p.porcentaje_descuento > 0:
                desc = Decimal(str(p.porcentaje_descuento)) / Decimal('100')
                return round(precio_base * (Decimal('1') - desc), 2)
            elif getattr(pp, 'valor_adulto_condescuento', None) and pp.valor_adulto_condescuento > 0:
                return pp.valor_adulto_condescuento
        return precio_base

    @property
    def ahorro_promocion(self):
        precio_base = Decimal(str(self.precio_minimo or 0))
        precio_fin = Decimal(str(self.precio_final or 0))
        if precio_base > precio_fin:
            return precio_base - precio_fin
        return Decimal('0.00')

    @property
    def porcentaje_descuento_calculado(self):
        if self.promocion_activa and getattr(self.promocion_activa, 'porcentaje_descuento', None):
            return self.promocion_activa.porcentaje_descuento
        precio_base = Decimal(str(self.precio_minimo or 0))
        precio_fin = Decimal(str(self.precio_final or 0))
        if precio_base > 0 and precio_base > precio_fin:
            return round(((precio_base - precio_fin) / precio_base) * Decimal('100'))
        return 0

# ==============================================================================
# TARIFA
# ==============================================================================

class Tarifa(models.Model):
    """
    Tarifa de precio para un paquete en una temporada específica.
    """
    id = models.AutoField(primary_key=True)
    paquete = models.ForeignKey(Paquete, on_delete=models.CASCADE, related_name='tarifas')
    temporada = models.ForeignKey(Temporada, on_delete=models.CASCADE, related_name='tarifas')
    precio_adulto = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name='Precio por Adulto',
        validators=[MinValueValidator(Decimal('0.01'), message="El precio por adulto debe ser mayor a 0.")]
    )
    precio_menor = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name='Precio por Menor',
        validators=[MinValueValidator(Decimal('0.00'), message="El precio por menor no puede ser negativo.")]
    )
    estado = models.BooleanField(default=True, verbose_name='¿Está Activa?')

    class Meta:
        verbose_name = 'Tarifa'
        verbose_name_plural = 'Tarifas'
        unique_together = ('paquete', 'temporada')

    def clean(self):
        super().clean()
        if self.precio_adulto is not None and self.precio_adulto <= Decimal('0.00'):
            raise ValidationError({'precio_adulto': 'El precio para adulto debe ser estrictamente mayor a 0.'})
        if self.precio_menor is not None and self.precio_menor < Decimal('0.00'):
            raise ValidationError({'precio_menor': 'El precio para menor no puede ser un valor negativo.'})

    def __str__(self):
        """Retorna el nombre del paquete y la temporada como representación textual."""
        return f"{self.paquete.nombre} - {self.temporada.nombre}"

# ==============================================================================
# PAQUETE ACTIVIDADES
# ==============================================================================
class PaqueteActividad(models.Model):
    """
    Relación intermedia entre Paquete y Actividades (tabla many-to-many explícita).
    """
    id = models.AutoField(primary_key=True)
    paquete = models.ForeignKey(Paquete, on_delete=models.CASCADE)
    actividad = models.ForeignKey(Actividades, on_delete=models.CASCADE)
    DIFICULTAD_CHOICES = [
        ('Alta', 'Alta'),
        ('Media', 'Media'),
        ('Baja', 'Baja'),
    ]
    dificultad_nivel = models.CharField(max_length=10, choices=DIFICULTAD_CHOICES, default='Media', verbose_name='Nivel de Dificultad')

    class Meta:
        db_table = 'paquete_actividades'
        verbose_name = 'Actividad del Paquete'
        verbose_name_plural = 'Actividades del Paquete'
        unique_together = ('paquete', 'actividad')

    def __str__(self):
        return f"{self.paquete.nombre} - {self.actividad.nombre}"

# ==============================================================================
# PAQUETE PROMOCION
# ==============================================================================
class PaquetePromocion(models.Model):
    """
    Relación intermedia entre Paquete y Promocion (tabla many-to-many explícita).
    """
    id = models.AutoField(primary_key=True)
    paquete = models.ForeignKey(Paquete, on_delete=models.CASCADE)
    promocion = models.ForeignKey('Promocion', on_delete=models.CASCADE)
    valor_adulto_condescuento = models.DecimalField(max_digits=12, decimal_places=2, default=0.00, verbose_name='Valor Adulto con Descuento')
    valor_menor_condescuento = models.DecimalField(max_digits=12, decimal_places=2, default=0.00, verbose_name='Valor Menor con Descuento')

    class Meta:
        db_table = 'paquete_promocion'
        verbose_name = 'Promoción del Paquete'
        verbose_name_plural = 'Promociones del Paquete'
        unique_together = ('paquete', 'promocion')

    def __str__(self):
        return f"{self.paquete.nombre} - {self.promocion}"

# ==============================================================================
# BLOG
# ==============================================================================
class Blog(models.Model):
    """Entrada de blog publicada por un administrador o autor en Mongua Turismo."""
    id = models.AutoField(primary_key=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="blogs_publicados", verbose_name="Autor / Administrador",)
    titulo = models.CharField(max_length=200)
    contenido = models.TextField()
    informacion_adicional = models.TextField(blank=True, null=True, verbose_name='Información Adicional')
    imagen_destacada = models.ImageField(upload_to="blog/", blank=True, null=True)
    fecha_publicacion = models.DateTimeField(auto_now_add=True)
    estado = models.BooleanField(
        default=True, verbose_name="¿Está Publicado?"
    )

    class Meta:
        ordering = ["-fecha_publicacion"]
        verbose_name = "Blog"
        verbose_name_plural = "Blogs"

    def get_absolute_url(self):
        """Retorna la URL de detalle de este post del blog."""
        return reverse("detalle_blog", kwargs={"id": self.id})

    def get_imagen_url(self):
        """Retorna la URL de la imagen destacada o una imagen temática del proyecto por defecto."""
        if self.imagen_destacada:
            return self.imagen_destacada.url
        
        # Mapeo según el tema o identificador del post a imágenes estáticas reales de Mongua
        titulo_lower = (self.titulo or '').lower()
        if 'laguna' in titulo_lower:
            return static('img/lagunanegra.webp')
        elif 'muisca' in titulo_lower or 'piedra' in titulo_lower or 'santo domingo' in titulo_lower:
            return static('img/pictografias.webp')
        elif 'paramo' in titulo_lower or 'ocet' in titulo_lower or 'páramo' in titulo_lower:
            return static('img/paramo_oseta.webp')
        elif 'agricultura' in titulo_lower or 'ganader' in titulo_lower or 'campo' in titulo_lower:
            return static('img/miradorcumbre.webp')
        elif 'iglesia' in titulo_lower or 'plaza' in titulo_lower or 'patrimonio' in titulo_lower or 'pueblo' in titulo_lower:
            return static('img/iglesia.webp')
        elif 'artesan' in titulo_lower or 'tejido' in titulo_lower:
            return static('img/artesanias.webp')
        elif 'museo' in titulo_lower:
            return static('img/museo.webp')
        
        # Alternativa rotativa según el ID si el título no coincide con palabras clave
        imagenes_default = [
            'img/blog1.webp',
            'img/paramo_oseta.webp',
            'img/pictografias.webp',
            'img/iglesia.webp',
            'img/lagunanegra.webp',
            'img/miradorcumbre.webp',
            'img/blogg.webp',
        ]
        img_elegida = imagenes_default[(self.id or 0) % len(imagenes_default)]
        return static(img_elegida)

    def __str__(self):
        """Retorna el título y el autor del blog."""
        return f"{self.titulo} - Por: {self.usuario.get_full_name() or self.usuario.username}"

# ==============================================================================
# RESERVA
# ==============================================================================
class Reserva(models.Model):
    id = models.AutoField(primary_key=True)
    ESTADO_CHOICES = [
        ('pendiente', 'Pendiente'),
        ('confirmada', 'Confirmada'),
        ('cancelada', 'Cancelada'),
    ]
    estado_cancelacion = models.CharField(
        max_length=30,
        null=True,
        blank=True,
        default=None,
        choices=[
            ('pendiente', 'Pendiente de revisión'),
            ('aprobada', 'Aprobada'),
            ('rechazada', 'Rechazada')
        ]
    )

    paquete = models.ForeignKey('Paquete', on_delete=models.PROTECT, related_name='reservas', verbose_name='Paquete Reservado')
    usuario = models.ForeignKey('Usuario', on_delete=models.CASCADE, related_name='reservas', verbose_name='Usuario', null=True, blank=True)

    # Campos para clientes presenciales (sin cuenta registrada en el sistema)
    es_presencial = models.BooleanField(
        default=False,
        verbose_name='Es Reserva Presencial (Sin Cuenta)',
        help_text='Indica si la reserva fue creada de manera presencial para un cliente sin cuenta.'
    )
    cliente_nombre = models.CharField(
        max_length=150,
        blank=True,
        null=True,
        verbose_name='Nombre Completo del Cliente'
    )
    cliente_email = models.EmailField(
        max_length=254,
        blank=True,
        null=True,
        verbose_name='Correo Electrónico del Cliente'
    )
    cliente_telefono = models.CharField(
        max_length=20,
        blank=True,
        null=True,
        verbose_name='Teléfono de Contacto'
    )
    cliente_tipo_documento = models.CharField(
        max_length=20,
        choices=[
            ('CC', 'Cédula de Ciudadanía'),
            ('CE', 'Cédula de Extranjería'),
            ('PASAPORTE', 'Pasaporte'),
            ('TI', 'Tarjeta de Identidad'),
            ('OTRO', 'Otro Documento')
        ],
        default='CC',
        blank=True,
        null=True,
        verbose_name='Tipo de Documento'
    )
    cliente_documento = models.CharField(
        max_length=30,
        blank=True,
        null=True,
        verbose_name='Número de Documento'
    )

    fecha_inicio = models.DateField(null=True, blank=True, verbose_name='Fecha de inicio')
    numero_adultos = models.PositiveSmallIntegerField(
        verbose_name='Número de Adultos',
        default=1,
        validators=[MinValueValidator(1, message="Debe haber al menos 1 adulto en la reserva.")]
    )
    numero_menores = models.PositiveSmallIntegerField(
        verbose_name='Número de Menores',
        default=0,
        validators=[MinValueValidator(0, message="El número de menores no puede ser negativo.")]
    )
    estado_reserva = models.CharField(max_length=20, choices=ESTADO_CHOICES, default='pendiente', verbose_name='Estado')
    motivo_cancelacion = models.TextField(null=False, blank=True, verbose_name='Motivo de Cancelación')
    motivo_resolucion_cancelacion = models.TextField(
        null=False,
        blank=True,
        verbose_name='Motivo administrativo de la resolución'
    )
    monto_total = models.DecimalField(max_digits=12, decimal_places=2, verbose_name='Monto Total', editable=False)
    penalidad = models.DecimalField(max_digits=12, decimal_places=2, verbose_name='Penalidad', default=0, editable=False)
    monto_reembolsable = models.DecimalField(max_digits=12, decimal_places=2, default=0, verbose_name='Monto reembolsable')
    estado_reembolso = models.CharField(
        max_length=20,
        choices=[
            ('pendiente', 'Pendiente'),
            ('nota_credito', 'Nota de crédito / saldo a favor'),
            ('pagado', 'Reembolsado / pagado'),
        ],
        blank=True,
        default='pendiente',
        verbose_name='Estado del reembolso'
    )
    banco_reembolso = models.CharField(max_length=100, blank=True, verbose_name='Banco del reembolso')
    referencia_reembolso = models.CharField(max_length=100, blank=True, verbose_name='Referencia del reembolso')
    fecha_reembolso = models.DateTimeField(null=True, blank=True, verbose_name='Fecha del reembolso')
    fecha_registro = models.DateTimeField(auto_now_add=True, verbose_name='Fecha de Registro')

    class Meta:
        verbose_name = 'Reserva'
        verbose_name_plural = 'Reservas'
        constraints = [
            models.UniqueConstraint(
                fields=['usuario', 'paquete', 'fecha_inicio'],
                condition=~models.Q(estado_reserva='cancelada'),
                name='unique_usuario_paquete_fecha_inicio',
            )
        ]

    def clean(self):
        super().clean()
        adultos = self.numero_adultos or 0
        menores = self.numero_menores or 0
        if adultos < 1:
            raise ValidationError({'numero_adultos': 'Debe haber al menos 1 adulto en la reserva.'})
        if menores < 0:
            raise ValidationError({'numero_menores': 'El número de menores no puede ser negativo.'})
        if adultos + menores <= 0:
            raise ValidationError('La reserva debe incluir al menos una persona.')
        if adultos > 10:
            raise ValidationError({'numero_adultos': 'El cupo de adultos no puede superar las 10 personas.'})
        if menores > 10:
            raise ValidationError({'numero_menores': 'El cupo de menores no puede superar las 10 personas.'})

        if not self.usuario:
            self.es_presencial = True
            nombre_limpio = (str(self.cliente_nombre or '')).strip()
            email_limpio = (str(self.cliente_email or '')).strip().lower()
            doc_limpio = (str(self.cliente_documento or '')).strip()
            tel_limpio = (str(self.cliente_telefono or '')).strip()
            tipo_doc = (str(self.cliente_tipo_documento or 'CC')).strip().upper()

            if not nombre_limpio:
                raise ValidationError({'cliente_nombre': 'El nombre del cliente es obligatorio para reservas presenciales.'})
            if not email_limpio:
                raise ValidationError({'cliente_email': 'El correo electrónico es obligatorio para reservas presenciales.'})

            # Prevención estricta de XSS, HTML Injection y SQL Injection en campos presenciales
            patron_peligroso = re.compile(r'(<|>|script|javascript:|onerror|onload|--|;|/\*|\*/|\x00|\r|\n)', re.IGNORECASE)
            for campo, valor, etiqueta in [
                ('cliente_nombre', nombre_limpio, 'nombre del cliente'),
                ('cliente_email', email_limpio, 'correo electrónico'),
                ('cliente_documento', doc_limpio, 'número de documento'),
                ('cliente_telefono', tel_limpio, 'teléfono'),
            ]:
                if valor and patron_peligroso.search(valor):
                    raise ValidationError({campo: f'El campo {etiqueta} contiene caracteres o secuencias no permitidas por seguridad.'})

            if len(nombre_limpio) < 3 or len(nombre_limpio) > 150 or not re.match(r'^[A-Za-záéíóúÁÉÍÓÚñÑüÜ\s]+$', nombre_limpio):
                raise ValidationError({'cliente_nombre': 'El nombre solo debe contener letras y espacios (entre 3 y 150 caracteres).'})

            if not re.match(r'^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$', email_limpio):
                raise ValidationError({'cliente_email': 'Ingresa una dirección de correo electrónico válida y segura.'})

            tipos_permitidos = {'CC', 'CE', 'PASAPORTE', 'TI', 'OTRO'}
            if tipo_doc not in tipos_permitidos:
                raise ValidationError({'cliente_tipo_documento': 'El tipo de documento seleccionado no es válido.'})

            if doc_limpio:
                if tipo_doc in {'CC', 'TI', 'CE'} and not re.match(r'^[0-9]{5,20}$', doc_limpio):
                    raise ValidationError({'cliente_documento': 'El número de documento debe contener únicamente dígitos (entre 5 y 20 números).'})
                elif not re.match(r'^[A-Za-z0-9\-]{5,30}$', doc_limpio):
                    raise ValidationError({'cliente_documento': 'El número de documento solo admite letras, números y guiones (5 a 30 caracteres).'})

            if tel_limpio and not re.match(r'^\+?[0-9\s\-]{7,20}$', tel_limpio):
                raise ValidationError({'cliente_telefono': 'El teléfono solo puede contener dígitos, espacios, guiones o prefijo + (7 a 20 caracteres).'})

            self.cliente_nombre = re.sub(r'\s+', ' ', nombre_limpio)
            self.cliente_email = email_limpio
            self.cliente_documento = doc_limpio or None
            self.cliente_telefono = tel_limpio or None
            self.cliente_tipo_documento = tipo_doc
        else:
            self.es_presencial = False

    def save(self, *args, **kwargs):
        # Regla de negocio crítica: una reserva no puede quedar confirmada sin un pago aprobado.
        if self.estado_reserva == 'confirmada':
            pago = getattr(self, 'pago', None)
            if pago is None or getattr(pago, 'estado_transaccion', None) != 'aprobado':
                raise ValidationError('No se puede confirmar la reserva sin un pago aprobado.')

        self.clean()

        # El monto solo se calcula al crear la reserva; nunca se recalcula en
        # guardados posteriores para no alterar el precio ya acordado con el cliente.
        calcular_monto = self._state.adding or not self.monto_total

        if calcular_monto and self.paquete and self.fecha_inicio:
            try:
                # Busca entre TODAS las temporadas activas que cubren la fecha
                # (pueden solaparse) hasta encontrar una con tarifa activa válida.
                temporadas = Temporada.objects.filter(
                    estado=True,
                    fecha_inicio__lte=self.fecha_inicio,
                    fecha_fin__gte=self.fecha_inicio
                ).order_by('-fecha_inicio')

                tarifa = None
                for temporada in temporadas:
                    tarifa = Tarifa.objects.filter(
                        paquete=self.paquete,
                        temporada=temporada,
                        estado=True
                    ).first()
                    if tarifa:
                        break

                if tarifa:
                    num_adultos = self.numero_adultos or 0
                    num_menores = self.numero_menores or 0
                    base_monto = (tarifa.precio_adulto * num_adultos) + (tarifa.precio_menor * num_menores)

                    # Promoción activa y vigente para la fecha del viaje
                    pp = PaquetePromocion.objects.filter(
                        paquete=self.paquete,
                        promocion__activa=True,
                        promocion__fecha_inicio__lte=self.fecha_inicio,
                        promocion__fecha_fin__gte=self.fecha_inicio
                    ).select_related('promocion').first()

                    if pp:
                        if pp.promocion and pp.promocion.porcentaje_descuento:
                            desc = Decimal(str(pp.promocion.porcentaje_descuento)) / Decimal('100')
                            self.monto_total = round(base_monto * (Decimal('1') - desc), 2)
                        elif pp.valor_adulto_condescuento and pp.valor_adulto_condescuento > 0:
                            val_adulto = pp.valor_adulto_condescuento
                            val_menor = pp.valor_menor_condescuento if (pp.valor_menor_condescuento and pp.valor_menor_condescuento > 0) else tarifa.precio_menor
                            self.monto_total = (val_adulto * num_adultos) + (val_menor * num_menores)
                        else:
                            self.monto_total = base_monto
                    else:
                        self.monto_total = base_monto
                else:
                    self.monto_total = Decimal('0.00')

            except Exception:
                self.monto_total = Decimal('0.00')

        elif not getattr(self, 'monto_total', None):
            self.monto_total = Decimal('0.00')

        super().save(*args, **kwargs)
    
    @property
    def fecha(self):
        """Retorna fecha_inicio para retrocompatibilidad con plantillas."""
        return self.fecha_inicio

    @property
    def dias_duracion(self):
        """Retorna los días de duración del paquete turístico asociado."""
        if self.paquete and hasattr(self.paquete, 'dias_duracion') and self.paquete.dias_duracion:
            return self.paquete.dias_duracion
        return 1

    @property
    def fecha_fin(self):
        """Calcula la fecha final del viaje según la fecha de inicio y los días de duración."""
        if self.fecha_inicio:
            from datetime import timedelta
            return self.fecha_inicio + timedelta(days=max(self.dias_duracion - 1, 0))
        return None

    @property
    def nombre_cliente(self):
        """Retorna el nombre del cliente titular, ya sea con cuenta registrada o cliente presencial."""
        if self.usuario:
            return self.usuario.get_full_name() or self.usuario.username
        return self.cliente_nombre or "Cliente Presencial"

    @property
    def email_cliente(self):
        """Retorna el correo electrónico del titular registrado o presencial."""
        if self.usuario:
            return self.usuario.email
        return self.cliente_email or ""

    @property
    def documento_cliente(self):
        """Retorna el número de documento del cliente."""
        if self.usuario:
            return self.usuario.numero_documento
        return self.cliente_documento or "—"

    @property
    def tipo_documento_cliente(self):
        """Retorna el tipo de documento del cliente (CC, CE, Pasaporte, etc.)."""
        if self.usuario:
            return self.usuario.tipo_documento
        return self.cliente_tipo_documento or "CC"

    @property
    def telefono_cliente(self):
        """Retorna el teléfono del cliente."""
        if self.usuario:
            return self.usuario.telefono
        return self.cliente_telefono or ""

    @property
    def tiene_cuenta(self):
        """Indica si el titular de la reserva tiene una cuenta creada en el sistema."""
        return self.usuario is not None

    def __str__(self):
        nombre_paquete = self.paquete.nombre if self.paquete and hasattr(self.paquete, 'nombre') else str(self.paquete)
        cliente = self.nombre_cliente
        if self.fecha_inicio:
            fecha_str = self.fecha_inicio.strftime('%d/%m/%Y')
            return f"Reserva #{self.id} - {cliente} - {nombre_paquete} ({fecha_str})"
        return f"Reserva #{self.id} - {cliente} - {nombre_paquete}"

    def puede_modificar_personas(self):
        """Indica si todavía se pueden modificar pasajeros antes de iniciar el pago (al menos 2 días calendario / 48 h antes)."""
        if self.estado_reserva == 'cancelada' or not self.fecha_inicio:
            return False

        pago = getattr(self, 'pago', None)
        if pago is not None:
            return False

        dias_restantes = (self.fecha_inicio - timezone.localdate()).days
        return dias_restantes >= 2

    def puede_reducir_personas_pagada(self):
        """Indica si la reserva ya fue pagada (aprobada) y admite reducción parcial de cupos."""
        if self.estado_reserva == 'cancelada' or not self.fecha_inicio:
            return False

        pago = getattr(self, 'pago', None)
        if not pago or pago.estado_transaccion != 'aprobado':
            return False

        total_personas = (self.numero_adultos or 0) + (self.numero_menores or 0)
        if total_personas <= 1:
            return False

        return self.fecha_inicio > timezone.localdate()

    def obtener_tramo_terminos(self, ahora=None):
        """
        Fuente única de verdad de los Términos y Condiciones oficiales de Monagua
        (/terminos-y-condiciones/#cancelaciones), calculados con los días calendario
        entre la fecha de solicitud y la fecha de inicio del tour:
        - Más de 10 días calendario (> 10): 100% reembolso / 0% penalidad (Cancelación Gratuita).
        - Entre 5 y 10 días calendario (5 a 10): 75% reembolso / 25% penalidad (Favorable).
        - Entre 2 y 4 días calendario / 48 a 96 h (2 a 4): 50% reembolso / 50% penalidad (Parcial).
        - Menos de 2 días calendario / 48 h (< 2): 0% reembolso / 100% penalidad (Sin reembolso - No-Show).
        """
        ahora = ahora or timezone.now()
        fecha_solicitud = timezone.localdate(ahora) if timezone.is_aware(ahora) else ahora.date()

        if not self.fecha_inicio:
            return {
                'tramo': 'sin_fecha',
                'porcentaje_reembolso': Decimal('100'),
                'porcentaje_penalidad': Decimal('0'),
                'dias_restantes': 0,
                'horas_restantes': 0.0,
                'badge_class': 'bg-success',
                'etiqueta': 'Sin fecha programada',
                'descripcion': 'Reserva sin fecha de inicio programada: sin penalidad (0%).',
                'texto_anticipacion': 'Sin fecha programada',
            }

        dias_restantes = (self.fecha_inicio - fecha_solicitud).days
        inicio_viaje = timezone.make_aware(
            datetime.combine(self.fecha_inicio, time.min),
            timezone.get_current_timezone()
        )
        ahora_aware = ahora if timezone.is_aware(ahora) else timezone.make_aware(ahora, timezone.get_current_timezone())
        horas_restantes = max(round((inicio_viaje - ahora_aware).total_seconds() / 3600.0, 1), 0.0)
        dias_mostrar = max(0, dias_restantes)
        texto_anticipacion = f"{dias_mostrar} día{'s' if dias_mostrar != 1 else ''} calendario antes del tour"

        if dias_restantes > 10:
            return {
                'tramo': 'gratuita',
                'porcentaje_reembolso': Decimal('100'),
                'porcentaje_penalidad': Decimal('0'),
                'dias_restantes': dias_mostrar,
                'horas_restantes': horas_restantes,
                'badge_class': 'bg-success',
                'etiqueta': 'Más de 10 días — Cancelación Gratuita',
                'descripcion': 'Cancelación Gratuita (Más de 10 días calendario antes del tour): Reembolso del 100% / Sin penalidad (0%).',
                'texto_anticipacion': texto_anticipacion,
            }
        if dias_restantes >= 5:
            return {
                'tramo': 'favorable',
                'porcentaje_reembolso': Decimal('75'),
                'porcentaje_penalidad': Decimal('25'),
                'dias_restantes': dias_mostrar,
                'horas_restantes': horas_restantes,
                'badge_class': 'bg-success',
                'etiqueta': 'Entre 5 y 10 días — Favorable',
                'descripcion': 'Política Favorable (Entre 5 y 10 días calendario antes del tour): Reembolso del 75% / Penalidad del 25%.',
                'texto_anticipacion': texto_anticipacion,
            }
        if dias_restantes >= 2:
            return {
                'tramo': 'parcial',
                'porcentaje_reembolso': Decimal('50'),
                'porcentaje_penalidad': Decimal('50'),
                'dias_restantes': dias_mostrar,
                'horas_restantes': horas_restantes,
                'badge_class': 'bg-warning text-dark',
                'etiqueta': 'Entre 2 y 4 días (48 a 96 h) — Parcial',
                'descripcion': 'Política Parcial (Entre 2 y 4 días calendario / 48 a 96 horas antes del tour): Reembolso del 50% / Penalidad del 50%.',
                'texto_anticipacion': texto_anticipacion,
            }
        return {
            'tramo': 'sin_reembolso',
            'porcentaje_reembolso': Decimal('0'),
            'porcentaje_penalidad': Decimal('100'),
            'dias_restantes': dias_mostrar,
            'horas_restantes': horas_restantes,
            'badge_class': 'bg-danger',
            'etiqueta': 'Menos de 2 días (48 h) — Sin reembolso (No-Show)',
            'descripcion': 'Menos de 2 días calendario (48 horas) antes del tour: Sin reembolso (No-Show) / Penalidad del 100%.',
            'texto_anticipacion': texto_anticipacion,
        }

    def evaluar_politica_reduccion(self, ahora=None):
        """
        Evalúa la política de devolución para cancelación parcial (reducción de personas)
        aplicando estrictamente los Términos y Condiciones oficiales de Monagua:
        - Más de 10 días calendario: 100% devolución / 0% penalidad (Cancelación Gratuita).
        - Entre 5 y 10 días calendario: 75% devolución / 25% penalidad (Favorable).
        - Entre 2 y 4 días calendario (48 a 96 h): 50% devolución / 50% penalidad (Parcial).
        - Menos de 2 días calendario (< 48 h): 0% devolución / 100% penalidad (Sin reembolso).
        """
        return self.obtener_tramo_terminos(ahora=ahora)

    def evaluar_politica_cancelacion(self, ahora=None):
        """
        Calcula automáticamente la penalidad y el reembolso según los Términos y Condiciones
        oficiales de Monagua (/terminos-y-condiciones/#cancelaciones):
        - Reserva sin pago registrado: 0% penalidad ($0), 0% reembolso ($0).
        - Más de 10 días calendario antes del tour: 0% penalidad, 100% reembolso (Cancelación Gratuita).
        - Entre 5 y 10 días calendario antes del tour: 25% penalidad, 75% reembolso (Favorable).
        - Entre 2 y 4 días calendario (48 a 96 h) antes del tour: 50% penalidad, 50% reembolso (Parcial).
        - Menos de 2 días calendario (48 h) antes del tour: 100% penalidad, 0% reembolso (No-Show).
        """
        pago = getattr(self, 'pago', None)
        tiene_pago_valido = pago is not None and pago.estado_transaccion in ['pendiente', 'aprobado']
        monto_pagado = Decimal(pago.monto) if (tiene_pago_valido and pago.monto) else Decimal(self.monto_total or 0)

        if not tiene_pago_valido or monto_pagado <= 0:
            return {
                'tramo': 'sin_pago',
                'porcentaje_penalidad': Decimal('0'),
                'porcentaje_reembolso': Decimal('0'),
                'monto_pagado': Decimal('0.00'),
                'penalidad': Decimal('0.00'),
                'reembolso': Decimal('0.00'),
                'horas_restantes': 0.0,
                'dias_restantes': 0,
                'etiqueta': 'Sin pago registrado',
                'descripcion': 'Reserva sin pago registrado: Cancelación inmediata sin costo ni penalidad.',
                'badge_class': 'bg-secondary',
                'texto_anticipacion': 'Sin pago registrado'
            }

        tramo_info = self.obtener_tramo_terminos(ahora=ahora)

        # Si ya se guardó una penalidad mayor a 0 calculada numéricamente al momento de la solicitud,
        # la respetamos para preservar la anticipación que tenía el turista al cancelar.
        if self.penalidad and self.penalidad > 0 and self.penalidad <= monto_pagado:
            penalidad = Decimal(self.penalidad)
            reembolso = max(Decimal('0.00'), monto_pagado - penalidad)
            pct_penalidad = (penalidad / monto_pagado * Decimal('100')).quantize(Decimal('1'))
            pct_reembolso = max(Decimal('0'), Decimal('100') - pct_penalidad)

            if pct_penalidad <= 25:
                tramo = 'favorable'
                etiqueta = 'Entre 5 y 10 días — Favorable'
                desc = f'Política Favorable (Entre 5 y 10 días calendario): Reembolso del {pct_reembolso:.0f}% / Penalidad del {pct_penalidad:.0f}%.'
                badge = 'bg-success'
            elif pct_penalidad <= 50:
                tramo = 'parcial'
                etiqueta = 'Entre 2 y 4 días (48 a 96 h) — Parcial'
                desc = f'Política Parcial (Entre 2 y 4 días calendario): Reembolso del {pct_reembolso:.0f}% / Penalidad del {pct_penalidad:.0f}%.'
                badge = 'bg-warning text-dark'
            else:
                tramo = 'sin_reembolso'
                etiqueta = 'Menos de 2 días (48 h) — Sin reembolso (No-Show)'
                desc = f'Penalidad total ({pct_penalidad:.0f}%): Sin reembolso ({pct_reembolso:.0f}%).'
                badge = 'bg-danger'

            return {
                'tramo': tramo,
                'porcentaje_penalidad': pct_penalidad,
                'porcentaje_reembolso': pct_reembolso,
                'monto_pagado': monto_pagado,
                'penalidad': penalidad,
                'reembolso': reembolso,
                'horas_restantes': tramo_info['horas_restantes'],
                'dias_restantes': tramo_info['dias_restantes'],
                'etiqueta': etiqueta,
                'descripcion': desc,
                'badge_class': badge,
                'texto_anticipacion': tramo_info['texto_anticipacion']
            }

        # Cálculo dinámico oficial por días calendario según Términos y Condiciones
        pct_penalidad = tramo_info['porcentaje_penalidad']
        pct_reembolso = tramo_info['porcentaje_reembolso']
        if pct_penalidad == 0:
            penalidad = Decimal('0.00')
            reembolso = monto_pagado
        elif pct_penalidad >= 100:
            penalidad = monto_pagado
            reembolso = Decimal('0.00')
        else:
            penalidad = (monto_pagado * pct_penalidad / Decimal('100')).quantize(Decimal('1.00'))
            reembolso = monto_pagado - penalidad

        return {
            'tramo': tramo_info['tramo'],
            'porcentaje_penalidad': pct_penalidad,
            'porcentaje_reembolso': pct_reembolso,
            'monto_pagado': monto_pagado,
            'penalidad': penalidad,
            'reembolso': reembolso,
            'horas_restantes': tramo_info['horas_restantes'],
            'dias_restantes': tramo_info['dias_restantes'],
            'etiqueta': tramo_info['etiqueta'],
            'descripcion': tramo_info['descripcion'],
            'badge_class': tramo_info['badge_class'],
            'texto_anticipacion': tramo_info['texto_anticipacion']
        }

    def calcular_monto_para_personas(self, adultos, menores):
        """Calcula el monto total para una combinación dada de adultos y menores."""
        if not self.paquete or not self.fecha_inicio:
            return Decimal('0.00')

        temporadas = Temporada.objects.filter(
            estado=True,
            fecha_inicio__lte=self.fecha_inicio,
            fecha_fin__gte=self.fecha_inicio
        ).order_by('-fecha_inicio')

        tarifa = None
        for temporada in temporadas:
            tarifa = Tarifa.objects.filter(
                paquete=self.paquete,
                temporada=temporada,
                estado=True
            ).first()
            if tarifa:
                break

        if not tarifa:
            # Fallback proporcional si no hay tarifa activa para la fecha
            total_actual = (self.numero_adultos or 0) + (self.numero_menores or 0)
            if total_actual > 0 and self.monto_total:
                precio_unitario = Decimal(self.monto_total) / Decimal(total_actual)
                return (precio_unitario * Decimal((adultos or 0) + (menores or 0))).quantize(Decimal('0.01'))
            return Decimal('0.00')

        adultos = adultos or 0
        menores = menores or 0
        base_monto = (tarifa.precio_adulto * adultos) + (tarifa.precio_menor * menores)

        pp = PaquetePromocion.objects.filter(
            paquete=self.paquete,
            promocion__activa=True,
            promocion__fecha_inicio__lte=self.fecha_inicio,
            promocion__fecha_fin__gte=self.fecha_inicio
        ).select_related('promocion').first()

        if pp:
            if pp.valor_adulto_condescuento and pp.valor_adulto_condescuento > 0 and pp.valor_menor_condescuento and pp.valor_menor_condescuento > 0:
                return ((pp.valor_adulto_condescuento * adultos) + (pp.valor_menor_condescuento * menores)).quantize(Decimal('0.01'))
            elif pp.promocion and pp.promocion.porcentaje_descuento:
                descuento = Decimal(pp.promocion.porcentaje_descuento) / Decimal(100)
                return round(base_monto * (Decimal(1) - descuento), 2)
        return base_monto.quantize(Decimal('0.01'))

    def puede_cancelar_viaje(self):
        """Indica si faltan al menos 2 días calendario (48 horas) para el inicio del viaje según Términos y Condiciones."""
        if self.estado_reserva == 'cancelada' or not self.fecha_inicio:
            return False

        dias_restantes = (self.fecha_inicio - timezone.localdate()).days
        return dias_restantes >= 2

    def recalcular_monto(self):
        """Calcula el monto vigente usando la tarifa y promoción de la fecha de la reserva."""
        if not self.paquete or not self.fecha_inicio:
            self.monto_total = Decimal('0.00')
            return

        temporadas = Temporada.objects.filter(
            estado=True,
            fecha_inicio__lte=self.fecha_inicio,
            fecha_fin__gte=self.fecha_inicio
        ).order_by('-fecha_inicio')

        tarifa = None
        for temporada in temporadas:
            tarifa = Tarifa.objects.filter(
                paquete=self.paquete,
                temporada=temporada,
                estado=True
            ).first()
            if tarifa:
                break

        if not tarifa:
            self.monto_total = Decimal('0.00')
            return

        adultos = self.numero_adultos or 0
        menores = self.numero_menores or 0
        base_monto = (tarifa.precio_adulto * adultos) + (tarifa.precio_menor * menores)

        pp = PaquetePromocion.objects.filter(
            paquete=self.paquete,
            promocion__activa=True,
            promocion__fecha_inicio__lte=self.fecha_inicio,
            promocion__fecha_fin__gte=self.fecha_inicio
        ).select_related('promocion').first()

        if pp:
            if pp.valor_adulto_condescuento and pp.valor_adulto_condescuento > 0 and pp.valor_menor_condescuento and pp.valor_menor_condescuento > 0:
                self.monto_total = (pp.valor_adulto_condescuento * adultos) + (pp.valor_menor_condescuento * menores)
            elif pp.promocion and pp.promocion.porcentaje_descuento:
                descuento = Decimal(pp.promocion.porcentaje_descuento) / Decimal(100)
                self.monto_total = round(base_monto * (Decimal(1) - descuento), 2)
            else:
                self.monto_total = base_monto
        else:
            self.monto_total = base_monto

# ==============================================================================
# PQRS
# ==============================================================================

class PQRS(models.Model):
    """Solicitud de Petición, Queja, Reclamo o Sugerencia enviada por un usuario."""
    id = models.AutoField(primary_key=True)
    radicado = models.CharField(max_length=25, unique=True, null=True, blank=True, verbose_name="Número de Radicado")
    TIPO_CHOICES = [('peticion', 'Petición'), ('queja', 'Queja'), ('reclamo', 'Reclamo'), ('sugerencia', 'Sugerencia'),]
    ESTADO_CHOICES = [('abierto', 'Abierto'), ('en_proceso', 'En Proceso'), ('cerrado', 'Cerrado'),]
    
    # Usuario registrado es opcional para permitir solicitudes públicas
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='pqrs', null=True, blank=True)
    
    # Datos para visitantes anónimos
    nombre_completo = models.CharField(max_length=150, null=True, blank=True, verbose_name="Nombre Completo")
    correo = models.EmailField(null=True, blank=True, verbose_name="Correo Electrónico")
    
    tipo = models.CharField(max_length=15, choices=TIPO_CHOICES)
    asunto = models.CharField(max_length=150)
    descripcion = models.TextField()
    estado = models.CharField(max_length=20, choices=ESTADO_CHOICES, default='abierto')
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = 'PQRS'

    def save(self, *args, **kwargs):
        is_new = self._state.adding
        super().save(*args, **kwargs)
        if is_new and not self.radicado:
            # Formato: PQRS-YYYYMMDD-ID
            fecha_str = self.fecha.strftime("%Y%m%d") if self.fecha else "00000000"
            self.radicado = f"PQRS-{fecha_str}-{self.id:04d}"
            self.save(update_fields=['radicado'])

    def __str__(self):
        return f'{self.radicado} - {self.asunto}'

# ==============================================================================
# SEGUIMIENTO
# ==============================================================================

class Seguimiento(models.Model):
    """Registro de seguimiento y respuestas a una solicitud PQRS por parte de un usuario o administrador."""
    
    id = models.AutoField(primary_key=True)
    pqrs = models.ForeignKey(PQRS, on_delete=models.CASCADE, related_name='seguimientos', verbose_name='PQRS')
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='seguimientos', verbose_name='Usuario / Administrador', null=True, blank=True)
    reserva = models.ForeignKey(Reserva, on_delete=models.CASCADE, related_name='seguimientos', verbose_name='Reserva Asociada', null=True, blank=True)
    respuesta = models.TextField(verbose_name='Mensaje / Respuesta')
    fecha_respuesta = models.DateTimeField(auto_now_add=True, verbose_name='Fecha de Respuesta')

    class Meta:
        db_table = 'seguimiento'
        ordering = ['fecha_respuesta']
        verbose_name = 'Seguimiento'
        verbose_name_plural = 'Seguimientos'

    def __str__(self):
        return f'Seguimiento de {self.pqrs} - {self.fecha_respuesta.strftime("%Y-%m-%d %H:%M:%S")}'


class Notificacion(models.Model):
    id = models.AutoField(primary_key=True)
    reserva = models.ForeignKey(Reserva, on_delete=models.CASCADE, related_name='notificaciones', verbose_name='Reserva', null=True, blank=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='notificaciones', verbose_name='Usuario')
    mensaje = models.TextField(verbose_name='Mensaje de la Notificación')
    leido = models.BooleanField(default=False, verbose_name='¿Leído?')
    tipo = models.CharField(max_length=50, verbose_name='Tipo de Notificación')
    prioridad = models.CharField(max_length=20, choices=[('alta', 'Alta'), ('media', 'Media'), ('baja', 'Baja')], default='media', verbose_name='Prioridad')
    fecha_creacion = models.DateTimeField(auto_now_add=True, verbose_name='Fecha de Creación')

    class Meta:
        db_table = 'notificacion'
        verbose_name = 'Notificación'
        verbose_name_plural = 'Notificaciones'

    def get_destino_url(self):
        """Devuelve la ruta de la pantalla asociada a la notificación."""
        import unicodedata

        def _norm(txt):
            return ''.join(
                c for c in unicodedata.normalize('NFKD', (txt or '').lower())
                if not unicodedata.combining(c)
            )

        tipo = _norm(self.tipo)
        msg = _norm(self.mensaje)
        es_admin = bool(self.usuario and (self.usuario.is_staff or getattr(self.usuario, 'es_admin', False)))

        if es_admin:
            if 'reembolso' in tipo or 'reembolso' in msg:
                return reverse('listar_reembolsos_admin')
            if 'cancelac' in tipo or 'cancelac' in msg:
                return reverse('listar_cancelaciones')
            if any(k in tipo for k in ('pqrs', 'peticion', 'queja', 'reclamo', 'sugerencia')):
                return reverse('listar_pqrs')
            if any(k in tipo for k in ('pago', 'comprobante', 'factura', 'penalidad', 'alerta_pago')):
                return reverse('admin_comprobantes')
            if 'reserva' in tipo or self.reserva_id:
                return reverse('gestion_reservas')
            if 'categoria' in tipo:
                return reverse('listar_categorias')
            if 'paquete' in tipo:
                return reverse('listar_paquetes')
            if 'actividad' in tipo:
                return reverse('listar_actividades')
            if 'temporada' in tipo:
                return reverse('listar_temporadas')
            if 'tarifa' in tipo:
                return reverse('listar_tarifas')
            if 'promocion' in tipo:
                return reverse('listar_promociones')
            if 'blog' in tipo:
                return reverse('listar_blog')
            if 'calificacion' in tipo or 'experiencia' in tipo:
                return reverse('listar_calificaciones')
            if 'guia' in tipo:
                return reverse('gestion_guias')
            if 'usuario' in tipo:
                return reverse('gestion_usuarios')
            return reverse('dashboard_admin')

        es_guia = bool(self.usuario and getattr(self.usuario, 'es_guia', False))
        if es_guia:
            return reverse('perfil_detalles')

        if 'reembolso' in tipo or 'reembolso' in msg:
            return reverse('mis_reembolsos_usuario')
        if 'cancelac' in tipo or 'cancelac' in msg:
            return reverse('mis_cancelaciones')
        if any(k in tipo for k in ('pago', 'comprobante', 'factura', 'penalidad', 'alerta_pago')):
            return reverse('mis_comprobantes')
        if any(k in tipo for k in ('pqrs', 'peticion', 'queja', 'reclamo', 'sugerencia')):
            return reverse('mis_pqrs')
        if 'calificacion' in tipo or 'experiencia' in tipo:
            return reverse('mis_calificaciones')
        if any(k in tipo for k in ('categoria', 'paquete', 'actividad', 'temporada', 'tarifa')):
            return reverse('tours')
        if 'promocion' in tipo:
            return reverse('promociones_publicas')
        if 'blog' in tipo or 'articulo' in tipo or 'historia' in tipo:
            return reverse('blog')
        if 'reserva' in tipo or self.reserva_id:
            return reverse('mis_reservas_usuario')
        if any(k in msg for k in ('contrasena', 'clave', 'seguridad')):
            return reverse('configuracion_usuario')
        if 'usuario' in tipo or 'perfil' in msg:
            return reverse('perfil_detalles')
        if 'autentic' in tipo or 'login' in tipo or 'sesion' in tipo:
            return reverse('dashboard_turista')

        return reverse('dashboard_turista')

    def __str__(self):
        return f'Notificación {self.id} - {self.usuario}'


class Calificacion(models.Model):
    """
    Calificación y reseña de una experiencia o reserva de un paquete turístico
    realizada por un cliente o usuario registrado.
    """
    id = models.AutoField(primary_key=True)
    reserva = models.ForeignKey('Reserva', on_delete=models.SET_NULL, related_name='calificaciones', verbose_name='Reserva Calificada', null=True, blank=True)
    tipo = models.CharField(max_length=20, default='experiencia', verbose_name='Tipo', help_text='Tipo de reseña: experiencia, pregunta, etc.')
    titulo = models.CharField(max_length=255, verbose_name='Título')
    puntaje_estrellas = PositiveTinyIntegerField(default=5, validators=[MinValueValidator(1, message="La calificación mínima es 1 estrella."), MaxValueValidator(5, message="La calificación máxima es 5 estrellas.")], verbose_name='Puntaje / Estrellas')
    comentario = models.TextField(verbose_name='Comentario / Reseña')
    visible = models.BooleanField(default=True, verbose_name='¿Visible?')
    admin_respuesta = models.TextField(blank=True, null=True, verbose_name='Respuesta del Admin')
    fecha_calificacion = models.DateTimeField(auto_now_add=True, verbose_name='Fecha de Calificación')

    class Meta:
        db_table = 'comunidad_calificacion'
        ordering = ['-fecha_calificacion']
        verbose_name = 'Calificación'
        verbose_name_plural = 'Calificaciones'

    def __str__(self):
        """Retorna el título de la calificación y el puntaje en estrellas."""
        return f'{self.titulo} - {self.puntaje_estrellas} estrellas'

# ==============================================================================
# GUIAS
# ==============================================================================

class PlanGuia(models.Model):
    """
    Modelo que representa la entidad 'plan_guia' del MER.
    Permite asignar un guía turístico a un paquete específico con fechas e idioma de servicio.
    """
    id = models.AutoField(primary_key=True)
    idioma_servicio = models.CharField(max_length=50, verbose_name='Idioma del Servicio')
    fecha_creacion = models.DateTimeField(auto_now_add=True, verbose_name='Fecha de Creación')
    fecha_inicio_plan = models.DateField(verbose_name='Fecha de Inicio')
    fecha_fin_plan = models.DateField(verbose_name='Fecha de Fin')
    estado = models.BooleanField(default=True, verbose_name='¿Está Activo?')
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='planes_guia', verbose_name='Usuario / Guía')
    paquete = models.ForeignKey(Paquete, on_delete=models.CASCADE, related_name='planes_guia', verbose_name='Paquete')

    class Meta:
        db_table = 'plan_guia'
        verbose_name = 'Plan Guía'
        verbose_name_plural = 'Planes Guía'

    def __str__(self):
        nombre_guia = self.usuario.get_full_name()
        return f'Plan Guía #{self.pk} — {nombre_guia} — {self.paquete.nombre}'

# ==============================================================================
# PAGOS
# ==============================================================================

class Pago(models.Model):
    """
    Pago subido por un usuario para verificar el pago de una reserva o multa.
    El administrador puede aprobarlo o rechazarlo.
    """
    id = models.AutoField(primary_key=True)
    ESTADO_CHOICES = [('pendiente', 'Pendiente de revisión'), ('aprobado', 'Aprobado'), ('rechazado', 'Rechazado')]
    reserva = models.OneToOneField('Reserva', on_delete=models.CASCADE, related_name='pago', verbose_name='Reserva')
    referencia = models.CharField(max_length=100, verbose_name='Número de referencia / transacción', help_text='Número de comprobante, transacción o referencia bancaria')
    banco_origen = models.CharField(max_length=100, verbose_name='Banco / medio de pago')
    metodo_pago = models.CharField(max_length=50, verbose_name='Método de Pago')
    monto = models.DecimalField(max_digits=12, decimal_places=2, default=0.0, verbose_name='Monto pagado')
    imagen_comprobante = models.ImageField(upload_to='comprobantes/%Y/%m/', verbose_name='Imagen del comprobante')
    descripcion = models.TextField(blank=True, verbose_name='Descripción / nota adicional')
    estado_transaccion = models.CharField(max_length=20, choices=ESTADO_CHOICES, default='pendiente', verbose_name='Estado')
    nota_admin = models.TextField(blank=True, verbose_name='Nota del administrador')
    fecha_pago = models.DateTimeField(default=timezone.now, verbose_name='Fecha exacta del pago bancario')
    fecha_envio = models.DateTimeField(auto_now_add=True, verbose_name='Fecha de envío')
    fecha_revision = models.DateTimeField(null=True, blank=True, verbose_name='Fecha de revisión')

    class Meta:
        db_table = 'pago'
        verbose_name = 'Pago'
        verbose_name_plural = 'Pagos'
        ordering = ['-fecha_envio']
        constraints = [
            models.UniqueConstraint(
                Lower('referencia'),
                condition=models.Q(estado_transaccion__in=['pendiente', 'aprobado']),
                name='unique_pago_referencia_activa',
            )
        ]

    @property
    def usuario(self):
        """Retorna el usuario de la reserva asociada."""
        return self.reserva.usuario if self.reserva else None

    @property
    def banco_origen_pago(self):
        return self.banco_origen

    @property
    def monto_pagado(self):
        return self.monto

    @property
    def estado_pago(self):
        return self.estado_transaccion

    @property
    def nota_admin_pago(self):
        return self.nota_admin

    def __str__(self):
        """Retorna el ID, usuario y estado del pago como representación textual."""
        username = self.usuario.username if self.usuario else "N/A"
        return f'Pago #{self.pk} — {username} — {self.get_estado_transaccion_display()}'

    def clean(self):
        super().clean()
        if self.referencia:
            ref_limpia = self.referencia.strip()
            self.referencia = ref_limpia
            if self.estado_transaccion in ('pendiente', 'aprobado'):
                qs_ref = Pago.objects.filter(
                    referencia__iexact=ref_limpia,
                    estado_transaccion__in=['pendiente', 'aprobado'],
                )
                if self.pk:
                    qs_ref = qs_ref.exclude(pk=self.pk)
                if qs_ref.exists():
                    raise ValidationError({
                        'referencia': 'Ya existe un comprobante registrado con este número de referencia bancaria.'
                    })

        if self.estado_transaccion == 'aprobado':
            if not self.banco_origen:
                raise ValidationError({'banco_origen': 'Debe especificar el banco de origen para aprobar el comprobante.'})
            if not self.monto:
                raise ValidationError({'monto': 'Debe especificar el monto pagado para aprobar el comprobante.'})

            if self.reserva:
                monto_requerido = self.reserva.penalidad if self.reserva.estado_cancelacion == 'aprobada' and self.reserva.penalidad and self.reserva.penalidad > 0 else self.reserva.monto_total
                if self.monto < monto_requerido:
                    raise ValidationError({'monto': 'El monto pagado no puede ser menor al monto requerido para esta reserva o penalidad.'})
        elif self.estado_transaccion == 'rechazado':
            if not self.nota_admin:
                raise ValidationError({'nota_admin': 'Debe justificar el rechazo añadiendo una nota del administrador.'})

    def save(self, *args, **kwargs):
        self.clean()
        if self.estado_transaccion == 'aprobado' and self.reserva:
            es_penalidad = self.reserva.estado_cancelacion == 'aprobada' and self.reserva.penalidad and self.reserva.penalidad > 0
            if not es_penalidad:
                self.reserva.estado_reserva = 'confirmada'
                self.reserva.save()
        elif self.estado_transaccion == 'rechazado' and self.reserva and (self.reserva.estado_reserva == 'pendiente'):
            pass
        super().save(*args, **kwargs)

# ==============================================================================
# PROMOCIONES
# ==============================================================================
class Promocion(models.Model):
    """Promoción o descuento aplicado a un paquete turístico durante un período determinado."""
    id = models.AutoField(primary_key=True)
    nombre = models.CharField(max_length=150, verbose_name='Nombre de la promoción')
    descripcion = models.TextField(verbose_name='Descripción')
    porcentaje_descuento = models.PositiveIntegerField(
        verbose_name='Porcentaje de descuento',
        validators=[
            MinValueValidator(1, message="El porcentaje de descuento debe ser al menos 1%."),
            MaxValueValidator(100, message="El porcentaje de descuento no puede exceder el 100%.")
        ]
    )
    fecha_fin = models.DateField(verbose_name='Fecha de fin')
    fecha_inicio = models.DateField(verbose_name='Fecha de inicio')
    codigo_promocion = models.CharField(max_length=20, unique=True, verbose_name='Código de promoción')
    condiciones = models.TextField(blank=True, null=True, verbose_name='Condiciones')
    codigo_cupon = models.CharField(max_length=30, unique=True, blank=True, null=True, verbose_name='Código de cupón')
    activa = models.BooleanField(default=True, verbose_name='¿Activa?')

    class Meta:
        verbose_name = 'Promoción'
        verbose_name_plural = 'Promociones'

    def clean(self):
        super().clean()
        if self.fecha_inicio and self.fecha_fin:
            if self.fecha_fin < self.fecha_inicio:
                raise ValidationError({'fecha_fin': 'La fecha de fin no puede ser anterior a la fecha de inicio.'})
        if self.porcentaje_descuento is not None:
            if self.porcentaje_descuento < 1 or self.porcentaje_descuento > 100:
                raise ValidationError({'porcentaje_descuento': 'El porcentaje de descuento debe encontrarse entre 1 y 100.'})

    def save(self, *args, **kwargs):
        if self.codigo_promocion:
            self.codigo_promocion = self.codigo_promocion.strip().upper()
        if not self.codigo_cupon or not str(self.codigo_cupon).strip():
            self.codigo_cupon = None
        else:
            self.codigo_cupon = str(self.codigo_cupon).strip().upper()
        super().save(*args, **kwargs)

    def __str__(self):
        """Retorna el nombre y porcentaje de descuento de la promoción."""
        return f'{self.nombre} ({self.porcentaje_descuento}%)'

# ==============================================================================
# BITÁCORA DEL SISTEMA
# ==============================================================================

class Bitacora(models.Model):
    """
    Bitácora del sistema para trazabilidad de acciones, seguridad web y monitoreo
    de cambios en los registros de la base de datos con conexiones a Seguimiento,
    Reserva, PQRS, Pago y Usuario.
    """
    ACCION_CHOICES = [
        ('INSERT', 'Creación / Registro'),
        ('UPDATE', 'Modificación / Actualización'),
        ('DELETE', 'Eliminación'),
        ('LOGIN', 'Inicio de Sesión'),
        ('LOGOUT', 'Cierre de Sesión'),
        ('ACCESO', 'Acceso / Consulta'),
        ('RESPUESTA', 'Respuesta / Seguimiento'),
        ('NOTIFICACION', 'Notificación de Sistema'),
    ]

    id = models.BigAutoField(primary_key=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='bitacoras', verbose_name='Usuario Responsable')
    seguimiento = models.ForeignKey(Seguimiento, on_delete=models.SET_NULL, null=True, blank=True, related_name='bitacoras', verbose_name='Seguimiento Asociado')
    reserva = models.ForeignKey(Reserva, on_delete=models.SET_NULL, null=True, blank=True, related_name='bitacoras', verbose_name='Reserva Asociada')
    pqrs = models.ForeignKey(PQRS, on_delete=models.SET_NULL, null=True, blank=True, related_name='bitacoras', verbose_name='PQRS Asociada')
    pago = models.ForeignKey(Pago, on_delete=models.SET_NULL, null=True, blank=True, related_name='bitacoras', verbose_name='Pago Asociado')
    accion = models.CharField(max_length=50, choices=ACCION_CHOICES, default='UPDATE', verbose_name='Acción Realizada')
    modulo = models.CharField(max_length=100, default='General', db_index=True, verbose_name='Módulo / Tabla Afectada')
    registro_id = models.BigIntegerField(null=True, blank=True, db_index=True, verbose_name='ID del Registro', help_text='Identificador numérico del registro modificado en la tabla.')
    fecha_registro = models.DateTimeField(default=timezone.now, db_index=True, verbose_name='Fecha y Hora del Registro')
    ip_origen = models.GenericIPAddressField(null=True, blank=True, verbose_name='Dirección IP de Origen', help_text='Dirección IPv4 o IPv6 desde donde se ejecutó la acción.')
    descripcion = models.TextField(blank=True, null=True, verbose_name='Descripción / Observaciones')

    class Meta:
        db_table = 'bitacora'
        verbose_name = 'Bitácora'
        verbose_name_plural = 'Bitácoras'
        ordering = ['-fecha_registro']
        indexes = [
            models.Index(fields=['modulo', 'registro_id'], name='idx_bitacora_modulo_reg'),
            models.Index(fields=['usuario', '-fecha_registro'], name='idx_bitacora_usr_fecha'),
            models.Index(fields=['seguimiento'], name='idx_bitacora_seguimiento'),
            models.Index(fields=['reserva'], name='idx_bitacora_reserva'),
            models.Index(fields=['pqrs'], name='idx_bitacora_pqrs'),
            models.Index(fields=['pago'], name='idx_bitacora_pago'),
        ]

    def __str__(self):
        usuario_str = self.usuario.username if self.usuario else 'Anónimo/Sistema'
        ref_id = f" (ID: {self.registro_id})" if self.registro_id else ""
        return f"[{self.fecha_registro.strftime('%Y-%m-%d %H:%M:%S')}] {self.accion} en {self.modulo}{ref_id} por {usuario_str}"


# ==============================================================================
# REGISTRO AUTOMÁTICO DE AUDITORÍA (DJANGO-AUDITLOG)
# ==============================================================================
try:
    from auditlog.registry import auditlog
    auditlog.register(Reserva)
    auditlog.register(Pago)
except Exception as e:
    logger.warning("No se pudo registrar modelos en auditlog: %s", e)

# ==============================================================================
# MODIFICACION RESERVA
# ==============================================================================

class ModificacionReserva(models.Model):
    reserva = models.ForeignKey('Reserva', on_delete=models.CASCADE, related_name='modificaciones_personas')
    usuario = models.ForeignKey('Usuario', on_delete=models.SET_NULL, null=True, blank=True, related_name='modificaciones_reserva')
    adultos_anteriores = models.PositiveSmallIntegerField()
    adultos_nuevos = models.PositiveSmallIntegerField()
    menores_anteriores = models.PositiveSmallIntegerField()
    menores_nuevos = models.PositiveSmallIntegerField()
    monto_anterior = models.DecimalField(max_digits=12, decimal_places=2)
    monto_nuevo = models.DecimalField(max_digits=12, decimal_places=2)
    motivo = models.TextField(blank=True)
    realizado_por_admin = models.BooleanField(default=False)
    fecha_modificacion = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'modificacion_reserva'
        ordering = ['-fecha_modificacion']

    def __str__(self):
        return f'Modificación de reserva #{self.reserva_id} — {self.fecha_modificacion}'


# ==============================================================================
# NOTA DE CRÉDITO / REEMBOLSO PARCIAL
# ==============================================================================

class NotaCredito(models.Model):
    """
    Registro contable de reembolso parcial o saldo a favor generado al reducir
    personas en una reserva ya pagada, manteniendo intacto el pago original.
    """
    MODALIDAD_CHOICES = [
        ('reembolso', 'Reembolso parcial al método original'),
        ('credito', 'Saldo a favor en la cuenta'),
    ]
    ESTADO_CHOICES = [
        ('procesada', 'Procesada (Acreditada)'),
        ('pendiente_reembolso', 'Pendiente de desembolso'),
        ('sin_reembolso', 'Sin reembolso aplicable'),
    ]

    codigo = models.CharField(max_length=32, unique=True, blank=True, verbose_name='Código de Nota de Crédito')
    reserva = models.ForeignKey('Reserva', on_delete=models.CASCADE, related_name='notas_credito', verbose_name='Reserva')
    pago_original = models.ForeignKey('Pago', on_delete=models.PROTECT, related_name='notas_credito', verbose_name='Pago Original')
    modificacion = models.OneToOneField('ModificacionReserva', on_delete=models.SET_NULL, null=True, blank=True, related_name='nota_credito', verbose_name='Modificación Asociada')
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='notas_credito', verbose_name='Usuario')
    modalidad = models.CharField(max_length=20, choices=MODALIDAD_CHOICES, verbose_name='Modalidad de Devolución')
    estado = models.CharField(max_length=25, choices=ESTADO_CHOICES, default='procesada', verbose_name='Estado')
    cupos_liberados = models.PositiveSmallIntegerField(default=0, verbose_name='Cupos Liberados')
    monto_bruto_diferencia = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'), verbose_name='Diferencia Bruta')
    porcentaje_penalidad = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('0.00'), verbose_name='Porcentaje de Penalidad')
    monto_penalidad = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'), verbose_name='Monto de Penalidad')
    monto_devuelto = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'), verbose_name='Monto Devuelto / Acreditado')
    politica_aplicada = models.CharField(max_length=255, blank=True, verbose_name='Política Aplicada')
    motivo = models.TextField(blank=True, verbose_name='Motivo')
    fecha_emision = models.DateTimeField(auto_now_add=True, verbose_name='Fecha de Emisión')

    class Meta:
        db_table = 'nota_credito'
        verbose_name = 'Nota de Crédito'
        verbose_name_plural = 'Notas de Crédito'
        ordering = ['-fecha_emision']

    def save(self, *args, **kwargs):
        if not self.codigo:
            import uuid
            self.codigo = f"NC-{timezone.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.codigo} — Reserva #{self.reserva_id} (COP ${self.monto_devuelto:,.0f})'


# ==============================================================================
# REEMBOLSOS BANCARIOS (GESTIÓN CON COMPROBANTES DE TRANSFERENCIA)
# ==============================================================================

class Reembolso(models.Model):
    """
    Registro y gestión de reembolsos monetarios reales a turistas tras cancelaciones.
    El administrador realiza la transferencia bancaria (Nequi, Daviplata, Bancolombia, etc.)
    y sube la captura del comprobante bancario para que el turista y la administración
    puedan auditarlo y visualizarlo.
    """
    ESTADO_CHOICES = [
        ('pendiente', 'Pendiente de desembolso'),
        ('completado', 'Completado (Reembolsado)'),
        ('rechazado', 'Rechazado / No aplica'),
    ]

    id = models.AutoField(primary_key=True)
    reserva = models.ForeignKey(
        'Reserva',
        on_delete=models.CASCADE,
        related_name='reembolsos',
        verbose_name='Reserva Asociada'
    )
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='reembolsos',
        verbose_name='Turista Beneficiario'
    )
    pago_asociado = models.ForeignKey(
        'Pago',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reembolsos',
        verbose_name='Pago Original'
    )

    monto_total_reserva = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        verbose_name='Monto Total Pagado'
    )
    penalidad_aplicada = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        verbose_name='Penalidad Retenida'
    )
    monto_reembolsado = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        verbose_name='Monto a Reembolsar / Devuelto'
    )

    estado = models.CharField(
        max_length=25,
        choices=ESTADO_CHOICES,
        default='pendiente',
        verbose_name='Estado del Reembolso'
    )
    motivo = models.TextField(
        blank=True,
        verbose_name='Motivo de la Cancelación / Solicitud'
    )

    # Soporte bancario: captura de pantalla subida por la administración
    imagen_comprobante = models.ImageField(
        upload_to='comprobantes_reembolsos/%Y/%m/',
        null=True,
        blank=True,
        verbose_name='Comprobante de Transferencia de Reembolso'
    )
    banco_emisor = models.CharField(
        max_length=100,
        blank=True,
        verbose_name='Banco / Billetera Emisora (Monagua)'
    )
    banco_destino = models.CharField(
        max_length=100,
        blank=True,
        verbose_name='Banco / Billetera Destino (Turista)'
    )
    cuenta_o_telefono = models.CharField(
        max_length=100,
        blank=True,
        verbose_name='Cuenta / Teléfono del Turista'
    )
    referencia_transferencia = models.CharField(
        max_length=100,
        blank=True,
        verbose_name='Número de Aprobación / Referencia Bancaria'
    )

    notas_admin = models.TextField(
        blank=True,
        verbose_name='Observaciones del Administrador / Soporte'
    )
    gestionado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reembolsos_gestionados',
        verbose_name='Gestionado por'
    )

    fecha_solicitud = models.DateTimeField(
        auto_now_add=True,
        verbose_name='Fecha de Solicitud'
    )
    fecha_reembolso = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name='Fecha de Desembolso / Transferencia'
    )

    class Meta:
        db_table = 'reembolso'
        verbose_name = 'Reembolso'
        verbose_name_plural = 'Reembolsos'
        ordering = ['-fecha_solicitud']

    @property
    def porcentaje_penalidad(self):
        if not self.monto_total_reserva or self.monto_total_reserva <= 0:
            return Decimal('0')
        return (Decimal(self.penalidad_aplicada or 0) / Decimal(self.monto_total_reserva) * Decimal('100')).quantize(Decimal('1'))

    @property
    def porcentaje_reembolso(self):
        if not self.monto_total_reserva or self.monto_total_reserva <= 0:
            return Decimal('0')
        return (Decimal(self.monto_reembolsado or 0) / Decimal(self.monto_total_reserva) * Decimal('100')).quantize(Decimal('1'))

    @property
    def politica_tramo_label(self):
        pct_r = self.porcentaje_reembolso
        if pct_r >= 100:
            return f"Cancelación Gratuita ({pct_r:.0f}% reembolso / {self.porcentaje_penalidad:.0f}% penalidad)"
        if pct_r >= 75:
            return f"Favorable ({pct_r:.0f}% reembolso / {self.porcentaje_penalidad:.0f}% penalidad)"
        if pct_r >= 50:
            return f"Parcial ({pct_r:.0f}% reembolso / {self.porcentaje_penalidad:.0f}% penalidad)"
        return f"Sin reembolso ({self.porcentaje_penalidad:.0f}% penalidad)"

    @property
    def politica_badge_class(self):
        pct_r = self.porcentaje_reembolso
        if pct_r >= 75:
            return "bg-success bg-opacity-10 text-success border border-success border-opacity-25"
        if pct_r >= 50:
            return "bg-warning bg-opacity-10 text-dark border border-warning border-opacity-25"
        return "bg-danger bg-opacity-10 text-danger border border-danger border-opacity-25"

    def __str__(self):
        return f"Reembolso #{self.id} — Reserva #{self.reserva_id} — {self.usuario.get_full_name() or self.usuario.username} (COP ${self.monto_reembolsado:,.0f})"


