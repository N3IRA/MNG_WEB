document.addEventListener('DOMContentLoaded', function () {
    const cards = Array.from(document.querySelectorAll('.tarjeta-tour'));
    const button = document.getElementById('btn-ver-mas-tours');
    const inputTour = document.getElementById('input-tour');
    const alertaNoExiste = document.getElementById('alerta-no-existe');

    const pageSize = 6;
    let visibleCount = pageSize;

    // Si hay filtros activos en la URL, mostrar todas las tarjetas
    const params = new URLSearchParams(window.location.search);
    const hayFiltros = params.has('q') || params.has('precio_max') || params.has('apto_menores') || params.has('categoria');

    if (hayFiltros) {
        visibleCount = cards.length;
        if (button) button.classList.add('d-none');
    }

    const applyVisibility = () => {
        if (!cards.length) return;
        cards.forEach((card, index) => {
            const shouldShow = index < visibleCount;
            card.classList.toggle('is-hidden', !shouldShow);
            card.style.display = shouldShow ? '' : 'none';
        });

        if (button) {
            if (visibleCount >= cards.length) {
                button.classList.add('d-none');
                button.innerHTML = '<i class="bi bi-check-circle me-2"></i>Mostrando todos';
            } else {
                button.classList.remove('d-none');
                button.innerHTML = '<i class="bi bi-chevron-down me-2"></i>Ver más';
            }
        }
    };

    if (cards.length && !hayFiltros) {
        cards.forEach((card, index) => {
            if (index >= pageSize) {
                card.classList.add('is-hidden');
                card.style.display = 'none';
            }
        });
    }

    if (button && cards.length) {
        button.addEventListener('click', function () {
            if (visibleCount + pageSize >= cards.length) {
                visibleCount = cards.length;
            } else {
                visibleCount += pageSize;
            }

            applyVisibility();
        });
    }

    // Búsqueda instantánea en cliente y alerta #alerta-no-existe
    if (inputTour) {
        const filtrarEnVivo = () => {
            const valorEscrito = (inputTour.value || '').toLowerCase().trim();
            if (!valorEscrito) {
                if (alertaNoExiste) alertaNoExiste.style.display = 'none';
                inputTour.classList.remove('is-invalid');
                applyVisibility();
                return;
            }

            let coincidencias = 0;
            cards.forEach((card) => {
                const nombreTour = (card.getAttribute('data-nombre') || card.innerText || '').toLowerCase();
                if (nombreTour.includes(valorEscrito)) {
                    card.classList.remove('is-hidden');
                    card.style.display = '';
                    coincidencias++;
                } else {
                    card.classList.add('is-hidden');
                    card.style.display = 'none';
                }
            });

            if (button) {
                button.classList.add('d-none');
            }

            if (coincidencias === 0) {
                if (alertaNoExiste) alertaNoExiste.style.display = 'block';
                inputTour.classList.add('is-invalid');
            } else {
                if (alertaNoExiste) alertaNoExiste.style.display = 'none';
                inputTour.classList.remove('is-invalid');
            }
        };

        inputTour.addEventListener('input', filtrarEnVivo);
    }

    applyVisibility();
});
