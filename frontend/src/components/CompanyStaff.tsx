import { useEffect, useState } from "react";
import { api, type CoAideKind, type CoAideLevel, type CoStaffCandidate, type CompanyDetail } from "../services/api";
import { fmtBRL, fmtMonth } from "../lib/format";
import { AideBox } from "./CompanyGrowth";
import { RecruiterCard } from "./CompanyRecruiter";

type Act = (fn: () => Promise<CompanyDetail>, msg: string) => Promise<void>;
export type StaffKind = CoAideKind | "RECRUITER";
const LABEL: Record<StaffKind, string> = { MARKETER: "Marketeiro", MANAGER: "Gerente", CEO: "CEO", RECRUITER: "Contratador (headhunter)" };

/** Profissionais de gestão contratados (marketeiro, gerente, CEO, contratador): aparecem como funcionários, com briefing. */
export function staffList(d: CompanyDetail): { kind: StaffKind; title: string; name: string | null; level: string; fee: string; since: string }[] {
  const out: { kind: StaffKind; title: string; name: string | null; level: string; fee: string; since: string }[] = [];
  const a = d.aides;
  if (a?.marketer) out.push({ kind: "MARKETER", title: LABEL.MARKETER, name: a.marketer.name ?? null, level: a.marketer.label, fee: a.marketer.fee, since: a.marketer.hired_month });
  if (a?.manager) out.push({ kind: "MANAGER", title: LABEL.MANAGER, name: a.manager.name ?? null, level: a.manager.label, fee: a.manager.fee, since: a.manager.hired_month });
  if (a?.ceo) out.push({ kind: "CEO", title: LABEL.CEO, name: a.ceo.name ?? null, level: a.ceo.label, fee: a.ceo.fee, since: a.ceo.hired_month });
  if (d.recruiter && d.recruiter.status === "ACTIVE") out.push({ kind: "RECRUITER", title: LABEL.RECRUITER, name: d.recruiter.name ?? null, level: d.recruiter.tier_label, fee: d.recruiter.monthly_fee, since: d.recruiter.hired_month });
  return out;
}

export function StaffRows({ d, act, onBriefing }: { d: CompanyDetail; act: Act; onBriefing: (k: StaffKind) => void }) {
  const id = d.company.id;
  return (
    <>{staffList(d).map((s) => (
      <tr key={s.kind}>
        <td><b>{s.name ?? s.title}</b><br /><span className="muted small">{s.name ? `${s.title} · ` : ""}{s.level} · gestão</span></td>
        <td><span className="chip">Contrato</span></td><td className="muted small">—</td><td className="muted small">—</td><td className="muted small">—</td>
        <td className="r num">{fmtBRL(s.fee)}</td><td className="r num">{fmtBRL(s.fee)}<br /><span className="muted small">{s.name ? "salário mensal" : "taxa mensal"}</span></td>
        <td>desde {fmtMonth(s.since)}</td>
        <td className="r"><button className="btn small" onClick={() => onBriefing(s.kind)}>Briefing</button>{" "}
          <button className="link-btn" onClick={() => window.confirm(`Dispensar ${s.name ?? s.title}? Sem multa.`) && void act(() => (s.kind === "RECRUITER" ? api.coRecruiterDismiss(id) : api.coAideDismiss(id, s.kind as CoAideKind)), `${s.title} dispensado.`)}>dispensar</button></td>
      </tr>))}</>
  );
}

/** Popup do briefing do profissional de gestão (o mesmo conteúdo de antes, em janela). */
export function StaffBriefing({ d, kind, act, onClose, onReport, onTeam }: {
  d: CompanyDetail; kind: StaffKind; act: Act; onClose: () => void; onReport: (fn: () => Promise<never>) => Promise<void>; onTeam: () => void;
}) {
  return (
    <div className="modal-back" role="dialog" aria-modal="true" aria-label={`Briefing: ${LABEL[kind]}`}>
      <div className="card modal" style={{ maxWidth: 820, maxHeight: "88vh", overflow: "auto" }}>
        <div className="row between"><h2>Briefing — {LABEL[kind]}</h2><button className="link-btn" onClick={onClose}>fechar ✕</button></div>
        {kind === "RECRUITER" ? <RecruiterCard d={d} act={act} onReport={onReport as never} onTeam={() => { onClose(); onTeam(); }} /> : <AideBox d={d} kind={kind} title={LABEL[kind]} act={act} id={d.company.id} />}
      </div>
    </div>
  );
}

/** Contratação NEGOCIADA de gestão (marketeiro, gerente, CEO e contratador): lista de pessoas com nome, nível de proficiência e experiência;
 * você escolhe, propõe um salário e a pessoa aceita, contrapropõe ou recusa (como um funcionário comum). */
