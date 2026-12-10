import hashlib
import hmac
import logging
import secrets
import time
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.tokens import default_token_generator
from django.core import signing
from django.core.cache import cache
from django.core.mail import send_mail
from django.core.signing import BadSignature, SignatureExpired
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.utils.encoding import force_bytes, force_str
from django.utils.html import strip_tags
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from django_ratelimit.decorators import ratelimit

from App.models import Usuario
from App.utils import crear_notificacion_sistema
from autenticacion.forms import RecuperacionPersonalizadaForm, RestablecerClaveForm

logger = logging.getLogger(__name__)

OTP_EXPIRACION_SEGUNDOS = 600
OTP_COOLDOWN_SEGUNDOS = 60
SESION_CLAVES_RESET = (
    'reset_user_id',
    'reset_email',
    'reset_otp',
    'reset_otp_time',
    'reset_otp_intentos',
)


def _limpiar_sesion_recuperacion(request):
    """Elimina de la sesión y caché temporal todas las claves del flujo de recuperación."""
    email = (request.session.get('reset_email') or '').strip().lower()
    if email:
        cache.delete(f"reset_otp_{email}")
        cache.delete(f"reset_sent_{email}")
        cache.delete(f"reset_lock_{email}")
    for clave in SESION_CLAVES_RESET:
        request.session.pop(clave, None)


def _generar_otp_seguro():
    """Genera un código OTP numérico de 6 dígitos usando secrets."""
    return str(100000 + secrets.randbelow(900000))


def _huella_password(usuario):
    """Genera una huella corta del hash de contraseña para invalidar enlaces tras su uso."""
    return hashlib.sha256((usuario.password or '').encode('utf-8')).hexdigest()[:16]


def _enmascarar_email(email):
    """Enmascara parcialmente un correo electrónico para mostrarlo en pantalla."""
    partes = (email or '').split('@')
    if len(partes) == 2 and partes[0]:
        return f"{partes[0][0]}***@{partes[1]}"
    return email


def _enviar_correo_otp_recuperacion(email, otp):
    """Renderiza y envía el correo electrónico con el código OTP de recuperación."""
    asunto = 'Código de verificación para recuperar contraseña - Monagua'
    html_mensaje = render_to_string('autenticacion/email_otp_recuperar.html', {'otp': otp})
    texto_plano = strip_tags(html_mensaje)
    from_email = getattr(settings, 'DEFAULT_FROM_EMAIL', getattr(settings, 'EMAIL_HOST_USER', 'monaguamongua@gmail.com'))
    send_mail(
        asunto,
        texto_plano,
        from_email,
        [email],
        html_message=html_mensaje,
        fail_silently=False,
    )


