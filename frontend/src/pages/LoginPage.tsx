import { useState, type FormEvent } from "react";
import { useAuth } from "../auth";
import { messageFor } from "../api/errors";

export function LoginPage({ notice }: { notice: string | null }) {
  const { login } = useAuth();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(username, password);
    } catch (e) {
      setPassword(""); // never keep a rejected password on screen
      setError(messageFor(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="login">
      <form className="card" onSubmit={submit} aria-labelledby="login-title">
        <h1 id="login-title">Sign in</h1>
        <p className="note">ITSM AI Agent - IT Operations</p>
        {notice && <p role="status" className="note">{notice}</p>}
        <div className="filters">
          <label>
            Username
            <input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" autoFocus required />
          </label>
          <label>
            Password
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required />
          </label>
        </div>
        {error && <p role="alert" className="error">{error}</p>}
        <div className="actions">
          <button type="submit" disabled={busy || !username || !password}>{busy ? "Signing in..." : "Sign in"}</button>
        </div>
      </form>
    </main>
  );
}
