import { terms } from '../i18n/zh-CN';

export type Workspace = 'home' | 'build' | 'ontology' | 'apply' | 'govern' | 'admin';
export interface RouteEntry {
  key: string;
  label: string;
  href: string;
}
export interface NavigationPrincipal {
  role: string;
  superadmin: boolean;
  permissions: readonly string[];
}

const workspaces: (RouteEntry & { key: Workspace })[] = [
  { key: 'home', label: terms.labels.home, href: '/' },
  { key: 'build', label: terms.labels.build, href: '/build' },
  { key: 'ontology', label: terms.labels.ontology, href: '/ontology' },
  { key: 'apply', label: terms.labels.use, href: '/apply' },
  { key: 'govern', label: terms.labels.govern, href: '/govern' },
  { key: 'admin', label: terms.labels.admin, href: '/admin' },
];
const entries: Record<Workspace, RouteEntry[]> = {
  home: [],
  build: [
    { key: 'builder-assistant', label: terms.labels.r7_builder, href: '/build/assistant' },
    { key: 'intake', label: terms.labels.r2_intake_nav, href: '/build/intake' },
    { key: 'materials', label: terms.labels.r6_source_center, href: '/build/sources' },
    { key: 'datasets', label: terms.labels.r6_ledger_hub, href: '/build/ledgers' },
    { key: 'sources', label: terms.labels.shell_sources, href: '/data-sources' },
    { key: 'experience', label: terms.labels.r8_interview, href: '/build/sources?tab=interviews' },
    { key: 'skills', label: terms.labels.r8_skills, href: '/build/skills' },
    { key: 'projects', label: terms.labels.r6_scenes, href: '/build/scenarios' },
    { key: 'specials', label: terms.specials.title, href: '/build/specials' },
    { key: 'work', label: terms.labels.shell_work, href: '/work' },
  ],
  ontology: [
    { key: 'catalog', label: terms.labels.r2_catalog_title, href: '/ontology/catalog' },
    { key: 'objects', label: terms.labels.r5_objects, href: '/ontology/objects' },
    { key: 'institution', label: terms.labels.r4bl_institution, href: '/ontology/institution' },
    { key: 'collections', label: terms.labels.r4bl_collections, href: '/ontology/collections' },
    { key: 'authority', label: terms.labels.shell_authority, href: '/build/authority' },
    { key: 'graph', label: terms.labels.shell_graph, href: '/ontology/graph' },
    { key: 'group', label: terms.labels.shell_group, href: '/group' },
  ],
  apply: [
    { key: 'skill-shelf', label: terms.labels.r8_shelf, href: '/apply/skills' },
    { key: 'applications', label: terms.labels.r7_analyst, href: '/apply/assistant' },
    { key: 'analysis', label: terms.labels.r9_analysis, href: '/apply/analysis' },
    { key: 'work-events', label: terms.labels.r9_events, href: '/apply/events' },
    { key: 'reports', label: terms.labels.r2_reports_title, href: '/apply/artifacts' },
    { key: 'personal-value', label: terms.valueLedger.title, href: '/apply/value' },
  ],
  govern: [
    { key: 'reviews', label: terms.labels.r2_reviews_title, href: '/govern/reviews' },
    { key: 'federation', label: terms.federation.govern, href: '/govern/federation' },
    { key: 'feedback', label: terms.labels.r9_feedback_list, href: '/govern/feedback' },
    { key: 'maintenance', label: terms.labels.shell_maintenance, href: '/maintenance' },
    { key: 'impact', label: terms.labels.shell_impact, href: '/impact' },
    { key: 'value', label: terms.valueLedger.title, href: '/govern/value' },
  ],
  admin: [
    { key: 'orgs', label: terms.labels.shell_orgs, href: '/admin/orgs' },
    { key: 'users', label: terms.labels.shell_users, href: '/admin/users' },
    { key: 'model', label: terms.labels.shell_model, href: '/admin/model' },
    { key: 'integrations', label: terms.labels.shell_integrations, href: '/admin/integrations' },
    { key: 'backup', label: terms.labels.shell_backup, href: '/admin/backup' },
    { key: 'demo', label: terms.labels.shell_demo, href: '/admin/demo' },
    { key: 'system', label: terms.labels.system_info, href: '/admin/system' },
    { key: 'audit', label: terms.labels.shell_audit, href: '/admin/audit' },
  ],
};

export function isReadingRole(role?: string): boolean {
  return role === 'viewer' || role === 'analyst';
}

