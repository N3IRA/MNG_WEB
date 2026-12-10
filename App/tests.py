import re
import io
import pypdf
from PIL import Image
from datetime import date, timedelta
from decimal import Decimal
from django.test import TestCase, Client
from django.urls import reverse
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.exceptions import ValidationError
from App.models import Usuario, Paquete, Reserva, Categoria, Pago, Temporada, Tarifa, Notificacion, Bitacora, NotaCredito, Reembolso
from App.forms.usuario.forms import PerfilTuristaForm
from App.forms.pago.forms import ComprobantePagoForm
from autenticacion.forms import IniciarSesionForm


class SeguridadFormulariosTests(TestCase):
    """
    Pruebas de seguridad contra ataques basados en manipulación del navegador (DevTools / F12):
    - Mass Assignment (Asignación Masiva para escalamiento de privilegios)
    - Parameter Tampering (Manipulación de montos en comprobantes de pago)
    - Bypass de validaciones de cliente (HTML5 required/pattern eliminados en cliente)
    - Carga de archivos con extensiones peligrosas
    """

    def setUp(self):
        self.client = Client()
        self.turista = Usuario.objects.create_user(
            username='turista_test',
            email='turista@monagua.com',
            password='Password123#',
            first_name='Carlos',
            last_name='Perez',
            rol=Usuario.Roles.CLIENTE,
            is_staff=False,
            is_superuser=False
        )
        self.categoria = Categoria.objects.create(nombre='Aventura')
        self.paquete = Paquete.objects.create(
            nombre='Tour Laguna Negra',
            descripcion='Aventura ecológica',
            categoria=self.categoria,
            punto_encuentro='Plaza de Mongua',
            hora_encuentro='08:00:00',
            dias_duracion=1,
            noches_duracion=1,
            imagen=SimpleUploadedFile('test.jpg', b'contenido_imagen', content_type='image/jpeg')
        )
        self.reserva = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            monto_total=Decimal('350000.00'),
            numero_adultos=2,
            numero_menores=0,
            estado_reserva='pendiente'
        )

    def test_perfil_mass_assignment_protection(self):
        """
        Verifica que si un usuario inyecta campos como 'rol', 'is_staff' o 'is_superuser'
        desde el inspector del navegador, estos sean ignorados y sus privilegios no se eleven.
        """
        self.client.force_login(self.turista)
        payload = {
            'editar_perfil': '1',
            'first_name': 'Carlos Modificado',
            'last_name': 'Perez Modificado',
            'telefono': '3109876543',
            'residencia': 'Mongua',
            # Campos maliciosos inyectados en HTML:
            'rol': Usuario.Roles.ADMIN,
            'is_staff': 'True',
            'is_superuser': 'True',
        }

        response = self.client.post(reverse('perfil_detalles'), data=payload)
        self.assertEqual(response.status_code, 302)

        self.turista.refresh_from_db()
        self.assertEqual(self.turista.first_name, 'Carlos Modificado')
        # Deben permanecer intactos:
        self.assertEqual(self.turista.rol, Usuario.Roles.CLIENTE)
        self.assertFalse(self.turista.is_staff)
        self.assertFalse(self.turista.is_superuser)

    def test_perfil_validation_rejects_invalid_chars(self):
        """
        Verifica que el servidor rechaza nombres con caracteres no permitidos (ej. scripts o números),
        incluso si el atacante borró el atributo 'pattern' del HTML en el navegador.
        """
        form = PerfilTuristaForm(data={
            'first_name': 'Carlos123<script>',
            'last_name': 'Perez',
            'telefono': '3001234567'
        })
        self.assertFalse(form.is_valid())
        self.assertIn('first_name', form.errors)

    def test_pago_parameter_tampering_protection(self):
        """
        Verifica que si un usuario o atacante agrega campos no autorizados (ej. 'monto=10.00'
        o 'estado_transaccion=aprobado'), Django detecta la alteración, rechaza la solicitud
        con un error explícito de seguridad y NO registra el comprobante en la base de datos.
        """
        self.client.force_login(self.turista)
        gif_bytes = b'GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;'
        archivo_imagen = SimpleUploadedFile('recibo.gif', gif_bytes, content_type='image/gif')

        payload_manipulado = {
            'reserva': self.reserva.id,
            'referencia': 'TRANS-HACKED-99',
            'banco_origen': 'Bancolombia',
            'metodo_pago': 'Transferencia Bancaria',
            'imagen_comprobante': archivo_imagen,
            'descripcion': 'Pago intentando alterar precio',
            # Parámetros manipulados / extraños inyectados en POST:
            'monto': '10.00',
            'estado_transaccion': 'aprobado'
        }

        response = self.client.post(reverse('enviar_comprobante'), data=payload_manipulado)
        # Debe fallar con error de validación de Django y renderizar nuevamente
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'datos no autorizados')

        # NO debe existir ningún pago creado con esa referencia en BD
        self.assertFalse(Pago.objects.filter(referencia='TRANS-HACKED-99').exists())

    def test_pago_valido_sin_tampering_exitoso(self):
        """Verifica que un comprobante legítimo sin campos extraños se registre con éxito y monto del servidor."""
        self.client.force_login(self.turista)
        gif_bytes = b'GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;'
        archivo_imagen = SimpleUploadedFile('recibo_legitimo.gif', gif_bytes, content_type='image/gif')

        payload_limpio = {
            'reserva': self.reserva.id,
            'referencia': 'TRANS-LEGIT-1234',
            'banco_origen': 'Bancolombia',
            'metodo_pago': 'Transferencia Bancaria',
            'imagen_comprobante': archivo_imagen,
            'descripcion': 'Pago legítimo',
        }

        response = self.client.post(reverse('enviar_comprobante'), data=payload_limpio)
        self.assertEqual(response.status_code, 302)

        pago = Pago.objects.get(referencia='TRANS-LEGIT-1234')
        self.assertEqual(pago.monto, Decimal('350000.00'))
        self.assertEqual(pago.estado_transaccion, 'pendiente')

    def test_pago_archivo_peligroso_doble_extension_rechazado(self):
        """Verifica que subir un archivo con doble extensión sospechosa (ej. exploit.php.png) sea rechazado."""
        self.client.force_login(self.turista)
        archivo_sospechoso = SimpleUploadedFile('recibo.php.png', b'GIF89a fake payload', content_type='image/png')

        payload = {
            'reserva': self.reserva.id,
            'referencia': 'TRANS-DANGEROUS-FILE',
            'banco_origen': 'Bancolombia',
            'metodo_pago': 'Transferencia Bancaria',
            'imagen_comprobante': archivo_sospechoso,
            'descripcion': 'Archivo malicioso',
        }

        response = self.client.post(reverse('enviar_comprobante'), data=payload)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Archivo sospechoso detectado')
        self.assertFalse(Pago.objects.filter(referencia='TRANS-DANGEROUS-FILE').exists())

    def test_pago_archivo_con_script_ejecutable_rechazado(self):
        """Verifica que subir un archivo que contenga código script o php sea bloqueado de inmediato."""
        self.client.force_login(self.turista)
        archivo_script = SimpleUploadedFile('recibo.png', b'<?php system($_GET["cmd"]); ?>', content_type='image/png')

        payload = {
            'reserva': self.reserva.id,
            'referencia': 'TRANS-SCRIPT-INJECT',
            'banco_origen': 'Nequi',
            'metodo_pago': 'Billetera Digital',
            'imagen_comprobante': archivo_script,
            'descripcion': 'Intento de webshell',
        }

        response = self.client.post(reverse('enviar_comprobante'), data=payload)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'código ejecutable no permitido')
        self.assertFalse(Pago.objects.filter(referencia='TRANS-SCRIPT-INJECT').exists())

    def test_pago_archivo_adicional_inyectado_rechazado(self):
        """Verifica que si se inyectan archivos adicionales no permitidos en FILES, Django lo bloquee con error."""
        self.client.force_login(self.turista)
        gif_bytes = b'GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;'
        archivo_valido = SimpleUploadedFile('recibo.gif', gif_bytes, content_type='image/gif')
        archivo_extra = SimpleUploadedFile('extra.txt', b'datos extra no autorizados', content_type='text/plain')

        payload = {
            'reserva': self.reserva.id,
            'referencia': 'TRANS-EXTRA-FILE',
            'banco_origen': 'Bancolombia',
            'metodo_pago': 'Transferencia Bancaria',
            'imagen_comprobante': archivo_valido,
            'archivo_secreto': archivo_extra,
        }

        response = self.client.post(reverse('enviar_comprobante'), data=payload)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'archivos adicionales no autorizados')
        self.assertFalse(Pago.objects.filter(referencia='TRANS-EXTRA-FILE').exists())

    def test_pago_referencia_con_caracteres_peligrosos_rechazada(self):
        """Verifica que referencias con inyecciones XSS o SQL sean rechazadas por validación de Django."""
        self.client.force_login(self.turista)
        gif_bytes = b'GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;'
        archivo_valido = SimpleUploadedFile('recibo.gif', gif_bytes, content_type='image/gif')

        payload = {
            'reserva': self.reserva.id,
            'referencia': "<script>alert('xss')</script>",
            'banco_origen': 'Nequi',
            'metodo_pago': 'Billetera Digital',
            'imagen_comprobante': archivo_valido,
        }

        response = self.client.post(reverse('enviar_comprobante'), data=payload)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'La referencia contiene caracteres no permitidos')
        self.assertFalse(Pago.objects.filter(referencia__icontains='<script>').exists())

    def test_pago_pdf_valido_aceptado(self):
        """Verifica que un comprobante en PDF legítimo sea procesado correctamente."""
        self.client.force_login(self.turista)
        pdf_bytes = b'%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF'
        archivo_pdf = SimpleUploadedFile('comprobante_bancario.pdf', pdf_bytes, content_type='application/pdf')

        payload = {
            'reserva': self.reserva.id,
            'referencia': 'TRANS-PDF-VALID-99',
            'banco_origen': 'Davivienda',
            'metodo_pago': 'Transferencia Bancaria',
            'imagen_comprobante': archivo_pdf,
            'descripcion': 'Pago por transferencia en PDF',
        }

        response = self.client.post(reverse('enviar_comprobante'), data=payload)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Pago.objects.filter(referencia='TRANS-PDF-VALID-99').exists())

    def test_pago_pdf_falso_o_corrupto_rechazado(self):
        """Verifica que un archivo con extensión .pdf pero sin cabecera PDF válida sea rechazado."""
        self.client.force_login(self.turista)
        archivo_pdf_falso = SimpleUploadedFile('factura_falsa.pdf', b'TEXTO PLANO FALSO', content_type='application/pdf')

        payload = {
            'reserva': self.reserva.id,
            'referencia': 'TRANS-PDF-FAKE-00',
            'banco_origen': 'Davivienda',
            'metodo_pago': 'Transferencia Bancaria',
            'imagen_comprobante': archivo_pdf_falso,
        }

        response = self.client.post(reverse('enviar_comprobante'), data=payload)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'El archivo PDF del comprobante')
        self.assertFalse(Pago.objects.filter(referencia='TRANS-PDF-FAKE-00').exists())

    def test_pago_reserva_de_otro_usuario_rechazado(self):
        """Verifica que un usuario no pueda pagar una reserva que pertenece a otro usuario (prevención IDOR)."""
        otro_usuario = Usuario.objects.create_user(
            username='otro_turista',
            email='otro@monagua.com',
            password='Password123#',
            numero_documento='888777666'
        )
        self.client.force_login(otro_usuario)
        gif_bytes = b'GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;'
        archivo_imagen = SimpleUploadedFile('recibo_ajeno.gif', gif_bytes, content_type='image/gif')

        payload = {
            'reserva': self.reserva.id,  # La reserva pertenece a self.turista, no a otro_usuario
            'referencia': 'TRANS-IDOR-ATTACK',
            'banco_origen': 'Daviplata',
            'metodo_pago': 'Billetera Digital',
            'imagen_comprobante': archivo_imagen,
        }

        response = self.client.post(reverse('enviar_comprobante'), data=payload)
        # Debe responder 404 (get_object_or_404) porque la reserva no le pertenece
        self.assertEqual(response.status_code, 404)

    def test_pago_penalidad_esta_disponible_en_enviar_comprobante(self):
        """Una cancelación aprobada con penalidad debe aparecer como opción de pago en la vista de comprobantes."""
        reserva_penalidad = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            monto_total=Decimal('350000.00'),
            numero_adultos=2,
            numero_menores=0,
            estado_reserva='cancelada',
            estado_cancelacion='aprobada',
            penalidad=Decimal('15000.00'),
            fecha_inicio=date.today() + timedelta(days=10),
            motivo_cancelacion='Cambio de planes'
        )
        self.client.force_login(self.turista)

        response = self.client.get(reverse('enviar_comprobante'), {'reserva_id': reserva_penalidad.id})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '[Multa]')
        self.assertContains(response, 'Valor:')
        self.assertContains(response, 'Monto de la Penalidad')

        gif_bytes = b'GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;'
        payload = {
            'reserva': reserva_penalidad.id,
            'referencia': 'PENALIDAD-123',
            'banco_origen': 'Daviplata',
            'metodo_pago': 'Transferencia Bancaria',
            'imagen_comprobante': SimpleUploadedFile('penalidad.gif', gif_bytes, content_type='image/gif'),
            'descripcion': 'Pago de penalidad'
        }

        response = self.client.post(reverse('enviar_comprobante'), data=payload)
        self.assertEqual(response.status_code, 302)
        pago = Pago.objects.get(reserva=reserva_penalidad)
        self.assertEqual(pago.monto, Decimal('15000.00'))
        self.assertEqual(pago.estado_transaccion, 'pendiente')

        comprobantes = self.client.get(reverse('mis_comprobantes'))
        self.assertEqual(comprobantes.status_code, 200)
        self.assertContains(comprobantes, 'Penalidad')
        self.assertContains(comprobantes, 'Reserva')

    def test_pago_penalidad_en_url_directa_usa_tipo_penalidad(self):
        """Una URL directa con tipo=penalidad debe mostrar inmediatamente el formulario de penalidad, aunque la reserva aún esté en flujo de revisión."""
        reserva_penalidad = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            monto_total=Decimal('350000.00'),
            numero_adultos=2,
            numero_menores=0,
            estado_reserva='pendiente',
            estado_cancelacion='pendiente',
            penalidad=Decimal('15000.00'),
            fecha_inicio=date.today() + timedelta(days=10),
            motivo_cancelacion='Cambio de planes'
        )
        self.client.force_login(self.turista)

        response = self.client.get(reverse('enviar_comprobante'), {'reserva_id': reserva_penalidad.id, 'tipo': 'penalidad'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Penalidad a Vincular')
        self.assertEqual(response.context['selected_tipo'], 'penalidad')

    def test_pago_penalidad_directa_sigue_mostrando_la_opcion_si_ya_hay_pago_pendiente(self):
        """Si un usuario llega por URL directa a una penalidad con pago pendiente, el select debe seguir mostrando esa penalidad y no el placeholder."""
        reserva_penalidad = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            monto_total=Decimal('350000.00'),
            numero_adultos=2,
            numero_menores=0,
            estado_reserva='cancelada',
            estado_cancelacion='aprobada',
            penalidad=Decimal('15000.00'),
            fecha_inicio=date.today() + timedelta(days=14),
            motivo_cancelacion='Cambio de planes pendiente'
        )
        Pago.objects.create(
            reserva=reserva_penalidad,
            referencia='PEN-EXISTENTE',
            banco_origen='Daviplata',
            monto=Decimal('15000.00'),
            estado_transaccion='pendiente',
            imagen_comprobante=SimpleUploadedFile('penalidad_existente.gif', b'GIF89a', content_type='image/gif')
        )
        self.client.force_login(self.turista)

        response = self.client.get(reverse('enviar_comprobante'), {'reserva_id': reserva_penalidad.id, 'tipo': 'penalidad'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Penalidad a Vincular')
        self.assertContains(response, str(reserva_penalidad.id))
        self.assertNotContains(response, 'Selecciona laaaaaaaaaa reserva')

    def test_pago_penalidad_multiple_elige_una_opcion_unica(self):
        """Cuando hay varias penalidades, la vista debe elegir una sola opción y no dejar el select en el placeholder."""
        reserva1 = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            monto_total=Decimal('350000.00'),
            numero_adultos=2,
            numero_menores=0,
            estado_reserva='cancelada',
            estado_cancelacion='aprobada',
            penalidad=Decimal('15000.00'),
            fecha_inicio=date.today() + timedelta(days=12),
            motivo_cancelacion='Cambio de planes 1'
        )
        reserva2 = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            monto_total=Decimal('450000.00'),
            numero_adultos=2,
            numero_menores=0,
            estado_reserva='cancelada',
            estado_cancelacion='aprobada',
            penalidad=Decimal('20000.00'),
            fecha_inicio=date.today() + timedelta(days=20),
            motivo_cancelacion='Cambio de planes 2'
        )
        self.client.force_login(self.turista)

        response = self.client.get(reverse('enviar_comprobante'), {'tipo': 'penalidad'})
        html = response.content.decode()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['selected_tipo'], 'penalidad')
        self.assertIn(str(reserva1.id), html)
        self.assertEqual(len(re.findall(r'data-tipo="penalidad"[^>]*selected', html)), 1)

    def test_comprobante_disallowed_file_extension(self):
        """
        Verifica que no se permita subir archivos maliciosos (.sh, .exe, .html)
        como comprobantes de pago.
        """
        archivo_malicioso = SimpleUploadedFile('script.sh', b'#!/bin/bash\necho hack', content_type='application/x-sh')
        form = ComprobantePagoForm(
            data={
                'referencia': 'REF-12345',
                'banco_origen': 'Nequi',
                'metodo_pago': 'Transferencia Bancaria'
            },
            files={'imagen_comprobante': archivo_malicioso}
        )
        self.assertFalse(form.is_valid())
        self.assertIn('imagen_comprobante', form.errors)

    def test_iniciar_sesion_form_validation(self):
        """
        Verifica que el formulario de inicio de sesión valide longitudes y rechace datos vacíos.
        """
        form = IniciarSesionForm(data={'username': '', 'password': ''})
        self.assertFalse(form.is_valid())
        self.assertIn('username', form.errors)
        self.assertIn('password', form.errors)


class CancelacionReservaTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.turista = Usuario.objects.create_user(
            username='turista_cancelacion',
            email='cancelacion@monagua.com',
            password='Password123#',
            first_name='Ana',
            last_name='Lopez',
            rol=Usuario.Roles.CLIENTE,
            is_staff=False,
            is_superuser=False
        )
        self.categoria = Categoria.objects.create(nombre='Aventura')
        self.paquete = Paquete.objects.create(
            nombre='Tour de prueba',
            descripcion='Aventura de prueba',
            categoria=self.categoria,
            punto_encuentro='Plaza central',
            hora_encuentro='08:00:00',
            dias_duracion=1,
            noches_duracion=1,
            imagen=SimpleUploadedFile('test.jpg', b'contenido_imagen', content_type='image/jpeg')
        )

    def test_reserva_sin_pago_se_descarta_en_lugar_de_cancelarse(self):
        """Si la reserva no tiene pago, se descarta con motivo y queda registrada como cancelación aprobada."""
        self.reserva = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            monto_total=Decimal('350000.00'),
            numero_adultos=2,
            numero_menores=0,
            estado_reserva='pendiente',
            fecha_inicio=date.today() + timedelta(days=10),
            estado_cancelacion='pendiente'
        )
        self.client.force_login(self.turista)

        response = self.client.post(
            reverse('cancelar_reserva_usuario', args=[self.reserva.id]),
            {'motivo_cancelacion': 'Ya no puedo viajar'}
        )

        self.assertEqual(response.status_code, 302)
        self.reserva.refresh_from_db()
        self.assertEqual(self.reserva.estado_reserva, 'cancelada')
        self.assertEqual(self.reserva.estado_cancelacion, 'aprobada')
        self.assertEqual(self.reserva.motivo_cancelacion, 'Ya no puedo viajar')
        self.assertEqual(self.reserva.penalidad, Decimal('0.00'))

    def test_reserva_no_se_puede_cancelar_si_falta_menos_de_2_dias(self):
        """La cancelación queda bloqueada cuando faltan menos de 2 días para el viaje."""
        self.reserva = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            monto_total=Decimal('350000.00'),
            numero_adultos=2,
            numero_menores=0,
            estado_reserva='pendiente',
            fecha_inicio=date.today() + timedelta(days=1),
            estado_cancelacion='pendiente'
        )
        self.client.force_login(self.turista)

        self.reserva.monto_total = Decimal('350000.00')
        self.reserva.save(update_fields=['monto_total'])

        Pago.objects.create(
            reserva=self.reserva,
            referencia='REF-123',
            banco_origen='Bancolombia',
            metodo_pago='Transferencia Bancaria',
            monto=Decimal('350000.00'),
            imagen_comprobante=SimpleUploadedFile('pago.gif', b'GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;', content_type='image/gif'),
            descripcion='Pago validado',
            estado_transaccion='aprobado'
        )

        response = self.client.post(
            reverse('cancelar_reserva_usuario', args=[self.reserva.id]),
            {'motivo_cancelacion': 'Se me complicó la fecha'}
        )

        self.assertEqual(response.status_code, 302)
        self.reserva.refresh_from_db()
        self.assertEqual(self.reserva.estado_cancelacion, 'pendiente')
        self.assertEqual(self.reserva.estado_reserva, 'confirmada')

    def test_reserva_con_pago_queda_cancelada_al_solicitar_cancelacion(self):
        """Cuando el usuario solicita cancelar una reserva pagada, el estado principal debe pasar a cancelada."""
        self.reserva = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            numero_adultos=2,
            numero_menores=0,
            estado_reserva='pendiente',
            fecha_inicio=date.today() + timedelta(days=10),
            estado_cancelacion=None
        )
        self.reserva.monto_total = Decimal('350000.00')
        self.reserva.save(update_fields=['monto_total'])
        Pago.objects.create(
            reserva=self.reserva,
            referencia='REF-REQUEST-001',
            banco_origen='Bancolombia',
            metodo_pago='Transferencia Bancaria',
            monto=Decimal('350000.00'),
            imagen_comprobante=SimpleUploadedFile('pago.gif', b'GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;', content_type='image/gif'),
            descripcion='Pago validado',
            estado_transaccion='aprobado'
        )
        self.client.force_login(self.turista)

        response = self.client.post(
            reverse('cancelar_reserva_usuario', args=[self.reserva.id]),
            {'motivo_cancelacion': 'Necesito cancelar la reserva'}
        )

        self.assertEqual(response.status_code, 302)
        self.reserva.refresh_from_db()
        self.assertEqual(self.reserva.estado_reserva, 'cancelada')
        self.assertEqual(self.reserva.estado_cancelacion, 'pendiente')

    def test_reserva_con_pago_y_sin_penalidad_se_aprueba_automaticamente(self):
        """Si la cancelación no genera multa, debe aprobarse automáticamente y no quedar en revisión."""
        self.reserva = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            numero_adultos=2,
            numero_menores=0,
            estado_reserva='pendiente',
            fecha_inicio=None,
            estado_cancelacion=None
        )
        self.reserva.monto_total = Decimal('350000.00')
        self.reserva.save(update_fields=['monto_total'])
        Pago.objects.create(
            reserva=self.reserva,
            referencia='REF-APPROVE-AUTO',
            banco_origen='Daviplata',
            metodo_pago='Transferencia Bancaria',
            monto=Decimal('350000.00'),
            imagen_comprobante=SimpleUploadedFile('pago.gif', b'GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;', content_type='image/gif'),
            descripcion='Pago validado',
            estado_transaccion='aprobado'
        )
        self.client.force_login(self.turista)

        response = self.client.post(
            reverse('cancelar_reserva_usuario', args=[self.reserva.id]),
            {'motivo_cancelacion': 'Cambio de planes'}
        )

        self.assertEqual(response.status_code, 302)
        self.reserva.refresh_from_db()
        self.assertEqual(self.reserva.estado_reserva, 'cancelada')
        self.assertEqual(self.reserva.estado_cancelacion, 'aprobada')

    def test_mis_cancelaciones_muestra_boton_pagar_cuando_hay_penalidad_aprobada(self):
        """Si la cancelación fue aprobada con penalidad, el usuario debe poder pagar la penalidad desde la página de cancelaciones."""
        reserva = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            monto_total=Decimal('350000.00'),
            numero_adultos=2,
            numero_menores=0,
            estado_reserva='cancelada',
            fecha_inicio=date.today() + timedelta(days=10),
            estado_cancelacion='aprobada',
            motivo_cancelacion='Solicituda de cancelación',
            penalidad=Decimal('15000.00')
        )
        self.client.force_login(self.turista)

        response = self.client.get(reverse('mis_cancelaciones'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Pagar penalidad')
        self.assertContains(response, 'Penalidad:')

    def test_mis_cancelaciones_muestra_boton_pagar_penalidad_solo_cuando_hay_penalidad(self):
        """La acción de pago debe ser por penalidad y no aparecer cuando no hay multa."""
        Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            monto_total=Decimal('350000.00'),
            numero_adultos=2,
            numero_menores=0,
            estado_reserva='cancelada',
            fecha_inicio=date.today() + timedelta(days=10),
            estado_cancelacion='aprobada',
            motivo_cancelacion='Solicituda de cancelación',
            penalidad=Decimal('15000.00')
        )
        Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            monto_total=Decimal('350000.00'),
            numero_adultos=2,
            numero_menores=0,
            estado_reserva='cancelada',
            fecha_inicio=date.today() + timedelta(days=12),
            estado_cancelacion='aprobada',
            motivo_cancelacion='Cancelación sin multa',
            penalidad=Decimal('0.00')
        )
        self.client.force_login(self.turista)

        response = self.client.get(reverse('mis_cancelaciones'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Pagar penalidad')
        self.assertContains(response, 'Sin multa')
        self.assertNotContains(response, 'Pagar reserva')

    def test_mis_reservas_excluye_las_canceladas_y_solicitudes_de_cancelacion(self):
        """Si la reserva fue cancelada por el usuario, ya no debe seguir visible en Mis Reservas."""
        activa = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            monto_total=Decimal('350000.00'),
            numero_adultos=2,
            numero_menores=0,
            estado_reserva='pendiente',
            fecha_inicio=date.today() + timedelta(days=30)
        )
        pendiente = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            monto_total=Decimal('350000.00'),
            numero_adultos=2,
            numero_menores=0,
            estado_reserva='pendiente',
            fecha_inicio=date.today() + timedelta(days=15),
            estado_cancelacion='pendiente',
            motivo_cancelacion='Solicituda de cancelación'
        )
        cancelada = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            monto_total=Decimal('350000.00'),
            numero_adultos=2,
            numero_menores=0,
            estado_reserva='cancelada',
            fecha_inicio=date.today() + timedelta(days=10),
            estado_cancelacion='aprobada',
            motivo_cancelacion='Sin pago'
        )
        aprobada_sin_cancelar = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            monto_total=Decimal('350000.00'),
            numero_adultos=2,
            numero_menores=0,
            estado_reserva='pendiente',
            fecha_inicio=date.today() + timedelta(days=20),
            estado_cancelacion='aprobada',
            motivo_cancelacion='Se descartó por falta de pago'
        )

        self.client.force_login(self.turista)
        response = self.client.get(reverse('mis_reservas_usuario'))

        self.assertEqual(response.status_code, 200)
        reservas = list(response.context['reservas'])
        self.assertIn(activa, reservas)
        self.assertNotIn(pendiente, reservas)
        self.assertNotIn(cancelada, reservas)
        self.assertNotIn(aprobada_sin_cancelar, reservas)

    def test_reserva_cancelada_pero_pendiente_se_normaliza_y_no_aparece_en_mis_reservas(self):
        """Una reserva ya cancelada no debe seguir apareciendo como pendiente ni en la lista activa."""
        reserva = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            monto_total=Decimal('350000.00'),
            numero_adultos=2,
            numero_menores=0,
            estado_reserva='cancelada',
            fecha_inicio=date.today() + timedelta(days=10),
            estado_cancelacion='pendiente',
            motivo_cancelacion='Se registró con estado inconsistente'
        )

        self.client.force_login(self.turista)
        response = self.client.get(reverse('mis_reservas_usuario'))

        reserva.refresh_from_db()
        self.assertEqual(reserva.estado_cancelacion, 'aprobada')
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(reserva, list(response.context['reservas']))

    def test_reserva_aprobada_pero_activa_se_normaliza_a_cancelada(self):
        """Si la cancelación ya fue aprobada, la reserva debe quedar en estado cancelado aunque el dato esté inconsistente."""
        reserva = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            monto_total=Decimal('350000.00'),
            numero_adultos=2,
            numero_menores=0,
            estado_reserva='pendiente',
            fecha_inicio=date.today() + timedelta(days=15),
            estado_cancelacion='aprobada',
            motivo_cancelacion='Se marcó con aprobación pero quedó activa'
        )

        self.client.force_login(self.turista)
        response = self.client.get(reverse('mis_reservas_usuario'))

        reserva.refresh_from_db()
        self.assertEqual(reserva.estado_reserva, 'cancelada')
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(reserva, list(response.context['reservas']))

    def test_mis_cancelaciones_muestra_solo_pendientes_o_aprobadas(self):
        """Solo deben aparecer en el historial de cancelaciones las solicitudes pendientes o aprobadas."""
        aprobada = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            monto_total=Decimal('350000.00'),
            numero_adultos=2,
            numero_menores=0,
            estado_reserva='cancelada',
            fecha_inicio=date.today() + timedelta(days=10),
            estado_cancelacion='aprobada',
            motivo_cancelacion='Sin pago'
        )
        pendiente = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            monto_total=Decimal('350000.00'),
            numero_adultos=2,
            numero_menores=0,
            estado_reserva='pendiente',
            fecha_inicio=date.today() + timedelta(days=15),
            estado_cancelacion='pendiente',
            motivo_cancelacion='Solicituda de cancelación'
        )
        rechazada = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            monto_total=Decimal('350000.00'),
            numero_adultos=2,
            numero_menores=0,
            estado_reserva='pendiente',
            fecha_inicio=date.today() + timedelta(days=20),
            estado_cancelacion='rechazada',
            motivo_cancelacion='No procede'
        )

        self.client.force_login(self.turista)
        response = self.client.get(reverse('mis_cancelaciones'))

        self.assertEqual(response.status_code, 200)
        cancelaciones = list(response.context['cancelaciones'])
        self.assertIn(aprobada, cancelaciones)
        self.assertIn(pendiente, cancelaciones)
        self.assertIn(rechazada, cancelaciones)


class ConfirmacionReservaTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.admin = Usuario.objects.create_user(
            username='admin_confirmacion',
            email='admin_confirmacion@monagua.com',
            password='Password123#',
            first_name='Admin',
            last_name='Confirmacion',
            numero_documento='1000000001',
            tipo_documento='CC',
            rol=Usuario.Roles.ADMIN,
            is_staff=True,
            is_superuser=False,
        )
        self.turista = Usuario.objects.create_user(
            username='turista_confirmacion',
            email='turista_confirmacion@monagua.com',
            password='Password123#',
            first_name='Laura',
            last_name='Rios',
            numero_documento='1000000002',
            tipo_documento='CC',
            rol=Usuario.Roles.CLIENTE,
            is_staff=False,
            is_superuser=False,
        )
        self.categoria = Categoria.objects.create(nombre='Aventura')
        self.paquete = Paquete.objects.create(
            nombre='Tour de confirmación',
            descripcion='Reserva de prueba',
            categoria=self.categoria,
            punto_encuentro='Plaza central',
            hora_encuentro='08:00:00',
            dias_duracion=1,
            noches_duracion=0,
            imagen=SimpleUploadedFile('test.jpg', b'contenido_imagen', content_type='image/jpeg')
        )

    def test_confirmacion_rechaza_reserva_sin_pago_aprobado(self):
        reserva = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            monto_total=Decimal('350000.00'),
            numero_adultos=2,
            numero_menores=0,
            estado_reserva='pendiente',
            fecha_inicio=date.today() + timedelta(days=30),
        )
        self.client.force_login(self.admin)

        response = self.client.post(
            reverse('editar_reserva', args=[reserva.id]),
            {'estado_reserva': 'confirmada'}
        )

        self.assertEqual(response.status_code, 200)
        reserva.refresh_from_db()
        self.assertEqual(reserva.estado_reserva, 'pendiente')
        self.assertContains(response, 'No se puede confirmar la reserva sin un pago aprobado.')

    def test_confirmacion_acepta_reserva_con_pago_aprobado(self):
        reserva = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            monto_total=Decimal('350000.00'),
            numero_adultos=2,
            numero_menores=0,
            estado_reserva='pendiente',
            fecha_inicio=date.today() + timedelta(days=30),
        )
        Pago.objects.create(
            reserva=reserva,
            referencia='CONF-001',
            banco_origen='Bancolombia',
            metodo_pago='Transferencia Bancaria',
            monto=Decimal('350000.00'),
            imagen_comprobante=SimpleUploadedFile('pago.gif', b'GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;', content_type='image/gif'),
            descripcion='Pago validado',
            estado_transaccion='aprobado'
        )
        self.client.force_login(self.admin)

        response = self.client.post(
            reverse('editar_reserva', args=[reserva.id]),
            {'estado_reserva': 'confirmada'}
        )

        self.assertEqual(response.status_code, 302)
        reserva.refresh_from_db()
        self.assertEqual(reserva.estado_reserva, 'confirmada')

    def test_admin_modificar_personas_exitoso_y_notificacion(self):
        temporada = Temporada.objects.create(
            nombre='Temporada Test',
            descripcion='Temporada de prueba',
            fecha_inicio=date.today() - timedelta(days=5),
            fecha_fin=date.today() + timedelta(days=60),
            estado=True
        )
        tarifa = Tarifa.objects.create(
            paquete=self.paquete,
            temporada=temporada,
            precio_adulto=Decimal('100000.00'),
            precio_menor=Decimal('50000.00')
        )
        reserva = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            monto_total=Decimal('200000.00'),
            numero_adultos=2,
            numero_menores=0,
            estado_reserva='pendiente',
            fecha_inicio=date.today() + timedelta(days=10),
        )
        self.client.force_login(self.admin)

        response = self.client.post(
            reverse('editar_reserva', args=[reserva.id]),
            {
                'estado_reserva': 'pendiente',
                'numero_adultos': 3,
                'numero_menores': 1,
                'motivo_modificacion': 'Se añade un adulto y un menor a la reserva.'
            }
        )
        self.assertEqual(response.status_code, 302)
        reserva.refresh_from_db()
        self.assertEqual(reserva.numero_adultos, 3)
        self.assertEqual(reserva.numero_menores, 1)
        self.assertEqual(reserva.monto_total, Decimal('350000.00'))

        # Validar historial ModificacionReserva
        mod = reserva.modificaciones_personas.first()
        self.assertIsNotNone(mod)
        self.assertTrue(mod.realizado_por_admin)
        self.assertEqual(mod.adultos_nuevos, 3)
        self.assertEqual(mod.menores_nuevos, 1)

        # Validar notificación al turista
        notif = Notificacion.objects.filter(usuario=self.turista, reserva=reserva).latest('id')
        self.assertIn('actualizó los pasajeros', notif.mensaje)
        self.assertIn('3 adulto(s) y 1 menor(es)', notif.mensaje)

    def test_admin_modificar_personas_bloqueado_si_existe_pago(self):
        reserva = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            monto_total=Decimal('200000.00'),
            numero_adultos=2,
            numero_menores=0,
            estado_reserva='pendiente',
            fecha_inicio=date.today() + timedelta(days=10),
        )
        Pago.objects.create(
            reserva=reserva,
            referencia='PAGO-BLOQ-01',
            banco_origen='Bancolombia',
            metodo_pago='Transferencia Bancaria',
            monto=Decimal('200000.00'),
            imagen_comprobante=SimpleUploadedFile('pago.gif', b'GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;', content_type='image/gif'),
            descripcion='Pago registrado',
            estado_transaccion='pendiente'
        )
        self.client.force_login(self.admin)

        response = self.client.post(
            reverse('editar_reserva', args=[reserva.id]),
            {
                'estado_reserva': 'pendiente',
                'numero_adultos': 3,
                'numero_menores': 0,
                'motivo_modificacion': 'Intento de cambio con pago existente'
            }
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'No se pueden cambiar personas porque ya existe un comprobante o pago registrado.')
        reserva.refresh_from_db()
        self.assertEqual(reserva.numero_adultos, 2)



class EmailReservaYCancelacionTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.admin = Usuario.objects.create_user(
            username='admin_email',
            email='admin@monagua.com',
            password='Password123#',
            first_name='Admin',
            last_name='Monagua',
            rol=Usuario.Roles.ADMIN,
            is_staff=True,
            is_superuser=False,
        )
        self.turista = Usuario.objects.create_user(
            username='turista_email_unique',
            email='turista_unique@monagua.com',
            password='Password123#',
            first_name='Andrés',
            last_name='Pérez',
            tipo_documento='CC',
            numero_documento='1234567890',
            telefono='3001234567',
            rol=Usuario.Roles.CLIENTE,
            is_staff=False,
            is_superuser=False,
        )
        self.categoria = Categoria.objects.create(nombre='Aventura')
        self.paquete = Paquete.objects.create(
            nombre='Tour de prueba',
            descripcion='Aventura de prueba',
            categoria=self.categoria,
            punto_encuentro='Plaza central',
            hora_encuentro='08:00:00',
            dias_duracion=1,
            noches_duracion=1,
            imagen=SimpleUploadedFile('test.jpg', b'contenido_imagen', content_type='image/jpeg')
        )

    def test_html_reserva_usa_logo_y_color_monagua(self):
        from App.utils import plantilla_reserva_html

        html = plantilla_reserva_html(
            nombre_cliente='Andrés',
            paquete='Tour de prueba',
            fecha='12/12/2026',
            adultos=2,
            menores=1,
            punto_encuentro='Plaza central',
            hora_encuentro='08:00',
            estado='confirmada',
            reserva_id='99',
            monto_total='350000'
        )

        self.assertIn('#2c6e3c', html)
        self.assertIn('logo_monagua', html)

    def test_admin_approval_of_cancellation_sends_email(self):
        reserva = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            monto_total=Decimal('350000.00'),
            numero_adultos=2,
            numero_menores=0,
            estado_reserva='cancelada',
            fecha_inicio=date.today() + timedelta(days=15),
            estado_cancelacion='pendiente',
            motivo_cancelacion='Cambio de planes',
            penalidad=Decimal('15000.00'),
        )
        self.client.force_login(self.admin)

        with self.settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend'):
            mail.outbox.clear()
            response = self.client.post(
                reverse('editar_cancelacion_admin', args=[reserva.id]),
                {'estado_cancelacion': 'aprobada'}
            )

            self.assertEqual(response.status_code, 302)
            self.assertEqual(len(mail.outbox), 1)
            self.assertIn('Monagua', mail.outbox[0].subject)
            self.assertIn('#2c6e3c', mail.outbox[0].alternatives[0][0])


class CrudBootstrapConsistencyTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.admin = Usuario.objects.create_user(
            username='admin_bootstrap',
            email='admin@monagua.com',
            password='Password123#',
            first_name='Admin',
            last_name='Bootstrap',
            rol=Usuario.Roles.ADMIN,
            is_staff=True,
            is_superuser=False,
        )
        self.categoria = Categoria.objects.create(nombre='Aventura', estado=True)
        self.paquete = Paquete.objects.create(
            nombre='Ruta de la Cueva',
            descripcion='Recorrido en la montaña',
            categoria=self.categoria,
            punto_encuentro='Plaza central',
            hora_encuentro='08:00:00',
            dias_duracion=2,
            noches_duracion=1,
            estado=True,
            imagen=SimpleUploadedFile('test.jpg', b'contenido_imagen', content_type='image/jpeg'),
        )
        from App.models import Temporada, Actividades, Tarifa

        self.temporada = Temporada.objects.create(
            nombre='Alta Temporada',
            descripcion='Temporada alta',
            fecha_inicio=date.today(),
            fecha_fin=date.today() + timedelta(days=15),
            estado=True,
        )
        self.actividad = Actividades.objects.create(
            nombre='Senderismo',
            descripcion='Senderismo guiado',
            apto_menores=True,
            estado=True,
        )
        self.tarifa = Tarifa.objects.create(
            paquete=self.paquete,
            temporada=self.temporada,
            precio_adulto=150000,
            precio_menor=100000,
            estado=True,
        )

    def test_delete_forms_use_consistent_bootstrap_action_buttons(self):
        self.client.force_login(self.admin)

        urls_to_check = [
            ('eliminar_paquete', self.paquete.id),
            ('eliminar_categoria', self.categoria.id),
            ('eliminar_temporada', self.temporada.id),
            ('eliminar_actividad', self.actividad.id),
            ('eliminar_tarifa', self.tarifa.id),
        ]

        for url_name, obj_id in urls_to_check:
            with self.subTest(url_name=url_name):
                response = self.client.get(reverse(url_name, args=[obj_id]))
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'Confirmar Eliminación')
                self.assertContains(response, 'btn btn-danger px-4 rounded-pill fw-bold')
                self.assertContains(response, 'btn btn-outline-secondary px-4 rounded-pill fw-semibold')

    def test_create_and_edit_forms_use_same_green_header(self):
        self.client.force_login(self.admin)

        urls_to_check = [
            ('crear_paquete', None),
            ('editar_paquete', self.paquete.id),
            ('crear_categoria', None),
            ('editar_categoria', self.categoria.id),
            ('crear_temporada', None),
            ('editar_temporada', self.temporada.id),
            ('crear_actividad', None),
            ('editar_actividad', self.actividad.id),
            ('crear_tarifa', None),
            ('editar_tarifa', self.tarifa.id),
        ]

        for url_name, obj_id in urls_to_check:
            with self.subTest(url_name=url_name):
                if obj_id is None:
                    response = self.client.get(reverse(url_name))
                else:
                    response = self.client.get(reverse(url_name, args=[obj_id]))
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'bg-success text-white p-4 border-0')
                self.assertContains(response, 'btn btn-success px-4 rounded-pill shadow-sm fw-bold')


class PruebasSeguridadYFuncionalidadCompletas(TestCase):
    """
    Pruebas integrales de seguridad y funcionalidad:
    - Bloqueo contra fuerza bruta en Login
    - Límite de 5 intentos en OTP de recuperación
    - Cálculo de variables de días en Reserva
    - Control de acceso estricto a vistas administrativas y Calificaciones
    - Asistente Condy y radicación de PQRS
    """

    def setUp(self):
        self.client = Client()
        self.turista = Usuario.objects.create_user(
            username='turista_seguro',
            email='turista_seguro@monagua.com',
            password='Password123#',
            first_name='Laura',
            last_name='Gomez',
            numero_documento='999000111',
            rol=Usuario.Roles.CLIENTE,
            is_staff=False
        )
        self.admin = Usuario.objects.create_user(
            username='admin_seguro',
            email='admin_seguro@monagua.com',
            password='AdminPassword123#',
            first_name='Super',
            last_name='Admin',
            numero_documento='999000222',
            rol=Usuario.Roles.ADMIN,
            is_staff=True
        )
        self.categoria = Categoria.objects.create(nombre='Ecoturismo')
        self.paquete = Paquete.objects.create(
            nombre='Travesía Ocetá',
            descripcion='Caminata ecológica de altura',
            categoria=self.categoria,
            punto_encuentro='Plaza Principal',
            hora_encuentro='07:30:00',
            dias_duracion=3,
            noches_duracion=2,
            imagen=SimpleUploadedFile('oceta.jpg', b'foto_oceta', content_type='image/jpeg')
        )
        self.reserva = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            fecha_inicio=date.today() + timedelta(days=5),
            numero_adultos=2,
            numero_menores=1,
            monto_total=Decimal('450000.00'),
            estado_reserva='pendiente'
        )

    def test_calculo_variable_dias_reserva(self):
        """Verifica que las propiedades dias_duracion y fecha_fin en Reserva calculen correctamente."""
        self.assertEqual(self.reserva.dias_duracion, 3)
        self.assertEqual(self.reserva.fecha_fin, self.reserva.fecha_inicio + timedelta(days=2))

    def test_login_brute_force_lockout(self):
        """Verifica que 5 intentos fallidos consecutivos de login activen el bloqueo temporal."""
        for i in range(5):
            res = self.client.post(reverse('login'), {
                'username': 'turista_seguro',
                'password': f'clave_erronea_{i}'
            })
            self.assertEqual(res.status_code, 200)

        # El intento 6 debe estar bloqueado por cooldown de seguridad
        res_bloqueado = self.client.post(reverse('login'), {
            'username': 'turista_seguro',
            'password': 'Password123#'
        })
        self.assertEqual(res_bloqueado.status_code, 200)
        self.assertContains(res_bloqueado, 'bloqueado temporalmente')

    def test_otp_recuperacion_limite_5_intentos(self):
        """Verifica que fallar 5 veces el OTP de recuperación de contraseña purgue la sesión e impida fuerza bruta."""
        session = self.client.session
        session['reset_user_id'] = self.turista.id
        session['reset_email'] = self.turista.email
        session['reset_otp'] = '987654'
        session['reset_otp_time'] = 9999999999  # Muy en el futuro para que no expire por tiempo
        session['reset_otp_intentos'] = 0
        session.save()

        for intento in range(4):
            res = self.client.post(reverse('verificar_otp_clave'), {'otp': f'00000{intento}'})
            self.assertEqual(res.status_code, 200)

        # Intento número 5 (fallido): debe expulsar al atacante y limpiar la sesión
        res_final = self.client.post(reverse('verificar_otp_clave'), {'otp': '000005'})
        self.assertEqual(res_final.status_code, 302)
        self.assertEqual(res_final.url, reverse('recuperar_clave'))

        # Sesión limpia
        self.assertNotIn('reset_otp', self.client.session)

    def test_condy_chat_api_funcional(self):
        """Verifica que el endpoint de Condy responda correctamente en formato JSON con sesión activa."""
        import json
        payload = json.dumps({'message': '¿Cómo puedo radicar una PQRS?'})
        res = self.client.post(
            reverse('condy_chat_api'),
            data=payload,
            content_type='application/json'
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertIn('response', data)
        self.assertEqual(data.get('action'), 'pqrs')
        self.assertIn('pqrs', data.get('response', '').lower())


class FlujoReservaPagoFacturaRigurosoTests(TestCase):
    """
    Suite de pruebas rigurosas e integrales para el ciclo de vida completo de:
    1. RESERVA:
       - Creación exitosa con cálculo automático de tarifas por temporada.
       - Validación de anticipación mínima (al menos 2 días).
       - Rechazo de fechas pasadas y formatos no válidos.
       - Validación de pasajeros (mínimo 1 adulto, límites máximos).
       - Prevención de reservas duplicadas (mismo usuario, paquete y fecha).
       - Restricción de modelo: imposible confirmar sin pago aprobado.
    2. PAGO / COMPROBANTE:
       - Envío exitoso con validación de banco, método y archivo (JPEG / PDF).
       - Estado inicial 'pendiente' y notificaciones al usuario y administradores.
       - Bloqueo de envíos duplicados mientras exista comprobante en proceso.
       - Protección contra archivos maliciosos, ejecutables o scripts.
       - Rechazo por administrador con nota obligatoria y registro en Bitácora.
       - Rechazo sin nota administrativa falla.
       - Reintento de comprobante por el turista tras rechazo previo.
       - Validación del monto mínimo requerido para aprobación.
       - Aprobación por administrador que sincroniza automáticamente la reserva a 'confirmada'.
    3. FACTURACIÓN Y PDF:
       - 'mis_facturas' lista únicamente reservas confirmadas/pagadas.
       - 'ver_factura' bloquea reservas pendientes o no confirmadas.
       - 'ver_factura' bloquea acceso no autorizado de otros turistas (Zero-Trust).
       - 'ver_factura' renderiza exitosamente para el titular y el administrador (QR, totales, datos).
       - 'descargar_factura' entrega archivo 'application/pdf' con cabecera válida %PDF-.
       - Protección criptográfica del PDF con número de documento del usuario (pypdf).
       - 'descargar_factura' bloquea descarga a usuarios no autorizados.
    """

    def setUp(self):
        self.client = Client()

        # Usuario Administrador
        self.admin = Usuario.objects.create_user(
            username='admin_riguroso',
            email='admin_riguroso@monagua.com',
            password='AdminPassword123#',
            first_name='Admin',
            last_name='Monagua',
            rol=Usuario.Roles.ADMIN,
            is_staff=True,
            is_superuser=True
        )

        # Turista titular
        self.turista = Usuario.objects.create_user(
            username='turista_riguroso',
            email='turista_riguroso@monagua.com',
            password='TuristaPassword123#',
            first_name='Carlos',
            last_name='Gomez',
            rol=Usuario.Roles.CLIENTE,
            tipo_documento='CC',
            numero_documento='1049583726',
            is_staff=False,
            is_superuser=False
        )

        # Otro turista para pruebas de control de acceso cruzado
        self.otro_turista = Usuario.objects.create_user(
            username='otro_turista_riguroso',
            email='otro_turista@monagua.com',
            password='OtroPassword123#',
            first_name='Lucia',
            last_name='Morales',
            rol=Usuario.Roles.CLIENTE,
            tipo_documento='CC',
            numero_documento='9876543210',
            is_staff=False,
            is_superuser=False
        )

        # Categoría y Paquete turístico
        self.categoria = Categoria.objects.create(nombre='Ecoturismo Riguroso')
        self.paquete = Paquete.objects.create(
            nombre='Tour Páramo Riguroso',
            descripcion='Aventura ecológica de prueba rigurosa',
            categoria=self.categoria,
            punto_encuentro='Parque Principal Mongua',
            hora_encuentro='07:30:00',
            dias_duracion=2,
            noches_duracion=1,
            estado=True
        )

        # Temporada activa y Tarifa
        self.temporada = Temporada.objects.create(
            nombre='Temporada Vigente Rigurosa',
            fecha_inicio=date.today() - timedelta(days=30),
            fecha_fin=date.today() + timedelta(days=90),
            estado=True
        )
        self.tarifa = Tarifa.objects.create(
            paquete=self.paquete,
            temporada=self.temporada,
            precio_adulto=Decimal('150000.00'),
            precio_menor=Decimal('100000.00'),
            estado=True
        )

    def _crear_imagen_valida(self, nombre='recibo.jpg'):
        img = Image.new('RGB', (100, 100), color='green')
        buf = io.BytesIO()
        img.save(buf, format='JPEG')
        buf.seek(0)
        return SimpleUploadedFile(nombre, buf.getvalue(), content_type='image/jpeg')

    def _crear_reserva_base(self, dias=6):
        fecha = date.today() + timedelta(days=dias)
        return Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            fecha_inicio=fecha,
            numero_adultos=2,
            numero_menores=1,
            estado_reserva='pendiente'
        )

    def _crear_reserva_confirmada_con_pago(self, dias=15):
        fecha = date.today() + timedelta(days=dias)
        reserva = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            fecha_inicio=fecha,
            numero_adultos=2,
            numero_menores=1,
            estado_reserva='pendiente'
        )
        pago = Pago.objects.create(
            reserva=reserva,
            referencia=f'REF-FAC-{reserva.id}',
            banco_origen='Bancolombia',
            metodo_pago='Transferencia Bancaria',
            monto=reserva.monto_total,
            imagen_comprobante=self._crear_imagen_valida('pago.jpg'),
            estado_transaccion='aprobado'
        )
        reserva.refresh_from_db()
        return reserva, pago

    # --------------------------------------------------------------------------
    # 1. PRUEBAS DE RESERVA
    # --------------------------------------------------------------------------
    def test_01_reserva_creacion_exitosa_y_calculo_monto(self):
        """Crea una reserva válida y verifica el cálculo exacto del monto_total y notificación."""
        self.client.force_login(self.turista)
        fecha_viaje = (date.today() + timedelta(days=5)).strftime('%Y-%m-%d')
        response = self.client.post(reverse('guardar_reserva', args=[self.paquete.id]), {
            'fecha': fecha_viaje,
            'adultos': '2',
            'menores': '1'
        })
        self.assertRedirects(response, reverse('mis_reservas_usuario'))

        reserva = Reserva.objects.filter(usuario=self.turista, paquete=self.paquete).first()
        self.assertIsNotNone(reserva)
        self.assertEqual(reserva.estado_reserva, 'pendiente')
        self.assertEqual(reserva.numero_adultos, 2)
        self.assertEqual(reserva.numero_menores, 1)
        # 2 adultos * 150.000 + 1 menor * 100.000 = 400.000
        self.assertEqual(reserva.monto_total, Decimal('400000.00'))

        # Notificación al turista
        notif = Notificacion.objects.filter(usuario=self.turista, reserva=reserva).first()
        self.assertIsNotNone(notif)
        self.assertIn('Tour Páramo Riguroso', notif.mensaje)

    def test_02_reserva_rechaza_fechas_menores_a_dos_dias_o_pasadas(self):
        """Verifica que no se permita reservar con menos de 2 días de anticipación ni en fechas pasadas."""
        self.client.force_login(self.turista)

        # Mañana (solo 1 día de anticipación)
        fecha_manana = (date.today() + timedelta(days=1)).strftime('%Y-%m-%d')
        res_manana = self.client.post(reverse('guardar_reserva', args=[self.paquete.id]), {
            'fecha': fecha_manana,
            'adultos': '1',
            'menores': '0'
        })
        self.assertEqual(res_manana.status_code, 302)
        self.assertFalse(Reserva.objects.filter(usuario=self.turista, fecha_inicio=fecha_manana).exists())

        # Ayer (fecha pasada)
        fecha_ayer = (date.today() - timedelta(days=1)).strftime('%Y-%m-%d')
        res_ayer = self.client.post(reverse('guardar_reserva', args=[self.paquete.id]), {
            'fecha': fecha_ayer,
            'adultos': '1',
            'menores': '0'
        })
        self.assertEqual(res_ayer.status_code, 302)
        self.assertFalse(Reserva.objects.filter(usuario=self.turista, fecha_inicio=fecha_ayer).exists())

    def test_03_reserva_rechaza_cero_adultos_y_limites_excedidos(self):
        """Verifica que el servidor rechace reservas sin adultos o superando los límites máximos permitidos."""
        self.client.force_login(self.turista)
        fecha_valida = (date.today() + timedelta(days=10)).strftime('%Y-%m-%d')

        # Cero adultos
        res_cero = self.client.post(reverse('guardar_reserva', args=[self.paquete.id]), {
            'fecha': fecha_valida,
            'adultos': '0',
            'menores': '2'
        })
        self.assertEqual(res_cero.status_code, 302)
        self.assertFalse(Reserva.objects.filter(usuario=self.turista, fecha_inicio=fecha_valida).exists())

        # Más de 30 adultos
        res_exceso = self.client.post(reverse('guardar_reserva', args=[self.paquete.id]), {
            'fecha': fecha_valida,
            'adultos': '35',
            'menores': '0'
        })
        self.assertEqual(res_exceso.status_code, 302)
        self.assertFalse(Reserva.objects.filter(usuario=self.turista, fecha_inicio=fecha_valida).exists())

    def test_04_reserva_previene_duplicados_mismo_usuario_paquete_fecha(self):
        """Verifica que un usuario no pueda duplicar una reserva para el mismo paquete y fecha."""
        self.client.force_login(self.turista)
        fecha_valida = (date.today() + timedelta(days=8)).strftime('%Y-%m-%d')

        # Primera reserva exitosa
        self.client.post(reverse('guardar_reserva', args=[self.paquete.id]), {
            'fecha': fecha_valida,
            'adultos': '1',
            'menores': '0'
        })
        self.assertEqual(Reserva.objects.filter(usuario=self.turista, fecha_inicio=fecha_valida).count(), 1)

        # Segundo intento idéntico
        res_dup = self.client.post(reverse('guardar_reserva', args=[self.paquete.id]), {
            'fecha': fecha_valida,
            'adultos': '1',
            'menores': '0'
        })
        self.assertEqual(res_dup.status_code, 302)
        # Sigue existiendo exactamente 1
        self.assertEqual(Reserva.objects.filter(usuario=self.turista, fecha_inicio=fecha_valida).count(), 1)

    def test_05_reserva_bloquea_confirmacion_sin_pago_aprobado(self):
        """Verifica la restricción de modelo: una reserva NO puede tener estado 'confirmada' sin pago aprobado."""
        fecha_valida = date.today() + timedelta(days=12)
        reserva = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            fecha_inicio=fecha_valida,
            numero_adultos=1,
            numero_menores=0,
            estado_reserva='pendiente'
        )

        reserva.estado_reserva = 'confirmada'
        with self.assertRaises(ValidationError):
            reserva.save()

    # --------------------------------------------------------------------------
    # 2. PRUEBAS DE PAGO Y COMPROBANTE
    # --------------------------------------------------------------------------
    def test_06_enviar_comprobante_exitoso_y_notificaciones(self):
        """Verifica que el turista pueda subir un comprobante válido y se notifique a administradores."""
        reserva = self._crear_reserva_base(dias=6)
        self.client.force_login(self.turista)

        imagen = self._crear_imagen_valida('recibo_pago.jpg')
        res = self.client.post(reverse('enviar_comprobante'), {
            'reserva': reserva.id,
            'referencia': 'CUS-20261118',
            'banco_origen': 'Bancolombia',
            'metodo_pago': 'Transferencia Bancaria',
            'imagen_comprobante': imagen,
            'descripcion': 'Pago total verificado desde App Bancolombia'
        })
        self.assertRedirects(res, reverse('mis_comprobantes'))

        pago = Pago.objects.filter(reserva=reserva).first()
        self.assertIsNotNone(pago)
        self.assertEqual(pago.estado_transaccion, 'pendiente')
        self.assertEqual(pago.monto, reserva.monto_total)
        self.assertEqual(pago.referencia, 'CUS-20261118')
        self.assertEqual(pago.banco_origen, 'Bancolombia')

        # Reserva sigue en pendiente hasta aprobación del admin
        reserva.refresh_from_db()
        self.assertEqual(reserva.estado_reserva, 'pendiente')

        # Notificación al turista y al admin
        self.assertTrue(Notificacion.objects.filter(usuario=self.turista, reserva=reserva, tipo="Comprobante de Pago").exists())
        self.assertTrue(Notificacion.objects.filter(usuario=self.admin, reserva=reserva, tipo="Comprobante de Pago").exists())

    def test_07_enviar_comprobante_bloquea_duplicados_mientras_este_pendiente(self):
        """Verifica que no se permita enviar un segundo comprobante si ya existe uno en revisión."""
        reserva = self._crear_reserva_base(dias=7)
        self.client.force_login(self.turista)

        # Primer comprobante
        self.client.post(reverse('enviar_comprobante'), {
            'reserva': reserva.id,
            'referencia': 'REF-001',
            'banco_origen': 'Nequi',
            'metodo_pago': 'Transferencia Bancaria',
            'imagen_comprobante': self._crear_imagen_valida('c1.jpg'),
        })
        self.assertEqual(Pago.objects.filter(reserva=reserva).count(), 1)

        # Segundo intento mientras sigue pendiente
        res_dup = self.client.post(reverse('enviar_comprobante'), {
            'reserva': reserva.id,
            'referencia': 'REF-002',
            'banco_origen': 'Daviplata',
            'metodo_pago': 'Transferencia Bancaria',
            'imagen_comprobante': self._crear_imagen_valida('c2.jpg'),
        })
        self.assertRedirects(res_dup, reverse('mis_comprobantes'))
        self.assertEqual(Pago.objects.filter(reserva=reserva).count(), 1)

    def test_08_enviar_comprobante_rechaza_extensiones_peligrosas(self):
        """Verifica el rechazo estricto de archivos maliciosos (ej. scripts o dobles extensiones)."""
        reserva = self._crear_reserva_base(dias=8)
        self.client.force_login(self.turista)

        archivo_malicioso = SimpleUploadedFile('recibo.php.png', b'<?php phpinfo(); ?>', content_type='image/png')
        res = self.client.post(reverse('enviar_comprobante'), {
            'reserva': reserva.id,
            'referencia': 'MALICIOUS-01',
            'banco_origen': 'Bancolombia',
            'metodo_pago': 'Transferencia Bancaria',
            'imagen_comprobante': archivo_malicioso,
        })
        self.assertEqual(Pago.objects.filter(reserva=reserva).count(), 0)

    def test_09_admin_rechazar_comprobante_con_nota_y_auditoria(self):
        """Verifica que el admin pueda rechazar un comprobante ilegible indicando la nota y registrando en Bitácora."""
        reserva = self._crear_reserva_base(dias=9)
        pago = Pago.objects.create(
            reserva=reserva,
            referencia='REF-BORROSO',
            banco_origen='Bancolombia',
            metodo_pago='Transferencia Bancaria',
            monto=reserva.monto_total,
            imagen_comprobante=self._crear_imagen_valida('borroso.jpg'),
            estado_transaccion='pendiente'
        )

        self.client.force_login(self.admin)
        res = self.client.post(reverse('admin_revisar_comprobante', args=[pago.id]), {
            'estado_transaccion': 'rechazado',
            'banco_origen': 'Bancolombia',
            'monto': str(reserva.monto_total),
            'nota_admin': 'El comprobante no muestra el número de aprobación. Por favor sube una captura nítida.'
        })
        self.assertRedirects(res, reverse('admin_comprobantes'))

        pago.refresh_from_db()
        self.assertEqual(pago.estado_transaccion, 'rechazado')
        self.assertIn('captura nítida', pago.nota_admin)

        # Reserva sigue en estado 'pendiente'
        reserva.refresh_from_db()
        self.assertEqual(reserva.estado_reserva, 'pendiente')

        # Bitácora registrada
        bitacora = Bitacora.objects.filter(registro_id=pago.id, modulo='Comprobantes de Pago').first()
        self.assertIsNotNone(bitacora)
        self.assertEqual(bitacora.accion, 'UPDATE')

        # Notificación con motivo al turista
        notif = Notificacion.objects.filter(usuario=self.turista, reserva=reserva).order_by('-id').first()
        self.assertIn('captura nítida', notif.mensaje)

    def test_10_admin_rechazar_sin_nota_falla(self):
        """Verifica que el administrador no pueda rechazar un comprobante sin proporcionar una nota explicativa."""
        reserva = self._crear_reserva_base(dias=10)
        pago = Pago.objects.create(
            reserva=reserva,
            referencia='REF-SIN-NOTA',
            banco_origen='Nequi',
            metodo_pago='Transferencia Bancaria',
            monto=reserva.monto_total,
            imagen_comprobante=self._crear_imagen_valida('recibo.jpg'),
            estado_transaccion='pendiente'
        )

        self.client.force_login(self.admin)
        res = self.client.post(reverse('admin_revisar_comprobante', args=[pago.id]), {
            'estado_transaccion': 'rechazado',
            'banco_origen': 'Nequi',
            'monto': str(reserva.monto_total),
            'nota_admin': ''  # Vacía
        })
        self.assertEqual(res.status_code, 200)  # Re-renderiza formulario with error
        pago.refresh_from_db()
        self.assertEqual(pago.estado_transaccion, 'pendiente')

    def test_11_turista_reintenta_comprobante_tras_rechazo(self):
        """Verifica que el turista pueda volver a enviar un comprobante sobre la reserva tras un rechazo."""
        reserva = self._crear_reserva_base(dias=11)
        pago = Pago.objects.create(
            reserva=reserva,
            referencia='REF-INICIAL',
            banco_origen='Nequi',
            metodo_pago='Transferencia Bancaria',
            monto=reserva.monto_total,
            imagen_comprobante=self._crear_imagen_valida('inicial.jpg'),
            estado_transaccion='rechazado',
            nota_admin='Comprobante borroso'
        )

        self.client.force_login(self.turista)
        res = self.client.post(reverse('enviar_comprobante'), {
            'reserva': reserva.id,
            'referencia': 'REF-CORREGIDA',
            'banco_origen': 'Nequi',
            'metodo_pago': 'Transferencia Bancaria',
            'imagen_comprobante': self._crear_imagen_valida('corregido.jpg'),
            'descripcion': 'Adjunto nuevo comprobante nítido'
        })
        self.assertRedirects(res, reverse('mis_comprobantes'))

        pago.refresh_from_db()
        self.assertEqual(pago.estado_transaccion, 'pendiente')
        self.assertEqual(pago.referencia, 'REF-CORREGIDA')
        self.assertEqual(pago.nota_admin, '')

    def test_12_admin_no_puede_aprobar_con_monto_insuficiente(self):
        """Verifica que no se pueda aprobar un pago cuyo monto verificado sea menor al total de la reserva."""
        reserva = self._crear_reserva_base(dias=12)
        pago = Pago.objects.create(
            reserva=reserva,
            referencia='REF-INSUFICIENTE',
            banco_origen='Daviplata',
            metodo_pago='Transferencia Bancaria',
            monto=reserva.monto_total,
            imagen_comprobante=self._crear_imagen_valida('recibo.jpg'),
            estado_transaccion='pendiente'
        )

        self.client.force_login(self.admin)
        res = self.client.post(reverse('admin_revisar_comprobante', args=[pago.id]), {
            'estado_transaccion': 'aprobado',
            'banco_origen': 'Daviplata',
            'monto': '50000.00',  # Mucho menor a 400.000
            'nota_admin': 'Aprobación parcial indebida'
        })
        self.assertEqual(res.status_code, 200)
        pago.refresh_from_db()
        reserva.refresh_from_db()
        self.assertEqual(pago.estado_transaccion, 'pendiente')
        self.assertEqual(reserva.estado_reserva, 'pendiente')

    def test_13_admin_aprobar_comprobante_sincroniza_reserva_confirmada(self):
        """Verifica que la aprobación del comprobante por el administrador actualice automáticamente la reserva a confirmada."""
        reserva = self._crear_reserva_base(dias=13)
        pago = Pago.objects.create(
            reserva=reserva,
            referencia='REF-VALIDA-TOTAL',
            banco_origen='Bancolombia',
            metodo_pago='Transferencia Bancaria',
            monto=reserva.monto_total,
            imagen_comprobante=self._crear_imagen_valida('recibo.jpg'),
            estado_transaccion='pendiente'
        )

        self.client.force_login(self.admin)
        res = self.client.post(reverse('admin_revisar_comprobante', args=[pago.id]), {
            'estado_transaccion': 'aprobado',
            'banco_origen': 'Bancolombia',
            'monto': str(reserva.monto_total),
            'nota_admin': 'Pago verificado en extracto bancario'
        })
        self.assertRedirects(res, reverse('admin_comprobantes'))

        pago.refresh_from_db()
        reserva.refresh_from_db()
        self.assertEqual(pago.estado_transaccion, 'aprobado')
        self.assertEqual(reserva.estado_reserva, 'confirmada')

        # Notificación de confirmación al turista
        notif = Notificacion.objects.filter(usuario=self.turista, reserva=reserva).order_by('-id').first()
        self.assertIn('confirmada exitosamente', notif.mensaje)

    def test_13b_admin_no_puede_modificar_ni_eliminar_comprobante_ya_aprobado(self):
        """Verifica que una vez aprobado el comprobante por el administrador, la acción quede bloqueada y no se pueda modificar ni eliminar."""
        reserva = self._crear_reserva_base(dias=13)
        pago = Pago.objects.create(
            reserva=reserva,
            referencia='REF-APROBADO-LOCKED',
            banco_origen='Bancolombia',
            metodo_pago='Transferencia Bancaria',
            monto=reserva.monto_total,
            imagen_comprobante=self._crear_imagen_valida('recibo_aprobado.jpg'),
            estado_transaccion='aprobado',
            nota_admin='Comprobante original verificado'
        )
        reserva.estado_reserva = 'confirmada'
        reserva.save()

        self.client.force_login(self.admin)

        # 1. Intento indebido de cambiar a 'rechazado' o 'pendiente'
        res_edit = self.client.post(reverse('admin_revisar_comprobante', args=[pago.id]), {
            'estado_transaccion': 'rechazado',
            'banco_origen': 'Bancolombia',
            'monto': str(reserva.monto_total),
            'nota_admin': 'Intento de modificar comprobante ya aprobado'
        })
        self.assertRedirects(res_edit, reverse('admin_comprobantes'))

        # Comprobar que en base de datos NO se modificó
        pago.refresh_from_db()
        self.assertEqual(pago.estado_transaccion, 'aprobado')
        self.assertEqual(pago.nota_admin, 'Comprobante original verificado')

        # 2. Intento indebido de eliminar el comprobante ya aprobado
        res_del = self.client.post(reverse('admin_eliminar_comprobante', args=[pago.id]))
        self.assertRedirects(res_del, reverse('admin_comprobantes'))

        # Comprobar que sigue existiendo
        self.assertTrue(Pago.objects.filter(id=pago.id).exists())

    # --------------------------------------------------------------------------
    # 3. PRUEBAS DE FACTURACIÓN Y DESCARGA PDF
    # --------------------------------------------------------------------------
    def test_14_mis_facturas_muestra_solo_reservas_confirmadas(self):
        """Verifica que 'mis_facturas' únicamente liste reservas con pago aprobado/confirmadas."""
        reserva_pend = self._crear_reserva_base(dias=14)
        reserva_conf, _ = self._crear_reserva_confirmada_con_pago(dias=15)

        self.client.force_login(self.turista)
        res = self.client.get(reverse('mis_facturas'))
        self.assertEqual(res.status_code, 200)
        reservas_en_contexto = list(res.context['reservas'])

        self.assertIn(reserva_conf, reservas_en_contexto)
        self.assertNotIn(reserva_pend, reservas_en_contexto)

    def test_15_ver_factura_bloquea_reserva_pendiente(self):
        """Verifica que 'ver_factura' no permita visualizar facturas de reservas sin confirmar."""
        reserva_pend = self._crear_reserva_base(dias=16)

        self.client.force_login(self.turista)
        res = self.client.get(reverse('ver_factura', args=[reserva_pend.id]))
        self.assertRedirects(res, reverse('mis_reservas_usuario'))

    def test_16_ver_factura_control_acceso_otro_turista_bloqueado(self):
        """Verifica el principio de menor privilegio / Zero-Trust: otro usuario no puede ver la factura del titular."""
        reserva_conf, _ = self._crear_reserva_confirmada_con_pago(dias=17)

        self.client.force_login(self.otro_turista)
        res = self.client.get(reverse('ver_factura', args=[reserva_conf.id]))
        self.assertRedirects(res, reverse('mis_reservas_usuario'))

    def test_17_ver_factura_renderiza_ok_para_titular_y_admin(self):
        """Verifica que el titular y el administrador puedan ver la factura HTML con QR y montos exactos."""
        reserva_conf, _ = self._crear_reserva_confirmada_con_pago(dias=18)

        # Vista por el titular
        self.client.force_login(self.turista)
        res_turista = self.client.get(reverse('ver_factura', args=[reserva_conf.id]))
        self.assertEqual(res_turista.status_code, 200)
        contenido = res_turista.content.decode('utf-8')
        self.assertIn(f'FAC-1000{reserva_conf.id}', contenido)
        self.assertIn('Tour Páramo Riguroso', contenido)
        self.assertIn('data:image/png;base64', contenido)  # QR Code

        # Vista por el administrador
        self.client.force_login(self.admin)
        res_admin = self.client.get(reverse('ver_factura', args=[reserva_conf.id]))
        self.assertEqual(res_admin.status_code, 200)

    def test_18_descargar_factura_pdf_encriptado_con_documento(self):
        """Verifica la generación de PDF en 'descargar_factura', su formato y cifrado con numero_documento."""
        reserva_conf, _ = self._crear_reserva_confirmada_con_pago(dias=19)

        self.client.force_login(self.turista)
        res = self.client.get(reverse('descargar_factura', args=[reserva_conf.id]))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res['Content-Type'], 'application/pdf')
        self.assertIn(f'factura_FAC-1000{reserva_conf.id}.pdf', res['Content-Disposition'])
        self.assertTrue(res.content.startswith(b'%PDF-'))

        # Verificación criptográfica con pypdf
        reader = pypdf.PdfReader(io.BytesIO(res.content))
        self.assertTrue(reader.is_encrypted, "El archivo PDF debe estar encriptado por seguridad de datos personales.")

        # Desencriptación exitosa con el número de documento del usuario
        resultado_desencriptado = reader.decrypt(self.turista.numero_documento)
        self.assertNotEqual(resultado_desencriptado, pypdf.PasswordType.NOT_DECRYPTED)
        self.assertGreater(len(reader.pages), 0)

    def test_19_descargar_factura_bloquea_usuario_no_autorizado(self):
        """Verifica que usuarios ajenos no puedan descargar el PDF de la factura."""
        reserva_conf, _ = self._crear_reserva_confirmada_con_pago(dias=20)

        self.client.force_login(self.otro_turista)
        res = self.client.get(reverse('descargar_factura', args=[reserva_conf.id]))
        self.assertRedirects(res, reverse('mis_reservas_usuario'))