export function HireStaff({ d, kind, onDone }: { d: CompanyDetail; kind: StaffKind; onDone: (d: CompanyDetail, msg: string) => void }) {
  const [list, setList] = useState<CoStaffCandidate[] | null>(null);
  const [pick, setPick] = useState<CoStaffCandidate | null>(null);
  const [salary, setSalary] = useState("");
  const [counter, setCounter] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const id = d.company.id;
  useEffect(() => { api.coStaffCandidates(id, kind).then((r) => setList(r.candidates)).catch((e) => setMsg(e instanceof Error ? e.message : "Erro inesperado")); }, [id, kind]);
  const blurb: Record<StaffKind, string> = {
    MARKETER: "Gasta o orçamento mensal que você definir em campanhas; quanto melhor o nível, maior a chance de dar certo.",
    MANAGER: "Aumenta a produtividade; quanto mais rígido, mais rende, mas funcionários podem pedir demissão.",
    CEO: "Toca a empresa por você: faz uma melhoria por mês (custos, marca, qualidade ou processos) e envia um relatório mensal.",
    RECRUITER: "Procura e negocia por você: monta propostas de equipe e cargos obrigatórios (e pode trazer marketeiro e CEO) para você aprovar.",
  };
  async function send(value: string) {
    if (!pick) return;
    setBusy(true); setMsg(null);
    try {
      const r = await api.coStaffHire(id, kind, pick.id, value.replace(/\./g, "").replace(",", "."));
      if (r.status === "ACCEPTED" && r.company) onDone(r.company, `${pick.name} contratado(a) como ${LABEL[kind].toLowerCase()}: configure o briefing pelo botão "Briefing" na lista de funcionários.`);
      else if (r.status === "COUNTER") { setCounter(r.counter_offer ?? value); setMsg(r.message); }
      else { setMsg(r.message); setList((l) => (l ?? []).filter((x) => x.id !== pick.id)); setPick(null); setCounter(null); }
    } catch (e) { setMsg(e instanceof Error ? e.message : "Erro inesperado"); } finally { setBusy(false); }
  }
  const levels: CoAideLevel[] = ["LOW", "MID", "HIGH"];
  return (
    <>
      <p className="muted small" style={{ margin: 0 }}>{blurb[kind]} Escolha uma pessoa e negocie o salário mensal (quanto maior a proficiência, maior a pretensão). Pode dispensar sem multa.</p>
      {msg && <div className={counter ? "ok" : "alert"}>{msg}</div>}
      {list === null && !msg && <span className="muted small">Procurando candidatos…</span>}
      {list && list.length === 0 && <div className="empty">Nenhum candidato disponível neste mês: tente de novo no próximo.</div>}
      {list && list.length > 0 && (
        <div className="table-wrap"><table>
          <thead><tr><th>Nome</th><th>Proficiência</th><th className="r">Experiência</th><th className="r">Pretensão/mês</th><th /></tr></thead>
          <tbody>{levels.flatMap((lv) => list.filter((x) => x.level === lv)).map((x) => (
            <tr key={x.id}><td><b>{x.name}</b></td><td><span className="chip">{x.level_label}</span></td><td className="r num">{x.experience_years} ano(s)</td>
              <td className="r num">{fmtBRL(x.asking_salary)}</td>
              <td className="r"><button type="button" className="btn small primary" onClick={() => { setPick(x); setSalary(String(Math.round(Number(x.asking_salary)))); setCounter(null); setMsg(null); }}>Propor</button></td></tr>))}</tbody>
        </table></div>
      )}
      {pick && (
        <div className="card stack" aria-label={`Proposta para ${pick.name}`}>
          <b>Proposta para {pick.name}</b>
          <span className="muted small">{pick.level_label} · {pick.experience_years} ano(s) de experiência · pretensão {fmtBRL(pick.asking_salary)}/mês. O salário é cobrado todo mês no fechamento.</span>
          <label>Salário mensal (R$)<input inputMode="decimal" value={salary} onChange={(e) => { setSalary(e.target.value); setCounter(null); }} /></label>
          <div className="row-gap">
            <button type="button" className="btn primary" disabled={busy || !Number(salary.replace(",", "."))} onClick={() => void send(salary)}>{busy ? "Enviando…" : "Enviar proposta"}</button>
            {counter && <button type="button" className="btn small" disabled={busy} onClick={() => void send(counter)}>Aceitar contraproposta ({fmtBRL(counter)})</button>}
            <button type="button" className="link-btn" onClick={() => { setPick(null); setCounter(null); }}>cancelar</button>
          </div>
        </div>)}
    </>
  );
}
