/**
 * Who is signed in.
 *
 * The session itself is an httpOnly cookie the browser cannot read, so this
 * asks the server. Nothing is kept in localStorage.
 */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import { ApiError, api, type Me } from "./api/client";
import { forgetPush, syncPush } from "./push";

interface SessionValue {
  me: Me | null;
  loading: boolean;
  /** The server could not be reached at all — not the same as signed out. */
  offline: boolean;
  refresh: () => Promise<void>;
  signOut: () => Promise<void>;
}

const SessionContext = createContext<SessionValue>({
  me: null,
  loading: true,
  offline: false,
  refresh: async () => {},
  signOut: async () => {},
});

export function SessionProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [loading, setLoading] = useState(true);
  const [offline, setOffline] = useState(false);

  const refresh = useCallback(async () => {
    try {
      setMe(await api.auth.me());
      setOffline(false);
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        setMe(null);
        setOffline(false);
      } else {
        // The shell is cached, so the app opens with no network. A sign-in
        // form that cannot reach the server would be a lie; say what is true.
        setOffline(true);
      }
    } finally {
      setLoading(false);
    }
  }, []);

  const signOut = useCallback(async () => {
    // While the session cookie is still valid, so the server accepts it.
    await forgetPush();
    await api.auth.signOut();
    setMe(null);
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // Each time someone is signed in, re-register this device's push
  // subscription for them (it never prompts).
  useEffect(() => {
    if (me) void syncPush();
  }, [me?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <SessionContext.Provider value={{ me, loading, offline, refresh, signOut }}>
      {children}
    </SessionContext.Provider>
  );
}

export const useSession = () => useContext(SessionContext);
