import { NextResponse, type NextRequest } from "next/server";

import {
  hostAllowed,
  jsonError,
  mutationGuard,
  sessionFromRequest,
} from "@/lib/http";
import { sessionCookieName, sessionCookieOptions } from "@/lib/session";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function POST(request: NextRequest): Promise<Response> {
  if (!hostAllowed(request))
    return jsonError(400, "BAD_HOST", "host is not allowed");
  const session = sessionFromRequest(request);
  if (!session) return jsonError(401, "UNAUTHORIZED", "valid session required");
  const guard = mutationGuard(request, session);
  if (guard) return guard;

  const response = new NextResponse(null, {
    status: 204,
    headers: { "cache-control": "no-store" },
  });
  response.cookies.set(sessionCookieName(), "", {
    ...sessionCookieOptions(),
    maxAge: 0,
  });
  return response;
}
