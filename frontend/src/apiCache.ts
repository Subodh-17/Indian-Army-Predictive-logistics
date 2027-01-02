export interface CacheEntry {
  data: unknown
  storedAt: number
}

/** Bounded in-memory GET response cache guarded by a monotonic generation counter.
 *  Bumping the generation on cache invalidation, logout, 401 expiry, or sign-in prevents
 *  in-flight GETs started before a mutation or auth transition from repopulating cached data. */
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

  private bumpAndClear(): void {
    this.generation += 1
    this.entries.clear()
  }

  invalidate(): void {
    this.bumpAndClear()
  }

  resetSession(): void {
    this.bumpAndClear()
  }

  get size(): number {
    return this.entries.size
  }
}
