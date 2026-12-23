import { Navigate } from "react-router-dom";
import { useAuth } from "@/components/AuthProvider";

/**
 * Guards admin-only pages. Requires an authenticated user whose profile
 * role is 'admin'; everyone else is redirected away.
 */
const AdminRoute = ({ children }: { children: React.ReactNode }) => {
  const { user, loading, role, isAdmin } = useAuth();

  // `role === null` while signed in means the role lookup hasn't resolved yet
  // (e.g. just after an auth-state change) — wait rather than wrongly redirect.
  if (loading || (user && role === null)) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background">
        <div className="h-8 w-8 animate-spin rounded-full border-2 border-primary border-t-transparent" />
      </div>
    );
  }

  if (!user) {
    return <Navigate to="/auth" replace />;
  }

  // Non-admin users are sent back to the normal verification workflow.
  if (!isAdmin) {
    return <Navigate to="/verify" replace />;
  }

  return <>{children}</>;
};

export default AdminRoute;
