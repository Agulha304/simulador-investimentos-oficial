import { useEffect } from "react";
import { useNavigate, useParams } from "react-router-dom";

/** Link de convite de amizade: guarda o código e leva para o início; o Hub (já logado) consome o código e vira amigo de quem convidou. */
export function InvitePage() {
  const { token } = useParams();
  const nav = useNavigate();
  useEffect(() => {
    try { if (token) localStorage.setItem("pendingInvite", token); } catch { /* sem armazenamento: o link precisa ser aberto de novo */ }
    nav("/", { replace: true });
  }, [token, nav]);
  return <div className="center-screen muted">Abrindo convite…</div>;
}
