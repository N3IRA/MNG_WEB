from django.test import TestCase, Client
from django.urls import reverse
from django.core import mail
from django.core.cache import cache
from App.models import Usuario
from autenticacion.forms import RegistroForm
from autenticacion.views.geografia import (
    get_paises,
    get_departamentos,
    get_ciudades,
    get_nombre_pais,
    get_nombre_departamento,
    get_nombre_ciudad,
)


class GeografiaLocalTestCase(TestCase):
    def setUp(self):
        self.client = Client()

    def test_geografia_dataset_cargado(self):
        """Verifica que el dataset dr5hn se cargue correctamente en memoria."""
        paises = get_paises()
        self.assertGreaterEqual(len(paises), 240)

        # Verificar Colombia
        colombia = next((p for p in paises if p['iso3'] == 'COL'), None)
        self.assertIsNotNone(colombia)
        self.assertEqual(colombia['name'], 'Colombia')

        # Verificar departamentos de Colombia
        deps = get_departamentos('COL')
        self.assertGreaterEqual(len(deps), 30)

        boyaca = next((d for d in deps if 'boyac' in d['name'].lower()), None)
        self.assertIsNotNone(boyaca)

        # Verificar municipios de Boyacá (debe contener Mongua)
        ciudades_boyaca = get_ciudades(boyaca['id'])
        self.assertGreater(len(ciudades_boyaca), 50)
        mongua = next((c for c in ciudades_boyaca if 'mongua' in c['name'].lower()), None)
        self.assertIsNotNone(mongua)

    def test_resolucion_de_nombres_geograficos(self):
        """Verifica que las funciones de resolución de texto retornen nombres correctos."""
        self.assertEqual(get_nombre_pais('COL'), 'Colombia')
        self.assertEqual(get_nombre_pais('CO'), 'Colombia')

        deps = get_departamentos('COL')
        boyaca = next((d for d in deps if 'boyac' in d['name'].lower()), None)
        self.assertIn('boyac', get_nombre_departamento(boyaca['id']).lower())

        ciudades_boyaca = get_ciudades(boyaca['id'])
        mongua = next((c for c in ciudades_boyaca if 'mongua' in c['name'].lower()), None)
        self.assertEqual(get_nombre_ciudad(mongua['id']), 'Mongua')

    def test_api_endpoints_geografia(self):
        """Comprueba que las rutas REST respondan 200 con formato JSON válido."""
        # 1. API Países
        resp_paises = self.client.get(reverse('api_paises'))
        self.assertEqual(resp_paises.status_code, 200)
        data_paises = resp_paises.json()
        self.assertIsInstance(data_paises, list)
        self.assertGreaterEqual(len(data_paises), 240)

        # 2. API Departamentos
        resp_deps = self.client.get(reverse('api_departamentos', args=['COL']))
        self.assertEqual(resp_deps.status_code, 200)
        data_deps = resp_deps.json()
        self.assertIsInstance(data_deps, list)
        boyaca = next((d for d in data_deps if 'boyac' in d['name'].lower()), None)
        self.assertIsNotNone(boyaca)

        # 3. API Ciudades
        resp_ciudades = self.client.get(reverse('api_ciudades', args=[boyaca['id']]))
        self.assertEqual(resp_ciudades.status_code, 200)
        data_ciudades = resp_ciudades.json()
        self.assertIsInstance(data_ciudades, list)
        mongua = next((c for c in data_ciudades if 'mongua' in c['name'].lower()), None)
        self.assertIsNotNone(mongua)

    def test_propiedades_usuario_geografia(self):
        """Comprueba que un usuario con IDs dr5hn resuelva correctamente sus nombres y cliente."""
        deps = get_departamentos('COL')
        boyaca = next((d for d in deps if 'boyac' in d['name'].lower()), None)
        ciudades_boyaca = get_ciudades(boyaca['id'])
        mongua = next((c for c in ciudades_boyaca if 'mongua' in c['name'].lower()), None)

        user = Usuario.objects.create(
            username='turista_dr5hn_test',
            email='turista@monagua.test',
            tipo_documento='CC',
            numero_documento='9998887771',
            telefono='3001112233',
            pais='COL',
            departamento=boyaca['id'],
            ciudad=mongua['id'],
            rol=Usuario.Roles.CLIENTE
        )

        self.assertEqual(user.cliente, user)
        self.assertEqual(user.nombre_pais, 'Colombia')
        self.assertIn('boyac', user.nombre_departamento.lower())
        self.assertEqual(user.nombre_ciudad, 'Mongua')


