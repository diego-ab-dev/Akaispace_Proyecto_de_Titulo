"""Tests."""
from datetime import timedelta

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils.timezone import now

from .models import Producto, Usuario


def _urls_con_admin_de_django():
    from django.contrib import admin
    from django.urls import path
    from Akaispace.urls import urlpatterns as urls_del_sitio
    return [path('admin/', admin.site.urls), *urls_del_sitio]


urlpatterns = _urls_con_admin_de_django()


@override_settings(DEBUG=True)
class SeedDemoTests(TestCase):
    def test_carga_productos_y_usuarios(self):
        call_command('seed_demo', verbosity=0)
        self.assertEqual(Producto.objects.count(), 6)
        admin = Usuario.objects.get(email='admin@gmail.com')
        self.assertTrue(admin.is_staff)
        self.assertTrue(admin.check_password('Akaispace-Admin-2026'))
        self.assertFalse(Usuario.objects.get(email='user@gmail.com').is_staff)

    def test_es_idempotente(self):
        call_command('seed_demo', verbosity=0)
        call_command('seed_demo', verbosity=0)
        self.assertEqual(Usuario.objects.count(), 2)
        self.assertEqual(Producto.objects.count(), 6)


@override_settings(MEDIA_ROOT=__import__('tempfile').mkdtemp())
class SeedCatalogoTests(TestCase):
    def csv(self, *filas):
        import tempfile
        encabezado = 'codigo_de_barra,nombre,categoria,plataforma,genero,precio,costo,stock,stock_critico,descripcion\n'
        archivo = tempfile.NamedTemporaryFile('w', suffix='.csv', encoding='utf-8', delete=False)
        archivo.write(encabezado + ''.join(fila + '\n' for fila in filas))
        archivo.close()
        return archivo.name

    def test_carga_el_catalogo_completo_con_imagen_generica(self):
        import csv
        from .management.commands.seed_catalogo import FIXTURES_DIR
        with open(FIXTURES_DIR / 'catalogo.csv', encoding='utf-8') as archivo:
            total = sum(1 for _ in csv.DictReader(archivo))
        call_command('seed_catalogo', verbosity=0)
        self.assertEqual(Producto.objects.count(), total)
        self.assertGreaterEqual(total, 100)
        for producto in Producto.objects.select_related('categoria'):
            if producto.categoria.requiere_plataforma:
                self.assertIsNotNone(producto.plataforma_id, producto.nombre)
            if producto.categoria.requiere_genero:
                self.assertIsNotNone(producto.genero_id, producto.nombre)
        elden = Producto.objects.get(codigo_de_barra='2000000000015')
        self.assertEqual(elden.imagen_principal.name, 'productos/generico_videojuegos.png')
        from django.core.files.storage import default_storage
        self.assertTrue(default_storage.exists('productos/generico_funko_pop.png'))

    def test_es_idempotente_y_no_toca_precio_ni_stock(self):
        from .models import ImagenProducto
        archivo = self.csv('2000000000015,Elden Ring,Videojuegos,ps5,RPG,39990,25000,10,5,RPG')
        call_command('seed_catalogo', archivo=archivo, verbosity=0)
        Producto.objects.filter(codigo_de_barra='2000000000015').update(stock=3, precio=35990)
        archivo = self.csv('2000000000015,Elden Ring GOTY,Videojuegos,ps5,Acción,39990,25000,10,5,RPG')
        call_command('seed_catalogo', archivo=archivo, verbosity=0)
        producto = Producto.objects.get(codigo_de_barra='2000000000015')
        self.assertEqual((producto.nombre, producto.genero.nombre), ('Elden Ring GOTY', 'Acción'))
        self.assertEqual((producto.stock, producto.precio), (3, 35990))
        self.assertEqual(Producto.objects.count(), 1)
        self.assertEqual(ImagenProducto.objects.filter(producto=producto).count(), 1)

    def test_respeta_productos_eliminados_e_imagenes_propias(self):
        from .models import ImagenProducto
        archivo = self.csv('2000000000015,Elden Ring,Videojuegos,ps5,RPG,39990,,10,5,',
                           '2000000000022,Tekken 8,Videojuegos,ps5,Acción,44990,,10,5,')
        call_command('seed_catalogo', archivo=archivo, verbosity=0)
        Producto.objects.get(codigo_de_barra='2000000000015').delete()
        tekken = Producto.objects.get(codigo_de_barra='2000000000022')
        tekken.imagenes_producto.all().delete()
        ImagenProducto.objects.create(producto=tekken, imagen='productos/tekken.png', es_principal=True)
        call_command('seed_catalogo', archivo=archivo, verbosity=0)
        self.assertFalse(Producto.objects.filter(codigo_de_barra='2000000000015').exists())
        self.assertEqual([i.imagen.name for i in tekken.imagenes_producto.all()], ['productos/tekken.png'])

    def test_una_fila_con_error_no_carga_nada(self):
        from django.core.management.base import CommandError
        archivo = self.csv('2000000000015,Elden Ring,Videojuegos,ps5,RPG,39990,,10,5,',
                           '2000000000022,Juego sin plataforma,Videojuegos,,RPG,19990,,10,5,',
                           '2000000000039,Otro,Videojuegos,ps9,RPG,19990,,10,5,')
        with self.assertRaises(CommandError) as contexto:
            call_command('seed_catalogo', archivo=archivo, verbosity=0)
        self.assertIn('Fila 3', str(contexto.exception))
        self.assertIn("plataforma 'ps9'", str(contexto.exception))
        self.assertFalse(Producto.objects.exists())


class RutTests(TestCase):
    def test_rut_valido_se_normaliza(self):
        from .forms import normalizar_rut
        self.assertEqual(normalizar_rut('12343455-2'), '12.343.455-2')
        self.assertEqual(normalizar_rut('12.343.455-2'), '12.343.455-2')
        self.assertEqual(normalizar_rut('75292177-6'), '75.292.177-6')
        self.assertEqual(normalizar_rut('1.000.005-k'), '1.000.005-K')

    def test_rut_invalido_lanza_error(self):
        from django.core.exceptions import ValidationError
        from .forms import normalizar_rut
        for rut in ['12.343.455-3', 'abc-1', '', '1-9', '123456789012-3']:
            with self.assertRaises(ValidationError, msg=rut):
                normalizar_rut(rut)


class RegisterTests(TestCase):
    datos = {
        'rut': '12343455-2', 'nombre': 'Juan Perez', 'telefono': '+56 9 12345678',
        'email': 'juan@example.com', 'contraseña': 'Akaispace-2026!', 'confirmar_contraseña': 'Akaispace-2026!', 'direccion': 'Calle 123',
        'region': 'LOS RIOS', 'ciudad': 'Valdivia', 'declaracion_edad': 'mayor_18',
        'acepta_privacidad': 'on', 'autoriza_datos_navegacion': 'on',
    }

    def test_registro_valido_guarda_consentimientos_y_rut_normalizado_e_inicia_sesion(self):
        from .constants import POLITICA_PRIVACIDAD_VERSION
        respuesta = self.client.post('/register/', self.datos).json()
        self.assertTrue(respuesta['success'])
        self.assertEqual(respuesta['redirect'], '/')
        usuario = Usuario.objects.get(email='juan@example.com')
        self.assertEqual(usuario.rut, '12.343.455-2')
        self.assertEqual(usuario.declaracion_edad, Usuario.MAYOR_18)
        self.assertIsNotNone(usuario.privacidad_aceptada_en)
        self.assertIsNotNone(usuario.datos_navegacion_autorizados_en)
        self.assertEqual(usuario.privacidad_version, POLITICA_PRIVACIDAD_VERSION)
        self.assertEqual(int(self.client.session['_auth_user_id']), usuario.pk)
        self.assertRedirects(self.client.get('/register/'), '/', fetch_redirect_response=False)

    def test_sin_aceptar_la_politica_no_se_crea_la_cuenta(self):
        datos = {k: v for k, v in self.datos.items() if k != 'acepta_privacidad'}
        respuesta = self.client.post('/register/', datos).json()
        self.assertFalse(respuesta['success'])
        self.assertIn('Política de Privacidad', respuesta['message'])
        self.assertFalse(Usuario.objects.exists())

    def test_la_declaracion_de_edad_es_obligatoria(self):
        for valor in [None, 'menor_sin_permiso']:
            datos = {k: v for k, v in self.datos.items() if k != 'declaracion_edad'}
            if valor:
                datos['declaracion_edad'] = valor
            respuesta = self.client.post('/register/', datos).json()
            self.assertFalse(respuesta['success'], valor)
        self.assertFalse(Usuario.objects.exists())
        datos = {**self.datos, 'declaracion_edad': 'autorizacion_tutor'}
        self.assertTrue(self.client.post('/register/', datos).json()['success'])
        self.assertEqual(Usuario.objects.get().declaracion_edad, Usuario.AUTORIZACION_TUTOR)

    def test_autorizar_datos_de_navegacion_es_opcional(self):
        datos = {k: v for k, v in self.datos.items() if k != 'autoriza_datos_navegacion'}
        self.assertTrue(self.client.post('/register/', datos).json()['success'])
        usuario = Usuario.objects.get(email='juan@example.com')
        self.assertIsNotNone(usuario.privacidad_aceptada_en)
        self.assertIsNone(usuario.datos_navegacion_autorizados_en)

    def test_politica_de_privacidad_es_publica_y_esta_enlazada(self):
        respuesta = self.client.get('/politica-de-privacidad/')
        self.assertContains(respuesta, 'Política de Privacidad')
        registro = self.client.get('/register/')
        self.assertContains(registro, 'href="/politica-de-privacidad/"')
        self.assertContains(registro, 'Mayor de 18 años')
        self.assertContains(registro, 'Menor de 18 años con autorización de su padre, madre o tutor')
        self.assertContains(self.client.get('/'), 'href="/politica-de-privacidad/"')

    def test_datos_invalidos_se_rechazan_en_su_campo(self):
        casos = {'rut': '12343455-3', 'ciudad': 'Osorno',
                 'telefono': ['1234', 'abcdefgh', '+56 9 1234 56789']}
        for campo, valores in casos.items():
            for valor in valores if isinstance(valores, list) else [valores]:
                with self.subTest(campo=campo, valor=valor):
                    respuesta = self.client.post('/register/', {**self.datos, campo: valor}).json()
                    self.assertFalse(respuesta['success'])
                    self.assertIn(campo, respuesta['errors'])
        self.assertFalse(Usuario.objects.exists())
        self.client.post('/register/', {**self.datos, 'telefono': '87654321'})
        self.assertEqual(Usuario.objects.get().telefono, '+56 9 87654321')

    def test_rut_duplicado_con_otro_formato_es_rechazado(self):
        self.client.post('/register/', self.datos)
        self.client.logout()
        respuesta = self.client.post('/register/', {**self.datos, 'email': 'otro@example.com', 'rut': '12.343.455-2'})
        self.assertEqual(respuesta.json()['message'], 'El RUT ya está registrado.')
        self.assertEqual(respuesta.json()['errors'], {'rut': ['El RUT ya está registrado.']})

    def test_nombres_con_tildes_enie_dieresis_guion_y_apostrofo_son_validos(self):
        nombres = ['José Ñúñez', 'Agüero Müller', "Bernardo O'Higgins", 'María-José Pérez', 'Ana Lí', 'Zoë Çelik']
        for i, nombre in enumerate(nombres):
            self.client.logout()
            datos = {**self.datos, 'nombre': nombre, 'email': f'n{i}@example.com', 'rut': ['11111111-1', '22222222-2',
                     '33333333-3', '44444444-4', '55555555-5', '66666666-6'][i]}
            respuesta = self.client.post('/register/', datos).json()
            self.assertTrue(respuesta['success'], (nombre, respuesta))
            self.assertEqual(Usuario.objects.get(email=f'n{i}@example.com').nombre, nombre)

    def test_nombre_con_numeros_o_simbolos_es_rechazado_y_se_limpian_espacios(self):
        for nombre in ['Juan 123', 'Juan <script>', 'J', '   ', '@@@']:
            respuesta = self.client.post('/register/', {**self.datos, 'nombre': nombre})
            self.assertEqual(respuesta.status_code, 400, nombre)
            self.assertIn('nombre', respuesta.json()['errors'], nombre)
        self.client.post('/register/', {**self.datos, 'nombre': '  Juan    Pérez  '})
        self.assertEqual(Usuario.objects.get().nombre, 'Juan Pérez')

    def test_formulario_vacio_avisa_cada_campo_que_falta(self):
        respuesta = self.client.post('/register/', {})
        self.assertEqual(respuesta.status_code, 400)
        errores = respuesta.json()['errors']
        for campo in ['rut', 'nombre', 'email', 'telefono', 'region', 'direccion', 'contraseña',
                      'confirmar_contraseña', 'declaracion_edad', 'acepta_privacidad']:
            self.assertIn(campo, errores, campo)
        self.assertEqual(errores['contraseña'], ['Ingresa una contraseña.'])
        self.assertEqual(errores['confirmar_contraseña'], ['Repite tu contraseña.'])
        self.assertEqual(list(errores)[0], 'rut')


_ruts_de_prueba = iter(range(20_000_000, 30_000_000))


def rut_de_prueba():
    from .forms import calcular_dv, normalizar_rut
    cuerpo = str(next(_ruts_de_prueba))
    return normalizar_rut(cuerpo + calcular_dv(cuerpo))


def crear_cliente(email='cliente@example.com', password='Akaispace-2026!', **extra):
    datos = {'nombre': 'Cliente Prueba', 'rut': rut_de_prueba(), 'telefono': '+56 9 12345678', **extra}
    return Usuario.objects.create_user(email=email, password=password, **datos)


class LoginTests(TestCase):
    def setUp(self):
        self.usuario = crear_cliente()

    def login(self, email, password='Akaispace-2026!'):
        return self.client.post('/login/', {'email': email, 'contraseña': password})

    def test_login_no_distingue_mayusculas_en_email(self):
        respuesta = self.login('CLIENTE@Example.com')
        self.assertRedirects(respuesta, '/', fetch_redirect_response=False)
        self.assertEqual(int(self.client.session['_auth_user_id']), self.usuario.pk)

    def test_mismo_mensaje_si_el_correo_no_existe_o_la_clave_es_incorrecta(self):
        clave_mala = self.login('cliente@example.com', 'incorrecta')
        correo_inexistente = self.login('nadie@example.com')
        self.assertEqual(clave_mala.context['errors'], correo_inexistente.context['errors'])

    def test_login_cambia_la_llave_de_sesion(self):
        self.client.get('/login/')
        self.client.session.save()
        llave_antes = self.client.session.session_key
        self.login('cliente@example.com')
        self.assertNotEqual(self.client.session.session_key, llave_antes)

    def test_bloqueo_tras_5_intentos_fallidos(self):
        for _ in range(5):
            self.login('cliente@example.com', 'incorrecta')
        respuesta = self.login('cliente@example.com')
        self.assertEqual(respuesta.status_code, 429)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_usuario_eliminado_no_puede_iniciar_sesion(self):
        self.usuario.delete()
        self.login('cliente@example.com')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_next_redirige_a_la_pagina_pedida_y_rechaza_sitios_externos(self):
        respuesta = self.client.post('/login/?next=/compras/', {'email': 'cliente@example.com', 'contraseña': 'Akaispace-2026!'})
        self.assertRedirects(respuesta, '/compras/', fetch_redirect_response=False)
        self.client.logout()
        respuesta = self.client.post('/login/?next=https://malicioso.com/', {'email': 'cliente@example.com', 'contraseña': 'Akaispace-2026!'})
        self.assertRedirects(respuesta, '/', fetch_redirect_response=False)


class ContraseñaTests(TestCase):
    def test_registro_rechaza_contraseñas_que_no_cumplen_las_reglas(self):
        from django.contrib.auth.password_validation import validate_password
        from django.core.exceptions import ValidationError
        casos = [('12345', None),
                 ('Akaispace-Tienda!', 'una letra y un número'),
                 ('Valdivia-Gamer-Store', 'una letra y un número')]
        for clave, mensaje in casos:
            with self.subTest(clave=clave):
                datos = {**RegisterTests.datos, 'contraseña': clave, 'confirmar_contraseña': clave}
                respuesta = self.client.post('/register/', datos).json()
                self.assertFalse(respuesta['success'])
                if mensaje:
                    self.assertIn(mensaje, respuesta['message'])
        datos = {**RegisterTests.datos, 'confirmar_contraseña': 'Otra-Clave-2026!'}
        self.assertEqual(self.client.post('/register/', datos).json()['message'], 'Las contraseñas no coinciden.')
        self.assertFalse(Usuario.objects.exists())
        with self.assertRaises(ValidationError):
            validate_password('2026-2027-2028!')
        validate_password('Akaispace-2026!')

    def test_cambiar_contraseña_muestra_los_errores_en_cada_campo(self):
        usuario = crear_cliente()
        self.client.force_login(usuario)
        respuesta = self.client.post('/cambiar/', {'contraseña_actual': 'mala', 'nueva_contraseña': '',
                                                   'confirmar_contraseña': ''})
        self.assertEqual(respuesta.status_code, 200)
        errores = respuesta.context['form'].errors
        self.assertEqual(errores['contraseña_actual'], ['La contraseña actual no es correcta.'])
        self.assertEqual(errores['nueva_contraseña'], ['Ingresa la nueva contraseña.'])
        self.assertContains(respuesta, 'data-error-de="contraseña_actual"')

    def test_cambiar_contraseña_valida_reglas_y_mantiene_la_sesion(self):
        usuario = crear_cliente()
        self.client.force_login(usuario)
        datos = {'contraseña_actual': 'Akaispace-2026!', 'nueva_contraseña': 'abc', 'confirmar_contraseña': 'abc'}
        self.client.post('/cambiar/', datos)
        usuario.refresh_from_db()
        self.assertTrue(usuario.check_password('Akaispace-2026!'))

        datos = {'contraseña_actual': 'Akaispace-2026!', 'nueva_contraseña': 'Nueva-Clave-2026!', 'confirmar_contraseña': 'Nueva-Clave-2026!'}
        self.client.post('/cambiar/', datos)
        usuario.refresh_from_db()
        self.assertTrue(usuario.check_password('Nueva-Clave-2026!'))
        self.assertEqual(self.client.get('/perfil/').status_code, 200)


class AccesoTests(TestCase):
    def setUp(self):
        from .models import Venta
        self.dueño = crear_cliente('dueno@example.com')
        self.otro = crear_cliente('otro@example.com')
        self.venta = Venta.objects.create(usuario=self.dueño, metodo_envio='tienda')

    def test_paginas_privadas_piden_login(self):
        for url in ['/perfil/', '/compras/', '/ver_carrito/', '/favorites/', '/seleccionar-pago/', f'/comprobante/{self.venta.id}/']:
            respuesta = self.client.get(url)
            self.assertRedirects(respuesta, f'/login/?next={url}', fetch_redirect_response=False, msg_prefix=url)

    def test_endpoints_ajax_responden_json_sin_sesion(self):
        respuesta = self.client.post('/agregar_favorito/1/')
        self.assertEqual(respuesta.status_code, 401)
        self.assertEqual(respuesta.json()['error'], 'not_logged_in')

    def test_solo_el_dueño_ve_su_compra_y_su_comprobante(self):
        self.client.force_login(self.otro)
        self.assertEqual(self.client.get(f'/compra/{self.venta.id}/detalle/').status_code, 404)
        self.assertEqual(self.client.get(f'/comprobante/{self.venta.id}/').status_code, 404)
        self.client.force_login(self.dueño)
        self.assertEqual(self.client.get(f'/comprobante/{self.venta.id}/').status_code, 200)

    def test_solo_el_admin_entra_al_panel(self):
        self.client.force_login(self.otro)
        self.assertRedirects(self.client.get('/admin-panel/'), '/', fetch_redirect_response=False)
        self.client.force_login(crear_cliente('jefe@example.com', is_staff=True))
        self.assertEqual(self.client.get('/admin-panel/').status_code, 200)


class CompraTests(TestCase):
    def setUp(self):
        self.producto = crear_producto('Juego', stock=3, codigo_de_barra='111')
        self.cliente = crear_cliente()
        self.client.force_login(self.cliente)

    def test_compra_completa_descuenta_stock_y_genera_comprobante(self):
        from .models import Venta
        self.client.post(f'/agregar/{self.producto.id}/', {'cantidad': 2})
        self.assertEqual(self.client.get('/seleccionar-pago/?envio=tienda').status_code, 200)
        _, pago = pagar(self.client)

        venta = Venta.objects.get(usuario=self.cliente)
        self.assertEqual(pago.venta, venta)
        self.producto.refresh_from_db()
        self.assertEqual(self.producto.stock, 1)
        self.assertTrue(hasattr(venta, 'comprobante'))
        self.assertEqual(self.client.get(f'/comprobante/{venta.id}/').status_code, 200)

    def test_sin_stock_no_queda_venta_a_medias(self):
        from .models import ItemCarritoProducto, Carrito, Venta
        carrito = Carrito.objects.create(usuario=self.cliente)
        ItemCarritoProducto.objects.create(carrito=carrito, producto=self.producto, cantidad=5)
        respuesta, pago = iniciar_pago(self.client, 'tienda')
        self.assertTrue(respuesta.url.startswith('/ver_carrito/'))
        self.assertIsNone(pago)
        self.assertFalse(Venta.objects.exists())
        self.producto.refresh_from_db()
        self.assertEqual(self.producto.stock, 3)

    def test_no_se_puede_modificar_el_carrito_de_otro(self):
        from .models import ItemCarritoProducto, Carrito
        otro = crear_cliente('otro@example.com')
        item = ItemCarritoProducto.objects.create(carrito=Carrito.objects.create(usuario=otro), producto=self.producto)
        self.assertEqual(self.client.post('/actualizar-cantidad/', {'producto_id': item.producto_id, 'cantidad': 2}).status_code, 404)
        self.assertFalse(self.client.post(f'/eliminar/{item.producto_id}/').json()['success'])
        self.assertTrue(ItemCarritoProducto.objects.filter(pk=item.pk).exists())


class ModeloTests(TestCase):
    def setUp(self):
        from .models import Venta, ProductoVenta
        self.producto = crear_producto('Consola', stock=5, categoria='Consolas', codigo_de_barra='222', precio=1000)
        self.cliente = crear_cliente()
        self.venta = Venta.objects.create(usuario=self.cliente, metodo_envio='tienda')
        ProductoVenta.objects.create(venta=self.venta, producto=self.producto, cantidad=2, precio_unitario=1000)

    def test_eliminar_es_logico_y_el_historial_conserva_el_producto(self):
        self.producto.delete()
        self.assertFalse(Producto.objects.filter(id=self.producto.id).exists())
        self.assertIsNotNone(Producto.todos.get(id=self.producto.id).deleted_at)
        self.assertEqual(self.venta.producto_venta.get().producto.nombre, 'Consola')

        otro = crear_producto('Otro', codigo_de_barra='223')
        Producto.objects.filter(id=otro.id).delete()
        self.assertTrue(Producto.todos.get(id=otro.id).is_deleted)

    def test_no_se_puede_borrar_de_verdad_un_producto_o_usuario_con_ventas(self):
        from django.db.models import ProtectedError
        with self.assertRaises(ProtectedError):
            self.producto.hard_delete()
        with self.assertRaises(ProtectedError):
            self.cliente.hard_delete()

    def test_un_solo_carrito_por_usuario_e_items_unicos(self):
        from django.db import IntegrityError, transaction
        from .models import Carrito, ItemCarritoProducto, Favorito
        carrito = Carrito.objects.create(usuario=self.cliente)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Carrito.objects.create(usuario=self.cliente)
        ItemCarritoProducto.objects.create(carrito=carrito, producto=self.producto)
        with self.assertRaises(IntegrityError), transaction.atomic():
            ItemCarritoProducto.objects.create(carrito=carrito, producto=self.producto)
        Favorito.objects.create(usuario=self.cliente, producto=self.producto)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Favorito.objects.create(usuario=self.cliente, producto=self.producto)

    def test_estado_se_modifica_en_envio_y_anular_dos_veces_no_duplica_stock(self):
        from .models import Envio
        Envio.objects.create(venta=self.venta)
        self.client.force_login(crear_cliente('jefe@example.com', is_staff=True))
        self.client.post(f'/admin-panel/ventas/modificar/{self.venta.id}/', {'estado': 'Entregado'})
        self.assertEqual(Envio.objects.get(venta=self.venta).estado, 'Entregado')

        self.client.post(f'/ventas/anular/{self.venta.id}/', {'motivo_anulacion': 'Error al registrar'})
        self.client.post(f'/ventas/anular/{self.venta.id}/', {'motivo_anulacion': 'Error al registrar'})
        self.producto.refresh_from_db()
        self.assertEqual(self.producto.stock, 7)
        self.venta.refresh_from_db()
        self.assertTrue(self.venta.anulada)

    @override_settings(ROOT_URLCONF='appPrincipal.tests')
    def test_admin_de_django_elimina_productos_de_forma_logica(self):
        self.client.force_login(Usuario.objects.create_superuser(email='root@example.com', password='x', nombre='Root'))
        self.client.post(f'/admin/appPrincipal/producto/{self.producto.id}/delete/', {'post': 'yes'})
        self.assertTrue(Producto.todos.get(id=self.producto.id).is_deleted)


class AdminDjangoTests(TestCase):
    def test_sin_debug_el_admin_de_django_no_existe(self):
        self.client.force_login(Usuario.objects.create_superuser(email='root@example.com', password='x', nombre='Root'))
        self.assertEqual(self.client.get('/admin/').status_code, 404)

    @override_settings(ROOT_URLCONF='appPrincipal.tests')
    def test_listados_del_admin_cargan(self):
        self.client.force_login(Usuario.objects.create_superuser(email='root@example.com', password='x', nombre='Root'))
        for modelo in ['usuario', 'producto', 'venta', 'reclamo', 'opinion']:
            respuesta = self.client.get(f'/admin/appPrincipal/{modelo}/')
            self.assertEqual(respuesta.status_code, 200, modelo)


class PanelFiltrosTests(TestCase):
    def setUp(self):
        from django.utils import timezone
        from .models import Venta
        self.hoy = timezone.localdate()
        self.venta = Venta.objects.create(usuario=crear_cliente(), metodo_envio='tienda')
        self.client.force_login(crear_cliente('jefe@example.com', is_staff=True))

    def test_fecha_fin_incluye_las_ventas_de_ese_mismo_dia(self):
        respuesta = self.client.get('/admin-panel/ventas/', {'fecha_inicio': self.hoy, 'fecha_fin': self.hoy})
        self.assertEqual(list(respuesta.context['ventas']), [self.venta])

    def test_fecha_futura_se_informa_y_una_imposible_se_ignora(self):
        respuesta = self.client.get('/admin-panel/reclamos/', {'fecha_fin': self.hoy + timedelta(days=1)})
        self.assertEqual(respuesta.context['errores'], ["La fecha de fin no puede ser futura."])
        respuesta = self.client.get('/admin-panel/devoluciones/', {'fecha_inicio': '2026-02-31'})
        self.assertEqual(respuesta.status_code, 200)


class PlantillasTests(TestCase):
    def test_todas_las_paginas_heredan_de_una_plantilla_base(self):
        from pathlib import Path
        from django.conf import settings
        carpeta = Path(settings.BASE_DIR) / 'templates'
        bases = {'base.html', 'correos/base.html'}
        for ruta in carpeta.rglob('*.html'):
            nombre = ruta.relative_to(carpeta).as_posix()
            if nombre in bases or 'partials/' in nombre:
                continue
            self.assertIn('{% extends ', ruta.read_text(encoding='utf-8'), nombre)

    def test_promos_del_navbar_vienen_de_la_portada(self):
        from .models import Destacado
        producto = crear_producto('Consola X', stock=1, categoria='Consolas', codigo_de_barra='333', precio=1)
        Destacado.objects.create(seccion='menu_consolas', titulo='Consola X', producto=producto, etiqueta='¡TOP!')
        respuesta = self.client.get('/menu/')
        self.assertContains(respuesta, f'href="/producto/{producto.id}/"')
        self.assertContains(respuesta, '¡TOP!')

    def test_la_portada_se_consulta_solo_al_usarse_y_una_vez(self):
        from .context_processors import Portada
        portada = Portada()
        with self.assertNumQueries(0):
            self.assertIsInstance(portada, Portada)
        with self.assertNumQueries(1):
            portada.carrusel
            portada.menu_consolas
            portada.lanzamientos
        with self.assertRaises(AttributeError):
            portada.no_existe


URL_WEBPAY_PRUEBA = 'https://webpay3gint.transbank.cl/webpayserver/initTransaction'


def respuesta_webpay(pago, aprobado=True, **cambios):
    return {
        'vci': 'TSY', 'amount': pago.monto, 'status': 'AUTHORIZED' if aprobado else 'FAILED',
        'buy_order': pago.orden_compra, 'session_id': f'usuario-{pago.usuario_id}',
        'card_detail': {'card_number': '6623'}, 'accounting_date': '1006',
        'transaction_date': '2026-10-06T13:45:10.123Z', 'authorization_code': '1213' if aprobado else '000000',
        'payment_type_code': 'VD', 'response_code': 0 if aprobado else -1, 'installments_number': 0,
        **cambios,
    }


def iniciar_pago(client, envio=None):
    import secrets
    from unittest import mock
    from .models import PagoWebpay
    token = secrets.token_hex(32)
    url = '/seleccionar-pago/' + (f'?envio={envio}' if envio else '')
    with mock.patch('appPrincipal.webpay.crear', return_value={'token': token, 'url': URL_WEBPAY_PRUEBA}):
        respuesta = client.post(url)
    return respuesta, PagoWebpay.objects.filter(token=token).first()


def volver_de_webpay(client, pago, aprobado=True, **cambios):
    from unittest import mock
    with mock.patch('appPrincipal.webpay.confirmar', return_value=respuesta_webpay(pago, aprobado, **cambios)):
        return client.get('/pago/webpay/retorno/', {'token_ws': pago.token})


def pagar(client, envio=None, aprobado=True):
    respuesta, pago = iniciar_pago(client, envio)
    if pago is None:
        return respuesta, None
    volver_de_webpay(client, pago, aprobado)
    pago.refresh_from_db()
    return respuesta, pago


def elegir_entrega(client, metodo='tienda'):
    session = client.session
    session['metodo_envio'] = metodo
    session.save()


def crear_producto(nombre='Juego', stock=5, categoria='Videojuegos', plataforma='ps5', genero=None,
                   imagen='productos/silent.png', **extra):
    from .models import Categoria, Genero, ImagenProducto, Plataforma
    datos = {'codigo_de_barra': nombre[:20], 'precio': 10000, **extra}
    producto = Producto.objects.create(
        nombre=nombre, stock=stock, categoria=Categoria.objects.get(nombre=categoria),
        plataforma=Plataforma.objects.get(codigo=plataforma) if plataforma else None,
        genero=Genero.objects.get(nombre=genero) if genero else None, **datos,
    )
    if imagen:
        ImagenProducto.objects.create(producto=producto, imagen=imagen, es_principal=True)
    return producto


def crear_venta(cliente, producto, cantidad=2, estado='Entregado'):
    from .models import Envio, ProductoVenta, Venta
    venta = Venta.objects.create(usuario=cliente, metodo_envio='tienda')
    ProductoVenta.objects.create(venta=venta, producto=producto, cantidad=cantidad, precio_unitario=producto.precio)
    Envio.objects.create(venta=venta, estado=estado)
    return venta


