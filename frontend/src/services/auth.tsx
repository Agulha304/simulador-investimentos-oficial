import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { api, tokenStore, type User } from "./api";
import { clearCache } from "./dataCache";

interface AuthState {
  user: User | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, name: string, password: string) => Promise<void>;
  logout: () => void;
}

export const RECOVERY_KEY = "sim.recovery";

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

  const login = async (email: string, password: string) => {
    clearCache();
    tokenStore.set((await api.login(email, password)).access_token);
    await loadMe();
  };
  const register = async (email: string, name: string, password: string) => {
    clearCache();
    const r = await api.register(email, name, password);
    tokenStore.set(r.access_token);
    try { if (r.recovery_code) sessionStorage.setItem(RECOVERY_KEY, r.recovery_code); } catch { /* sem armazenamento: o código fica disponível em Configurações */ }
    await loadMe();
  };
  const logout = () => { tokenStore.clear(); clearCache(); setUser(null); };

  return <AuthContext.Provider value={{ user, loading, login, register, logout }}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth fora do AuthProvider");
  return ctx;
}
