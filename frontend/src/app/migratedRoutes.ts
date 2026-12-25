const MIGRATED_PATHS = new Set([
  '/',
  '/requirements',
  '/tools/planner',
  '/tools/decomposition',
  '/result',
  '/settings',
  '/testing',
])

/**
 * Pages currently served by React.
 * Links to unregistered routes use a full page load so Flask can keep serving
 * compatibility/error responses.
 */
export function isMigratedRoute(path: string): boolean {
  return MIGRATED_PATHS.has(path) || path.startsWith('/result/')
}
