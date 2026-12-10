import { useState } from "react";
import { Navigate, useParams } from "react-router-dom";
import { useAuth } from "../services/auth";
import { saveOrigem } from "../services/origem";

/** Link curto da descrição/bio de um vídeo (/v/s18): marca a origem do cadastro e leva ao cadastro (ou ao início, se já logado). */
export function VideoLink() {
  const { codigo } = useParams();
  useState(() => saveOrigem({ source: "video", campaign: codigo }));    // uma vez, antes do redirecionamento
  const { user, loading } = useAuth();
  if (loading) return <div className="center-screen muted">Carregando…</div>;
  return <Navigate to={user ? "/" : "/cadastro"} replace />;
}
