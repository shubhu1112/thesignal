import { Suspense, lazy } from "react";
import { Routes, Route, Navigate } from "react-router-dom";
import { useAuth } from "./api/auth-context.jsx";
import Masthead from "./components/Masthead.jsx";
import Login from "./pages/Login.jsx";

// Code-split every authenticated page so the initial bundle stays small: the
// login screen (and its deps) is all a logged-out visitor downloads, and each
// page's JS is fetched on first navigation instead of up front. This is the
// main App-level performance win.
const Dashboard = lazy(() => import("./pages/Dashboard.jsx"));
const Analytics = lazy(() => import("./pages/Analytics.jsx"));
const Pricing   = lazy(() => import("./pages/Pricing.jsx"));
const About     = lazy(() => import("./pages/About.jsx"));
const ApiKeys   = lazy(() => import("./pages/ApiKeys.jsx"));
const Watchlist = lazy(() => import("./pages/Watchlist.jsx"));
const Settings  = lazy(() => import("./pages/Settings.jsx"));
const Admin     = lazy(() => import("./pages/Admin.jsx"));

function FullScreenLoader() {
  return (
    <div style={{ display: "grid", placeItems: "center", height: "100vh", gap: "1rem" }}>
      <span className="spinner" style={{ width: 28, height: 28 }} />
      <span className="mono" style={{ fontSize: "0.7rem", letterSpacing: "0.2em", textTransform: "uppercase", color: "var(--ink-faint)" }}>
        Loading
      </span>
    </div>
  );
}

function Protected({ children }) {
  const { user, loading } = useAuth();
  if (loading) return <FullScreenLoader />;
  return user ? children : <Navigate to="/login" replace />;
}

// Authenticated pages share the same chrome (Masthead) and Suspense fallback, so
// declare them once as data and map over them instead of repeating <Protected>
// + <Suspense> for every route.
const PROTECTED_ROUTES = [
  { path: "/",          element: <Dashboard /> },
  { path: "/analytics", element: <Analytics /> },
  { path: "/watchlist", element: <Watchlist /> },
  { path: "/settings",  element: <Settings /> },
  { path: "/admin",     element: <Admin /> },
  { path: "/pricing",   element: <Pricing /> },
  { path: "/api-keys",  element: <ApiKeys /> },
  { path: "/about",     element: <About /> },
];

export default function App() {
  const { user, loading } = useAuth();
  return (
    <>
      {user && <Masthead />}
      <Suspense fallback={<FullScreenLoader />}>
        <Routes>
          <Route
            path="/login"
            element={user && !loading ? <Navigate to="/" replace /> : <Login />}
          />
          {/* legacy alias kept so old bookmarks still resolve */}
          <Route path="/analytics/fresh" element={<Navigate to="/analytics" replace />} />
          {PROTECTED_ROUTES.map(({ path, element }) => (
            <Route key={path} path={path} element={<Protected>{element}</Protected>} />
          ))}
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Suspense>
    </>
  );
}
