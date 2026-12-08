export function routeTitle(pathname: string): string {
  if (pathname === "" || pathname === "/") return "Workspace";
  const segments = pathname.split("/").filter(Boolean);
  switch (segments[0]) {
    case "runs":
      return segments.length > 1 ? "Run detail" : "Runs";
    case "matrix":
      return "Matrix";
    case "faults":
      return "Faults";
    case "demo":
      return "Replay demo";
    case "login":
      return "Sign in";
    default:
      // Every defined page is mapped above; anything else is the 404 fallback.
      return "Not found";
  }
}

export function documentTitle(pathname: string): string {
  return `${routeTitle(pathname)} · ActionSemantics Lab`;
}
