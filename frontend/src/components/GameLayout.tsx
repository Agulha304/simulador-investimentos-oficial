import { Fragment, Suspense, useEffect, useState } from "react";
import { Link, NavLink, Navigate, Outlet, useLocation, useNavigate } from "react-router-dom";
import { fmtMonth } from "../lib/format";
import { gameStore, useActiveGame } from "../services/gameStore";
import { useApi } from "../services/dataCache";
import { sim, type GameSummary } from "../services/sim";
import { useAuth } from "../services/auth";
import { EndScreen } from "./EndScreen";
import { GameTour } from "./GameTour";
import { InvestNudge } from "./InvestNudge";
import { SearchBar } from "./SearchBar";

const INVEST = ["/mercado", "/renda-fixa", "/carteira", "/historico", "/ativo"];
const LIFE_NAV = [
  { to: "/painel", icon: "🏠", label: "Início" },
  { to: "/orcamento", icon: "📒", label: "Orçamento do mês", star: true },
  { to: "/mercado", icon: "📈", label: "Investir", group: INVEST },
  { to: "/empresas", icon: "🏪", label: "Empresas" },
  { to: "/imoveis", icon: "🏡", label: "Imóveis" },
  { to: "/automoveis", icon: "🚗", label: "Automóveis" },
  { to: "/patrimonio", icon: "🎻", label: "Bens" },
  { to: "/vida", icon: "💖", label: "Vida pessoal" },
  { to: "/carreira", icon: "💼", label: "Carreira" },
  { to: "/educacao", icon: "🎓", label: "Educação" },
  { to: "/mundo", icon: "✈️", label: "Mundo" },
  { to: "/multiplayer", icon: "🤝", label: "Multiplayer" },
  { to: "/economia", icon: "🌍", label: "Economia" },
  { to: "/desempenho", icon: "🏅", label: "Desempenho" },
  { to: "/resumos", icon: "📊", label: "Resumos" },
];
const TRAIN_NAV = [
  { to: "/painel", icon: "🏠", label: "Início" },
  { to: "/mercado", icon: "📈", label: "Investir", group: INVEST },
  { to: "/desempenho", icon: "🏅", label: "Desempenho" },
];
const INVEST_TABS = [
  { to: "/mercado", label: "Mercado" }, { to: "/renda-fixa", label: "Renda fixa" },
  { to: "/carteira", label: "Minha carteira" }, { to: "/historico", label: "Histórico de operações" },
];

/** Dentro da partida: barra superior (sair, data, avançar) + menu enxuto + sub-abas de investimento. */
export function GameLayout() {
  const active = useActiveGame();
  const nav = useNavigate();
  const loc = useLocation();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const { user, finishTutorial } = useAuth();
  const [version, setVersion] = useState(0); // incrementa após avançar o mês: remonta a página atual (sem recarregar o navegador)

  // um único GET /games/{id}, compartilhado (cache) com TrainingHome; refeito sozinho após qualquer mutação
  const { data: g, error: gameError } = useApi<GameSummary>(active ? `/games/${active.id}` : null);
  useEffect(() => { if (gameError && !g) { gameStore.set(null); nav("/"); } }, [gameError, g, nav]);

  if (!active) return <Navigate to="/" replace />;
  const training = active.kind === "TRAINING";
  const items = training ? TRAIN_NAV : LIFE_NAV;
  const inInvest = INVEST.some((p) => loc.pathname.startsWith(p));

  const advance = async () => {
    setBusy(true); setErr(null);
    try { await sim.trainAdvance(active.id, 1); setVersion((v) => v + 1); } catch (e) { setErr(e instanceof Error ? e.message : "Erro"); } finally { setBusy(false); }
  };
  // tutorial só na primeira partida de vida de cada conta (concluir ou pular grava no servidor e não volta)
  const showTour = !training && !!g?.started && !g?.ended && user?.tutorial_done === false;
  return (
    <div className="game-shell">
      {showTour && <GameTour onFinish={() => void finishTutorial()} />}
      <header className="game-top">
        <button className="btn ghost small exit" onClick={() => { gameStore.set(null); nav("/"); }}>⬅ Sair<span className="hide-sm"> da partida</span></button>
        <div className="game-title"><span className={`tag ${training ? "train" : "life"}`}>{training ? "🧪 Treino" : g?.multiplayer ? "🎮 Vida · 🤝 Multiplayer" : "🎮 Vida"}</span>{!training && g?.mode === "RANKED" && <span className="tag ranked">🏆 Ranqueado</span>}<b>{active.name}</b></div>
        {!training && <Link className="btn ghost small friends-link" to="/multiplayer" title="Amigos e multiplayer">👥<span className="hide-sm"> Amigos</span></Link>}
        <div className="game-date">
          {training && g?.market_date && <><span className="chip">📅 {fmtMonth(g.market_date)} · dados reais</span>
            <button className="btn primary small" disabled={busy || g.at_present} onClick={() => void advance()}>⏭ Avançar 1 mês</button></>}
          {!training && (g?.age != null || g?.month) && (
            <div className="game-meta">
              {g?.age != null && <span className="chip">🎂 {g.age} anos</span>}
              {g?.month && <span className="chip">📅 {fmtMonth(g.month)}</span>}
            </div>)}
          {!training && g?.month && !g?.ended && <Link className="btn primary small" to="/orcamento" data-tour="pass-month">⏭ Passar o mês</Link>}
        </div>
      </header>
      {!training && g?.ended && <EndScreen reason={g.ended} name={g.name} age={g.age} />}
      {training && <div className="training-banner">🎓 <b>Modo treino:</b> tudo aqui é simulado e o dinheiro é de mentirinha. Os preços são os <b>reais do passado</b>; você pode avançar meses ou voltar no tempo.</div>}
      {!training && g?.started && inInvest && <div className="sim-banner-game">🎲 <b>Mercado simulado:</b> o preço de partida de cada ativo é a cotação real de quando você começou; daqui para a frente os preços são <b>gerados pelo jogo</b> (economia, juros, crises). Não são previsões do mundo real.</div>}
      {err && <div className="alert" style={{ margin: "8px 16px" }}>{err}</div>}
      <div className="game-body">
        <nav className="game-nav" aria-label="Menu da partida">
          {items.map((n) => {
            const on = "group" in n && n.group ? inInvest : loc.pathname === n.to || loc.pathname.startsWith(`${n.to}/`);
            return <NavLink key={n.to} to={n.to} data-tour={`nav-${n.to.slice(1)}`} className={`gnav${on ? " on" : ""}`}><span className="gnav-icon" aria-hidden>{n.icon}</span><span className="gnav-label">{n.label}</span>{"star" in n && n.star ? <span className="gnav-dot" title="Faça todo mês">!</span> : null}</NavLink>;
          })}
        </nav>
        <main className="game-main">
          {inInvest && (
            <div className="invest-tabs">
              {INVEST_TABS.map((t) => <NavLink key={t.to} to={t.to} className={({ isActive }) => `itab${isActive ? " on" : ""}`}>{t.label}</NavLink>)}
              <div className="grow" /><SearchBar />
            </div>)}
          {inInvest && !training && <InvestNudge gameId={active.id} path={loc.pathname} />}
          <Fragment key={version}><Suspense fallback={<div className="muted">Carregando…</div>}><Outlet /></Suspense></Fragment>
        </main>
      </div>
    </div>
  );
}