@ratelimit(key='ip', rate='5/m', method='POST', block=False)
def recuperar_clave_vista(request):
    """
    Inicia el flujo de recuperación de contraseña validando el correo de una cuenta activa.
    Genera un código OTP de 6 dígitos y lo envía por correo electrónico.
    Si el usuario ya está autenticado e ingresa desde Configuración, prellena su correo
    y restringe la recuperación a su propia cuenta activa.
    Protegido con rate-limiting sobre POST para evitar spam o abuso.
    """
    if request.user.is_authenticated:
        if request.GET.get('origen') == 'configuracion':
            request.session['reset_origen'] = 'configuracion'
    else:
        request.session.pop('reset_origen', None)

    desde_configuracion = bool(
        request.user.is_authenticated and request.session.get('reset_origen') == 'configuracion'
    )

    if request.method == 'POST' and getattr(request, 'limited', False):
        messages.error(request, "Has solicitado demasiados códigos de recuperación. Por favor espera unos minutos.")
        return render(request, 'autenticacion/recuperar.html', {
            'form': RecuperacionPersonalizadaForm(),
            'desde_configuracion': desde_configuracion,
        })

    if request.method == 'POST':
        form = RecuperacionPersonalizadaForm(request.POST)
        if form.is_valid():
            usuario = form.cleaned_data['usuario_encontrado']
            if desde_configuracion and usuario.pk != request.user.pk:
                messages.error(request, 'El correo electrónico ingresado debe corresponder a la cuenta con la que iniciaste sesión.')
                return render(request, 'autenticacion/recuperar.html', {
                    'form': form,
                    'desde_configuracion': desde_configuracion,
                })

            email = usuario.email.strip().lower()

            # Comprobar si ya se envió un OTP recientemente a este correo (en sesión o caché)
            last_email = (request.session.get('reset_email') or '').strip().lower()
            last_otp = request.session.get('reset_otp')
            last_otp_time = request.session.get('reset_otp_time', 0)
            tiempo_desde_ultimo = time.time() - last_otp_time

            cache_lock_key = f"reset_lock_{email}"
            cache_otp_sent_key = f"reset_sent_{email}"
            cache_otp_code_key = f"reset_otp_{email}"

            cached_otp = cache.get(cache_otp_code_key)

            # Si ya se envió un código hace menos de OTP_COOLDOWN_SEGUNDOS, reutilizarlo y redirigir
            if (last_email == email and last_otp and tiempo_desde_ultimo < OTP_COOLDOWN_SEGUNDOS) or cached_otp:
                active_otp = cached_otp or last_otp
                request.session['reset_user_id'] = usuario.id
                request.session['reset_email'] = email
                request.session['reset_otp'] = active_otp
                if not request.session.get('reset_otp_time'):
                    request.session['reset_otp_time'] = time.time()
                request.session.setdefault('reset_otp_intentos', 0)
                request.session.modified = True
                messages.info(request, f"Ya hemos generado y enviado un código de verificación a {email}. Por favor ingrésalo a continuación.")
                return redirect('verificar_otp_clave')

            # Bloqueo atómico para prevenir ráfagas concurrentes de peticiones simultáneas
            lock_acquired = cache.add(cache_lock_key, True, timeout=15)
            if not lock_acquired:
                for _ in range(12):
                    time.sleep(0.25)
                    if not cache.get(cache_lock_key):
                        break
                active_otp = cache.get(cache_otp_code_key) or request.session.get('reset_otp')
                if active_otp:
                    request.session['reset_user_id'] = usuario.id
                    request.session['reset_email'] = email
                    request.session['reset_otp'] = active_otp
                    if not request.session.get('reset_otp_time'):
                        request.session['reset_otp_time'] = time.time()
                    request.session.setdefault('reset_otp_intentos', 0)
                    request.session.modified = True
                    messages.info(request, f"Hemos enviado un código OTP a {email}.")
                    return redirect('verificar_otp_clave')

            try:
                # Comprobar nuevamente tras obtener el lock
                cached_otp = cache.get(cache_otp_code_key)
                if cached_otp:
                    request.session['reset_user_id'] = usuario.id
                    request.session['reset_email'] = email
                    request.session['reset_otp'] = cached_otp
                    if not request.session.get('reset_otp_time'):
                        request.session['reset_otp_time'] = time.time()
                    request.session.setdefault('reset_otp_intentos', 0)
                    request.session.modified = True
                    return redirect('verificar_otp_clave')

                otp = _generar_otp_seguro()

                # Guardar en sesión
                request.session['reset_user_id'] = usuario.id
                request.session['reset_email'] = email
                request.session['reset_otp'] = otp
                request.session['reset_otp_time'] = time.time()
                request.session['reset_otp_intentos'] = 0
                request.session.modified = True

                # Registrar en caché con ventana de enfriamiento
                cache.set(cache_otp_code_key, otp, timeout=OTP_COOLDOWN_SEGUNDOS)
                cache.set(cache_otp_sent_key, True, timeout=OTP_COOLDOWN_SEGUNDOS)

                _enviar_correo_otp_recuperacion(email, otp)
                messages.info(request, f"Hemos enviado un código OTP a {email}.")
                return redirect('verificar_otp_clave')
            except Exception:
                logger.error("Error al enviar correo OTP de recuperación", exc_info=True)
                cache.delete(cache_otp_code_key)
                cache.delete(cache_otp_sent_key)
                _limpiar_sesion_recuperacion(request)
                messages.error(request, "No fue posible enviar el código de verificación en este momento. Intenta nuevamente más tarde.")
                return redirect('recuperar_clave')
            finally:
                cache.delete(cache_lock_key)
        else:
            errores_no_campo = form.non_field_errors()
            if errores_no_campo:
                messages.error(request, str(errores_no_campo[0]))
            else:
                messages.error(request, 'Por favor verifica el correo electrónico ingresado.')
    else:
        if desde_configuracion:
            form = RecuperacionPersonalizadaForm(initial={
                'email': getattr(request.user, 'email', ''),
            })
        else:
            form = RecuperacionPersonalizadaForm()

    return render(request, 'autenticacion/recuperar.html', {
        'form': form,
        'desde_configuracion': desde_configuracion,
    })