class CarritoTests(TestCase): 
    def setUp(self):
        self.producto = crear_producto(stock=3)
        self.client.force_login(crear_cliente())

    def agregar(self, cantidad, producto=None):
        return self.client.post(f'/agregar/{(producto or self.producto).id}/', {'cantidad': cantidad})

    def items(self):
        from .models import ItemCarritoProducto
        return list(ItemCarritoProducto.objects.values_list('cantidad', flat=True))

    def test_cantidad_invalida_o_por_get_se_rechaza(self):
        for cantidad in ['abc', '-2', '0', '']:
            self.assertEqual(self.agregar(cantidad).status_code, 400, cantidad)
        self.assertEqual(self.client.get(f'/agregar/{self.producto.id}/').status_code, 405)
        self.assertEqual(self.items(), [])

    def test_no_se_agrega_mas_que_el_stock(self):
        self.assertFalse(self.agregar(5).json()['success'])
        self.assertEqual(self.items(), [])
        self.assertTrue(self.agregar(2).json()['success'])
        respuesta = self.agregar(2).json()
        self.assertFalse(respuesta['success'])
        self.assertIn('1 unidad', respuesta['error'])
        self.assertEqual(self.items(), [2])

    def test_no_se_pueden_agregar_productos_eliminados(self):
        self.producto.delete()
        self.assertEqual(self.agregar(1).status_code, 404)
        self.assertEqual(self.client.get(f'/producto/{self.producto.id}/').status_code, 404)

    def test_actualizar_con_texto_o_sobre_el_stock_no_cambia_la_cantidad(self):
        from .models import ItemCarritoProducto
        self.agregar(1)
        item = ItemCarritoProducto.objects.get()
        self.assertEqual(self.client.post('/actualizar-cantidad/', {'producto_id': item.producto_id, 'cantidad': 'x'}).status_code, 400)
        self.assertEqual(self.client.post('/actualizar-cantidad/', {'item_id': 'x', 'cantidad': 1}).status_code, 400)
        respuesta = self.client.post('/actualizar-cantidad/', {'producto_id': item.producto_id, 'cantidad': 500}).json()
        self.assertFalse(respuesta['success'])
        self.assertEqual(self.items(), [1])

    def test_no_se_llega_al_pago_con_mas_cantidad_que_stock(self):
        self.agregar(3)
        self.producto.stock = 1
        self.producto.save()
        respuesta = self.client.get('/seleccionar-pago/')
        self.assertEqual(respuesta.status_code, 302)
        self.assertTrue(respuesta.url.startswith('/ver_carrito/?notif='))


class CheckoutTests(TestCase): 
    def setUp(self):
        from .models import Carrito, ItemCarritoProducto
        self.cliente = crear_cliente()
        self.client.force_login(self.cliente)
        self.con_stock = crear_producto('Con stock', stock=5)
        self.eliminado = crear_producto('Eliminado', stock=5)
        carrito = Carrito.objects.create(usuario=self.cliente)
        ItemCarritoProducto.objects.create(carrito=carrito, producto=self.con_stock, cantidad=2)
        ItemCarritoProducto.objects.create(carrito=carrito, producto=self.eliminado, cantidad=1)
        elegir_entrega(self.client)

    def test_producto_eliminado_en_el_carrito_no_deja_venta_ni_descuenta_stock(self):
        from .models import Venta
        self.eliminado.delete()
        respuesta, _ = iniciar_pago(self.client)
        self.assertTrue(respuesta.url.startswith('/ver_carrito/'))
        self.assertFalse(Venta.objects.exists())
        self.con_stock.refresh_from_db()
        self.assertEqual(self.con_stock.stock, 5)

    def test_calcular_total_ya_no_toca_el_stock(self):
        from .models import Venta
        pagar(self.client)
        venta = Venta.objects.get()
        venta.calcular_total()  
        self.con_stock.refresh_from_db()
        self.assertEqual(self.con_stock.stock, 3)
        self.assertEqual(venta.total, 30000)


