"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";

import { ApiError, logout } from "@/lib/client";

export function LogoutButton() {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function signOut() {
    setBusy(true);
    setError(null);
    try {
      await logout();
      router.push("/login");
      router.refresh();
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.push("/login");
        return;
      }
      setError("Sign out failed. Refresh and try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <span className="logout-control">
      <button
        type="button"
        className="secondary"
        onClick={() => void signOut()}
        disabled={busy}
      >
        {busy ? "Signing out…" : "Sign out"}
      </button>
      {error ? (
        <span className="error" role="alert">
          {error}
        </span>
      ) : null}
    </span>
  );
}
