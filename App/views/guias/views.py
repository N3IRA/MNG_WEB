from django.db import IntegrityError
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib import messages
from App.models import Usuario
from App.utils import (
    crear_notificacion_sistema,
    filtrar_por_busqueda_palabras,
    validar_unicidad_usuario,
)
from App.validators import validar_archivo_subido, validar_foto_perfil


from django.db.models import Q

def es_administrador(user):
    return user.is_authenticated and user.is_active and (user.is_staff or getattr(user, 'rol', None) == Usuario.Roles.ADMIN)


# ==============================================================================
# GESTIÓN DE GUÍAS TURÍSTICOS (ADMINISTRACIÓN)
# ==============================================================================

@user_passes_test(es_administrador)
def gestion_guias_view(request):
    """Directorio y gestión de guías turísticos con soporte para filtros y métricas."""
    estado = request.GET.get('estado', '').strip().lower()
    query = request.GET.get('q', '').strip()

    guias_base = Usuario.objects.filter(rol=Usuario.Roles.GUIA)
    total_guias = guias_base.count()
    guias_activos = guias_base.filter(is_active=True).count()
    guias_inactivos = guias_base.filter(is_active=False).count()
    guias_con_tarjeta = guias_base.filter(numero_tarjeta_profesional__isnull=False).exclude(numero_tarjeta_profesional='').count()

    guias = guias_base.order_by('-id')

    if estado == 'activos':
        guias = guias.filter(is_active=True)
    elif estado == 'inactivos':
        guias = guias.filter(is_active=False)
    elif estado in ['con_tarjeta', 'licencia']:
        guias = guias.filter(numero_tarjeta_profesional__isnull=False).exclude(numero_tarjeta_profesional='')

    if query:
        guias = filtrar_por_busqueda_palabras(
            guias,
            query,
            campos=[
                'username',
                'first_name',
                'last_name',
                'email',
                'numero_documento',
                'numero_tarjeta_profesional',
                'telefono',
            ],
        )

    contexto = {
        'guias': guias,
        'total_guias': total_guias,
        'guias_activos': guias_activos,
        'guias_inactivos': guias_inactivos,
        'guias_con_tarjeta': guias_con_tarjeta,
        'estado_seleccionado': estado,
        'q': query,
    }
    return render(request, 'admin/guias/gestion_guias.html', contexto)