class RecuperacionClaveTestCase(TestCase):
    def setUp(self):
        self.client = Client()
        self.usuario = Usuario.objects.create_user(
            username='aventurero_test',
            email='test_recuperar@monagua.com',
            password='Password123!',
            numero_documento='1234567890',
            first_name='Juan',
            last_name='Perez'
        )

    def test_ruta_recuperar_apodo_eliminada(self):
        """Verifica que la ruta de recuperación de apodo ha sido eliminada del sistema."""
        resp = self.client.get('/autenticacion/recuperar-apodo/')
        self.assertEqual(resp.status_code, 404)

    def test_formulario_recuperar_clave_solo_correo(self):
        """Verifica que el formulario de recuperación solo requiera correo (sin apodo ni número de documento)."""
        resp = self.client.get(reverse('recuperar_clave'))
        self.assertEqual(resp.status_code, 200)
        self.assertNotContains(resp, 'name="username"')
        self.assertNotContains(resp, 'recuperar_apodo')
        self.assertNotContains(resp, 'name="numero_documento"')
        self.assertContains(resp, 'name="email"')

    def test_recuperacion_clave_post_exitoso_solo_con_correo(self):
        """Verifica que solo enviando el correo válido se inicie el flujo de recuperación."""
        resp = self.client.post(reverse('recuperar_clave'), {
            'email': 'test_recuperar@monagua.com'
        })
        self.assertRedirects(resp, reverse('verificar_otp_clave'))
        self.assertEqual(self.client.session.get('reset_email'), 'test_recuperar@monagua.com')
        self.assertEqual(self.client.session.get('reset_user_id'), self.usuario.id)


class RegistroOtpDeduplicacionTestCase(TestCase):
    def setUp(self):
        self.client = Client()
        cache.clear()
        mail.outbox.clear()
        self.datos_registro = {
            'first_name': 'Carlos',
            'last_name': 'Mendoza',
            'username': 'carlos_viajero',
            'email': 'carlos.mendoza@monagua.test',
            'tipo_documento': 'CC',
            'numero_documento': '1098765432',
            'telefono': '3123456789',
            'password': 'Password123!',
            'confirmar_password': 'Password123!',
            'pais': 'COL',
            'departamento': 100,
            'ciudad': 200,
        }

    def test_registro_multiple_envio_un_solo_correo(self):
        """Verifica que múltiples clics o envíos repetidos generen y envíen solo 1 correo con OTP."""
        # Primer envío (clic 1 en "Crear Cuenta")
        resp1 = self.client.post(reverse('registro'), self.datos_registro)
        self.assertRedirects(resp1, reverse('verificar_otp_registro'))
        self.assertEqual(len(mail.outbox), 1)

        otp_inicial = self.client.session.get('registro_otp')
        self.assertIsNotNone(otp_inicial)
        self.assertEqual(len(otp_inicial), 6)

        # Segundo envío inmediato (clic 2 o ráfaga de clics en "Crear Cuenta")
        resp2 = self.client.post(reverse('registro'), self.datos_registro)
        self.assertRedirects(resp2, reverse('verificar_otp_registro'))

        # Debe mantenerse exactamente 1 correo enviado (sin duplicados)
        self.assertEqual(len(mail.outbox), 1)
        # El OTP en sesión debe ser el mismo que se envió por correo
        self.assertEqual(self.client.session.get('registro_otp'), otp_inicial)

        # Tercer envío con otro cliente/petición concurrente para el mismo correo
        otro_cliente = Client()
        resp3 = otro_cliente.post(reverse('registro'), self.datos_registro)
        self.assertRedirects(resp3, reverse('verificar_otp_registro'))
        # Sigue siendo 1 solo correo gracias a la caché atómica
        self.assertEqual(len(mail.outbox), 1)

    def test_reenviar_otp_cooldown(self):
        """Verifica que el reenvío de OTP respete la ventana de enfriamiento de 60 segundos."""
        # Registro inicial
        self.client.post(reverse('registro'), self.datos_registro)
        self.assertEqual(len(mail.outbox), 1)

        # Intento de reenvío inmediato sin esperar los 60s
        resp_reenvio = self.client.get(reverse('reenviar_otp_registro'))
        self.assertRedirects(resp_reenvio, reverse('verificar_otp_registro'))
        # No debe enviarse correo adicional
        self.assertEqual(len(mail.outbox), 1)

    def test_registro_error_password_no_bloquea_y_permite_reintento(self):
        """
        Verifica que al enviar una contraseña inválida (corta o no coincidente):
        - No se exponga la contraseña dentro del x-data de Alpine.js (evitando rotura con comillas).
        - Se marque el error con data-server-error="true" para su limpieza automática al editar.
        - Se permita corregir y reenviar exitosamente sin necesidad de recargar la página.
        """
        datos_invalidos = dict(self.datos_registro)
        datos_invalidos['password'] = "mal'123"
        datos_invalidos['confirmar_password'] = "otra'456"

        resp_err = self.client.post(reverse('registro'), datos_invalidos)
        self.assertEqual(resp_err.status_code, 200)
        self.assertContains(resp_err, 'data-server-error="true"')
        self.assertNotContains(resp_err, "mal'123")
        self.assertNotContains(resp_err, "otra'456")

        # Reintento con contraseñas válidas y coincidentes
        resp_ok = self.client.post(reverse('registro'), self.datos_registro)
        self.assertRedirects(resp_ok, reverse('verificar_otp_registro'))
        self.assertEqual(len(mail.outbox), 1)


