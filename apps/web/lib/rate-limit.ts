type Entry = { count: number; resetAt: number };

const buckets = new Map<string, Entry>();

const MAX_BUCKETS = 1_000;

function prune(now: number): void {
  for (const [key, entry] of buckets) {
    if (entry.resetAt <= now) buckets.delete(key);
  }
  while (buckets.size > MAX_BUCKETS) {
    const oldest = buckets.keys().next().value;
    if (oldest === undefined) break;
    buckets.delete(oldest);
  }
}

export function checkRateLimit(
  key: string,
  limit = 5,
  windowMs = 60_000,
): boolean {
  const now = Date.now();
  if (buckets.size > MAX_BUCKETS) prune(now);
  const entry = buckets.get(key);
  if (!entry || entry.resetAt <= now) {
    buckets.set(key, { count: 1, resetAt: now + windowMs });
    return true;
  }
  if (entry.count >= limit) return false;
  entry.count += 1;
  return true;
}

export function rateLimitRetryAfterSeconds(key: string): number {
  const entry = buckets.get(key);
  if (!entry) return 1;
  return Math.max(1, Math.ceil((entry.resetAt - Date.now()) / 1000));
}

export function clearRateLimit(key: string): void {
  buckets.delete(key);
}

export function resetRateLimits(): void {
  buckets.clear();
}