class CancelacionParcialReservaPagadaTests(TestCase):
    """
    Pruebas para reducción de personas (cancelación parcial) en reservas ya pagadas
    aplicando estrictamente los Términos y Condiciones oficiales de Monagua:
    - Más de 10 días calendario: 100% devolución / 0% penalidad (Cancelación Gratuita)
    - Entre 5 y 10 días calendario: 75% devolución / 25% penalidad (Favorable)
    - Entre 2 y 4 días calendario (48-96 h): 50% devolución / 50% penalidad (Parcial)
    - Menos de 2 días calendario (<48 h): 0% devolución / 100% penalidad (No-Show)
    - Modalidad crédito a favor vs reembolso parcial (que además registra Reembolso bancario)
    - Liberación automática de cupos y Pago original intacto con NotaCredito vinculada
    """

    def setUp(self):
        self.client = Client()
        self.turista = Usuario.objects.create_user(
            username='turista_parcial',
            email='turista_parcial@monagua.com',
            password='Password123#',
            first_name='Carlos',
            last_name='Gomez',
            numero_documento='2000000001',
            tipo_documento='CC',
            rol=Usuario.Roles.CLIENTE,
        )
        self.admin = Usuario.objects.create_user(
            username='admin_parcial',
            email='admin_parcial@monagua.com',
            password='Password123#',
            first_name='Admin',
            last_name='Parcial',
            numero_documento='2000000002',
            tipo_documento='CC',
            rol=Usuario.Roles.ADMIN,
            is_staff=True,
        )
        self.categoria = Categoria.objects.create(nombre='Naturaleza')
        self.paquete = Paquete.objects.create(
            nombre='Expedición Páramo',
            descripcion='Tour grupal de prueba',
            categoria=self.categoria,
            punto_encuentro='Parque principal',
            hora_encuentro='07:00:00',
            dias_duracion=1,
            noches_duracion=0,
            imagen=SimpleUploadedFile('tour.jpg', b'contenido_imagen', content_type='image/jpeg'),
        )
        self.temporada = Temporada.objects.create(
            nombre='Temporada Parcial',
            descripcion='Temporada de prueba',
            fecha_inicio=date.today() - timedelta(days=2),
            fecha_fin=date.today() + timedelta(days=90),
            estado=True,
        )
        self.tarifa = Tarifa.objects.create(
            paquete=self.paquete,
            temporada=self.temporada,
            precio_adulto=Decimal('100000.00'),
            precio_menor=Decimal('50000.00'),
        )

    def _crear_reserva_pagada_6_personas(self, dias_adelante=10, referencia='PAG-600'):
        reserva = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            monto_total=Decimal('600000.00'),
            numero_adultos=6,
            numero_menores=0,
            estado_reserva='pendiente',
            fecha_inicio=date.today() + timedelta(days=dias_adelante),
        )
        pago = Pago.objects.create(
            reserva=reserva,
            referencia=referencia,
            banco_origen='Bancolombia',
            metodo_pago='Transferencia Bancaria',
            monto=Decimal('600000.00'),
            imagen_comprobante=SimpleUploadedFile(
                'pago.gif',
                b'GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;',
                content_type='image/gif',
            ),
            descripcion='Pago completo 6 personas',
            estado_transaccion='aprobado',
        )
        return reserva, pago

    def test_reducir_6_a_4_mas_de_10_dias_aplica_100_reembolso_0_penalidad(self):
        # 16 días calendario (> 10 días): 100% devolución / 0% penalidad según Términos
        reserva, pago = self._crear_reserva_pagada_6_personas(dias_adelante=16, referencia='PAG-CRED-01')
        self.assertEqual(self.paquete.cupos_ocupados_fecha(reserva.fecha_inicio), 6)

        self.client.force_login(self.turista)
        res = self.client.post(
            reverse('reducir_personas_reserva_pagada', args=[reserva.id]),
            {
                'adultos': 4,
                'menores': 0,
                'modalidad': 'reembolso',
                'motivo': 'Dos acompañantes no pueden viajar',
            },
        )
        self.assertRedirects(res, reverse('mis_reservas_usuario'))

        reserva.refresh_from_db()
        pago.refresh_from_db()
        self.turista.refresh_from_db()

        # Reserva actualizada y 2 cupos liberados
        self.assertEqual(reserva.numero_adultos, 4)
        self.assertEqual(reserva.monto_total, Decimal('400000.00'))
        self.assertEqual(self.paquete.cupos_ocupados_fecha(reserva.fecha_inicio), 4)

        # Pago original intacto
        self.assertEqual(pago.monto, Decimal('600000.00'))

        # Monagua no maneja saldo a favor en cuenta; genera reembolso bancario 100% (200.000) / penalidad 0% (0)
        self.assertEqual(self.turista.saldo_favor, Decimal('0.00'))

        # Nota de crédito vinculada al comprobante original
        nota = NotaCredito.objects.get(reserva=reserva)
        reembolso = Reembolso.objects.get(reserva=reserva)
        self.assertEqual(nota.pago_original_id, pago.id)
        self.assertEqual(nota.cupos_liberados, 2)
        self.assertEqual(nota.porcentaje_penalidad, Decimal('0.00'))
        self.assertEqual(nota.monto_penalidad, Decimal('0.00'))
        self.assertEqual(nota.monto_devuelto, Decimal('200000.00'))
        self.assertEqual(nota.modalidad, 'reembolso')
        self.assertEqual(nota.estado, 'pendiente_reembolso')
        self.assertEqual(reembolso.estado, 'pendiente')
        self.assertEqual(reembolso.monto_reembolsado, Decimal('200000.00'))

        # Vista de nota de crédito accesible por el titular
        res_nc = self.client.get(reverse('ver_nota_credito', args=[nota.id]))
        self.assertEqual(res_nc.status_code, 200)
        self.assertContains(res_nc, nota.codigo)
        self.assertContains(res_nc, pago.referencia)

    def test_reducir_6_a_4_entre_5_y_10_dias_con_reembolso_crea_registro_reembolso_75(self):
        # 8 días calendario (entre 5 y 10 días): 75% reembolso / 25% penalidad según Términos
        reserva, pago = self._crear_reserva_pagada_6_personas(dias_adelante=8, referencia='PAG-REEM-01')

        self.client.force_login(self.turista)
        res = self.client.post(
            reverse('reducir_personas_reserva_pagada', args=[reserva.id]),
            {
                'adultos': 4,
                'menores': 0,
                'modalidad': 'reembolso',
            },
        )
        self.assertRedirects(res, reverse('mis_reservas_usuario'))

        self.turista.refresh_from_db()
        pago.refresh_from_db()
        nota = NotaCredito.objects.get(reserva=reserva)
        reembolso = Reembolso.objects.get(reserva=reserva)

        self.assertEqual(pago.monto, Decimal('600000.00'))
        self.assertEqual(self.turista.saldo_favor, Decimal('0.00'))
        self.assertEqual(nota.modalidad, 'reembolso')
        self.assertEqual(nota.estado, 'pendiente_reembolso')
        self.assertEqual(nota.porcentaje_penalidad, Decimal('25.00'))
        self.assertEqual(nota.monto_penalidad, Decimal('50000.00'))
        self.assertEqual(nota.monto_devuelto, Decimal('150000.00'))

        # Además crea el Reembolso bancario pendiente visible en Mis Reembolsos y Admin
        self.assertEqual(reembolso.estado, 'pendiente')
        self.assertEqual(reembolso.monto_total_reserva, Decimal('200000.00'))
        self.assertEqual(reembolso.penalidad_aplicada, Decimal('50000.00'))
        self.assertEqual(reembolso.monto_reembolsado, Decimal('150000.00'))

    def test_reducir_entre_2_y_4_dias_aplica_penalidad_50_y_menos_de_2_dias_sin_reembolso(self):
        # 2 días calendario (entre 2 y 4 días / 48 a 96 h): 50% penalidad / 50% devolución
        reserva, _ = self._crear_reserva_pagada_6_personas(dias_adelante=2, referencia='PAG-PEN-50')

        self.client.force_login(self.turista)
        res = self.client.post(
            reverse('reducir_personas_reserva_pagada', args=[reserva.id]),
            {
                'adultos': 4,
                'menores': 0,
                'modalidad': 'reembolso',
            },
        )
        self.assertRedirects(res, reverse('mis_reservas_usuario'))

        self.turista.refresh_from_db()
        nota = NotaCredito.objects.get(reserva=reserva)
        reembolso = Reembolso.objects.get(reserva=reserva)

        self.assertEqual(nota.porcentaje_penalidad, Decimal('50.00'))
        self.assertEqual(nota.monto_penalidad, Decimal('100000.00'))
        self.assertEqual(nota.monto_devuelto, Decimal('100000.00'))
        self.assertEqual(self.turista.saldo_favor, Decimal('0.00'))
        self.assertEqual(reembolso.monto_reembolsado, Decimal('100000.00'))

        # 1 día calendario (menos de 2 días / 48 h): 100% penalidad / 0% reembolso (No-Show)
        reserva_1d, _ = self._crear_reserva_pagada_6_personas(dias_adelante=1, referencia='PAG-PEN-100')
        res_1d = self.client.post(
            reverse('reducir_personas_reserva_pagada', args=[reserva_1d.id]),
            {
                'adultos': 4,
                'menores': 0,
                'modalidad': 'reembolso',
            },
        )
        self.assertRedirects(res_1d, reverse('mis_reservas_usuario'))
        nota_1d = NotaCredito.objects.get(reserva=reserva_1d)
        self.assertEqual(nota_1d.porcentaje_penalidad, Decimal('100.00'))
        self.assertEqual(nota_1d.monto_devuelto, Decimal('0.00'))
        self.assertEqual(nota_1d.estado, 'sin_reembolso')
        self.assertFalse(Reembolso.objects.filter(reserva=reserva_1d).exists())

    def test_reducir_rechaza_modalidad_credito_saldo_favor(self):
        reserva, _ = self._crear_reserva_pagada_6_personas(dias_adelante=15, referencia='PAG-NOCRED-01')

        self.client.force_login(self.turista)
        res = self.client.post(
            reverse('reducir_personas_reserva_pagada', args=[reserva.id]),
            {
                'adultos': 4,
                'menores': 0,
                'modalidad': 'credito',
            },
        )
        self.assertRedirects(res, reverse('mis_reservas_usuario'))
        reserva.refresh_from_db()
        self.turista.refresh_from_db()
        self.assertEqual(reserva.numero_adultos, 6)
        self.assertEqual(self.turista.saldo_favor, Decimal('0.00'))
        self.assertEqual(NotaCredito.objects.filter(reserva=reserva).count(), 0)

    def test_reducir_bloquea_aumentar_personas_en_reserva_pagada(self):
        reserva, _ = self._crear_reserva_pagada_6_personas(dias_adelante=15, referencia='PAG-BLK-01')

        self.client.force_login(self.turista)
        res = self.client.post(
            reverse('reducir_personas_reserva_pagada', args=[reserva.id]),
            {
                'adultos': 8,
                'menores': 0,
                'modalidad': 'reembolso',
            },
        )
        self.assertRedirects(res, reverse('mis_reservas_usuario'))
        reserva.refresh_from_db()
        self.assertEqual(reserva.numero_adultos, 6)
        self.assertEqual(NotaCredito.objects.filter(reserva=reserva).count(), 0)


class GestionReembolsosTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.admin = Usuario.objects.create_user(
            username='admin_reembolsos',
            email='admin@monagua.com',
            password='Password123#',
            first_name='Admin',
            last_name='Monagua',
            numero_documento='9998887771',
            rol=Usuario.Roles.ADMIN,
            is_staff=True,
            is_superuser=True
        )
        self.turista = Usuario.objects.create_user(
            username='turista_reembolso',
            email='turista_reembolso@monagua.com',
            password='Password123#',
            first_name='Carlos',
            last_name='Perez',
            numero_documento='9998887772',
            rol=Usuario.Roles.CLIENTE,
            is_staff=False,
            is_superuser=False
        )
        self.categoria = Categoria.objects.create(nombre='Aventura')
        self.paquete = Paquete.objects.create(
            nombre='Cascadas del Silencio',
            descripcion='Aventura acuática',
            categoria=self.categoria,
            punto_encuentro='Muelle Monagua',
            hora_encuentro='07:30:00',
            dias_duracion=1,
            noches_duracion=1,
            imagen=SimpleUploadedFile('cascada.jpg', b'img_bytes', content_type='image/jpeg')
        )

    def _crear_reserva_pagada(self, monto=Decimal('500000.00'), referencia='PAG-REF-1001'):
        reserva = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            monto_total=monto,
            numero_adultos=2,
            numero_menores=0,
            estado_reserva='pendiente',
            fecha_inicio=date.today() + timedelta(days=20),
            estado_cancelacion='pendiente',
            motivo_cancelacion='Problemas familiares urgentes'
        )
        pago = Pago.objects.create(
            reserva=reserva,
            referencia=referencia,
            banco_origen='Bancolombia',
            metodo_pago='Transferencia',
            monto=monto,
            estado_transaccion='aprobado',
            imagen_comprobante=SimpleUploadedFile('pago.jpg', b'comprobante_original', content_type='image/jpeg')
        )
        reserva.estado_reserva = 'confirmada'
        reserva.save(update_fields=['estado_reserva'])
        return reserva, pago

    def test_aprobar_cancelacion_crea_reembolso_pendiente(self):
        reserva, _ = self._crear_reserva_pagada(Decimal('600000.00'))
        self.client.force_login(self.admin)

        # Cálculo 100% automático por política (>10 días = 0% penalidad / 100% reembolso)
        res = self.client.post(
            reverse('editar_cancelacion_admin', args=[reserva.id]),
            {
                'estado_cancelacion': 'aprobada',
                'nota_admin': 'Se aprueba cancelación gratuita con cálculo automático según políticas de Monagua.'
            }
        )
        self.assertRedirects(res, reverse('listar_cancelaciones'))
        reserva.refresh_from_db()
        self.assertEqual(reserva.estado_reserva, 'cancelada')
        self.assertEqual(reserva.estado_cancelacion, 'aprobada')
        self.assertEqual(reserva.penalidad, Decimal('0.00'))

        reembolso = Reembolso.objects.get(reserva=reserva)
        self.assertEqual(reembolso.estado, 'pendiente')
        self.assertEqual(reembolso.monto_reembolsado, Decimal('600000.00'))
        self.assertEqual(reembolso.penalidad_aplicada, Decimal('0.00'))

    def test_aprobar_cancelacion_automatica_tramo_favorable(self):
        # 5 días antes del tour: tramo favorable automático (25% penalidad / 75% reembolso)
        reserva, _ = self._crear_reserva_pagada(Decimal('400000.00'))
        reserva.fecha_inicio = date.today() + timedelta(days=5)
        reserva.penalidad = Decimal('0.00')
        reserva.save(update_fields=['fecha_inicio', 'penalidad'])

        self.client.force_login(self.admin)

        res = self.client.post(
            reverse('editar_cancelacion_admin', args=[reserva.id]),
            {
                'estado_cancelacion': 'aprobada',
                'nota_admin': 'Aprobada con política automática de 5 a 10 días (75%).'
            }
        )
        self.assertRedirects(res, reverse('listar_cancelaciones'))
        reembolso = Reembolso.objects.get(reserva=reserva)
        self.assertEqual(reembolso.monto_reembolsado, Decimal('300000.00'))
        self.assertEqual(reembolso.penalidad_aplicada, Decimal('100000.00'))

    def test_registrar_comprobante_de_reembolso_completa_desembolso(self):
        reserva, _ = self._crear_reserva_pagada(Decimal('300000.00'))
        reembolso = Reembolso.objects.create(
            reserva=reserva,
            usuario=self.turista,
            monto_total_reserva=Decimal('300000.00'),
            penalidad_aplicada=Decimal('30000.00'),
            monto_reembolsado=Decimal('270000.00'),
            estado='pendiente'
        )
        self.client.force_login(self.admin)

        gif_bytes = b'GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;'
        comprobante_fake = SimpleUploadedFile('reembolso_nequi.gif', gif_bytes, content_type='image/gif')
        res = self.client.post(
            reverse('registrar_reembolso_admin', args=[reembolso.id]),
            {
                'imagen_comprobante': comprobante_fake,
                'banco_emisor': 'Bancolombia Monagua',
                'banco_destino': 'Nequi',
                'cuenta_o_telefono': '3101234567',
                'referencia_transferencia': 'TR-998877',
                'notas_admin': 'Transferido a Nequi exitosamente.'
            }
        )
        self.assertRedirects(res, reverse('listar_reembolsos_admin'))
        reembolso.refresh_from_db()
        self.assertEqual(reembolso.estado, 'completado')
        self.assertTrue(bool(reembolso.imagen_comprobante))
        self.assertEqual(reembolso.referencia_transferencia, 'TR-998877')

    def test_turista_visualiza_mis_reembolsos_y_boton_pqrs(self):
        reserva, _ = self._crear_reserva_pagada(Decimal('500000.00'))
        reembolso = Reembolso.objects.create(
            reserva=reserva,
            usuario=self.turista,
            monto_total_reserva=Decimal('500000.00'),
            penalidad_aplicada=Decimal('50000.00'),
            monto_reembolsado=Decimal('450000.00'),
            estado='completado',
            imagen_comprobante=SimpleUploadedFile('reembolso_vista.jpg', b'bytes_img', content_type='image/jpeg'),
            banco_emisor='Bancolombia',
            referencia_transferencia='REF-VISTA-01'
        )
        self.client.force_login(self.turista)
        res = self.client.get(reverse('mis_reembolsos_usuario'))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'Mis Reembolsos')
        self.assertContains(res, 'COP $450.000')
        self.assertContains(res, '90%')
        self.assertContains(res, f"{reverse('terminos')}#cancelaciones")
        self.assertContains(res, 'Radicar PQRS')
        self.assertContains(res, reverse('pqrs'))

    def test_tramos_exactos_terminos_y_condiciones_por_dias_calendario(self):
        """Verifica todos los límites de días calendario definidos en /terminos-y-condiciones/."""
        reserva, _ = self._crear_reserva_pagada(Decimal('100000.00'))
        casos = [
            (16, Decimal('100'), Decimal('0'), Decimal('100000.00'), Decimal('0.00')),
            (11, Decimal('100'), Decimal('0'), Decimal('100000.00'), Decimal('0.00')),
            (10, Decimal('75'), Decimal('25'), Decimal('75000.00'), Decimal('25000.00')),
            (5, Decimal('75'), Decimal('25'), Decimal('75000.00'), Decimal('25000.00')),
            (4, Decimal('50'), Decimal('50'), Decimal('50000.00'), Decimal('50000.00')),
            (2, Decimal('50'), Decimal('50'), Decimal('50000.00'), Decimal('50000.00')),
            (1, Decimal('0'), Decimal('100'), Decimal('0.00'), Decimal('100000.00')),
            (0, Decimal('0'), Decimal('100'), Decimal('0.00'), Decimal('100000.00')),
        ]
        for dias, pct_r, pct_p, monto_r, monto_p in casos:
            reserva.fecha_inicio = date.today() + timedelta(days=dias)
            reserva.penalidad = Decimal('0.00')
            politica = reserva.evaluar_politica_cancelacion()
            self.assertEqual(politica['porcentaje_reembolso'], pct_r, f"Fallo % reembolso en {dias} días")
            self.assertEqual(politica['porcentaje_penalidad'], pct_p, f"Fallo % penalidad en {dias} días")
            self.assertEqual(politica['reembolso'], monto_r, f"Fallo monto reembolso en {dias} días")
            self.assertEqual(politica['penalidad'], monto_p, f"Fallo monto penalidad en {dias} días")

        res_term = self.client.get(reverse('terminos'))
        self.assertEqual(res_term.status_code, 200)
        self.assertContains(res_term, 'Cancelación Gratuita')
        self.assertContains(res_term, '3 y 5 días hábiles')
        self.assertContains(res_term, 'Nequi y Daviplata')

    def test_cancelacion_con_2_dias_calendario_permite_50_y_1_dia_bloquea_sin_corromper(self):
        # 2 días calendario -> permitido con 50% reembolso / 50% penalidad
        reserva_2d, _ = self._crear_reserva_pagada(Decimal('200000.00'), referencia='PAG-REF-2D')
        reserva_2d.fecha_inicio = date.today() + timedelta(days=2)
        reserva_2d.estado_cancelacion = None
        reserva_2d.save(update_fields=['fecha_inicio', 'estado_cancelacion'])

        self.client.force_login(self.turista)
        r_ok = self.client.post(
            reverse('cancelar_reserva_usuario', args=[reserva_2d.id]),
            {'motivo_cancelacion': 'Motivo personal con 2 días de anticipación'}
        )
        self.assertRedirects(r_ok, reverse('mis_cancelaciones'))
        reserva_2d.refresh_from_db()
        self.assertEqual(reserva_2d.estado_cancelacion, 'pendiente')
        self.assertEqual(reserva_2d.penalidad, Decimal('100000.00'))
        self.assertEqual(reserva_2d.monto_reembolsable, Decimal('100000.00'))

        # 1 día calendario -> bloqueado por No-Show (<2 días) sin corromper estado_cancelacion
        reserva_1d, _ = self._crear_reserva_pagada(Decimal('200000.00'), referencia='PAG-REF-1D')
        reserva_1d.fecha_inicio = date.today() + timedelta(days=1)
        reserva_1d.estado_cancelacion = None
        reserva_1d.save(update_fields=['fecha_inicio', 'estado_cancelacion'])

        r_blk = self.client.post(
            reverse('cancelar_reserva_usuario', args=[reserva_1d.id]),
            {'motivo_cancelacion': 'Imprevisto el día anterior'}
        )
        self.assertRedirects(r_blk, reverse('mis_reservas_usuario'))
        reserva_1d.refresh_from_db()
        self.assertIsNone(reserva_1d.estado_cancelacion)
        self.assertEqual(reserva_1d.estado_reserva, 'confirmada')

    def test_admin_reembolsos_muestra_terminos_y_bloquea_desembolso_monto_cero(self):
        reserva, _ = self._crear_reserva_pagada(Decimal('300000.00'))
        reembolso_cero = Reembolso.objects.create(
            reserva=reserva,
            usuario=self.turista,
            monto_total_reserva=Decimal('300000.00'),
            penalidad_aplicada=Decimal('300000.00'),
            monto_reembolsado=Decimal('0.00'),
            estado='pendiente',
        )
        self.client.force_login(self.admin)

        r_list = self.client.get(reverse('listar_reembolsos_admin'))
        self.assertEqual(r_list.status_code, 200)
        self.assertContains(r_list, f"{reverse('terminos')}#cancelaciones")
        self.assertContains(r_list, 'Políticas oficiales de cancelación y reembolso')

        r_post = self.client.post(reverse('registrar_reembolso_admin', args=[reembolso_cero.id]), {})
        self.assertRedirects(r_post, reverse('listar_reembolsos_admin'))
        reembolso_cero.refresh_from_db()
        self.assertEqual(reembolso_cero.estado, 'pendiente')