class RegistroDuplicadosTestCase(TestCase):
    """Verifica el rechazo de duplicados en RegistroForm (username, email, documento y teléfono)."""

    def setUp(self):
        self.client = Client()
        Usuario.objects.create_user(
            username='viajero_unico',
            email='viajero@monagua.test',
            password='Password123!',
            first_name='Sofia',
            last_name='Lopez',
            tipo_documento='CC',
            numero_documento='1098000111',
            telefono='3110001111',
        )
        self.base_data = {
            'first_name': 'Nuevo',
            'last_name': 'Viajero',
            'username': 'nuevo_viajero_ok',
            'email': 'nuevo@monagua.test',
            'tipo_documento': 'CC',
            'numero_documento': '1098000222',
            'telefono': '3110002222',
            'password': 'Password123!',
            'confirmar_password': 'Password123!',
            'pais': 'COL',
            'departamento': 100,
            'ciudad': 200,
        }

    def test_registro_rechaza_campos_unicos_duplicados(self):
        casos = [
            ('username', 'VIAJERO_UNICO'),
            ('email', 'VIAJERO@MONAGUA.TEST'),
            ('numero_documento', '1098000111'),
            ('telefono', '3110001111'),
        ]
        for campo, valor_dup in casos:
            with self.subTest(campo=campo):
                datos = dict(self.base_data)
                datos[campo] = valor_dup
                form = RegistroForm(data=datos)
                self.assertFalse(form.is_valid())
                self.assertIn(campo, form.errors)