class DevolucionesTests(TestCase):  
    def setUp(self):
        self.producto = crear_producto(stock=5)
        self.cliente = crear_cliente()
        self.venta = crear_venta(self.cliente, self.producto, cantidad=2)
        self.url = f'/devolucion/crear/{self.venta.id}/{self.producto.id}/'
        self.client.force_login(self.cliente)

    def pedir(self, cantidad, **fotos):
        datos = {'cantidad': cantidad, 'descripcion': 'Llegó roto',
                 'imagenes-TOTAL_FORMS': '3', 'imagenes-INITIAL_FORMS': '0', **fotos}
        return self.client.post(self.url, datos)

    def responder_como_admin(self, devolucion, accion):
        jefe = Usuario.objects.filter(email='jefe@example.com').first() or crear_cliente('jefe@example.com', is_staff=True)
        self.client.force_login(jefe)
        url = f'/admin-panel/devoluciones/responder/{devolucion.id}/'
        return self.client.post(url, {'accion': accion, 'respuesta': 'ok'})

    def test_no_se_puede_devolver_mas_de_lo_comprado_ni_una_compra_sin_entregar(self):
        from .models import Devolucion, Envio
        for cantidad in [3, 0, -5, 'abc']:
            self.pedir(cantidad)
        self.assertFalse(Devolucion.objects.exists())
        Envio.objects.filter(venta=self.venta).update(estado='Enviado')
        self.pedir(1)
        self.assertFalse(Devolucion.objects.exists())

    def test_lo_ya_solicitado_descuenta_de_lo_que_se_puede_devolver(self):
        from .models import Devolucion
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.pedir(1)
        self.pedir(2)  
        self.pedir(1)
        self.assertEqual(list(Devolucion.objects.values_list('cantidad', flat=True)), [1, 1])
        self.assertEqual(self.client.get(self.url).status_code, 302)  

    def recibir_como_admin(self, devolucion):
        return self.client.post(f'/admin-panel/devoluciones/recepcion/{devolucion.id}/')

    def test_aprobar_dos_veces_no_cambia_la_resolucion_ni_el_stock(self):
        from .models import Devolucion
        self.pedir(2)
        devolucion = Devolucion.objects.get()
        self.responder_como_admin(devolucion, 'aceptar')
        self.responder_como_admin(devolucion, 'aceptar')
        self.responder_como_admin(devolucion, 'rechazar')
        self.producto.refresh_from_db()
        self.assertEqual(self.producto.stock, 5)
        self.assertEqual(Devolucion.objects.get().estado, 'Aprobada')

    def test_anular_una_venta_con_devolucion_recibida_no_repone_dos_veces(self):
        from .models import Devolucion
        self.pedir(1)
        self.responder_como_admin(Devolucion.objects.get(), 'aceptar')
        self.recibir_como_admin(Devolucion.objects.get())
        self.client.post(f'/ventas/anular/{self.venta.id}/', {'motivo_anulacion': 'Error al registrar'})
        self.client.post(f'/ventas/anular/{self.venta.id}/', {'motivo_anulacion': 'Error al registrar'})
        self.producto.refresh_from_db()
        self.assertEqual(self.producto.stock, 7) 

    def test_la_devolucion_exige_venta_y_producto(self):
        from django.db import IntegrityError, transaction
        from .models import Devolucion
        for faltante in [{'venta': None}, {'producto': None}]:
            datos = {'usuario': self.cliente, 'venta': self.venta, 'producto': self.producto, 'motivo': 'x', **faltante}
            with self.assertRaises(IntegrityError), transaction.atomic():
                Devolucion.objects.create(**datos)

    def test_las_fotos_de_evidencia_quedan_en_imagen_devolucion(self):
        import shutil, tempfile
        from django.core.files.uploadedfile import SimpleUploadedFile
        from .models import Devolucion
        gif = (b'GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00,'
               b'\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;')
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)
        with self.settings(MEDIA_ROOT=media):
            self.pedir(1, **{'imagenes-0-imagen': SimpleUploadedFile('foto1.png', gif, 'image/png'),
                             'imagenes-2-imagen': SimpleUploadedFile('foto3.png', gif, 'image/png')})
            devolucion = Devolucion.objects.get()
            self.assertEqual(devolucion.imagenes.count(), 2)
            self.assertContains(self.client.get(f'/devoluciones/{devolucion.id}/detalle/'), 'Evidencia 2')

    def test_foto_con_formato_no_permitido_no_crea_la_devolucion(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from .models import Devolucion
        self.pedir(1, **{'imagenes-0-imagen': SimpleUploadedFile('foto.txt', b'hola', 'text/plain')})
        self.assertFalse(Devolucion.objects.exists())


class AccionesPorPostTests(TestCase): 
    def setUp(self):
        self.producto = crear_producto()
        self.cliente = crear_cliente()
        self.venta = crear_venta(self.cliente, self.producto, estado='Enviado')
        self.jefe = crear_cliente('jefe@example.com', is_staff=True)

    def test_acciones_del_panel_no_se_ejecutan_con_un_link(self):
        from .models import Envio
        self.client.force_login(self.jefe)
        for url in [f'/admin-panel/usuarios/eliminar/{self.cliente.id}/',
                    f'/admin-panel/productos/eliminar/{self.producto.id}/',
                    f'/ventas/anular/{self.venta.id}/']:
            self.assertEqual(self.client.get(url).status_code, 405, url)
        self.cliente.refresh_from_db()
        self.assertTrue(self.cliente.is_active)
        self.assertTrue(Producto.objects.filter(id=self.producto.id).exists())
        self.assertEqual(Envio.objects.get().estado, 'Enviado')
        self.client.post(f'/admin-panel/productos/eliminar/{self.producto.id}/')
        self.assertFalse(Producto.objects.filter(id=self.producto.id).exists())

    def test_marcar_recibido_solo_por_post(self):
        from .models import Envio
        self.client.force_login(self.cliente)
        url = f'/marcar-recibido/{self.venta.id}/'
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.post(url)
        self.assertEqual(Envio.objects.get().estado, 'Entregado')


class OpinionesTests(TestCase):  
    def setUp(self):
        self.producto = crear_producto()
        self.cliente = crear_cliente()
        self.client.force_login(self.cliente)
        self.url = f'/opinion/enviar/{self.producto.id}/'

    def opinar(self):
        return self.client.post(self.url, {'puntuacion': 5, 'comentario': 'Excelente'})

    def test_solo_se_opina_un_producto_comprado_y_recibido(self):
        from .models import Opinion
        self.opinar()
        self.assertFalse(Opinion.objects.exists())
        venta = crear_venta(self.cliente, self.producto, estado='Enviado')
        self.opinar()
        self.assertFalse(Opinion.objects.exists())
        venta.datos_envio.estado = 'Entregado'
        venta.datos_envio.save()
        self.opinar()
        self.assertTrue(Opinion.objects.filter(usuario=self.cliente, producto=self.producto).exists())


class InvitarAOpinarTests(TestCase):
    BOTON = 'Dar mi opinión'

    def setUp(self):
        self.producto = crear_producto()
        self.cliente = crear_cliente()
        self.ficha_url = f'/producto/{self.producto.id}/'
        self.opinar_url = f'/opinion/enviar/{self.producto.id}/'

    def ficha(self):
        return self.client.get(self.ficha_url)

    def opinar(self, siguiente):
        return self.client.post(f'{self.opinar_url}?next={siguiente}',
                                {'puntuacion': 5, 'comentario': 'Excelente'})

    def test_no_se_invita_sin_sesion_sin_compra_recibida_al_admin_ni_con_opiniones_ocultas(self):
        from .models import ConfiguracionSitio
        self.assertNotContains(self.ficha(), self.BOTON)
        self.client.force_login(self.cliente)
        self.assertIsNone(self.ficha().context['estado_opinion'])
        crear_venta(self.cliente, self.producto, estado='Anulada')
        self.assertIsNone(self.ficha().context['estado_opinion'])

        admin = crear_cliente(email='admin@example.com', is_staff=True)
        crear_venta(admin, self.producto)
        self.client.force_login(admin)
        self.assertNotContains(self.ficha(), self.BOTON)

        crear_venta(self.cliente, self.producto)
        self.client.force_login(self.cliente)
        configuracion = ConfiguracionSitio.actual()
        configuracion.mostrar_opiniones = False
        configuracion.save()
        self.assertNotContains(self.ficha(), self.BOTON)

    def test_recibido_invita_con_un_boton_que_vuelve_a_la_ficha_y_despues_de_opinar_ya_no(self):
        from .models import Opinion
        crear_venta(self.cliente, self.producto)
        self.client.force_login(self.cliente)
        self.assertContains(self.ficha(),
                            f'{self.opinar_url}?next=/producto/{self.producto.id}/%23seccion-opiniones')
        Opinion.objects.create(usuario=self.cliente, producto=self.producto, comentario='Bueno', puntuacion=5)
        respuesta = self.ficha()
        self.assertNotContains(respuesta, self.BOTON)
        self.assertContains(respuesta, 'Ya dejaste tu opinión')

    def test_pedido_en_camino_avisa_que_podra_opinar_al_recibirlo(self):
        crear_venta(self.cliente, self.producto, estado='Listo para retiro')
        self.client.force_login(self.cliente)
        respuesta = self.ficha()
        self.assertNotContains(respuesta, self.BOTON)
        self.assertContains(respuesta, 'podrás opinar sobre este producto cuando lo recibas')

    def test_al_opinar_desde_la_ficha_vuelve_a_ella_con_el_aviso(self):
        crear_venta(self.cliente, self.producto)
        self.client.force_login(self.cliente)
        respuesta = self.opinar(f'/producto/{self.producto.id}/%23seccion-opiniones')
        self.assertRedirects(respuesta, f'/producto/{self.producto.id}/?notif=Opini%C3%B3n+ingresada+con+%C3%A9xito'
                                        f'&type=success#seccion-opiniones', fetch_redirect_response=False)

    def test_un_next_de_otro_sitio_se_ignora(self):
        from .models import Opinion
        crear_venta(self.cliente, self.producto)
        self.client.force_login(self.cliente)
        respuesta = self.opinar('https://malicioso.example.com/')
        self.assertTrue(respuesta['Location'].startswith('/perfil'))
        self.assertTrue(Opinion.objects.exists())

    def test_compra_verificada_solo_en_opiniones_de_quien_lo_recibio(self):
        from .models import Opinion
        otro = crear_cliente(email='otro@example.com')
        crear_venta(self.cliente, self.producto)
        Opinion.objects.create(usuario=self.cliente, producto=self.producto, comentario='Bueno', puntuacion=5)
        Opinion.objects.create(usuario=otro, producto=self.producto, comentario='Regular', puntuacion=3)
        verificadas = {op.usuario_id: op.compra_verificada for op in self.ficha().context['opiniones']}
        self.assertEqual(verificadas, {self.cliente.id: True, otro.id: False})


class RegionesTests(TestCase):  
    def test_cada_region_del_select_tiene_sus_ciudades(self):
        from .constants import REGIONES, REGIONES_CIUDADES
        self.assertEqual([codigo for codigo, _ in REGIONES], list(REGIONES_CIUDADES))

    def test_datos_de_envio_se_validan(self):
        cliente = crear_cliente(region='LOS RIOS', ciudad='Valdivia', direccion='Picarte 1')
        self.client.force_login(cliente)
        malos = [
            {'region': 'LOS RIOS', 'ciudad': 'Santiago', 'direccion': 'Calle 1'}, 
            {'region': 'INVENTADA', 'ciudad': 'Valdivia', 'direccion': 'Calle 1'},
            {'region': 'LOS RIOS', 'ciudad': 'Valdivia', 'direccion': ''},
            {'region': 'LOS RIOS', 'ciudad': 'Valdivia', 'direccion': 'x' * 101},
        ]
        for datos in malos:
            self.assertEqual(self.client.post('/guardar_datos_envio/', datos).status_code, 400, datos)
        cliente.refresh_from_db()
        self.assertEqual((cliente.ciudad, cliente.direccion), ('Valdivia', 'Picarte 1'))

        self.client.post('/guardar_datos_envio/', {'region': 'LOS LAGOS', 'ciudad': 'Osorno', 'direccion': 'Calle 2',
                                                   'telefono': '22223333'})
        cliente.refresh_from_db()
        self.assertEqual((cliente.region, cliente.ciudad), ('LOS LAGOS', 'Osorno'))


class DashboardTests(TestCase): 
    def test_grafico_suma_por_mes_sin_ventas_anuladas_en_una_consulta(self):
        from datetime import date, datetime
        from django.utils import timezone
        from .models import Venta
        from .reportes import Periodo, serie_ventas
        producto = crear_producto()
        cliente = crear_cliente()
        anio = timezone.localdate().year - 1
        marzo = crear_venta(cliente, producto)
        anulada = crear_venta(cliente, producto, estado='Anulada')
        abril = crear_venta(cliente, producto)
        Venta.objects.filter(id__in=[marzo.id, anulada.id]).update(
            fecha=timezone.make_aware(datetime(anio, 3, 10, 12)), total=1000)
        Venta.objects.filter(id=abril.id).update(fecha=timezone.make_aware(datetime(anio, 4, 1, 0, 30)), total=500)

        with self.assertNumQueries(1):
            serie = serie_ventas(Periodo(date(anio, 1, 1), date(anio, 12, 31)))
        self.assertEqual(serie['totales'][2], 1000)
        self.assertEqual(serie['totales'][3], 500)
        self.assertEqual(sum(serie['totales']), 1500)


class ErroresInternosTests(TestCase): 
    def test_crear_usuario_no_muestra_el_detalle_del_error(self):
        from unittest import mock
        self.client.force_login(crear_cliente('jefe@example.com', is_staff=True))
        datos = {'nombre': 'Nuevo', 'email': 'nuevo@example.com', 'contraseña': 'Akaispace-2026!',
                 'confirmar_contraseña': 'Akaispace-2026!', 'rut': '12343455-2', 'region': 'LOS RIOS', 'ciudad': 'Valdivia'}
        with mock.patch('appPrincipal.views.panel.usuarios.Usuario.objects.create_user',
                        side_effect=RuntimeError('detalle interno secreto')), \
                self.assertLogs('appPrincipal', level='ERROR'):
            respuesta = self.client.post('/admin-panel/usuarios/crear/', datos)
        self.assertEqual(respuesta.status_code, 500)
        self.assertNotIn('secreto', respuesta.json()['message'])

    def test_eliminar_favoritos_rechaza_datos_invalidos_y_acepta_ids_como_texto(self):
        from .models import Favorito
        cliente = crear_cliente()
        favorito = Favorito.objects.create(usuario=cliente, producto=crear_producto())
        self.client.force_login(cliente)
        for cuerpo in ['no es json', '{"ids": ["abc"]}', '[1, 2]']:
            respuesta = self.client.post('/eliminar_favoritos_seleccionados/', cuerpo, content_type='application/json')
            self.assertEqual(respuesta.status_code, 400, cuerpo)
            self.assertEqual(respuesta.json()['error'], 'Solicitud inválida.')
        self.client.post('/eliminar_favoritos_seleccionados/', {'ids': [str(favorito.producto_id)]}, content_type='application/json')
        self.assertFalse(Favorito.objects.exists())


class PaginasDeErrorTests(TestCase):
    def test_url_inexistente_muestra_la_404_de_la_tienda(self):
        respuesta = self.client.get('/esta-pagina-no-existe/')
        self.assertEqual(respuesta.status_code, 404)
        self.assertTemplateUsed(respuesta, '404.html')
        self.assertContains(respuesta, 'Esta página se perdió en otro nivel', status_code=404)
        self.assertContains(respuesta, 'class="nav-tienda"', status_code=404)
        self.assertContains(respuesta, 'footer-tienda', status_code=404)
        self.assertContains(respuesta, 'name="buscar"', status_code=404)
        respuesta = self.client.get('/producto/999999/')
        self.assertEqual(respuesta.status_code, 404)
        self.assertTemplateUsed(respuesta, '404.html')

    def test_la_500_se_puede_mostrar_sin_contexto(self):
        from django.template import loader
        html = loader.get_template('500.html').render()
        self.assertIn('Algo salió mal de nuestro lado', html)
        self.assertNotIn('nav-tienda', html)


class PortadaSitioTests(TestCase): 
    def setUp(self):
        from .models import Destacado
        Destacado.objects.all().delete() 
        self.producto = crear_producto('Juego Nuevo')

    def crear(self, **datos):
        from .models import Destacado
        return Destacado.objects.create(**datos)

    def test_carrusel_muestra_solo_los_activos_en_orden(self):
        self.crear(seccion='carrusel', titulo='Segundo', producto=self.producto, orden=2)
        self.crear(seccion='carrusel', titulo='Primero', producto=self.producto, orden=1)
        self.crear(seccion='carrusel', titulo='Oculto', producto=self.producto, orden=0, activo=False)
        html = self.client.get('/menu/').content.decode()
        self.assertNotIn('Oculto', html)
        self.assertLess(html.index('Primero'), html.index('Segundo'))
        self.assertIn(f'href="/producto/{self.producto.id}/"', html)

    def test_slide_con_producto_eliminado_no_lleva_al_producto(self):
        self.crear(seccion='carrusel', titulo='Ya no está', producto=self.producto)
        self.producto.delete()
        respuesta = self.client.get('/menu/')
        self.assertContains(respuesta, 'Ya no está')
        self.assertContains(respuesta, 'Producto no disponible')

    def test_lanzamientos_del_home_con_video_de_youtube(self):
        self.assertNotContains(self.client.get('/'), 'Nuevos Lanzamientos')
        self.crear(seccion='lanzamientos', titulo='Juego 2027', texto='Muy esperado',
                   video_url='https://youtu.be/wFGEMfyAQtI')
        respuesta = self.client.get('/')
        self.assertContains(respuesta, 'Nuevos Lanzamientos')
        self.assertContains(respuesta, 'https://www.youtube-nocookie.com/embed/wFGEMfyAQtI')

    def test_promo_de_menu_muestra_el_primero_activo(self):
        self.crear(seccion='menu_figuras', titulo='Figura B', producto=self.producto, orden=2)
        self.crear(seccion='menu_figuras', titulo='Figura A', producto=self.producto, orden=1)
        html = self.client.get('/menu/').content.decode()
        self.assertIn('Figura A', html)
        self.assertNotIn('Figura B', html)

    def test_links_de_youtube_aceptados(self):
        from .models import youtube_embed_url
        esperado = 'https://www.youtube-nocookie.com/embed/wFGEMfyAQtI'
        for url in ['https://www.youtube.com/watch?v=wFGEMfyAQtI', 'https://youtu.be/wFGEMfyAQtI?si=abc',
                    'https://www.youtube.com/embed/wFGEMfyAQtI', 'https://www.youtube.com/watch?t=5&v=wFGEMfyAQtI']:
            self.assertEqual(youtube_embed_url(url), esperado, url)
        self.assertEqual(youtube_embed_url('https://vimeo.com/123'), '')


class PortadaPanelTests(TestCase):  
    def setUp(self):
        self.producto = crear_producto('Juego Nuevo')
        self.client.force_login(crear_cliente('jefe@example.com', is_staff=True))

    def datos(self, **cambios):
        return {'seccion': 'carrusel', 'producto': self.producto.id, 'titulo': 'Slide nuevo',
                'texto': 'Texto', 'etiqueta': '', 'video_url': '', 'orden': 1, 'activo': 'on', **cambios}

    def test_crear_editar_ocultar_y_eliminar(self):
        from .models import Destacado
        self.assertEqual(self.client.get('/admin-panel/portada/').status_code, 200)
        self.assertEqual(self.client.get('/admin-panel/portada/nuevo/?seccion=lanzamientos').status_code, 200)
        self.assertRedirects(self.client.post('/admin-panel/portada/nuevo/', self.datos()), '/admin-panel/portada/')
        destacado = Destacado.objects.get(titulo='Slide nuevo')

        self.client.post(f'/admin-panel/portada/{destacado.id}/editar/', self.datos(titulo='Slide editado'))
        destacado.refresh_from_db()
        self.assertEqual(destacado.titulo, 'Slide editado')

        self.client.post(f'/admin-panel/portada/{destacado.id}/estado/')
        destacado.refresh_from_db()
        self.assertFalse(destacado.activo)

        self.assertEqual(self.client.get(f'/admin-panel/portada/{destacado.id}/eliminar/').status_code, 405)
        self.client.post(f'/admin-panel/portada/{destacado.id}/eliminar/')
        self.assertFalse(Destacado.objects.filter(id=destacado.id).exists())

    def test_carrusel_y_menus_necesitan_producto_y_un_lanzamiento_un_video_valido(self):
        from .models import Destacado
        for seccion in ['carrusel', 'menu_consolas']:
            respuesta = self.client.post('/admin-panel/portada/nuevo/', self.datos(seccion=seccion, producto=''))
            self.assertFormError(respuesta.context['form'], 'producto', 'Elige el producto al que lleva este destacado.')
        self.client.post('/admin-panel/portada/nuevo/', self.datos(
            seccion='lanzamientos', producto='', titulo='Lanzamiento', video_url='https://youtu.be/wFGEMfyAQtI'))
        self.assertTrue(Destacado.objects.filter(titulo='Lanzamiento').exists())

        respuesta = self.client.post('/admin-panel/portada/nuevo/', self.datos(
            seccion='lanzamientos', producto='', video_url='https://vimeo.com/123'))
        self.assertIn('video_url', respuesta.context['form'].errors)

    def test_no_se_pasa_el_maximo_de_visibles(self):
        from .models import Destacado
        Destacado.objects.filter(seccion='lanzamientos').delete()
        maximo = Destacado.MAXIMO_VISIBLES['lanzamientos']
        for i in range(maximo):
            Destacado.objects.create(seccion='lanzamientos', titulo=f'L{i}', producto=self.producto)
        lleno = self.datos(seccion='lanzamientos', titulo='Uno más')

        respuesta = self.client.post('/admin-panel/portada/nuevo/', lleno)
        self.assertIn('activo', respuesta.context['form'].errors)
        lleno.pop('activo')
        self.client.post('/admin-panel/portada/nuevo/', lleno)
        oculto = Destacado.objects.get(titulo='Uno más', activo=False)
        self.client.post(f'/admin-panel/portada/{oculto.id}/estado/')
        oculto.refresh_from_db()
        self.assertFalse(oculto.activo)
        visible = Destacado.objects.get(titulo='L0')
        respuesta = self.client.post(f'/admin-panel/portada/{visible.id}/editar/',
                                     self.datos(seccion='lanzamientos', titulo='L0 editado'))
        self.assertRedirects(respuesta, '/admin-panel/portada/')

    def test_cliente_no_puede_editar_la_portada(self):
        self.client.force_login(crear_cliente())
        self.assertRedirects(self.client.get('/admin-panel/portada/'), '/', fetch_redirect_response=False)


class PortadaInicialTests(TestCase):  
    def test_migracion_crea_el_contenido_que_estaba_en_las_plantillas(self):
        from .models import Destacado
        self.assertEqual(Destacado.objects.filter(seccion='carrusel').count(), 3)
        self.assertEqual(Destacado.objects.filter(seccion='lanzamientos').count(), 2)
        self.assertEqual(Destacado.objects.filter(seccion__startswith='menu_').count(), 4)

    def test_cargar_enlaza_los_productos_y_no_duplica(self):
        from . import portada_inicial
        from .models import Destacado
        ps5 = crear_producto('Play Station 5')
        portada_inicial.cargar(Destacado, Producto)
        portada_inicial.cargar(Destacado, Producto)
        self.assertEqual(Destacado.objects.count(), 9)
        self.assertEqual(Destacado.objects.get(seccion='menu_consolas').producto, ps5)


class EnviosTests(TestCase):  
    def setUp(self):
        from .models import Carrito
        self.producto = crear_producto(stock=10) 
        self.carrito = Carrito.objects.create(usuario=crear_cliente())

    def cliente_en(self, ciudad, region='LOS RIOS', direccion='Picarte 123'):
        cliente = self.carrito.usuario
        cliente.ciudad, cliente.region, cliente.direccion = ciudad, region, direccion
        cliente.save()
        self.client.force_login(cliente)
        return cliente

    def comprar(self, metodo, cantidad=1):
        from .models import ItemCarritoProducto
        ItemCarritoProducto.objects.create(carrito=self.carrito, producto=self.producto, cantidad=cantidad)
        respuesta, pago = pagar(self.client, metodo)
        return respuesta, pago.venta if pago else None

    def test_costos_de_cada_opcion(self):
        from .envios import costo_envio
        self.assertEqual(costo_envio('tienda', 10000), 0)
        self.assertEqual(costo_envio('delivery', 24989), 2000)
        self.assertEqual(costo_envio('delivery', 24990), 0)
        self.assertEqual(costo_envio('bluexpress', 50000), 4500)
        self.assertEqual(costo_envio('por_pagar', 10000), 0)

    def test_delivery_en_valdivia_cobra_2000_bajo_el_minimo(self):
        self.cliente_en('Valdivia')
        _, venta = self.comprar('delivery', cantidad=2)
        self.assertEqual((venta.subtotal, venta.envio, venta.total), (20000, 2000, 22000))
        self.assertEqual(venta.datos_envio.transportista, 'Delivery Akai Space')
        self.assertEqual(venta.direccion_envio, 'Picarte 123, Valdivia, Región de Los Ríos')

    def test_opciones_que_no_corresponden_a_la_ciudad_o_sin_direccion_vuelven_al_carrito(self):
        from .models import ItemCarritoProducto, Venta
        casos = [('delivery', 'Osorno', 'LOS LAGOS', 'Picarte 123'),
                 ('bluexpress', 'Valdivia', 'LOS RIOS', 'Picarte 123'),
                 ('bluexpress', 'Osorno', 'LOS LAGOS', '')]
        for metodo, ciudad, region, direccion in casos:
            with self.subTest(metodo=metodo, ciudad=ciudad, direccion=direccion):
                ItemCarritoProducto.objects.all().delete()
                self.cliente_en(ciudad, region=region, direccion=direccion)
                respuesta, _ = self.comprar(metodo)
                self.assertTrue(respuesta.url.startswith('/ver_carrito/?notif='))
        self.assertFalse(Venta.objects.exists())

    def test_bluexpress_fuera_de_valdivia(self):
        self.cliente_en('Osorno', region='LOS LAGOS')
        _, venta = self.comprar('bluexpress')
        self.assertEqual((venta.envio, venta.total), (4500, 14500))
        self.assertTrue(venta.lleva_seguimiento)

    def test_envio_por_pagar_no_se_cobra(self):
        self.cliente_en('Osorno', region='LOS LAGOS')
        _, venta = self.comprar('por_pagar')
        self.assertEqual((venta.envio, venta.total), (0, 10000))
        self.assertTrue(venta.envio_por_pagar)
        self.assertContains(self.client.get(f'/compra/{venta.id}/detalle/'), 'Por pagar al recibir')

    def test_retiro_en_tienda_es_gratis_y_no_pide_direccion(self):
        self.cliente_en('', region='', direccion='')
        _, venta = self.comprar('tienda')
        self.assertEqual(venta.envio, 0)
        self.assertTrue(venta.direccion_envio.startswith('Retiro en tienda: Galería Caupolicán 544'))
        self.assertEqual(venta.estados_envio, ['En Preparación', 'Listo para retiro', 'Entregado'])

    def test_sin_elegir_entrega_vuelve_al_carrito(self):
        from .models import ItemCarritoProducto
        self.cliente_en('Valdivia')
        ItemCarritoProducto.objects.create(carrito=self.carrito, producto=self.producto)
        self.assertTrue(self.client.get('/seleccionar-pago/').url.startswith('/ver_carrito/?notif='))
        self.assertTrue(iniciar_pago(self.client)[0].url.startswith('/ver_carrito/?notif='))

    def test_cambiar_de_ciudad_despues_de_elegir_invalida_la_entrega(self):
        from .models import ItemCarritoProducto, Venta
        cliente = self.cliente_en('Valdivia')
        ItemCarritoProducto.objects.create(carrito=self.carrito, producto=self.producto)
        self.client.get('/seleccionar-pago/?envio=delivery')
        cliente.ciudad, cliente.region = 'Osorno', 'LOS LAGOS'
        cliente.save()
        respuesta, pago = iniciar_pago(self.client)
        self.assertTrue(respuesta.url.startswith('/ver_carrito/?notif='))
        self.assertIsNone(pago)
        self.assertFalse(Venta.objects.exists())

    def test_venta_antigua_a_domicilio_conserva_su_envio(self):
        from .models import Venta
        venta = Venta.objects.create(usuario=self.carrito.usuario, metodo_envio='domicilio', envio=5990)
        venta.calcular_total()
        self.assertEqual(venta.envio, 5990)


class EnviosPanelTests(TestCase): 
    def setUp(self):
        self.client.force_login(crear_cliente('jefe@example.com', is_staff=True))

    def venta_con(self, metodo):
        venta = crear_venta(crear_cliente(f'{metodo}@example.com'), crear_producto(f'Juego {metodo}'),
                            estado='En Preparación')
        venta.metodo_envio = metodo
        venta.save()
        return venta

    def test_estados_que_no_corresponden_a_la_entrega_se_rechazan(self):
        for metodo, estado in [('tienda', 'Enviado'), ('delivery', 'Listo para retiro'), ('bluexpress', 'Anulada')]:
            with self.subTest(metodo=metodo, estado=estado):
                venta = self.venta_con(metodo)
                respuesta = self.client.post(f'/admin-panel/ventas/modificar/{venta.id}/', {'estado': estado})
                self.assertContains(respuesta, 'Estado no válido.')
                venta.datos_envio.refresh_from_db()
                self.assertEqual(venta.datos_envio.estado, 'En Preparación')

    def test_retiro_en_tienda_pasa_directo_a_entregado(self):
        venta = self.venta_con('tienda')
        url = f'/admin-panel/ventas/modificar/{venta.id}/'
        self.assertRedirects(self.client.post(url, {'estado': 'Entregado'}),
                             f'/admin-panel/ventas/detalle/{venta.id}/', fetch_redirect_response=False)
        venta.datos_envio.refresh_from_db()
        self.assertEqual(venta.datos_envio.estado, 'Entregado')

    def test_delivery_en_reparto_sin_numero_de_seguimiento(self):
        venta = self.venta_con('delivery')
        self.client.post(f'/admin-panel/ventas/modificar/{venta.id}/', {'estado': 'En Reparto'})
        venta.datos_envio.refresh_from_db()
        self.assertEqual(venta.datos_envio.estado, 'En Reparto')

    def test_encomienda_exige_transportista_valido(self):
        venta = self.venta_con('bluexpress')
        url = f'/admin-panel/ventas/modificar/{venta.id}/'
        respuesta = self.client.post(url, {'estado': 'Enviado', 'transportista': 'Otro', 'numero_seguimiento': 'ABC12345'})
        self.assertContains(respuesta, 'Selecciona un transportista válido.')
        self.client.post(url, {'estado': 'Enviado', 'transportista': 'Bluexpress', 'numero_seguimiento': 'ABC12345'})
        venta.datos_envio.refresh_from_db()
        self.assertEqual((venta.datos_envio.estado, venta.datos_envio.transportista), ('Enviado', 'Bluexpress'))

    def test_una_venta_anulada_no_se_puede_modificar(self):
        venta = self.venta_con('delivery')
        venta.datos_envio.guardar_estado('Anulada')
        url = f'/admin-panel/ventas/modificar/{venta.id}/'
        self.assertRedirects(self.client.get(url), f'/admin-panel/ventas/detalle/{venta.id}/',
                             fetch_redirect_response=False)
        self.client.post(url, {'estado': 'En Preparación'})
        venta.datos_envio.refresh_from_db()
        self.assertEqual(venta.datos_envio.estado, 'Anulada')


class AvisoEstadoEnvioTests(TestCase):
    def setUp(self):
        self.admin = crear_cliente('jefe@example.com', is_staff=True)

    def venta_con(self, metodo):
        cliente = crear_cliente(f'{metodo}@example.com')
        venta = crear_venta(cliente, crear_producto(f'Juego {metodo}'), estado='En Preparación')
        venta.metodo_envio = metodo
        venta.direccion_envio = 'Picarte 1234, Valdivia, Los Ríos'
        venta.save()
        return venta

    def cambiar_estado(self, venta, estado, **extra):
        self.client.force_login(self.admin)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(f'/admin-panel/ventas/modificar/{venta.id}/', {'estado': estado, **extra})

    def test_encomienda_enviada_avisa_con_seguimiento_una_sola_vez(self):
        from django.core import mail
        venta = self.venta_con('por_pagar')
        datos = {'transportista': 'Starken', 'numero_seguimiento': 'STK123456'}
        self.cambiar_estado(venta, 'Enviado', **datos)
        self.assertEqual(len(mail.outbox), 1)
        correo = mail.outbox[0]
        self.assertEqual(correo.to, [venta.usuario.email])
        self.assertIn(f'Nº {venta.id}', correo.subject)
        for texto in [correo.body, correo.alternatives[0][0]]:
            self.assertIn('STK123456', texto)
            self.assertIn('Starken', texto)
            self.assertIn('Picarte 1234', texto)
            self.assertIn('por pagar', texto)
            self.assertIn(f'/compra/{venta.id}/detalle/', texto)
        for estado in ['En Tránsito', 'Enviado', 'En Reparto', 'Entregado']:
            self.cambiar_estado(venta, estado, **datos)
        self.assertEqual(len(mail.outbox), 1)

    def test_delivery_en_reparto_avisa_una_sola_vez(self):
        from django.core import mail
        venta = self.venta_con('delivery')
        self.cambiar_estado(venta, 'En Reparto')
        self.assertEqual(len(mail.outbox), 1)
        correo = mail.outbox[0]
        self.assertIn('va en camino', correo.subject)
        for texto in [correo.body, correo.alternatives[0][0]]:
            self.assertIn('Picarte 1234', texto)
        self.cambiar_estado(venta, 'En Preparación')
        self.cambiar_estado(venta, 'En Reparto')
        self.cambiar_estado(venta, 'Entregado')
        self.assertEqual(len(mail.outbox), 1)

    def test_si_el_panel_rechaza_el_cambio_no_se_avisa(self):
        from django.core import mail
        venta = self.venta_con('bluexpress')
        self.cambiar_estado(venta, 'Enviado', transportista='Bluexpress')
        self.assertEqual(len(mail.outbox), 0)

    @override_settings(DEFAULT_FROM_EMAIL='Akai Space <no-reply@akaispace.shop>', CONTACT_EMAIL='contacto@example.com')
    def test_avisos_salen_del_remitente_y_se_responden_al_contacto(self):
        from django.core import mail
        self.cambiar_estado(self.venta_con('por_pagar'), 'Enviado', transportista='Starken',
                            numero_seguimiento='STK123456')
        self.cambiar_estado(self.venta_con('delivery'), 'En Reparto')
        self.cambiar_estado(self.venta_con('tienda'), 'Listo para retiro')
        self.assertEqual(len(mail.outbox), 3)
        for correo in mail.outbox:
            self.assertEqual(correo.from_email, 'Akai Space <no-reply@akaispace.shop>')
            self.assertEqual(correo.reply_to, ['contacto@example.com'])


class AnularVentaTests(TestCase):
    def setUp(self):
        self.jefe = crear_cliente('jefe@example.com', is_staff=True, nombre='Ana Jefa')
        self.client.force_login(self.jefe)
        self.producto = crear_producto(stock=5)
        self.venta = crear_venta(crear_cliente(), self.producto, estado='En Preparación')
        self.url = f'/ventas/anular/{self.venta.id}/'

    def anular(self, motivo):
        return self.client.post(self.url, {'motivo_anulacion': motivo})

    def assertNoAnulada(self, respuesta, error):
        self.assertContains(respuesta, error)
        self.venta.refresh_from_db()
        self.producto.refresh_from_db()
        self.assertFalse(self.venta.anulada)
        self.assertEqual(self.producto.stock, 5)

    def test_el_motivo_es_obligatorio_y_tiene_largo_maximo(self):
        self.assertNoAnulada(self.client.post(self.url), 'Escribe el motivo de la anulación.')
        self.assertNoAnulada(self.anular('   '), 'Escribe el motivo de la anulación.')
        self.assertNoAnulada(self.anular('x' * 201), 'El motivo no puede superar los 200 caracteres.')

    def test_guarda_el_motivo_la_fecha_y_quien_anula_y_los_muestra(self):
        from django.utils import timezone
        from .models import Venta
        crear_cliente('otro@example.com', is_staff=True, nombre='Otro Admin')
        self.anular('  ' + 'x' * 196 + ' fin  ')
        self.venta.refresh_from_db()
        self.assertEqual(self.venta.motivo_anulacion, 'x' * 196 + ' fin')
        self.assertEqual(self.venta.anulada_por, self.jefe)
        detalle = self.client.get(f'/admin-panel/ventas/detalle/{self.venta.id}/')
        self.assertContains(detalle, 'x' * 196 + ' fin')
        self.assertContains(detalle, timezone.localtime(self.venta.anulada_en).strftime('%d/%m/%Y - %H:%M'))
        self.assertContains(detalle, 'Anulada por:')
        self.assertContains(detalle, 'Ana Jefa')
        Venta.objects.filter(id=self.venta.id).update(anulada_por=None)
        self.assertContains(self.client.get(f'/admin-panel/ventas/detalle/{self.venta.id}/'), 'No registrado')

    def test_una_venta_pagada_con_webpay_no_se_anula_aunque_ya_se_haya_reembolsado(self):
        from .models import PagoWebpay
        pago = PagoWebpay.objects.create(usuario=self.venta.usuario, venta=self.venta, orden_compra='AKATEST1',
                                         monto=1000, metodo_envio='tienda', estado=PagoWebpay.APROBADO)
        for estado, aviso in [(PagoWebpay.APROBADO, 'flujo de devolución'),
                              (PagoWebpay.REEMBOLSADO, 'aunque ya se haya reembolsado')]:
            with self.subTest(estado=estado):
                PagoWebpay.objects.filter(id=pago.id).update(estado=estado)
                detalle = self.client.get(f'/admin-panel/ventas/detalle/{self.venta.id}/')
                self.assertContains(detalle, aviso)
                self.assertNotContains(detalle, 'data-bs-target="#anularModal"')
                self.assertNoAnulada(self.anular('Error al registrar'), 'se pagó con Webpay y no se puede anular')


class ListoParaRetiroTests(TestCase):
    def setUp(self):
        self.cliente = crear_cliente()
        self.admin = crear_cliente('jefe@example.com', is_staff=True)
        self.venta = crear_venta(self.cliente, crear_producto(), estado='En Preparación')
        self.venta.metodo_envio = 'tienda'
        self.venta.save()
        self.envio = self.venta.datos_envio

    def cambiar_estado(self, estado, venta=None):
        venta = venta or self.venta
        self.client.force_login(self.admin)
        return self.client.post(f'/admin-panel/ventas/modificar/{venta.id}/', {'estado': estado})

    def detalle_cliente(self):
        self.client.force_login(self.cliente)
        return self.client.get(f'/compra/{self.venta.id}/detalle/')

    def test_listo_para_retiro_marca_fecha_y_muestra_donde_retirar(self):
        self.cambiar_estado('Listo para retiro')
        self.envio.refresh_from_db()
        self.assertEqual(self.envio.estado, 'Listo para retiro')
        self.assertIsNotNone(self.envio.fecha_listo_retiro)
        respuesta = self.detalle_cliente()
        self.assertContains(respuesta, 'Tu pedido está listo para retiro')
        self.assertContains(respuesta, 'Galería Caupolicán 544, Local 26')
        self.assertContains(respuesta, f'#{self.venta.id}')

    def test_al_entregarlo_se_muestra_como_retirado(self):
        self.cambiar_estado('Listo para retiro')
        self.cambiar_estado('Entregado')
        self.client.force_login(self.cliente)
        self.assertContains(self.client.get('/compras/'), 'Retirado')
        self.assertNotContains(self.detalle_cliente(), 'Tu pedido está listo para retiro')

    def test_el_cliente_no_puede_marcarlo_como_recibido(self):
        self.cambiar_estado('Listo para retiro')
        self.client.force_login(self.cliente)
        self.client.post(f'/marcar-recibido/{self.venta.id}/')
        self.envio.refresh_from_db()
        self.assertEqual(self.envio.estado, 'Listo para retiro')
        self.assertNotContains(self.detalle_cliente(), 'Marcar como recibido')

    def test_avisa_por_correo_una_sola_vez(self):
        from django.core import mail
        with self.captureOnCommitCallbacks(execute=True):
            self.cambiar_estado('Listo para retiro')
        self.assertEqual(len(mail.outbox), 1)
        correo = mail.outbox[0]
        self.assertEqual(correo.to, [self.cliente.email])
        self.assertIn(f'Nº {self.venta.id}', correo.subject)
        for texto in [correo.body, correo.alternatives[0][0]]:
            self.assertIn('Galería Caupolicán 544, Local 26', texto)
            self.assertIn(f'/compra/{self.venta.id}/detalle/', texto)
        with self.captureOnCommitCallbacks(execute=True):
            self.cambiar_estado('En Preparación')
            self.cambiar_estado('Listo para retiro')
            self.cambiar_estado('Entregado')
        self.assertEqual(len(mail.outbox), 1)

    def test_volver_atras_no_corre_la_fecha_de_entrega(self):
        self.cambiar_estado('Entregado')
        self.envio.refresh_from_db()
        primera = self.envio.fecha_entrega
        self.cambiar_estado('En Preparación')
        self.cambiar_estado('Entregado')
        self.envio.refresh_from_db()
        self.assertEqual(self.envio.fecha_entrega, primera)

    def test_guardar_el_mismo_estado_no_cambia_la_fecha(self):
        self.envio.guardar_estado('Listo para retiro')
        primera = self.envio.fecha_listo_retiro
        self.envio.guardar_estado('Listo para retiro')
        self.assertEqual(self.envio.fecha_listo_retiro, primera)

    def test_panel_filtra_y_cuenta_los_pedidos_por_retirar(self):
        otra = crear_venta(crear_cliente('otro@example.com'), crear_producto('Otro'), estado='En Preparación')
        self.cambiar_estado('Listo para retiro')
        respuesta = self.client.get('/admin-panel/ventas/?estado=Listo+para+retiro')
        self.assertEqual([v.id for v in respuesta.context['ventas']], [self.venta.id])
        self.assertNotIn(otra.id, [v.id for v in respuesta.context['ventas']])
        por_atender = {fila['nombre']: fila['cantidad'] for fila in self.client.get('/admin-panel/').context['por_atender']}
        self.assertEqual(por_atender['Listos para retiro'], 1)

    def test_filtro_por_tipo_de_entrega(self):
        crear_venta(crear_cliente('otro@example.com'), crear_producto('Otro')) 
        self.client.force_login(self.admin)
        respuesta = self.client.get('/admin-panel/ventas/?entrega=delivery')
        self.assertEqual(list(respuesta.context['ventas']), [])


class WebpayTests(TestCase):
    def setUp(self):
        from .models import Carrito, ItemCarritoProducto
        self.cliente = crear_cliente()
        self.client.force_login(self.cliente)
        self.producto = crear_producto(stock=5)
        self.carrito = Carrito.objects.create(usuario=self.cliente)
        self.item = ItemCarritoProducto.objects.create(carrito=self.carrito, producto=self.producto, cantidad=2)
        elegir_entrega(self.client)

    def stock(self):
        self.producto.refresh_from_db()
        return self.producto.stock

    def test_pagina_de_pago_no_pide_datos_de_tarjeta(self):
        respuesta = self.client.get('/seleccionar-pago/')
        self.assertContains(respuesta, 'Pagar con Webpay')
        self.assertNotContains(respuesta, 'numero_tarjeta')
        self.assertNotContains(respuesta, 'Transferencia')
        self.assertNotContains(respuesta, 'cvv')

    def test_iniciar_crea_pago_pendiente_y_envia_a_webpay_sin_tocar_stock(self):
        from .models import PagoWebpay, Venta
        respuesta, pago = iniciar_pago(self.client)
        self.assertContains(respuesta, URL_WEBPAY_PRUEBA)
        self.assertContains(respuesta, f'name="token_ws" value="{pago.token}"')
        self.assertEqual(pago.estado, PagoWebpay.PENDIENTE)
        self.assertEqual(pago.monto, 20000)
        self.assertEqual(list(pago.detalles.values('producto_id', 'cantidad', 'precio_unitario')),
                         [{'producto_id': self.producto.id, 'cantidad': 2, 'precio_unitario': 10000}])
        self.assertEqual(self.stock(), 5)
        self.assertFalse(Venta.objects.exists())

    def test_iniciar_envia_a_transbank_monto_orden_y_url_de_retorno(self):
        from unittest import mock
        with mock.patch('appPrincipal.webpay.crear', return_value={'token': 'a' * 64, 'url': URL_WEBPAY_PRUEBA}) as crear:
            self.client.post('/seleccionar-pago/')
        orden, sesion, monto, url_retorno = crear.call_args.args
        self.assertTrue(orden.startswith('AKA') and len(orden) <= 26)
        self.assertEqual(monto, 20000)
        self.assertEqual(url_retorno, 'http://testserver/pago/webpay/retorno/')

    def test_pago_aprobado_crea_venta_descuenta_stock_y_vacia_carrito(self):
        from .models import PagoWebpay
        _, pago = iniciar_pago(self.client)
        respuesta = volver_de_webpay(self.client, pago)
        self.assertRedirects(respuesta, f'/pago/{pago.id}/resultado/', fetch_redirect_response=False)
        pago.refresh_from_db()
        self.assertEqual(pago.estado, PagoWebpay.APROBADO)
        venta = pago.venta
        self.assertEqual((venta.total, venta.metodo_pago, venta.metodo_pago_texto), (20000, 'webpay', 'Webpay - Débito'))
        self.assertTrue(hasattr(venta, 'comprobante'))
        self.assertEqual(self.stock(), 3)
        self.assertFalse(self.carrito.items.exists())
        self.assertEqual((pago.codigo_autorizacion, pago.tarjeta_ultimos_digitos), ('1213', '6623'))

    def test_pago_aprobado_deja_el_carrito_en_el_historial(self):
        from .models import Carrito
        _, pago = pagar(self.client)
        self.carrito.refresh_from_db()
        self.assertEqual(pago.carrito, self.carrito)
        self.assertIsNone(self.carrito.vigente)
        self.assertIsNotNone(self.carrito.convertido_en)
        self.assertFalse(Carrito.objects.filter(usuario=self.cliente).exists())
        self.assertEqual(Carrito.todos.filter(usuario=self.cliente).count(), 1)

    def test_comprobante_muestra_los_datos_de_transbank(self):
        _, pago = pagar(self.client)
        respuesta = self.client.get(f'/pago/{pago.id}/resultado/')
        self.assertContains(respuesta, '¡Compra Exitosa!')
        for dato in [pago.orden_compra, '1213', '**** 6623', 'Débito', '$20.000']:
            self.assertContains(respuesta, dato)

    def test_pago_rechazado_no_crea_venta_ni_toca_stock_ni_carrito(self):
        from .models import PagoWebpay, Venta
        _, pago = pagar(self.client, aprobado=False)
        self.assertEqual(pago.estado, PagoWebpay.RECHAZADO)
        self.assertFalse(Venta.objects.exists())
        self.assertEqual(self.stock(), 5)
        self.assertTrue(self.carrito.items.exists())
        self.assertContains(self.client.get(f'/pago/{pago.id}/resultado/'), 'Pago rechazado')

    def test_cliente_cancela_en_webpay(self):
        from .models import PagoWebpay, Venta
        _, pago = iniciar_pago(self.client)
        respuesta = self.client.post('/pago/webpay/retorno/', {
            'TBK_TOKEN': pago.token, 'TBK_ORDEN_COMPRA': pago.orden_compra, 'TBK_ID_SESION': 'x',
        })
        self.assertRedirects(respuesta, f'/pago/{pago.id}/resultado/', fetch_redirect_response=False)
        pago.refresh_from_db()
        self.assertEqual(pago.estado, PagoWebpay.ANULADO)
        self.assertFalse(Venta.objects.exists())
        self.assertContains(self.client.get(f'/pago/{pago.id}/resultado/'), 'Pago cancelado')

    def test_error_en_el_formulario_y_volver_no_confirma(self):
        from unittest import mock
        from .models import PagoWebpay
        _, pago = iniciar_pago(self.client)
        with mock.patch('appPrincipal.webpay.confirmar') as confirmar:
            self.client.post('/pago/webpay/retorno/', {'token_ws': pago.token, 'TBK_TOKEN': pago.token})
        confirmar.assert_not_called()
        pago.refresh_from_db()
        self.assertEqual(pago.estado, PagoWebpay.ANULADO)

    def test_se_acaba_el_tiempo_en_webpay(self):
        from .models import PagoWebpay
        _, pago = iniciar_pago(self.client)
        self.client.post('/pago/webpay/retorno/', {'TBK_ORDEN_COMPRA': pago.orden_compra, 'TBK_ID_SESION': 'x'})
        pago.refresh_from_db()
        self.assertEqual(pago.estado, PagoWebpay.ANULADO)
        self.assertIn('tiempo', pago.detalle)

    def test_volver_dos_veces_no_duplica_la_venta(self):
        from unittest import mock
        from .models import Venta
        _, pago = iniciar_pago(self.client)
        volver_de_webpay(self.client, pago)
        with mock.patch('appPrincipal.webpay.confirmar') as confirmar:
            respuesta = self.client.get('/pago/webpay/retorno/', {'token_ws': pago.token})
        confirmar.assert_not_called()
        self.assertRedirects(respuesta, f'/pago/{pago.id}/resultado/', fetch_redirect_response=False)
        self.assertEqual(Venta.objects.count(), 1)
        self.assertEqual(self.stock(), 3)

    def test_retorno_por_post_sin_sesion_confirma_igual(self):
        from django.test import Client
        from .models import PagoWebpay
        _, pago = iniciar_pago(self.client)
        anonimo = Client(enforce_csrf_checks=True)
        from unittest import mock
        with mock.patch('appPrincipal.webpay.confirmar', return_value=respuesta_webpay(pago)):
            respuesta = anonimo.post('/pago/webpay/retorno/', {'token_ws': pago.token})
        self.assertEqual(respuesta.status_code, 302)
        pago.refresh_from_db()
        self.assertEqual(pago.estado, PagoWebpay.APROBADO)

    def test_sin_stock_al_volver_se_reembolsa(self):
        from unittest import mock
        from .models import PagoWebpay, Venta
        _, pago = iniciar_pago(self.client)
        self.producto.stock = 1
        self.producto.save()
        with mock.patch('appPrincipal.webpay.reembolsar', return_value={'type': 'REVERSED'}) as reembolsar:
            volver_de_webpay(self.client, pago)
        reembolsar.assert_called_once_with(pago.token, 20000)
        pago.refresh_from_db()
        self.assertEqual(pago.estado, PagoWebpay.REEMBOLSADO)
        self.assertFalse(Venta.objects.exists())
        self.assertEqual(self.stock(), 1)
        self.assertContains(self.client.get(f'/pago/{pago.id}/resultado/'), 'Reversamos el cargo completo')

    def test_si_el_reembolso_falla_queda_en_error_para_revisar(self):
        from unittest import mock
        from .models import PagoWebpay
        from .webpay import ErrorWebpay
        _, pago = iniciar_pago(self.client)
        self.producto.stock = 0
        self.producto.save()
        with mock.patch('appPrincipal.webpay.reembolsar', side_effect=ErrorWebpay('caído')):
            volver_de_webpay(self.client, pago)
        pago.refresh_from_db()
        self.assertEqual(pago.estado, PagoWebpay.ERROR)
        self.assertIn('No se pudo reversar', pago.detalle)

    def test_monto_distinto_al_cobrado_no_entrega_la_compra(self):
        from unittest import mock
        from .models import PagoWebpay, Venta
        _, pago = iniciar_pago(self.client)
        with mock.patch('appPrincipal.webpay.reembolsar', return_value={}):
            volver_de_webpay(self.client, pago, amount=1)
        pago.refresh_from_db()
        self.assertEqual(pago.estado, PagoWebpay.REEMBOLSADO)
        self.assertFalse(Venta.objects.exists())

    def test_se_cobra_el_precio_del_momento_de_pagar(self):
        _, pago = iniciar_pago(self.client)
        self.producto.precio = 99990
        self.producto.save()
        volver_de_webpay(self.client, pago)
        pago.refresh_from_db()
        self.assertEqual(pago.venta.total, 20000)

    def test_lo_agregado_al_carrito_mientras_pagaba_se_conserva(self):
        from .models import Carrito, ItemCarritoProducto
        _, pago = iniciar_pago(self.client)
        otro = crear_producto('Otro')
        ItemCarritoProducto.objects.create(carrito=self.carrito, producto=otro)
        self.item.cantidad = 3
        self.item.save()
        volver_de_webpay(self.client, pago)
        vigente = Carrito.objects.get(usuario=self.cliente)
        self.assertNotEqual(vigente, self.carrito)
        quedan = {i.producto_id: i.cantidad for i in vigente.items.all()}
        self.assertEqual(quedan, {otro.id: 1, self.producto.id: 1})

    def test_transbank_caido_al_iniciar(self):
        from unittest import mock
        from .models import PagoWebpay
        from .webpay import ErrorWebpay
        with mock.patch('appPrincipal.webpay.crear', side_effect=ErrorWebpay('timeout')):
            respuesta = self.client.post('/seleccionar-pago/')
        self.assertContains(respuesta, 'No pudimos conectarnos con Webpay')
        self.assertEqual(PagoWebpay.objects.get().estado, PagoWebpay.ERROR)

    def test_no_se_puede_ver_el_resultado_de_otro_cliente(self):
        _, pago = pagar(self.client)
        self.client.force_login(crear_cliente('otro@example.com'))
        self.assertEqual(self.client.get(f'/pago/{pago.id}/resultado/').status_code, 404)

    def test_token_desconocido_vuelve_al_carrito(self):
        respuesta = self.client.get('/pago/webpay/retorno/', {'token_ws': 'no-existe'})
        self.assertTrue(respuesta.url.startswith('/ver_carrito/?notif='))


class WebpayConexionTests(TestCase):
    def test_si_el_commit_falla_pero_transbank_lo_autorizo_no_se_pierde(self):
        from unittest import mock
        from . import webpay
        autorizado = {'status': 'AUTHORIZED', 'response_code': 0}
        with mock.patch.object(webpay, '_llamar', side_effect=[webpay.ErrorWebpay('corte'), autorizado]):
            self.assertEqual(webpay.confirmar('t'), autorizado)

    def test_si_el_commit_falla_y_no_esta_autorizado_es_error(self):
        from unittest import mock
        from . import webpay
        with mock.patch.object(webpay, '_llamar', side_effect=[webpay.ErrorWebpay('corte'), {'status': 'FAILED'}]):
            with self.assertRaises(webpay.ErrorWebpay):
                webpay.confirmar('t')

    def test_errores_de_red_salen_como_error_webpay(self):
        import requests
        from unittest import mock
        from . import webpay
        with mock.patch('transbank.webpay.webpay_plus.transaction.RequestService.post',
                        side_effect=requests.ConnectionError('sin red')):
            with self.assertRaises(webpay.ErrorWebpay):
                webpay.crear('AKA1', 's', 1000, 'http://testserver/')

    @override_settings(WEBPAY_AMBIENTE='produccion', WEBPAY_CODIGO_COMERCIO='', WEBPAY_API_KEY='')
    def test_produccion_sin_credenciales_no_arranca(self):
        from django.core.exceptions import ImproperlyConfigured
        from . import webpay
        with self.assertRaises(ImproperlyConfigured):
            webpay.crear('AKA1', 's', 1000, 'http://testserver/')


class CorreoCompraTests(TestCase):
    def setUp(self):
        from .models import Carrito, ItemCarritoProducto
        self.cliente = crear_cliente()
        self.client.force_login(self.cliente)
        self.producto = crear_producto(stock=5)
        carrito = Carrito.objects.create(usuario=self.cliente)
        ItemCarritoProducto.objects.create(carrito=carrito, producto=self.producto, cantidad=2)
        elegir_entrega(self.client)

    def test_pago_aprobado_envia_el_detalle_las_condiciones_y_el_retracto(self):
        from django.core import mail
        _, pago = pagar(self.client)
        self.assertEqual(len(mail.outbox), 1)
        correo = mail.outbox[0]
        self.assertEqual(correo.to, ['cliente@example.com'])
        self.assertIn(f'Nº {pago.venta.id}', correo.subject)
        html = correo.alternatives[0][0]
        datos = ['Juego', '$20.000', 'Retiro en tienda', pago.orden_compra, '**** 6623',
                 'Garantía legal', '10 días corridos', f'http://localhost:8000/comprobante/{pago.venta.id}/']
        for texto in [correo.body, html]:
            for dato in datos:
                self.assertIn(dato, texto)

    def test_pago_rechazado_no_envia_correo(self):
        from django.core import mail
        pagar(self.client, aprobado=False)
        self.assertEqual(mail.outbox, [])

    def test_volver_dos_veces_no_repite_el_correo(self):
        from django.core import mail
        _, pago = pagar(self.client)
        volver_de_webpay(self.client, pago)
        self.assertEqual(len(mail.outbox), 1)

    def test_si_el_correo_falla_la_compra_igual_queda_aprobada(self):
        import smtplib
        from unittest import mock
        from .models import PagoWebpay
        with mock.patch('django.core.mail.EmailMultiAlternatives.send', side_effect=smtplib.SMTPException('caído')), \
                self.assertLogs('appPrincipal.correos', level='ERROR'):
            respuesta, pago = pagar(self.client)
        self.assertEqual(pago.estado, PagoWebpay.APROBADO)
        self.assertEqual(self.producto.__class__.objects.get(pk=self.producto.pk).stock, 3)

    def test_correo_enviado_marca_la_confirmacion(self):
        _, pago = pagar(self.client)
        pago.venta.refresh_from_db()
        self.assertTrue(pago.venta.confirmacion_enviada)


class ReenviarConfirmacionesTests(TestCase):
    def setUp(self):
        from .models import Carrito, ItemCarritoProducto
        self.cliente = crear_cliente()
        self.client.force_login(self.cliente)
        producto = crear_producto(stock=5)
        carrito = Carrito.objects.create(usuario=self.cliente)
        ItemCarritoProducto.objects.create(carrito=carrito, producto=producto, cantidad=2)
        elegir_entrega(self.client)

    def pagar_con_ses_caido(self, hace=timedelta(minutes=10)):
        import smtplib
        from unittest import mock
        from django.core import mail
        from .models import Venta
        with mock.patch('django.core.mail.EmailMultiAlternatives.send', side_effect=smtplib.SMTPException('caído')), \
                self.assertLogs('appPrincipal.correos', level='ERROR'):
            _, pago = pagar(self.client)
        Venta.objects.filter(pk=pago.venta_id).update(fecha=now() - hace)
        mail.outbox.clear()
        return Venta.objects.get(pk=pago.venta_id)

    def test_si_ses_falla_la_venta_queda_pendiente_y_se_registra_venta_y_correo(self):
        import smtplib
        from unittest import mock
        with mock.patch('django.core.mail.EmailMultiAlternatives.send', side_effect=smtplib.SMTPException('caído')), \
                self.assertLogs('appPrincipal.correos', level='ERROR') as logs:
            _, pago = pagar(self.client)
        pago.venta.refresh_from_db()
        self.assertFalse(pago.venta.confirmacion_enviada)
        self.assertTrue(any(f'venta {pago.venta_id}' in linea and 'cliente@example.com' in linea
                            for linea in logs.output))

    def test_el_comando_reenvia_y_marca_la_venta(self):
        from django.core import mail
        venta = self.pagar_con_ses_caido()
        call_command('reenviar_confirmaciones', verbosity=0)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['cliente@example.com'])
        self.assertIn(f'Nº {venta.id}', mail.outbox[0].subject)
        venta.refresh_from_db()
        self.assertTrue(venta.confirmacion_enviada)

    def test_si_el_reenvio_falla_la_venta_sigue_pendiente(self):
        import smtplib
        from unittest import mock
        venta = self.pagar_con_ses_caido()
        with mock.patch('django.core.mail.EmailMultiAlternatives.send', side_effect=smtplib.SMTPException('caído')), \
                self.assertLogs('appPrincipal.correos', level='ERROR'):
            call_command('reenviar_confirmaciones', verbosity=0)
        venta.refresh_from_db()
        self.assertFalse(venta.confirmacion_enviada)

    def test_no_reenvia_ventas_de_mas_de_7_dias(self):
        from django.core import mail
        venta = self.pagar_con_ses_caido(hace=timedelta(days=7, minutes=1))
        call_command('reenviar_confirmaciones', verbosity=0)
        self.assertEqual(mail.outbox, [])
        venta.refresh_from_db()
        self.assertFalse(venta.confirmacion_enviada)

    def test_no_reenvia_ventas_de_menos_de_5_minutos(self):
        from django.core import mail
        self.pagar_con_ses_caido(hace=timedelta(minutes=1))
        call_command('reenviar_confirmaciones', verbosity=0)
        self.assertEqual(mail.outbox, [])

    def test_no_reenvia_las_ya_enviadas(self):
        from django.core import mail
        from .models import Venta
        _, pago = pagar(self.client)
        Venta.objects.filter(pk=pago.venta_id).update(fecha=now() - timedelta(minutes=10))
        mail.outbox.clear()
        call_command('reenviar_confirmaciones', verbosity=0)
        self.assertEqual(mail.outbox, [])

    def test_dos_instancias_a_la_vez_no_envian_dos_veces_la_misma_venta(self):
        from unittest import mock
        from django.core import mail
        from appPrincipal.management.commands import reenviar_confirmaciones
        self.pagar_con_ses_caido()
        leidas_por_a = list(reenviar_confirmaciones.confirmaciones_pendientes())
        call_command('reenviar_confirmaciones', verbosity=0)
        with mock.patch.object(reenviar_confirmaciones, 'confirmaciones_pendientes', return_value=leidas_por_a):
            call_command('reenviar_confirmaciones', verbosity=0)
        self.assertEqual(len(leidas_por_a), 1)
        self.assertEqual(len(mail.outbox), 1)


