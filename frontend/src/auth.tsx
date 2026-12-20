import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api } from "./api/endpoints";
import { setCsrfToken, setUnauthenticatedHandler } from "./api/client";
import { ApiError, messageFor } from "./api/errors";
import type { Role } from "./types/api";

export interface SignedInUser {
  username: string;
  role: Role;
}

type AuthState =
  | { status: "loading" }
  | { status: "anonymous"; notice: string | null }
  | { status: "signed_in"; user: SignedInUser };

interface AuthValue {
  state: AuthState;
  login: (username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthValue | null>(null);

/** Who is signed in. The session itself is an HTTP-only cookie; this holds only the display name, the role and (in the API
 * client, in memory) the CSRF token. The role only decides what is SHOWN: the backend enforces what is allowed. */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>({ status: "loading" });

  useEffect(() => {
    let active = true;
    // Any 401 while signed in (expired, signed out elsewhere, deactivated) returns to the login screen.
    setUnauthenticatedHandler(() => {
      setCsrfToken(null);
      setState({ status: "anonymous", notice: "Your session has ended. Please sign in again." });
    });
    api
      .me()
      .then((session) => {
        if (!active) return;
        setCsrfToken(session.csrf_token);
        setState({ status: "signed_in", user: { username: session.username, role: session.role } });
      })
      .catch((error: unknown) => {
        if (!active) return;
        // Not signed in is normal on first visit; anything else (backend down) is worth saying.
        const notice = error instanceof ApiError && error.kind === "unauthenticated" ? null : messageFor(error);
        setState({ status: "anonymous", notice });
      });
    return () => {
      active = false;
      setUnauthenticatedHandler(null);
    };
  }, []);

  const login = useCallback(async (username: string, password: string) => {
    const session = await api.login(username, password); // throws an ApiError the login form shows
    setCsrfToken(session.csrf_token);
    setState({ status: "signed_in", user: { username: session.username, role: session.role } });
  }, []);

  const logout = useCallback(async () => {
    try {
      await api.logout();
    } catch {
      // The session may already be gone; either way this browser is signed out now.
    }
    setCsrfToken(null);
    setState({ status: "anonymous", notice: null });
  }, []);

  const value = useMemo(() => ({ state, login, logout }), [state, login, logout]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used inside <AuthProvider>");
  return value;
}

/** The signed-in user, or null. Pages that only render when signed in can rely on it being set. */
export function useUser(): SignedInUser | null {
  const { state } = useAuth();
  return state.status === "signed_in" ? state.user : null;
}

export function useIsAdmin(): boolean {
  return useUser()?.role === "admin";
}