class RecuperacionClaveFlujoCompletoTestCase(TestCase):
    """Pruebas integrales y de seguridad para todo el flujo de recuperación de contraseña."""

    def setUp(self):
        cache.clear()
        self.client = Client(REMOTE_ADDR='127.0.0.50')
        self.usuario = Usuario.objects.create_user(
            username='rec_completo',
            email='rec_completo@monagua.test',
            password='OldPassword123!',
            numero_documento='1055667788',
            first_name='Lucia',
            last_name='Torres',
            is_active=True,
        )
        self.inactivo = Usuario.objects.create_user(
            username='rec_inactivo',
            email='inactivo@monagua.test',
            password='OldPassword123!',
            numero_documento='1055667799',
            is_active=False,
        )

    def test_flujo_completo_recuperacion_e_invalidacion_de_un_solo_uso(self):
        import re
        mail.outbox.clear()

        # Paso 1: Solicitud inicial
        r1 = self.client.post(reverse('recuperar_clave'), {
            'email': 'rec_completo@monagua.test',
        })
        self.assertRedirects(r1, reverse('verificar_otp_clave'))
        self.assertEqual(len(mail.outbox), 1)
        otp = self.client.session.get('reset_otp')
        self.assertRegex(str(otp), r'^\d{6}$')

        # Paso 2: Verificación OTP y redirección directa al formulario de nueva contraseña (sin segundo correo)
        r2 = self.client.post(reverse('verificar_otp_clave'), {'otp': otp})
        self.assertEqual(r2.status_code, 302)
        self.assertRegex(r2.url, r'^/autenticacion/recuperar-clave/confirmar/[^/]+/[^/]+/$')
        self.assertEqual(len(mail.outbox), 1)
        self.assertNotIn('reset_otp', self.client.session)

        reset_url = r2.url

        # Paso 3a: GET formulario válido y rechazo de contraseña < 8 caracteres
        r3_get = self.client.get(reset_url)
        self.assertEqual(r3_get.status_code, 200)
        self.assertTrue(r3_get.context['validlink'])

        r3_corta = self.client.post(reset_url, {
            'new_password1': 'Abc123',
            'new_password2': 'Abc123',
        })
        self.assertEqual(r3_corta.status_code, 200)
        self.assertIn('new_password1', r3_corta.context['form'].errors)

        # Paso 3b: Cambio válido de contraseña
        r3_ok = self.client.post(reset_url, {
            'new_password1': 'NuevaClave2026!',
            'new_password2': 'NuevaClave2026!',
        })
        self.assertRedirects(r3_ok, reverse('clave_guardada'))

        self.usuario.refresh_from_db()
        self.assertTrue(self.usuario.check_password('NuevaClave2026!'))
        self.assertFalse(self.usuario.check_password('OldPassword123!'))

        # Puede iniciar sesión con la nueva contraseña
        self.assertTrue(self.client.login(username='rec_completo', password='NuevaClave2026!'))

        # Replay: el mismo enlace queda invalidado tras el cambio
        r_replay_get = self.client.get(reset_url)
        self.assertEqual(r_replay_get.status_code, 200)
        self.assertFalse(r_replay_get.context['validlink'])

        r_replay_post = self.client.post(reset_url, {
            'new_password1': 'HijackClave99!',
            'new_password2': 'HijackClave99!',
        })
        self.assertEqual(r_replay_post.status_code, 200)
        self.assertFalse(r_replay_post.context['validlink'])
        self.usuario.refresh_from_db()
        self.assertFalse(self.usuario.check_password('HijackClave99!'))

    def test_validacion_uidb64_manipulado_y_fallback_token(self):
        import re
        from django.contrib.auth.tokens import default_token_generator
        from django.utils.encoding import force_bytes
        from django.utils.http import urlsafe_base64_encode

        mail.outbox.clear()
        self.client.post(reverse('recuperar_clave'), {
            'email': 'rec_completo@monagua.test',
        })
        otp = self.client.session.get('reset_otp')
        r2 = self.client.post(reverse('verificar_otp_clave'), {'otp': otp})
        self.assertEqual(r2.status_code, 302)
        self.assertEqual(len(mail.outbox), 1)

        token_firmado = r2.url.rstrip('/').split('/')[-1]

        # uidb64 manipulado (de otro usuario) no debe aceptar el token firmado
        uid_otro = urlsafe_base64_encode(force_bytes(self.inactivo.pk))
        r_uid_fake = self.client.get(reverse('confirmar_clave', kwargs={'uidb64': uid_otro, 'token': token_firmado}))
        self.assertEqual(r_uid_fake.status_code, 200)
        self.assertFalse(r_uid_fake.context['validlink'])

        # Token alterado renderiza página amigable con validlink=False (no 400 crudo)
        uid_real = urlsafe_base64_encode(force_bytes(self.usuario.pk))
        r_bad = self.client.get(reverse('confirmar_clave', kwargs={'uidb64': uid_real, 'token': 'token-corrupto'}))
        self.assertEqual(r_bad.status_code, 200)
        self.assertFalse(r_bad.context['validlink'])

        # Fallback tradicional con default_token_generator funciona para usuario activo
        tok_std = default_token_generator.make_token(self.usuario)
        r_std = self.client.get(reverse('confirmar_clave', kwargs={'uidb64': uid_real, 'token': tok_std}))
        self.assertEqual(r_std.status_code, 200)
        self.assertTrue(r_std.context['validlink'])

        # Fallback rechaza cuenta inactiva
        tok_inact = default_token_generator.make_token(self.inactivo)
        r_inact = self.client.get(reverse('confirmar_clave', kwargs={'uidb64': uid_otro, 'token': tok_inact}))
        self.assertEqual(r_inact.status_code, 200)
        self.assertFalse(r_inact.context['validlink'])

    def test_cuenta_inactiva_intentos_expiracion_reenvio_y_ratelimit_get(self):
        import time

        mail.outbox.clear()

        # Cuenta inactiva rechazada en el paso 1
        r_inact = self.client.post(reverse('recuperar_clave'), {
            'email': 'inactivo@monagua.test',
        })
        self.assertEqual(r_inact.status_code, 200)
        self.assertNotIn('reset_otp', self.client.session)
        self.assertEqual(len(mail.outbox), 0)

        # GET repetidos no activan el rate limit de envío
        for _ in range(7):
            r_get = self.client.get(reverse('recuperar_clave'))
            self.assertEqual(r_get.status_code, 200)
            msgs = [str(m) for m in r_get.context['messages']]
            self.assertNotIn('demasiados códigos', ' '.join(msgs).lower())

        # Límite de 5 intentos incorrectos de OTP
        self.client.post(reverse('recuperar_clave'), {
            'email': 'rec_completo@monagua.test',
        })
        for i in range(4):
            r_err = self.client.post(reverse('verificar_otp_clave'), {'otp': '000000'})
            self.assertEqual(r_err.status_code, 200)
            self.assertTrue(r_err.context['error_otp'])
        r_5 = self.client.post(reverse('verificar_otp_clave'), {'otp': '000000'})
        self.assertRedirects(r_5, reverse('recuperar_clave'))
        self.assertNotIn('reset_otp', self.client.session)

        # Reenvío OTP con cooldown de 60s y luego habilitado
        self.client.post(reverse('recuperar_clave'), {
            'email': 'rec_completo@monagua.test',
        })
        otp_inicial = self.client.session.get('reset_otp')
        r_cool = self.client.get(reverse('reenviar_otp_clave'))
        self.assertRedirects(r_cool, reverse('verificar_otp_clave'))
        self.assertEqual(self.client.session.get('reset_otp'), otp_inicial)

        # Simular paso de 61s para habilitar reenvío
        ses = self.client.session
        ses['reset_otp_time'] = time.time() - 61
        ses.save()
        r_reenvio = self.client.get(reverse('reenviar_otp_clave'))
        self.assertRedirects(r_reenvio, reverse('verificar_otp_clave'))
        self.assertEqual(len(mail.outbox), 3)

        # Expiración > 600s invalida la sesión OTP
        ses = self.client.session
        ses['reset_otp_time'] = time.time() - 605
        ses.save()
        r_exp = self.client.get(reverse('verificar_otp_clave'))
        self.assertRedirects(r_exp, reverse('recuperar_clave'))
        self.assertNotIn('reset_otp', self.client.session)

    def test_recuperar_clave_multiple_envio_un_solo_correo(self):
        """Múltiples clics o envíos repetidos en recuperar contraseña solo envían 1 correo OTP."""
        mail.outbox.clear()
        cache.clear()
        payload = {'email': 'rec_completo@monagua.test'}

        r1 = self.client.post(reverse('recuperar_clave'), payload)
        self.assertRedirects(r1, reverse('verificar_otp_clave'))
        otp_1 = self.client.session.get('reset_otp')
        self.assertEqual(len(mail.outbox), 1)

        r2 = self.client.post(reverse('recuperar_clave'), payload)
        self.assertRedirects(r2, reverse('verificar_otp_clave'))
        self.assertEqual(self.client.session.get('reset_otp'), otp_1)
        self.assertEqual(len(mail.outbox), 1)

        r3 = self.client.post(reverse('recuperar_clave'), payload)
        self.assertRedirects(r3, reverse('verificar_otp_clave'))
        self.assertEqual(self.client.session.get('reset_otp'), otp_1)
        self.assertEqual(len(mail.outbox), 1)

    def test_verificacion_otp_no_envia_segundo_correo_y_fallo_smtp_en_solicitud_limpia_sesion(self):
        from unittest.mock import patch

        mail.outbox.clear()
        with patch('autenticacion.views.recuperar_clave.views.send_mail', side_effect=RuntimeError('SMTP caido')):
            r_fail = self.client.post(reverse('recuperar_clave'), {
                'email': 'rec_completo@monagua.test',
            })
        self.assertRedirects(r_fail, reverse('recuperar_clave'))
        self.assertNotIn('reset_otp', self.client.session)
        self.assertEqual(len(mail.outbox), 0)

        # Solicitud exitosa envía 1 solo correo (OTP) y al verificarlo NO se invoca send_mail
        self.client.post(reverse('recuperar_clave'), {
            'email': 'rec_completo@monagua.test',
        })
        self.assertEqual(len(mail.outbox), 1)
        otp = self.client.session.get('reset_otp')

        with patch('autenticacion.views.recuperar_clave.views.send_mail') as mock_mail:
            r2 = self.client.post(reverse('verificar_otp_clave'), {'otp': otp})
            mock_mail.assert_not_called()

        self.assertEqual(r2.status_code, 302)
        self.assertRegex(r2.url, r'^/autenticacion/recuperar-clave/confirmar/[^/]+/[^/]+/$')
        self.assertNotIn('reset_otp', self.client.session)
        self.assertEqual(len(mail.outbox), 1)