class RecuperarContraseñaTests(TestCase):
    def setUp(self):
        self.usuario = crear_cliente()

    def pedir_enlace(self, email='cliente@example.com'):
        return self.client.post('/recuperar-contrasena/', {'email': email})

    def enlace_del_correo(self):
        import re
        from django.core import mail
        return re.search(r'http://testserver(/recuperar-contrasena/\S+/\S+/)', mail.outbox[-1].body).group(1)

    def test_envia_un_enlace_al_correo_registrado(self):
        from django.core import mail
        respuesta = self.pedir_enlace('CLIENTE@example.com')
        self.assertRedirects(respuesta, '/recuperar-contrasena/enviado/')
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['cliente@example.com'])
        self.assertIn('1 hora', mail.outbox[0].body)

    def test_sale_del_remitente_y_se_responde_al_contacto_si_esta_definido(self):
        from django.core import mail
        with self.settings(DEFAULT_FROM_EMAIL='Akai Space <no-reply@akaispace.shop>',
                           CONTACT_EMAIL='contacto@example.com'):
            self.pedir_enlace()
        with self.settings(CONTACT_EMAIL=''):
            self.pedir_enlace()
        self.assertEqual(mail.outbox[0].from_email, 'Akai Space <no-reply@akaispace.shop>')
        self.assertEqual(mail.outbox[0].reply_to, ['contacto@example.com'])
        self.assertEqual(mail.outbox[1].reply_to, [])
        self.assertIn('/recuperar-contrasena/', mail.outbox[0].body)

    def test_no_recibe_enlace_un_correo_no_registrado_eliminado_o_inactivo(self):
        from django.core import mail
        respuesta = self.pedir_enlace('nadie@example.com')
        self.assertRedirects(respuesta, '/recuperar-contrasena/enviado/')

        google = self.crear_cliente_google()
        google.is_active = False
        google.save()
        self.pedir_enlace('ana@gmail.com')

        Usuario.objects.filter(pk=self.usuario.pk).update(is_deleted=True)
        self.pedir_enlace()
        Usuario.objects.filter(pk=self.usuario.pk).update(is_deleted=False, is_active=False)
        self.pedir_enlace()
        self.usuario.delete()
        self.pedir_enlace()
        self.assertEqual(mail.outbox, [])

    def test_el_enlace_permite_crear_una_nueva_contraseña(self):
        self.pedir_enlace()
        formulario = self.client.get(self.enlace_del_correo(), follow=True)
        self.assertContains(formulario, 'Crea tu nueva contraseña')
        respuesta = self.client.post(formulario.redirect_chain[-1][0],
                                     {'new_password1': 'NuevaClave-2027', 'new_password2': 'NuevaClave-2027'})
        self.assertRedirects(respuesta, '/recuperar-contrasena/listo/')
        self.usuario.refresh_from_db()
        self.assertTrue(self.usuario.check_password('NuevaClave-2027'))
        self.assertContains(self.client.get(self.enlace_del_correo(), follow=True), 'El enlace ya no es válido')

    def test_el_enlace_vence_en_una_hora(self):
        from datetime import timedelta
        from unittest import mock
        from django.contrib.auth.tokens import PasswordResetTokenGenerator
        self.pedir_enlace()
        enlace = self.enlace_del_correo()
        mas_tarde = PasswordResetTokenGenerator()._now() + timedelta(hours=1, minutes=1)
        with mock.patch.object(PasswordResetTokenGenerator, '_now', return_value=mas_tarde):
            self.assertContains(self.client.get(enlace, follow=True), 'El enlace ya no es válido')

    def test_la_nueva_contraseña_cumple_las_reglas(self):
        self.pedir_enlace()
        formulario = self.client.get(self.enlace_del_correo(), follow=True)
        respuesta = self.client.post(formulario.redirect_chain[-1][0],
                                     {'new_password1': 'abcdefgh', 'new_password2': 'abcdefgh'})
        self.assertEqual(respuesta.status_code, 200)
        self.usuario.refresh_from_db()
        self.assertTrue(self.usuario.check_password('Akaispace-2026!'))

    def test_desbloquea_el_login_tras_intentos_fallidos(self):
        for _ in range(5):
            self.client.post('/login/', {'email': 'cliente@example.com', 'contraseña': 'incorrecta'})
        self.pedir_enlace()
        formulario = self.client.get(self.enlace_del_correo(), follow=True)
        self.client.post(formulario.redirect_chain[-1][0],
                         {'new_password1': 'NuevaClave-2027', 'new_password2': 'NuevaClave-2027'})
        respuesta = self.client.post('/login/', {'email': 'cliente@example.com', 'contraseña': 'NuevaClave-2027'})
        self.assertRedirects(respuesta, '/', fetch_redirect_response=False)

    def crear_cliente_google(self, email='ana@gmail.com'):
        from allauth.socialaccount.models import SocialAccount
        usuario = crear_cliente(email, password=None)
        SocialAccount.objects.create(user=usuario, provider='google', uid='123')
        self.assertFalse(usuario.has_usable_password())
        return usuario

    def definir_contraseña(self, contraseña='NuevaClave-2027'):
        formulario = self.client.get(self.enlace_del_correo(), follow=True)
        return self.client.post(formulario.redirect_chain[-1][0],
                                {'new_password1': contraseña, 'new_password2': contraseña})

    def test_cuenta_creada_solo_con_google_puede_definir_una_contraseña(self):
        from django.core import mail
        usuario = self.crear_cliente_google()
        self.assertRedirects(self.pedir_enlace('ana@gmail.com'), '/recuperar-contrasena/enviado/')
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['ana@gmail.com'])
        self.assertRedirects(self.definir_contraseña(), '/recuperar-contrasena/listo/')
        usuario.refresh_from_db()
        self.assertTrue(usuario.check_password('NuevaClave-2027'))
        respuesta = self.client.post('/login/', {'email': 'ana@gmail.com', 'contraseña': 'NuevaClave-2027'})
        self.assertRedirects(respuesta, '/', fetch_redirect_response=False)


class FiltrosCatalogoTests(TestCase):
    def setUp(self):
        from .models import Categoria, Genero
        crear_producto('Zelda Switch', plataforma='switch', genero='Aventura', precio=45000)
        crear_producto('FIFA PS5', plataforma='ps5', genero='Deportes', precio=50000)
        crear_producto('Control PS5', categoria='Accesorios', plataforma='ps5', precio=60000)
        crear_producto('Gran Turismo PS4', plataforma='ps4', genero='Carreras', precio=15000)
        self.deportes = str(Genero.objects.get(nombre='Deportes').id)
        self.videojuegos = Categoria.objects.get(nombre='Videojuegos')

    def nombres(self, respuesta):
        return {p.nombre for p in respuesta.context['productos']}

    def test_filtra_por_genero_plataforma_y_precio_con_formato_chileno(self):
        respuesta = self.client.get('/menu/', {'genero': self.deportes})
        self.assertEqual(self.nombres(respuesta), {'FIFA PS5'})
        self.assertContains(respuesta, 'Género: Deportes')
        respuesta = self.client.get('/menu/', {'plataforma': 'ps5'})
        self.assertEqual(self.nombres(respuesta), {'FIFA PS5', 'Control PS5'})
        respuesta = self.client.get('/menu/', {'precio_min': '20.000', 'precio_max': '$50.000'})
        self.assertEqual(self.nombres(respuesta), {'Zelda Switch', 'FIFA PS5'})
        self.assertContains(respuesta, 'Precio: $20.000 a $50.000')

    def test_combina_busqueda_y_filtros(self):
        respuesta = self.client.get('/menu/', {'buscar': 'PS5', 'precio_max': '55000'})
        self.assertTemplateUsed(respuesta, 'resultado_busqueda.html')
        self.assertEqual(self.nombres(respuesta), {'FIFA PS5'})

    def test_filtros_en_categoria_y_plataforma_sin_selector_de_plataforma(self):
        url = f'/productos/{self.videojuegos.id}/ps5/'
        respuesta = self.client.get(url, {'genero': self.deportes, 'plataforma': 'switch'})
        self.assertEqual(self.nombres(respuesta), {'FIFA PS5'})
        self.assertNotContains(respuesta, 'name="plataforma"')
        self.assertContains(respuesta, 'Videojuegos PlayStation 5')
        respuesta = self.client.get(f'/productos/{self.videojuegos.id}/', {'plataforma': 'ps4'})
        self.assertEqual(self.nombres(respuesta), {'Gran Turismo PS4'})
        self.assertContains(respuesta, 'name="plataforma"')

    def test_categoria_o_plataforma_inexistente_da_404(self):
        self.assertEqual(self.client.get('/productos/9999/').status_code, 404)
        self.assertEqual(self.client.get(f'/productos/{self.videojuegos.id}/gameboy/').status_code, 404)

    def test_filtros_invalidos_avisan_o_se_ignoran_y_no_filtran(self):
        casos = [({'precio_min': '50000', 'precio_max': '10000'}, 'El precio mínimo no puede ser mayor que el máximo.'),
                 ({'precio_min': 'abc'}, 'El precio debe ser un número entero')]
        for filtros, aviso in casos:
            with self.subTest(filtros=filtros):
                respuesta = self.client.get('/menu/', filtros)
                self.assertContains(respuesta, aviso)
                self.assertEqual(len(self.nombres(respuesta)), 4)
        respuesta = self.client.get('/menu/', {'genero': '9999', 'plataforma': 'gameboy'})
        self.assertEqual(len(self.nombres(respuesta)), 4)
        self.assertFalse(respuesta.context['filtros']['activos'])

    def test_el_orden_se_combina_con_los_filtros(self):
        respuesta = self.client.get('/menu/', {'plataforma': 'ps5', 'orden': 'precio_asc'})
        self.assertEqual([p.nombre for p in respuesta.context['productos']], ['FIFA PS5', 'Control PS5'])

    def test_quitar_un_filtro_conserva_los_demas(self):
        respuesta = self.client.get('/menu/', {'genero': self.deportes, 'plataforma': 'ps5', 'page': '1'})
        enlaces = {f['texto']: f['url'] for f in respuesta.context['filtros']['aplicados']}
        self.assertEqual(enlaces['Género: Deportes'], 'plataforma=ps5')
        self.assertEqual(respuesta.context['filtros']['url_limpiar'], '')

    def test_el_navbar_solo_usa_categorias_y_plataformas_existentes(self):
        from .constants import MENU_NAVBAR
        from .models import Categoria, Plataforma
        categorias = set(Categoria.objects.values_list('nombre', flat=True))
        plataformas = set(Plataforma.objects.values_list('codigo', flat=True))
        for menu in MENU_NAVBAR:
            for _, entradas in menu['grupos']:
                for categoria, plataforma, _ in entradas:
                    self.assertIn(categoria, categorias)
                    if plataforma:
                        self.assertIn(plataforma, plataformas)


class CarritoEliminarVariosTests(TestCase):
    def setUp(self):
        from .models import Carrito, ItemCarritoProducto
        self.cliente = crear_cliente()
        self.client.force_login(self.cliente)
        carrito = Carrito.objects.create(usuario=self.cliente)
        self.items = [
            ItemCarritoProducto.objects.create(carrito=carrito, producto=crear_producto(f'Juego {i}'), cantidad=i)
            for i in (1, 2, 3)
        ]

    def ids_en_carrito(self):
        from .models import ItemCarritoProducto
        return set(ItemCarritoProducto.objects.filter(carrito__usuario=self.cliente).values_list('producto_id', flat=True))

    def test_elimina_solo_los_seleccionados_y_devuelve_el_resumen(self):
        uno, dos, tres = self.items
        respuesta = self.client.post('/carrito/eliminar-seleccionados/', {'ids': [uno.producto_id, tres.producto_id]}).json()
        self.assertTrue(respuesta['success'])
        self.assertEqual(set(respuesta['eliminados']), {uno.producto_id, tres.producto_id})
        self.assertEqual(respuesta['total_items'], 2)
        self.assertEqual(respuesta['total'], 20000)
        self.assertEqual(self.ids_en_carrito(), {dos.producto_id})

    def test_vaciar_elimina_todo(self):
        respuesta = self.client.post('/carrito/vaciar/').json()
        self.assertTrue(respuesta['success'])
        self.assertEqual(respuesta['total_items'], 0)
        self.assertEqual(respuesta['total'], 0)
        self.assertEqual(self.ids_en_carrito(), set())

    def test_no_se_pueden_borrar_items_de_otro_cliente(self):
        from .models import Carrito, ItemCarritoProducto
        otro = crear_cliente('otro@example.com')
        carrito_ajeno = Carrito.objects.create(usuario=otro)
        ajeno = ItemCarritoProducto.objects.create(carrito=carrito_ajeno, producto=crear_producto('Ajeno'))
        compartido = ItemCarritoProducto.objects.create(carrito=carrito_ajeno, producto=self.items[0].producto)
        respuesta = self.client.post('/carrito/eliminar-seleccionados/', {'ids': [ajeno.producto_id]})
        self.assertEqual(respuesta.status_code, 404)
        self.assertTrue(ItemCarritoProducto.objects.filter(pk=ajeno.pk).exists())
        respuesta = self.client.post('/carrito/eliminar-seleccionados/',
                                     {'ids': [ajeno.producto_id, self.items[0].producto_id]}).json()
        self.assertEqual(respuesta['eliminados'], [self.items[0].producto_id])
        self.assertTrue(ItemCarritoProducto.objects.filter(pk=ajeno.pk).exists())
        self.assertTrue(ItemCarritoProducto.objects.filter(pk=compartido.pk).exists())
        self.client.post('/carrito/vaciar/')
        self.assertTrue(ItemCarritoProducto.objects.filter(pk=ajeno.pk).exists())

    def test_seleccion_invalida_get_o_sin_sesion_se_rechaza(self):
        for datos in [{}, {'ids': ['abc']}, {'ids': [self.items[0].producto_id, 'x']}]:
            respuesta = self.client.post('/carrito/eliminar-seleccionados/', datos)
            self.assertEqual(respuesta.status_code, 400, datos)
        self.assertEqual(self.client.get('/carrito/vaciar/').status_code, 405)
        self.assertEqual(self.client.get('/carrito/eliminar-seleccionados/').status_code, 405)
        self.client.logout()
        self.assertEqual(self.client.post('/carrito/vaciar/').status_code, 401)
        self.assertEqual(len(self.ids_en_carrito()), 3)


class ReembolsoDevolucionTests(TestCase):
    ANULADO = {'type': 'NULLIFIED', 'response_code': 0, 'authorization_code': '123456', 'balance': 0}

    def setUp(self):
        from .models import PagoWebpay
        self.producto = crear_producto(stock=5)
        self.cliente = crear_cliente()
        self.venta = crear_venta(self.cliente, self.producto, cantidad=2)
        self.pago = PagoWebpay.objects.create(
            usuario=self.cliente, venta=self.venta, orden_compra='AKAREEMB1', token='token-webpay', monto=20000,
            metodo_envio='tienda', estado=PagoWebpay.APROBADO, tipo_pago='VD', fecha_transaccion=now(),
        )
        self.client.force_login(crear_cliente('jefe@example.com', is_staff=True))

    def devolucion(self, cantidad, venta=None, estado='Aprobada'):
        from .models import Devolucion
        return Devolucion.objects.create(usuario=self.cliente, venta=venta or self.venta, producto=self.producto,
                                         cantidad=cantidad, motivo='Llegó roto', estado=estado)

    def aprobar(self, devolucion):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(f'/admin-panel/devoluciones/responder/{devolucion.id}/',
                                    {'accion': 'aceptar', 'respuesta': 'Envíalo por Starken.'}, follow=True)

    def recibir(self, devolucion):
        return self.client.post(f'/admin-panel/devoluciones/recepcion/{devolucion.id}/', follow=True)

    def registrar_manual(self, devolucion, monto):
        return self.client.post(f'/admin-panel/devoluciones/reembolso-manual/{devolucion.id}/', {'monto': monto},
                                follow=True)

    def detalle(self, devolucion):
        return self.client.get(f'/devolucion/detalle/{devolucion.id}/')

    def correo(self):
        from django.core import mail
        return mail.outbox[-1]

    def dejar_pendiente(self, devolucion):
        from unittest import mock
        from .webpay import ErrorWebpay
        with mock.patch('appPrincipal.webpay.reembolsar', side_effect=ErrorWebpay('Monto excede el saldo')), \
                self.assertLogs('appPrincipal.reembolsos', 'ERROR'):
            return self.recibir(devolucion)

    def test_aprobar_no_repone_stock_ni_reembolsa(self):
        from unittest import mock
        devolucion = self.devolucion(2, estado='Pendiente')
        with mock.patch('appPrincipal.webpay.reembolsar') as reembolsar:
            respuesta = self.aprobar(devolucion)
        reembolsar.assert_not_called()
        devolucion.refresh_from_db()
        self.producto.refresh_from_db()
        self.assertEqual(devolucion.estado, 'Aprobada')
        self.assertIsNone(devolucion.monto_reembolso)
        self.assertEqual(self.producto.stock, 5)
        self.assertContains(respuesta, 'Registrar recepción')
        self.assertIn('Entrega o envía el producto', self.correo().body)
        self.assertIn('Envíalo por Starken.', self.correo().body)
        self.assertContains(self.detalle(devolucion), '/admin-panel/devoluciones/recepcion/')

    def test_recepcion_con_reembolso_total(self):
        from unittest import mock
        from .models import PagoWebpay
        devolucion = self.devolucion(2)
        with mock.patch('appPrincipal.webpay.reembolsar', return_value=self.ANULADO) as reembolsar:
            respuesta = self.recibir(devolucion)
        reembolsar.assert_called_once_with('token-webpay', 20000)
        devolucion.refresh_from_db()
        self.pago.refresh_from_db()
        self.producto.refresh_from_db()
        self.assertEqual((devolucion.estado, devolucion.monto_reembolso), ('Recibida', 20000))
        self.assertIsNotNone(devolucion.fecha_reembolso)
        self.assertEqual(self.pago.estado, PagoWebpay.REEMBOLSADO)
        self.assertEqual(self.pago.get_estado_display(), 'Reembolsado')
        self.assertEqual(self.producto.stock, 7)
        self.assertContains(respuesta, 'Se reembolsaron $20.000 en Webpay.')
        self.assertIn('Recibimos el producto', self.correo().subject)
        self.assertIn('Reembolsamos <strong>$20.000</strong>', self.correo().alternatives[0][0])
        self.assertContains(self.detalle(devolucion), 'Reembolso en Webpay:')

    def test_recepcion_con_reembolso_parcial_descuenta_lo_ya_reembolsado_y_no_supera_lo_pagado(self):
        from unittest import mock
        from .models import PagoWebpay
        PagoWebpay.objects.filter(id=self.pago.id).update(monto=15000)
        primera, segunda = self.devolucion(1), self.devolucion(1)
        with mock.patch('appPrincipal.webpay.reembolsar', return_value={**self.ANULADO, 'balance': 5000}) as reembolsar:
            self.recibir(primera)
            self.pago.refresh_from_db()
            self.assertEqual(self.pago.estado, PagoWebpay.APROBADO)
            self.recibir(segunda)
        self.assertEqual(reembolsar.call_args_list,
                         [mock.call('token-webpay', 10000), mock.call('token-webpay', 5000)])
        primera.refresh_from_db()
        segunda.refresh_from_db()
        self.pago.refresh_from_db()
        self.assertEqual((primera.monto_reembolso, segunda.monto_reembolso), (10000, 5000))
        self.assertEqual(self.pago.estado, PagoWebpay.REEMBOLSADO)

    def test_si_transbank_falla_queda_recibida_y_el_reembolso_pendiente(self):
        from .models import PagoWebpay
        devolucion = self.devolucion(1)
        respuesta = self.dejar_pendiente(devolucion)
        devolucion.refresh_from_db()
        self.pago.refresh_from_db()
        self.producto.refresh_from_db()
        self.assertEqual(devolucion.estado, 'Recibida')
        self.assertIsNone(devolucion.monto_reembolso)
        self.assertIsNone(devolucion.fecha_reembolso)
        self.assertEqual(self.producto.stock, 6)
        self.assertEqual(self.pago.estado, PagoWebpay.APROBADO)
        self.assertContains(respuesta, 'NO se hizo en Webpay')
        self.assertContains(respuesta, 'Registrar reembolso manual')
        self.assertIn('Lo gestionaremos a mano', self.correo().body)
        detalle = self.detalle(devolucion)
        self.assertContains(detalle, 'Reembolso pendiente:')
        self.assertContains(detalle, 'value="10000"')
        self.assertContains(detalle, 'max="20000"')

    def test_respuesta_sin_exito_de_transbank_tambien_queda_pendiente(self):
        from unittest import mock
        devolucion = self.devolucion(1)
        with mock.patch('appPrincipal.webpay.reembolsar', return_value={**self.ANULADO, 'response_code': -1}), \
                self.assertLogs('appPrincipal.reembolsos', 'ERROR'):
            self.recibir(devolucion)
        devolucion.refresh_from_db()
        self.assertIsNone(devolucion.monto_reembolso)

    def test_si_falla_el_guardado_despues_de_reembolsar_queda_en_el_log_y_no_se_repite(self):
        from unittest import mock
        from django.db import DatabaseError
        devolucion = self.devolucion(2)
        with mock.patch('appPrincipal.webpay.reembolsar', return_value=self.ANULADO) as reembolsar, \
                mock.patch('appPrincipal.reembolsos._marcar_pago_si_quedo_en_cero', side_effect=DatabaseError), \
                self.assertLogs('appPrincipal.reembolsos', 'ERROR') as log:
            respuesta = self.recibir(devolucion)
            self.recibir(devolucion)
        reembolsar.assert_called_once()
        self.assertIn('AKAREEMB1', log.output[-1])
        self.assertIn('20000', log.output[-1])
        devolucion.refresh_from_db()
        self.assertEqual(devolucion.estado, 'Recibida')
        self.assertIsNone(devolucion.monto_reembolso)
        self.assertContains(respuesta, 'no se pudo guardar el registro')

    def test_no_se_registra_la_recepcion_dos_veces(self):
        from unittest import mock
        devolucion = self.devolucion(2)
        pendiente = self.devolucion(1, estado='Pendiente')
        with mock.patch('appPrincipal.webpay.reembolsar', return_value=self.ANULADO) as reembolsar:
            self.recibir(devolucion)
            segunda = self.recibir(devolucion)
            self.recibir(pendiente)
        reembolsar.assert_called_once()
        self.producto.refresh_from_db()
        self.assertEqual(self.producto.stock, 7)
        self.assertContains(segunda, 'Solo se registra la recepción de una devolución aprobada.')
        pendiente.refresh_from_db()
        self.assertEqual(pendiente.estado, 'Pendiente')

    def test_reembolso_manual_con_monto_valido(self):
        from unittest import mock
        from .models import PagoWebpay
        devolucion = self.devolucion(1)
        self.dejar_pendiente(devolucion)
        with mock.patch('appPrincipal.webpay.reembolsar') as reembolsar:
            respuesta = self.registrar_manual(devolucion, '10000')
        reembolsar.assert_not_called()
        devolucion.refresh_from_db()
        self.pago.refresh_from_db()
        self.assertEqual(devolucion.monto_reembolso, 10000)
        self.assertIsNotNone(devolucion.fecha_reembolso)
        self.assertEqual(self.pago.estado, PagoWebpay.APROBADO)
        self.assertContains(respuesta, 'Reembolso manual de $10.000 registrado.')
        self.assertNotContains(respuesta, '/admin-panel/devoluciones/reembolso-manual/')
        self.assertContains(self.registrar_manual(devolucion, '5000'), 'no tiene un reembolso pendiente')
        devolucion.refresh_from_db()
        self.assertEqual(devolucion.monto_reembolso, 10000)

    def test_reembolso_manual_no_supera_el_saldo_ni_acepta_montos_invalidos(self):
        devolucion = self.devolucion(1)
        self.dejar_pendiente(devolucion)
        self.assertContains(self.registrar_manual(devolucion, '20001'),
                            'El monto no puede superar el saldo por reembolsar ($20.000).')
        self.assertContains(self.registrar_manual(devolucion, '0'), 'El monto debe ser mayor que cero.')
        self.assertContains(self.registrar_manual(devolucion, 'abc'), 'solo con números')
        devolucion.refresh_from_db()
        self.assertIsNone(devolucion.monto_reembolso)

    def test_reembolso_manual_y_recepcion_solo_admin_y_por_post(self):
        devolucion = self.devolucion(1)
        self.dejar_pendiente(devolucion)
        recepcion = f'/admin-panel/devoluciones/recepcion/{devolucion.id}/'
        manual = f'/admin-panel/devoluciones/reembolso-manual/{devolucion.id}/'
        for url in [recepcion, manual]:
            self.assertEqual(self.client.get(url).status_code, 405, url)
        self.client.force_login(self.cliente)
        self.client.post(manual, {'monto': '10000'})
        devolucion.refresh_from_db()
        self.assertIsNone(devolucion.monto_reembolso)

    def test_reglas_de_transbank_no_llaman_si_no_se_permite(self):
        from unittest import mock
        from .models import PagoWebpay
        PagoWebpay.objects.filter(id=self.pago.id).update(tipo_pago='SI')
        parcial = self.devolucion(1)
        otra_venta = crear_venta(self.cliente, self.producto, cantidad=1)
        PagoWebpay.objects.create(usuario=self.cliente, venta=otra_venta, orden_compra='AKAREEMB2', token='token-2',
                                  monto=10000, metodo_envio='tienda', estado=PagoWebpay.APROBADO, tipo_pago='VN',
                                  fecha_transaccion=now() - timedelta(days=91))
        vencida = self.devolucion(1, venta=otra_venta)
        with mock.patch('appPrincipal.webpay.reembolsar') as reembolsar, \
                self.assertLogs('appPrincipal.reembolsos', 'ERROR'):
            self.assertContains(self.recibir(parcial), 'cuotas sin interés')
            self.assertContains(self.recibir(vencida), 'más de 90 días')
        reembolsar.assert_not_called()

    def test_devolucion_de_venta_presencial_no_llama_a_transbank(self):
        from unittest import mock
        from .models import ProductoVenta, Venta
        presencial = Venta.objects.create(canal=Venta.CANAL_TIENDA, metodo_pago=Venta.PAGO_EFECTIVO)
        ProductoVenta.objects.create(venta=presencial, producto=self.producto, cantidad=1, precio_unitario=10000)
        devolucion = self.devolucion(1, venta=presencial)
        with mock.patch('appPrincipal.webpay.reembolsar') as reembolsar:
            respuesta = self.recibir(devolucion)
        reembolsar.assert_not_called()
        devolucion.refresh_from_db()
        self.producto.refresh_from_db()
        self.assertEqual(devolucion.estado, 'Recibida')
        self.assertIsNone(devolucion.monto_reembolso)
        self.assertEqual(self.producto.stock, 6)
        self.assertNotContains(respuesta, 'Webpay')
        self.assertIn('mismo medio con que pagaste en la tienda', self.correo().body)

    def test_migracion_pasa_las_aprobadas_existentes_a_recibidas(self):
        import importlib
        from django.apps import apps
        migracion = importlib.import_module('appPrincipal.migrations.0019_anulacion_y_devolucion_recibida')
        aprobada, pendiente = self.devolucion(1), self.devolucion(1, estado='Pendiente')
        migracion.aprobadas_a_recibidas(apps, None)
        aprobada.refresh_from_db()
        pendiente.refresh_from_db()
        self.assertEqual((aprobada.estado, pendiente.estado), ('Recibida', 'Pendiente'))


class DevolucionCorreoTests(TestCase):
    def setUp(self):
        from .models import Devolucion
        self.producto = crear_producto(stock=5)
        self.cliente = crear_cliente()
        venta = crear_venta(self.cliente, self.producto, cantidad=2)
        self.devolucion = Devolucion.objects.create(usuario=self.cliente, venta=venta, producto=self.producto,
                                                    cantidad=1, motivo='Llegó roto')
        self.client.force_login(crear_cliente('jefe@example.com', is_staff=True))
        self.url = f'/admin-panel/devoluciones/responder/{self.devolucion.id}/'

    def responder(self, accion='aceptar', respuesta='Puedes traerlo a la tienda.'):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(self.url, {'accion': accion, 'respuesta': respuesta})

    def test_aprobar_envia_correo_al_cliente_con_la_respuesta(self):
        from django.core import mail
        self.responder()
        self.assertEqual(len(mail.outbox), 1)
        correo = mail.outbox[0]
        self.assertEqual(correo.to, ['cliente@example.com'])
        self.assertIn(f'Nº {self.devolucion.id} fue aprobada', correo.subject)
        html = correo.alternatives[0][0]
        for texto in [correo.body, html]:
            for dato in ['Puedes traerlo a la tienda.', 'Juego', '$10.000',
                         f'http://localhost:8000/devoluciones/{self.devolucion.id}/detalle/']:
                self.assertIn(dato, texto)

    def test_rechazar_envia_correo_de_rechazo_sin_monto(self):
        from django.core import mail
        self.responder('rechazar', 'El producto tiene daño por mal uso.')
        correo = mail.outbox[0]
        self.assertIn('fue rechazada', correo.subject)
        self.assertIn('SOLICITUD RECHAZADA', correo.body)
        self.assertNotIn('Monto a reembolsar', correo.body)

    def test_respuesta_vacia_o_accion_invalida_no_resuelve_ni_envia(self):
        from django.core import mail
        casos = [('aceptar', '   ', 'Escribe una respuesta'), ('borrar', 'ok', 'Elige si apruebas'),
                 ('aceptar', 'x' * 1001, 'no puede superar')]
        for accion, respuesta, error in casos:
            self.assertContains(self.responder(accion, respuesta), error)
        self.devolucion.refresh_from_db()
        self.assertEqual(self.devolucion.estado, 'Pendiente')
        self.assertEqual(mail.outbox, [])

    def test_el_formulario_conserva_lo_escrito_si_hay_error(self):
        respuesta = self.responder('', 'Texto a medio escribir')
        self.assertContains(respuesta, 'Texto a medio escribir</textarea>')

    def test_una_devolucion_ya_resuelta_no_reenvia_el_correo(self):
        from django.core import mail
        self.responder()
        self.responder('rechazar')
        self.assertEqual(len(mail.outbox), 1)

    def test_si_el_correo_falla_la_resolucion_igual_queda_guardada(self):
        from unittest import mock
        with mock.patch('django.core.mail.EmailMultiAlternatives.send', side_effect=OSError('SMTP caído')):
            respuesta = self.responder()
        self.assertRedirects(respuesta, '/admin-panel/devoluciones/', fetch_redirect_response=False)
        self.devolucion.refresh_from_db()
        self.assertEqual(self.devolucion.estado, 'Aprobada')


