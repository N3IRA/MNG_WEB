from App.models import Tarifa, Paquete, Temporada
from django import forms
from django.core.exceptions import ValidationError
from django.forms import ModelForm


class TarifaForm(ModelForm):
    """Formulario para crear y editar tarifas asociadas a un paquete y temporada."""

    class Meta:
        model = Tarifa
        fields = ['paquete', 'temporada', 'precio_adulto', 'precio_menor', 'estado']
        widgets = {
            'paquete': forms.Select(attrs={'class': 'form-select'}),
            'temporada': forms.Select(attrs={'class': 'form-select'}),
            'precio_adulto': forms.NumberInput(attrs={'class': 'form-control', 'min': '0', 'placeholder': 'Ej. 50000'}),
            'precio_menor': forms.NumberInput(attrs={'class': 'form-control', 'min': '0', 'placeholder': 'Ej. 35000'}),
            'estado': forms.CheckboxInput(attrs={'class': 'form-check-input', 'role': 'switch'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            self.fields.pop('estado', None)
        self.fields['paquete'].queryset = Paquete.objects.all()
        self.fields['temporada'].queryset = Temporada.objects.all()

    def clean_paquete(self):
        paquete = self.cleaned_data.get('paquete')
        if not paquete:
            raise ValidationError("Debes seleccionar un paquete turístico.")
        if not paquete.estado:
            raise ValidationError("No puedes configurar tarifas para un paquete inactivo.")
        return paquete

    def clean_temporada(self):
        temporada = self.cleaned_data.get('temporada')
        if not temporada:
            raise ValidationError("Debes seleccionar una temporada válida.")
        return temporada

    def clean_precio_adulto(self):
        precio = self.cleaned_data.get('precio_adulto')
        if precio is None or precio <= 0:
            raise ValidationError("El precio para adulto debe ser un valor estrictamente mayor a 0.")
        if precio > 50000000:
            raise ValidationError("El precio para adulto supera el valor máximo permitido.")
        return precio

    def clean_precio_menor(self):
        precio = self.cleaned_data.get('precio_menor')
        if precio is None or precio < 0:
            raise ValidationError("El precio para menor no puede ser un valor negativo.")
        if precio > 50000000:
            raise ValidationError("El precio para menor supera el valor máximo permitido.")
        return precio

    def clean(self):
        cleaned_data = super().clean()
        paquete = cleaned_data.get('paquete')
        temporada = cleaned_data.get('temporada')

        if paquete and temporada:
            qs = Tarifa.objects.filter(paquete=paquete, temporada=temporada)
            if self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise ValidationError("Ya existe una tarifa configurada para este paquete en la temporada seleccionada.")

        return cleaned_data

    def validate_unique(self):
        super().validate_unique()
        if self._errors and forms.forms.NON_FIELD_ERRORS in self._errors:
            mensajes_unicos = []
            ya_existe_tarifa = False
            for err in self._errors[forms.forms.NON_FIELD_ERRORS]:
                texto_err = str(err)
                if 'Ya existe un/a Tarifa con este/a' in texto_err or 'Ya existe una tarifa configurada' in texto_err:
                    if not ya_existe_tarifa:
                        mensajes_unicos.append("Ya existe una tarifa configurada para este paquete en la temporada seleccionada.")
                        ya_existe_tarifa = True
                else:
                    if texto_err not in mensajes_unicos:
                        mensajes_unicos.append(texto_err)
            self._errors[forms.forms.NON_FIELD_ERRORS] = self.error_class(mensajes_unicos)

