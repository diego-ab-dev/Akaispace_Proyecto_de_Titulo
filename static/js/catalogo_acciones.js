// Catálogo
(function () {
    'use strict';

    const urlLogin = document.currentScript.dataset.urlLogin || '/login/';

    let temporizador = null;

    function avisar(mensaje, tipo, conEnlace) {
        const notifBox = document.getElementById('notif-box');
        const notifMsg = document.getElementById('notif-msg');
        const notifEnlace = document.getElementById('notif-enlace');
        if (notifMsg) notifMsg.innerText = mensaje;
        if (notifEnlace) notifEnlace.hidden = !conEnlace;
        if (notifBox) {
            notifBox.className = 'notif show ' + tipo;
            clearTimeout(temporizador);
            temporizador = setTimeout(() => { notifBox.classList.remove('show'); }, conEnlace ? 4000 : 3000);
        }
    }

    function irAlLogin() {
        window.location.href = urlLogin + '?next=' + encodeURIComponent(window.location.pathname);
    }

    function enviar(form) {
        return fetch(form.action, {
            method: 'POST',
            body: new FormData(form),
            headers: { 'X-Requested-With': 'XMLHttpRequest' },
        }).then((respuesta) => respuesta.json());
    }

    document.addEventListener('submit', function (evento) {
        const form = evento.target;

        if (form.matches('.form-agregar')) {
            evento.preventDefault();
            enviar(form).then((data) => {
                if (data.success) {
                    avisar(data.message, 'success', true);
                } else if (data.error === 'not_logged_in') {
                    irAlLogin();
                } else {
                    avisar(data.error, 'error');
                }
            }).catch((error) => console.error('Error carrito:', error));
        }

        if (form.matches('.form-favorito')) {
            evento.preventDefault();
            const icono = form.querySelector('button i');
            enviar(form).then((data) => {
                if (data.success) {
                    avisar(data.message, 'favorite');
                    icono.classList.toggle('fas', data.agregado);
                    icono.classList.toggle('far', !data.agregado);
                    icono.style.color = data.agregado ? 'red' : '';
                } else if (data.error === 'not_logged_in') {
                    irAlLogin();
                }
            }).catch((error) => console.error('Error favoritos:', error));
        }
    });
})();
