import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, post } from "./api";
import type { Session } from "./types";

type AuthState = {
  session: Session | null;
  loading: boolean;
  refresh: () => Promise<Session | null>;
  signIn: (email: string, password: string) => Promise<{ mfa_required: boolean; session: Session }>;
  signOut: () => Promise<void>;
  hasRole: (...roles: string[]) => boolean;
  can: (capability: string) => boolean;
  isStaff: boolean;
  isFamily: boolean;
};

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    try {
      const me = await api<Session>("/v1/auth/me");
      setSession(me);
      return me;
    } catch {
      setSession(null);
      return null;
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
    const onUnauthorized = () => setSession(null);
    window.addEventListener("lr:unauthorized", onUnauthorized);
    return () => window.removeEventListener("lr:unauthorized", onUnauthorized);
  }, [refresh]);

  const signIn = useCallback(async (email: string, password: string) => {
    const res = await api<{ mfa_required: boolean } & Session>("/v1/auth/login", {
      method: "POST",
      body: { email, password },
    });
    if (!res.mfa_required) {
      const me = await api<Session>("/v1/auth/me");
      setSession(me);
      return { mfa_required: false, session: me };
    }
    return { mfa_required: true, session: res };
  }, []);

  const signOut = useCallback(async () => {
    try {
      await post("/v1/auth/logout");
    } finally {
      setSession(null);
    }
  }, []);

  const value = useMemo<AuthState>(() => {
    const roles = session?.roles ?? [];
    return {
      session,
      loading,
      refresh,
      signIn,
      signOut,
      hasRole: (...wanted: string[]) => wanted.some((r) => roles.includes(r as never)),
      can: (capability: string) => session?.capabilities?.includes(capability) ?? false,
      isStaff: session?.user.kind === "staff",
      isFamily: session?.user.kind === "family",
    };
  }, [session, loading, refresh, signIn, signOut]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
