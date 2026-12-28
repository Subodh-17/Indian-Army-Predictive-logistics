export interface CacheEntry {
  data: unknown
  storedAt: number
}

/** Bounded in-memory GET response cache guarded by an auth-generation counter.
 *  Bumping the generation on logout, 401 expiry, or sign-in prevents in-flight GETs
 *  started under a previous auth state from repopulating cached data. */
export class SessionResponseCache {
  private readonly entries = new Map<string, CacheEntry>()
  private generation = 0

  constructor(private readonly maxEntries = 40) {}

  currentGeneration(): number {
    return this.generation
  }

  get<T = unknown>(path: string): { data: T; storedAt: number } | undefined {
    return this.entries.get(path) as { data: T; storedAt: number } | undefined
  }

  set(path: string, data: unknown, storedAt: number, expectedGeneration: number): boolean {
    if (expectedGeneration !== this.generation) return false
    this.entries.delete(path)
    this.entries.set(path, { data, storedAt })
    while (this.entries.size > this.maxEntries) {
      const oldest = this.entries.keys().next().value
      if (oldest !== undefined) this.entries.delete(oldest)
      else break
    }
    return true
  }

  invalidate(): void {
    this.entries.clear()
  }

  resetSession(): void {
    this.generation += 1
    this.entries.clear()
  }

  get size(): number {
    return this.entries.size
  }
}
