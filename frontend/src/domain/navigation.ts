import type { LocationQuery } from 'vue-router';

export function isSample(value: unknown): value is 'warehouse' | 'service' {
  return value === 'warehouse' || value === 'service';
}

// Only return to known app routes. In particular, exclude protocol-relative URLs and login loops.
export function safeRedirect(value: unknown) {
  if (typeof value !== 'string' || /[\\\x00-\x1f]/.test(value)) return;
  if (/^\/(?:workbench|me|projects\/[\w-]+\/[1-5])?(?:[?#].*)?$/.test(value)) return value;
}

export function afterLogin({ redirect, sample }: LocationQuery) {
  const path = safeRedirect(redirect) || '/workbench';
  return path === '/workbench' && isSample(sample) ? { path, query: { sample } } : path;
}
