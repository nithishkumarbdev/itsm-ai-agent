import { NavLink, Route, Routes } from "react-router-dom";
import { AuthProvider, useAuth } from "./auth";
import { EvaluationPage } from "./pages/EvaluationPage";
import { KnowledgePage } from "./pages/KnowledgePage";
import { LoginPage } from "./pages/LoginPage";
import { OverviewPage } from "./pages/OverviewPage";
import { TicketDetailPage } from "./pages/TicketDetailPage";
import { TicketsPage } from "./pages/TicketsPage";

export function App() {
  return (
    <AuthProvider>
      <AuthGate />
    </AuthProvider>
  );
}

/** Nothing but the login screen is shown until the backend confirms a session: no page requests data before that. */
function AuthGate() {
  const { state, logout } = useAuth();
  if (state.status === "loading") return <p role="status" className="loading">Checking your session...</p>;
  if (state.status === "anonymous") return <LoginPage notice={state.notice} />;
  return (
    <div className="layout">
      <header className="topbar">
        <strong>ITSM AI Agent</strong>
        <span className="muted">IT Operations</span>
        <span className="spacer" />
        <span className="muted" data-testid="who">{state.user.username} ({state.user.role})</span>
        <button onClick={() => void logout()}>Sign out</button>
      </header>
      <nav aria-label="Main">
        <NavLink to="/" end>Overview</NavLink>
        <NavLink to="/tickets">Tickets</NavLink>
        <NavLink to="/knowledge">Knowledge Base</NavLink>
        <NavLink to="/evaluation">Evaluation</NavLink>
      </nav>
      <main>
        <Routes>
          <Route path="/" element={<OverviewPage />} />
          <Route path="/tickets" element={<TicketsPage />} />
          <Route path="/tickets/:ticketId" element={<TicketDetailPage />} />
          <Route path="/knowledge" element={<KnowledgePage />} />
          <Route path="/evaluation" element={<EvaluationPage />} />
          <Route path="*" element={<p className="empty">Page not found.</p>} />
        </Routes>
      </main>
    </div>
  );
}