class CambioClaveConfiguracionSeguridadTests(TestCase):
    """
    Pruebas del apartado Cambiar Contraseña en /configuracion/:
    - Reutilización del formulario y componente de seguridad de registro.
    - Autenticación por OTP al correo dentro de la cuenta antes de aplicar el cambio.
    - Mantenimiento de sesión activa (update_session_auth_hash).
    - Enlace de restablecimiento por olvido de contraseña actual desde dentro de la cuenta.
    """

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.usuario = Usuario.objects.create_user(
            username='cfg_usuario',
            email='cfg_usuario@monagua.test',
            password='OldPassword123!',
            numero_documento='1088776655',
            telefono='3110001122',
            is_active=True,
        )
        self.otro_usuario = Usuario.objects.create_user(
            username='cfg_otro',
            email='cfg_otro@monagua.test',
            password='OtroPassword123!',
            numero_documento='1088776699',
            telefono='3110001199',
            is_active=True,
        )

    def test_configuracion_muestra_componente_registro_y_enlace_restablecimiento(self):
        self.client.force_login(self.usuario)
        res = self.client.get(reverse('configuracion_usuario'))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'alpine.min.js')
        self.assertContains(res, 'Requisitos de contraseña (mínimo nivel Normal):')
        self.assertContains(res, 'Mínimo 8 caracteres')
        self.assertContains(res, f"{reverse('recuperar_clave')}?origen=configuracion")
        self.assertContains(res, '¿Olvidaste tu contraseña actual?')

    def test_cambio_clave_configuracion_valida_politica_y_requiere_otp_dentro_cuenta(self):
        import time

        self.client.force_login(self.usuario)
        mail.outbox.clear()

        # 1. Contraseña actual incorrecta -> renderiza con error inline y 0 correos
        r_bad_curr = self.client.post(reverse('configuracion_usuario'), {
            'accion': 'cambiar_clave',
            'current_password': 'ClaveEquivocada1!',
            'new_password': 'NuevaClave2026!',
            'confirm_password': 'NuevaClave2026!',
        })
        self.assertEqual(r_bad_curr.status_code, 200)
        self.assertIn('current_password', r_bad_curr.context['form_clave'].errors)
        self.assertEqual(len(mail.outbox), 0)

        # 2. Nueva contraseña de nivel bajo/Mala (solo minúsculas) -> rechazada
        r_weak = self.client.post(reverse('configuracion_usuario'), {
            'accion': 'cambiar_clave',
            'current_password': 'OldPassword123!',
            'new_password': 'solominusculas',
            'confirm_password': 'solominusculas',
        })
        self.assertEqual(r_weak.status_code, 200)
        self.assertIn('new_password', r_weak.context['form_clave'].errors)
        self.assertEqual(len(mail.outbox), 0)

        # 3. Nueva contraseña igual a la actual -> rechazada
        r_same = self.client.post(reverse('configuracion_usuario'), {
            'accion': 'cambiar_clave',
            'current_password': 'OldPassword123!',
            'new_password': 'OldPassword123!',
            'confirm_password': 'OldPassword123!',
        })
        self.assertEqual(r_same.status_code, 200)
        self.assertIn('new_password', r_same.context['form_clave'].errors)
        self.assertEqual(len(mail.outbox), 0)

        # 4. Envío válido -> genera OTP en correo, guarda solo hash y NO aplica cambio todavía
        r_ok = self.client.post(reverse('configuracion_usuario'), {
            'accion': 'cambiar_clave',
            'current_password': 'OldPassword123!',
            'new_password': 'NuevaClave2026!',
            'confirm_password': 'NuevaClave2026!',
        })
        self.assertRedirects(r_ok, reverse('verificar_otp_cambio_clave'))
        self.assertEqual(len(mail.outbox), 1)
        self.assertNotEqual(self.client.session.get('cambio_clave_hash'), 'NuevaClave2026!')

        # Aún conserva contraseña anterior hasta confirmar OTP
        self.usuario.refresh_from_db()
        self.assertTrue(self.usuario.check_password('OldPassword123!'))

        # GET vista OTP dentro de la cuenta
        r_otp_get = self.client.get(reverse('verificar_otp_cambio_clave'))
        self.assertEqual(r_otp_get.status_code, 200)
        self.assertContains(r_otp_get, 'c***@monagua.test')

        # Intento incorrecto no cambia contraseña
        r_otp_err = self.client.post(reverse('verificar_otp_cambio_clave'), {'otp': '000000'})
        self.assertEqual(r_otp_err.status_code, 200)
        self.assertTrue(r_otp_err.context['error_otp'])

        # Cooldown bloquea reenvío inmediato; tras 61s permite reenviar nuevo OTP
        otp_inicial = self.client.session.get('cambio_clave_otp')
        r_cool = self.client.get(reverse('reenviar_otp_cambio_clave'))
        self.assertRedirects(r_cool, reverse('verificar_otp_cambio_clave'))
        self.assertEqual(self.client.session.get('cambio_clave_otp'), otp_inicial)

        ses = self.client.session
        ses['cambio_clave_otp_time'] = time.time() - 61
        ses.save()
        r_reenvio = self.client.get(reverse('reenviar_otp_cambio_clave'))
        self.assertRedirects(r_reenvio, reverse('verificar_otp_cambio_clave'))
        self.assertEqual(len(mail.outbox), 2)

        # Confirmar con el OTP vigente aplica cambio y mantiene la sesión autenticada
        otp_vigente = self.client.session.get('cambio_clave_otp')
        r_confirm = self.client.post(reverse('verificar_otp_cambio_clave'), {'otp': otp_vigente})
        self.assertRedirects(r_confirm, reverse('configuracion_usuario'))
        self.assertNotIn('cambio_clave_otp', self.client.session)

        self.usuario.refresh_from_db()
        self.assertTrue(self.usuario.check_password('NuevaClave2026!'))
        self.assertFalse(self.usuario.check_password('OldPassword123!'))

        # La sesión dentro de la cuenta sigue activa (no redirige a login)
        r_still_in = self.client.get(reverse('configuracion_usuario'))
        self.assertEqual(r_still_in.status_code, 200)

    def test_cambio_clave_otp_limite_intentos_y_expiracion(self):
        import time

        self.client.force_login(self.usuario)
        mail.outbox.clear()

        self.client.post(reverse('configuracion_usuario'), {
            'accion': 'cambiar_clave',
            'current_password': 'OldPassword123!',
            'new_password': 'ClaveIntentos2026!',
            'confirm_password': 'ClaveIntentos2026!',
        })

        for _ in range(4):
            r_err = self.client.post(reverse('verificar_otp_cambio_clave'), {'otp': '000000'})
            self.assertEqual(r_err.status_code, 200)
        r_5 = self.client.post(reverse('verificar_otp_cambio_clave'), {'otp': '000000'})
        self.assertRedirects(r_5, reverse('configuracion_usuario'))
        self.assertNotIn('cambio_clave_otp', self.client.session)

        # Expiración > 600s
        from django.core.cache import cache
        cache.clear()
        self.client.post(reverse('configuracion_usuario'), {
            'accion': 'cambiar_clave',
            'current_password': 'OldPassword123!',
            'new_password': 'ClaveExpira2026!',
            'confirm_password': 'ClaveExpira2026!',
        })
        ses = self.client.session
        ses['cambio_clave_otp_time'] = time.time() - 605
        ses.save()
        r_exp = self.client.get(reverse('verificar_otp_cambio_clave'))
        self.assertRedirects(r_exp, reverse('configuracion_usuario'))
        self.assertNotIn('cambio_clave_otp', self.client.session)

        self.usuario.refresh_from_db()
        self.assertTrue(self.usuario.check_password('OldPassword123!'))

    def test_restablecer_clave_desde_configuracion_prellena_protege_cuenta_y_mantiene_sesion(self):
        self.client.force_login(self.usuario)
        mail.outbox.clear()

        # Acceder mediante el enlace de olvido dentro de /configuracion/
        r_get = self.client.get(f"{reverse('recuperar_clave')}?origen=configuracion")
        self.assertEqual(r_get.status_code, 200)
        self.assertContains(r_get, 'Volver a Configuración')
        self.assertNotContains(r_get, 'name="numero_documento"')
        self.assertEqual(r_get.context['form'].initial['email'], 'cfg_usuario@monagua.test')

        # No permite restablecer la cuenta de otro usuario desde su sesión
        r_otro = self.client.post(reverse('recuperar_clave'), {
            'email': 'cfg_otro@monagua.test',
        })
        self.assertEqual(r_otro.status_code, 200)
        self.assertEqual(len(mail.outbox), 0)

        # Con su propio correo envía 1 solo correo OTP
        r_env = self.client.post(reverse('recuperar_clave'), {
            'email': 'cfg_usuario@monagua.test',
        })
        self.assertRedirects(r_env, reverse('verificar_otp_clave'))
        self.assertEqual(len(mail.outbox), 1)
        otp = self.client.session.get('reset_otp')

        # Verifica OTP -> redirige directo al formulario sin enviar segundo correo
        r_otp = self.client.post(reverse('verificar_otp_clave'), {'otp': otp})
        self.assertEqual(r_otp.status_code, 302)
        self.assertEqual(len(mail.outbox), 1)

        # Establece nueva contraseña -> redirige a Configuración y mantiene sesión activa
        r_save = self.client.post(r_otp.url, {
            'new_password1': 'Restablecida2026!',
            'new_password2': 'Restablecida2026!',
        })
        self.assertRedirects(r_save, reverse('configuracion_usuario'))

        self.usuario.refresh_from_db()
        self.assertTrue(self.usuario.check_password('Restablecida2026!'))
        r_cfg = self.client.get(reverse('configuracion_usuario'))
        self.assertEqual(r_cfg.status_code, 200)

    def test_politica_password_acepta_nivel_medio_y_rechaza_nivel_malo(self):
        from App.forms.usuario.forms import CambiarClaveSeguraForm
        from autenticacion.forms import RestablecerClaveForm

        base_reg = {
            'first_name': 'Maria',
            'last_name': 'Lopez',
            'username': 'maria_medio',
            'email': 'maria_medio@monagua.test',
            'tipo_documento': 'CC',
            'numero_documento': '1077889900',
            'telefono': '3159998877',
            'pais': 'CO',
            'departamento': 15,
            'ciudad': 464,
        }

        # Nivel medio (8+ caracteres y 2 tipos: minúsculas + números, sin mayúscula ni símbolo) -> ACEPTADA
        f_reg_ok = RegistroForm(data={**base_reg, 'password': 'aventura2026', 'confirmar_password': 'aventura2026'})
        self.assertTrue(f_reg_ok.is_valid(), f_reg_ok.errors)

        f_cfg_ok = CambiarClaveSeguraForm(user=self.usuario, data={
            'current_password': 'OldPassword123!',
            'new_password': 'aventura2026',
            'confirm_password': 'aventura2026',
        })
        self.assertTrue(f_cfg_ok.is_valid(), f_cfg_ok.errors)

        f_rst_ok = RestablecerClaveForm(data={'new_password1': 'Aventura2026', 'new_password2': 'Aventura2026'})
        self.assertTrue(f_rst_ok.is_valid(), f_rst_ok.errors)

        # Nivel Mala (solo letras o solo números o < 8 caracteres) -> RECHAZADA
        for clave_mala in ('sololetras', '12345678', 'Ab1!'):
            f_reg_bad = RegistroForm(data={**base_reg, 'password': clave_mala, 'confirmar_password': clave_mala})
            self.assertFalse(f_reg_bad.is_valid())
            self.assertIn('password', f_reg_bad.errors)

            f_cfg_bad = CambiarClaveSeguraForm(user=self.usuario, data={
                'current_password': 'OldPassword123!',
                'new_password': clave_mala,
                'confirm_password': clave_mala,
            })
            self.assertFalse(f_cfg_bad.is_valid())
            self.assertIn('new_password', f_cfg_bad.errors)

            f_rst_bad = RestablecerClaveForm(data={'new_password1': clave_mala, 'new_password2': clave_mala})
            self.assertFalse(f_rst_bad.is_valid())
            self.assertIn('new_password1', f_rst_bad.errors)
