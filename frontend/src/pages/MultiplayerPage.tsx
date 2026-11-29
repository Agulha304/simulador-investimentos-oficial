import { useCallback, useEffect, useState } from "react";
import { Toast } from "../components/Toast";
import { fmtBRL } from "../lib/format";
import { sim } from "../services/sim";
import { useActiveGame } from "../services/gameStore";
import { RELATION_LABEL, social, type MatchRow, type MpState, type SearchRow, type SocialOverview } from "../services/social";

const errMsg = (e: unknown) => (e instanceof Error ? e.message : "Erro inesperado");
type MyGame = { id: number; name: string };

/** Multiplayer: amigos (busca por nome ou link), partidas entre amigos, bolsa das empresas dos jogadores e bens à venda. */
export function MultiplayerPage() {
  const active = useActiveGame();
  const [ov, setOv] = useState<SocialOverview | null>(null);
  const [st, setSt] = useState<MpState | null>(null);
  const [games, setGames] = useState<MyGame[]>([]);
  const [q, setQ] = useState("");
  const [found, setFound] = useState<SearchRow[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [matchName, setMatchName] = useState("");
  const [matchGame, setMatchGame] = useState<number | "">("");
  const [rel, setRel] = useState<Record<number, string>>({});
  const [joinGame, setJoinGame] = useState<Record<number, number>>({});
  const [qty, setQty] = useState<Record<number, string>>({});
  const [offer, setOffer] = useState({ good: "", price: "" });
  const load = useCallback(() => {
    social.overview().then(setOv).catch((x) => setErr(errMsg(x)));
    sim.hub().then((h) => setGames(h.games.filter((g) => g.kind === "LIFE" && g.started && !g.ended).map((g) => ({ id: g.id, name: g.name })))).catch(() => undefined);
    if (active) social.state().then(setSt).catch(() => setSt(null)); else setSt(null);
  }, [active]);
  useEffect(() => { load(); }, [load]);
  const act = async (fn: () => Promise<unknown>, ok: string | ((r: unknown) => string)) => {
    setBusy(true); setErr(null);
    try { const r = await fn(); setNote(typeof ok === "string" ? ok : ok(r)); } catch (x) { setErr(errMsg(x)); } finally { setBusy(false); load(); }
  };
  useEffect(() => {
    if (q.trim().length < 2) { setFound([]); return; }
    const t = setTimeout(() => { social.search(q.trim()).then(setFound).catch(() => setFound([])); }, 300);
    return () => clearTimeout(t);
  }, [q, ov?.friends.length]);
  const linkUrl = ov?.link_token ? `${window.location.origin}/convite/${ov.link_token}` : null;
  const copy = async () => { if (linkUrl) { try { await navigator.clipboard.writeText(linkUrl); setNote("Link copiado! Quem abrir já vira seu amigo no jogo."); } catch { setNote(linkUrl); } } };
  if (!ov) return err ? <div className="alert">{err}</div> : <div className="muted">Carregando…</div>;
  const joined = ov.matches.filter((m) => m.my_status === "JOINED");
  const invited = ov.matches.filter((m) => m.my_status === "INVITED");
  const hostMatches = joined.filter((m) => m.i_am_host);
  return (
    <div className="page">
      <header className="page-head"><div><h1>🤝 Multiplayer e amigos</h1>
        <p className="muted">Convide amigos para jogar com você. Cada um joga a própria vida, mas vocês se enxergam: empresas concorrentes, ações na bolsa e bens à venda entre jogadores.</p></div></header>
      {err && <div className="alert">{err}</div>}
      {note && <Toast text={note} onClose={() => setNote(null)} />}

      <section className="card stack">
        <h2>👥 Meus amigos</h2>
        {ov.friends.length === 0 ? <p className="muted small">Você ainda não tem amigos no jogo. Procure pelo nome ou mande o seu link.</p>
          : <ul className="list-plain">{ov.friends.map((f) => <li key={f.id}><span>🙂 {f.name}</span>
            <button className="link-btn" disabled={busy} onClick={() => window.confirm(`Desfazer a amizade com ${f.name}?`) && void act(() => social.friendRemove(f.id), "Amizade desfeita.")}>remover</button></li>)}</ul>}
        {ov.incoming.length > 0 && <>
          <h3>Pedidos recebidos</h3>
          <ul className="list-plain">{ov.incoming.map((f) => <li key={f.friendship_id}><span>{f.name} quer ser seu amigo</span><span className="row-gap">
            <button className="btn primary small" disabled={busy} onClick={() => void act(() => social.friendRespond(f.friendship_id, true), `${f.name} agora é seu amigo.`)}>Aceitar</button>
            <button className="btn small ghost" disabled={busy} onClick={() => void act(() => social.friendRespond(f.friendship_id, false), "Pedido recusado.")}>Recusar</button></span></li>)}</ul></>}
        {ov.outgoing.length > 0 && <p className="muted small">Aguardando resposta: {ov.outgoing.map((f) => f.name).join(", ")}</p>}
        <h3>Adicionar amigo</h3>
        <input placeholder="Digite o nome ou apelido da pessoa…" value={q} onChange={(e) => setQ(e.target.value)} />
        {found.map((u) => <div key={u.id} className="row between"><span>{u.name}</span>
          {u.relation === "FRIEND" ? <span className="chip up">já é amigo</span> : u.relation === "PENDING" ? <span className="chip">pedido enviado</span>
            : <button className="btn small primary" disabled={busy} onClick={() => void act(() => social.friendRequest(u.id), `Pedido enviado para ${u.name}.`)}>Enviar pedido</button>}</div>)}
        <h3>Ou mande um link</h3>
        <div className="row-gap">
          <button className="btn small" disabled={busy} onClick={() => void act(() => social.linkCreate(), "Link gerado.")}>{ov.link_token ? "Ver meu link" : "Gerar meu link"}</button>
          {linkUrl && <><input readOnly value={linkUrl} style={{ flex: 1, minWidth: 220 }} onFocus={(e) => e.currentTarget.select()} /><button className="btn small primary" onClick={() => void copy()}>Copiar</button></>}
        </div>
        <p className="muted small">Quem abrir o link (depois de entrar na conta) já vira seu amigo no jogo.</p>
      </section>

      {invited.length > 0 && (
        <section className="card stack"><h2>📨 Convites para jogar</h2>
          {invited.map((m: MatchRow) => (
            <div key={m.id} className="stack">
              <span><b>{m.host}</b> chamou você para a partida <b>{m.name}</b>{m.relation !== "NONE" ? <> como <b>{RELATION_LABEL[m.relation]?.toLowerCase()}</b> dele(a)</> : null}.</span>
              {games.length === 0 ? <span className="muted small">Comece uma partida de vida completa para aceitar.</span> : (
                <div className="row-gap">
                  <select value={joinGame[m.id] ?? games[0].id} onChange={(e) => setJoinGame({ ...joinGame, [m.id]: Number(e.target.value) })}>{games.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}</select>
                  <button className="btn primary small" disabled={busy} onClick={() => void act(() => social.matchRespond(m.id, true, joinGame[m.id] ?? games[0].id), "Você entrou na partida!")}>Entrar</button>
                  <button className="btn small ghost" disabled={busy} onClick={() => void act(() => social.matchRespond(m.id, false), "Convite recusado.")}>Recusar</button></div>)}
            </div>))}
        </section>)}

      <section className="card stack"><h2>🎮 Minhas partidas multiplayer</h2>
        {joined.length === 0 && <p className="muted small">Nenhuma ainda. Crie uma com uma das suas partidas de vida completa e convide os amigos.</p>}
        {joined.map((m) => (
          <div key={m.id} className="card stack">
            <div className="row between"><b>{m.name}</b><button className="link-btn" disabled={busy} onClick={() => window.confirm("Sair desta partida multiplayer?") && void act(() => social.matchLeave(m.id), "Você saiu.")}>sair</button></div>
            <ul className="list-plain small">{m.members.map((x) => <li key={x.account_id}><span>{x.name}{x.host ? " (anfitrião)" : ""}{x.game_name ? ` — ${x.game_name}` : ""}</span>
              <span className="chip">{x.status === "INVITED" ? "convidado" : x.relation !== "NONE" ? RELATION_LABEL[x.relation] : "amigo"}</span></li>)}</ul>
            {m.i_am_host && (
              <div className="row-gap">
                <select value={rel[m.id] ?? "__"} onChange={(e) => setRel({ ...rel, [m.id]: e.target.value })}>
                  <option value="__" disabled>Convidar amigo…</option>
                  {ov.friends.filter((f) => !m.members.some((x) => x.account_id === f.id && x.status !== "DECLINED")).map((f) => <option key={f.id} value={`f${f.id}`}>{f.name}</option>)}
                </select>
                <select value={rel[-m.id] ?? "NONE"} onChange={(e) => setRel({ ...rel, [-m.id]: e.target.value })} title="Como ele começa na sua vida">
                  {ov.relations.map((r) => <option key={r} value={r}>{RELATION_LABEL[r] ?? r}</option>)}</select>
                <button className="btn primary small" disabled={busy || !String(rel[m.id] ?? "").startsWith("f")}
                  onClick={() => void act(() => social.matchInvite(m.id, Number(String(rel[m.id]).slice(1)), rel[-m.id] ?? "NONE"), "Convite enviado!")}>Convidar</button>
              </div>)}
          </div>))}
        {hostMatches.length >= 0 && games.length > 0 && (
          <div className="row-gap">
            <input placeholder="Nome da nova partida multiplayer" value={matchName} onChange={(e) => setMatchName(e.target.value)} />
            <select value={matchGame} onChange={(e) => setMatchGame(e.target.value ? Number(e.target.value) : "")}>
              <option value="">Qual das suas vidas?</option>{games.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}</select>
            <button className="btn primary small" disabled={busy || !matchName.trim() || matchGame === ""} onClick={() => void act(() => social.matchCreate(matchName.trim(), Number(matchGame)), "Partida multiplayer criada!").then(() => setMatchName(""))}>Criar</button>
          </div>)}
        <p className="muted small">O parentesco inicial vale para quem você convida: ele pode virar seu irmão, pai ou mãe no jogo, ou só um amigo.</p>
      </section>

      {!active ? <p className="muted small">Entre em uma partida para ver a bolsa e os bens à venda dos outros jogadores.</p> : st && !st.in_match ? (
        <p className="muted small">Esta partida não está em um multiplayer. Crie ou entre em uma partida acima usando esta vida.</p>
      ) : st && (<>
        <section className="card stack"><h2>📈 Bolsa dos jogadores</h2>
          <p className="muted small">Empresas de capital aberto dos outros jogadores de <b>{st.match}</b> ({st.players.map((p) => p.name).join(", ")}). Suas ações valem {fmtBRL(st.holdings_value)}.</p>
          {st.market.length === 0 ? <p className="muted small">Nenhuma empresa listada ainda. Quando alguém abrir o capital, ela aparece aqui.</p> : (
            <div className="table-wrap"><table><thead><tr><th>Ação</th><th>Empresa</th><th>Dono</th><th className="r">Preço</th><th className="r">Disponível</th><th className="r">Minhas</th><th /></tr></thead>
              <tbody>{st.market.map((r) => (
                <tr key={r.listing_id}><td><b>{r.ticker}</b></td><td>{r.company}</td><td>{r.owner}</td><td className="r">{fmtBRL(r.price)}</td><td className="r">{r.available}</td><td className="r">{r.my_shares}</td>
                  <td><span className="row-gap"><input type="number" min={1} style={{ width: 80 }} value={qty[r.listing_id] ?? "10"} onChange={(e) => setQty({ ...qty, [r.listing_id]: e.target.value })} />
                    <button className="btn small primary" disabled={busy} onClick={() => void act(() => social.buyShares(r.listing_id, Number(qty[r.listing_id] ?? 10)), "Compra feita.")}>Comprar</button>
                    <button className="btn small ghost" disabled={busy || r.my_shares === 0} onClick={() => void act(() => social.sellShares(r.listing_id, Number(qty[r.listing_id] ?? 10)), "Venda feita.")}>Vender</button></span></td></tr>))}</tbody></table></div>)}
        </section>
        <section className="card stack"><h2>🏷️ Bens à venda entre jogadores</h2>
          {st.offers.others.length === 0 ? <p className="muted small">Nenhum bem anunciado pelos outros jogadores.</p> : (
            <ul className="list-plain">{st.offers.others.map((o) => <li key={o.id}><span><b>{o.name}</b> de {o.seller} — valor de mercado {fmtBRL(o.value)}</span>
              <button className="btn small primary" disabled={busy} onClick={() => window.confirm(`Comprar ${o.name} por ${fmtBRL(o.price)}?`) && void act(() => social.offerBuy(o.id), "Bem comprado! Veja em Bens.")}>Comprar por {fmtBRL(o.price)}</button></li>)}</ul>)}
          <h3>Meus anúncios</h3>
          {st.offers.mine.length === 0 ? <p className="muted small">Você não anunciou nada. Informe o número do bem (veja na página do bem, no endereço) e o preço.</p>
            : <ul className="list-plain">{st.offers.mine.map((o) => <li key={o.id}><span>{o.name} por {fmtBRL(o.price)}</span><button className="link-btn" disabled={busy} onClick={() => void act(() => social.offerCancel(o.id), "Anúncio retirado.")}>retirar</button></li>)}</ul>}
          <div className="row-gap"><input placeholder="Número do bem" style={{ width: 120 }} value={offer.good} onChange={(e) => setOffer({ ...offer, good: e.target.value })} />
            <input placeholder="Preço (R$)" style={{ width: 140 }} value={offer.price} onChange={(e) => setOffer({ ...offer, price: e.target.value })} />
            <button className="btn small primary" disabled={busy || !offer.good || !offer.price} onClick={() => void act(() => social.offerCreate(Number(offer.good), offer.price.replace(",", ".")), "Bem anunciado.").then(() => setOffer({ good: "", price: "" }))}>Anunciar</button></div>
        </section></>)}
    </div>
  );
}
