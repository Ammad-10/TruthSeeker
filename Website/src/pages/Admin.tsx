/**
 * Admin Dashboard – Truth Seeker
 *
 * Admin-only control panel: platform-wide stats, user management
 * (promote / demote / delete), and a recent-activity feed across all
 * users. All data comes from SECURITY DEFINER RPCs gated by is_admin(),
 * so no elevated key is exposed to the browser.
 */

import { useState, useCallback, useEffect } from "react";
import { supabase } from "@/integrations/supabase/client";
import { useAuth } from "@/components/AuthProvider";
import { motion } from "framer-motion";
import {
  Users,
  BarChart3,
  CheckCircle2,
  AlertTriangle,
  XCircle,
  ShieldCheck,
  ShieldOff,
  Trash2,
  Newspaper,
  Clock,
  type LucideIcon,
} from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { useToast } from "@/hooks/use-toast";
import Navbar from "@/components/Navbar";

type AdminUser = {
  user_id: string;
  email: string;
  username: string | null;
  role: string;
  created_at: string;
  verification_count: number;
};

type GlobalTrends = {
  total_users: number;
  total_checks: number;
  verified: number;
  suspicious: number;
  fake: number;
  avg_score: number;
};

type RecentVerification = {
  id: string;
  email: string;
  headline: string | null;
  credibility_score: number;
  verdict: string;
  created_at: string;
};

type ConfirmState =
  | { kind: "deleteUser"; id: string; label: string }
  | { kind: "deleteVerification"; id: string; label: string }
  | null;

// Shared animation settings keep admin cards appearing in a steady sequence.
const fadeUp = {
  hidden: { opacity: 0, y: 20 },
  visible: (i: number) => ({
    opacity: 1,
    y: 0,
    transition: { delay: i * 0.08, duration: 0.5, ease: "easeOut" as const },
  }),
};

const verdictConfig: Record<string, { icon: LucideIcon; color: string; bg: string; label: string }> = {
  verified: { icon: CheckCircle2, color: "text-verdict-verified", bg: "bg-verdict-verified/10", label: "Verified" },
  suspicious: { icon: AlertTriangle, color: "text-verdict-suspicious", bg: "bg-verdict-suspicious/10", label: "Suspicious" },
  fake: { icon: XCircle, color: "text-verdict-fake", bg: "bg-verdict-fake/10", label: "Likely Fake" },
};