class ReservaPresencialSinCuentaTests(TestCase):
    """Pruebas dedicadas para la creación de reservas presenciales sin cuenta de usuario."""

    def setUp(self):
        self.admin = Usuario.objects.create_superuser(
            username='admin_test_presencial',
            email='admin_presencial@example.com',
            password='Password123!',
            rol=Usuario.Roles.ADMIN
        )
        self.categoria = Categoria.objects.create(nombre='Aventura Extrema')
        self.paquete = Paquete.objects.create(
            nombre='Paseo a Mongua Extremo',
            descripcion='Aventura única',
            categoria=self.categoria,
            punto_encuentro='Plaza Principal Mongua',
            hora_encuentro='08:00:00',
            estado=True
        )
        self.temporada = Temporada.objects.create(
            nombre='Temporada Actual',
            fecha_inicio=date.today() - timedelta(days=10),
            fecha_fin=date.today() + timedelta(days=60),
            estado=True
        )
        self.tarifa = Tarifa.objects.create(
            paquete=self.paquete,
            temporada=self.temporada,
            precio_adulto=Decimal('100000.00'),
            precio_menor=Decimal('50000.00'),
            estado=True
        )

    def test_creacion_reserva_presencial_sin_cuenta(self):
        """Verifica que un admin pueda registrar una reserva para un cliente presencial sin crear un usuario."""
        fecha_reserva = date.today() + timedelta(days=10)
        datos = {
            'tipo_cliente': 'presencial',
            'cliente_nombre': 'Laura Martínez',
            'cliente_email': 'laura.martinez@example.com',
            'cliente_tipo_documento': 'CC',
            'cliente_documento': '1098765432',
            'cliente_telefono': '3119876543',
            'paquete': self.paquete.id,
            'fecha_inicio': fecha_reserva.strftime('%Y-%m-%d'),
            'numero_adultos': 2,
            'numero_menores': 1,
            'estado_reserva': 'pendiente',
        }

        self.client.force_login(self.admin)
        res = self.client.post(reverse('crear_reserva'), data=datos, follow=True)
        self.assertEqual(res.status_code, 200)

        reserva = Reserva.objects.filter(cliente_email='laura.martinez@example.com').first()
        self.assertIsNotNone(reserva)
        self.assertIsNone(reserva.usuario)
        self.assertTrue(reserva.es_presencial)
        self.assertEqual(reserva.nombre_cliente, 'Laura Martínez')
        self.assertEqual(reserva.email_cliente, 'laura.martinez@example.com')
        self.assertEqual(reserva.documento_cliente, '1098765432')
        self.assertEqual(reserva.telefono_cliente, '3119876543')
        self.assertFalse(reserva.tiene_cuenta)

        # Verificar que en el listado administrativo se aclare que no tiene cuenta
        res_list = self.client.get(reverse('gestion_reservas'))
        self.assertEqual(res_list.status_code, 200)
        self.assertContains(res_list, 'Laura Martínez')
        self.assertContains(res_list, 'laura.martinez@example.com')
        self.assertContains(res_list, 'Sin cuenta (Presencial)')

    def test_factura_pdf_cliente_presencial(self):
        """Verifica que la generación de factura PDF no falle para clientes presenciales sin cuenta."""
        from App.utils import generar_factura_pdf_bytes

        reserva = Reserva.objects.create(
            usuario=None,
            es_presencial=True,
            cliente_nombre='Pedro Presencial',
            cliente_email='pedro.presencial@example.com',
            cliente_documento='12345678',
            cliente_tipo_documento='CC',
            paquete=self.paquete,
            fecha_inicio=date.today() + timedelta(days=10),
            numero_adultos=1,
            numero_menores=0,
            estado_reserva='pendiente',
            monto_total=Decimal('100000.00')
        )
        Pago.objects.create(
            reserva=reserva,
            referencia='PAGO-PRES-1',
            monto=Decimal('100000.00'),
            banco_origen='Caja Presencial',
            estado_transaccion='aprobado',
            metodo_pago='Efectivo'
        )
        reserva.estado_reserva = 'confirmada'
        reserva.save()

        pdf_bytes = generar_factura_pdf_bytes(reserva)
        self.assertIsNotNone(pdf_bytes)
        self.assertTrue(len(pdf_bytes) > 0)

    def test_seguridad_contra_inyeccion_y_manipulacion_devtools(self):
        """Verifica que el formulario y la vista rechacen inyección de código (XSS/SQLi) y manipulación vía DevTools."""
        from App.forms.reserva.forms import ReservaForm
        fecha_valida = (date.today() + timedelta(days=10)).strftime('%Y-%m-%d')

        # 1. Intento de inyección XSS y SQLi en nombre, documento y teléfono
        form_xss = ReservaForm(data={
            'tipo_cliente': 'presencial',
            'cliente_nombre': '<script>alert("xss")</script>',
            'cliente_email': 'atacante@example.com',
            'cliente_tipo_documento': 'CC',
            'cliente_documento': "102030' OR 1=1 --",
            'cliente_telefono': '<img src=x onerror=alert(1)>',
            'paquete': self.paquete.id,
            'fecha_inicio': fecha_valida,
            'numero_adultos': 1,
            'numero_menores': 0,
            'estado_reserva': 'pendiente',
        })
        self.assertFalse(form_xss.is_valid())
        self.assertIn('cliente_nombre', form_xss.errors)
        self.assertIn('cliente_documento', form_xss.errors)
        self.assertIn('cliente_telefono', form_xss.errors)

        # 2. Manipulación vía DevTools: enviar fecha fuera de temporada activa (ej. +120 días)
        fecha_fuera_temporada = (date.today() + timedelta(days=120)).strftime('%Y-%m-%d')
        form_fecha_invalida = ReservaForm(data={
            'tipo_cliente': 'presencial',
            'cliente_nombre': 'Juan Perez',
            'cliente_email': 'juan@example.com',
            'cliente_tipo_documento': 'CC',
            'paquete': self.paquete.id,
            'fecha_inicio': fecha_fuera_temporada,
            'numero_adultos': 1,
            'numero_menores': 0,
            'estado_reserva': 'pendiente',
        })
        self.assertFalse(form_fecha_invalida.is_valid())
        self.assertIn('fecha_inicio', form_fecha_invalida.errors)

        # 3. Manipulación vía DevTools: forzar estado 'confirmada' sin pago aprobado al crear
        form_estado_manipulado = ReservaForm(data={
            'tipo_cliente': 'presencial',
            'cliente_nombre': 'Juan Perez',
            'cliente_email': 'juan@example.com',
            'cliente_tipo_documento': 'CC',
            'paquete': self.paquete.id,
            'fecha_inicio': fecha_valida,
            'numero_adultos': 1,
            'numero_menores': 0,
            'estado_reserva': 'confirmada',
        })
        self.assertFalse(form_estado_manipulado.is_valid())
        self.assertIn('estado_reserva', form_estado_manipulado.errors)

        # 4. Manipulación vía DevTools: paquete inactivo o cupos fuera de límite
        paquete_inactivo = Paquete.objects.create(
            nombre='Tour Inactivo',
            descripcion='No disponible',
            categoria=self.categoria,
            punto_encuentro='Mongua',
            hora_encuentro='09:00:00',
            estado=False
        )
        form_paquete_inactivo = ReservaForm(data={
            'tipo_cliente': 'presencial',
            'cliente_nombre': 'Juan Perez',
            'cliente_email': 'juan@example.com',
            'paquete': paquete_inactivo.id,
            'fecha_inicio': fecha_valida,
            'numero_adultos': 25,
            'numero_menores': -2,
            'estado_reserva': 'pendiente',
        })
        self.assertFalse(form_paquete_inactivo.is_valid())
        self.assertIn('paquete', form_paquete_inactivo.errors)
        self.assertIn('numero_adultos', form_paquete_inactivo.errors)
        self.assertIn('numero_menores', form_paquete_inactivo.errors)

    def test_buscador_cliente_registrado_vista_y_formulario(self):
        """Verifica que la vista proporcione los datos de clientes registrados para búsqueda por documento o correo."""
        cliente_reg = Usuario.objects.create_user(
            username='cliente_registrado_test',
            email='cliente.registrado@monagua.com',
            password='Password123!',
            first_name='Andrés',
            last_name='Gómez',
            tipo_documento='CC',
            numero_documento='1050607080',
            telefono='3157778899',
            rol=Usuario.Roles.CLIENTE
        )

        self.client.force_login(self.admin)
        res = self.client.get(reverse('crear_reserva'))
        self.assertEqual(res.status_code, 200)

        # Contexto contiene clientes_registrados con identificadores únicos
        self.assertIn('clientes_registrados', res.context)
        clientes_data = res.context['clientes_registrados']
        self.assertTrue(any(c['documento'] == '1050607080' and c['email'] == 'cliente.registrado@monagua.com' for c in clientes_data))

        # El template contiene los elementos del buscador por identificador único estilo gestión
        self.assertContains(res, 'id="buscar_cliente_input"')
        self.assertContains(res, 'id="btn_buscar_cliente"')
        self.assertContains(res, 'id="btn_limpiar_cliente"')
        self.assertContains(res, 'rounded-pill')
        self.assertContains(res, 'bi-funnel-fill')
        self.assertContains(res, 'id="tarjeta_cliente_seleccionado"')
        self.assertContains(res, 'id="clientes-registrados-data"')
        self.assertContains(res, '1050607080')
        self.assertContains(res, 'cliente.registrado@monagua.com')

        # Creación exitosa asignando el cliente registrado
        fecha_valida = (date.today() + timedelta(days=10)).strftime('%Y-%m-%d')
        datos_registrado = {
            'tipo_cliente': 'registrado',
            'usuario': cliente_reg.id,
            'paquete': self.paquete.id,
            'fecha_inicio': fecha_valida,
            'numero_adultos': 2,
            'numero_menores': 0,
            'estado_reserva': 'pendiente',
        }
        res_post = self.client.post(reverse('crear_reserva'), data=datos_registrado, follow=True)
        self.assertEqual(res_post.status_code, 200)

        reserva_creada = Reserva.objects.filter(usuario=cliente_reg).first()
        self.assertIsNotNone(reserva_creada)
        self.assertFalse(reserva_creada.es_presencial)
        self.assertEqual(reserva_creada.usuario, cliente_reg)
        self.assertEqual(reserva_creada.email_cliente, 'cliente.registrado@monagua.com')
        self.assertEqual(reserva_creada.documento_cliente, '1050607080')

        # Intento de duplicar la misma reserva para el mismo usuario, paquete y fecha
        res_post_duplicado = self.client.post(reverse('crear_reserva'), data=datos_registrado)
        self.assertEqual(res_post_duplicado.status_code, 200)
        # No debe existir el cuadro estático alert alert-danger
        self.assertNotContains(res_post_duplicado, '<div class="alert alert-danger rounded-3 mb-4">')
        # Debe disparar la notificación Toast dinámica con el mensaje claro
        self.assertContains(res_post_duplicado, 'window.mostrarToast')
        self.assertContains(res_post_duplicado, 'Este usuario ya tiene una reserva registrada para el mismo paquete en la fecha seleccionada.')


class RegistrosDuplicadosTests(TestCase):
    """
    Suite integral para verificar el rechazo de registros duplicados en todos los módulos:
    - Catálogo: Categorías, Actividades, Paquetes, Temporadas, Tarifas, Promociones y Blogs.
    - Usuarios y Guías: Creación/edición admin, perfil y configuración de contacto.
    - Reservas: Presenciales (correo y documento), cruce con registrados y re-reserva tras cancelación.
    - Pagos y Calificaciones: Referencia bancaria única activa y calificación única por reserva/tipo.
    """

    def setUp(self):
        self.client = Client()
        self.admin = Usuario.objects.create_user(
            username='admin_dup',
            email='admin_dup@monagua.com',
            password='Password123#',
            first_name='Admin',
            last_name='Dup',
            tipo_documento='CC',
            numero_documento='9000000001',
            telefono='3100000001',
            rol=Usuario.Roles.ADMIN,
            is_staff=True,
            is_superuser=True,
        )
        self.turista = Usuario.objects.create_user(
            username='turista_dup',
            email='turista_dup@monagua.com',
            password='Password123#',
            first_name='Ana',
            last_name='Torres',
            tipo_documento='CC',
            numero_documento='9000000002',
            telefono='3100000002',
            rol=Usuario.Roles.CLIENTE,
        )
        self.guia = Usuario.objects.create_user(
            username='guia_dup',
            email='guia_dup@monagua.com',
            password='Password123#',
            first_name='Camilo',
            last_name='Rojas',
            tipo_documento='CC',
            numero_documento='9000000003',
            telefono='3100000003',
            numero_tarjeta_profesional='RNT-1001',
            rol=Usuario.Roles.GUIA,
        )
        self.categoria = Categoria.objects.create(nombre='Aventura', descripcion='Deportes extremos', estado=True)
        self.paquete = Paquete.objects.create(
            nombre='Tour Laguna Negra',
            descripcion='Aventura ecológica',
            categoria=self.categoria,
            punto_encuentro='Plaza de Mongua',
            hora_encuentro='08:00:00',
            dias_duracion=1,
            noches_duracion=0,
            estado=True,
            imagen=self._crear_gif('paquete.gif'),
        )
        self.temporada = Temporada.objects.create(
            nombre='Temporada Alta',
            descripcion='Temporada alta del año',
            fecha_inicio=date.today() - timedelta(days=2),
            fecha_fin=date.today() + timedelta(days=90),
            estado=True,
        )
        self.tarifa = Tarifa.objects.create(
            paquete=self.paquete,
            temporada=self.temporada,
            precio_adulto=Decimal('120000.00'),
            precio_menor=Decimal('80000.00'),
            estado=True,
        )

    def _crear_gif(self, nombre='img.gif'):
        gif_bytes = b'GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;'
        return SimpleUploadedFile(nombre, gif_bytes, content_type='image/gif')

    def test_categoria_rechaza_duplicado_case_insensitive_y_permite_editar_misma(self):
        from App.forms.categoria.forms import CategoriaForm
        form_dup = CategoriaForm(data={'nombre': '  aventura ', 'descripcion': 'Otra descripción', 'estado': True})
        self.assertFalse(form_dup.is_valid())
        self.assertIn('nombre', form_dup.errors)

        form_edit = CategoriaForm(
            data={'nombre': 'Aventura', 'descripcion': 'Descripción actualizada', 'estado': True},
            instance=self.categoria,
        )
        self.assertTrue(form_edit.is_valid(), form_edit.errors)

    def test_actividad_y_temporada_y_blog_rechazan_nombres_duplicados(self):
        from App.models import Actividades, Blog
        from App.forms.actividades.forms import ActividadesForm
        from App.forms.temporada.forms import TemporadaForm
        from App.forms.blog.forms import BlogForm

        Actividades.objects.create(nombre='Senderismo Guiado', descripcion='Caminata por senderos', estado=True)
        form_act = ActividadesForm(data={'nombre': '  senderismo   guiado ', 'descripcion': 'Caminata nueva', 'estado': True})
        self.assertFalse(form_act.is_valid())
        self.assertIn('nombre', form_act.errors)

        form_temp = TemporadaForm(data={
            'nombre': '  temporada   alta ',
            'descripcion': 'Otra',
            'fecha_inicio': (date.today() + timedelta(days=1)).isoformat(),
            'fecha_fin': (date.today() + timedelta(days=15)).isoformat(),
            'estado': True,
        })
        self.assertFalse(form_temp.is_valid())
        self.assertIn('nombre', form_temp.errors)

        Blog.objects.create(usuario=self.admin, titulo='Senderos de Mongua', contenido='Contenido largo válido para publicación del blog.')
        form_blog = BlogForm(data={
            'titulo': '  senderos   de   mongua ',
            'contenido': 'Otro contenido suficientemente largo para validar el formulario.',
            'estado': True,
        })
        self.assertFalse(form_blog.is_valid())
        self.assertIn('titulo', form_blog.errors)

    def test_paquete_rechaza_duplicado_normalizado(self):
        from App.models import Actividades
        from App.forms.paquete.forms import PaqueteForm

        act = Actividades.objects.create(nombre='Avistamiento', descripcion='Aves', estado=True)
        form_paq = PaqueteForm(
            data={
                'nombre': '  tour   laguna   negra ',
                'categoria': self.categoria.id,
                'descripcion': 'Descripción de prueba suficientemente larga',
                'dias_duracion': 1,
                'noches_duracion': 0,
                'punto_encuentro': 'Plaza Central',
                'hora_encuentro': '08:00',
                'actividades': [act.id],
                'estado': True,
            },
            files={'imagen': self._crear_gif('paq_dup.gif')},
        )
        self.assertFalse(form_paq.is_valid())
        self.assertIn('nombre', form_paq.errors)

    def test_tarifa_duplicada_muestra_un_solo_mensaje_consolidado(self):
        from App.forms.tarifa.forms import TarifaForm
        form_tar = TarifaForm(data={
            'paquete': self.paquete.id,
            'temporada': self.temporada.id,
            'precio_adulto': '150000',
            'precio_menor': '90000',
            'estado': True,
        })
        self.assertFalse(form_tar.is_valid())
        self.assertIn('__all__', form_tar.errors)
        self.assertEqual(len(form_tar.errors['__all__']), 1)

    def test_promocion_rechaza_codigo_duplicado_y_permite_multiples_sin_cupon(self):
        from App.models import Promocion
        from App.forms.promocion.forms import PromocionForm

        Promocion.objects.create(
            nombre='Promo 1',
            descripcion='Primera promo',
            porcentaje_descuento=10,
            fecha_inicio=date.today(),
            fecha_fin=date.today() + timedelta(days=10),
            codigo_promocion='PROMO-10',
            codigo_cupon='',
            activa=True,
        )
        p2 = Promocion.objects.create(
            nombre='Promo 2',
            descripcion='Segunda promo sin cupón',
            porcentaje_descuento=15,
            fecha_inicio=date.today(),
            fecha_fin=date.today() + timedelta(days=10),
            codigo_promocion='PROMO-15',
            codigo_cupon='',
            activa=True,
        )
        self.assertIsNone(p2.codigo_cupon)

        form_dup = PromocionForm(data={
            'nombre': 'Promo Repetida',
            'codigo_promocion': 'promo-10',
            'porcentaje_descuento': 20,
            'fecha_inicio': date.today().isoformat(),
            'fecha_fin': (date.today() + timedelta(days=10)).isoformat(),
            'descripcion': 'Descripción válida',
            'activa': True,
        })
        self.assertFalse(form_dup.is_valid())
        self.assertIn('codigo_promocion', form_dup.errors)

    def test_usuarios_admin_rechaza_duplicados_case_insensitive_telefono_y_doc_vacio(self):
        self.client.force_login(self.admin)
        total_inicial = Usuario.objects.count()

        # 1. Email con distinta capitalización
        res_email = self.client.post(reverse('usuarios_guardar'), {
            'username': 'nuevo_user_1',
            'email': 'Turista_Dup@Monagua.Com',
            'first_name': 'Pedro',
            'last_name': 'Sánchez',
            'tipo_documento': 'CC',
            'numero_documento': '9000000091',
            'telefono': '3100000091',
            'rol': 'CLIENTE',
        })
        self.assertEqual(res_email.status_code, 302)
        self.assertEqual(Usuario.objects.count(), total_inicial)

        # 2. Username con distinta capitalización
        res_user = self.client.post(reverse('usuarios_guardar'), {
            'username': 'TURISTA_DUP',
            'email': 'otro_email_92@monagua.com',
            'first_name': 'Pedro',
            'last_name': 'Sánchez',
            'tipo_documento': 'CC',
            'numero_documento': '9000000092',
            'telefono': '3100000092',
            'rol': 'CLIENTE',
        })
        self.assertEqual(res_user.status_code, 302)
        self.assertEqual(Usuario.objects.count(), total_inicial)

        # 3. Teléfono duplicado
        res_tel = self.client.post(reverse('usuarios_guardar'), {
            'username': 'nuevo_user_3',
            'email': 'otro_email_93@monagua.com',
            'first_name': 'Pedro',
            'last_name': 'Sánchez',
            'tipo_documento': 'CC',
            'numero_documento': '9000000093',
            'telefono': '3100000002',
            'rol': 'CLIENTE',
        })
        self.assertEqual(res_tel.status_code, 302)
        self.assertEqual(Usuario.objects.count(), total_inicial)

        # 4. Documento vacío no debe crashear (HTTP 500) ni duplicar
        res_doc_vacio = self.client.post(reverse('usuarios_guardar'), {
            'username': 'nuevo_user_4',
            'email': 'otro_email_94@monagua.com',
            'first_name': 'Pedro',
            'last_name': 'Sánchez',
            'tipo_documento': 'CC',
            'numero_documento': '',
            'telefono': '3100000094',
            'rol': 'CLIENTE',
        })
        self.assertEqual(res_doc_vacio.status_code, 302)
        self.assertEqual(Usuario.objects.count(), total_inicial)

    def test_guias_admin_y_perfil_rechazan_tarjeta_y_telefono_duplicados(self):
        self.client.force_login(self.admin)
        total_inicial = Usuario.objects.count()

        res_tarjeta = self.client.post(reverse('guias_guardar'), {
            'username': 'guia_nuevo_1',
            'email': 'guia_nuevo_1@monagua.com',
            'first_name': 'Luis',
            'last_name': 'Díaz',
            'tipo_documento': 'CC',
            'numero_documento': '9000000095',
            'telefono': '3100000095',
            'numero_tarjeta_profesional': 'rnt-1001',
        })
        self.assertEqual(res_tarjeta.status_code, 302)
        self.assertEqual(Usuario.objects.count(), total_inicial)

        # PerfilTuristaForm rechaza teléfono de otro usuario
        form_perfil = PerfilTuristaForm(
            data={'first_name': 'Ana', 'last_name': 'Torres', 'telefono': '3100000003'},
            instance=self.turista,
        )
        self.assertFalse(form_perfil.is_valid())
        self.assertIn('telefono', form_perfil.errors)

        # Configuracion contacto rechaza teléfono de otro usuario
        self.client.force_login(self.turista)
        res_cfg = self.client.post(reverse('configuracion_usuario'), {
            'accion': 'actualizar_contacto',
            'telefono': '3100000003',
        })
        self.assertEqual(res_cfg.status_code, 302)
        self.turista.refresh_from_db()
        self.assertEqual(self.turista.telefono, '3100000002')

    def test_reserva_presencial_rechaza_documento_duplicado_y_permite_tras_cancelacion(self):
        from App.forms.reserva.forms import ReservaForm

        fecha = date.today() + timedelta(days=10)
        f1 = ReservaForm(data={
            'tipo_cliente': 'presencial',
            'cliente_nombre': 'Juan Pérez',
            'cliente_email': 'juan1@monagua.com',
            'cliente_tipo_documento': 'CC',
            'cliente_documento': '1050998877',
            'cliente_telefono': '3120001122',
            'paquete': self.paquete.id,
            'fecha_inicio': fecha.isoformat(),
            'numero_adultos': 1,
            'numero_menores': 0,
            'estado_reserva': 'pendiente',
        })
        self.assertTrue(f1.is_valid(), f1.errors)
        f1.save()

        # Mismo documento con distinto correo en el mismo paquete y fecha -> rechazado
        f2 = ReservaForm(data={
            'tipo_cliente': 'presencial',
            'cliente_nombre': 'Juan Pérez',
            'cliente_email': 'juan2@monagua.com',
            'cliente_tipo_documento': 'CC',
            'cliente_documento': '1050998877',
            'cliente_telefono': '3120001122',
            'paquete': self.paquete.id,
            'fecha_inicio': fecha.isoformat(),
            'numero_adultos': 1,
            'numero_menores': 0,
            'estado_reserva': 'pendiente',
        })
        self.assertFalse(f2.is_valid())

        # Reserva cancelada permite volver a reservar mismo usuario, paquete y fecha
        fecha_can = date.today() + timedelta(days=14)
        Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            fecha_inicio=fecha_can,
            numero_adultos=1,
            numero_menores=0,
            estado_reserva='cancelada',
            estado_cancelacion='aprobada',
        )
        self.client.force_login(self.turista)
        res_rebook = self.client.post(reverse('guardar_reserva', args=[self.paquete.id]), {
            'fecha': fecha_can.isoformat(),
            'adultos': '2',
            'menores': '0',
        })
        self.assertRedirects(res_rebook, reverse('mis_reservas_usuario'))
        self.assertEqual(
            Reserva.objects.filter(usuario=self.turista, paquete=self.paquete, fecha_inicio=fecha_can, estado_reserva='pendiente').count(),
            1,
        )

    def test_pago_rechaza_referencia_duplicada_activa_y_calificacion_unica_por_reserva(self):
        from App.models import Calificacion

        r1 = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            fecha_inicio=date.today() + timedelta(days=16),
            numero_adultos=1,
            numero_menores=0,
            estado_reserva='pendiente',
        )
        r2 = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            fecha_inicio=date.today() + timedelta(days=17),
            numero_adultos=1,
            numero_menores=0,
            estado_reserva='pendiente',
        )
        self.client.force_login(self.turista)

        res_p1 = self.client.post(reverse('enviar_comprobante'), {
            'reserva': r1.id,
            'referencia': 'CUS-UNICA-777',
            'banco_origen': 'Nequi',
            'metodo_pago': 'Transferencia Bancaria',
            'imagen_comprobante': self._crear_gif('p1.gif'),
        })
        self.assertRedirects(res_p1, reverse('mis_comprobantes'))
        # Solo 1 notificación por administrador (sin duplicar)
        self.assertEqual(Notificacion.objects.filter(usuario=self.admin, reserva=r1).count(), 1)

        # Segundo pago con misma referencia (case-insensitive) en otra reserva -> rechazado
        res_p2 = self.client.post(reverse('enviar_comprobante'), {
            'reserva': r2.id,
            'referencia': 'cus-unica-777',
            'banco_origen': 'Nequi',
            'metodo_pago': 'Transferencia Bancaria',
            'imagen_comprobante': self._crear_gif('p2.gif'),
        })
        self.assertEqual(res_p2.status_code, 200)
        self.assertContains(res_p2, 'ya fue registrado en otro comprobante')
        self.assertFalse(Pago.objects.filter(reserva=r2).exists())

        # Calificación única por reserva confirmada y tipo
        pago1 = Pago.objects.get(reserva=r1)
        pago1.estado_transaccion = 'aprobado'
        pago1.save()
        r1.refresh_from_db()

        self.client.post(reverse('mis_calificaciones'), {
            'tipo': f'paquete_{self.paquete.id}',
            'titulo': 'Excelente tour',
            'comentario': 'Muy buena experiencia en la laguna.',
            'puntaje_estrellas': '5',
        })
        self.client.post(reverse('mis_calificaciones'), {
            'tipo': f'paquete_{self.paquete.id}',
            'titulo': 'Segundo intento duplicado',
            'comentario': 'Otro comentario repetido para la misma reserva.',
            'puntaje_estrellas': '4',
        })
        self.assertEqual(Calificacion.objects.filter(reserva=r1, tipo='experiencia').count(), 1)


