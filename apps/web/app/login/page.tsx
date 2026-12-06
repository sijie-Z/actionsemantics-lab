"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";

import { ApiError, login } from "@/lib/client";

export default function LoginPage() {
  const router = useRouter();
  const [token, setToken] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(token);
      router.push("/");
    } catch (err) {
      setError(
        err instanceof ApiError && err.message
          ? err.message
          : "Login failed. Check the bootstrap token and try again.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="login-shell">
      <div className="panel">
        <h1>Local sign in</h1>
        <p className="subtitle">
          This single-user workbench uses a local bootstrap token. It is
          exchanged for a short-lived HttpOnly session; the control API bearer
          never reaches the browser.
        </p>
        <form onSubmit={submit}>
          <label htmlFor="bootstrap">Bootstrap token</label>
          <input
            id="bootstrap"
            type="password"
            autoComplete="off"
            value={token}
            onChange={(event) => setToken(event.target.value)}
            required
          />
          <div className="row" style={{ marginTop: 16 }}>
            <button type="submit" disabled={busy || token.length === 0}>
              {busy ? "Signing in…" : "Sign in"}
            </button>
          </div>
          {error ? (
            <p className="error" role="alert">
              {error}
            </p>
          ) : null}
        </form>
      </div>
    </div>
  );
}
