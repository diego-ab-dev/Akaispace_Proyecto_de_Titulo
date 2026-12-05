// Lector de código de barras USB (panel de venta y de compra).
// El lector funciona como un teclado: escribe el código muy rápido y termina con Enter.
// El buscador ya lo maneja solo; esto cubre el caso en que el cursor quedó en otro
// campo (cantidad, costo, monto recibido...): deshace lo que el lector escribió ahí
// y entrega el código a la página. Una persona no teclea tan rápido, así que lo
// escrito a mano no se toca. Los campos con data-lector-libre quedan fuera.
window.escucharLectorDeCodigos = function (buscador, alEscanear) {
  const MAX_ENTRE_TECLAS = 30; // milisegundos
  const LARGO_MINIMO = 6;      // EAN-8 es el código más corto que se usa en productos

  let codigo = "";
  let ultimaTecla = 0;
  let campo = null;
  let valorAntes = "";

  document.addEventListener("keydown", (evento) => {
    const destino = evento.target;
    if (destino === buscador
        || destino.closest?.("[data-lector-libre]")
        || document.body.classList.contains("modal-open")) {
      codigo = "";
      return;
    }
    if (evento.key === "Shift") return; // el lector la usa para letras mayúsculas

    const rapida = evento.timeStamp - ultimaTecla <= MAX_ENTRE_TECLAS;
    ultimaTecla = evento.timeStamp;

    if (evento.key === "Enter") {
      if (rapida && codigo.length >= LARGO_MINIMO) {
        evento.preventDefault();
        if (campo) {
          campo.value = valorAntes;
          campo.dispatchEvent(new Event("input", { bubbles: true }));
        }
        alEscanear(codigo);
      }
      codigo = "";
      return;
    }

    if (evento.key.length !== 1 || evento.ctrlKey || evento.altKey || evento.metaKey) {
      codigo = "";
      return;
    }
    if (!rapida) {
      // Puede ser el comienzo de un escaneo: se guarda el campo como estaba.
      codigo = "";
      campo = destino.matches?.("input, textarea") ? destino : null;
      valorAntes = campo ? campo.value : "";
    }
    codigo += evento.key;
  }, true);
};
