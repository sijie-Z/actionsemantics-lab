export function controlApiBase(): URL {
  const raw = process.env.CONTROL_API_BASE_URL;
  if (!raw) throw new Error("CONTROL_API_BASE_URL is required");
  const url = new URL(raw);
  if (url.pathname !== "/" && url.pathname !== "") {
    throw new Error("CONTROL_API_BASE_URL must be an origin, not an endpoint");
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") {
    throw new Error("CONTROL_API_BASE_URL must be http(s)");
  }
  return url;
}

export function controlApiToken(): string {
  const token = process.env.ASL_CONTROL_API_TOKEN;
  if (!token) throw new Error("ASL_CONTROL_API_TOKEN is required");
  return token;
}

export function bootstrapToken(): string {
  const token = process.env.ASL_UI_BOOTSTRAP_TOKEN;
  if (!token) throw new Error("ASL_UI_BOOTSTRAP_TOKEN is required");
  return token;
}

function splitEnv(name: string, fallback: string): string[] {
  return (process.env[name] ?? fallback)
    .split(",")
    .map((value) => value.trim())
    .filter(Boolean);
}

export function allowedOrigins(): string[] {
  return splitEnv(
    "ASL_ALLOWED_ORIGINS",
    "http://localhost:3000,http://127.0.0.1:3000",
  );
}

export function allowedHosts(): string[] {
  return splitEnv("ASL_ALLOWED_HOSTS", "localhost,127.0.0.1");
}
