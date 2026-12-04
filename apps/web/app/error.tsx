"use client";

export default function ErrorPage({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <div className="panel" role="alert">
      <h1>Something went wrong</h1>
      <p className="subtitle">
        The page could not finish loading. Evidence already written by a run is
        not discarded; refresh or retry the view.
      </p>
      <p className="muted mono">{error.digest ?? "client error"}</p>
      <button type="button" onClick={reset}>
        Retry
      </button>
    </div>
  );
}
