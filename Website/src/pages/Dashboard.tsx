/**
 * Dashboard – Truth Seeker
 *
 * Public, auth-adaptive home for the app.
 * - Logged in:  personalized greeting + verification stats + quick actions
 * - Logged out: generic overview + sign-in prompt + quick actions
 */

import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { supabase } from "@/integrations/supabase/client";
import { useAuth } from "@/components/AuthProvider";
import { motion } from "framer-motion";
import {
  Search,
  History as HistoryIcon,
  TrendingUp,
  ShieldCheck,
  CheckCircle2,
  AlertTriangle,
  XCircle,
  LogIn,
  type LucideIcon,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import Navbar from "@/components/Navbar";

type Stats = { total: number; verified: number; suspicious: number; fake: number; avgScore: number };

// Reusable stat tile used for total checks and each verdict count.
const StatCard = ({
  label,
  value,
  icon: Icon,
  color,
  loading,
}: {
  label: string;
  value: number;
  icon: LucideIcon;
  color: string;
  loading: boolean;
}) => (
  <Card className="border-border/50">
    <CardContent className="p-5">
      <Icon className={`h-5 w-5 ${color}`} />
      <p className="mt-3 font-display text-3xl font-bold">{loading ? "—" : value}</p>
      <p className="text-sm text-muted-foreground">{label}</p>
    </CardContent>
  </Card>
);

const Dashboard = () => {
  const { user } = useAuth();
  const [stats, setStats] = useState<Stats | null>(null);
  const [loadingStats, setLoadingStats] = useState(false);

  useEffect(() => {
    // Anonymous visitors see the dashboard shell, but no personal stats.
    if (!user) {
      setStats(null);
      return;
    }
    let active = true;
    (async () => {
      setLoadingStats(true);
      // Pull only the columns needed to calculate the cards on this page.
      const { data, error } = await supabase
        .from("verifications")
        .select("verdict, credibility_score")
        .eq("user_id", user.id);
      if (!active) return;
      if (!error && data) {
        // Turn raw verification rows into simple counts for the dashboard.
        const rows = data as unknown as { verdict: string; credibility_score: number | null }[];
        const total = rows.length;
        const verified = rows.filter((d) => d.verdict === "verified").length;
        const suspicious = rows.filter((d) => d.verdict === "suspicious").length;
        const fake = rows.filter((d) => d.verdict === "fake").length;
        const avgScore = total
          ? Math.round(rows.reduce((s, d) => s + (d.credibility_score ?? 0), 0) / total)
          : 0;
        setStats({ total, verified, suspicious, fake, avgScore });
      }
      setLoadingStats(false);
    })();
    return () => {
      // Prevent setting state after the component unmounts during navigation.
      active = false;
    };
  }, [user]);

  // Prefer the chosen username, then fall back to the email prefix.
  const displayName =
    (user?.user_metadata?.username as string | undefined) || user?.email?.split("@")[0] || "there";

  // Quick actions keep the dashboard useful even before the user has history.
  const actions: { to: string; label: string; desc: string; icon: LucideIcon }[] = [
    { to: "/verify", label: "Verify News", desc: "Check an article or image", icon: Search },
    { to: "/history", label: "History", desc: "Your past verifications", icon: HistoryIcon },
    { to: "/trends", label: "Live Trends", desc: "What's being verified now", icon: TrendingUp },
  ];

  return (
    <div className="min-h-screen bg-background">
      <Navbar />

      <div className="pointer-events-none fixed -top-40 right-0 h-[500px] w-[500px] rounded-full bg-primary/5 blur-3xl" />

      <main className="container mx-auto max-w-5xl px-4 py-12">
        <motion.div initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.5 }}>
          <span className="mb-2 inline-block rounded-full bg-primary/10 px-3 py-1 text-xs font-semibold uppercase tracking-wider text-primary">
            Dashboard
          </span>

          {user ? (
            <>
              <h1 className="font-display text-3xl font-bold md:text-4xl">
                Welcome back, <span className="capitalize">{displayName}</span> 👋
              </h1>
              <p className="mt-1 text-muted-foreground">Here's an overview of your fact-checking activity.</p>
            </>
          ) : (
            <>
              <h1 className="font-display text-3xl font-bold md:text-4xl">Your Fact-Checking Dashboard</h1>
              <p className="mt-1 text-muted-foreground">
                Verify news instantly. Sign in to save your history and unlock personal stats.
              </p>
            </>
          )}

          {/* Stats (logged-in) or sign-in prompt (anonymous) */}
          {user ? (
            <div className="mt-8 grid grid-cols-2 gap-4 md:grid-cols-4">
              <StatCard label="Total Checks" value={stats?.total ?? 0} icon={ShieldCheck} color="text-primary" loading={loadingStats} />
              <StatCard label="Verified" value={stats?.verified ?? 0} icon={CheckCircle2} color="text-verdict-verified" loading={loadingStats} />
              <StatCard label="Needs Review" value={stats?.suspicious ?? 0} icon={AlertTriangle} color="text-verdict-suspicious" loading={loadingStats} />
              <StatCard label="Likely Fake" value={stats?.fake ?? 0} icon={XCircle} color="text-verdict-fake" loading={loadingStats} />
            </div>
          ) : (
            <Card className="mt-8 border-border/50 glass">
              <CardContent className="flex flex-col items-center justify-between gap-4 py-6 sm:flex-row">
                <div className="flex items-center gap-3">
                  <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10">
                    <LogIn className="h-5 w-5 text-primary" />
                  </div>
                  <div>
                    <p className="font-medium">Track your verifications</p>
                    <p className="text-sm text-muted-foreground">Sign in to see your personal stats and history.</p>
                  </div>
                </div>
                <div className="flex gap-2">
                  <Link to="/auth">
                    <Button variant="outline">Log In</Button>
                  </Link>
                  <Link to="/auth?signup=true">
                    <Button>Get Started</Button>
                  </Link>
                </div>
              </CardContent>
            </Card>
          )}

          {/* Quick actions */}
          <div className="mt-8 grid gap-4 sm:grid-cols-3">
            {actions.map((a, i) => (
              <motion.div
                key={a.to}
                initial={{ opacity: 0, y: 10 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: 0.1 * i }}
              >
                <Link to={a.to}>
                  <Card className="group h-full border-border/50 transition-all hover:border-primary/40 hover:shadow-lg">
                    <CardContent className="p-6">
                      <div className="mb-4 flex h-12 w-12 items-center justify-center rounded-xl bg-primary/10 text-primary transition-all group-hover:bg-primary group-hover:text-primary-foreground">
                        <a.icon className="h-6 w-6" />
                      </div>
                      <h3 className="font-display text-lg font-semibold">{a.label}</h3>
                      <p className="mt-1 text-sm text-muted-foreground">{a.desc}</p>
                    </CardContent>
                  </Card>
                </Link>
              </motion.div>
            ))}
          </div>
        </motion.div>
      </main>
    </div>
  );
};

export default Dashboard;