class ConfiguracionSitioTests(TestCase):
    def setUp(self):
        self.ps5 = crear_producto('Juego PS5', stock=2)
        self.otro_ps5 = crear_producto('Otro PS5')
        self.switch = crear_producto('Juego Switch', plataforma='switch')

    def configurar(self, **opciones):
        from .models import ConfiguracionSitio
        configuracion = ConfiguracionSitio.actual()
        for campo, valor in opciones.items():
            setattr(configuracion, campo, valor)
        configuracion.save()

    def ficha(self):
        return self.client.get(f'/producto/{self.ps5.id}/')

    def ocultar(self, *nombres):
        from .models import Categoria
        Categoria.objects.filter(nombre__in=nombres).update(visible_en_menu=False)

    def test_por_defecto_el_navbar_muestra_todas_las_categorias(self):
        from .constants import MENU_NAVBAR
        from .context_processors import url_categoria
        from .models import Categoria
        ids = dict(Categoria.objects.values_list('nombre', 'id'))
        html = self.client.get('/menu/').content.decode()
        for menu in MENU_NAVBAR:
            for _, entradas in menu['grupos']:
                for categoria, plataforma, _ in entradas:
                    self.assertIn(f'href="{url_categoria(ids[categoria], plataforma)}"', html, (categoria, plataforma))
        for menu in ['Videojuegos', 'Consolas', 'Accesorios', 'Figuras']:
            self.assertIn(f'<a href="#" role="button" aria-haspopup="true" aria-expanded="false">{menu}</a>', html)

    def test_una_categoria_oculta_sale_del_navbar_pero_su_pagina_sigue(self):
        from .models import Categoria
        self.ocultar('Videojuegos')
        url = f'/productos/{Categoria.objects.get(nombre="Videojuegos").id}/ps5/'
        respuesta = self.client.get('/menu/')
        self.assertNotContains(respuesta, f'href="{url}"')
        self.assertNotContains(respuesta, '<a href="#" role="button" aria-haspopup="true" aria-expanded="false">Videojuegos</a>')
        self.assertContains(self.client.get(url), 'Juego PS5')

        self.ocultar('Funko Pop')
        self.assertContains(self.client.get('/menu/'), '<a href="#" role="button" aria-haspopup="true" aria-expanded="false">Figuras</a>')
        self.ocultar('Amiibo')
        respuesta = self.client.get('/menu/')
        self.assertNotContains(respuesta, '<a href="#" role="button" aria-haspopup="true" aria-expanded="false">Figuras</a>')
        self.assertContains(respuesta, '<a href="#" role="button" aria-haspopup="true" aria-expanded="false">Consolas</a>')

    def test_barra_de_anuncio_por_defecto_editable_y_desactivable(self):
        from .models import ConfiguracionSitio
        respuesta = self.client.get('/menu/')
        self.assertContains(respuesta, 'class="anuncio-barra"')
        self.assertContains(respuesta, 'Gratis desde $24.990')
        self.configurar(texto_anuncio='Preventa <b>abierta</b>')
        self.assertContains(self.client.get('/menu/'), 'Preventa &lt;b&gt;abierta&lt;/b&gt;')
        self.client.force_login(crear_cliente('jefe@example.com', is_staff=True))
        self.assertNotContains(self.client.get('/admin-panel/'), 'anuncio-barra')
        self.configurar(mostrar_anuncio=False)
        self.assertNotContains(self.client.get('/menu/'), 'anuncio-barra')
        self.assertEqual(ConfiguracionSitio._meta.get_field('texto_anuncio').max_length, 150)

    def test_el_panel_exige_texto_si_la_barra_esta_activa(self):
        from .forms import ConfiguracionSitioForm
        base = {'productos_relacionados': 'categoria'}
        form = ConfiguracionSitioForm({**base, 'mostrar_anuncio': 'on', 'texto_anuncio': '   '})
        self.assertIn('texto_anuncio', form.errors)
        form = ConfiguracionSitioForm({**base, 'texto_anuncio': ''})
        self.assertTrue(form.is_valid(), form.errors)
        form = ConfiguracionSitioForm({**base, 'mostrar_anuncio': 'on', 'texto_anuncio': '  Envío\n gratis  '})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['texto_anuncio'], 'Envío gratis')

    def test_relacionados_de_la_misma_categoria_aleatorios_o_ninguno(self):
        self.assertEqual(list(self.ficha().context['productos_relacionados']), [self.otro_ps5])
        self.configurar(productos_relacionados='aleatorios')
        self.assertEqual(set(self.ficha().context['productos_relacionados']), {self.otro_ps5, self.switch})
        self.configurar(productos_relacionados='ninguno')
        self.assertNotContains(self.ficha(), 'También te podría interesar')

    def test_ocultar_opiniones_y_stock_en_la_ficha(self):
        self.assertContains(self.ficha(), 'Opiniones del Producto')
        self.assertContains(self.ficha(), '<strong>Stock:</strong>')
        self.configurar(mostrar_opiniones=False, mostrar_stock=False)
        respuesta = self.ficha()
        self.assertNotContains(respuesta, 'Opiniones del Producto')
        self.assertNotContains(respuesta, '<strong>Stock:</strong>')

    def test_ocultar_etiquetas_del_catalogo(self):
        self.assertContains(self.client.get('/menu/'), '¡Últimos!')
        self.configurar(mostrar_etiquetas=False)
        for url in ['/menu/', '/menu/?buscar=Juego', f'/productos/{self.ps5.categoria_id}/ps5/']:
            self.assertNotContains(self.client.get(url), 'badge-overlay', msg_prefix=url)

    def test_hay_un_solo_registro_de_configuracion(self):
        from .models import ConfiguracionSitio
        ConfiguracionSitio.actual()
        ConfiguracionSitio().save()
        self.assertEqual(ConfiguracionSitio.objects.count(), 1)


class ConfiguracionPanelTests(TestCase):
    url = '/admin-panel/configuracion/'

    def setUp(self):
        self.client.force_login(crear_cliente('jefe@example.com', is_staff=True))

    def categorias(self):
        from .models import Categoria
        return dict(Categoria.objects.values_list('nombre', 'id'))

    def datos(self, **cambios):
        datos = {'productos_relacionados': 'categoria', 'mostrar_opiniones': 'on', 'mostrar_etiquetas': 'on',
                 'mostrar_stock': 'on', 'categorias_visibles': list(self.categorias().values())}
        datos.update(cambios)
        return {clave: valor for clave, valor in datos.items() if valor is not None}

    def visibles(self):
        from .models import Categoria
        return set(Categoria.objects.filter(visible_en_menu=True).values_list('nombre', flat=True))

    def test_guarda_las_opciones(self):
        from .models import ConfiguracionSitio
        visibles = [id_ for nombre, id_ in self.categorias().items() if nombre != 'Accesorios']
        respuesta = self.client.post(self.url, self.datos(productos_relacionados='ninguno', mostrar_stock=None,
                                                          categorias_visibles=visibles), follow=True)
        self.assertContains(respuesta, 'Configuración guardada')
        configuracion = ConfiguracionSitio.actual()
        self.assertEqual(configuracion.productos_relacionados, 'ninguno')
        self.assertFalse(configuracion.mostrar_stock)
        self.assertTrue(configuracion.mostrar_opiniones)
        self.assertEqual(self.visibles(), {'Videojuegos', 'Consolas', 'Funko Pop', 'Amiibo'})

    def test_valores_invalidos_no_se_guardan(self):
        from .models import ConfiguracionSitio
        for cambio in [{'productos_relacionados': 'todos'}, {'categorias_visibles': ['9999']}]:
            respuesta = self.client.post(self.url, self.datos(**cambio))
            self.assertContains(respuesta, 'No se pudo guardar', msg_prefix=str(cambio))
        configuracion = ConfiguracionSitio.actual()
        self.assertEqual(configuracion.productos_relacionados, 'categoria')
        self.assertEqual(len(self.visibles()), 5)

    def test_solo_el_administrador_puede_entrar(self):
        from .models import ConfiguracionSitio
        self.client.force_login(crear_cliente())
        self.assertNotEqual(self.client.get(self.url).status_code, 200)
        self.client.post(self.url, self.datos(productos_relacionados='ninguno'))
        self.assertEqual(ConfiguracionSitio.actual().productos_relacionados, 'categoria')


GIF_1X1 = (b'GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00,'
           b'\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;')


class ModeloDeDatosTests(TestCase):
    def setUp(self):
        self.cliente = crear_cliente()
        self.producto = crear_producto('Juego', genero='Acción')

    def test_un_producto_no_se_repite_en_la_misma_venta(self):
        from django.db import IntegrityError, transaction
        from .models import ProductoVenta, Venta
        venta = Venta.objects.create(usuario=self.cliente)
        ProductoVenta.objects.create(venta=venta, producto=self.producto, cantidad=1, precio_unitario=10000)
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProductoVenta.objects.create(venta=venta, producto=self.producto, cantidad=1, precio_unitario=10000)
        self.assertEqual(venta.producto_venta.get().pk, (venta.id, self.producto.id))

    def test_tablas_de_detalle_con_clave_primaria_compuesta(self):
        from .models import (DetalleCompra, DetallePagoWebpay, Favorito, ItemCarritoProducto, ProductoVenta,
                             SimilitudProducto)
        esperadas = {
            ProductoVenta: ['venta', 'producto'], ItemCarritoProducto: ['carrito', 'producto'],
            DetalleCompra: ['compra', 'producto'], Favorito: ['usuario', 'producto'],
            DetallePagoWebpay: ['pago', 'producto'], SimilitudProducto: ['producto', 'producto_similar'],
        }
        for modelo, campos in esperadas.items():
            self.assertEqual([campo.name for campo in modelo._meta.pk_fields], campos, modelo.__name__)
            self.assertFalse(any(campo.name == 'id' for campo in modelo._meta.fields), modelo.__name__)

    def test_la_categoria_exige_plataforma_y_genero_cuando_corresponde(self):
        from django.core.exceptions import ValidationError
        from .models import Categoria, Producto
        juego = Producto(nombre='Sin datos', categoria=Categoria.objects.get(nombre='Videojuegos'))
        with self.assertRaises(ValidationError) as error:
            juego.clean()
        self.assertEqual(set(error.exception.message_dict), {'plataforma', 'genero'})
        consola = Producto(nombre='Consola', categoria=Categoria.objects.get(nombre='Consolas'))
        with self.assertRaises(ValidationError) as error:
            consola.clean()
        self.assertEqual(set(error.exception.message_dict), {'plataforma'})
        Producto(nombre='Funko', categoria=Categoria.objects.get(nombre='Funko Pop')).clean()

    def test_codigo_de_barra_vacio_queda_nulo_y_es_unico(self):
        from django.db import IntegrityError, transaction
        a = crear_producto('A', codigo_de_barra='')
        b = crear_producto('B', codigo_de_barra='')
        self.assertIsNone(a.codigo_de_barra)
        self.assertIsNone(b.codigo_de_barra)
        with self.assertRaises(IntegrityError), transaction.atomic():
            crear_producto('C', codigo_de_barra=self.producto.codigo_de_barra)

    def test_rut_vacio_queda_nulo(self):
        otro = crear_cliente('otro@example.com', rut='')
        self.assertIsNone(otro.rut)
        crear_cliente('tercero@example.com', rut='')

    def test_la_puntuacion_de_la_opinion_va_de_1_a_5(self):
        from django.db import IntegrityError, transaction
        from .models import Opinion
        for puntuacion in [0, 6]:
            with self.assertRaises(IntegrityError), transaction.atomic():
                Opinion.objects.create(usuario=self.cliente, producto=self.producto, comentario='x', puntuacion=puntuacion)
        Opinion.objects.create(usuario=self.cliente, producto=self.producto, comentario='x', puntuacion=5)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Opinion.objects.create(usuario=self.cliente, producto=self.producto, comentario='y', puntuacion=4)

    def test_similitud_entre_0_y_1_y_entre_productos_distintos(self):
        from decimal import Decimal
        from django.db import IntegrityError, transaction
        from django.utils.timezone import now
        from .models import SimilitudProducto
        otro = crear_producto('Otro')
        SimilitudProducto.objects.create(producto=self.producto, producto_similar=otro, puntaje=Decimal('0.8123'),
                                         fecha_calculo=now())
        tercero = crear_producto('Tercero')
        for similar, puntaje in [(tercero, Decimal('1.5')), (self.producto, Decimal('0.5'))]:
            with self.assertRaises(IntegrityError), transaction.atomic():
                SimilitudProducto.objects.create(producto=self.producto, producto_similar=similar, puntaje=puntaje,
                                                 fecha_calculo=now())
        self.assertEqual(self.producto.similitudes.get().producto_similar, otro)

    def test_la_devolucion_solo_admite_productos_de_esa_venta(self):
        from django.db import IntegrityError, transaction
        from .models import Devolucion
        venta = crear_venta(self.cliente, self.producto)
        otro = crear_producto('Otro')
        crear_venta(self.cliente, otro)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Devolucion.objects.create(usuario=self.cliente, venta=venta, producto=otro, motivo='x')
        Devolucion.objects.create(usuario=self.cliente, venta=venta, producto=self.producto, motivo='x')
        self.assertEqual(venta.devoluciones.get().producto, self.producto)

    def test_una_sola_imagen_principal_por_producto(self):
        from django.db import IntegrityError, transaction
        from .models import ImagenProducto
        ImagenProducto.objects.create(producto=self.producto, imagen='productos/b.png', orden=2)
        with self.assertRaises(IntegrityError), transaction.atomic():
            ImagenProducto.objects.create(producto=self.producto, imagen='productos/c.png', es_principal=True)
        self.assertEqual(self.producto.imagen_principal.name, 'productos/silent.png')
        self.assertEqual([i.name for i in self.producto.imagenes()], ['productos/silent.png', 'productos/b.png'])

    def test_sin_imagen_principal_marcada_se_usa_la_primera(self):
        from .models import ImagenProducto
        producto = crear_producto('Sin principal', imagen=None)
        self.assertIsNone(producto.imagen_principal)
        ImagenProducto.objects.create(producto=producto, imagen='productos/x.png', orden=1)
        self.assertEqual(producto.imagen_principal.name, 'productos/x.png')

    def test_el_detalle_copia_el_costo_y_la_ganancia_excluye_los_sin_costo(self):
        from .models import ProductoVenta, Venta
        from .reportes import ganancia, periodo_predefinido
        self.producto.costo = 6000
        self.producto.save()
        sin_costo = crear_producto('Sin costo')
        venta = Venta.objects.create(usuario=self.cliente)
        ProductoVenta.objects.create(venta=venta, producto=self.producto, cantidad=2, precio_unitario=10000)
        ProductoVenta.objects.create(venta=venta, producto=sin_costo, cantidad=1, precio_unitario=10000)
        self.assertEqual(venta.producto_venta.get(producto=self.producto).costo_unitario, 6000)
        self.assertIsNone(venta.producto_venta.get(producto=sin_costo).costo_unitario)
        reporte = ganancia(periodo_predefinido('mes'))
        self.assertEqual((reporte['ventas']['bruto'], reporte['costos']['bruto'], reporte['ganancia']['bruto']),
                         (20000, 12000, 8000))
        self.assertEqual((reporte['detalles_sin_costo'], reporte['productos_sin_costo']), (1, ['Sin costo']))

    def test_la_compra_suma_stock_solo_al_marcarse_recibida(self):
        from .models import Compra, DetalleCompra, Proveedor
        compra = Compra.objects.create(proveedor=Proveedor.objects.create(nombre='Distribuidora'))
        DetalleCompra.objects.create(compra=compra, producto=self.producto, cantidad=4, costo_unitario=5000)
        self.producto.refresh_from_db()
        self.assertEqual((compra.estado, self.producto.stock), (Compra.PENDIENTE, 5))
        self.assertTrue(compra.marcar_recibida())
        self.assertFalse(compra.marcar_recibida())
        self.producto.refresh_from_db()
        compra.refresh_from_db()
        self.assertEqual((compra.estado, self.producto.stock), (Compra.RECIBIDA, 9))
        self.assertIsNotNone(compra.fecha_recepcion)

    def test_el_comprobante_no_es_tributario(self):
        from .models import Comprobante, Venta
        venta = Venta.objects.create(usuario=self.cliente)
        self.client.force_login(self.cliente)
        respuesta = self.client.get(f'/comprobante/{venta.id}/')
        self.assertContains(respuesta, f'Comprobante de compra Nº {venta.id}')
        self.assertContains(respuesta, 'Documento no tributario')
        self.assertNotContains(respuesta, 'Timbre Electrónico SII')
        self.assertTrue(Comprobante.objects.filter(venta=venta).exists())
        self.assertEqual(venta.comprobante.archivo_pdf.field.upload_to, 'comprobantes/')

    def test_tablas_en_minuscula_sin_prefijo_y_columnas_comentadas(self):
        from django.apps import apps
        for modelo in apps.get_app_config('appPrincipal').get_models():
            self.assertEqual(modelo._meta.db_table, modelo._meta.db_table.lower(), modelo.__name__)
            self.assertFalse(modelo._meta.db_table.startswith('appPrincipal'), modelo.__name__)
            self.assertTrue(modelo._meta.db_table_comment, modelo.__name__)
            for campo in modelo._meta.local_concrete_fields:
                self.assertTrue(campo.db_comment, f'{modelo.__name__}.{campo.name}')


