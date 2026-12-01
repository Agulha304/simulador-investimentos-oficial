import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { RecoveryCodeBox } from "../components/RecoveryCodeBox";
import { api } from "../services/api";

/** Esqueci a senha: pelo CÓDIGO DE RECUPERAÇÃO (sem e-mail) e, se o servidor tiver e-mail configurado, também por link. */
export function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [pw, setPw] = useState("");
  const [pw2, setPw2] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [newCode, setNewCode] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [emailOn, setEmailOn] = useState(false);
  const [byEmail, setByEmail] = useState(false);
  const [sent, setSent] = useState(false);
  useEffect(() => { api.recoveryOptions().then((o) => setEmailOn(o.email)).catch(() => undefined); }, []);

  async function onCode(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (pw !== pw2) { setError("As senhas não são iguais."); return; }
    setBusy(true);
    try { setNewCode((await api.resetWithCode(email, code, pw)).recovery_code); }
    catch (err) { setError(err instanceof Error ? err.message : "Erro inesperado"); }
    finally { setBusy(false); }
  }
  async function onEmail(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try { await api.forgotPassword(email); setSent(true); }
    catch (err) { setError(err instanceof Error ? err.message : "Erro inesperado"); }
    finally { setBusy(false); }
  }

  return (
    <div className="auth-wrap">
      <div className="card auth-card">
        <div className="brand big"><span className="brand-mark">◆</span><span>Simula<b>Invest</b></span></div>
        <h1>Esqueci minha senha</h1>
        {newCode ? (
          <>
            <div className="ok">✅ Senha redefinida! Agora é só entrar com a nova senha.</div>
            <p className="muted small" style={{ margin: 0 }}>O código que você usou foi gasto. Este é o seu <b>novo código de recuperação</b>: guarde-o (aparece só agora).</p>
            <RecoveryCodeBox code={newCode} />
            <Link className="btn primary" to="/login" style={{ textAlign: "center" }}>Ir para o login</Link>
          </>
        ) : byEmail ? (
          sent ? <div className="alert info">Se o e-mail existir, enviaremos um link para redefinir a senha. O link vale por 1 hora; confira também a caixa de spam.</div> : (
            <form className="stack" onSubmit={onEmail}>
              <p className="muted">Informe o e-mail da sua conta e enviaremos um link para criar uma nova senha.</p>
              <label>E-mail<input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoComplete="email" /></label>
              {error && <div className="alert">{error}</div>}
              <button className="btn primary" disabled={busy}>{busy ? "Aguarde…" : "Enviar link"}</button>
            </form>)
        ) : (
          <form className="stack" onSubmit={onCode}>
            <p className="muted">Use o <b>código de recuperação</b> que apareceu quando você criou a conta (ou que você gerou em Configurações). Não precisa de e-mail.</p>
            <label>E-mail da conta<input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoComplete="email" /></label>
            <label>Código de recuperação<input value={code} onChange={(e) => setCode(e.target.value)} required placeholder="XXXX-XXXX-XXXX-XXXX" autoComplete="off" autoCapitalize="characters" spellCheck={false} /></label>
            <label>Nova senha (8 a 72 caracteres)<input type="password" value={pw} onChange={(e) => setPw(e.target.value)} required minLength={8} maxLength={72} autoComplete="new-password" /></label>
            <label>Repita a nova senha<input type="password" value={pw2} onChange={(e) => setPw2(e.target.value)} required minLength={8} maxLength={72} autoComplete="new-password" /></label>
            {error && <div className="alert">{error}</div>}
            <button className="btn primary" disabled={busy}>{busy ? "Aguarde…" : "Redefinir a senha"}</button>
            <p className="muted small" style={{ margin: 0 }}>Perdeu o código também? Quem administra o site consegue redefinir a sua senha direto no servidor.</p>
          </form>
        )}
        {emailOn && !newCode && <p className="muted small center"><button type="button" className="link-btn" onClick={() => { setByEmail(!byEmail); setError(null); }}>{byEmail ? "Usar o código de recuperação" : "Prefiro receber um link por e-mail"}</button></p>}
        <p className="muted small center"><Link to="/login">Voltar para o login</Link></p>
      </div>
    </div>
  );
}