@user_passes_test(es_administrador)
def guias_guardar(request):
    """Registra o actualiza la información y credenciales de un guía turístico."""
    if request.method == 'POST':
        user_id = request.POST.get('id') or request.POST.get('guia_id')
        first_name = (request.POST.get('first_name') or request.POST.get('nombre') or '').strip()
        last_name = (request.POST.get('last_name') or request.POST.get('apellido') or '').strip()
        email = (request.POST.get('email') or request.POST.get('correo') or '').strip()
        telefono = request.POST.get('telefono', '').strip()
        tipo_documento = request.POST.get('tipo_documento', 'CC').strip()
        numero_documento = (request.POST.get('numero_documento') or request.POST.get('documento') or '').strip()
        residencia = request.POST.get('residencia', '').strip()
        tarjeta_profesional = (request.POST.get('numero_tarjeta_profesional') or request.POST.get('licencia_turismo') or '').strip()
        experiencia_anos_raw = request.POST.get('experiencia_anos') or request.POST.get('experiencia') or 0
        descripcion_experiencia = (request.POST.get('descripcion_experiencia') or request.POST.get('biografia') or '').strip()
        entidad_salud = request.POST.get('entidad_salud', '').strip()
        password = request.POST.get('password', '').strip()
        imagen_perfil = request.FILES.get('imagen_perfil')

        if imagen_perfil:
            valido, err = validar_archivo_subido(imagen_perfil, validar_foto_perfil)
            if not valido:
                messages.error(request, err)
                return redirect('gestion_guias')

        try:
            experiencia_anos = int(experiencia_anos_raw) if experiencia_anos_raw else 0
        except (ValueError, TypeError):
            experiencia_anos = 0

        if user_id:
            # Actualización
            user_obj = get_object_or_404(Usuario, pk=user_id)
            email_norm = email.lower()

            error_unicidad = validar_unicidad_usuario(
                email=email_norm,
                numero_documento=numero_documento,
                telefono=telefono,
                numero_tarjeta_profesional=tarjeta_profesional,
                exclude_pk=user_obj.pk,
                requerir_email=True,
                requerir_documento=True,
            )
            if error_unicidad:
                messages.error(request, error_unicidad)
                return redirect('gestion_guias')

            user_obj.first_name = first_name
            user_obj.last_name = last_name
            user_obj.email = email_norm
            user_obj.telefono = telefono
            user_obj.tipo_documento = tipo_documento
            user_obj.numero_documento = numero_documento
            user_obj.residencia = residencia
            user_obj.numero_tarjeta_profesional = tarjeta_profesional or None
            user_obj.experiencia_anos = experiencia_anos
            user_obj.descripcion_experiencia = descripcion_experiencia
            user_obj.entidad_salud = entidad_salud
            user_obj.rol = Usuario.Roles.GUIA

            if password:
                user_obj.set_password(password)

            if imagen_perfil:
                user_obj.imagen_perfil = imagen_perfil

            try:
                user_obj.save()
            except IntegrityError:
                messages.error(request, "No se pudo actualizar el guía porque alguno de los datos únicos ya pertenece a otro usuario.")
                return redirect('gestion_guias')

            crear_notificacion_sistema(
                usuario=request.user,
                mensaje=f"Se ha actualizado la información del guía turístico: '{user_obj.get_full_name() or user_obj.username}'.",
                tipo="Guía Turístico",
                prioridad="media"
            )
            messages.success(request, f"Guía '{user_obj.get_full_name() or user_obj.username}' actualizado correctamente.", extra_tags='guia')
        else:
            # Nuevo Registro
            email_norm = email.lower()
            username = request.POST.get('username', '').strip()
            if not username:
                username = email_norm.split('@')[0] if email_norm else f"guia_{numero_documento}"

            error_unicidad = validar_unicidad_usuario(
                username=username,
                email=email_norm,
                numero_documento=numero_documento,
                telefono=telefono,
                numero_tarjeta_profesional=tarjeta_profesional,
                requerir_email=True,
                requerir_documento=True,
            )
            if error_unicidad:
                messages.error(request, error_unicidad)
                return redirect('gestion_guias')

            try:
                user_obj = Usuario.objects.create_user(
                    username=username,
                    email=email_norm,
                    password=password or 'MonaguaGuia2026*',
                    first_name=first_name,
                    last_name=last_name,
                    rol=Usuario.Roles.GUIA,
                    telefono=telefono,
                    tipo_documento=tipo_documento,
                    numero_documento=numero_documento,
                    residencia=residencia,
                    numero_tarjeta_profesional=tarjeta_profesional or None,
                    experiencia_anos=experiencia_anos,
                    descripcion_experiencia=descripcion_experiencia,
                    entidad_salud=entidad_salud,
                )
            except IntegrityError:
                messages.error(request, "No se pudo registrar el guía porque alguno de los datos únicos ya está en uso.")
                return redirect('gestion_guias')

            if imagen_perfil:
                user_obj.imagen_perfil = imagen_perfil
                user_obj.save()

            crear_notificacion_sistema(
                usuario=request.user,
                mensaje=f"Se ha registrado un nuevo guía turístico: '{user_obj.get_full_name() or user_obj.username}'.",
                tipo="Guía Turístico",
                prioridad="media"
            )
            messages.success(request, f"Guía '{user_obj.get_full_name() or user_obj.username}' registrado exitosamente.", extra_tags='guia')

    return redirect('gestion_guias')


@user_passes_test(es_administrador)
def guias_toggle_estado(request, id):
    """Activa o desactiva la cuenta de un guía turístico."""
    if request.method == 'POST':
        user_obj = get_object_or_404(Usuario, pk=id)
        if user_obj.id == request.user.id:
            messages.error(request, "No puedes desactivar tu propia cuenta de administrador.")
            return redirect('gestion_guias')

        user_obj.is_active = not user_obj.is_active
        user_obj.save()

        estado_txt = "activada" if user_obj.is_active else "desactivada"
        crear_notificacion_sistema(
            usuario=request.user,
            mensaje=f"La cuenta del guía '{user_obj.username}' ha sido {estado_txt}.",
            tipo="Guía Turístico",
            prioridad="media"
        )
        messages.success(request, f"La cuenta del guía '{user_obj.username}' ha sido {estado_txt}.", extra_tags='guia')

    return redirect('gestion_guias')


@user_passes_test(es_administrador)
def asignar_rol_guia(request, id):
    """Alterna el rol de un usuario entre Guía Turístico y Cliente."""
    if request.method == 'POST':
        user_obj = get_object_or_404(Usuario, pk=id)
        if user_obj.id == request.user.id:
            messages.error(request, "No puedes alterar tu propio rol de administrador.")
            return redirect('gestion_guias')

        if user_obj.rol == Usuario.Roles.GUIA:
            user_obj.rol = Usuario.Roles.CLIENTE
            accion = "ROL DE GUÍA RETIRADO"
            msg = f"Se ha retirado el rol de guía a '{user_obj.username}' (ahora es Cliente/Turista)."
        else:
            user_obj.rol = Usuario.Roles.GUIA
            accion = "ROL DE GUÍA ASIGNADO"
            msg = f"Se ha asignado el rol de guía turístico a '{user_obj.username}'."

        user_obj.save()

        crear_notificacion_sistema(
            usuario=user_obj,
            mensaje=msg,
            tipo="Guía Turístico",
            prioridad="media"
        )
        messages.success(request, msg, extra_tags='guia')

    return redirect('gestion_guias')
