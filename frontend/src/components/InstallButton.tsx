import { useEffect, useState } from "react";
import { canInstall, install, isIos, isStandalone, onInstallChange } from "../pwa";

/** Botão "Instalar app": aparece quando o navegador permite instalar (ou, no iPhone, explica como). Some se já estiver instalado. */
export default function InstallButton() {
  const [, tick] = useState(0);
  const [help, setHelp] = useState(false);
  useEffect(() => onInstallChange(() => tick((n) => n + 1)), []);
  if (isStandalone()) return null;
  if (canInstall()) return <button type="button" className="btn small" onClick={() => void install()}>📲 Instalar app</button>;
  if (isIos()) return (
    <>
      <button type="button" className="btn small" onClick={() => setHelp((h) => !h)}>📲 Instalar app</button>
      {help && <span className="muted small" role="status">No Safari: toque em Compartilhar e depois em "Adicionar à Tela de Início".</span>}
    </>
  );
  return null;
}
