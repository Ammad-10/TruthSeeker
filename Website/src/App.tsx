import { Toaster } from "@/components/ui/toaster";
import { Toaster as Sonner } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Routes, Route } from "react-router-dom";
import { ThemeProvider } from "@/components/ThemeProvider";
import { AuthProvider } from "@/components/AuthProvider";
import ProtectedRoute from "@/components/ProtectedRoute";
import AdminRoute from "@/components/AdminRoute";
import Index from "./pages/Index";
import Dashboard from "./pages/Dashboard";
import Auth from "./pages/Auth";
import Verify from "./pages/Verify";
import Results from "./pages/Results";
import History from "./pages/History";
import About from "./pages/About";
import Trends from "./pages/Trends";
import Admin from "./pages/Admin";
import NotFound from "./pages/NotFound";

// React Query keeps API/cache state in one shared client for the whole app.
const queryClient = new QueryClient();

const App = () => (
  <QueryClientProvider client={queryClient}>
    {/* Global providers wrap every route so pages can share theme, auth, toasts, and tooltips. */}
    <ThemeProvider>
      <TooltipProvider>
        <Toaster />
        <Sonner />
        <BrowserRouter>
          <AuthProvider>
            <Routes>
              {/* Public routes can be opened without logging in. */}
              <Route path="/" element={<Index />} />
              <Route path="/dashboard" element={<Dashboard />} />
              <Route path="/auth" element={<Auth />} />
              {/* Protected routes require a logged-in Supabase user. */}
              <Route path="/verify" element={<ProtectedRoute><Verify /></ProtectedRoute>} />
              <Route path="/results" element={<ProtectedRoute><Results /></ProtectedRoute>} />
              <Route path="/history" element={<ProtectedRoute><History /></ProtectedRoute>} />
              <Route path="/about" element={<About />} />
              <Route path="/trends" element={<ProtectedRoute><Trends /></ProtectedRoute>} />
              {/* AdminRoute checks both login status and the user's profile role. */}
              <Route path="/admin" element={<AdminRoute><Admin /></AdminRoute>} />
              {/* Anything unknown falls through to the 404 page. */}
              <Route path="*" element={<NotFound />} />
            </Routes>
          </AuthProvider>
        </BrowserRouter>
      </TooltipProvider>
    </ThemeProvider>
  </QueryClientProvider>
);

export default App;
