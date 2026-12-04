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

export async function login(bootstrapToken: string): Promise<void> {
  const response = await fetch("/api/auth/login", {
    method: "POST",
    credentials: "same-origin",
    headers: { "content-type": "application/json" },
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
