import re
import secrets
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.utils.html import strip_tags

OTP_EXPIRACION_SEGUNDOS = 600
OTP_COOLDOWN_SEGUNDOS = 60
OTP_MAX_INTENTOS = 5


def generar_otp_seguro():
    """Genera un código OTP numérico de 6 dígitos usando secrets."""
    return str(100000 + secrets.randbelow(900000))


def enmascarar_email(email):
    """Enmascara parcialmente un correo electrónico para mostrarlo en pantalla."""
    partes = (email or '').split('@')
    if len(partes) == 2 and partes[0]:
        return f"{partes[0][0]}***@{partes[1]}"
    return email


def validar_politica_password(password):
    """
    Valida la política unificada de contraseñas de Monagua (mínimo nivel medio / Normal):
    - Obligatorio: mínimo 8 caracteres.
    - Nivel medio: combinar al menos 2 tipos de caracteres entre mayúsculas, minúsculas,
      números o caracteres especiales (@$!%*?&._-#), equivalente a score >= 3 en la barra
      de fortaleza visual.
    """
    if not password or len(password) < 8:
        raise ValidationError("La contraseña debe tener al menos 8 caracteres para garantizar su seguridad.")

    tipos_cumplidos = sum([
        bool(re.search(r'[A-Z]', password)),
        bool(re.search(r'[a-z]', password)),
        bool(re.search(r'[0-9]', password)),
        bool(re.search(r'[@$!%*?&._\-#]', password)),
    ])
    if tipos_cumplidos < 2:
        raise ValidationError(
            "La contraseña debe alcanzar al menos nivel medio: mínimo 8 caracteres y combinar "
            "al menos 2 tipos de caracteres (mayúsculas, minúsculas, números o símbolos)."
        )


def enviar_correo_otp(email, otp, asunto, template_html, contexto_extra=None):
    """Renderiza y envía un correo electrónico HTML con código OTP."""
    contexto = {'otp': otp}
    if contexto_extra:
        contexto.update(contexto_extra)
    html_mensaje = render_to_string(template_html, contexto)
    texto_plano = strip_tags(html_mensaje)
    from_email = getattr(
        settings,
        'DEFAULT_FROM_EMAIL',
        getattr(settings, 'EMAIL_HOST_USER', 'monaguamongua@gmail.com'),
    )
    send_mail(
        asunto,
        texto_plano,
        from_email,
        [email],
        html_message=html_mensaje,
        fail_silently=False,
    )