def verificar_otp_recuperar_vista(request):
    """
    Valida el código OTP ingresado para la recuperación de contraseña.
    Al ser correcto, genera un token criptográfico de un solo uso ligado al estado
    de la cuenta y redirige directamente al formulario para establecer la nueva contraseña
    sin enviar un segundo correo electrónico.
    Incluye un límite estricto de 5 intentos para mitigar fuerza bruta.
    """
    if 'reset_email' not in request.session or 'reset_otp' not in request.session or 'reset_user_id' not in request.session:
        messages.error(request, 'Tu sesión de recuperación ha expirado o no es válida.')
        return redirect('recuperar_clave')

    otp_time = request.session.get('reset_otp_time', 0)
    if time.time() - otp_time > OTP_EXPIRACION_SEGUNDOS:
        _limpiar_sesion_recuperacion(request)
        messages.error(request, 'El código OTP ha expirado. Por favor solicita uno nuevo.')
        return redirect('recuperar_clave')

    intentos = request.session.get('reset_otp_intentos', 0)
    if intentos >= 5:
        _limpiar_sesion_recuperacion(request)
        messages.error(request, 'Has superado el número máximo de intentos permitidos (5). Solicita un nuevo código.')
        return redirect('recuperar_clave')

    error_otp = False

    if request.method == 'POST':
        otp_ingresado = request.POST.get('otp', '').strip()
        if hmac.compare_digest(otp_ingresado, str(request.session.get('reset_otp', ''))):
            user_id = request.session.get('reset_user_id')
            usuario = Usuario.objects.filter(id=user_id, is_active=True).first()
            if not usuario:
                _limpiar_sesion_recuperacion(request)
                messages.error(request, 'Tu cuenta no se encuentra activa o la sesión de recuperación ya no es válida.')
                return redirect('recuperar_clave')

            uid = urlsafe_base64_encode(force_bytes(usuario.pk))
            # Token firmado con huella de contraseña actual para garantizar un solo uso
            token_firmado = signing.dumps(
                {
                    'user_id': usuario.pk,
                    'email': usuario.email,
                    'pwd_fp': _huella_password(usuario),
                },
                salt='password-reset-salt',
            )

            _limpiar_sesion_recuperacion(request)
            messages.success(request, 'Código verificado correctamente. Ahora puedes establecer tu nueva contraseña.')
            return redirect('confirmar_clave', uidb64=uid, token=token_firmado)
        else:
            error_otp = True
            intentos += 1
            request.session['reset_otp_intentos'] = intentos
            restantes = 5 - intentos
            if restantes <= 0:
                _limpiar_sesion_recuperacion(request)
                messages.error(request, 'Has superado el número máximo de intentos permitidos (5). Solicita un nuevo código.')
                return redirect('recuperar_clave')
            messages.error(request, f'El código OTP ingresado es incorrecto. Te quedan {restantes} intentos.')

    email = request.session.get('reset_email', '')
    cooldown_restante = max(0, int(OTP_COOLDOWN_SEGUNDOS - (time.time() - otp_time)))
    desde_configuracion = bool(
        request.user.is_authenticated and request.session.get('reset_origen') == 'configuracion'
    )

    return render(request, 'autenticacion/verificar_otp.html', {
        'email_oculto': _enmascarar_email(email),
        'error_otp': error_otp,
        'cooldown_restante': cooldown_restante,
        'desde_configuracion': desde_configuracion,
    })


def reenviar_otp_recuperar_vista(request):
    """
    Genera y reenvía un nuevo código OTP para la recuperación de contraseña activa,
    respetando la ventana de enfriamiento de 60 segundos.
    """
    if 'reset_email' not in request.session or 'reset_user_id' not in request.session:
        messages.error(request, 'Tu sesión de recuperación ha expirado. Por favor inicia el proceso nuevamente.')
        return redirect('recuperar_clave')

    usuario = Usuario.objects.filter(id=request.session.get('reset_user_id'), is_active=True).first()
    if not usuario:
        _limpiar_sesion_recuperacion(request)
        messages.error(request, 'La cuenta asociada no está activa.')
        return redirect('recuperar_clave')

    email = usuario.email.strip().lower()
    cache_lock_key = f"reset_lock_{email}"
    cache_otp_sent_key = f"reset_sent_{email}"
    cache_otp_code_key = f"reset_otp_{email}"

    last_time = request.session.get('reset_otp_time', 0)
    tiempo_transcurrido = time.time() - last_time
    if tiempo_transcurrido < OTP_COOLDOWN_SEGUNDOS:
        segundos_restantes = max(1, int(OTP_COOLDOWN_SEGUNDOS - tiempo_transcurrido))
        messages.warning(request, f'Por favor espera {segundos_restantes} segundos antes de solicitar un nuevo código.')
        return redirect('verificar_otp_clave')

    if not cache.add(cache_lock_key, True, timeout=15):
        messages.info(request, 'Ya estamos procesando el envío de tu código. Revisa tu bandeja en unos segundos.')
        return redirect('verificar_otp_clave')

    nuevo_otp = _generar_otp_seguro()
    request.session['reset_otp'] = nuevo_otp
    request.session['reset_otp_time'] = time.time()
    request.session['reset_otp_intentos'] = 0
    request.session.modified = True

    try:
        cache.set(cache_otp_code_key, nuevo_otp, timeout=OTP_COOLDOWN_SEGUNDOS)
        cache.set(cache_otp_sent_key, True, timeout=OTP_COOLDOWN_SEGUNDOS)
        _enviar_correo_otp_recuperacion(usuario.email, nuevo_otp)
        messages.success(request, f'Se ha enviado un nuevo código OTP a {_enmascarar_email(usuario.email)}.')
    except Exception:
        logger.error("Error reenviando OTP de recuperación", exc_info=True)
        cache.delete(cache_otp_code_key)
        cache.delete(cache_otp_sent_key)
        messages.error(request, 'No fue posible reenviar el código OTP en este momento. Intenta nuevamente.')
    finally:
        cache.delete(cache_lock_key)

    return redirect('verificar_otp_clave')


