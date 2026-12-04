import { createHmac, randomBytes, timingSafeEqual } from "node:crypto";

export type SessionPayload = {
  sid: string;
  csrf: string;
  exp: number;
};

const SESSION_TTL_SECONDS = 8 * 60 * 60;

export function sessionSecret(): string {
  const secret = process.env.ASL_SESSION_SECRET;
  if (!secret || secret.length < 32) {
    throw new Error("ASL_SESSION_SECRET must be at least 32 characters");
  }
  return secret;
}

function sign(payload: SessionPayload): string {
  const body = Buffer.from(JSON.stringify(payload), "utf8").toString(
    "base64url",
  );
  const mac = createHmac("sha256", sessionSecret())
    .update(body)
    .digest("base64url");
  return `${body}.${mac}`;
}

export function createSession(): SessionPayload {
  return {
    sid: randomBytes(24).toString("base64url"),
    csrf: randomBytes(32).toString("base64url"),
    exp: Math.floor(Date.now() / 1000) + SESSION_TTL_SECONDS,
  };
}

export function issueSession(): { payload: SessionPayload; token: string } {
  const payload = createSession();
  return { payload, token: sign(payload) };
}

export function verifySession(
  token: string | undefined,
): SessionPayload | null {
  if (!token) return null;
  const parts = token.split(".");
  if (parts.length !== 2) return null;
  const [body, mac] = parts;
  if (!body || !mac) return null;
  if (!/^[A-Za-z0-9_-]+$/.test(body) || !/^[A-Za-z0-9_-]+$/.test(mac)) {
    return null;
  }
  try {
    const expected = createHmac("sha256", sessionSecret())
      .update(body)
      .digest();
    const supplied = Buffer.from(mac, "base64url");
    if (
      expected.length !== supplied.length ||
      !timingSafeEqual(expected, supplied)
    ) {
      return null;
    }
    const payload = JSON.parse(
      Buffer.from(body, "base64url").toString("utf8"),
    ) as SessionPayload;
    if (
      typeof payload.sid !== "string" ||
      payload.sid.length < 16 ||
      typeof payload.csrf !== "string" ||
      payload.csrf.length < 32 ||
      !Number.isInteger(payload.exp) ||
      payload.exp <= Math.floor(Date.now() / 1000)
    ) {
      return null;
    }
    return payload;
  } catch {
    return null;
  }
}

export function sessionCookieName(): string {
  return process.env.ASL_HTTPS === "1" ? "__Host-asl_session" : "asl_session";
}

export function sessionCookieOptions(): {
  httpOnly: true;
  sameSite: "strict";
  path: "/";
  secure: boolean;
  maxAge: number;
} {
  return {
    httpOnly: true,
    sameSite: "strict",
    path: "/",
    secure: process.env.ASL_HTTPS === "1",
    maxAge: SESSION_TTL_SECONDS,
  };
}

export function constantTimeEquals(left: string, right: string): boolean {
  const a = Buffer.from(left, "utf8");
  const b = Buffer.from(right, "utf8");
  if (a.length !== b.length) return false;
  return timingSafeEqual(a, b);
}
