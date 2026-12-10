// Origem do cadastro (first-touch): de qual link/vídeo a pessoa chegou. Lida de ?utm_* ou ?v=<código> em qualquer
// rota, ou do link curto /v/<código>; guardada no navegador e enviada no cadastro. Sem cookies nem terceiros.

export interface Origem { source?: string; medium?: string; campaign?: string; content?: string }

const KEY = "sim.origem";
const TTL_MS = 30 * 24 * 60 * 60 * 1000;    // o primeiro toque vale por 30 dias; depois, um link novo o substitui
const VALID = /^[A-Za-z0-9_.-]{1,64}$/;      // MESMA regra do backend (schemas/auth.py): valor fora dela é descartado

function clean(o: Origem): Origem {
  const out: Origem = {};
  for (const k of ["source", "medium", "campaign", "content"] as const) {
    const v = o[k]?.trim();
    if (v && VALID.test(v)) out[k] = v;
  }
  return out;
}

function read(): { at: number; origem: Origem } | null {
  try {
    const raw = localStorage.getItem(KEY);
    const parsed = raw ? JSON.parse(raw) : null;
    return parsed && typeof parsed.at === "number" && parsed.origem ? parsed : null;
  } catch { return null; }
}

/** Guarda `o` como primeiro toque, a menos que já exista um com menos de 30 dias. */
export function saveOrigem(o: Origem): void {
  const origem = clean(o);
  if (!Object.keys(origem).length) return;
  const cur = read();
  if (cur && Date.now() - cur.at < TTL_MS) return;
  try { localStorage.setItem(KEY, JSON.stringify({ at: Date.now(), origem })); } catch { /* modo privado: segue sem origem */ }
}

/** Lê ?utm_source/medium/campaign/content e ?v=<código do vídeo> da URL atual. */
export function captureOrigemFromUrl(): void {
  const q = new URLSearchParams(window.location.search);
  const v = q.get("v") ?? undefined;
  saveOrigem({
    source: q.get("utm_source") ?? (v ? "video" : undefined),
    medium: q.get("utm_medium") ?? undefined,
    campaign: q.get("utm_campaign") ?? v,
    content: q.get("utm_content") ?? undefined,
  });
}

/** Origem a enviar no cadastro (ou undefined, e o cadastro segue como sempre). */
export function getOrigem(): Origem | undefined {
  const cur = read();
  if (!cur || Date.now() - cur.at >= TTL_MS) return undefined;
  const origem = clean(cur.origem);
  return Object.keys(origem).length ? origem : undefined;
}
