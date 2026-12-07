import { NextResponse, type NextRequest } from "next/server";

import { bootstrapToken } from "@/lib/config";
import {
  clientKey,
  hostAllowed,
  jsonError,
  originAllowed,
  readJsonBody,
  sameOriginFetch,
} from "@/lib/http";
import {
  checkRateLimit,
  clearRateLimit,
  rateLimitRetryAfterSeconds,
} from "@/lib/rate-limit";
import {
  constantTimeEquals,
  issueSession,
  sessionCookieName,
  sessionCookieOptions,
} from "@/lib/session";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function POST(request: NextRequest): Promise<Response> {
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
  const csrf = request.headers.get("x-asl-csrf") ?? "";
  const csrfCookie = request.cookies.get("asl_login_csrf")?.value ?? "";
  if (!csrf || !csrfCookie || !constantTimeEquals(csrf, csrfCookie)) {
    return jsonError(403, "BAD_CSRF", "missing or invalid CSRF token");
  }
  const loginKey = `login:${clientKey(request)}`;
  if (!checkRateLimit(loginKey)) {
    const response = jsonError(429, "RATE_LIMITED", "too many login attempts");
    response.headers.set(
      "Retry-After",
      String(rateLimitRetryAfterSeconds(loginKey)),
    );
    return response;
  }

  let body: unknown;
  try {
    body = await readJsonBody(request, 8 * 1024);
  } catch {
    return jsonError(400, "BAD_BODY", "invalid request body");
  }
  const submitted =
    typeof body === "object" && body !== null && "bootstrap_token" in body
      ? (body as { bootstrap_token?: unknown }).bootstrap_token
      : undefined;
  if (typeof submitted !== "string" || submitted.length === 0) {
    return jsonError(401, "UNAUTHORIZED", "invalid bootstrap token");
  }

  let expected: string;
  try {
    expected = bootstrapToken();
  } catch {
    return jsonError(
      500,
      "MISCONFIGURED",
      "UI bootstrap token is not configured",
    );
  }
  if (!constantTimeEquals(submitted, expected)) {
    return jsonError(401, "UNAUTHORIZED", "invalid bootstrap token");
  }

  clearRateLimit(loginKey);
  const { payload, token } = issueSession();
  const response = NextResponse.json(
    { csrf: payload.csrf },
    { headers: { "cache-control": "no-store" } },
  );
  response.cookies.set(sessionCookieName(), token, sessionCookieOptions());
  response.cookies.set("asl_login_csrf", "", {
    httpOnly: false,
    sameSite: "strict",
    path: "/",
    maxAge: 0,
  });
  return response;
}
