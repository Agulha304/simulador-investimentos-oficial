import { Suspense, useState } from "react";
import { RecoveryCodeBox } from "./RecoveryCodeBox";
import { Link, Outlet } from "react-router-dom";
import { RECOVERY_KEY, useAuth } from "../services/auth";

/** Moldura de fora da partida: logotipo à esquerda, conta no canto direito. */
export function HubLayout() {
  const { user, logout } = useAuth();
  const [code, setCode] = useState<string | null>(() => { try { return sessionStorage.getItem(RECOVERY_KEY); } catch { return null; } });
  const done = () => { try { sessionStorage.removeItem(RECOVERY_KEY); } catch { /* ignore */ } setCode(null); };
  return (
    <div className="hub-shell">
      <header className="hub-top">
        <Link to="/" className="logo"><span className="logo-mark" aria-hidden>🪙</span><span>Simula<b>Invest</b></span></Link>
        <div className="account">
          <div className="avatar big">{user?.name.slice(0, 1).toUpperCase()}</div>
          <div className="user-meta"><b>{user?.name}</b><small>{user?.email}</small></div>
          <Link to="/amigos" className="btn ghost small" title="Amigos e multiplayer">👥 Amigos</Link>
          <Link to="/configuracoes" className="btn ghost small" title="Configurações da conta">⚙ Configurações</Link>
          <button className="btn ghost small" onClick={logout}>Sair</button>
        </div>
      </header>
      {code && (
        <div className="modal-back" role="dialog" aria-modal="true" aria-label="Código de recuperação">
          <div className="card modal">
            <h2>🔑 Guarde o seu código de recuperação</h2>
            <p className="muted small" style={{ margin: 0 }}>Se você esquecer a senha, é com este código que você entra de novo: <b>não precisa de e-mail</b>. Ele aparece só agora. Copie e guarde num lugar seguro (anotação no celular, papel...). Se perder, dá para gerar outro em Configurações.</p>
            <RecoveryCodeBox code={code} />
            <button className="btn primary" onClick={done}>Já guardei, continuar</button>
          </div>
        </div>)}
      <main className="hub-main"><Suspense fallback={<div className="muted">Carregando…</div>}><Outlet /></Suspense></main>
    </div>
  );
}
