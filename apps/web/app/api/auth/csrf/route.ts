import { type NextRequest } from "next/server";

import { hostAllowed, jsonError, sessionFromRequest } from "@/lib/http";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function GET(request: NextRequest): Promise<Response> {
  if (!hostAllowed(request))
    return jsonError(400, "BAD_HOST", "host is not allowed");
  const session = sessionFromRequest(request);
  if (!session) return jsonError(401, "UNAUTHORIZED", "valid session required");
  return new Response(JSON.stringify({ csrf: session.csrf }), {
    status: 200,
    headers: {
      "content-type": "application/json",
      "cache-control": "no-store",
    },
  });
}