export function readerPathAllowed(pathname: string): boolean {
  return (
    pathname === '/' ||
    pathname === '/account/security' ||
    pathname === '/showcase' ||
    pathname === '/demo-space' ||
    /^\/build\/scenarios(?:\/[^/]+(?:\/(?:tasks\/[^/]+|guide|assistant))?)?$/.test(pathname) ||
    pathname === '/apply' ||
    pathname === '/apply/assistant' ||
    pathname === '/apply/skills' ||
    pathname === '/apply/analysis' ||
    pathname === '/apply/events' ||
    pathname === '/apply/value' ||
    pathname === '/govern/feedback' ||
    pathname === '/applications' ||
    /^\/apply\/artifacts(?:\/ART-[a-f0-9]{16})?$/.test(pathname) ||
    pathname === '/group' ||
    pathname === '/ontology/group' ||
    pathname === '/ontology' ||
    /^\/ontology\/(?:catalog|graph|objects(?:\/[^/]+)?|institution(?:\/common)?|collections(?:\/[^/]+)?|elements\/[^/]+)$/.test(
      pathname,
    ) ||
    /^\/materials\/[^/]+$/.test(pathname)
  );
}

export function primaryNavigation(role: string): (RouteEntry & { key: Workspace })[] {
  if (['admin', 'modeler', 'reviewer'].includes(role)) return workspaces;
  if (isReadingRole(role)) {
    return workspaces.filter((item) => ['home', 'ontology', 'apply'].includes(item.key));
  }
  return [];
}

export function secondaryNavigation(
  workspace: Workspace,
  principal: NavigationPrincipal,
  completed: ReadonlySet<string>,
): RouteEntry[] {
  if (!primaryNavigation(principal.role).some((item) => item.key === workspace)) return [];
  return entries[workspace].filter((entry) => {
    if (entry.key === 'personal-value')
      return isReadingRole(principal.role) && principal.permissions.includes('artifact.read');
    if (entry.key === 'value') return principal.permissions.includes('artifact.read');
    if (isReadingRole(principal.role))
      return (
        readerPathAllowed(entry.href) &&
        (entry.key !== 'group' || principal.permissions.includes('federation.read'))
      );
    if (entry.href.startsWith('/admin/') && !completed.has(entry.href)) return false;
    if (entry.key === 'builder-assistant') return principal.permissions.includes('agent.builder.use');
    if (entry.key === 'group') return principal.permissions.includes('federation.read');
    if (entry.key === 'users')
      return principal.role === 'admin' && principal.permissions.includes('admin.users');
    if (entry.key === 'integrations') return principal.role === 'admin';
    if (entry.key === 'orgs') return principal.superadmin && principal.permissions.includes('admin.org');
    if (entry.key === 'audit') return principal.superadmin && principal.permissions.includes('audit.read');
    return true;
  });
}

export function workspaceFor(pathname: string): Workspace {
  if (/^\/(admin|integration-applications)(\/|$)/.test(pathname)) return 'admin';
  if (
    /^\/(build|materials|datasets|data-sources|experience|skill-development|projects|tasks|work)(\/|$)/.test(
      pathname,
    )
  )
    return 'build';
  if (/^\/(ontology|assets|authority|graph|group|knowledge)(\/|$)/.test(pathname)) return 'ontology';
  if (/^\/(apply|applications)(\/|$)/.test(pathname)) return 'apply';
  if (/^\/(govern|maintenance|impact)(\/|$)/.test(pathname)) return 'govern';
  return 'home';
}

export function routeEntry(pathname: string): RouteEntry | undefined {
  const retainedDetails = [
    { key: 'materials', label: terms.labels.shell_materials, href: '/materials' },
    { key: 'datasets', label: terms.labels.shell_datasets, href: '/datasets' },
    { key: 'projects', label: terms.labels.shell_projects, href: '/projects' },
  ];
  const retained = retainedDetails.find(
    (entry) => pathname === entry.href || pathname.startsWith(entry.href + '/'),
  );
  if (retained) return retained;
  if (pathname.startsWith('/tasks/')) return entries.build.find((entry) => entry.key === 'work');
  if (pathname.startsWith('/knowledge/collections/'))
    return entries.ontology.find((entry) => entry.href === '/ontology/collections');
  if (pathname === '/assets' || pathname.startsWith('/assets/'))
    return entries.ontology.find((entry) => entry.key === 'catalog');
  return Object.values(entries)
    .flat()
    .find((entry) => pathname === entry.href || pathname.startsWith(entry.href + '/'));
}

export function legacyRedirect(pathname: string, search: string, hash: string): string | null {
  const targets: Record<string, string> = {
    '/security': '/account/security',
    '/integration-applications': '/admin/integrations',
    '/administration': '/admin/users',
    '/settings': hash === '#demo' ? '/admin/demo' : '/admin/model',
  };
  return targets[pathname] ? targets[pathname] + search + hash : null;
}
