"""Panel: reclamos."""
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from appPrincipal import correos
from appPrincipal.decorators import admin_required
from appPrincipal.forms import ReclamoPanelForm
from appPrincipal.models import Reclamo
from appPrincipal.views.panel.filtros import filtrar_por_fechas


@admin_required
def admin_reclamos(request):
    query = request.GET.get('q', '')
    estado = request.GET.get('estado', '')
    canal = request.GET.get('canal', '')
    reclamos = Reclamo.objects.select_related('usuario').order_by('-fecha')

    if query:
        reclamos = reclamos.filter(
            Q(usuario__nombre__icontains=query) |
            Q(nombre_contacto__icontains=query) |
            Q(asunto__icontains=query) |
            Q(id__icontains=query)
        )

    if estado:
        reclamos = reclamos.filter(estado=estado)

    if canal in dict(Reclamo.CANALES):
        reclamos = reclamos.filter(canal=canal)

    reclamos, errores = filtrar_por_fechas(request, reclamos, 'fecha')

    paginator = Paginator(reclamos, 10)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    return render(request, 'admin_panel/reclamos.html', {
        'reclamos': page_obj,
        'page_obj': page_obj,
        'estado_seleccionado': estado,
        'canales': Reclamo.CANALES,
        'canal_seleccionado': canal,
        'errores': errores,
    })


@admin_required
def registrar_reclamo(request):
    form = ReclamoPanelForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        reclamo = Reclamo.objects.create(**form.cleaned_data)
        messages.success(request, f'Reclamo N.º {reclamo.id} registrado.')
        return redirect('admin_reclamos')
    return render(request, 'admin_panel/registrar_reclamo.html', {'form': form})


@admin_required
def responder_reclamo(request, reclamo_id):
    reclamo = get_object_or_404(Reclamo.objects.select_related('usuario', 'venta'), id=reclamo_id)
    error = ''
    if request.method == 'POST':
        respuesta = (request.POST.get('respuesta') or '').strip()
        if respuesta:
            reclamo.respuesta = respuesta
            reclamo.estado = 'Respondido'
            reclamo.fecha_respuesta = timezone.now()
            reclamo.save(update_fields=['respuesta', 'estado', 'fecha_respuesta'])
            correos.enviar_respuesta_reclamo(reclamo)
            return redirect('admin_reclamos')
        error = 'La respuesta no puede estar vacía.'
    return render(request, 'admin_panel/responder_reclamo.html', {
        'reclamo': reclamo,
        'error': error,
        'destinatario': correos.destinatario_reclamo(reclamo),
    })


@admin_required
def detalle_reclamo(request, reclamo_id):
    reclamo = get_object_or_404(Reclamo.objects.select_related('usuario', 'venta'), id=reclamo_id)
    return render(request, 'admin_panel/detalle_reclamo.html', {'reclamo': reclamo})
