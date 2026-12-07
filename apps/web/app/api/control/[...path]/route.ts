import { type NextRequest } from "next/server";

import { allowedQuery, isAllowed, normalizePath } from "@/lib/allowlist";
import { controlApiBase, controlApiToken } from "@/lib/config";
import {
  hostAllowed,
  jsonError,
  mutationGuard,
  sessionFromRequest,
} from "@/lib/http";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const MAX_BODY = 64 * 1024;

async function forward(
  request: NextRequest,
  segments: string[],
): Promise<Response> {
  let path: string;
  try {
    path = normalizePath(
      segments.map((segment) => decodeURIComponent(segment)),
    );
  } catch {
    return jsonError(400, "BAD_PATH", "invalid path");
  }
  if (!hostAllowed(request))
    return jsonError(400, "BAD_HOST", "host is not allowed");
  if (!isAllowed(request.method, path))
    return jsonError(404, "NOT_ALLOWED", "route is not allowlisted");
  const session = sessionFromRequest(request);
  if (!session) return jsonError(401, "UNAUTHORIZED", "valid session required");
  if (request.method !== "GET") {
    const guard = mutationGuard(request, session);
    if (guard) return guard;
  }

  let body: string | undefined;
  if (request.method !== "GET") {
    body = await request.text();
    if (Buffer.byteLength(body, "utf8") > MAX_BODY) {
      return jsonError(413, "BODY_TOO_LARGE", "request body is too large");
    }
  }

  let base: URL;
  let token: string;
  try {
    base = controlApiBase();
    token = controlApiToken();
  } catch {
    return jsonError(500, "MISCONFIGURED", "control API is not configured");
  }
  const target = new URL(`/api/v1${path}`, base);
  target.search = allowedQuery(new URL(request.url)).toString();

  const headers: Record<string, string> = {
    authorization: `Bearer ${token}`,
    accept: request.headers.get("accept") ?? "application/json",
  };
  if (body !== undefined) headers["content-type"] = "application/json";

  let upstream: Response;
  try {
    upstream = await fetch(target, {
      method: request.method,
      headers,
      body,
      redirect: "manual",
      cache: "no-store",
    });
  } catch {
    return jsonError(502, "UPSTREAM_UNAVAILABLE", "control API request failed");
  }

  if (upstream.status === 401) {
    return jsonError(
      502,
      "UPSTREAM_UNAUTHORIZED",
      "control API rejected the configured server token",
    );
  }

  const responseHeaders = new Headers();
  const contentType = upstream.headers.get("content-type");
  if (contentType) responseHeaders.set("content-type", contentType);
  responseHeaders.set("cache-control", "no-store");
  // Forward the control API's response security headers. Next.js also adds
  // its global page headers to this path, so the effective response carries
  // both the upstream report policy and the app-wide anti-framing policy.
  for (const name of [
    "content-disposition",
    "content-security-policy",
    "x-frame-options",
    "x-content-type-options",
    "referrer-policy",
  ]) {
    const value = upstream.headers.get(name);
    if (value) responseHeaders.set(name, value);
  }
  return new Response(upstream.body, {
    status: upstream.status,
    headers: responseHeaders,
  });
}

type Context = { params: Promise<{ path: string[] }> };

export async function GET(
  request: NextRequest,
  context: Context,
): Promise<Response> {
  const { path } = await context.params;
  return forward(request, path);
}

export async function POST(
  request: NextRequest,
  context: Context,
): Promise<Response> {
  const { path } = await context.params;
  return forward(request, path);
}
