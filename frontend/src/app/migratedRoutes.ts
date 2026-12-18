const MIGRATED_PATHS = new Set([
  '/',
  '/requirements',
  '/tools/planner',
  '/result',
  '/settings',
  '/testing',
])

/**
 * Pages currently served by React.
 * During migration, links to other routes must use a full page load so Flask
 * can keep serving the old page until that route is migrated.
 */
export function isMigratedRoute(path: string): boolean {
  return MIGRATED_PATHS.has(path) || path.startsWith('/result/')
}