const Admin = () => {
  const { user } = useAuth();
  const { toast } = useToast();
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [trends, setTrends] = useState<GlobalTrends | null>(null);
  const [recent, setRecent] = useState<RecentVerification[]>([]);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<ConfirmState>(null);

  const fetchAll = useCallback(async () => {
    setLoading(true);
    // These RPCs are admin-only in the database, so the browser never needs a service key.
    const [usersRes, trendsRes, recentRes] = await Promise.all([
      supabase.rpc("admin_list_users"),
      supabase.rpc("admin_global_trends"),
      supabase.rpc("admin_recent_verifications", { limit_count: 15 }),
    ]);

    const firstError = usersRes.error || trendsRes.error || recentRes.error;
    if (firstError) {
      toast({ title: "Failed to load admin data", description: firstError.message, variant: "destructive" });
    }
    if (usersRes.data) setUsers(usersRes.data as AdminUser[]);
    if (trendsRes.data?.[0]) setTrends(trendsRes.data[0] as GlobalTrends);
    if (recentRes.data) setRecent(recentRes.data as RecentVerification[]);
    setLoading(false);
  }, [toast]);

  useEffect(() => {
    // Load everything once when the admin page opens.
    fetchAll();
  }, [fetchAll]);

  const handleSetRole = async (target: AdminUser, newRole: string) => {
    // Role changes go through an RPC so database rules stay centralized.
    setBusyId(target.user_id);
    const { error } = await supabase.rpc("admin_set_role", { target_user: target.user_id, new_role: newRole });
    if (error) {
      toast({ title: "Could not update role", description: error.message, variant: "destructive" });
    } else {
      toast({ title: "Role updated", description: `${target.email} is now ${newRole}.` });
      await fetchAll();
    }
    setBusyId(null);
  };

  const runConfirmed = async () => {
    if (!confirm) return;
    setBusyId(confirm.id);
    // The same dialog confirms both destructive actions.
    if (confirm.kind === "deleteUser") {
      const { error } = await supabase.rpc("admin_delete_user", { target_user: confirm.id });
      if (error) {
        toast({ title: "Could not delete user", description: error.message, variant: "destructive" });
      } else {
        toast({ title: "User deleted", description: `${confirm.label} and all their records were removed.` });
        await fetchAll();
      }
    } else {
      const { error } = await supabase.rpc("admin_delete_verification", { target_id: confirm.id });
      if (error) {
        toast({ title: "Could not delete record", description: error.message, variant: "destructive" });
      } else {
        toast({ title: "Record deleted" });
        await fetchAll();
      }
    }
    setBusyId(null);
    setConfirm(null);
  };

  // The RPC returns a numeric average; round it for display.
  const avgScore = trends ? Math.round(Number(trends.avg_score)) : 0;

  // Card and chart data are defined as arrays so JSX below stays compact.
  const statCards = [
    { label: "Total Users", value: trends?.total_users ?? 0, icon: Users, color: "text-primary" },
    { label: "Total Checks", value: trends?.total_checks ?? 0, icon: BarChart3, color: "text-primary" },
    { label: "Verified", value: trends?.verified ?? 0, icon: CheckCircle2, color: "text-verdict-verified" },
    { label: "Likely Fake", value: trends?.fake ?? 0, icon: XCircle, color: "text-verdict-fake" },
  ];

  const distribution = [
    { key: "verified", label: "Verified", count: trends?.verified ?? 0, color: "bg-verdict-verified" },
    { key: "suspicious", label: "Suspicious", count: trends?.suspicious ?? 0, color: "bg-verdict-suspicious" },
    { key: "fake", label: "Likely Fake", count: trends?.fake ?? 0, color: "bg-verdict-fake" },
  ];

  const getTimeAgo = (dateStr: string) => {
    // Keep recent activity timestamps short enough for table/card layouts.
    const diff = Date.now() - new Date(dateStr).getTime();
    const mins = Math.floor(diff / 60000);
    if (mins < 60) return `${mins}m ago`;
    const hours = Math.floor(mins / 60);
    if (hours < 24) return `${hours}h ago`;
    return `${Math.floor(hours / 24)}d ago`;
  };

  return (
    <div className="min-h-screen bg-background">
      <Navbar />

      <div className="pointer-events-none fixed -top-40 left-0 h-[500px] w-[500px] rounded-full bg-primary/5 blur-3xl" />
      <div className="pointer-events-none fixed bottom-0 right-0 h-[400px] w-[400px] rounded-full bg-accent/5 blur-3xl" />

      <main className="container mx-auto max-w-6xl px-4 py-12">
        <motion.div initial="hidden" animate="visible" variants={fadeUp} custom={0}>
          <span className="mb-2 inline-flex items-center gap-2 rounded-full bg-primary/10 px-3 py-1 text-xs font-semibold uppercase tracking-wider text-primary">
            <ShieldCheck className="h-3.5 w-3.5" />
            Admin
          </span>
          <h1 className="font-display text-3xl font-bold">Admin Dashboard</h1>
          <p className="mt-1 text-muted-foreground">
            Manage users and monitor verification activity across the platform
          </p>
        </motion.div>

        {loading ? (
          <div className="flex items-center justify-center py-24 text-muted-foreground">
            <div className="h-6 w-6 animate-spin rounded-full border-2 border-primary border-t-transparent mr-3" />
            Loading admin data...
          </div>
        ) : (
          <>
            {/* Stat cards */}
            <div className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              {statCards.map((s, i) => (
                <motion.div key={s.label} initial="hidden" animate="visible" variants={fadeUp} custom={i + 1}>
                  <Card className="border-border/50 hover-lift">
                    <CardContent className="flex items-center gap-4 p-5">
                      <div className={`flex h-12 w-12 items-center justify-center rounded-xl bg-muted ${s.color}`}>
                        <s.icon className="h-6 w-6" />
                      </div>
                      <div>
                        <p className="text-sm text-muted-foreground">{s.label}</p>
                        <p className="font-display text-2xl font-bold">{s.value}</p>
                      </div>
                    </CardContent>
                  </Card>
                </motion.div>
              ))}
            </div>

            {/* Distribution + average */}
            <div className="mt-8 grid gap-6 md:grid-cols-2">
              <motion.div initial="hidden" animate="visible" variants={fadeUp} custom={5}>
                <Card className="border-border/50">
                  <CardHeader className="pb-3">
                    <CardTitle className="text-lg">Verdict Distribution</CardTitle>
                  </CardHeader>
                  <CardContent className="space-y-4">
                    {distribution.map((item) => {
                      const total = trends?.total_checks ?? 0;
                      const pct = total > 0 ? Math.round((item.count / total) * 100) : 0;
                      return (
                        <div key={item.key}>
                          <div className="mb-1.5 flex items-center justify-between text-sm">
                            <span className="font-medium">{item.label}</span>
                            <span className="text-muted-foreground">{item.count} ({pct}%)</span>
                          </div>
                          <div className="h-2.5 w-full overflow-hidden rounded-full bg-muted">
                            <div className={`h-full rounded-full ${item.color} transition-all duration-700`} style={{ width: `${pct}%` }} />
                          </div>
                        </div>
                      );
                    })}
                  </CardContent>
                </Card>
              </motion.div>

              <motion.div initial="hidden" animate="visible" variants={fadeUp} custom={6}>
                <Card className="border-border/50">
                  <CardHeader className="pb-3">
                    <CardTitle className="text-lg">Average Credibility</CardTitle>
                  </CardHeader>
                  <CardContent className="flex flex-col items-center justify-center py-6">
                    <div className="relative flex h-32 w-32 items-center justify-center">
                      <svg className="absolute inset-0 -rotate-90" viewBox="0 0 120 120">
                        <circle cx="60" cy="60" r="52" fill="none" stroke="hsl(var(--muted))" strokeWidth="10" />
                        <circle
                          cx="60" cy="60" r="52" fill="none"
                          stroke="hsl(var(--primary))"
                          strokeWidth="10"
                          strokeDasharray={`${(avgScore / 100) * 327} 327`}
                          strokeLinecap="round"
                          className="transition-all duration-1000"
                        />
                      </svg>
                      <span className="font-display text-3xl font-bold">{avgScore}%</span>
                    </div>
                    <p className="mt-4 text-sm text-muted-foreground">Across all platform checks</p>
                  </CardContent>
                </Card>
              </motion.div>
            </div>

            {/* Users */}
            <motion.div initial="hidden" animate="visible" variants={fadeUp} custom={7} className="mt-8">
              <Card className="border-border/50 overflow-hidden">
                <CardHeader className="pb-3">
                  <CardTitle className="flex items-center gap-2 text-lg">
                    <Users className="h-5 w-5 text-primary" />
                    Users ({users.length})
                  </CardTitle>
                </CardHeader>
                <CardContent className="p-0">
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead>Email</TableHead>
                        <TableHead>Username</TableHead>
                        <TableHead className="text-center">Role</TableHead>
                        <TableHead className="text-center">Checks</TableHead>
                        <TableHead className="text-right">Actions</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {users.map((u) => {
                        // Admins cannot delete themselves, and cannot remove their own admin role.
                        const isSelf = u.user_id === user?.id;
                        const isUserAdmin = u.role === "admin";
                        const busy = busyId === u.user_id;
                        return (
                          <TableRow key={u.user_id}>
                            <TableCell className="font-medium">
                              <span className="flex items-center gap-2">
                                {u.email}
                                {isSelf && <Badge variant="secondary" className="text-[10px]">You</Badge>}
                              </span>
                            </TableCell>
                            <TableCell className="text-muted-foreground">{u.username || "—"}</TableCell>
                            <TableCell className="text-center">
                              <Badge
                                className={isUserAdmin
                                  ? "border-0 bg-primary/15 text-primary"
                                  : "border-0 bg-muted text-muted-foreground"}
                              >
                                {u.role}
                              </Badge>
                            </TableCell>
                            <TableCell className="text-center font-display font-bold">{u.verification_count}</TableCell>
                            <TableCell>
                              <div className="flex items-center justify-end gap-2">
                                <Button
                                  variant="ghost"
                                  size="sm"
                                  disabled={busy || (isSelf && isUserAdmin)}
                                  onClick={() => handleSetRole(u, isUserAdmin ? "user" : "admin")}
                                  className="gap-1.5"
                                >
                                  {isUserAdmin ? <ShieldOff className="h-4 w-4" /> : <ShieldCheck className="h-4 w-4" />}
                                  {isUserAdmin ? "Revoke" : "Make Admin"}
                                </Button>
                                <Button
                                  variant="ghost"
                                  size="icon"
                                  disabled={busy || isSelf}
                                  onClick={() => setConfirm({ kind: "deleteUser", id: u.user_id, label: u.email })}
                                  className="h-8 w-8 text-verdict-fake hover:text-verdict-fake"
                                  title={isSelf ? "You cannot delete your own account" : "Delete user"}
                                >
                                  <Trash2 className="h-4 w-4" />
                                </Button>
                              </div>
                            </TableCell>
                          </TableRow>
                        );
                      })}
                    </TableBody>
                  </Table>
                </CardContent>
              </Card>
            </motion.div>

            {/* Recent activity */}
            <motion.div initial="hidden" animate="visible" variants={fadeUp} custom={8} className="mt-8">
              <Card className="border-border/50">
                <CardHeader className="pb-3">
                  <CardTitle className="flex items-center gap-2 text-lg">
                    <Newspaper className="h-5 w-5 text-primary" />
                    Recent Verifications
                  </CardTitle>
                </CardHeader>
                <CardContent>
                  {recent.length === 0 ? (
                    <div className="flex flex-col items-center py-12 text-center">
                      <Clock className="h-10 w-10 text-muted-foreground/40" />
                      <p className="mt-3 text-sm text-muted-foreground">No verifications yet.</p>
                    </div>
                  ) : (
                    <div className="space-y-3">
                      {recent.map((v) => {
                        const config = verdictConfig[v.verdict] || verdictConfig.suspicious;
                        const Icon = config.icon;
                        const busy = busyId === v.id;
                        return (
                          <div key={v.id} className="flex items-center gap-4 rounded-xl border border-border/50 p-4">
                            <div className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-lg ${config.bg}`}>
                              <Icon className={`h-5 w-5 ${config.color}`} />
                            </div>
                            <div className="min-w-0 flex-1">
                              <p className="truncate font-medium text-sm">{v.headline || "(No headline)"}</p>
                              <div className="mt-0.5 flex items-center gap-2 text-xs text-muted-foreground">
                                <span className="truncate">{v.email}</span>
                                <span>·</span>
                                <span className="whitespace-nowrap">{getTimeAgo(v.created_at)}</span>
                              </div>
                            </div>
                            <Badge variant="secondary" className="font-display font-bold">{v.credibility_score}%</Badge>
                            <Badge className={`${config.bg} ${config.color} border-0`}>{config.label}</Badge>
                            <Button
                              variant="ghost"
                              size="icon"
                              disabled={busy}
                              onClick={() => setConfirm({ kind: "deleteVerification", id: v.id, label: v.headline || "this record" })}
                              className="h-8 w-8 text-verdict-fake hover:text-verdict-fake"
                              title="Delete record"
                            >
                              <Trash2 className="h-4 w-4" />
                            </Button>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </CardContent>
              </Card>
            </motion.div>
          </>
        )}
      </main>

      <AlertDialog open={!!confirm} onOpenChange={(open) => !open && setConfirm(null)}>
        {/* One confirmation dialog is reused for user deletion and history deletion. */}
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {confirm?.kind === "deleteUser" ? "Delete this user?" : "Delete this record?"}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {confirm?.kind === "deleteUser"
                ? `This permanently removes ${confirm?.label}, their profile, and all of their verification history. This cannot be undone.`
                : `This permanently removes "${confirm?.label}". This cannot be undone.`}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={runConfirmed}
              className="bg-verdict-fake text-white hover:bg-verdict-fake/90"
            >
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
};

export default Admin;