def restablecer_clave_enviado_vista(request):
    """Redirige al inicio del flujo de recuperación (ya no se envía correo con enlace)."""
    return redirect('recuperar_clave')


def restablecer_clave_confirmar_vista(request, uidb64, token):
    """
    Valida uidb64 y el token recibido por correo (de un solo uso y con expiración),
    y permite al usuario activo establecer su nueva contraseña.
    """
    usuario = None
    validlink = False

    try:
        uid = force_str(urlsafe_base64_decode(uidb64))
    except (TypeError, ValueError, OverflowError):
        uid = None

    if uid is not None:
        usuario_cand = Usuario.objects.filter(pk=uid, is_active=True).first()
        if usuario_cand is not None:
            # 1. Validación de firma criptográfica con salt, max_age y huella de contraseña
            try:
                payload = signing.loads(token, salt='password-reset-salt', max_age=3600)
                if (
                    str(payload.get('user_id')) == str(usuario_cand.pk)
                    and payload.get('email') == usuario_cand.email
                    and hmac.compare_digest(str(payload.get('pwd_fp', '')), _huella_password(usuario_cand))
                ):
                    usuario = usuario_cand
                    validlink = True
            except SignatureExpired:
                logger.warning("Intento de uso de token de restablecimiento expirado.")
                messages.error(request, "Tu sesión para cambiar la contraseña ha expirado. Por favor solicita un nuevo código.")
                return render(request, 'autenticacion/recuperar_clave_form.html', {'validlink': False, 'form': None})
            except BadSignature:
                # 2. Fallback de compatibilidad con token tradicional de Django
                if default_token_generator.check_token(usuario_cand, token):
                    usuario = usuario_cand
                    validlink = True

    desde_configuracion = bool(
        request.user.is_authenticated and request.session.get('reset_origen') == 'configuracion'
    )

    if validlink and usuario is not None:
        form = RestablecerClaveForm(request.POST or None)

        if request.method == 'POST' and form.is_valid():
            nueva_clave = form.cleaned_data['new_password1']
            usuario.set_password(nueva_clave)
            usuario.save()

            if request.user.is_authenticated and request.user.pk == usuario.pk:
                update_session_auth_hash(request, usuario)

            crear_notificacion_sistema(
                usuario=usuario,
                mensaje=f"El usuario '{usuario.username}' ha restablecido su contraseña exitosamente.",
                tipo="Autenticación",
                prioridad="Alta"
            )
            if request.user.is_authenticated and request.session.pop('reset_origen', None) == 'configuracion':
                messages.success(
                    request,
                    '¡Tu contraseña ha sido restablecida con éxito! Tu sesión continúa activa.',
                    extra_tags='usuario',
                )
                return redirect('configuracion_usuario')
            return redirect('clave_guardada')

        return render(request, 'autenticacion/recuperar_clave_form.html', {
            'form': form,
            'validlink': validlink,
            'uidb64': uidb64,
            'token': token,
            'desde_configuracion': desde_configuracion,
        })

    return render(request, 'autenticacion/recuperar_clave_form.html', {
        'validlink': False,
        'form': None,
        'desde_configuracion': desde_configuracion,
    })


def restablecer_clave_guardar_vista(request):
    """Pantalla informativa de éxito tras haber cambiado la contraseña satisfactoriamente."""
    return render(request, 'autenticacion/recuperar_clave_guardar.html')
