// Pantalla de transferencias: carga cuentas, saldo e historial; envía transferencias.
if (!sessionStorage.getItem("token")) window.location.assign("/login");

const formulario = document.getElementById("formulario-transferencia");
const selectorOrigen = document.getElementById("from_account");
const botonEnviar = document.querySelector("[data-testid=boton-enviar]");

async function cargarCuentas() {
  const respuesta = await llamarApi("/api/v1/accounts");
  if (!respuesta.ok) { mostrarAviso("error", respuesta.mensaje); return; }
  document.querySelector("[data-testid=usuario-actual]").textContent = respuesta.datos.username;
  selectorOrigen.replaceChildren(...respuesta.datos.accounts.map((cuenta) => {
    const opcion = document.createElement("option");
    opcion.value = cuenta.account_id;
    opcion.textContent = `${cuenta.account_id} (${cuenta.currency})`;
    opcion.dataset.moneda = cuenta.currency;
    return opcion;
  }));
  sincronizarMoneda();
  await cargarCuenta();
}

function sincronizarMoneda() {
  const seleccionada = selectorOrigen.selectedOptions[0];
  if (seleccionada) document.getElementById("currency").value = seleccionada.dataset.moneda;
}

async function cargarCuenta() {
  const idCuenta = selectorOrigen.value;
  if (!idCuenta) return;
  const respuesta = await llamarApi(`/api/v1/accounts/${encodeURIComponent(idCuenta)}`);
  if (!respuesta.ok) { mostrarAviso("error", respuesta.mensaje); return; }
  document.querySelector("[data-testid=saldo]").textContent = respuesta.datos.balance;
  document.querySelector("[data-testid=moneda-saldo]").textContent = respuesta.datos.currency;

  const filas = respuesta.datos.recent_transfers.map((t) => {
    const fila = document.createElement("tr");
    fila.dataset.testid = "fila-historial";
    fila.dataset.idTransferencia = t.transfer_id;
    // textContent (no innerHTML): los datos nunca se interpretan como HTML.
    for (const valor of [t.direction === "DEBITO" ? "Enviada" : "Recibida", t.counterparty,
                         `${t.amount} ${t.currency}`, t.fee, new Date(t.created_at).toLocaleString("es-DO")]) {
      const celda = document.createElement("td");
      celda.textContent = valor;
      fila.appendChild(celda);
    }
    return fila;
  });
  document.querySelector("[data-testid=historial-filas]").replaceChildren(...filas);
  document.querySelector("[data-testid=historial-vacio]").hidden = filas.length > 0;
}

// crypto.randomUUID solo existe en https o localhost; en http://sut:8000 (Docker) no está.
// getRandomValues sí funciona en cualquier página, así que se arma el UUID v4 a mano si hace falta.
function nuevaClaveIdempotencia() {
  if (crypto.randomUUID) return crypto.randomUUID();
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = (b[6] & 0x0f) | 0x40; // versión 4
  b[8] = (b[8] & 0x3f) | 0x80; // variante
  const h = [...b].map((x) => x.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

formulario.addEventListener("submit", async (evento) => {
  evento.preventDefault();
  botonEnviar.disabled = true; // evita el doble envío por doble clic
  botonEnviar.textContent = "Procesando…";
  try {
    const respuesta = await llamarApi("/api/v1/transfers", {
      metodo: "POST",
      // Una clave nueva por cada envío del formulario.
      encabezados: { "Idempotency-Key": nuevaClaveIdempotencia() },
      cuerpo: {
        from_account: selectorOrigen.value,
        to_account: document.getElementById("to_account").value.trim(),
        amount: document.getElementById("amount").value.trim(),
        currency: document.getElementById("currency").value,
      },
    });
    if (respuesta.ok) {
      const t = respuesta.datos;
      mostrarAviso("exito",
        `Transferencia realizada: ${t.amount} ${t.currency} a ${t.to_account}. Comisión: ${t.fee}. Ref: ${t.transfer_id}`);
      document.getElementById("amount").value = "";
      await cargarCuenta();
    } else {
      mostrarAviso("error", respuesta.mensaje);
    }
  } finally {
    botonEnviar.disabled = false;
    botonEnviar.textContent = "Enviar transferencia";
  }
});

selectorOrigen.addEventListener("change", () => { sincronizarMoneda(); cargarCuenta(); });
document.getElementById("salir").addEventListener("click", () => {
  sessionStorage.removeItem("token");
  window.location.assign("/login");
});

cargarCuentas();
