// Comportamiento propio del panel. Va en un archivo (no en línea) por la política
// de contenido. Abre y cierra los diálogos de confirmación (componentes/dialogo.html).
"use strict";

document.addEventListener("click", (evento) => {
  const abrir = evento.target.closest("[data-abrir-dialogo]");
  if (abrir) {
    document.getElementById(abrir.dataset.abrirDialogo)?.showModal();
    return;
  }
  const cerrar = evento.target.closest("[data-cerrar-dialogo]");
  if (cerrar) {
    cerrar.closest("dialog")?.close();
  }
});
