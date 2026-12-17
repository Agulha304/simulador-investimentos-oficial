import { useEffect, useState, type FormEvent } from "react";
import { fmtBRL } from "../lib/format";
import { social, type HireableFriend } from "../services/social";
import type { CompanyDetail } from "../services/api";

const errMsg = (e: unknown) => (e instanceof Error ? e.message : "Erro inesperado");

/** Contratar um amigo (ou parente) da sua vida: aceita conforme a afinidade; amigo-jogador recebe o salário na partida dele. */
export function HireFriendModal({ d, onClose, onDone }: { d: CompanyDetail; onClose: () => void; onDone: (msg: string) => void }) {
  const [list, setList] = useState<HireableFriend[] | null>(null);
  const [pid, setPid] = useState<number | null>(null);
  const roles = d.roles;
  const [role, setRole] = useState(roles.find((r) => !r.generic)?.key ?? roles[0]?.key ?? "");
  const [salary, setSalary] = useState(roles.find((r) => !r.generic)?.salary ?? roles[0]?.salary ?? "2500");
  const [regime, setRegime] = useState("CLT");
  const [hours, setHours] = useState(40);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { social.friendsToHire(d.company.id).then(setList).catch((x) => setMsg(errMsg(x))); }, [d.company.id]);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (pid == null) return;
    setBusy(true); setMsg(null);
    try {
      const r = await social.hireFriend(d.company.id, { person_id: pid, role, salary: String(salary).replace(",", "."), hours_week: hours, schedule: "5x2", regime });
      if (r.accepted) onDone(r.message); else setMsg(r.message);
    } catch (x) { setMsg(errMsg(x)); } finally { setBusy(false); }
  };
  return (
    <div className="modal-back" onMouseDown={onClose}>
      <form className="card modal" onMouseDown={(e) => e.stopPropagation()} onSubmit={submit}>
        <div className="row"><h2>🤝 Contratar um amigo</h2><button type="button" className="link-btn" onClick={onClose}>fechar ✕</button></div>
        <p className="muted small" style={{ margin: 0 }}>Amigos e parentes cobram metade do custo de contratação, mas só aceitam trabalhar com você se a afinidade for boa (mínimo 40).</p>
        {list === null ? <p className="muted">Carregando…</p> : list.length === 0 ? <p className="muted">Você ainda não tem amigos ou parentes para contratar. Faça amizades em Vida pessoal ou convide jogadores no Multiplayer.</p> : (
          <>
            <label>Quem<select value={pid ?? ""} onChange={(e) => setPid(e.target.value ? Number(e.target.value) : null)}>
              <option value="">Escolha…</option>
              {list.map((f) => <option key={f.person_id} value={f.person_id} disabled={f.working}>{f.name} — {f.player ? "jogador, " : ""}afinidade {f.affinity}{f.working ? " (já trabalha aqui)" : ""}</option>)}</select></label>
            <label>Cargo<select value={role} onChange={(e) => { setRole(e.target.value); const r = roles.find((x) => x.key === e.target.value); if (r) setSalary(r.salary); }}>
              {roles.map((r) => <option key={r.key} value={r.key}>{r.label} (referência {fmtBRL(r.salary)})</option>)}</select></label>
            <label>Salário (R$)<input value={salary} onChange={(e) => setSalary(e.target.value)} /></label>
            <label>Regime<select value={regime} onChange={(e) => setRegime(e.target.value)}><option value="CLT">CLT</option><option value="PJ">PJ</option></select></label>
            <label>Horas por semana<input type="number" min={20} max={70} value={hours} onChange={(e) => setHours(Number(e.target.value))} /></label>
          </>)}
        {msg && <div className="alert popup">{msg}</div>}
        <button className="btn primary" disabled={busy || pid == null}>{busy ? "Enviando…" : "Fazer a proposta"}</button>
      </form>
    </div>
  );
}
