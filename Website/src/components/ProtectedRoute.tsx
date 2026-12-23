import { Navigate } from "react-router-dom";
import { useAuth } from "@/components/AuthProvider";

/**
 * Protects pages that should only be visible after login.
 * It waits for auth to finish loading before deciding where to send the user.
 */
const ProtectedRoute = ({ children }: { children: React.ReactNode }) => {
  const { user, loading } = useAuth();

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background">
        <div className="h-8 w-8 animate-spin rounded-full border-2 border-primary border-t-transparent" />
      </div>
    );
  }

  // No logged-in user means the visitor must authenticate first.
  if (!user) {
    return <Navigate to="/auth" replace />;
  }

  // Logged-in users can see the protected page.
  return <>{children}</>;
};

export default ProtectedRoute;
