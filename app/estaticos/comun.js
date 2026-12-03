// Utilidades compartidas: llamadas a la API con tiempo límite y avisos en pantalla.
const TIEMPO_LIMITE_MS = 8000;
const ERROR_GENERICO = "No se pudo completar la operación. Intenta de nuevo.";

// Devuelve siempre {ok, estado, datos, mensaje}. Nunca lanza excepciones:
// un error de red, un tiempo agotado o una respuesta que no es JSON se convierten en ok=false.
async function llamarApi(ruta, { metodo = "GET", cuerpo, encabezados = {}, autenticado = true } = {}) {
  const controlador = new AbortController();
  const temporizador = setTimeout(() => controlador.abort(), TIEMPO_LIMITE_MS);
  const encabezadosFinales = { ...encabezados };
  if (cuerpo !== undefined) encabezadosFinales["Content-Type"] = "application/json";
  if (autenticado) encabezadosFinales["Authorization"] = `Bearer ${sessionStorage.getItem("token") || ""}`;
  try {
    const respuesta = await fetch(ruta, {
      method: metodo,
      headers: encabezadosFinales,
      body: cuerpo === undefined ? undefined : JSON.stringify(cuerpo),
      signal: controlador.signal,
    });
    let datos = null;
    try { datos = await respuesta.json(); } catch { datos = null; }
    if (respuesta.status === 401 && autenticado) {
      sessionStorage.removeItem("token");
      window.location.assign("/login");
    }
    const mensaje = respuesta.ok ? "" : (datos && datos.error && datos.error.message) || ERROR_GENERICO;
    return { ok: respuesta.ok, estado: respuesta.status, datos, mensaje };
  } catch (error) {
    const tiempoAgotado = error && error.name === "AbortError";
    return {
      ok: false,
      estado: 0,
      datos: null,
      mensaje: tiempoAgotado
        ? "El servidor tardó demasiado en responder. Revisa tu historial antes de reintentar."
        : ERROR_GENERICO,
    };
  } finally {
    clearTimeout(temporizador);
  }
}

let temporizadorAviso;
function mostrarAviso(tipo, mensaje) {
  const aviso = document.getElementById("aviso");
  aviso.textContent = mensaje;
  aviso.dataset.tipo = tipo; // "exito" | "error": las pruebas verifican el tipo, no solo el texto.
  aviso.className = `aviso aviso-${tipo}`;
  aviso.hidden = false;
  clearTimeout(temporizadorAviso);
  temporizadorAviso = setTimeout(() => { aviso.hidden = true; }, 10000);
}
