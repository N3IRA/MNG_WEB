/**
 * realtime_validation.js - Módulo de validación y protección de envío para el registro Monagua.
 * - Limpia automáticamente los errores previos del servidor al modificar cualquier campo.
 * - Valida longitud mínima y coincidencia de contraseñas antes de bloquear el envío.
 * - Verifica errores activos visibles (HTMX o campos sin corregir) con feedback claro vía Toast.
 * - Previene envíos múltiples accidentales (doble clic) y restaura estado en navegación atrás (bfcache).
 */

document.addEventListener('DOMContentLoaded', function () {
  const form = document.getElementById('formularioRegistro');
  const btnSubmit = document.getElementById('btnRegistrarse');
  const pass1 = document.getElementById('pass1');
  const pass2 = document.getElementById('pass2');
  let enviando = false;
  let safetyTimer = null;

  if (!form) return;

  function restaurarBoton() {
    enviando = false;
    if (safetyTimer) {
      clearTimeout(safetyTimer);
      safetyTimer = null;
    }
    if (btnSubmit) {
      btnSubmit.disabled = false;
      btnSubmit.classList.remove('disabled');
      btnSubmit.style.pointerEvents = 'auto';
      btnSubmit.innerHTML = 'Crear Cuenta';
    }
  }

  function notificarError(titulo, mensaje) {
    if (typeof window.mostrarToast === 'function') {
      window.mostrarToast('error', titulo, mensaje, 5000);
    }
  }

  function enfocarCampo(campo) {
    if (!campo) return;
    try {
      campo.scrollIntoView({ behavior: 'smooth', block: 'center' });
    } catch (_) {
      // Ignorar si el navegador no soporta scroll suave
    }
    campo.focus();
  }

  /**
   * Limpia los errores renderizados por Django (data-server-error="true")
   * en cuanto el usuario edita el campo correspondiente, evitando que el
   * formulario quede bloqueado permanentemente tras un primer intento fallido.
   */
  function limpiarErroresDeCampo(target) {
    if (!target || !target.matches('input, select, textarea')) return;

    target.classList.remove('is-invalid');
    if (typeof target.setCustomValidity === 'function') {
      target.setCustomValidity('');
    }

    // Si el usuario modifica cualquiera de las contraseñas, limpiar errores previos de ambas
    if (target.id === 'pass1' || target.id === 'pass2') {
      if (pass1) pass1.classList.remove('is-invalid');
      if (pass2) pass2.classList.remove('is-invalid');
      const seccionPass = target.closest('.mb-3');
      if (seccionPass) {
        seccionPass.querySelectorAll('[data-server-error="true"]').forEach(function (el) {
          el.remove();
        });
      }
      return;
    }

    // Si modifica ubicación geográfica, limpiar el error grupal
    if (target.id === 'id_pais' || target.id === 'id_departamento' || target.id === 'id_ciudad') {
      const seccionGeo = target.closest('.mb-3');
      if (seccionGeo) {
        seccionGeo.querySelectorAll('select').forEach(function (sel) {
          sel.classList.remove('is-invalid');
        });
        seccionGeo.querySelectorAll('[data-server-error="true"]').forEach(function (el) {
          el.remove();
        });
      }
      return;
    }

    // Buscar el contenedor más cercano del campo (columna o bloque)
    const contenedorCampo =
      target.closest('.col-sm-6, .col-md-4, .mt-3') || target.closest('.mb-3');
    if (contenedorCampo) {
      contenedorCampo.querySelectorAll('[data-server-error="true"]').forEach(function (el) {
        el.remove();
      });
    }
  }

  // Limpiar errores del servidor al escribir o cambiar selección
  form.addEventListener('input', function (e) {
    limpiarErroresDeCampo(e.target);
  });

  form.addEventListener('change', function (e) {
    limpiarErroresDeCampo(e.target);
  });

  // Cuando HTMX actualiza un feedback, sincronizar el borde is-invalid del input asociado
  form.addEventListener('htmx:afterSwap', function (e) {
    const feedbackEl = e.target;
    if (!feedbackEl || !feedbackEl.id) return;
    const contenedor =
      feedbackEl.closest('.col-sm-6, .col-md-4') || feedbackEl.closest('.mb-3');
    const input = contenedor ? contenedor.querySelector('input, select') : null;
    if (!input) return;

    const tieneError = Boolean(feedbackEl.querySelector('.invalid-feedback'));
    input.classList.toggle('is-invalid', tieneError);
  });

  // Restaurar el botón si el usuario regresa mediante caché del navegador (bfcache)
  window.addEventListener('pageshow', function (event) {
    if (event.persisted || enviando) {
      restaurarBoton();
    }
  });

  form.addEventListener('submit', function (e) {
    // 0. Si ya se está enviando la petición, abortar de inmediato cualquier clic posterior
    if (enviando) {
      e.preventDefault();
      e.stopPropagation();
      return false;
    }

    // 1. Validación de contraseñas en cliente (nivel medio mínimo y coincidencia)
    if (pass1 && pass2) {
      if (pass1.value.length < 8) {
        e.preventDefault();
        e.stopPropagation();
        pass1.classList.add('is-invalid');
        notificarError(
          'Contraseña muy corta',
          'La contraseña debe tener al menos 8 caracteres para garantizar su seguridad.'
        );
        enfocarCampo(pass1);
        return false;
      }

      const tiposCumplidos =
        (/[A-Z]/.test(pass1.value) ? 1 : 0) +
        (/[a-z]/.test(pass1.value) ? 1 : 0) +
        (/[0-9]/.test(pass1.value) ? 1 : 0) +
        (/[@$!%*?&._\-#]/.test(pass1.value) ? 1 : 0);

      if (tiposCumplidos < 2) {
        e.preventDefault();
        e.stopPropagation();
        pass1.classList.add('is-invalid');
        notificarError(
          'Contraseña muy débil',
          'Tu contraseña debe alcanzar al menos nivel Normal: combina al menos 2 tipos de caracteres (mayúsculas, minúsculas, números o símbolos).'
        );
        enfocarCampo(pass1);
        return false;
      }

      if (pass1.value !== pass2.value) {
        e.preventDefault();
        e.stopPropagation();
        pass2.classList.add('is-invalid');
        notificarError(
          'Contraseñas no coinciden',
          'Las contraseñas ingresadas no coinciden. Por favor verifícalas antes de continuar.'
        );
        enfocarCampo(pass2);
        return false;
      }
    }

    // 2. Verificar la validez de inputs HTML5 estándar
    if (!form.checkValidity()) {
      e.preventDefault();
      form.reportValidity();
      return false;
    }

    // 3. Prevenir envío únicamente si existen errores visibles activos (ej. HTMX o campos sin corregir)
    const invalidFeedbacks = Array.from(
      form.querySelectorAll('.invalid-feedback.d-block')
    ).filter(function (fb) {
      return fb.offsetParent !== null && fb.textContent.trim().length > 0;
    });

    if (invalidFeedbacks.length > 0) {
      e.preventDefault();
      e.stopPropagation();
      const primerError = invalidFeedbacks[0];
      const contenedor =
        primerError.closest('.col-sm-6, .col-md-4, .mt-3') ||
        primerError.closest('.mb-3');
      const campoAsociado = contenedor
        ? contenedor.querySelector('input:not([type="hidden"]), select, textarea')
        : null;

      notificarError('Revisa el formulario', primerError.textContent.trim());
      enfocarCampo(campoAsociado);
      return false;
    }

    // 4. Activar bloqueo de envío múltiple
    enviando = true;

    if (btnSubmit) {
      // Usar setTimeout para permitir que el evento de submit termine su propagación en el navegador
      setTimeout(function () {
        if (!enviando) return;
        btnSubmit.disabled = true;
        btnSubmit.classList.add('disabled');
        btnSubmit.style.pointerEvents = 'none';
        btnSubmit.innerHTML = `
          <span class="spinner-border spinner-border-sm me-2" role="status" aria-hidden="true"></span>
          <span>Generando código de seguridad...</span>
        `;
      }, 0);
    }

    // 5. Temporizador de seguridad (15s): si la navegación no ocurre por error de red, restaurar el botón
    safetyTimer = setTimeout(restaurarBoton, 15000);
  });
});