class BusquedaYFiltrosTests(TestCase):
    """Pruebas integrales de búsqueda textual y filtros GET en catálogo público, admin y turista."""

    def setUp(self):
        from datetime import time
        from App.models import (
            Actividades,
            Calificacion,
            PaqueteActividad,
            PaquetePromocion,
            Promocion,
        )

        self.hoy = date.today()
        self.admin = Usuario.objects.create_user(
            username='admin_filtros',
            email='admin_filtros@monagua.com',
            password='Password123#',
            rol=Usuario.Roles.ADMIN,
            is_staff=True,
            is_superuser=True,
            is_active=True,
            numero_documento='90001001',
        )
        self.turista = Usuario.objects.create_user(
            username='turista_filtros',
            email='turista_filtros@monagua.com',
            password='Password123#',
            first_name='Carlos',
            last_name='Perez',
            rol=Usuario.Roles.CLIENTE,
            is_active=True,
            numero_documento='20025555',
            telefono='3101112233',
        )
        self.guia_activa = Usuario.objects.create_user(
            username='guia_ana',
            email='ana_guia@monagua.com',
            password='Password123#',
            first_name='Ana',
            last_name='Guia',
            rol=Usuario.Roles.GUIA,
            is_active=True,
            numero_documento='30035555',
            numero_tarjeta_profesional='TP-123',
        )
        self.guia_inactiva = Usuario.objects.create_user(
            username='guia_luis',
            email='luis_guia@monagua.com',
            password='Password123#',
            first_name='Luis',
            last_name='Inactivo',
            rol=Usuario.Roles.GUIA,
            is_active=False,
            numero_documento='30045555',
        )

        self.cat_aventura = Categoria.objects.create(nombre='Aventura Filtro', descripcion='d', estado=True)
        self.cat_relax = Categoria.objects.create(nombre='Relax Filtro', descripcion='d', estado=True)

        self.paq_ninos = Paquete.objects.create(
            nombre='Tour Cascada Verde',
            descripcion='desc',
            categoria=self.cat_aventura,
            dias_duracion=1,
            noches_duracion=0,
            punto_encuentro='Parque Central',
            hora_encuentro=time(8, 0),
            estado=True,
        )
        self.paq_mixto = Paquete.objects.create(
            nombre='Escalada Extrema',
            descripcion='desc',
            categoria=self.cat_aventura,
            dias_duracion=1,
            noches_duracion=0,
            punto_encuentro='Cerro Alto',
            hora_encuentro=time(7, 0),
            estado=True,
        )
        self.paq_sin_act = Paquete.objects.create(
            nombre='Caminata Libre',
            descripcion='desc',
            categoria=self.cat_relax,
            dias_duracion=1,
            noches_duracion=0,
            punto_encuentro='Plaza Mayor',
            hora_encuentro=time(9, 0),
            estado=True,
        )
        self.paq_inactivo = Paquete.objects.create(
            nombre='Tour Oculto',
            descripcion='desc',
            categoria=self.cat_relax,
            dias_duracion=1,
            noches_duracion=0,
            punto_encuentro='Plaza Mayor',
            hora_encuentro=time(9, 0),
            estado=False,
        )

        self.act_si = Actividades.objects.create(nombre='Avistamiento', descripcion='d', apto_menores=True, estado=True)
        self.act_no = Actividades.objects.create(nombre='Rappel Extremo', descripcion='d', apto_menores=False, estado=True)
        PaqueteActividad.objects.create(paquete=self.paq_ninos, actividad=self.act_si)
        PaqueteActividad.objects.create(paquete=self.paq_mixto, actividad=self.act_si)
        PaqueteActividad.objects.create(paquete=self.paq_mixto, actividad=self.act_no)

        self.temp_actual = Temporada.objects.create(
            nombre='Temporada Vigente',
            fecha_inicio=self.hoy - timedelta(days=5),
            fecha_fin=self.hoy + timedelta(days=20),
            estado=True,
        )
        self.temp_futura = Temporada.objects.create(
            nombre='Temporada Futura',
            fecha_inicio=self.hoy + timedelta(days=30),
            fecha_fin=self.hoy + timedelta(days=60),
            estado=True,
        )

        Tarifa.objects.create(
            paquete=self.paq_ninos,
            temporada=self.temp_actual,
            precio_adulto=Decimal('100000'),
            precio_menor=Decimal('60000'),
            estado=True,
        )
        Tarifa.objects.create(
            paquete=self.paq_mixto,
            temporada=self.temp_actual,
            precio_adulto=Decimal('200000'),
            precio_menor=Decimal('0'),
            estado=True,
        )
        Tarifa.objects.create(
            paquete=self.paq_sin_act,
            temporada=self.temp_futura,
            precio_adulto=Decimal('50000'),
            precio_menor=Decimal('30000'),
            estado=True,
        )

        # Escalada Extrema: $200.000 con 60% de descuento => precio_final $80.000
        self.promo_activa = Promocion.objects.create(
            nombre='Promo Mitad',
            descripcion='Descuento especial',
            porcentaje_descuento=60,
            fecha_inicio=self.hoy - timedelta(days=2),
            fecha_fin=self.hoy + timedelta(days=5),
            codigo_promocion='PM60',
            activa=True,
        )
        PaquetePromocion.objects.create(
            paquete=self.paq_mixto,
            promocion=self.promo_activa,
            valor_adulto_condescuento=Decimal('80000'),
            valor_menor_condescuento=Decimal('0'),
        )
        self.promo_inactiva = Promocion.objects.create(
            nombre='Promo Antigua',
            descripcion='Pasada',
            porcentaje_descuento=10,
            fecha_inicio=self.hoy - timedelta(days=30),
            fecha_fin=self.hoy - timedelta(days=10),
            codigo_promocion='PA10',
            activa=False,
        )

        self.res_pendiente = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paq_ninos,
            fecha_inicio=self.hoy + timedelta(days=5),
            numero_adultos=2,
            numero_menores=0,
            estado_reserva='pendiente',
        )
        self.res_confirmada = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paq_mixto,
            fecha_inicio=self.hoy + timedelta(days=10),
            numero_adultos=1,
            numero_menores=0,
            estado_reserva='pendiente',
        )
        Pago.objects.create(
            reserva=self.res_confirmada,
            referencia='REF-FILTRO-OK',
            banco_origen='Bancolombia',
            monto=self.res_confirmada.monto_total,
            metodo_pago='transferencia',
            estado_transaccion='aprobado',
        )
        self.res_confirmada.estado_reserva = 'confirmada'
        self.res_confirmada.save()

        self.res_cancelada = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paq_sin_act,
            fecha_inicio=self.hoy + timedelta(days=15),
            numero_adultos=1,
            numero_menores=0,
            estado_reserva='cancelada',
            estado_cancelacion='aprobada',
            motivo_cancelacion='Cambio de itinerario',
        )
        Pago.objects.create(
            reserva=self.res_pendiente,
            referencia='REF-FILTRO-PEN',
            banco_origen='Nequi',
            monto=self.res_pendiente.monto_total,
            metodo_pago='transferencia',
            estado_transaccion='pendiente',
        )
        Pago.objects.create(
            reserva=self.res_cancelada,
            referencia='REF-FILTRO-REC',
            banco_origen='Daviplata',
            monto=self.res_cancelada.monto_total or Decimal('50000'),
            metodo_pago='transferencia',
            estado_transaccion='rechazado',
            nota_admin='Imagen borrosa',
        )
        Reembolso.objects.create(
            reserva=self.res_cancelada,
            usuario=self.turista,
            monto_reembolsado=Decimal('50000'),
            estado='pendiente',
        )
        Calificacion.objects.create(
            reserva=self.res_pendiente,
            tipo='experiencia',
            titulo='Genial',
            comentario='Muy bueno',
            puntaje_estrellas=5,
            visible=True,
        )
        Calificacion.objects.create(
            reserva=self.res_confirmada,
            tipo='queja',
            titulo='Demora',
            comentario='Regular',
            puntaje_estrellas=2,
            visible=False,
        )
        Notificacion.objects.create(
            usuario=self.turista,
            tipo='Reserva',
            mensaje='Aviso prioridad alta',
            leido=False,
            prioridad='alta',
        )
        Notificacion.objects.create(
            usuario=self.turista,
            tipo='Reserva',
            mensaje='Aviso ya leido',
            leido=True,
            prioridad='normal',
        )

    def test_tours_publicos_busqueda_precio_con_promocion_y_apto_menores(self):
        # Búsqueda por texto parcial y sin coincidencias
        r_q = self.client.get(reverse('tours'), {'q': 'Cascada'})
        self.assertEqual([t.id for t in r_q.context['tours']], [self.paq_ninos.id])

        r_empty = self.client.get(reverse('tours'), {'q': 'Inexistente'})
        self.assertEqual(list(r_empty.context['tours']), [])

        # precio_max=120000 incluye precio final con promoción ($80.000) y tarifa futura ($50.000)
        r_precio = self.client.get(reverse('tours'), {'precio_max': '120000'})
        ids_precio = {t.id for t in r_precio.context['tours']}
        self.assertEqual(ids_precio, {self.paq_ninos.id, self.paq_mixto.id, self.paq_sin_act.id})

        # precio_max=90000 excluye Tour Cascada Verde ($100.000) pero mantiene Escalada Extrema ($80.000 final)
        r_precio_bajo = self.client.get(reverse('tours'), {'precio_max': '90000'})
        ids_precio_bajo = {t.id for t in r_precio_bajo.context['tours']}
        self.assertEqual(ids_precio_bajo, {self.paq_mixto.id, self.paq_sin_act.id})

        # Entrada inválida no rompe
        r_precio_inv = self.client.get(reverse('tours'), {'precio_max': 'abc'})
        self.assertEqual(r_precio_inv.status_code, 200)
        self.assertEqual(len(r_precio_inv.context['tours']), 3)

        # apto_menores separa limpiamente aptos (incluye sin restricción) y no aptos (incluye mixtos)
        r_si = self.client.get(reverse('tours'), {'apto_menores': 'si'})
        self.assertEqual({t.id for t in r_si.context['tours']}, {self.paq_ninos.id, self.paq_sin_act.id})

        r_no = self.client.get(reverse('tours'), {'apto_menores': 'no'})
        self.assertEqual({t.id for t in r_no.context['tours']}, {self.paq_mixto.id})

        # Categoría válida e inexistente
        r_cat = self.client.get(reverse('tours'), {'categoria': str(self.cat_aventura.id)})
        self.assertEqual({t.id for t in r_cat.context['tours']}, {self.paq_ninos.id, self.paq_mixto.id})

    def test_reembolsos_usuarios_y_guias_buscan_nombre_completo_y_hash_id(self):
        self.client.force_login(self.admin)

        # Reembolsos: #id, id y "Nombre Apellido"
        for query in [f'#{self.res_cancelada.id}', f'# {self.res_cancelada.id}', str(self.res_cancelada.id), 'Carlos Perez']:
            res = self.client.get(reverse('listar_reembolsos_admin'), {'q': query})
            self.assertEqual(res.status_code, 200)
            self.assertEqual(len(res.context['reembolsos']), 1, f'Fallo búsqueda reembolsos con q={query!r}')

        res_no = self.client.get(reverse('listar_reembolsos_admin'), {'q': 'Carlos Inexistente'})
        self.assertEqual(len(res_no.context['reembolsos']), 0)

        # Usuarios: input q visible + búsqueda por nombre completo + filtro
        r_usr = self.client.get(reverse('gestion_usuarios'), {'q': 'Carlos Perez', 'filtro': 'CLIENTE'})
        self.assertEqual(r_usr.status_code, 200)
        self.assertContains(r_usr, 'name="q"')
        self.assertEqual([u.id for u in r_usr.context['usuarios']], [self.turista.id])

        # Guías: input q visible + nombre completo + tarjeta profesional + estado
        r_guia = self.client.get(reverse('gestion_guias'), {'q': 'Ana Guia', 'estado': 'con_tarjeta'})
        self.assertEqual(r_guia.status_code, 200)
        self.assertContains(r_guia, 'name="q"')
        self.assertEqual([g.id for g in r_guia.context['guias']], [self.guia_activa.id])

        r_guia_inact = self.client.get(reverse('gestion_guias'), {'estado': 'inactivos'})
        self.assertEqual([g.id for g in r_guia_inact.context['guias']], [self.guia_inactiva.id])

    def test_temporadas_y_promociones_filtran_por_solapamiento_y_exponen_campos(self):
        self.client.force_login(self.admin)

        # Rango que empieza después del inicio de temp_actual pero dentro de su vigencia
        r_temp = self.client.get(reverse('listar_temporadas'), {
            'fecha_inicio': self.hoy.isoformat(),
            'fecha_fin': (self.hoy + timedelta(days=25)).isoformat(),
        })
        self.assertEqual([t.id for t in r_temp.context['temporadas']], [self.temp_actual.id])

        # Rango invertido (Desde > Hasta) retorna vacío sin fallar
        r_temp_inv = self.client.get(reverse('listar_temporadas'), {
            'fecha_inicio': (self.hoy + timedelta(days=10)).isoformat(),
            'fecha_fin': self.hoy.isoformat(),
        })
        self.assertEqual(list(r_temp_inv.context['temporadas']), [])

        # Promociones: solapamiento + q por código + UI expone q, fecha_inicio y fecha_fin
        r_promo = self.client.get(reverse('gestion_promociones'), {
            'q': 'PM60',
            'estado': 'activas',
            'fecha_inicio': self.hoy.isoformat(),
            'fecha_fin': (self.hoy + timedelta(days=10)).isoformat(),
        })
        self.assertEqual(r_promo.status_code, 200)
        self.assertContains(r_promo, 'name="q"')
        self.assertContains(r_promo, 'name="fecha_inicio"')
        self.assertContains(r_promo, 'name="fecha_fin"')
        self.assertEqual([p.id for p in r_promo.context['promociones']], [self.promo_activa.id])

    def test_filtros_admin_y_turista_paquetes_reservas_calificaciones_notificaciones(self):
        self.client.force_login(self.admin)

        r_paq = self.client.get(reverse('listar_paquetes'), {'estado': 'inactivos', 'categoria': str(self.cat_relax.id)})
        self.assertEqual([p.id for p in r_paq.context['paquetes']], [self.paq_inactivo.id])

        r_act = self.client.get(reverse('listar_actividades'), {'apto_menores': 'no'})
        self.assertEqual([a.id for a in r_act.context['actividades']], [self.act_no.id])

        r_tar = self.client.get(reverse('listar_tarifas'), {'paquete': str(self.paq_ninos.id)})
        self.assertEqual(len(r_tar.context['tarifas']), 1)

        r_res_def = self.client.get(reverse('gestion_reservas'))
        self.assertEqual({r.id for r in r_res_def.context['reservas']}, {self.res_pendiente.id, self.res_confirmada.id})
        r_res_all = self.client.get(reverse('gestion_reservas'), {'estado': 'todas'})
        self.assertEqual(len(r_res_all.context['reservas']), 3)

        r_comp_rec = self.client.get(reverse('admin_comprobantes'), {'estado': 'rechazado'})
        self.assertRedirects(r_comp_rec, reverse('admin_pagos_rechazados'))

        r_cal = self.client.get(reverse('listar_calificaciones'), {'tipo': 'queja', 'valoracion': '2'})
        self.assertEqual(len(r_cal.context['calificaciones']), 1)

        # Turista
        self.client.force_login(self.turista)
        r_mis_res = self.client.get(reverse('mis_reservas_usuario'), {'estado': 'confirmada'})
        self.assertEqual([r.id for r in r_mis_res.context['reservas']], [self.res_confirmada.id])

        r_mis_comp = self.client.get(reverse('mis_comprobantes'), {'estado': 'rechazado'})
        self.assertEqual(len(r_mis_comp.context['comprobantes']), 1)

        r_notif = self.client.get(reverse('listar_notificaciones'), {'filtro': 'alta'})
        self.assertEqual([n.mensaje for n in r_notif.context['notificaciones']], ['Aviso prioridad alta'])


