// Cliente HTTP del backend AUTO PRECIOS.
// Base: en dev VITE_API_BASE=http://localhost:8000; en prod "" (mismo origen, nginx proxya /api).
const BASE = import.meta.env.VITE_API_BASE ?? "";

async function handle(res) {
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const data = await res.json();
      detail = data.detail || detail;
    } catch {
      /* respuesta sin JSON */
    }
    throw new Error(detail);
  }
  return res.json();
}

export async function createSession(formData) {
  const res = await fetch(`${BASE}/api/sessions`, { method: "POST", body: formData });
  return handle(res);
}

export async function analyze(sessionId, body) {
  const res = await fetch(`${BASE}/api/sessions/${sessionId}/analyze`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return handle(res);
}

export async function processLists(sessionId, body) {
  const res = await fetch(`${BASE}/api/sessions/${sessionId}/process`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return handle(res);
}

export function downloadUrl(sessionId, fileName) {
  return `${BASE}/api/sessions/${sessionId}/download?file=${encodeURIComponent(fileName)}`;
}

// Parámetros manuales persistidos de Acero al carbón (Mejora #1).
export async function getAceroParams() {
  const res = await fetch(`${BASE}/api/acero-params`);
  return handle(res); // { updated_at: string|null, params: {...} }
}

export async function saveAceroParams(params) {
  const res = await fetch(`${BASE}/api/acero-params`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ params }),
  });
  return handle(res); // { updated_at, params }
}
