import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { supabase } from "@/integrations/supabase/client";
import type { User, Session } from "@supabase/supabase-js";

type AuthContextType = {
  user: User | null;
  session: Session | null;
  loading: boolean;
  role: string | null;
  isAdmin: boolean;
};

// Shared auth state so every page can know who is logged in and what role they have.
const AuthContext = createContext<AuthContextType>({
  user: null,
  session: null,
  loading: true,
  role: null,
  isAdmin: false,
});

export const useAuth = () => useContext(AuthContext);

export const AuthProvider = ({ children }: { children: ReactNode }) => {
  const [user, setUser] = useState<User | null>(null);
  const [session, setSession] = useState<Session | null>(null);
  const [loading, setLoading] = useState(true);
  const [role, setRole] = useState<string | null>(null);

  // Roles live in the profiles table, separate from Supabase's auth user object.
  const loadRole = async (uid: string | undefined) => {
    if (!uid) {
      setRole(null);
      return;
    }
    try {
      const { data } = await supabase
        .from("profiles")
        .select("role")
        .eq("user_id", uid)
        .maybeSingle();
      setRole((data?.role as string | undefined) ?? "user");
    } catch (err) {
      // Fail closed: if we can't confirm the role, treat as least-privilege.
      console.error("Failed to load user role:", err);
      setRole("user");
    }
  };

  useEffect(() => {
    // First page load: ask Supabase if a saved session already exists.
    const init = async () => {
      try {
        const { data: { session } } = await supabase.auth.getSession();
        setSession(session);
        setUser(session?.user ?? null);
        await loadRole(session?.user?.id);
      } catch (err) {
        console.error("Supabase auth error:", err);
      } finally {
        setLoading(false);
      }
    };
    init();

    // Keep React state synced when the user logs in, logs out, or refreshes a token.
    const { data: { subscription } } = supabase.auth.onAuthStateChange((_event, session) => {
      setSession(session);
      setUser(session?.user ?? null);
      loadRole(session?.user?.id);
      setLoading(false);
    });

    // Unsubscribe when the provider unmounts so Supabase does not keep old listeners.
    return () => subscription.unsubscribe();
  }, []);

  return (
    <AuthContext.Provider value={{ user, session, loading, role, isAdmin: role === "admin" }}>
      {children}
    </AuthContext.Provider>
  );
};
