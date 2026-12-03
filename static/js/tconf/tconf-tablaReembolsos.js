$(document).ready(function () {
    $('#tablaReembolsos').DataTable({
        order: [],
        autoWidth: false,
        columnDefs: [
            { orderable: false, targets: [5, 6] },
            { className: 'text-center', targets: [2, 3, 4, 5, 6] }
        ],
        dom: "<'row mb-3 align-items-center'<'d-none'B><'col-12 d-flex justify-content-end'f>>" +
             "<'row'<'col-sm-12'tr>>" +
             "<'row mt-3 align-items-center'<'col-md-5 text-center text-md-start'i><'col-md-7 d-flex justify-content-md-end justify-content-center'p>>",
        buttons: buildMonaguaExportButtons('Reembolsos Bancarios', 'reembolsos', true),
        language: {
            sProcessing:     "Procesando...",
            sLengthMenu:     "Mostrar _MENU_ registros",
            sZeroRecords: "<div class='text-center p-4 text-muted'><i class='bi bi-search fs-2 d-block mb-2 text-secondary'></i><span class='small fw-semibold'>No se encontraron reembolsos para tu búsqueda.</span></div>",
            sEmptyTable: "<div class='text-center p-4 text-muted'><i class='bi bi-cash-stack fs-2 d-block mb-2 text-secondary'></i><span class='small fw-semibold'>No se encontraron reembolsos registrados.</span></div>",
            sInfo:           "Mostrando registros del _START_ al _END_ de un total de _TOTAL_ registros",
            sInfoEmpty:      "Mostrando registros del 0 al 0 de un total de 0 registros",
            sInfoFiltered:   "(filtrado de un total de _MAX_ registros)",
            sSearch:         "Buscar:",
            sLoadingRecords: "Cargando...",
            oPaginate: {
                sFirst:    "Primero",
                sLast:     "Último",
                sNext:     "Siguiente",
                sPrevious: "Anterior"
            }
        },
        responsive: false,
        scrollX: false,
        scrollCollapse: false
    });
});

$(document).on('click', '.btn-export-excel-trigger', function (e) {
    e.preventDefault();
    $('.btn-export-excel-hidden').trigger('click');
});

$(document).on('click', '.btn-export-pdf-trigger', function (e) {
    e.preventDefault();
    $('.btn-export-pdf-hidden').trigger('click');
});

$(document).on('click', '.btn-export-print-trigger', function (e) {
    e.preventDefault();
    $('.btn-export-print-hidden').trigger('click');
});
