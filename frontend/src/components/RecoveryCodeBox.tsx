import { useState } from "react";

/** Mostra um código de recuperação UMA vez, com botão de copiar. */
export function RecoveryCodeBox({ code }: { code: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => { try { await navigator.clipboard.writeText(code); setCopied(true); } catch { setCopied(false); } };
  return (
    <div className="stack" style={{ alignItems: "stretch" }}>
      <div className="card" style={{ textAlign: "center", fontFamily: "monospace", fontSize: "1.35rem", letterSpacing: ".08em", fontWeight: 800, userSelect: "all", wordBreak: "break-all" }}>{code}</div>
      <button type="button" className="btn small" onClick={() => void copy()}>{copied ? "✅ Copiado!" : "📋 Copiar código"}</button>
    </div>
  );
}