@override_settings(MEDIA_ROOT=__import__('tempfile').mkdtemp())
class ImagenesProductoPanelTests(TestCase):
    def setUp(self):
        from .models import Categoria, Genero, Plataforma
        self.client.force_login(crear_cliente('jefe@example.com', is_staff=True))
        self.base = {
            'codigo_de_barra': '7800001', 'nombre': 'Juego Nuevo', 'precio': '20000', 'stock': '5', 'stock_critico': '2',
            'descripcion': '', 'categoria': Categoria.objects.get(nombre='Videojuegos').id,
            'plataforma': Plataforma.objects.get(codigo='ps5').id, 'genero': Genero.objects.get(nombre='RPG').id,
            'imagenes-TOTAL_FORMS': '6', 'imagenes-INITIAL_FORMS': '0',
        }

    def foto(self, nombre):
        from django.core.files.uploadedfile import SimpleUploadedFile
        return SimpleUploadedFile(nombre, GIF_1X1, 'image/gif')

    def test_crea_el_producto_con_sus_imagenes_y_la_principal_elegida(self):
        from .models import Producto
        datos = {**self.base, 'imagenes-0-imagen': self.foto('a.gif'), 'imagenes-2-imagen': self.foto('b.gif'),
                 'principal': '2'}
        respuesta = self.client.post('/admin-panel/productos/agregar/', datos, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertTrue(respuesta.json()['success'], respuesta.content)
        producto = Producto.objects.get(nombre='Juego Nuevo')
        imagenes = list(producto.imagenes_producto.order_by('orden'))
        self.assertEqual([(i.orden, i.es_principal) for i in imagenes], [(1, None), (2, True)])
        self.assertTrue(producto.imagen_principal.name.endswith('b.gif'))

    def test_exige_plataforma_en_videojuegos_y_entre_1_y_6_imagenes(self):
        from .models import Producto
        respuesta = self.client.post('/admin-panel/productos/agregar/', {**self.base, 'plataforma': ''},
                                     HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        errores = respuesta.json()['errors']
        self.assertIn('plataforma', errores)
        respuesta = self.client.post('/admin-panel/productos/agregar/', self.base, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertIn('imagenes-TOTAL_FORMS', respuesta.json()['errors'])
        datos = {**self.base, 'imagenes-TOTAL_FORMS': '7'}
        datos.update({f'imagenes-{i}-imagen': self.foto(f'{i}.gif') for i in range(7)})
        respuesta = self.client.post('/admin-panel/productos/agregar/', datos, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertFalse(respuesta.json()['success'])
        self.assertFalse(Producto.objects.filter(nombre='Juego Nuevo').exists())

    def test_editar_cambia_la_principal_y_quita_imagenes(self):
        from .models import ImagenProducto
        producto = crear_producto('Editable', genero='RPG')
        segunda = ImagenProducto.objects.create(producto=producto, imagen='productos/otra.png', orden=2)
        primera = producto.imagenes_producto.get(es_principal=True)
        datos = {**self.base, 'codigo_de_barra': producto.codigo_de_barra, 'imagenes-TOTAL_FORMS': '6',
                 'imagenes-INITIAL_FORMS': '2', 'imagenes-0-id': primera.id, 'imagenes-0-producto': producto.id,
                 'imagenes-1-id': segunda.id, 'imagenes-1-producto': producto.id, 'principal': '1'}
        respuesta = self.client.post(f'/admin-panel/productos/editar/{producto.id}/', datos,
                                     HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertTrue(respuesta.json()['success'], respuesta.content)
        self.assertEqual(producto.imagen_principal.name, 'productos/otra.png')
        datos.update({'imagenes-1-DELETE': 'on', 'principal': '0'})
        self.client.post(f'/admin-panel/productos/editar/{producto.id}/', datos, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual([(i.imagen.name, i.es_principal) for i in producto.imagenes_producto.all()],
                         [('productos/silent.png', True)])


class LoginGoogleTests(TestCase):
    def test_el_boton_de_google_solo_aparece_con_credenciales(self):
        for url, texto in [('/login/', 'Continuar con Google'), ('/register/', 'Registrarse con Google')]:
            with self.subTest(url=url):
                with self.settings(GOOGLE_CLIENT_ID='', GOOGLE_CLIENT_SECRET=''):
                    self.assertNotContains(self.client.get(url), texto)
                with self.settings(GOOGLE_CLIENT_ID='id-de-prueba', GOOGLE_CLIENT_SECRET='secreto-de-prueba'):
                    respuesta = self.client.get(url)
                self.assertContains(respuesta, texto)
                self.assertContains(respuesta, 'action="/accounts/google/login/')

    def test_el_registro_de_allauth_esta_cerrado(self):
        self.client.post('/accounts/signup/', {'email': 'x@example.com', 'password1': 'Akaispace-2026!',
                                               'password2': 'Akaispace-2026!'})
        self.assertFalse(Usuario.objects.exists())

    def test_la_cuenta_de_google_toma_el_nombre_del_perfil(self):
        from unittest import mock
        from .cuentas_google import AdaptadorCuentaGoogle
        sociallogin = mock.Mock()
        sociallogin.account.extra_data = {'name': 'Ana Pérez'}
        sociallogin.user = Usuario(email='ana@gmail.com')
        with mock.patch('allauth.socialaccount.adapter.DefaultSocialAccountAdapter.populate_user',
                        return_value=sociallogin.user):
            usuario = AdaptadorCuentaGoogle().populate_user(None, sociallogin, {'email': 'ana@gmail.com'})
        self.assertEqual(usuario.nombre, 'Ana Pérez')

    def _registro_google(self, datos):
        from allauth.account.models import EmailAddress
        from allauth.socialaccount.models import SocialAccount, SocialLogin
        from django.contrib.sessions.middleware import SessionMiddleware
        from django.test import RequestFactory
        from .cuentas_google import RegistroGoogleForm
        sociallogin = SocialLogin(
            user=Usuario(email='ana@gmail.com', nombre='Ana Pérez'),
            account=SocialAccount(provider='google', uid='123'),
            email_addresses=[EmailAddress(email='ana@gmail.com', verified=True, primary=True)],
        )
        form = RegistroGoogleForm(data=datos, sociallogin=sociallogin)
        if not form.is_valid():
            return form, None
        request = RequestFactory().post('/accounts/3rdparty/signup/')
        SessionMiddleware(lambda r: None).process_request(request)
        return form, form.save(request)

    def test_la_cuenta_nueva_de_google_exige_la_politica_y_guarda_los_consentimientos(self):
        form, usuario = self._registro_google({'declaracion_edad': Usuario.MAYOR_18})
        self.assertIsNone(usuario)
        self.assertIn('acepta_privacidad', form.errors)
        self.assertFalse(Usuario.objects.exists())

        form, usuario = self._registro_google({'declaracion_edad': Usuario.MAYOR_18, 'acepta_privacidad': 'on',
                                               'email': 'otro@example.com'})
        usuario.refresh_from_db()
        self.assertEqual(usuario.email, 'ana@gmail.com')
        self.assertEqual(usuario.nombre, 'Ana Pérez')
        self.assertEqual(usuario.declaracion_edad, Usuario.MAYOR_18)
        self.assertIsNotNone(usuario.privacidad_aceptada_en)
        self.assertIsNone(usuario.datos_navegacion_autorizados_en)
        self.assertFalse(usuario.has_usable_password())


class VentaPresencialTests(TestCase):
    def setUp(self):
        self.juego = crear_producto('Juego', stock=5, codigo_de_barra='7801234567890', precio=20000, costo=12000)
        self.control = crear_producto('Control', stock=2, categoria='Accesorios', plataforma=None,
                                      codigo_de_barra='7809999999999', precio=5000)
        self.client.force_login(crear_cliente('jefe@example.com', is_staff=True))

    def registrar(self, filas, canal='tienda', metodo_pago='efectivo'):
        return self.client.post('/admin-panel/ventas/registrar/', {
            'producto': [producto.id for producto, _ in filas],
            'cantidad': [cantidad for _, cantidad in filas],
            'canal': canal, 'metodo_pago': metodo_pago,
        })

    def test_registrar_descuenta_stock_y_queda_como_venta_presencial(self):
        from .models import Comprobante, Envio, Venta
        respuesta = self.registrar([(self.juego, 2), (self.control, 1)], canal='whatsapp', metodo_pago='transferencia')

        venta = Venta.objects.get()
        self.assertRedirects(respuesta, f'/admin-panel/ventas/detalle/{venta.id}/?msg=registrada',
                             fetch_redirect_response=False)
        self.assertEqual((venta.canal, venta.metodo_pago, venta.usuario), ('whatsapp', 'transferencia', None))
        self.assertEqual((venta.subtotal, venta.envio, venta.total), (45000, 0, 45000))
        self.assertEqual(venta.producto_venta.get(producto=self.juego).costo_unitario, 12000)
        self.juego.refresh_from_db()
        self.control.refresh_from_db()
        self.assertEqual((self.juego.stock, self.control.stock), (3, 1))
        self.assertFalse(Envio.objects.exists())
        self.assertTrue(Comprobante.objects.filter(venta=venta).exists())

    def test_sin_stock_suficiente_no_se_registra_nada(self):
        from .models import Venta
        respuesta = self.registrar([(self.juego, 1), (self.control, 3)])

        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('Stock insuficiente para el producto Control (disponible: 2)', respuesta.context['error'])
        self.assertFalse(Venta.objects.exists())
        self.juego.refresh_from_db()
        self.assertEqual(self.juego.stock, 5)
        self.assertEqual([(fila['id'], fila['cantidad']) for fila in respuesta.context['items_ingresados']],
                         [(self.juego.id, '1'), (self.control.id, '3')])

    def test_el_mismo_producto_en_dos_filas_se_suma(self):
        from .models import Venta
        self.registrar([(self.juego, 2), (self.juego, 1)], metodo_pago='tarjeta')
        detalle = Venta.objects.get().producto_venta.get()
        self.assertEqual(detalle.cantidad, 3)
        self.juego.refresh_from_db()
        self.assertEqual(self.juego.stock, 2)

    def test_datos_invalidos_se_rechazan(self):
        from .models import Venta
        casos = [
            ([(self.juego, 1)], 'tienda', 'webpay'),
            ([(self.juego, 1)], 'tienda', ''),
            ([(self.juego, 1)], 'web', 'efectivo'),
            ([(self.juego, 0)], 'tienda', 'efectivo'),
            ([(self.juego, 'dos')], 'tienda', 'efectivo'),
            ([], 'tienda', 'efectivo'),
        ]
        for filas, canal, metodo_pago in casos:
            respuesta = self.registrar(filas, canal, metodo_pago)
            self.assertEqual(respuesta.status_code, 200, (filas, canal, metodo_pago))
            self.assertTrue(respuesta.context['error'])
        self.assertFalse(Venta.objects.exists())

    def test_producto_eliminado_no_se_puede_vender(self):
        from .models import Venta
        self.juego.delete()
        respuesta = self.registrar([(self.juego, 1)])
        self.assertIn('ya no está disponible', respuesta.context['error'])
        self.assertFalse(Venta.objects.exists())

    def test_buscar_por_codigo_de_barras_exacto_o_por_nombre(self):
        exacto = self.client.get('/admin-panel/ventas/buscar-productos/', {'q': '7801234567890'}).json()
        self.assertEqual([p['id'] for p in exacto['productos']], [self.juego.id])
        self.assertEqual(exacto['productos'][0]['stock'], 5)

        por_nombre = self.client.get('/admin-panel/ventas/buscar-productos/', {'q': 'contr'}).json()
        self.assertEqual([p['nombre'] for p in por_nombre['productos']], ['Control'])

        por_parte_del_codigo = self.client.get('/admin-panel/ventas/buscar-productos/', {'q': '780'}).json()
        self.assertEqual(len(por_parte_del_codigo['productos']), 2)

        self.juego.delete()
        eliminado = self.client.get('/admin-panel/ventas/buscar-productos/', {'q': '7801234567890'}).json()
        self.assertEqual(eliminado['productos'], [])

    def test_un_cliente_no_puede_registrar_ni_buscar(self):
        from .models import Venta
        self.client.force_login(crear_cliente())
        self.assertRedirects(self.registrar([(self.juego, 1)]), '/', fetch_redirect_response=False)
        self.assertRedirects(self.client.get('/admin-panel/ventas/buscar-productos/', {'q': 'Juego'}), '/',
                             fetch_redirect_response=False)
        self.assertFalse(Venta.objects.exists())

    def test_formulario_listado_detalle_y_comprobante(self):
        from .models import Venta
        self.assertEqual(self.client.get('/admin-panel/ventas/registrar/').status_code, 200)
        self.registrar([(self.juego, 1)])
        venta = Venta.objects.get()

        listado = self.client.get('/admin-panel/ventas/', {'canal': 'tienda'})
        self.assertEqual(list(listado.context['ventas']), [venta])
        self.assertEqual(list(self.client.get('/admin-panel/ventas/', {'canal': 'web'}).context['ventas']), [])

        detalle = self.client.get(f'/admin-panel/ventas/detalle/{venta.id}/')
        self.assertContains(detalle, 'Tienda física')
        self.assertContains(detalle, 'Efectivo')
        self.assertNotContains(detalle, f'/admin-panel/ventas/modificar/{venta.id}/')
        self.assertContains(self.client.get(f'/comprobante/{venta.id}/'), 'Tienda física')
        self.assertRedirects(self.client.get(f'/admin-panel/ventas/modificar/{venta.id}/'),
                             f'/admin-panel/ventas/detalle/{venta.id}/', fetch_redirect_response=False)

    def test_anular_repone_el_stock_una_vez_y_sale_del_grafico(self):
        from .models import Envio, Venta
        from .reportes import serie_ventas, ultimos_12_meses
        self.registrar([(self.juego, 2)])
        venta = Venta.objects.get()
        self.assertEqual(sum(serie_ventas(ultimos_12_meses())['totales']), 40000)

        self.client.post(f'/ventas/anular/{venta.id}/', {'motivo_anulacion': 'Error al registrar'})
        self.client.post(f'/ventas/anular/{venta.id}/', {'motivo_anulacion': 'Error al registrar'})

        venta.refresh_from_db()
        self.juego.refresh_from_db()
        self.assertTrue(venta.anulada)
        self.assertEqual(self.juego.stock, 5)
        self.assertFalse(Envio.objects.exists())
        self.assertEqual(sum(serie_ventas(ultimos_12_meses())['totales']), 0)
        self.assertContains(self.client.get(f'/admin-panel/ventas/detalle/{venta.id}/'), 'Venta Anulada')


class RecomendacionesTests(TestCase):
    def setUp(self):
        self.elden = crear_producto('Elden Ring', genero='RPG')
        self.demons = crear_producto("Demon's Souls", genero='RPG')
        self.bloodborne = crear_producto('Bloodborne', plataforma='ps4', genero='RPG')
        self.pokemon = crear_producto('Pokémon Escarlata', plataforma='switch', genero='RPG')
        self.gow = crear_producto('God of War', genero='Acción')
        self.consola = crear_producto('Consola PS5', categoria='Consolas')
        self.funko = crear_producto('Funko Kratos', categoria='Funko Pop', plataforma=None)

    def similares(self, producto):
        from .models import SimilitudProducto
        return list(SimilitudProducto.objects.filter(producto=producto).order_by('-puntaje', 'producto_similar_id')
                    .values_list('producto_similar__nombre', 'puntaje'))

    def autorizar(self, cliente):
        from django.utils import timezone
        cliente.datos_navegacion_autorizados_en = timezone.now()
        cliente.save()
        return cliente

    def interaccion(self, cliente, producto, tipo='vista'):
        from .models import InteraccionProducto
        InteraccionProducto.objects.create(usuario=cliente, producto=producto, tipo=tipo)

    def test_documento_de_etiquetas(self):
        from .recomendaciones import documento
        self.assertEqual(documento(self.elden), 'cat_videojuegos plat_ps5 fam_playstation gen_rpg')
        self.assertEqual(documento(self.consola), 'cat_consolas plat_ps5 fam_playstation')
        self.assertEqual(documento(self.funko), 'cat_funko_pop')

    def test_calcula_similares_con_la_familia_de_plataforma(self):
        from .recomendaciones import calcular_similitudes
        calcular_similitudes()
        similares = self.similares(self.elden)
        self.assertEqual(similares[0][0], "Demon's Souls")
        self.assertEqual(similares[0][1], 1)
        nombres = [nombre for nombre, _ in similares]
        self.assertLess(nombres.index('Bloodborne'), nombres.index('Pokémon Escarlata'))
        self.assertNotIn('Funko Kratos', nombres)
        self.assertNotIn('Elden Ring', nombres)
        self.assertTrue(all(0 < puntaje <= 1 for _, puntaje in similares))

    def test_guarda_como_maximo_10_similares(self):
        from .recomendaciones import TOP_SIMILARES, calcular_similitudes
        for numero in range(12):
            crear_producto(f'RPG {numero}', genero='RPG')
        calcular_similitudes()
        self.assertEqual(len(self.similares(self.elden)), TOP_SIMILARES)

    def test_desempata_por_unidades_vendidas_y_luego_id(self):
        from .recomendaciones import calcular_similitudes
        juegos = [crear_producto(f'RPG {numero}', genero='RPG') for numero in range(10)]
        crear_venta(crear_cliente(), juegos[-1], cantidad=3)
        calcular_similitudes()
        nombres = [nombre for nombre, _ in self.similares(self.elden)]
        self.assertIn('RPG 9', nombres)
        self.assertNotIn('RPG 8', nombres)

    def test_anonimo_en_la_ficha_ve_similares_con_stock(self):
        from django.contrib.auth.models import AnonymousUser
        from .recomendaciones import SIMILARES, calcular_similitudes, recomendar
        self.demons.stock = 0
        self.demons.save()
        calcular_similitudes()
        recomendaciones = recomendar(AnonymousUser(), self.elden)
        self.assertEqual(recomendaciones.tipo, SIMILARES)
        self.assertEqual(recomendaciones.productos[0], self.bloodborne)
        self.assertNotIn(self.demons, recomendaciones.productos)
        self.assertNotIn(self.elden, recomendaciones.productos)

    def test_anonimo_en_la_portada_ve_los_mas_vendidos(self):
        from django.contrib.auth.models import AnonymousUser
        from .recomendaciones import MAS_VENDIDOS, recomendar
        cliente = crear_cliente()
        crear_venta(cliente, self.funko, cantidad=5)
        crear_venta(cliente, self.consola, cantidad=2)
        recomendaciones = recomendar(AnonymousUser())
        self.assertEqual(recomendaciones.tipo, MAS_VENDIDOS)
        self.assertEqual(recomendaciones.productos[:2], [self.funko, self.consola])

    def test_las_ventas_anuladas_no_cuentan_como_vendidas(self):
        from django.utils import timezone
        from .recomendaciones import unidades_vendidas
        venta = crear_venta(crear_cliente(), self.funko, cantidad=5)
        venta.anulada_en = timezone.now()
        venta.save()
        self.assertNotIn(self.funko.id, unidades_vendidas())

    def test_cliente_que_autorizo_recibe_personalizadas_sin_lo_comprado_ni_el_carrito(self):
        from .models import Carrito, ItemCarritoProducto
        from .recomendaciones import PERSONALIZADAS, recomendar
        otro_switch = crear_producto('Xenoblade', plataforma='switch', genero='RPG')
        cliente = self.autorizar(crear_cliente())
        self.interaccion(cliente, self.pokemon)
        self.interaccion(cliente, otro_switch, 'carrito')
        crear_venta(cliente, self.pokemon)
        carrito = Carrito.objects.create(usuario=cliente)
        ItemCarritoProducto.objects.create(carrito=carrito, producto=otro_switch)
        recomendaciones = recomendar(cliente)
        self.assertEqual(recomendaciones.tipo, PERSONALIZADAS)
        self.assertNotIn(self.pokemon, recomendaciones.productos)
        self.assertNotIn(otro_switch, recomendaciones.productos)
        self.assertIn(recomendaciones.productos[0], [self.elden, self.demons, self.bloodborne])

    def test_lo_visto_hace_mas_de_7_dias_se_puede_volver_a_recomendar(self):
        from datetime import timedelta
        from django.db.models import F
        from .models import InteraccionProducto
        from .recomendaciones import recomendar
        cliente = self.autorizar(crear_cliente())
        self.interaccion(cliente, self.elden)
        self.assertNotIn(self.elden, recomendar(cliente).productos)
        InteraccionProducto.objects.update(fecha=F('fecha') - timedelta(days=8))
        self.assertEqual(recomendar(cliente).productos[0], self.elden)

    def test_en_la_ficha_las_personalizadas_consideran_el_producto_que_se_ve(self):
        from .recomendaciones import PERSONALIZADAS, recomendar
        cliente = self.autorizar(crear_cliente())
        for numero in range(3):
            self.interaccion(cliente, crear_producto(f'Aventura PS5 {numero}', genero='Aventura'))
        crear_producto('Ghost of Tsushima', genero='Aventura')
        control = crear_producto('Control Pro Switch', categoria='Accesorios', plataforma='switch')
        joycon = crear_producto('Joy-Con', categoria='Accesorios', plataforma='switch')
        en_la_ficha = recomendar(cliente, control)
        self.assertEqual(en_la_ficha.tipo, PERSONALIZADAS)
        self.assertEqual(en_la_ficha.productos[0], joycon)
        self.assertIn(self.pokemon, en_la_ficha.productos)
        self.assertEqual(recomendar(cliente).productos[0].nombre, 'Ghost of Tsushima')

    def test_sin_consentimiento_o_sin_historial_usa_el_arranque_en_frio(self):
        from .recomendaciones import MAS_VENDIDOS, SIMILARES, calcular_similitudes, recomendar
        sin_consentimiento = crear_cliente()
        self.interaccion(sin_consentimiento, self.funko)
        sin_historial = self.autorizar(crear_cliente('otro@example.com'))
        calcular_similitudes()
        for cliente in [sin_consentimiento, sin_historial]:
            with self.subTest(cliente=cliente.email):
                self.assertEqual(recomendar(cliente, self.elden).tipo, SIMILARES)
                self.assertEqual(recomendar(cliente).tipo, MAS_VENDIDOS)

    def test_crear_cambiar_el_genero_o_eliminar_un_producto_recalcula(self):
        from .models import Genero, SimilitudProducto
        with self.captureOnCommitCallbacks(execute=True):
            nuevo = crear_producto('Final Fantasy XVI', genero='RPG')
        self.assertIn('Final Fantasy XVI', [nombre for nombre, _ in self.similares(self.elden)])
        self.assertTrue(self.similares(nuevo))

        self.gow.genero = Genero.objects.get(nombre='RPG')
        with self.captureOnCommitCallbacks(execute=True) as recalculos:
            self.gow.save()
        self.assertEqual(len(recalculos), 1)
        self.assertEqual(self.similares(self.elden)[0][1], 1)

        with self.captureOnCommitCallbacks(execute=True) as recalculos:
            self.demons.delete()
        self.assertEqual(len(recalculos), 1)
        self.assertNotIn("Demon's Souls", [nombre for nombre, _ in self.similares(self.elden)])
        self.assertFalse(SimilitudProducto.objects.filter(producto=self.demons).exists())

    def test_cambiar_precio_o_stock_no_recalcula(self):
        self.elden.precio = 29990
        with self.captureOnCommitCallbacks() as recalculos:
            self.elden.save()
            self.elden.stock -= 1
            self.elden.save(update_fields=['stock'])
        self.assertEqual(recalculos, [])

    def test_seed_catalogo_recalcula_una_sola_vez(self):
        import tempfile
        archivo = tempfile.NamedTemporaryFile('w', suffix='.csv', encoding='utf-8', delete=False)
        archivo.write('codigo_de_barra,nombre,categoria,plataforma,genero,precio,costo,stock,stock_critico,descripcion\n'
                      '2000000000015,Elden Ring PS5,Videojuegos,ps5,RPG,39990,,4,5,\n'
                      '2000000000022,Bloodborne PS4,Videojuegos,ps4,RPG,19990,,4,5,\n')
        archivo.close()
        with self.settings(MEDIA_ROOT=tempfile.mkdtemp()), self.captureOnCommitCallbacks() as recalculos:
            call_command('seed_catalogo', archivo=archivo.name, verbosity=0)
        self.assertEqual(recalculos, [])
        nuevo = Producto.objects.get(codigo_de_barra='2000000000015')
        self.assertIn('Bloodborne PS4', [nombre for nombre, _ in self.similares(nuevo)])

    def test_comando_calcular_similitudes(self):
        from .models import SimilitudProducto
        call_command('calcular_similitudes', verbosity=0)
        self.assertTrue(SimilitudProducto.objects.filter(producto=self.elden).exists())


class InteraccionesTests(TestCase):
    def setUp(self):
        from django.utils import timezone
        self.producto = crear_producto(stock=3)
        self.cliente = crear_cliente(datos_navegacion_autorizados_en=timezone.now())
        self.client.force_login(self.cliente)

    def interacciones(self):
        from .models import InteraccionProducto
        return list(InteraccionProducto.objects.values_list('usuario', 'producto', 'tipo'))

    def ver_ficha(self):
        self.assertEqual(self.client.get(f'/producto/{self.producto.id}/').status_code, 200)

    def test_ver_la_ficha_registra_una_vista_y_recargar_antes_de_30_minutos_no_suma_otra(self):
        from datetime import timedelta
        from django.db.models import F
        from .models import InteraccionProducto
        self.ver_ficha()
        self.assertEqual(self.interacciones(), [(self.cliente.id, self.producto.id, 'vista')])
        self.ver_ficha()
        self.assertEqual(len(self.interacciones()), 1)
        InteraccionProducto.objects.update(fecha=F('fecha') - timedelta(minutes=31))
        self.ver_ficha()
        self.assertEqual(len(self.interacciones()), 2)

    def test_agregar_al_carrito_registra_la_interaccion_solo_si_se_pudo_agregar(self):
        self.client.post(f'/agregar/{self.producto.id}/', {'cantidad': 5})
        self.assertEqual(self.interacciones(), [])
        self.client.post(f'/agregar/{self.producto.id}/', {'cantidad': 1})
        self.assertEqual(self.interacciones(), [(self.cliente.id, self.producto.id, 'carrito')])

    def test_sin_consentimiento_o_sin_sesion_no_se_registra_nada(self):
        self.cliente.datos_navegacion_autorizados_en = None
        self.cliente.save()
        self.ver_ficha()
        self.client.post(f'/agregar/{self.producto.id}/', {'cantidad': 1})
        self.client.logout()
        self.ver_ficha()
        self.assertEqual(self.interacciones(), [])


class ConsentimientoNavegacionTests(TestCase):
    url = '/perfil/datos-navegacion/'

    def setUp(self):
        self.cliente = crear_cliente()
        self.client.force_login(self.cliente)

    def test_activar_desde_el_perfil_y_otra_vez_conserva_la_fecha(self):
        self.assertContains(self.client.get('/perfil/'), 'Activar recomendaciones personalizadas')
        respuesta = self.client.post(self.url, {'autoriza': 'on'})
        self.assertTrue(respuesta['Location'].startswith('/perfil/?notif='))
        self.cliente.refresh_from_db()
        self.assertIsNotNone(self.cliente.datos_navegacion_autorizados_en)
        self.assertContains(self.client.get('/perfil/'), 'Desactivar y eliminar mi historial')
        fecha = self.cliente.datos_navegacion_autorizados_en
        self.client.post(self.url, {'autoriza': 'on'})
        self.cliente.refresh_from_db()
        self.assertEqual(self.cliente.datos_navegacion_autorizados_en, fecha)

    def test_desactivar_elimina_solo_el_historial_del_cliente(self):
        from django.utils import timezone
        from .models import InteraccionProducto, Recomendacion
        producto = crear_producto()
        otro = crear_cliente('otro@example.com', datos_navegacion_autorizados_en=timezone.now())
        self.client.post(self.url, {'autoriza': 'on'})
        for usuario in [self.cliente, otro]:
            InteraccionProducto.objects.create(usuario=usuario, producto=producto, tipo='vista')
            Recomendacion.objects.create(usuario=usuario, producto=producto, ubicacion='home')
        self.client.post(self.url)
        self.cliente.refresh_from_db()
        self.assertIsNone(self.cliente.datos_navegacion_autorizados_en)
        self.assertEqual(list(InteraccionProducto.objects.values_list('usuario', flat=True)), [otro.id])
        self.assertEqual(list(Recomendacion.objects.values_list('usuario', flat=True)), [otro.id])

    def test_solo_por_post_y_con_sesion(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.client.logout()
        self.assertEqual(self.client.post(self.url, {'autoriza': 'on'}).status_code, 302)
        self.cliente.refresh_from_db()
        self.assertIsNone(self.cliente.datos_navegacion_autorizados_en)


class MostrarRecomendacionesTests(TestCase):
    def setUp(self):
        from .recomendaciones import calcular_similitudes
        self.elden = crear_producto('Elden Ring', genero='RPG')
        self.demons = crear_producto("Demon's Souls", genero='RPG')
        self.funko = crear_producto('Funko Kratos', categoria='Funko Pop', plataforma=None)
        crear_venta(crear_cliente('comprador@example.com'), self.funko, cantidad=3)
        calcular_similitudes()

    def activar(self, activa=True):
        from .models import ConfiguracionSitio
        configuracion = ConfiguracionSitio.actual()
        configuracion.mostrar_recomendaciones = activa
        configuracion.save()

    def ficha(self, producto):
        return self.client.get(f'/producto/{producto.id}/')

    def test_apagado_por_defecto_todo_sigue_como_antes(self):
        respuesta = self.client.get('/')
        self.assertIsNone(respuesta.context['recomendaciones'])
        self.assertNotContains(respuesta, 'Lo más vendido')
        respuesta = self.ficha(self.elden)
        self.assertContains(respuesta, 'También te podría interesar')
        self.assertEqual(list(respuesta.context['productos_relacionados']), [self.demons])

    def test_anonimo_ve_los_mas_vendidos_en_el_home_y_los_similares_en_la_ficha(self):
        self.activar()
        respuesta = self.client.get('/')
        self.assertContains(respuesta, 'Lo más vendido')
        self.assertEqual(respuesta.context['recomendaciones'].productos[0], self.funko)
        self.assertContains(respuesta, f'href="/producto/{self.funko.id}/"')
        respuesta = self.ficha(self.elden)
        self.assertContains(respuesta, 'Productos similares')
        self.assertNotContains(respuesta, 'También te podría interesar')
        self.assertEqual(respuesta.context['productos_relacionados'], [self.demons])

    def test_cliente_que_autorizo_ve_recomendado_para_ti(self):
        from django.utils import timezone
        from .models import InteraccionProducto
        self.activar()
        cliente = crear_cliente(datos_navegacion_autorizados_en=timezone.now())
        InteraccionProducto.objects.create(usuario=cliente, producto=self.elden, tipo='vista')
        self.client.force_login(cliente)
        respuesta = self.client.get('/')
        self.assertContains(respuesta, 'Recomendado para ti')
        self.assertEqual(respuesta.context['recomendaciones'].productos[0], self.demons)
        self.assertNotIn(self.elden, respuesta.context['recomendaciones'].productos)

    def test_el_panel_activa_el_interruptor_y_muestra_el_kpi_10(self):
        from .models import ConfiguracionSitio
        self.client.force_login(crear_cliente('jefe@example.com', is_staff=True))
        url = '/admin-panel/configuracion/'
        self.assertContains(self.client.get(url), 'Productos con todos sus atributos: <strong>3 de 3</strong>')
        self.client.post(url, {'productos_relacionados': 'categoria', 'mostrar_recomendaciones': 'on'})
        self.assertTrue(ConfiguracionSitio.actual().mostrar_recomendaciones)


class Kpi05Tests(TestCase):
    def setUp(self):
        from django.utils import timezone
        from .models import ConfiguracionSitio
        from .recomendaciones import calcular_similitudes
        self.elden = crear_producto('Elden Ring', genero='RPG')
        self.demons = crear_producto("Demon's Souls", genero='RPG')
        self.bloodborne = crear_producto('Bloodborne', plataforma='ps4', genero='RPG')
        calcular_similitudes()
        configuracion = ConfiguracionSitio.actual()
        configuracion.mostrar_recomendaciones = True
        configuracion.save()
        self.cliente = crear_cliente(datos_navegacion_autorizados_en=timezone.now())
        self.client.force_login(self.cliente)

    def mostradas(self):
        from .models import Recomendacion
        return list(Recomendacion.objects.order_by('posicion').values_list('producto', 'ubicacion', 'posicion'))

    def test_registra_las_mostradas_en_la_ficha_con_su_posicion_y_en_el_home(self):
        respuesta = self.client.get(f'/producto/{self.elden.id}/')
        self.assertEqual(self.mostradas(), [(self.demons.id, 'ficha', 1), (self.bloodborne.id, 'ficha', 2)])
        from .models import Recomendacion
        primera = Recomendacion.objects.get(posicion=1)
        self.assertContains(respuesta, f'href="/recomendacion/{primera.id}/"')
        Recomendacion.objects.all().delete()
        self.client.get('/')
        self.assertEqual({ubicacion for _, ubicacion, _ in self.mostradas()}, {'home'})
        self.assertEqual({producto for producto, _, _ in self.mostradas()}, {self.demons.id, self.bloodborne.id})

    def test_sin_consentimiento_no_se_registra_y_el_enlace_va_directo(self):
        self.client.logout()
        respuesta = self.client.get(f'/producto/{self.elden.id}/')
        self.assertEqual(self.mostradas(), [])
        self.assertContains(respuesta, f'href="/producto/{self.demons.id}/"')
        self.assertNotContains(respuesta, '/recomendacion/')

    def test_el_clic_se_marca_una_vez_y_abre_la_ficha(self):
        from .models import Recomendacion
        self.client.get(f'/producto/{self.elden.id}/')
        recomendacion = Recomendacion.objects.get(posicion=1)
        respuesta = self.client.get(f'/recomendacion/{recomendacion.id}/')
        self.assertRedirects(respuesta, f'/producto/{self.demons.id}/', fetch_redirect_response=False)
        recomendacion.refresh_from_db()
        primer_clic = recomendacion.clic_en
        self.assertIsNotNone(primer_clic)
        self.client.get(f'/recomendacion/{recomendacion.id}/')
        recomendacion.refresh_from_db()
        self.assertEqual(recomendacion.clic_en, primer_clic)

    def test_no_se_puede_marcar_el_clic_de_otro_cliente(self):
        from .models import Recomendacion
        self.client.get(f'/producto/{self.elden.id}/')
        recomendacion = Recomendacion.objects.get(posicion=1)
        self.client.force_login(crear_cliente('otro@example.com'))
        self.assertEqual(self.client.get(f'/recomendacion/{recomendacion.id}/').status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(f'/recomendacion/{recomendacion.id}/').status_code, 404)
        recomendacion.refresh_from_db()
        self.assertIsNone(recomendacion.clic_en)

    def test_tasa_de_clics_y_panel(self):
        from .models import Recomendacion
        from .recomendaciones import tasa_de_clics
        self.assertIsNone(tasa_de_clics()['tasa'])
        self.client.get(f'/producto/{self.elden.id}/')
        self.client.get(f'/recomendacion/{Recomendacion.objects.get(posicion=1).id}/')
        self.assertEqual(tasa_de_clics(), {'mostradas': 2, 'clics': 1, 'tasa': 50.0})
        self.client.force_login(crear_cliente('jefe@example.com', is_staff=True))
        self.assertContains(self.client.get('/admin-panel/configuracion/'), '<strong>50,0%</strong> (1 de 2 mostradas)')


class ConservacionNavegacionTests(TestCase):
    def setUp(self):
        from django.utils import timezone
        from .models import InteraccionProducto, Recomendacion
        self.producto = crear_producto()
        self.cliente = crear_cliente(datos_navegacion_autorizados_en=timezone.now())
        InteraccionProducto.objects.create(usuario=self.cliente, producto=self.producto, tipo='vista')
        Recomendacion.objects.create(usuario=self.cliente, producto=self.producto, ubicacion='home')

    def envejecer(self, dias):
        from datetime import timedelta
        from django.db.models import F
        from .models import InteraccionProducto, Recomendacion
        InteraccionProducto.objects.update(fecha=F('fecha') - timedelta(days=dias))
        Recomendacion.objects.update(mostrada_en=F('mostrada_en') - timedelta(days=dias))

    def cantidades(self):
        from .models import InteraccionProducto, Recomendacion
        return InteraccionProducto.objects.count(), Recomendacion.objects.count()

    def test_conserva_la_navegacion_de_menos_de_24_meses_y_borra_la_mas_antigua(self):
        from .recomendaciones import eliminar_navegacion_antigua
        self.envejecer(700)
        self.assertEqual(eliminar_navegacion_antigua(), (0, 0))
        self.assertEqual(self.cantidades(), (1, 1))
        self.envejecer(31)
        self.assertEqual(eliminar_navegacion_antigua(), (1, 1))
        self.assertEqual(self.cantidades(), (0, 0))

    def test_comando_diario_borra_lo_antiguo_y_recalcula(self):
        from .models import SimilitudProducto
        crear_producto('Otro juego')
        self.envejecer(731)
        call_command('mantener_recomendaciones', verbosity=0)
        self.assertEqual(self.cantidades(), (0, 0))
        self.assertTrue(SimilitudProducto.objects.exists())

    def test_eliminar_la_cuenta_borra_su_navegacion(self):
        otro = crear_cliente('otro@example.com')
        from .models import InteraccionProducto
        InteraccionProducto.objects.create(usuario=otro, producto=self.producto, tipo='vista')
        self.cliente.delete()
        self.cliente.refresh_from_db()
        self.assertIsNone(self.cliente.datos_navegacion_autorizados_en)
        self.assertEqual(list(InteraccionProducto.objects.values_list('usuario', flat=True)), [otro.id])
        self.assertEqual(self.cantidades(), (1, 0))


def crear_venta_en(fecha, total, canal='web', metodo_pago='webpay', usuario=None, anulada=False):
    from django.utils import timezone
    from .models import Venta
    venta = Venta.objects.create(usuario=usuario, canal=canal, metodo_pago=metodo_pago, total=total)
    Venta.objects.filter(id=venta.id).update(fecha=fecha, anulada_en=timezone.now() if anulada else None)
    return venta


class PeriodoReportesTests(TestCase):
    def test_neto_es_el_bruto_sin_iva(self):
        from .reportes import bruto_y_neto, neto
        self.assertEqual(neto(11900), 10000)
        self.assertEqual(bruto_y_neto(30000), {'bruto': 30000, 'neto': 25210, 'iva': 4790})

    def test_periodos_predefinidos_y_el_anterior(self):
        from datetime import date
        from .reportes import periodo_predefinido
        hoy = date(2026, 10, 30)
        mes = periodo_predefinido('mes', hoy)
        self.assertEqual((mes.desde, mes.hasta), (date(2026, 10, 1), hoy))
        self.assertEqual((mes.anterior().desde, mes.anterior().hasta), (date(2026, 9, 1), date(2026, 9, 30)))
        anterior = periodo_predefinido('mes_anterior', hoy)
        self.assertEqual((anterior.desde, anterior.hasta), (date(2026, 9, 1), date(2026, 9, 30)))
        self.assertEqual(anterior.anterior().hasta, date(2026, 8, 31))
        siete = periodo_predefinido('7d', hoy)
        self.assertEqual((siete.anterior().desde, siete.anterior().hasta), (date(2026, 10, 17), date(2026, 10, 23)))
        self.assertEqual(mes.nombre, '1 al 30 oct 2026')

    def test_rango_personalizado_y_errores(self):
        from datetime import date, timedelta
        from django.utils import timezone
        from .reportes import periodo_desde_request
        periodo, errores = periodo_desde_request({'desde': '2026-01-05', 'hasta': '2026-02-10'})
        self.assertEqual((periodo.desde, periodo.hasta, errores), (date(2026, 1, 5), date(2026, 2, 10), []))
        manana = (timezone.localdate() + timedelta(days=1)).isoformat()
        periodo, errores = periodo_desde_request({'hasta': manana})
        self.assertEqual(periodo.clave, 'mes')
        self.assertEqual(errores, ["Las fechas no pueden ser futuras."])
        _, errores = periodo_desde_request({'desde': '2026-02-10', 'hasta': '2026-01-05'})
        self.assertEqual(len(errores), 1)
        periodo, errores = periodo_desde_request({'desde': '2026-02-31'})
        self.assertEqual((periodo.clave, errores), ('mes', []))


class ReportesVentasTests(TestCase):
    def setUp(self):
        from datetime import date, datetime
        from django.utils import timezone
        from .reportes import Periodo
        self.periodo = Periodo(date(2026, 3, 1), date(2026, 3, 31))
        self.en_marzo = timezone.make_aware(datetime(2026, 3, 15, 12))

    def test_totales_de_todos_los_canales_sin_anuladas(self):
        from datetime import datetime
        from django.utils import timezone
        from .reportes import totales_ventas, ventas_por_canal
        crear_venta_en(self.en_marzo, 20000)
        crear_venta_en(self.en_marzo, 10000, canal='tienda', metodo_pago='efectivo')
        crear_venta_en(self.en_marzo, 50000, anulada=True)
        crear_venta_en(timezone.make_aware(datetime(2026, 4, 1, 0, 5)), 99000)
        totales = totales_ventas(self.periodo)
        self.assertEqual((totales['bruto'], totales['cantidad'], totales['ticket_promedio']), (30000, 2, 15000))
        self.assertEqual(totales['neto'], 25210)
        canales = {fila['clave']: fila for fila in ventas_por_canal(self.periodo)}
        self.assertEqual(canales['tienda']['total'], 10000)
        self.assertEqual(canales['whatsapp']['cantidad'], 0)
        self.assertEqual(canales['web']['porcentaje'], 66.7)

    def test_serie_por_dia_separa_los_canales(self):
        from .reportes import serie_ventas
        crear_venta_en(self.en_marzo, 20000)
        crear_venta_en(self.en_marzo, 5000, canal='whatsapp', metodo_pago='transferencia')
        serie = serie_ventas(self.periodo)
        self.assertTrue(serie['por_dia'])
        self.assertEqual(len(serie['etiquetas']), 31)
        datos = {canal['clave']: canal['datos'] for canal in serie['series']}
        self.assertEqual(datos['web'][14], 20000)
        self.assertEqual(datos['whatsapp'][14], 5000)
        self.assertEqual(serie['filas'][14], {'etiqueta': '15/03', 'valores': [20000, 0, 5000], 'total': 25000})

    def test_ganancia_bruta_neta_y_productos_sin_costo(self):
        from .models import ProductoVenta
        from .reportes import ganancia
        con_costo = crear_producto('Con costo', costo=5950)
        sin_costo = crear_producto('Sin costo')
        venta = crear_venta_en(self.en_marzo, 0)
        ProductoVenta.objects.create(venta=venta, producto=con_costo, cantidad=2, precio_unitario=11900)
        ProductoVenta.objects.create(venta=venta, producto=sin_costo, cantidad=1, precio_unitario=10000)
        datos = ganancia(self.periodo)
        self.assertEqual(datos['ventas'], {'bruto': 23800, 'neto': 20000, 'iva': 3800})
        self.assertEqual(datos['ganancia'], {'bruto': 11900, 'neto': 10000})
        self.assertEqual(datos['margen'], 50.0)
        self.assertEqual(datos['productos_sin_costo'], ['Sin costo'])

    def test_mas_vendidos_y_stock_critico(self):
        from .models import ProductoVenta
        from .reportes import mas_vendidos, stock_critico
        poco = crear_producto('Poco', stock=10)
        mucho = crear_producto('Mucho', stock=0)
        venta = crear_venta_en(self.en_marzo, 0)
        ProductoVenta.objects.create(venta=venta, producto=poco, cantidad=1, precio_unitario=1000)
        ProductoVenta.objects.create(venta=venta, producto=mucho, cantidad=3, precio_unitario=1000)
        self.assertEqual([fila['nombre'] for fila in mas_vendidos(self.periodo)], ['Mucho', 'Poco'])
        self.assertEqual(list(stock_critico()), [mucho])

    def test_caja_suma_efectivo_e_ingresos_y_resta_retiros(self):
        from .models import MovimientoCaja
        from .reportes import caja
        crear_venta_en(self.en_marzo, 8000, canal='tienda', metodo_pago='efectivo')
        crear_venta_en(self.en_marzo, 9000, canal='tienda', metodo_pago='tarjeta')
        MovimientoCaja.objects.create(tipo='ingreso', monto=2000, motivo='Sencillo', fecha=self.en_marzo)
        MovimientoCaja.objects.create(tipo='retiro', monto=5000, motivo='Pago flete', fecha=self.en_marzo)
        datos = caja(self.periodo)
        self.assertEqual((datos['ventas_efectivo'], datos['ingresos'], datos['retiros']), (8000, 2000, 5000))
        self.assertEqual(datos['saldo_efectivo'], 5000)

    def test_reporte_de_compras(self):
        from datetime import date
        from .models import Compra, Proveedor
        from .reportes import compras
        proveedor = Proveedor.objects.create(nombre='Distribuidora')
        Compra.objects.create(proveedor=proveedor, fecha=date(2026, 3, 2), total=119000)
        Compra.objects.create(proveedor=proveedor, fecha=date(2026, 4, 2), total=50000)
        datos = compras(self.periodo)
        self.assertEqual((datos['bruto'], datos['neto'], datos['cantidad'], datos['pendientes']), (119000, 100000, 1, 1))


class KpiTests(TestCase):
    def setUp(self):
        from datetime import date
        from .reportes import mes_de
        self.hoy = date(2026, 3, 20)
        self.mes = mes_de(self.hoy)

    def fecha(self, dia, mes=3, anio=2026):
        from datetime import datetime
        from django.utils import timezone
        return timezone.make_aware(datetime(anio, mes, dia, 12))

    def test_kpi01_resta_la_linea_base(self):
        from .reportes import kpi01
        for _ in range(20):
            crear_venta_en(self.fecha(5), 1000)
        crear_venta_en(self.fecha(5), 1000, canal='tienda', metodo_pago='efectivo')
        sin_linea_base = kpi01(self.mes, None)
        self.assertEqual((sin_linea_base['valor'], sin_linea_base['ventas_web']), (None, 20))
        datos = kpi01(self.mes, 3)
        self.assertEqual((datos['valor'], datos['cumple']), (17, True))
        self.assertFalse(kpi01(self.mes, 10)['cumple'])

    def test_kpi03_tasa_de_recompra_en_6_meses(self):
        from .reportes import kpi03
        fiel, nuevo, antiguo = crear_cliente('fiel@example.com'), crear_cliente('nuevo@example.com'), crear_cliente()
        crear_venta_en(self.fecha(1), 1000, usuario=fiel)
        crear_venta_en(self.fecha(10, mes=1), 1000, usuario=fiel)
        crear_venta_en(self.fecha(2), 1000, usuario=nuevo)
        crear_venta_en(self.fecha(1, mes=9, anio=2025), 1000, usuario=antiguo)
        crear_venta_en(self.fecha(3), 1000, canal='tienda', metodo_pago='efectivo')
        datos = kpi03(self.hoy)
        self.assertEqual((datos['recurrentes'], datos['clientes'], datos['valor']), (1, 2, 50.0))
        self.assertTrue(datos['cumple'])

    def test_kpi04_cuenta_los_carritos_pagados_aunque_esten_vacios(self):
        from .models import Carrito, ItemCarritoProducto
        from .reportes import kpi04
        producto = crear_producto()
        pagado = Carrito.objects.create(usuario=crear_cliente('a@example.com'))
        pagado.cerrar()
        con_productos = Carrito.objects.create(usuario=crear_cliente('b@example.com'))
        ItemCarritoProducto.objects.create(carrito=con_productos, producto=producto, cantidad=2)
        Carrito.objects.create(usuario=crear_cliente('c@example.com'))
        Carrito.todos.update(creado_en=self.fecha(4))
        datos = kpi04(self.mes)
        self.assertEqual((datos['pagados'], datos['con_productos'], datos['valor']), (1, 2, 50.0))
        self.assertTrue(datos['cumple'])

    def test_kpi05_solo_las_recomendaciones_del_mes(self):
        from .models import Recomendacion
        from .reportes import kpi05
        cliente, producto = crear_cliente(), crear_producto()
        con_clic = Recomendacion.objects.create(usuario=cliente, producto=producto, ubicacion='home',
                                                clic_en=self.fecha(6))
        sin_clic = Recomendacion.objects.create(usuario=cliente, producto=producto, ubicacion='home')
        otro_mes = Recomendacion.objects.create(usuario=cliente, producto=producto, ubicacion='ficha')
        Recomendacion.objects.filter(id__in=[con_clic.id, sin_clic.id]).update(mostrada_en=self.fecha(6))
        Recomendacion.objects.filter(id=otro_mes.id).update(mostrada_en=self.fecha(7, mes=4))
        datos = kpi05(self.mes)
        self.assertEqual((datos['clics'], datos['mostradas'], datos['valor']), (1, 2, 50.0))

    def test_kpi10_y_historial(self):
        from .reportes import historial_kpi, kpi10
        crear_producto(genero='Deportes')
        self.assertEqual(kpi10()['valor'], 100.0)
        crear_producto('Sin género')
        self.assertEqual(kpi10()['valor'], 50.0)
        historial = historial_kpi(None, hoy=self.hoy)
        self.assertEqual([fila['nombre'] for fila in historial][:2], ['marzo 2026', 'febrero 2026'])
        self.assertTrue(historial[0]['en_curso'])


class PanelReportesTests(TestCase):
    def setUp(self):
        self.client.force_login(crear_cliente('jefe@example.com', is_staff=True))

    def test_dashboard_y_cada_reporte_responden(self):
        producto = crear_producto(costo=5000)
        crear_venta(crear_cliente(), producto)
        self.assertContains(self.client.get('/admin-panel/'), 'Ventas de los últimos 12 meses')
        for vista in ['ventas', 'ganancia', 'productos', 'caja', 'compras', 'indicadores']:
            respuesta = self.client.get('/admin-panel/reportes/', {'vista': vista, 'periodo': 'anio'})
            self.assertEqual(respuesta.status_code, 200, vista)
            self.assertEqual(respuesta.context['vista'], vista)

    def test_un_cliente_no_entra_a_reportes(self):
        self.client.force_login(crear_cliente('otro@example.com'))
        self.assertRedirects(self.client.get('/admin-panel/reportes/'), '/', fetch_redirect_response=False)

    def test_registrar_movimiento_de_caja(self):
        from .models import MovimientoCaja
        self.client.post('/admin-panel/reportes/caja/', {'tipo': 'retiro', 'monto': '15000', 'motivo': 'Pago flete'})
        self.assertEqual(MovimientoCaja.objects.get().monto, 15000)
        respuesta = self.client.post('/admin-panel/reportes/caja/', {'tipo': 'retiro', 'monto': '0', 'motivo': ''},
                                     follow=True)
        self.assertContains(respuesta, 'No se registró el movimiento')
        self.assertEqual(MovimientoCaja.objects.count(), 1)

    def test_linea_base_de_kpi01_en_configuracion(self):
        from .models import ConfiguracionSitio
        self.client.post('/admin-panel/configuracion/', {'productos_relacionados': 'categoria', 'kpi01_linea_base': '12'})
        self.assertEqual(ConfiguracionSitio.actual().kpi01_linea_base, 12)


class ComprasPanelTests(TestCase):
    def setUp(self):
        self.client.force_login(crear_cliente('jefe@example.com', is_staff=True))
        self.producto = crear_producto(stock=2)

    def registrar(self, **extra):
        datos = {'proveedor': 'Distribuidora Sur', 'rut': '', 'numero_documento': 'F-100',
                 'producto': [self.producto.id], 'cantidad': ['5'], 'costo_unitario': ['7000'], **extra}
        return self.client.post('/admin-panel/compras/registrar/', datos)

    def test_compra_recibida_suma_stock_y_actualiza_el_costo(self):
        from .models import Compra
        self.registrar(recibida='on')
        compra = Compra.objects.get()
        self.assertEqual((compra.estado, compra.total, compra.proveedor.nombre), ('recibida', 35000, 'Distribuidora Sur'))
        self.producto.refresh_from_db()
        self.assertEqual((self.producto.stock, self.producto.costo), (7, 7000))

    def test_compra_pendiente_no_toca_el_stock_hasta_recibirla(self):
        from .models import Compra
        self.registrar()
        compra = Compra.objects.get()
        self.producto.refresh_from_db()
        self.assertEqual(self.producto.stock, 2)
        self.client.post(f'/admin-panel/compras/{compra.id}/recibir/')
        self.client.post(f'/admin-panel/compras/{compra.id}/recibir/')
        self.producto.refresh_from_db()
        self.assertEqual(self.producto.stock, 7)

    def test_reutiliza_el_proveedor_y_valida_los_datos(self):
        from .models import Compra, Proveedor
        self.registrar()
        self.registrar(proveedor='distribuidora sur')
        self.assertEqual(Proveedor.objects.count(), 1)
        self.assertContains(self.registrar(costo_unitario=['0']), 'Ingresa el costo unitario')
        self.assertContains(self.registrar(rut='11.111.111-2'), 'RUT')
        self.assertEqual(Compra.objects.count(), 2)

    def test_solo_se_elimina_una_compra_pendiente(self):
        from .models import Compra
        self.registrar(recibida='on')
        recibida = Compra.objects.get()
        self.client.post(f'/admin-panel/compras/{recibida.id}/eliminar/')
        self.assertTrue(Compra.objects.filter(id=recibida.id).exists())
        self.registrar()
        pendiente = Compra.objects.get(estado='pendiente')
        self.client.post(f'/admin-panel/compras/{pendiente.id}/eliminar/')
        self.assertFalse(Compra.objects.filter(id=pendiente.id).exists())


class FormulariosDeCuentaTests(TestCase):
    def test_editar_perfil_valida_y_guarda_con_formato(self):
        cliente = crear_cliente(region='LOS RIOS', ciudad='Valdivia', direccion='Picarte 1', telefono='+56 9 11111111')
        self.client.force_login(cliente)
        respuesta = self.client.post('/editar/', {'nombre': 'Cliente Prueba', 'telefono': '12', 'region': 'LOS RIOS',
                                                  'ciudad': 'Osorno', 'direccion': '123'})
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(set(respuesta.context['form'].errors), {'telefono', 'ciudad', 'direccion'})
        cliente.refresh_from_db()
        self.assertEqual(cliente.ciudad, 'Valdivia')

        respuesta = self.client.post('/editar/', {'nombre': 'Cliente Prueba', 'telefono': '22223333', 'region': 'LOS LAGOS',
                                                  'ciudad': 'Osorno', 'direccion': '  Calle   Nueva 45 '})
        self.assertRedirects(respuesta, '/perfil/?notif=Tus+datos+se+actualizaron+correctamente.&type=success',
                             fetch_redirect_response=False)
        cliente.refresh_from_db()
        self.assertEqual((cliente.telefono, cliente.region, cliente.ciudad, cliente.direccion),
                         ('+56 9 22223333', 'LOS LAGOS', 'Osorno', 'Calle Nueva 45'))

        self.client.post('/editar/', {'nombre': 'Cliente Prueba', 'telefono': '22223333', 'region': '', 'ciudad': 'Santiago',
                                      'direccion': 'Calle 1'})
        cliente.refresh_from_db()
        self.assertEqual(cliente.ciudad, 'Osorno')

    def test_crear_usuario_desde_el_panel_devuelve_errores_por_campo(self):
        self.client.force_login(crear_cliente('jefe@example.com', is_staff=True))
        respuesta = self.client.post('/admin-panel/usuarios/crear/', {'nombre': 'Ñandú 2', 'email': 'malo',
                                                                     'region': 'LOS RIOS'})
        self.assertEqual(respuesta.status_code, 400)
        errores = respuesta.json()['errors']
        self.assertEqual(errores['rut'], ['Ingresa el RUT.'])
        self.assertIn('nombre', errores)
        self.assertIn('email', errores)
        self.assertIn('ciudad', errores)
        self.assertEqual(errores['contraseña'], ['Ingresa una contraseña.'])

        datos = {'nombre': 'Sofía Muñoz', 'email': 'sofia@example.com', 'rut': '12343455-2',
                 'contraseña': 'Akaispace-2026!', 'confirmar_contraseña': 'Akaispace-2026!'}
        self.assertTrue(self.client.post('/admin-panel/usuarios/crear/', datos).json()['success'])
        self.assertEqual(Usuario.objects.get(email='sofia@example.com').nombre, 'Sofía Muñoz')

    def test_reclamo_vacio_muestra_el_error_y_conserva_lo_escrito(self):
        from .models import Reclamo, Venta
        cliente = crear_cliente()
        venta = Venta.objects.create(usuario=cliente, metodo_envio='tienda')
        self.client.force_login(cliente)
        respuesta = self.client.post(f'/crear_reclamo/{venta.id}/', {'asunto': 'Llegó roto', 'descripcion': '   '})
        self.assertContains(respuesta, 'Describe qué pasó con tu compra.')
        self.assertContains(respuesta, 'value="Llegó roto"')
        self.assertFalse(Reclamo.objects.exists())
        self.client.post(f'/crear_reclamo/{venta.id}/', {'asunto': 'Llegó roto', 'descripcion': 'La caja venía abierta'})
        self.assertEqual(Reclamo.objects.get().asunto, 'Llegó roto')


class SubidaDeFotosTests(TestCase):
    def foto(self, nombre, formato='PNG', relleno=0, tipo='image/png'):
        import io
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile
        datos = io.BytesIO()
        Image.new('RGB', (4, 4), 'blue').save(datos, formato)
        return SimpleUploadedFile(nombre, datos.getvalue() + b'\0' * relleno, content_type=tipo)

    def formularios(self, archivo_fn):
        from .forms import DestacadoForm, ImagenDevolucionForm, ImagenProductoForm
        from .models import Destacado
        portada = DestacadoForm({'seccion': Destacado.SECCION_LANZAMIENTOS, 'titulo': 't', 'orden': 0},
                                {'imagen': archivo_fn()})
        return [ImagenDevolucionForm({}, {'imagen': archivo_fn()}), ImagenProductoForm({}, {'imagen': archivo_fn()}),
                portada]

    def test_rechaza_lo_que_no_es_foto_aunque_tenga_nombre_de_foto(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        casos = [lambda: SimpleUploadedFile('nota.txt', b'hola', 'text/plain'),
                 lambda: SimpleUploadedFile('falso.jpg', b'no soy una imagen', 'image/jpeg'),
                 lambda: SimpleUploadedFile('x.png', b'<script>alert(1)</script>', 'image/png'),
                 lambda: self.foto('foto.txt'),
                 lambda: self.foto('foto.bmp', 'BMP', tipo='image/bmp'),
                 lambda: self.foto('foto.tif', 'TIFF', tipo='image/tiff')]
        for caso in casos:
            for form in self.formularios(caso):
                form.is_valid()
                self.assertIn('imagen', form.errors, (caso().name, type(form).__name__))

    def test_rechaza_fotos_de_mas_de_8_mb(self):
        for form in self.formularios(lambda: self.foto('grande.png', relleno=9 * 1024 * 1024)):
            form.is_valid()
            self.assertIn('el máximo es 8 MB', form.errors['imagen'][0])

    def test_acepta_fotos_validas_y_corrige_la_extension(self):
        for formato, nombre in [('JPEG', 'a.jpg'), ('PNG', 'b.png'), ('WEBP', 'c.webp'), ('GIF', 'd.gif')]:
            for form in self.formularios(lambda: self.foto(nombre, formato)):
                form.is_valid()
                self.assertNotIn('imagen', form.errors, (nombre, type(form).__name__))
        form = self.formularios(lambda: self.foto('png_disfrazado.jpg', 'PNG'))[0]
        self.assertTrue(form.is_valid())
        self.assertEqual(form.cleaned_data['imagen'].name, 'png_disfrazado.png')


def foto_de_prueba(ancho, alto, formato='JPEG', modo='RGB', ruido=False):
    import io
    import os as _os
    from PIL import Image
    if ruido:
        imagen = Image.frombytes(modo, (ancho, alto), _os.urandom(ancho * alto * len(modo)))
    else:
        imagen = Image.new(modo, (ancho, alto), (30, 90, 160, 128)[:len(modo)])
    datos = io.BytesIO()
    imagen.save(datos, formato)
    return datos.getvalue()


class OptimizacionDeFotosTests(TestCase):
    def subir(self, datos, nombre='foto.jpg', tipo='image/jpeg'):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from .forms import ImagenProductoForm
        form = ImagenProductoForm({}, {'imagen': SimpleUploadedFile(nombre, datos, tipo)})
        self.assertTrue(form.is_valid(), form.errors)
        return form.cleaned_data['imagen']

    def abrir(self, archivo):
        from PIL import Image
        archivo.seek(0)
        return Image.open(archivo)

    def test_una_foto_grande_se_achica_y_pasa_a_webp(self):
        archivo = self.subir(foto_de_prueba(3000, 2000), 'celular.jpg')
        self.assertEqual(archivo.name, 'celular.webp')
        imagen = self.abrir(archivo)
        self.assertEqual(imagen.format, 'WEBP')
        self.assertEqual(imagen.size, (1600, 1067))

    def test_una_foto_pesada_aunque_no_sea_grande_tambien_se_optimiza(self):
        datos = foto_de_prueba(1200, 900, 'PNG', ruido=True)
        self.assertGreater(len(datos), 300 * 1024)
        archivo = self.subir(datos, 'captura.png', 'image/png')
        self.assertEqual(self.abrir(archivo).format, 'WEBP')
        self.assertLess(archivo.size, len(datos))

    def test_una_foto_liviana_queda_tal_cual(self):
        datos = foto_de_prueba(800, 600)
        archivo = self.subir(datos, 'liviana.jpg')
        self.assertEqual(archivo.name, 'liviana.jpg')
        archivo.seek(0)
        self.assertEqual(archivo.read(), datos)

    def test_conserva_la_transparencia(self):
        archivo = self.subir(foto_de_prueba(2400, 2400, 'PNG', 'RGBA'), 'logo.png', 'image/png')
        self.assertEqual(self.abrir(archivo).mode, 'RGBA')

    def test_endereza_la_foto_segun_la_orientacion_de_la_camara(self):
        import io
        from PIL import Image
        imagen = Image.new('RGB', (3000, 2000), 'red')
        exif = imagen.getexif()
        exif[0x0112] = 6
        datos = io.BytesIO()
        imagen.save(datos, 'JPEG', exif=exif)
        archivo = self.subir(datos.getvalue(), 'acostada.jpg')
        self.assertEqual(self.abrir(archivo).size, (1067, 1600))

    def test_un_gif_animado_no_se_toca(self):
        import io
        from PIL import Image
        cuadros = [Image.new('RGB', (2000, 2000), color) for color in ('red', 'blue')]
        datos = io.BytesIO()
        cuadros[0].save(datos, 'GIF', save_all=True, append_images=cuadros[1:])
        archivo = self.subir(datos.getvalue(), 'animado.gif', 'image/gif')
        self.assertEqual(archivo.name, 'animado.gif')

    def test_la_portada_admite_fotos_mas_anchas(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from .forms import DestacadoForm
        from .models import Destacado
        form = DestacadoForm({'seccion': Destacado.SECCION_LANZAMIENTOS, 'titulo': 't', 'orden': 0},
                             {'imagen': SimpleUploadedFile('banner.jpg', foto_de_prueba(4000, 1500), 'image/jpeg')})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(self.abrir(form.cleaned_data['imagen']).size, (1920, 720))


class ComandoOptimizarImagenesTests(TestCase):
    def setUp(self):
        import shutil
        import tempfile
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        ajuste = self.settings(MEDIA_ROOT=self.media)
        ajuste.enable()
        self.addCleanup(ajuste.disable)

    def guardar(self, ruta, datos):
        from django.core.files.base import ContentFile
        from django.core.files.storage import default_storage
        return default_storage.save(ruta, ContentFile(datos))

    def correr(self, *args):
        import io
        salida = io.StringIO()
        call_command('optimizar_imagenes', *args, stdout=salida)
        return salida.getvalue()

    def test_convierte_las_pesadas_y_actualiza_todas_las_filas_que_la_usan(self):
        from django.core.files.storage import default_storage
        from .models import ImagenProducto
        grande = self.guardar('productos/generica.png', foto_de_prueba(2000, 2000, 'PNG', ruido=True))
        liviana = self.guardar('productos/chica.jpg', foto_de_prueba(400, 400))
        uno, dos = crear_producto('Uno', imagen=grande), crear_producto('Dos', imagen=grande)
        tres = crear_producto('Tres', imagen=liviana)
        self.correr()
        for producto in (uno, dos):
            self.assertEqual(producto.imagen_principal.name, 'productos/generica.webp')
        self.assertEqual(tres.imagen_principal.name, 'productos/chica.jpg')
        self.assertTrue(default_storage.exists('productos/generica.webp'))
        self.assertTrue(default_storage.exists(grande))
        self.assertEqual(ImagenProducto.objects.filter(imagen=grande).count(), 0)

    def test_probar_no_cambia_nada(self):
        from django.core.files.storage import default_storage
        grande = self.guardar('productos/grande.jpg', foto_de_prueba(3000, 2000))
        producto = crear_producto('Uno', imagen=grande)
        self.assertIn('Prueba, sin cambios. Se optimizarían 1 foto(s)', self.correr('--probar'))
        self.assertEqual(producto.imagen_principal.name, grande)
        self.assertFalse(default_storage.exists('productos/grande.webp'))

    def test_borrar_originales(self):
        from django.core.files.storage import default_storage
        grande = self.guardar('productos/grande.jpg', foto_de_prueba(3000, 2000))
        crear_producto('Uno', imagen=grande)
        self.correr('--borrar-originales')
        self.assertFalse(default_storage.exists(grande))

    def test_avisa_si_falta_un_archivo_y_sigue(self):
        crear_producto('Uno', imagen='productos/no_existe.jpg')
        self.assertIn('No existe el archivo: productos/no_existe.jpg', self.correr())


class ComentariosDePlantillasTests(TestCase):
    def test_ningun_comentario_corto_ocupa_mas_de_una_linea(self):
        import re
        from pathlib import Path
        from django.conf import settings
        malos = []
        for carpeta in settings.TEMPLATES[0]['DIRS']:
            for archivo in Path(carpeta).rglob('*.html'):
                texto = archivo.read_text(encoding='utf-8')
                for m in re.finditer(r'\{#(?:(?!#\}).)*?\n', texto, re.S):
                    malos.append(f'{archivo.name}:{texto[:m.start()].count(chr(10)) + 1}')
        self.assertEqual(malos, [], 'Usa {% comment %}...{% endcomment %} para comentarios de varias líneas')


class AdminNoCompraTests(TestCase):
    def setUp(self):
        self.producto = crear_producto()
        self.admin = crear_cliente('jefe@example.com', is_staff=True)
        self.client.force_login(self.admin)

    def test_no_puede_agregar_al_carrito_pero_un_cliente_si(self):
        from .decorators import MENSAJE_SOLO_CLIENTES
        from .models import Carrito
        respuesta = self.client.post(f'/agregar/{self.producto.id}/', {'cantidad': 1})
        self.assertEqual(respuesta.status_code, 403)
        self.assertEqual(respuesta.json(), {'success': False, 'error': MENSAJE_SOLO_CLIENTES})
        self.assertFalse(Carrito.objects.filter(usuario=self.admin, items__isnull=False).exists())
        self.client.force_login(crear_cliente())
        self.assertTrue(self.client.post(f'/agregar/{self.producto.id}/', {'cantidad': 1}).json()['success'])

    def test_carrito_pago_opinion_reclamo_y_devolucion_muestran_el_aviso(self):
        venta = crear_venta(self.admin, self.producto)
        for url in ['/ver_carrito/', '/seleccionar-pago/', f'/opinion/enviar/{self.producto.id}/',
                    f'/crear_reclamo/{venta.id}/', f'/devolucion/crear/{venta.id}/{self.producto.id}/']:
            respuesta = self.client.get(url)
            self.assertEqual(respuesta.status_code, 403, url)
            self.assertTemplateUsed(respuesta, 'solo_clientes.html')
            self.assertContains(respuesta, 'Registrar venta', status_code=403)

    def test_los_kpi_no_cuentan_al_admin(self):
        from datetime import datetime
        from django.utils import timezone
        from .models import Carrito, ItemCarritoProducto, Recomendacion
        from .reportes import kpi01, kpi03, kpi04, kpi05, mes_de
        hoy = timezone.localdate()
        mes = mes_de(hoy)
        en_el_mes = timezone.make_aware(datetime(hoy.year, hoy.month, 1, 12))
        cliente = crear_cliente()
        for usuario in [self.admin, self.admin, cliente]:
            crear_venta_en(en_el_mes, 1000, usuario=usuario)
        crear_venta_en(en_el_mes, 1000, canal='tienda', metodo_pago='efectivo')
        for usuario in [self.admin, cliente]:
            carrito = Carrito.objects.create(usuario=usuario)
            ItemCarritoProducto.objects.create(carrito=carrito, producto=self.producto)
            Recomendacion.objects.create(usuario=usuario, producto=self.producto, ubicacion='home', clic_en=en_el_mes)
        Carrito.todos.update(creado_en=en_el_mes)
        Recomendacion.objects.update(mostrada_en=en_el_mes)

        self.assertEqual(kpi01(mes, None)['ventas_web'], 1)
        self.assertEqual(kpi03(hoy)['clientes'], 1)
        self.assertEqual(kpi04(mes)['con_productos'], 1)
        self.assertEqual(kpi05(mes)['mostradas'], 1)


class OfertaProductoTests(TestCase):
    def setUp(self):
        self.producto = crear_producto('Elden Ring', genero='RPG', precio=40000)

    def editar(self, precio, oferta):
        from .forms import ProductoForm
        p = self.producto
        datos = {'nombre': p.nombre, 'precio': precio, 'stock': p.stock, 'stock_critico': p.stock_critico,
                 'descripcion': '', 'categoria': p.categoria_id, 'plataforma': p.plataforma_id, 'genero': p.genero_id}
        if oferta:
            datos['mostrar_oferta'] = 'on'
        form = ProductoForm(datos, instance=Producto.objects.get(pk=p.pk))
        self.assertTrue(form.is_valid(), form.errors)
        self.producto = form.save()
        return self.producto

    def test_bajar_el_precio_con_la_casilla_guarda_el_precio_anterior(self):
        self.assertEqual(self.editar(30000, oferta=True).precio_anterior, 40000)
        self.assertEqual(self.editar(20000, oferta=True).precio_anterior, 40000)

    def test_sin_la_casilla_subir_el_precio_o_desmarcar_no_hay_oferta(self):
        self.assertIsNone(self.editar(30000, oferta=False).precio_anterior)
        self.editar(30000, oferta=True)
        self.assertIsNone(self.editar(45000, oferta=True).precio_anterior)
        self.editar(30000, oferta=True)
        self.assertIsNone(self.editar(30000, oferta=False).precio_anterior)

    def test_porcentaje_redondeado_hacia_abajo(self):
        from .templatetags.custom_filters import ahorro, descuento
        self.producto.precio, self.producto.precio_anterior = 29990, 39990
        self.assertEqual((descuento(self.producto), ahorro(self.producto)), (25, 10000))
        self.producto.precio_anterior = 30000
        self.assertEqual(descuento(self.producto), 0)
        self.producto.precio_anterior = None
        self.assertEqual((descuento(self.producto), ahorro(self.producto)), (0, 0))

    def test_la_tienda_muestra_el_precio_tachado_y_el_porcentaje(self):
        self.editar(30000, oferta=True)
        ficha = self.client.get(f'/producto/{self.producto.id}/')
        self.assertContains(ficha, 'class="precio-anterior"><span class="visually-hidden">Antes: </span>$40.000')
        self.assertContains(ficha, '<span class="precio-descuento">-25%</span>')
        self.assertContains(ficha, 'Ahorras $10.000')
        catalogo = self.client.get('/menu/')
        self.assertContains(catalogo, '<span class="badge-oferta">-25%</span>')
        self.assertContains(catalogo, '$40.000')


class RecomendacionesCarritoTests(TestCase):
    def setUp(self):
        from .models import ConfiguracionSitio
        from .recomendaciones import calcular_similitudes
        self.elden = crear_producto('Elden Ring', genero='RPG')
        self.demons = crear_producto("Demon's Souls", genero='RPG')
        self.control = crear_producto('DualSense', categoria='Accesorios', plataforma='ps5')
        self.camara = crear_producto('Cámara PS4', categoria='Accesorios', plataforma='ps4')
        self.joycon = crear_producto('Joy-Con', categoria='Accesorios', plataforma='switch')
        self.sin_stock = crear_producto('Headset PS5', stock=0, categoria='Accesorios', plataforma='ps5')
        calcular_similitudes()
        configuracion = ConfiguracionSitio.actual()
        configuracion.mostrar_recomendaciones = True
        configuracion.save()
        self.cliente = crear_cliente()
        self.client.force_login(self.cliente)

    def llevar(self, *productos):
        from .models import Carrito, ItemCarritoProducto
        carrito, _ = Carrito.objects.get_or_create(usuario=self.cliente)
        for producto in productos:
            ItemCarritoProducto.objects.create(carrito=carrito, producto=producto)

    def test_primero_los_complementos_de_la_misma_familia_y_despues_los_similares(self):
        from .recomendaciones import COMPLEMENTOS, recomendar_para_carrito
        self.llevar(self.elden)
        recomendaciones = recomendar_para_carrito(self.cliente)
        self.assertEqual(recomendaciones.tipo, COMPLEMENTOS)
        self.assertEqual(recomendaciones.productos[:3], [self.control, self.camara, self.demons])
        self.assertNotIn(self.elden, recomendaciones.productos)
        self.assertNotIn(self.sin_stock, recomendaciones.productos)

    def test_con_el_carrito_vacio_muestra_lo_mas_vendido(self):
        from .recomendaciones import MAS_VENDIDOS, recomendar_para_carrito
        self.assertEqual(recomendar_para_carrito(self.cliente).tipo, MAS_VENDIDOS)

    def test_se_ven_en_el_carrito_solo_si_estan_activadas(self):
        from .models import ConfiguracionSitio
        self.llevar(self.elden)
        respuesta = self.client.get('/ver_carrito/')
        self.assertContains(respuesta, 'Complementa tu compra')
        self.assertContains(respuesta, 'DualSense')
        ConfiguracionSitio.objects.update(mostrar_recomendaciones=False)
        self.assertNotContains(self.client.get('/ver_carrito/'), 'class="recos-carrito"')

    def test_kpi05_registra_el_carrito_y_agregar_cuenta_como_clic(self):
        from django.utils import timezone
        from .models import Recomendacion
        Usuario.objects.filter(pk=self.cliente.pk).update(datos_navegacion_autorizados_en=timezone.now())
        self.llevar(self.elden)
        self.client.get('/ver_carrito/')
        mostrada = Recomendacion.objects.get(producto=self.control)
        self.assertEqual((mostrada.ubicacion, mostrada.posicion), ('carrito', 1))
        respuesta = self.client.post(f'/agregar/{self.control.id}/', {'cantidad': 1, 'recomendacion': mostrada.id})
        self.assertTrue(respuesta.json()['success'])
        mostrada.refresh_from_db()
        self.assertIsNotNone(mostrada.clic_en)


class CorreosDeCuentaTests(TestCase):
    def test_bienvenida_al_registrarse(self):
        from django.core import mail
        with self.captureOnCommitCallbacks(execute=True):
            self.assertTrue(self.client.post('/register/', RegisterTests.datos).json()['success'])
        self.assertEqual(len(mail.outbox), 1)
        correo = mail.outbox[0]
        self.assertEqual((correo.to, correo.subject), (['juan@example.com'], '¡Bienvenido/a a Akai Space!'))
        self.assertIn('Juan Perez', correo.body)
        self.assertIn('Ir a la tienda: http', correo.body)
        self.assertIn('Ir a la tienda', correo.alternatives[0][0])
        self.assertNotIn('Continuar con Google', correo.body)

    def test_bienvenida_al_crear_la_cuenta_con_google(self):
        from django.core import mail
        with self.captureOnCommitCallbacks(execute=True):
            LoginGoogleTests._registro_google(self, {'declaracion_edad': Usuario.MAYOR_18, 'acepta_privacidad': 'on'})
        self.assertEqual([c.to for c in mail.outbox], [['ana@gmail.com']])
        self.assertIn('Continuar con Google', mail.outbox[0].body)

    def test_un_registro_rechazado_o_iniciar_sesion_no_envia_nada(self):
        from django.core import mail
        datos = {k: v for k, v in RegisterTests.datos.items() if k != 'acepta_privacidad'}
        crear_cliente()
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post('/register/', datos)
            self.client.post('/login/', {'email': 'cliente@example.com', 'contraseña': 'Akaispace-2026!'})
        self.assertEqual(mail.outbox, [])

    def test_aviso_al_cambiar_la_contraseña_desde_el_perfil_y_no_si_se_rechaza(self):
        from django.core import mail
        self.client.force_login(crear_cliente())
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post('/cambiar/', {'contraseña_actual': 'mala', 'nueva_contraseña': 'Nueva-Clave-2026!',
                                           'confirmar_contraseña': 'Nueva-Clave-2026!'})
        self.assertEqual(mail.outbox, [])
        datos = {'contraseña_actual': 'Akaispace-2026!', 'nueva_contraseña': 'Nueva-Clave-2026!',
                 'confirmar_contraseña': 'Nueva-Clave-2026!'}
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post('/cambiar/', datos)
        self.assertEqual(len(mail.outbox), 1)
        correo = mail.outbox[0]
        self.assertEqual(correo.subject, 'Se actualizó la contraseña de tu cuenta - Akai Space')
        self.assertIn('desde tu perfil', correo.body)
        self.assertIn('Recuperar mi cuenta: http://', correo.body)
        self.assertIn('/recuperar-contrasena/', correo.body)

    def test_aviso_al_restablecer_con_el_enlace_de_recuperacion(self):
        from django.core import mail
        usuario = crear_cliente()
        prueba = RecuperarContraseñaTests(methodName='test_el_enlace_permite_crear_una_nueva_contraseña')
        prueba.client, prueba.usuario = self.client, usuario
        prueba.pedir_enlace()
        formulario = self.client.get(prueba.enlace_del_correo(), follow=True)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(formulario.redirect_chain[-1][0],
                             {'new_password1': 'NuevaClave-2027', 'new_password2': 'NuevaClave-2027'})
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(mail.outbox[-1].to, ['cliente@example.com'])
        self.assertIn('con el enlace de recuperación', mail.outbox[-1].body)

    def test_si_el_correo_falla_la_cuenta_se_crea_igual(self):
        from unittest import mock
        with mock.patch('django.core.mail.EmailMultiAlternatives.send', side_effect=OSError('SES caído')), \
                self.assertLogs('appPrincipal.correos', 'ERROR'), self.captureOnCommitCallbacks(execute=True):
            respuesta = self.client.post('/register/', RegisterTests.datos)
        self.assertTrue(respuesta.json()['success'])
        self.assertTrue(Usuario.objects.filter(email='juan@example.com').exists())


class DatosParaComprarTests(TestCase):
    def setUp(self):
        from .models import Carrito, ItemCarritoProducto
        self.producto = crear_producto()
        self.cliente = crear_cliente('ana@gmail.com', rut='', telefono='')
        ItemCarritoProducto.objects.create(carrito=Carrito.objects.create(usuario=self.cliente), producto=self.producto)
        self.client.force_login(self.cliente)

    def test_sin_rut_o_telefono_no_se_puede_pagar_ni_retirando_en_tienda(self):
        from .models import PagoWebpay
        respuesta, pago = iniciar_pago(self.client, envio='tienda')
        self.assertIsNone(pago)
        self.assertFalse(PagoWebpay.objects.exists())
        self.assertIn('/ver_carrito/?', respuesta.url)
        self.assertIn('Completa+tu+RUT+y+tu+tel%C3%A9fono', respuesta.url)
        Usuario.objects.filter(pk=self.cliente.pk).update(rut=rut_de_prueba())
        respuesta, pago = iniciar_pago(self.client, envio='tienda')
        self.assertIsNone(pago)
        self.assertIn('Completa+tu+tel%C3%A9fono', respuesta.url)

    def test_completando_rut_y_telefono_en_el_carrito_ya_puede_retirar_en_tienda(self):
        respuesta = self.client.post('/guardar_datos_envio/', {'rut': '11.111.111-1', 'telefono': '987654321',
                                                               'region': '', 'ciudad': '', 'direccion': ''})
        self.assertTrue(respuesta.json()['success'], respuesta.content)
        self.cliente.refresh_from_db()
        self.assertEqual((self.cliente.rut, self.cliente.telefono), ('11.111.111-1', '+56 9 87654321'))
        _, pago = iniciar_pago(self.client, envio='tienda')
        self.assertIsNotNone(pago)

    def test_un_despacho_sigue_exigiendo_la_direccion(self):
        Usuario.objects.filter(pk=self.cliente.pk).update(rut=rut_de_prueba(), telefono='+56 9 12345678')
        respuesta, pago = iniciar_pago(self.client, envio='bluexpress')
        self.assertIsNone(pago)
        self.assertIn('direcci%C3%B3n', respuesta.url)

    def test_el_carrito_valida_rut_y_telefono(self):
        otro = crear_cliente('otro@example.com')
        casos = [
            ({'rut': '', 'telefono': '987654321'}, 'rut'),
            ({'rut': '11.111.111-2', 'telefono': '987654321'}, 'rut'),
            ({'rut': otro.rut, 'telefono': '987654321'}, 'rut'),
            ({'rut': '11.111.111-1', 'telefono': ''}, 'telefono'),
            ({'rut': '11.111.111-1', 'telefono': '123'}, 'telefono'),
            ({'rut': '11.111.111-1', 'telefono': '987654321', 'region': 'LOS RIOS'}, 'ciudad'),
        ]
        for datos, campo in casos:
            respuesta = self.client.post('/guardar_datos_envio/', datos)
            self.assertEqual(respuesta.status_code, 400, datos)
            self.assertIn(campo, respuesta.json()['errors'], datos)
        self.cliente.refresh_from_db()
        self.assertIsNone(self.cliente.rut)

    def test_el_rut_guardado_no_se_puede_cambiar_ni_desde_el_carrito_ni_desde_el_perfil(self):
        Usuario.objects.filter(pk=self.cliente.pk).update(rut='11.111.111-1')
        self.client.post('/guardar_datos_envio/', {'rut': '22.222.222-2', 'telefono': '987654321'})
        self.client.post('/editar/', {'nombre': 'Ana Pérez', 'rut': '22.222.222-2', 'telefono': '987654321',
                                      'region': 'LOS RIOS', 'ciudad': 'Valdivia', 'direccion': 'Picarte 1'})
        self.cliente.refresh_from_db()
        self.assertEqual(self.cliente.rut, '11.111.111-1')
        self.assertContains(self.client.get('/editar/'), 'El RUT no se puede cambiar')

    def test_en_el_perfil_el_rut_es_opcional_se_valida_y_se_agrega(self):
        datos = {'nombre': 'Ana Pérez', 'telefono': '987654321', 'region': 'LOS RIOS', 'ciudad': 'Valdivia',
                 'direccion': 'Picarte 1'}
        self.assertEqual(self.client.post('/editar/', {**datos, 'rut': ''}).status_code, 302)
        respuesta = self.client.post('/editar/', {**datos, 'rut': '11.111.111-2'})
        self.assertIn('rut', respuesta.context['form'].errors)
        self.cliente.refresh_from_db()
        self.assertIsNone(self.cliente.rut)

        datos = {**datos, 'nombre': '  Ana   Pérez ', 'rut': '111111111'}
        respuesta = self.client.post('/editar/', datos)
        self.assertEqual(respuesta.status_code, 302)
        self.cliente.refresh_from_db()
        self.assertEqual((self.cliente.nombre, self.cliente.rut), ('Ana Pérez', '11.111.111-1'))


class EliminarCuentaTests(TestCase):
    URL = '/perfil/eliminar-cuenta/'
    CONTRASEÑA = 'Akaispace-2026!'

    def setUp(self):
        self.cliente = crear_cliente('ana@example.com', direccion='Picarte 1', region='LOS RIOS', ciudad='Valdivia')
        self.producto = crear_producto()
        self.client.force_login(self.cliente)

    def confirmar(self, confirmacion=None, entiendo='on'):
        datos = {'confirmacion': self.CONTRASEÑA if confirmacion is None else confirmacion}
        if entiendo:
            datos['entiendo'] = entiendo
        return self.client.post(self.URL, datos)

    def test_el_administrador_no_ve_la_seccion_ni_puede_eliminarse(self):
        admin = crear_cliente('admin@example.com', is_staff=True)
        self.client.force_login(admin)
        self.assertNotContains(self.client.get('/perfil/'), 'href="/perfil/eliminar-cuenta/"')
        self.client.post(self.URL, {'confirmacion': self.CONTRASEÑA, 'entiendo': 'on'})
        admin.refresh_from_db()
        self.assertFalse(admin.is_deleted)

    def test_contraseña_incorrecta_o_sin_marcar_la_casilla_no_elimina(self):
        respuesta = self.confirmar('otra-clave')
        self.assertIn('confirmacion', respuesta.context['form'].errors)
        respuesta = self.confirmar(entiendo=None)
        self.assertIn('entiendo', respuesta.context['form'].errors)
        self.cliente.refresh_from_db()
        self.assertFalse(self.cliente.is_deleted)

    def test_anonimiza_los_datos_y_cierra_la_sesion_tambien_en_otros_dispositivos(self):
        from django.test import Client
        otro_dispositivo = Client()
        otro_dispositivo.post('/login/', {'email': 'ana@example.com', 'contraseña': self.CONTRASEÑA})
        self.assertEqual(otro_dispositivo.get('/perfil/').status_code, 200)
        rut = self.cliente.rut
        respuesta = self.confirmar()
        self.assertRedirects(respuesta, '/cuenta-eliminada/')
        self.cliente.refresh_from_db()
        self.assertTrue(self.cliente.is_deleted)
        self.assertFalse(self.cliente.is_active)
        self.assertIsNotNone(self.cliente.deleted_at)
        self.assertEqual(self.cliente.nombre, 'Cuenta eliminada')
        self.assertEqual(self.cliente.email, f'eliminado-{self.cliente.pk}@akaispace.invalid')
        self.assertIsNone(self.cliente.rut)
        self.assertEqual((self.cliente.telefono, self.cliente.direccion, self.cliente.region, self.cliente.ciudad),
                         ('', '', '', ''))
        self.assertFalse(self.cliente.has_usable_password())
        self.assertFalse(Usuario.objects.filter(rut=rut).exists())
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertEqual(self.client.get('/perfil/').status_code, 302)
        self.assertEqual(otro_dispositivo.get('/perfil/').status_code, 302)

    def test_conserva_las_ventas_sin_datos_personales_y_borra_lo_demas(self):
        from .models import Carrito, Favorito, InteraccionProducto, Opinion, Recomendacion, Venta
        venta = crear_venta(self.cliente, self.producto)
        Venta.objects.filter(pk=venta.pk).update(direccion_envio='Picarte 1, Valdivia')
        Opinion.objects.create(usuario=self.cliente, producto=self.producto, comentario='Bueno', puntuacion=5)
        Favorito.objects.create(usuario=self.cliente, producto=self.producto)
        Carrito.objects.create(usuario=self.cliente)
        Usuario.objects.filter(pk=self.cliente.pk).update(datos_navegacion_autorizados_en=now())
        InteraccionProducto.objects.create(usuario=self.cliente, producto=self.producto, tipo='vista')
        Recomendacion.objects.create(usuario=self.cliente, producto=self.producto, ubicacion='home')

        self.confirmar()

        venta.refresh_from_db()
        self.assertEqual(venta.usuario_id, self.cliente.pk)
        self.assertEqual(venta.producto_venta.count(), 1)
        self.assertIsNone(venta.direccion_envio)
        for modelo in (Opinion, Favorito, InteraccionProducto, Recomendacion):
            self.assertFalse(modelo.objects.filter(usuario=self.cliente).exists(), modelo.__name__)
        self.assertFalse(Carrito.objects.filter(usuario=self.cliente).exists())
        self.cliente.refresh_from_db()
        self.assertIsNone(self.cliente.datos_navegacion_autorizados_en)

    def test_envia_el_correo_de_confirmacion_a_la_direccion_original(self):
        from django.core import mail
        with self.captureOnCommitCallbacks(execute=True):
            self.confirmar()
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['ana@example.com'])
        self.assertIn('Cliente Prueba', mail.outbox[0].body)
        self.assertIn('a tu solicitud', mail.outbox[0].body)

    def test_el_correo_y_el_rut_quedan_libres_para_una_cuenta_nueva(self):
        from .forms import DatosCuentaForm
        rut = self.cliente.rut
        self.confirmar()
        form = DatosCuentaForm({'rut': rut, 'nombre': 'Ana', 'email': 'ana@example.com', 'telefono': '987654321',
                                'region': 'LOS RIOS', 'ciudad': 'Valdivia', 'direccion': 'Picarte 1'})
        form.is_valid()
        self.assertNotIn('email', form.errors)
        self.assertNotIn('rut', form.errors)

    def test_cuenta_de_google_confirma_con_el_correo_y_se_desvincula(self):
        from allauth.account.models import EmailAddress
        from allauth.socialaccount.models import SocialAccount
        google = crear_cliente('luis@gmail.com', password=None)
        SocialAccount.objects.create(user=google, provider='google', uid='999')
        EmailAddress.objects.create(user=google, email='luis@gmail.com', verified=True, primary=True)
        self.client.force_login(google)
        self.assertContains(self.client.get(self.URL), 'escribe el correo de tu cuenta')

        respuesta = self.client.post(self.URL, {'confirmacion': 'otro@gmail.com', 'entiendo': 'on'})
        self.assertIn('confirmacion', respuesta.context['form'].errors)

        respuesta = self.client.post(self.URL, {'confirmacion': ' Luis@Gmail.com ', 'entiendo': 'on'})
        self.assertRedirects(respuesta, '/cuenta-eliminada/')
        self.assertFalse(SocialAccount.objects.filter(user=google).exists())
        self.assertFalse(EmailAddress.objects.filter(email='luis@gmail.com').exists())

    def assertBloqueada(self, motivo):
        respuesta = self.client.get(self.URL)
        self.assertContains(respuesta, motivo)
        self.assertNotContains(respuesta, 'name="confirmacion"')
        self.confirmar()
        self.cliente.refresh_from_db()
        self.assertFalse(self.cliente.is_deleted)

    def test_bloquea_mientras_tenga_una_compra_devolucion_reclamo_o_pago_en_curso(self):
        from .models import Devolucion, PagoWebpay, Reclamo, Venta
        crear_venta(self.cliente, self.producto, estado='Entregado')
        sin_entregar = crear_venta(self.cliente, self.producto, estado='En Preparación')
        self.assertBloqueada('compra que aún no se entrega')
        Venta.objects.filter(pk=sin_entregar.pk).update(anulada_en=now())

        devolucion = Devolucion.objects.create(venta=sin_entregar, producto=self.producto, usuario=self.cliente,
                                               motivo='Llegó dañado')
        self.assertBloqueada('devolución o un reembolso en curso')
        Devolucion.objects.filter(pk=devolucion.pk).update(estado='Rechazada')

        reclamo = Reclamo.objects.create(usuario=self.cliente, asunto='Demora', descripcion='No llega')
        self.assertBloqueada('reclamo que aún no se responde')
        Reclamo.objects.filter(pk=reclamo.pk).update(estado='Respondido')

        pago = PagoWebpay.objects.create(usuario=self.cliente, orden_compra='OC-1', monto=1000, metodo_envio='tienda')
        self.assertBloqueada('pago con Webpay en curso')
        PagoWebpay.objects.filter(pk=pago.pk).update(creado=now() - timedelta(hours=2))

        self.assertRedirects(self.confirmar(), '/cuenta-eliminada/')

    def test_el_administrador_elimina_desde_el_panel_con_las_mismas_reglas(self):
        from django.core import mail
        admin = crear_cliente('admin@example.com', is_staff=True)
        self.client.force_login(admin)
        url = f'/admin-panel/usuarios/eliminar/{self.cliente.pk}/'

        venta = crear_venta(self.cliente, self.producto, estado='En Preparación')
        respuesta = self.client.post(url, follow=True)
        self.assertContains(respuesta, 'No se puede eliminar la cuenta')
        self.cliente.refresh_from_db()
        self.assertFalse(self.cliente.is_deleted)

        venta.datos_envio.guardar_estado('Entregado')
        with self.captureOnCommitCallbacks(execute=True):
            respuesta = self.client.post(url, follow=True)
        self.assertContains(respuesta, 'Cuenta eliminada')
        self.cliente.refresh_from_db()
        self.assertTrue(self.cliente.is_deleted)
        self.assertIsNone(self.cliente.rut)
        self.assertIn('por la tienda', mail.outbox[-1].body)

    def test_el_panel_muestra_el_aviso_en_lugar_de_los_datos_anonimizados(self):
        from .models import Devolucion, Reclamo
        venta = crear_venta(self.cliente, self.producto)
        devolucion = Devolucion.objects.create(venta=venta, producto=self.producto, usuario=self.cliente,
                                               motivo='Llegó dañado', estado='Rechazada')
        reclamo = Reclamo.objects.create(usuario=self.cliente, venta=venta, asunto='Demora', estado='Respondido')
        self.confirmar()
        self.cliente.refresh_from_db()
        self.client.force_login(crear_cliente('admin@example.com', is_staff=True))
        for url in [f'/admin-panel/ventas/detalle/{venta.pk}/', f'/devolucion/detalle/{devolucion.pk}/',
                    f'/administracion/reclamos/detalle/{reclamo.pk}/', f'/admin-panel/usuarios/detalle/{self.cliente.pk}/']:
            respuesta = self.client.get(url)
            self.assertContains(respuesta, 'Cuenta eliminada el', msg_prefix=url)
            self.assertNotContains(respuesta, '@akaispace.invalid', msg_prefix=url)
        self.assertNotContains(self.client.get(f'/admin-panel/usuarios/detalle/{self.cliente.pk}/'),
                               f'/admin-panel/usuarios/eliminar/{self.cliente.pk}/')


class PanelLimpiezaTests(TestCase):
    def setUp(self):
        self.admin = crear_cliente('admin@example.com', is_staff=True, nombre='Admin Tienda')
        self.client.force_login(self.admin)

    def test_buscar_usuarios_filtra_y_ordena_igual_que_la_lista(self):
        for i in range(12):
            crear_cliente(f'cliente{i}@example.com', nombre=f'Cliente {i}')
        respuesta = self.client.get('/admin-panel/usuarios/buscar/', {'q': 'Cliente', 'filtro': 'nombre'})
        nombres = [u.nombre for u in respuesta.context['usuarios']]
        self.assertEqual(nombres, [f'Cliente {i}' for i in range(11, 1, -1)])
        respuesta = self.client.get('/admin-panel/usuarios/buscar/', {'es_admin': 'True'})
        self.assertEqual([u.nombre for u in respuesta.context['usuarios']], ['Admin Tienda'])

    def test_no_se_responde_un_reclamo_con_la_respuesta_vacia(self):
        from .models import Reclamo
        reclamo = Reclamo.objects.create(usuario=self.admin, asunto='Demora', descripcion='No llega')
        url = f'/admin-panel/reclamos/responder/{reclamo.pk}/'
        respuesta = self.client.post(url, {'respuesta': '   '})
        self.assertContains(respuesta, 'La respuesta no puede estar vacía.')
        reclamo.refresh_from_db()
        self.assertEqual(reclamo.estado, 'Abierto')
        self.assertRedirects(self.client.post(url, {'respuesta': ' Ya va en camino '}), '/admin-panel/reclamos/',
                             fetch_redirect_response=False)
        reclamo.refresh_from_db()
        self.assertEqual((reclamo.estado, reclamo.respuesta), ('Respondido', 'Ya va en camino'))

    def responder(self, reclamo, texto='Ya va en camino'):
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(f'/admin-panel/reclamos/responder/{reclamo.pk}/', {'respuesta': texto})

    def test_la_respuesta_del_reclamo_llega_al_correo_del_cliente(self):
        from django.core import mail
        from .models import Reclamo
        cliente = crear_cliente('reclama@example.com', nombre='Ana Reclamo')
        reclamo = Reclamo.objects.create(usuario=cliente, asunto='Demora', descripcion='No llega')
        self.assertContains(self.client.get(f'/admin-panel/reclamos/responder/{reclamo.pk}/'), 'reclama@example.com')
        self.responder(reclamo)
        self.assertEqual(len(mail.outbox), 1)
        correo = mail.outbox[0]
        self.assertEqual(correo.to, ['reclama@example.com'])
        self.assertIn(f'Nº {reclamo.pk}', correo.subject)
        for texto in [correo.body, correo.alternatives[0][0]]:
            self.assertIn('Ana Reclamo', texto)
            self.assertIn('Ya va en camino', texto)
            self.assertIn(f'/reclamos/{reclamo.pk}/detalle/', texto)

    def test_los_reclamos_de_whatsapp_o_tienda_no_envian_correo_aunque_el_contacto_sea_un_correo(self):
        from django.core import mail
        from .models import Reclamo
        por_correo = Reclamo.objects.create(canal='tienda', nombre_contacto='Luis', contacto='luis@example.com',
                                            asunto='Caja dañada', descripcion='Llegó rota')
        por_telefono = Reclamo.objects.create(canal='whatsapp', nombre_contacto='Eva', contacto='+56 9 11112222',
                                              asunto='Demora', descripcion='No llega')
        self.assertContains(self.client.get(f'/admin-panel/reclamos/responder/{por_correo.pk}/'),
                            'comunica la respuesta por Tienda física (luis@example.com)')
        self.responder(por_correo)
        self.responder(por_telefono)
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(set(Reclamo.objects.values_list('estado', flat=True)), {'Respondido'})

    def test_no_se_envia_correo_si_el_cliente_elimino_su_cuenta(self):
        from django.core import mail
        from .models import Reclamo
        cliente = crear_cliente('borrado@example.com')
        reclamo = Reclamo.objects.create(usuario=cliente, asunto='Demora', descripcion='No llega')
        cliente.anonimizar()
        self.responder(reclamo)
        self.assertEqual(len(mail.outbox), 0)
        reclamo.refresh_from_db()
        self.assertEqual(reclamo.estado, 'Respondido')


class RegistrarReclamoPanelTests(TestCase):
    url = '/admin-panel/reclamos/registrar/'

    def setUp(self):
        self.admin = crear_cliente('admin@example.com', is_staff=True, nombre='Admin Tienda')
        self.client.force_login(self.admin)

    def datos(self, **extra):
        return {'canal': 'whatsapp', 'nombre_contacto': 'Eva Soto', 'contacto': '+56 9 11112222',
                'venta': '', 'asunto': 'Demora', 'descripcion': 'El pedido no llega', **extra}

    def test_registra_reclamos_de_whatsapp_y_tienda_abiertos_y_visibles_en_listado_filtros_y_dashboard(self):
        from .models import Reclamo, Venta
        venta = Venta.objects.create(usuario=crear_cliente(), metodo_envio='tienda')
        self.assertContains(self.client.get('/admin-panel/reclamos/'), f'href="{self.url}"')
        self.assertEqual(self.client.get(self.url).status_code, 200)
        respuesta = self.client.post(self.url, self.datos())
        self.assertRedirects(respuesta, '/admin-panel/reclamos/', fetch_redirect_response=False)
        self.client.post(self.url, self.datos(canal='tienda', nombre_contacto='Luis Paz', contacto='luis@example.com',
                                              venta=str(venta.id), asunto='Caja dañada'))
        whatsapp, tienda = Reclamo.objects.order_by('id')
        self.assertEqual((whatsapp.canal, whatsapp.estado, whatsapp.usuario, whatsapp.venta),
                         ('whatsapp', 'Abierto', None, None))
        self.assertEqual((whatsapp.nombre_contacto, whatsapp.contacto, whatsapp.asunto, whatsapp.descripcion),
                         ('Eva Soto', '+56 9 11112222', 'Demora', 'El pedido no llega'))
        self.assertEqual((tienda.canal, tienda.venta, tienda.contacto), ('tienda', venta, 'luis@example.com'))

        listado = self.client.get('/admin-panel/reclamos/')
        self.assertContains(listado, f'Reclamo N.º {tienda.id} registrado.')
        self.assertEqual({r.id for r in listado.context['reclamos']}, {whatsapp.id, tienda.id})
        self.assertContains(listado, 'Eva Soto')
        self.assertContains(listado, 'WhatsApp')
        por_canal = self.client.get('/admin-panel/reclamos/', {'canal': 'tienda'})
        self.assertEqual([r.id for r in por_canal.context['reclamos']], [tienda.id])
        por_estado = self.client.get('/admin-panel/reclamos/', {'estado': 'Abierto', 'canal': 'whatsapp'})
        self.assertEqual([r.id for r in por_estado.context['reclamos']], [whatsapp.id])
        por_nombre = self.client.get('/admin-panel/reclamos/', {'q': 'Luis'})
        self.assertEqual([r.id for r in por_nombre.context['reclamos']], [tienda.id])
        self.assertEqual(list(self.client.get('/admin-panel/reclamos/', {'canal': 'web'}).context['reclamos']), [])

        tareas = {t['nombre']: t['cantidad'] for t in self.client.get('/admin-panel/').context['por_atender']}
        self.assertEqual(tareas['Reclamos abiertos'], 2)
        detalle = self.client.get(f'/administracion/reclamos/detalle/{whatsapp.id}/')
        self.assertContains(detalle, 'Eva Soto')
        self.assertContains(detalle, '+56 9 11112222')

    def test_aplica_las_mismas_validaciones_que_el_formulario_del_cliente(self):
        from .models import Reclamo
        casos = [
            ({'asunto': ''}, 'asunto', 'Escribe el asunto del reclamo.'),
            ({'asunto': 'a' * 51}, 'asunto', 'El asunto puede tener hasta 50 caracteres.'),
            ({'descripcion': '   '}, 'descripcion', 'Describe qué pasó.'),
            ({'descripcion': 'a' * 2001}, 'descripcion', 'La descripción puede tener hasta 2000 caracteres.'),
            ({'canal': 'web'}, 'canal', 'Elige WhatsApp o tienda física.'),
            ({'canal': ''}, 'canal', 'Elige el canal por el que llegó el reclamo.'),
            ({'nombre_contacto': ''}, 'nombre_contacto', 'Escribe el nombre de quien reclama.'),
            ({'contacto': ''}, 'contacto', 'Escribe un teléfono o correo de contacto.'),
            ({'contacto': '9' * 101}, 'contacto', 'El contacto puede tener hasta 100 caracteres.'),
            ({'venta': '999999'}, 'venta', 'No existe la venta N.º 999999.'),
            ({'venta': 'abc'}, 'venta', 'Escribe solo el número de la venta.'),
        ]
        for extra, campo, mensaje in casos:
            with self.subTest(campo=campo, extra=extra):
                respuesta = self.client.post(self.url, self.datos(**extra))
                self.assertEqual(respuesta.status_code, 200)
                self.assertEqual(respuesta.context['form'].errors[campo], [mensaje])
                self.assertContains(respuesta, mensaje)
        self.assertFalse(Reclamo.objects.exists())
        self.client.post(self.url, self.datos(asunto='a' * 50, descripcion='a' * 2000))
        self.assertEqual(Reclamo.objects.get().asunto, 'a' * 50)

    def test_solo_un_administrador_puede_registrar(self):
        from .models import Reclamo
        self.client.force_login(crear_cliente('cliente@example.com'))
        self.assertRedirects(self.client.get(self.url), '/', fetch_redirect_response=False)
        self.assertRedirects(self.client.post(self.url, self.datos()), '/', fetch_redirect_response=False)
        self.client.logout()
        self.assertRedirects(self.client.post(self.url, self.datos()), f'/login/?next={self.url}',
                             fetch_redirect_response=False)
        self.assertFalse(Reclamo.objects.exists())


class TiendaRutTests(TestCase):
    def setUp(self):
        from .models import Venta
        self.cliente = crear_cliente()
        self.venta = Venta.objects.create(usuario=self.cliente, metodo_envio='tienda')
        self.client.force_login(self.cliente)

    def comprobante(self):
        return self.client.get(f'/comprobante/{self.venta.id}/')

    def test_con_tienda_rut_el_comprobante_y_las_paginas_legales_lo_muestran(self):
        with self.settings(TIENDA_RUT='12.345.678-5'):
            self.assertContains(self.comprobante(), 'R.U.T.: 12.345.678-5')
            for url in ['/politica-de-privacidad/', '/terminos-y-condiciones/']:
                self.assertContains(self.client.get(url), 'RUT 12.345.678-5', msg_prefix=url)

    def test_sin_tienda_rut_no_se_muestra_la_linea_del_rut(self):
        with self.settings(TIENDA_RUT=''):
            respuesta = self.comprobante()
            self.assertEqual(respuesta.status_code, 200)
            self.assertNotContains(respuesta, 'R.U.T.')
            for url in ['/politica-de-privacidad/', '/terminos-y-condiciones/']:
                self.assertNotContains(self.client.get(url), 'RUT ', msg_prefix=url)

    def test_no_quedan_rut_de_la_tienda_escritos_en_el_codigo(self):
        from django.conf import settings
        from .constants import RESPONSABLE_DATOS
        self.assertNotIn('rut', RESPONSABLE_DATOS)
        for ruta in ['templates/comprobante.html', 'appPrincipal/constants.py']:
            contenido = (settings.BASE_DIR / ruta).read_text(encoding='utf-8')
            for rut in ['76.999.888-K', '15.432.876-9']:
                self.assertNotIn(rut, contenido, ruta)


class Kpi05ConsentimientoTests(TestCase):
    def setUp(self):
        from django.utils import timezone
        from .models import ConfiguracionSitio
        from .recomendaciones import calcular_similitudes
        self.elden = crear_producto('Elden Ring', genero='RPG')
        self.demons = crear_producto("Demon's Souls", genero='RPG')
        calcular_similitudes()
        configuracion = ConfiguracionSitio.actual()
        configuracion.mostrar_recomendaciones = True
        configuracion.save()
        self.con_consentimiento = crear_cliente('si@example.com', datos_navegacion_autorizados_en=timezone.now())
        self.sin_consentimiento = crear_cliente('no@example.com')

    def test_visitantes_y_clientes_sin_consentimiento_no_generan_filas_y_el_kpi05_solo_cuenta_a_los_que_autorizaron(self):
        from .models import Recomendacion
        from .recomendaciones import tasa_de_clics
        self.client.get(f'/producto/{self.elden.id}/')
        self.client.get('/')
        self.client.force_login(self.sin_consentimiento)
        self.client.get(f'/producto/{self.elden.id}/')
        self.client.get('/')
        self.client.get('/ver_carrito/')
        self.assertFalse(Recomendacion.objects.exists())

        self.client.force_login(self.con_consentimiento)
        self.client.get(f'/producto/{self.elden.id}/')
        mostrada = Recomendacion.objects.get()
        self.client.get(f'/recomendacion/{mostrada.id}/')
        self.assertEqual(set(Recomendacion.objects.values_list('usuario', flat=True)), {self.con_consentimiento.id})
        self.assertEqual(tasa_de_clics(), {'mostradas': 1, 'clics': 1, 'tasa': 100.0})

        self.client.force_login(self.sin_consentimiento)
        self.assertEqual(self.client.get(f'/recomendacion/{mostrada.id}/').status_code, 404)
        self.client.force_login(self.con_consentimiento)
        self.client.post('/perfil/datos-navegacion/')
        self.assertFalse(Recomendacion.objects.exists())
        self.assertEqual(tasa_de_clics(), {'mostradas': 0, 'clics': 0, 'tasa': None})
        self.client.force_login(crear_cliente('jefe@example.com', is_staff=True))
        self.assertEqual(self.client.get('/admin-panel/configuracion/').context['kpi05']['mostradas'], 0)


class PaginacionConFiltrosTests(TestCase):
    """Los enlaces de paginación del panel conservan todos los filtros activos, bien codificados."""
    BUSQUEDA = 'Tom & Co+1'

    def setUp(self):
        from django.utils import timezone
        self.admin = crear_cliente('admin@example.com', is_staff=True, nombre='Admin Tienda')
        self.client.force_login(self.admin)
        self.hoy = timezone.localdate().isoformat()

    def comprobar(self, url, filtros, cumple):
        import html
        import re
        from urllib.parse import parse_qs, urlsplit
        respuesta = self.client.get(url, filtros)
        self.assertEqual(respuesta.context['page_obj'].paginator.count, 11, url)
        enlace = re.search(r'href="([^"]*)" aria-label="Siguiente"', respuesta.content.decode())
        self.assertIsNotNone(enlace, url)
        href = html.unescape(enlace.group(1))
        self.assertEqual(parse_qs(urlsplit(href).query), {**{k: [v] for k, v in filtros.items()}, 'page': ['2']}, url)
        pagina_2 = self.client.get(url + href)
        self.assertEqual(pagina_2.context['page_obj'].number, 2, url)
        objetos = list(pagina_2.context['page_obj'].object_list)
        self.assertEqual(len(objetos), 1, url)
        self.assertTrue(all(cumple(o) for o in objetos), url)

    def test_reclamos(self):
        from .models import Reclamo
        for i in range(11):
            Reclamo.objects.create(canal='whatsapp', nombre_contacto=self.BUSQUEDA, contacto='+56 9 1111',
                                   asunto=f'Demora {i}', descripcion='No llega')
        Reclamo.objects.create(canal='tienda', nombre_contacto=self.BUSQUEDA, contacto='x', asunto='Otro',
                               descripcion='x')
        Reclamo.objects.create(canal='whatsapp', nombre_contacto=self.BUSQUEDA, contacto='x', asunto='Otro',
                               descripcion='x', estado='Respondido')
        filtros = {'q': self.BUSQUEDA, 'estado': 'Abierto', 'canal': 'whatsapp',
                   'fecha_inicio': self.hoy, 'fecha_fin': self.hoy}
        self.comprobar('/admin-panel/reclamos/', filtros,
                       lambda r: (r.canal, r.estado) == ('whatsapp', 'Abierto'))

    def test_devoluciones(self):
        from .models import Devolucion
        cliente = crear_cliente('tom@example.com', nombre=self.BUSQUEDA)
        producto = crear_producto()
        venta = crear_venta(cliente, producto, cantidad=20)
        for _ in range(11):
            Devolucion.objects.create(usuario=cliente, venta=venta, producto=producto, cantidad=1, motivo='Roto')
        Devolucion.objects.create(usuario=cliente, venta=venta, producto=producto, cantidad=1, motivo='Roto',
                                  estado='Rechazada')
        filtros = {'q': self.BUSQUEDA, 'estado': 'Pendiente', 'fecha_inicio': self.hoy, 'fecha_fin': self.hoy}
        self.comprobar('/admin-panel/devoluciones/', filtros, lambda d: d.estado == 'Pendiente')

    def test_usuarios(self):
        for i in range(11):
            crear_cliente(f'tom{i}@example.com', nombre=f'{self.BUSQUEDA} {i}')
        crear_cliente('jefe2@example.com', nombre=f'{self.BUSQUEDA} jefe', is_staff=True)
        filtros = {'q': self.BUSQUEDA, 'filtro': 'nombre', 'es_admin': 'False'}
        self.comprobar('/admin-panel/usuarios/', filtros, lambda u: not u.is_staff)

    def test_productos(self):
        from .models import Categoria
        for i in range(11):
            crear_producto(f'{self.BUSQUEDA} {i}', genero='RPG', codigo_de_barra=f'cod-{i}')
        crear_producto(f'{self.BUSQUEDA} otro', genero='Acción', codigo_de_barra='cod-otro')
        producto = Producto.objects.get(codigo_de_barra='cod-0')
        filtros = {'q': self.BUSQUEDA, 'categoria': str(Categoria.objects.get(nombre='Videojuegos').id),
                   'genero': str(producto.genero_id), 'ordenar': 'menor_precio'}
        self.comprobar('/admin-panel/productos/', filtros, lambda p: p.genero_id == producto.genero_id)

    def test_ventas(self):
        from .models import Venta
        cliente = crear_cliente('tom@example.com', nombre=self.BUSQUEDA)
        producto = crear_producto(stock=50)
        for _ in range(11):
            crear_venta(cliente, producto, cantidad=1, estado='En Preparación')
        crear_venta(cliente, producto, cantidad=1, estado='Entregado')
        filtros = {'q': self.BUSQUEDA, 'estado': 'En Preparación', 'entrega': 'tienda', 'canal': Venta.CANAL_WEB,
                   'ordenar': 'antiguas', 'fecha_inicio': self.hoy, 'fecha_fin': self.hoy}
        self.comprobar('/admin-panel/ventas/', filtros, lambda v: v.datos_envio.estado == 'En Preparación')