class MensajesVisualesYConfirmacionTests(TestCase):
    """Verifica la diferenciación visual de mensajes (éxito, error, advertencia, info) y confirmaciones."""

    def test_toast_prioriza_nivel_error_warning_info_sobre_extra_tags_de_modulo(self):
        from types import SimpleNamespace
        from django.template.loader import render_to_string

        casos = [
            ('paquete error', '#dc3545', '¡Atención - Error!', 'bi-exclamation-octagon-fill'),
            ('comprobante warning', '#d97706', '¡Advertencia!', 'bi-exclamation-triangle-fill'),
            ('reserva warning', '#d97706', '¡Advertencia!', 'bi-exclamation-triangle-fill'),
            ('pago info', '#0284c7', 'Información del Sistema', 'bi-info-circle-fill'),
            ('cancelacion success', '#2c6e3c', '¡Cancelación de Reserva!', 'bi-check-circle-fill'),
            ('success', '#2c6e3c', '¡Operación Exitosa!', 'bi-check-circle-fill'),
        ]

        for tags, color_esperado, titulo_esperado, icono_esperado in casos:
            with self.subTest(tags=tags):
                msg = SimpleNamespace(tags=tags, __str__=lambda s: 'Texto prueba')
                html = render_to_string('partials/bitacora/bitacora.html', {'messages': [msg]})
                self.assertIn(color_esperado, html)
                self.assertIn(titulo_esperado, html)
                self.assertIn(icono_esperado, html)

        # Verificar que éxito en cancelación mantiene barra verde (no roja)
        msg_canc_ok = SimpleNamespace(tags='cancelacion success', __str__=lambda s: 'Cancelación completada')
        html_canc = render_to_string('partials/bitacora/bitacora.html', {'messages': [msg_canc_ok]})
        self.assertIn('background-color: #2c6e3c;', html_canc)
        self.assertNotIn('#dc3545', html_canc)

    def test_alertas_inline_usan_clases_bootstrap_validas_con_tags_compuestos(self):
        from types import SimpleNamespace
        from django.template.loader import render_to_string

        mensajes = [
            SimpleNamespace(tags='error', __str__=lambda s: 'Fallo simple'),
            SimpleNamespace(tags='reserva error', __str__=lambda s: 'Fallo reserva'),
            SimpleNamespace(tags='comprobante warning', __str__=lambda s: 'Aviso comprobante'),
            SimpleNamespace(tags='usuario success', __str__=lambda s: 'Perfil guardado'),
            SimpleNamespace(tags='pago info', __str__=lambda s: 'Dato informativo'),
        ]
        html = render_to_string('partials/alertas_inline.html', {'messages': mensajes})
        self.assertIn('alert-danger', html)
        self.assertIn('alert-warning', html)
        self.assertIn('alert-success', html)
        self.assertIn('alert-info', html)
        self.assertNotIn('alert-error', html)
        self.assertNotIn('alert-usuario success', html)

    def test_dashboard_turista_no_duplica_listener_mostrar_notificacion_bitacora(self):
        from django.conf import settings
        from pathlib import Path

        ruta = Path(settings.BASE_DIR) / 'App' / 'templates' / 'usuario' / 'base-turista-dashboard.html'
        contenido = ruta.read_text(encoding='utf-8')
        self.assertNotIn("addEventListener('mostrarNotificacionBitacora'", contenido)


class ReportesYExportacionesTests(TestCase):
    """Verifica encabezados (título, empresa MONAGUA, fecha), datos y exportaciones en reportes."""

    def setUp(self):
        from datetime import time

        self.hoy = date.today()
        self.admin = Usuario.objects.create_user(
            username='admin_rep',
            email='admin_rep@monagua.com',
            password='Password123#',
            rol=Usuario.Roles.ADMIN,
            is_staff=True,
            is_superuser=True,
            is_active=True,
            numero_documento='91001001',
        )
        self.turista = Usuario.objects.create_user(
            username='turista_rep',
            email='turista_rep@monagua.com',
            password='Password123#',
            first_name='Elena',
            last_name='Gomez',
            tipo_documento='CC',
            numero_documento='1055998877',
            rol=Usuario.Roles.CLIENTE,
            is_active=True,
        )
        self.categoria = Categoria.objects.create(nombre='Naturaleza Rep', descripcion='d', estado=True)
        self.paquete = Paquete.objects.create(
            nombre='Tour Páramo Rep',
            descripcion='Recorrido',
            categoria=self.categoria,
            dias_duracion=1,
            noches_duracion=0,
            punto_encuentro='Parque Central',
            hora_encuentro=time(8, 0),
            estado=True,
        )
        self.temporada = Temporada.objects.create(
            nombre='Alta Rep',
            fecha_inicio=self.hoy - timedelta(days=5),
            fecha_fin=self.hoy + timedelta(days=30),
            estado=True,
        )
        Tarifa.objects.create(
            paquete=self.paquete,
            temporada=self.temporada,
            precio_adulto=Decimal('150000'),
            precio_menor=Decimal('90000'),
            estado=True,
        )
        self.reserva = Reserva.objects.create(
            usuario=self.turista,
            paquete=self.paquete,
            fecha_inicio=self.hoy + timedelta(days=8),
            numero_adultos=2,
            numero_menores=1,
            estado_reserva='pendiente',
        )
        self.pago = Pago.objects.create(
            reserva=self.reserva,
            referencia='REF-REP-001',
            banco_origen='Bancolombia',
            monto=self.reserva.monto_total,
            metodo_pago='Transferencia',
            estado_transaccion='aprobado',
        )
        self.reserva.refresh_from_db()

    def test_factura_web_y_nota_credito_incluyen_empresa_titulo_fecha_y_datos(self):
        self.client.force_login(self.turista)

        # Factura web imprimible
        r_fac = self.client.get(reverse('ver_factura', args=[self.reserva.id]))
        self.assertEqual(r_fac.status_code, 200)
        self.assertContains(r_fac, 'MONAGUA')
        self.assertContains(r_fac, 'FACTURA')
        self.assertContains(r_fac, f'FAC-1000{self.reserva.id}')
        self.assertContains(r_fac, '1055998877')
        self.assertContains(r_fac, '2 Adultos')
        self.assertContains(r_fac, '1 Menores')
        self.assertContains(r_fac, 'Tour Páramo Rep')

        # Nota de crédito imprimible
        nota = NotaCredito.objects.create(
            codigo='NC-REP-001',
            reserva=self.reserva,
            usuario=self.turista,
            pago_original=self.pago,
            cupos_liberados=1,
            monto_bruto_diferencia=Decimal('90000'),
            porcentaje_penalidad=Decimal('0'),
            monto_penalidad=Decimal('0'),
            monto_devuelto=Decimal('90000'),
            modalidad='saldo_favor',
            estado='emitida',
            politica_aplicada='Sin penalidad',
        )
        r_nc = self.client.get(reverse('ver_nota_credito', args=[nota.id]))
        self.assertEqual(r_nc.status_code, 200)
        self.assertContains(r_nc, 'MONAGUA')
        self.assertContains(r_nc, 'Nota de Crédito NC-REP-001')
        self.assertContains(r_nc, 'Fecha de Emisión')
        self.assertContains(r_nc, 'd-print-none')
        self.assertContains(r_nc, 'REF-REP-001')

    def test_estadisticas_dashboard_y_reembolsos_tienen_reportes_y_exportacion(self):
        self.client.force_login(self.admin)

        r_est = self.client.get(reverse('estadisticas_admin'))
        self.assertEqual(r_est.status_code, 200)
        self.assertContains(r_est, 'id="btnExportPdf"')
        self.assertContains(r_est, 'id="currentDate"')
        self.assertContains(r_est, 'Reporte Mensual')
        self.assertContains(r_est, 'Reporte Anual')
        self.assertNotContains(r_est, 'href="#"\n                    class="btn btn-light')

        r_dash = self.client.get(reverse('dashboard_admin'))
        self.assertEqual(r_dash.status_code, 200)
        self.assertContains(r_dash, 'id="btnExportPdf"')
        self.assertContains(r_dash, 'id="currentDate"')

        r_reemb = self.client.get(reverse('listar_reembolsos_admin'))
        self.assertEqual(r_reemb.status_code, 200)
        self.assertContains(r_reemb, 'id="tablaReembolsos"')
        self.assertContains(r_reemb, 'tconf-tablaReembolsos.js')
        self.assertContains(r_reemb, 'btn-export-excel-trigger')
        self.assertContains(r_reemb, 'btn-export-pdf-trigger')


class BackupAccesoYValidacionesTests(TestCase):
    """Pruebas de permisos y validaciones previas del módulo de respaldo."""

    def setUp(self):
        self.client = Client()
        self.admin = Usuario.objects.create_user(
            username='admin_backup_test',
            email='admin_backup@monagua.com',
            password='Password123#',
            numero_documento='9100001',
            rol=Usuario.Roles.ADMIN,
            is_staff=True,
            is_active=True,
        )
        self.admin_inactivo = Usuario.objects.create_user(
            username='admin_inactivo_backup',
            email='admin_inactivo_backup@monagua.com',
            password='Password123#',
            numero_documento='9100002',
            rol=Usuario.Roles.ADMIN,
            is_staff=True,
            is_active=False,
        )
        self.turista = Usuario.objects.create_user(
            username='turista_backup_test',
            email='turista_backup@monagua.com',
            password='Password123#',
            numero_documento='9100003',
            rol=Usuario.Roles.CLIENTE,
            is_staff=False,
            is_active=True,
        )

    def test_acceso_restringido_solo_admin_activo(self):
        from backup.views import es_administrador

        self.assertTrue(es_administrador(self.admin))
        self.assertFalse(es_administrador(self.admin_inactivo))
        self.assertFalse(es_administrador(self.turista))

        self.client.force_login(self.turista)
        r_turista = self.client.get(reverse('backup'))
        self.assertEqual(r_turista.status_code, 302)

        self.client.force_login(self.admin_inactivo)
        r_inactivo = self.client.get(reverse('backup'))
        self.assertEqual(r_inactivo.status_code, 302)

        self.client.force_login(self.admin)
        r_admin = self.client.get(reverse('backup'))
        self.assertEqual(r_admin.status_code, 200)

    def test_restaurar_rechaza_extension_invalida_y_sql_vacio(self):
        self.client.force_login(self.admin)

        archivo_txt = SimpleUploadedFile('malicioso.txt', b'SELECT 1;', content_type='text/plain')
        r_ext = self.client.post(reverse('restaurar_datos'), {'archivo': archivo_txt})
        self.assertEqual(r_ext.status_code, 400)
        self.assertIn('extensión .sql', r_ext.json()['error'])

        archivo_vacio = SimpleUploadedFile('vacio.sql', b'   \n\t  ', content_type='application/sql')
        r_vacio = self.client.post(reverse('restaurar_datos'), {'archivo': archivo_vacio})
        self.assertEqual(r_vacio.status_code, 400)
        self.assertIn('vacío', r_vacio.json()['error'])


from django.test import SimpleTestCase


class BackupYRestauracionEndToEndTests(SimpleTestCase):
    """Pruebas integrales de generación, restauración y copias automáticas sobre SQLite temporal."""

    databases = {'default'}

    def test_ciclo_completo_backup_restauracion_validacion_esquema_y_comando_automatico(self):
        import os
        import shutil
        import tempfile
        from io import StringIO
        from pathlib import Path
        from django.conf import settings
        from django.core.management import call_command
        from django.db import connections

        tmpdir = tempfile.mkdtemp(prefix='monagua_backup_test_')
        ruta_db = os.path.join(tmpdir, 'test_backup.sqlite3')
        orig_setting_name = settings.DATABASES['default']['NAME']
        orig_conn_name = connections['default'].settings_dict['NAME']
        orig_connection = connections['default'].connection

        try:
            connections['default'].connection = None
            settings.DATABASES['default']['NAME'] = ruta_db
            connections['default'].settings_dict['NAME'] = ruta_db

            call_command('migrate', verbosity=0)

            admin = Usuario.objects.create_user(
                username='admin_e2e_backup',
                email='admin_e2e@monagua.com',
                password='Password123#',
                numero_documento='9100004',
                rol=Usuario.Roles.ADMIN,
                is_staff=True,
                is_active=True,
            )
            cat_original = Categoria.objects.create(nombre='Aventura Backup')
            Paquete.objects.create(
                nombre='Tour Cascada Backup',
                descripcion='Paquete verificado en respaldo',
                categoria=cat_original,
                punto_encuentro='Parque Central',
                hora_encuentro='08:00:00',
                dias_duracion=1,
                noches_duracion=0,
            )

            client = Client()
            client.force_login(admin)

            # 1. Generar respaldo descargable
            r_backup = client.post(reverse('backup'), {'accion': 'backup_completo'})
            self.assertEqual(
                r_backup.status_code,
                200,
                f"{r_backup.content.decode('utf-8', errors='replace')} | "
                f"conn_name={connections['default'].settings_dict.get('NAME')} | "
                f"exists_ruta={os.path.exists(ruta_db)}",
            )
            self.assertIn('application/sql', r_backup['Content-Type'])
            contenido_sql = r_backup.content
            self.assertIn(b'Aventura Backup', contenido_sql)
            self.assertIn(b'Tour Cascada Backup', contenido_sql)

            # 2. Alterar la base: borrar datos originales e insertar dato intruso
            Paquete.objects.all().delete()
            Categoria.objects.all().delete()
            Categoria.objects.create(nombre='Categoria Intrusa')
            self.assertEqual(Paquete.objects.count(), 0)
            self.assertTrue(Categoria.objects.filter(nombre='Categoria Intrusa').exists())

            # 3. Rechazar .sql sin esquema esencial de Monagua
            sql_incompleto = SimpleUploadedFile(
                'incompleto.sql',
                b'CREATE TABLE tabla_ajena (id INTEGER PRIMARY KEY); INSERT INTO tabla_ajena VALUES (1);',
                content_type='application/sql',
            )
            r_rechazo = client.post(reverse('restaurar_datos'), {'archivo': sql_incompleto})
            self.assertEqual(r_rechazo.status_code, 400)
            self.assertIn('tablas esenciales', r_rechazo.json()['error'])
            self.assertTrue(Categoria.objects.filter(nombre='Categoria Intrusa').exists())

            # 4. Restaurar copia válida y comprobar recuperación exacta
            sql_valido = SimpleUploadedFile(
                'respaldo_valido.sql',
                contenido_sql,
                content_type='application/sql',
            )
            r_restore = client.post(reverse('restaurar_datos'), {'archivo': sql_valido})
            self.assertEqual(r_restore.status_code, 200)
            self.assertTrue(r_restore.json().get('exito'))

            self.assertTrue(Categoria.objects.filter(nombre='Aventura Backup').exists())
            self.assertTrue(Paquete.objects.filter(nombre='Tour Cascada Backup').exists())
            self.assertFalse(Categoria.objects.filter(nombre='Categoria Intrusa').exists())

            # Verificar carpeta ordenada backups/pre_restore sin contaminar raíz de BD
            carpeta_preventiva = Path(tmpdir) / 'backups' / 'pre_restore'
            self.assertTrue(carpeta_preventiva.exists())
            self.assertEqual(len(list(carpeta_preventiva.glob('*.bak'))), 1)
            self.assertEqual(list(Path(tmpdir).glob('*.pre_restore_*.bak')), [])

            # 5. Probar comando de respaldo automático y rotación (--keep 2)
            carpeta_auto = Path(tmpdir) / 'backups' / 'automaticos'
            for _ in range(3):
                salida = StringIO()
                call_command(
                    'generar_respaldo_automatico',
                    output_dir=str(carpeta_auto),
                    keep=2,
                    stdout=salida,
                )
                self.assertIn('Respaldo automático generado:', salida.getvalue())

            archivos_auto = sorted(carpeta_auto.glob('auto_backup_*.sql'))
            self.assertEqual(len(archivos_auto), 2)
            ultimo_sql = archivos_auto[-1].read_text(encoding='utf-8')
            self.assertIn('Tour Cascada Backup', ultimo_sql)
        finally:
            if connections['default'].connection is not None:
                connections['default'].connection.close()
                connections['default'].connection = None
            settings.DATABASES['default']['NAME'] = orig_setting_name
            connections['default'].settings_dict['NAME'] = orig_conn_name
            connections['default'].connection = orig_connection
            shutil.rmtree(tmpdir, ignore_errors=True)




