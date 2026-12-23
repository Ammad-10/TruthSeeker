/**
 * Navbar Component – Truth Seeker
 * 
 * Persistent navigation bar used across authenticated pages.
 * Shows logo, nav links, and user actions (logout).
 */

import { useState } from "react";
import { Link, useNavigate, useLocation } from "react-router-dom";
import { supabase } from "@/integrations/supabase/client";
import { useAuth } from "@/components/AuthProvider";
import { LogOut, Menu, X, Sun, Moon } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { useTheme } from "@/components/ThemeProvider";
import Logo from "@/components/Logo";

const Navbar = () => {
  const [menuOpen, setMenuOpen] = useState(false);
  const navigate = useNavigate();
  const location = useLocation();
  const { theme, toggleTheme } = useTheme();
  const { user, isAdmin } = useAuth();

  const handleLogout = async () => {
    // Supabase clears the saved session; then we send the user to the landing page.
    await supabase.auth.signOut();
    navigate("/");
  };

  // Admin is only shown after AuthProvider confirms the user's role.
  const links = [
    { to: "/verify", label: "Verify" },
    { to: "/trends", label: "Live Trends" },
    { to: "/history", label: "History" },
    { to: "/about", label: "About" },
    ...(isAdmin ? [{ to: "/admin", label: "Admin" }] : []),
  ];

  return (
    <nav className="sticky top-0 z-50 border-b border-border/50 bg-background/80 backdrop-blur-xl">
      <div className="container mx-auto flex h-16 items-center justify-between px-4">
        <Link to="/dashboard">
          <Logo size="md" />
        </Link>

        {/* Desktop navigation. The active page gets a muted background. */}
        <div className="hidden items-center gap-1 md:flex">
          {links.map((l) => (
            <Link key={l.to} to={l.to}>
              <Button
                variant="ghost"
                size="sm"
                className={cn(
                  "transition-all",
                  location.pathname === l.to && "bg-muted font-medium"
                )}
              >
                {l.label}
              </Button>
            </Link>
          ))}
          <Button variant="ghost" size="icon" onClick={toggleTheme} className="h-8 w-8">
            {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
          </Button>
          {user ? (
            <Button variant="ghost" size="sm" onClick={handleLogout} className="ml-1 gap-2 text-muted-foreground hover:text-foreground">
              <LogOut className="h-4 w-4" /> Logout
            </Button>
          ) : (
            <Link to="/auth">
              <Button size="sm" className="ml-1">Sign In</Button>
            </Link>
          )}
        </div>

        {/* Mobile toggle opens a stacked version of the same navigation links. */}
        <button className="md:hidden" onClick={() => setMenuOpen(!menuOpen)}>
          {menuOpen ? <X className="h-6 w-6" /> : <Menu className="h-6 w-6" />}
        </button>
      </div>

      {/* Mobile menu closes after link clicks so the next page is not covered. */}
      {menuOpen && (
        <div className="border-t border-border bg-background px-4 py-4 md:hidden">
          {links.map((l) => (
            <Link key={l.to} to={l.to} onClick={() => setMenuOpen(false)}>
              <Button variant="ghost" className="w-full justify-start">{l.label}</Button>
            </Link>
          ))}
          {user ? (
            <Button variant="ghost" className="w-full justify-start gap-2" onClick={handleLogout}>
              <LogOut className="h-4 w-4" /> Logout
            </Button>
          ) : (
            <Link to="/auth" onClick={() => setMenuOpen(false)}>
              <Button className="mt-2 w-full">Sign In</Button>
            </Link>
          )}
        </div>
      )}
    </nav>
  );
};

export default Navbar;
