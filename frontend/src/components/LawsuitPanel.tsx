import { useCallback, useEffect, useState } from "react";
import { fmtBRL } from "../lib/format";
import { sim, type Rel } from "../services/sim";
import { social, type LawsuitJob } from "../services/social";

const errMsg = (e: unknown) => (e instanceof Error ? e.message : "Erro inesperado");

/** Processar o empregador: você escolhe o que alegar. PJ alegando vínculo tem a causa mais fácil. */
export function LawsuitPanel({ onResult }: { onResult: (msg: string) => void }) {
  const [jobs, setJobs] = useState<LawsuitJob[]>([]);
  const [open, setOpen] = useState(false);
  const [jobId, setJobId] = useState<number | null>(null);
  const [claim, setClaim] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [lawyers, setLawyers] = useState<Rel[]>([]);
  const [lawyer, setLawyer] = useState("");
  useEffect(() => { sim.life().then((l) => setLawyers((l.relationships ?? []).filter((r: Rel) => r.alive && r.stage !== "ENDED" && /advog/i.test(r.occupation)))).catch(() => undefined); }, []);
  const load = useCallback(() => { social.lawsuitOptions().then(setJobs).catch(() => setJobs([])); }, []);
  useEffect(() => { load(); }, [load]);
  if (jobs.length === 0) return null;
  const job = jobs.find((j) => j.job_id === jobId);
  const file = async () => {
    if (!job || !claim) return;
    if (!window.confirm(`Processar ${job.employer}? ${job.active ? "A relação de trabalho termina. " : ""}Você paga advogado e custas se perder.`)) return;
    setBusy(true); setErr(null);
    try { const r = await social.lawsuitFile(job.job_id, claim, lawyer ? Number(lawyer) : undefined); onResult(r.message); setOpen(false); setJobId(null); setClaim(""); }
    catch (x) { setErr(errMsg(x)); } finally { setBusy(false); load(); }
  };
  return (
    <section className="card stack">
      <div className="row between"><h2>⚖️ Processar o empregador</h2><button className="btn small ghost" onClick={() => setOpen(!open)}>{open ? "fechar" : "Abrir processo"}</button></div>
      {open && (<>
        <p className="muted small">Escolha o emprego e o que alegar. Cada emprego só pode ser processado uma vez; se for o atual, a relação de trabalho termina. Quem trabalha como PJ e alega vínculo empregatício tem muito mais chance.</p>
        {err && <div className="alert popup">{err}</div>}
        <select value={jobId ?? ""} onChange={(e) => { setJobId(e.target.value ? Number(e.target.value) : null); setClaim(""); }}>
          <option value="">Qual emprego?</option>{jobs.map((j) => <option key={j.job_id} value={j.job_id}>{j.title} — {j.employer} ({j.kind}{j.active ? ", atual" : ""})</option>)}</select>
        {job && <div className="stack">{job.claims.map((c) => (
          <label key={c.key} className="check"><input type="radio" name="claim" checked={claim === c.key} onChange={() => setClaim(c.key)} />
            <span><b>{c.label}</b> — chance ≈ {c.chance}% · <span className="muted small">{c.hint}</span></span></label>))}
          <span className="muted small">Se ganhar: indenização estimada pelo seu salário ({fmtBRL(job.net)}/mês) menos 20% de advogado. Se perder: R$ 2.500 de advogado e custas.</span></div>}
        {lawyers.length > 0 && <label className="stack"><span className="muted small">🤝 Amigo advogado (pode ajudar ou cobrar menos, conforme a relação)</span>
          <select value={lawyer} onChange={(e) => setLawyer(e.target.value)}><option value="">Contratar advogado normalmente</option>
            {lawyers.map((l) => <option key={l.person_id} value={l.person_id}>{l.name} (afinidade {l.affinity})</option>)}</select></label>}
        <div><button className="btn danger small" disabled={busy || !job || !claim} onClick={() => void file()}>Entrar com o processo</button></div>
      </>)}
    </section>
  );
}
