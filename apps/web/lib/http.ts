import type { NextRequest } from "next/server";

import { allowedHosts, allowedOrigins } from "./config";
import {
  constantTimeEquals,
  sessionCookieName,
  verifySession,
  type SessionPayload,
} from "./session";

export function jsonError(
  status: number,
  code: string,
  message: string,
): Response {
  return new Response(JSON.stringify({ code, message }), {
    status,
    headers: {
      "content-type": "application/json",
      "cache-control": "no-store",
    },
  });
}

export function requestHostname(request: NextRequest): string | null {
  const host = request.headers.get("host");
  if (!host) return null;
  if (host.startsWith("[")) {
    const end = host.indexOf("]");
    return end === -1 ? null : host.slice(1, end).toLowerCase();
  }
  return host.split(":")[0].toLowerCase();
}

export function hostAllowed(request: NextRequest): boolean {
  const host = requestHostname(request);
  return (
    host !== null &&
    allowedHosts()
      .map((item) => item.toLowerCase())
      .includes(host)
  );
}

export function originAllowed(request: NextRequest): boolean {
  const origin = request.headers.get("origin");
  if (!origin || origin === "null") return false;
  return allowedOrigins().includes(origin);
}

export function sameOriginFetch(request: NextRequest): boolean {
  return request.headers.get("sec-fetch-site") === "same-origin";
}

export function sessionFromRequest(
  request: NextRequest,
): SessionPayload | null {
  return verifySession(request.cookies.get(sessionCookieName())?.value);
}

export function mutationGuard(
  request: NextRequest,
  session: SessionPayload,
): Response | null {
  if (!hostAllowed(request))
    return jsonError(400, "BAD_HOST", "host is not allowed");
  if (!originAllowed(request))
    return jsonError(403, "BAD_ORIGIN", "origin is not allowed");
  if (!sameOriginFetch(request)) {
    return jsonError(
      403,
      "BAD_FETCH_METADATA",
      "same-origin Fetch Metadata required",
    );
  }
  const csrf = request.headers.get("x-asl-csrf");
  if (!csrf || !constantTimeEquals(csrf, session.csrf)) {
    return jsonError(403, "BAD_CSRF", "missing or invalid CSRF token");
  }
  return null;
}

export async function readJsonBody(
  request: NextRequest,
  limit = 64 * 1024,
): Promise<unknown> {
  const text = await request.text();
  if (Buffer.byteLength(text, "utf8") > limit) {
    throw new Error("request body too large");
  }
  return text ? JSON.parse(text) : {};
}

export function clientKey(request: NextRequest): string {
  // Do not trust a client-supplied X-Forwarded-For unless a trusted reverse
  // proxy is explicitly configured. The local product is loopback-only, so a
  // single local bucket is safer than a spoofable header.
  if (process.env.ASL_TRUST_PROXY !== "1") return "local";
  const forwarded = request.headers.get("x-forwarded-for");
  if (!forwarded) return "local";
  const hops = forwarded
    .split(",")
    .map((value) => value.trim())
    .filter(Boolean);
  return hops.at(-1) ?? "local";
}
