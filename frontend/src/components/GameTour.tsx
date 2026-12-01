import { useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";

interface Step {
  path: string;            // tela em que o passo acontece (o tutorial leva para lá se preciso)
  target?: string;         // valor de data-tour do elemento destacado (sem alvo = aviso no centro da tela)
  click?: boolean;         // true: o jogador precisa clicar no alvo; false: só lê e aperta "Próximo"
  title: string;
  text: string;
}

const STEPS: Step[] = [
  { path: "/painel", title: "Bem-vindo ao AllWays! 👋", text: "Vamos fazer um passeio rápido pelo básico: passar o mês, ajustar a sua rotina e ver o calendário. Durante o passeio só dá para clicar onde eu indicar. Se preferir, é só pular." },
  { path: "/painel", target: "nav-orcamento", click: true, title: "1. Orçamento do mês", text: "Este é o centro do jogo: aqui ficam as suas receitas e despesas do mês. Clique em “Orçamento do mês” no menu para abrir." },
  { path: "/orcamento", target: "budget-summary", title: "O resumo do mês", text: "Aqui você vê o saldo, o que já entrou e saiu e o que está previsto para o mês. O salário e as contas fixas já aparecem como “previsto”." },
  { path: "/orcamento", target: "budget-table", title: "Receitas e despesas previstas", text: "Esta lista é o seu orçamento. Use “+ Adicionar item” para incluir uma conta nova. Itens recorrentes (salário, aluguel) se repetem todo mês sozinhos." },
  { path: "/orcamento", target: "register-entry", title: "Registrar o que aconteceu", text: "Quando você paga ou recebe algo, é aqui que registra: ao clicar neste botão abre um formulário e o saldo da conta muda de verdade. (Não vamos registrar nada agora.)" },
  { path: "/orcamento", target: "close-month", title: "Passar o mês", text: "Quando terminar o mês, clique aqui. O jogo mostra o resumo, pede as decisões do mês e o tempo avança: salário, contas e imprevistos acontecem. Não vamos fechar o mês agora." },
  { path: "/orcamento", target: "pass-month", title: "Atalho para passar o mês", text: "Este botão fica no topo de todas as telas e leva direto ao fechamento do mês." },
  { path: "/orcamento", target: "nav-vida", click: true, title: "2. A sua rotina", text: "Agora vamos ajustar a sua rotina e ver o calendário. Clique em “Vida pessoal” no menu." },
  { path: "/vida", target: "life-choices", title: "Ajuste a sua rotina", text: "Em “Como você quer viver” você escolhe quanto trabalhar, como se alimentar, cuidar da saúde, curtir o lazer e quanto tempo dar à família. Cada escolha muda saúde, dinheiro e tempo livre, e dá para mudar quando quiser." },
  { path: "/vida", target: "life-activities", title: "Atividades e amizades", text: "Aqui você sai para conhecer gente, se divertir e cuidar dos relacionamentos. Cada atividade gasta tempo livre do mês e, às vezes, dinheiro." },
  { path: "/vida", target: "life-tab-calendar", click: true, title: "3. O seu calendário", text: "Clique em “Calendário” para ver como as horas do seu mês estão distribuídas." },
  { path: "/vida", target: "life-calendar", title: "Calendário do mês", text: "Aqui você vê o seu mês: trabalho, estudo, atividades e compromissos. Se o tempo estiver apertado, volte e ajuste a rotina." },
  { path: "/vida", target: "nav-carreira", click: true, title: "4. Carreira", text: "Aqui você acompanha o salário, procura empregos melhores, faz freelas e cursos. Clique em “Carreira”." },
  { path: "/carreira", target: "career-tabs", title: "Carreira", text: "“Procurar emprego” e “Freelas” servem para ganhar mais; o “Currículo” mostra o que você já conquistou." },
  { path: "/carreira", target: "nav-painel", click: true, title: "Voltar ao início", text: "O “Início” mostra o resumo da sua vida financeira. Clique nele." },
  { path: "/painel", title: "Pronto! 🎉", text: "Todo mês: 1) confira o Orçamento e registre o que aconteceu; 2) ajuste a rotina em Vida pessoal; 3) feche o mês. Explore Investir, Empresas, Imóveis e o resto do menu no seu ritmo. Boa sorte!" },
];

const PAD = 6;
const CARD_H = 210;          // altura aproximada do cartão (para escolher se fica acima ou abaixo do alvo)

/** Tutorial guiado da primeira partida: escurece a tela, destaca UM elemento e bloqueia o resto. Nos passos com clique só o elemento
 *  destacado responde; nos outros só o botão “Próximo”. “Pular tutorial” libera tudo. Não altera nada no jogo por conta própria. */
export function GameTour({ onFinish }: { onFinish: () => void }) {
  const [i, setI] = useState(0);
  const step = STEPS[i];
  const loc = useLocation();
  const nav = useNavigate();
  const [el, setEl] = useState<HTMLElement | null>(null);
  const [rect, setRect] = useState<{ top: number; left: number; width: number; height: number } | null>(null);
  const [vp, setVp] = useState({ w: window.innerWidth, h: window.innerHeight });
  const cardRef = useRef<HTMLDivElement>(null);
  const last = i === STEPS.length - 1;

  // leva para a tela do passo (ex.: depois de clicar no menu, ou se a pessoa usar o botão “voltar” do navegador)
  useEffect(() => { if (loc.pathname !== step.path) nav(step.path); }, [i, loc.pathname, step.path, nav]);

  // procura o alvo (a tela pode demorar para carregar), rola até ele e acompanha a posição
  useEffect(() => {
    setEl(null); setRect(null);
    if (!step.target) return;
    let found: HTMLElement | null = null;
    const started = Date.now();
    const tick = () => {
      setVp({ w: window.innerWidth, h: window.innerHeight });
      const cur = document.querySelector<HTMLElement>(`[data-tour="${step.target}"]`);
      if (!cur) {
        if (!found && Date.now() - started > 10000) setI((n) => Math.min(n + 1, STEPS.length - 1));       // alvo não existe nesta tela: não trava o tutorial
        return;
      }
      if (cur !== found) {
        found = cur;
        setEl(cur);
        const tall = cur.getBoundingClientRect().height > window.innerHeight * 0.55;
        cur.scrollIntoView({ block: tall ? "start" : "center", inline: "center" });
      }
      const r = cur.getBoundingClientRect();
      setRect((p) => (p && p.top === r.top && p.left === r.left && p.width === r.width && p.height === r.height ? p : { top: r.top, left: r.left, width: r.width, height: r.height }));
    };
    tick();
    const t = setInterval(tick, 150);
    return () => clearInterval(t);
  }, [i, step.target]);

  // passo de clique: clicar no alvo (que faz o que sempre faz) avança o tutorial
  useEffect(() => {
    if (!step.click || !el) return;
    const go = () => setI((n) => Math.min(n + 1, STEPS.length - 1));
    el.addEventListener("click", go, { once: true });
    return () => el.removeEventListener("click", go);
  }, [step.click, el]);

  // teclado: Enter/Espaço só funcionam no cartão do tutorial (e no alvo, nos passos de clique)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Enter" && e.key !== " ") return;
      const t = e.target as Node | null;
      if (t && (cardRef.current?.contains(t) || (step.click && el?.contains(t)))) return;
      e.preventDefault(); e.stopPropagation();
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [step.click, el]);

  const hole = rect ? { top: Math.max(0, rect.top - PAD), left: Math.max(0, rect.left - PAD), width: rect.width + PAD * 2, height: rect.height + PAD * 2 } : null;
  const hasTarget = !!step.target;
  const cardW = Math.min(360, vp.w - 24);
  let cardStyle: React.CSSProperties = { width: cardW, left: Math.max(12, (vp.w - cardW) / 2), top: "50%", transform: "translateY(-50%)" };
  if (hasTarget && hole) {
    const below = hole.top + hole.height + 12 + CARD_H < vp.h;
    const above = hole.top - 12 - CARD_H > 0;
    const left = Math.min(Math.max(12, hole.left), Math.max(12, vp.w - cardW - 12));
    cardStyle = below ? { width: cardW, left, top: hole.top + hole.height + 12 } : above ? { width: cardW, left, bottom: vp.h - hole.top + 12 } : { width: cardW, left, bottom: 12 };
  } else if (hasTarget) {
    cardStyle = { width: cardW, left: Math.max(12, (vp.w - cardW) / 2), bottom: 12 };
  }

  return (
    <div className="tour-root" role="dialog" aria-modal="true" aria-label="Tutorial">
      {hole ? (
        <>
          <div className="tour-block" style={{ top: 0, left: 0, right: 0, height: hole.top }} />
          <div className="tour-block" style={{ top: hole.top + hole.height, left: 0, right: 0, bottom: 0 }} />
          <div className="tour-block" style={{ top: hole.top, left: 0, width: hole.left, height: hole.height }} />
          <div className="tour-block" style={{ top: hole.top, left: hole.left + hole.width, right: 0, height: hole.height }} />
          {!step.click && <div className="tour-block clear" style={{ top: hole.top, left: hole.left, width: hole.width, height: hole.height }} />}
          <div className="tour-ring" style={{ top: hole.top, left: hole.left, width: hole.width, height: hole.height }} />
        </>
      ) : <div className="tour-block" style={{ inset: 0 }} />}
      <div className="tour-card" ref={cardRef} style={cardStyle}>
        <div className="tour-count">Passo {i + 1} de {STEPS.length}</div>
        <h3>{step.title}</h3>
        <p>{step.text}</p>
        {step.click && <p className="tour-hint">👆 Clique no botão destacado para continuar.</p>}
        <div className="tour-actions">
          <button type="button" className="btn ghost small" onClick={onFinish}>Pular tutorial</button>
          {!step.click && <button type="button" className="btn primary small" onClick={() => (last ? onFinish() : setI(i + 1))}>{last ? "Concluir" : "Próximo ▸"}</button>}
        </div>
      </div>
    </div>
  );
}
