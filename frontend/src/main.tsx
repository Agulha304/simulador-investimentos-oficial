import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./styles.css";
import { registerPwa } from "./pwa";
import { captureOrigemFromUrl } from "./services/origem";

captureOrigemFromUrl();   // ?utm_*/?v= em qualquer rota (inclusive /login e /cadastro): origem do cadastro
registerPwa();

createRoot(document.getElementById("root")!).render(<StrictMode><App /></StrictMode>);
