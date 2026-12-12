const UUID_SOURCE =
  "[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}";
const UUID = new RegExp(`^${UUID_SOURCE}$`, "i");

type Rule = {
  method: "GET" | "POST";
  pattern: RegExp;
};

const RULES: Rule[] = [
  { method: "GET", pattern: /^\/projects$/ },
  { method: "POST", pattern: /^\/projects$/ },
  { method: "GET", pattern: /^\/targets$/ },
  { method: "POST", pattern: /^\/targets$/ },
  {
    method: "POST",
    pattern: new RegExp(`^/targets/${UUID_SOURCE}/probe$`, "i"),
  },
  { method: "POST", pattern: /^\/contracts$/ },
  { method: "GET", pattern: new RegExp(`^/contracts/${UUID_SOURCE}$`, "i") },
  { method: "POST", pattern: /^\/scenarios$/ },
  { method: "GET", pattern: new RegExp(`^/scenarios/${UUID_SOURCE}$`, "i") },
  { method: "GET", pattern: /^\/matrix$/ },
  { method: "POST", pattern: /^\/fault-plans\/dry-run$/ },
  { method: "GET", pattern: /^\/fault-plans\/support$/ },
  { method: "GET", pattern: /^\/runs$/ },
  { method: "POST", pattern: /^\/runs$/ },
  { method: "GET", pattern: new RegExp(`^/runs/${UUID_SOURCE}$`, "i") },
  { method: "POST", pattern: new RegExp(`^/runs/${UUID_SOURCE}/cancel$`, "i") },
  {
    method: "POST",
    pattern: new RegExp(`^/runs/${UUID_SOURCE}/capabilities/revoke$`, "i"),
  },
  { method: "GET", pattern: new RegExp(`^/runs/${UUID_SOURCE}/events$`, "i") },
  {
    method: "GET",
    pattern: new RegExp(`^/runs/${UUID_SOURCE}/timeline$`, "i"),
  },
  { method: "GET", pattern: new RegExp(`^/runs/${UUID_SOURCE}/report$`, "i") },
  {
    method: "GET",
    pattern: new RegExp(`^/runs/${UUID_SOURCE}/verdicts$`, "i"),
  },
  { method: "POST", pattern: new RegExp(`^/runs/${UUID_SOURCE}/replay$`, "i") },
];

const QUERY_KEYS = new Set([
  "project_id",
  "state",
  "after_sequence",
  "limit",
  "format",
]);

export function normalizePath(segments: string[]): string {
  if (
    segments.some(
      (segment) => segment === ".." || segment === "." || segment.includes("/"),
    )
  ) {
    throw new Error("invalid path segment");
  }
  return `/${segments.join("/")}`;
}

export function isAllowed(method: string, path: string): boolean {
  return RULES.some(
    (rule) => rule.method === method && rule.pattern.test(path),
  );
}

export function allowedQuery(url: URL): URLSearchParams {
  const query = new URLSearchParams();
  for (const [key, value] of url.searchParams) {
    if (QUERY_KEYS.has(key)) query.append(key, value);
  }
  return query;
}

export function isUuid(value: string): boolean {
  return UUID.test(value);
}
