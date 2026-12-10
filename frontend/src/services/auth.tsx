import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { api, tokenStore, type User } from "./api";
import { clearCache } from "./dataCache";
import type { Origem } from "./origem";

interface AuthState {
  user: User | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, name: string, password: string, origem?: Origem) => Promise<void>;
  logout: () => void;
  finishTutorial: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  const loadMe = useCallback(async () => {
    if (!tokenStore.get()) { setUser(null); setLoading(false); return; }
    try { setUser(await api.me()); } catch { tokenStore.clear(); setUser(null); }
    finally { setLoading(false); }
  }, []);

  useEffect(() => { void loadMe(); }, [loadMe]);

  // presença: avisa o servidor que você está online (os amigos veem a bolinha verde); só com a aba visível
  const logged = user != null;
  useEffect(() => {
    if (!logged) return;
    const ping = () => { if (document.visibilityState === "visible") void api.me().catch(() => undefined); };
    const t = setInterval(ping, 45000);
    document.addEventListener("visibilitychange", ping);
    return () => { clearInterval(t); document.removeEventListener("visibilitychange", ping); };
  }, [logged]);

  const login = async (email: string, password: string) => {
    clearCache();
    tokenStore.set((await api.login(email, password)).access_token);
    await loadMe();
  };
  const register = async (email: string, name: string, password: string, origem?: Origem) => {
    clearCache();
    tokenStore.set((await api.register(email, name, password, origem)).access_token);
    await loadMe();
  };
  const finishTutorial = async () => {
    setUser((u) => (u ? { ...u, tutorial_done: true } : u));          // some na hora; o servidor guarda para as próximas vezes
    try { setUser(await api.tutorialDone()); } catch { /* sem rede: aparece de novo na próxima vez */ }
  };
  const logout = () => { tokenStore.clear(); clearCache(); setUser(null); };

  return <AuthContext.Provider value={{ user, loading, login, register, logout, finishTutorial }}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth fora do AuthProvider");
  return ctx;
}
