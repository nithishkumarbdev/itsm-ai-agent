import { NavLink, Route, Routes } from "react-router-dom";
import { EvaluationPage } from "./pages/EvaluationPage";
import { KnowledgePage } from "./pages/KnowledgePage";
import { OverviewPage } from "./pages/OverviewPage";
import { TicketDetailPage } from "./pages/TicketDetailPage";
import { TicketsPage } from "./pages/TicketsPage";

export function App() {
  return (
    <div className="layout">
      <header className="topbar">
        <strong>ITSM AI Agent</strong>
        <span className="muted">IT Operations - internal development interface (no authentication yet)</span>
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
