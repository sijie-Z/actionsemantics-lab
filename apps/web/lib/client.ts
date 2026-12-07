"use client";

let csrfToken: string | null = null;

export class ApiError extends Error {
  status: number;
  code: string;

  constructor(status: number, code: string, message?: string) {
    super(message ?? code);
    this.status = status;
    this.code = code;
  }
}

function redirectToLogin(): void {
  if (typeof window !== "undefined") window.location.href = "/login";
}

export async function ensureCsrf(): Promise<string> {
  if (csrfToken) return csrfToken;
  const response = await fetch("/api/auth/csrf", {
    credentials: "same-origin",
    cache: "no-store",
  });
  if (response.status === 401) {
    redirectToLogin();
    throw new ApiError(401, "UNAUTHORIZED");
  }
  if (!response.ok) throw new ApiError(response.status, "CSRF_FAILED");
  const body = (await response.json()) as { csrf: string };
  csrfToken = body.csrf;
  return csrfToken;
}

function loginCsrfToken(): string {
  const existing = document.cookie
    .split("; ")
    .find((item) => item.startsWith("asl_login_csrf="));
  if (existing) {
    return decodeURIComponent(existing.slice("asl_login_csrf=".length));
  }
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  const value = Array.from(bytes, (byte) =>
    byte.toString(16).padStart(2, "0"),
  ).join("");
  document.cookie = `asl_login_csrf=${value}; Path=/; SameSite=Strict`;
  return value;
}

export async function login(bootstrapToken: string): Promise<void> {
  // Double-submit CSRF for the login ceremony: the value is generated in the
  // browser, stored in a SameSite=Strict cookie and echoed in a header that a
  // cross-site form or fetch cannot set.
  const csrf = loginCsrfToken();
  const response = await fetch("/api/auth/login", {
    method: "POST",
    credentials: "same-origin",
    headers: {
      "content-type": "application/json",
      "x-asl-csrf": csrf,
    },
    body: JSON.stringify({ bootstrap_token: bootstrapToken }),
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as {
      code?: string;
      message?: string;
    };
    throw new ApiError(
      response.status,
      body.code ?? "LOGIN_FAILED",
      body.message,
    );
  }
  const body = (await response.json()) as { csrf: string };
  csrfToken = body.csrf;
}

export async function logout(): Promise<void> {
  const csrf = await ensureCsrf();
  const response = await fetch("/api/auth/logout", {
    method: "POST",
    credentials: "same-origin",
    headers: { "x-asl-csrf": csrf },
  });
  if (!response.ok && response.status !== 401) {
    const body = (await response.json().catch(() => ({}))) as {
      code?: string;
      message?: string;
    };
    throw new ApiError(
      response.status,
      body.code ?? "LOGOUT_FAILED",
      body.message,
    );
  }
  csrfToken = null;
}

export async function apiFetch(
  path: string,
  init: RequestInit = {},
): Promise<Response> {
  const method = (init.method ?? "GET").toUpperCase();
  const headers = new Headers(init.headers);
  if (method !== "GET") headers.set("x-asl-csrf", await ensureCsrf());
  if (init.body) headers.set("content-type", "application/json");
  const response = await fetch(`/api/control${path}`, {
    ...init,
    method,
    headers,
    credentials: "same-origin",
    cache: "no-store",
  });
  if (response.status === 401) {
    redirectToLogin();
    throw new ApiError(401, "UNAUTHORIZED");
  }
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as {
      code?: string;
      message?: string;
      detail?: string;
    };
    throw new ApiError(
      response.status,
      body.code ?? `HTTP_${response.status}`,
      body.message ?? body.detail,
    );
  }
  return response;
}

export async function apiJson<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const response = await apiFetch(path, init);
  return (await response.json()) as T;
}

export function csrfPresent(): boolean {
  return csrfToken !== null;
}
