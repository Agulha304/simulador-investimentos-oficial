import { useEffect, useState } from "react";
import { fmtBRL } from "../lib/format";
import { sim, type EcoEvent, type Rel } from "../services/sim";
import { social } from "../services/social";

const HELPABLE = ["processo_trabalhista", "calote_socio"];

const KIND: Record<string, [string, string]> = { FINANCIAL: ["💰", "Decisão financeira"], PERSONAL: ["💖", "Decisão pessoal"], ECONOMIC: ["🌍", "Acontecimento"], BUSINESS: ["🏪", "Decisão da empresa"] };

/** Decisão do mês: aparece ANTES do resumo do fechamento. Uma de cada vez; o resultado só é mostrado depois da escolha. */
export function DecisionModal({ events, onDone }: { events: EcoEvent[]; onDone: () => void }) {
  const [i, setI] = useState(0);
  const [outcome, setOutcome] = useState<string | null>(null);
  const [conseq, setConseq] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const ev = events[i];
  const [friends, setFriends] = useState<Rel[]>([]);
  const [helper, setHelper] = useState("");
  const [helpMsg, setHelpMsg] = useState<string | null>(null);
  useEffect(() => {
    setHelpMsg(null); setHelper("");
    if (HELPABLE.includes(ev.key)) sim.life().then((l) => setFriends((l.relationships ?? []).filter((r: Rel) => r.alive && r.stage !== "ENDED"))).catch(() => setFriends([]));
  }, [ev.id, ev.key]);
  const askHelp = async () => {
    setBusy(true); setErr(null);
    try { setHelpMsg((await social.askFriend(ev.id, Number(helper))).message); } catch (e) { setErr(e instanceof Error ? e.message : "Erro"); } finally { setBusy(false); }
  };
  const choose = async (key: string) => {
    setBusy(true); setErr(null);
    try { const r = await sim.ecoDecide(ev.id, key); setOutcome(r.event.outcome ?? "Feito!"); setConseq(r.event.consequences ?? []); }
    catch (e) { setErr(e instanceof Error ? e.message : "Erro"); }
    finally { setBusy(false); }
  };
  const next = () => { setOutcome(null); if (i + 1 >= events.length) onDone(); else setI(i + 1); };
  const [emoji, label] = KIND[ev.category] ?? ["🎲", "Decisão"];
  return (
    <div className="modal-back" role="dialog" aria-modal="true" aria-label="Decisão do mês">
      <div className="card modal">
        <div className="row between"><span className="tag life">{emoji} {label}</span><span className="muted small">{i + 1} de {events.length}</span></div>
        <h2>{ev.name}</h2>
        <p>{ev.description}</p>
        {err && <div className="alert popup">{err}</div>}
        {outcome === null ? (
          <>
            <div className="stack">{ev.options?.map((o) => (
              <button key={o.key} className="btn ghost decision-opt" disabled={busy} onClick={() => void choose(o.key)}>
                <b>{o.label}</b>{o.cost ? <span className="chip warn">custa ~{fmtBRL(String(o.cost))}</span> : null}<span className="muted small">{o.hint}</span></button>))}</div>
            {HELPABLE.includes(ev.key) && friends.length > 0 && (
              <div className="card stack">
                <span className="small">🤝 Pedir ajuda a um amigo (um advogado, por exemplo, pode ajudar ou cobrar menos, conforme a relação de vocês):</span>
                <div className="row-gap"><select value={helper} onChange={(e) => setHelper(e.target.value)}><option value="">Quem?</option>
                  {friends.map((f) => <option key={f.person_id} value={f.person_id}>{f.name} — {f.occupation} (afinidade {f.affinity})</option>)}</select>
                  <button className="btn small" disabled={busy || !helper} onClick={() => void askHelp()}>Pedir ajuda</button></div>
                {helpMsg && <span className="notice">{helpMsg}</span>}
              </div>)}
            <p className="muted small">O resultado nem sempre é o esperado. Se você não escolher, vale a opção mais prudente.</p>
          </>
        ) : (
          <>
            <div className="notice" role="status">🎲 {outcome}</div>
            {conseq.length > 0 && (
              <div className="card stack" aria-label="Consequências da sua escolha">
                <b>O que mudou</b>
                <ul className="list-plain">{conseq.map((c, k) => <li key={k}>{c}</li>)}</ul>
                <span className="muted small">Algumas escolhas só mostram o efeito completo mais para a frente.</span>
              </div>)}
            <button className="btn primary" onClick={next}>{i + 1 >= events.length ? "Ver o resumo do mês ▸" : "Próxima decisão ▸"}</button>
          </>)}
      </div>
    </div>
  );
}
