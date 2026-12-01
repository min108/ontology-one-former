import { useScopeStore } from '../state/scope';
import { AssistantPage } from '../features/assistant/AssistantPage';
import { lazy, Suspense } from 'react';
import { Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import { Loading } from '@legacy/components/ui';
import { LegacyBlock } from '../ui/LegacyBlock';
import { StateBlock } from '../ui/StateBlock';
import { terms } from '../i18n/zh-CN';
import { LegacyPage } from './LegacyPage';
import GraphBookmark from './GraphBookmark';
import { EntityDossierRoute } from './EntityDossierRoute';
import { LegacyRedirect } from './LegacyRedirect';
import { WorkspaceLanding } from './WorkspaceLanding';
import {
  isReadingRole,
  primaryNavigation,
  readerPathAllowed,
  secondaryNavigation,
  type NavigationPrincipal,
} from './navigation';

const Showcase = lazy(() => import('../features/showcase/Showcase'));
const Briefing = lazy(() => import('../features/showcase/BriefingBookmark'));
const SkillDesk = lazy(() =>
  import('../features/build/workbenches/Skills').then((m) => ({ default: m.SkillDesk })),
);
const AuthorityDesk = lazy(() => import('../features/build/workbenches/Authority'));
const IntakePage = lazy(() => import('../features/build/IntakePage'));
const AnalysisPage = lazy(() => import('../features/analysis/AnalysisPage'));
const FeedbackPage = lazy(() =>
  import('../features/analysis/Feedback').then((m) => ({ default: m.FeedbackPage })),
);
const EventsPage = lazy(() =>
  import('../features/analysis/Feedback').then((m) => ({ default: m.EventsPage })),
);
const DemoSpace = lazy(() => import('../features/admin/demo/DemoSpace'));
const GraphPage = lazy(() => import('../features/ontology/graph/GraphPage'));
const ObjectWorkspace = lazy(() => import('../features/ontology/objects/ObjectWorkspace'));
const AssetLibraryPage = lazy(() => import('../features/ontology/AssetLibraryPage'));
const CatalogPage = lazy(() => import('../features/ontology/CatalogPage'));
const ElementPage = lazy(() => import('../features/ontology/ElementPage'));
const InstitutionPage = lazy(() => import('../features/ontology/InstitutionPage'));
const CollectionsPage = lazy(() => import('../features/ontology/CollectionsPage'));
const MaterialReaderPage = lazy(() => import('../features/ontology/MaterialReaderPage'));
const Sources = lazy(() =>
  import('../features/build/sources/SourceDesk').then((m) => ({ default: m.SourceDirectory })),
);
const Source = lazy(() =>
  import('../features/build/sources/SourceDesk').then((m) => ({ default: m.SourceDetail })),
);
const Ledger = lazy(() => import('../features/build/sources/LedgerPage'));
const Specials = lazy(() => import('../features/build/specials/SpecialDirectory'));
const Projects = lazy(() => import('../features/build/projects/ProjectDirectory'));
const Work = lazy(() => import('../features/build/projects/WorkDesk'));
const Special = lazy(() => import('../features/build/specials/SpecialWorkspace'));
const Scenes = lazy(() => import('../features/build/scenarios/SceneDirectory'));
const TaskPage = lazy(() => import('../features/build/scenarios/TaskPage'));
const ScenePage = lazy(() => import('../features/build/scenarios/ScenePage'));
const ChangesetPage = lazy(() => import('../features/build/ChangesetPage'));
const ReviewsPage = lazy(() => import('../features/build/ReviewsPage'));
const Home = lazy(() => import('../features/home/Home'));
const Security = lazy(() => import('../features/account/AccountSecurity'));
const Administration = lazy(() => import('../features/admin/UsersPage'));
const Organizations = lazy(() => import('../features/admin/OrganizationsPage'));
const Audit = lazy(() => import('../features/admin/AuditPage'));
const ModelPage = lazy(() => import('../features/admin/model/ModelPage'));
const BackupPage = lazy(() => import('../features/admin/backup/BackupPage'));
const SystemPage = lazy(() => import('../features/admin/system/SystemPage'));
const DemoPage = lazy(() => import('../features/admin/demo/DemoPage'));
const IntegrationApplicationsPage = lazy(
  () => import('../features/admin/integrations/IntegrationApplicationsPage'),
);
const ValueLedger = lazy(() => import('../features/govern/ValueLedger'));
const ImpactPage = lazy(() => import('../features/govern/impact/ImpactPage'));
const GroupPage = lazy(() => import('../features/federation/GroupPage'));
const GovernFederation = lazy(() => import('../features/federation/GovernPage'));
const ReportsPage = lazy(() => import('../features/artifacts/ReportsPage'));
const ProjectDossier = lazy(() => import('../features/build/projects/ProjectDossier'));
const TaskDossier = lazy(() => import('../features/build/projects/TaskDossier'));
const DatasetDirectory = lazy(() => import('../features/build/datasets/DatasetDirectory'));
const MaterialDirectory = lazy(() => import('../features/build/materials/MaterialDirectory'));
const MaterialDetail = lazy(() => import('@legacy/pages/MaterialDetail'));
const retained = [
  { path: '/group/links', component: lazy(() => import('@legacy/pages/Group')) },
  { path: '/experience', component: lazy(() => import('@legacy/pages/Experience')) },
  { path: '/authority', component: lazy(() => import('@legacy/pages/Authority')) },
  {
    path: '/authority/:id',
    component: lazy(async () => ({ default: (await import('@legacy/pages/Authority')).AuthorityDetail })),
  },
  { path: '/datasets/:id', component: lazy(() => import('@legacy/pages/DatasetDetail')) },
  { path: '/data-sources', component: lazy(() => import('@legacy/pages/DataSources')) },
  { path: '/data-sources/:sourceId', component: lazy(() => import('@legacy/pages/DataSources')) },

  { path: '/maintenance', component: lazy(() => import('@legacy/pages/Maintenance')) },
  { path: '/skill-development', component: lazy(() => import('@legacy/pages/SkillDevelopment')) },
  { path: '/skill-development/:id', component: lazy(() => import('@legacy/pages/SkillDevelopment')) },
];

const PublishedReport = lazy(() => import('@legacy/pages/Applications'));
function AnalystRoute() {
  const { search } = useLocation();
  const query = new URLSearchParams(search);
  if (query.has('element') || query.has('session') || query.get('workflow') === 'source_report') {
    return (
      <LegacyPage>
        <PublishedReport />
      </LegacyPage>
    );
  }
  return <AssistantPage assistant="analyst" />;
}
function ApplicationsRedirect() {
  const { search } = useLocation();
  return <Navigate to={'/apply/assistant' + search} replace />;
}

// R1-6/7/8 replace these adapters only after their operation checklist passes.
export const completedAdministration = new Set([
  '/admin/users',
  '/admin/orgs',
  '/admin/audit',
  '/admin/model',
  '/admin/integrations',
  '/admin/backup',
  '/admin/demo',
  '/admin/system',
]);

export function AppRoutes({ principal }: { principal: NavigationPrincipal }) {
  const navigate = useNavigate();
  const { pathname, search, hash } = useLocation();
  const scope = useScopeStore((state) => state.scopeKey);
  const group = <GroupPage key={scope} />;
  const forbidden = (
    <StateBlock
      state="forbidden"
      action={{ label: terms.actions.shell_back_home, onClick: () => navigate('/') }}
    />
  );
  const canViewValue = principal.permissions.includes('artifact.read');
  if (isReadingRole(principal.role) && pathname === '/govern/value' && canViewValue)
    return <Navigate to={'/apply/value' + search + hash} replace />;
  if (isReadingRole(principal.role) && !readerPathAllowed(pathname)) return forbidden;
  return (
    <Suspense
      fallback={
        <LegacyBlock page={false}>
          <Loading />
        </LegacyBlock>
      }
    >
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/materials" element={<MaterialDirectory />} />
        <Route path="/datasets" element={<DatasetDirectory />} />
        <Route path="/assets" element={<AssetLibraryPage />} />
        <Route path="/knowledge/collections/:id" element={<CollectionsPage />} />
        <Route path="/showcase" element={<Showcase />} />
        <Route path="/briefing" element={<Briefing />} />
        <Route path="/demo-space" element={<DemoSpace />} />
        <Route path="/group" element={group} />
        <Route path="/ontology/group" element={group} />
        <Route path="/impact" element={<ImpactPage key={scope} />} />
        <Route path="/govern/federation" element={<GovernFederation />} />
        <Route path="/graph" element={<GraphBookmark />} />
        <Route path="/ontology/graph" element={scope === 'local' ? <GraphPage /> : group} />
        <Route path="/ontology/objects" element={<ObjectWorkspace />} />
        <Route path="/ontology/objects/:id" element={<ObjectWorkspace />} />
        <Route path="/ontology/catalog" element={scope === 'local' ? <CatalogPage /> : group} />
        <Route path="/ontology/institution" element={<InstitutionPage />} />
        <Route path="/ontology/institution/common" element={<InstitutionPage publicPart />} />
        <Route path="/ontology/collections" element={<CollectionsPage />} />
        <Route path="/ontology/collections/:id" element={<CollectionsPage />} />
        <Route path="/ontology/elements/:id" element={<ElementPage />} />
        <Route
          path="/materials/:id"
          element={
            principal.role === 'viewer' || principal.role === 'analyst' ? (
              <MaterialReaderPage />
            ) : (
              <LegacyPage>
                <MaterialDetail />
              </LegacyPage>
            )
          }
        />
        <Route path="/build/sources" element={<Sources />} />
        <Route path="/build/sources/:id" element={<Source />} />
        <Route path="/build/ledgers" element={<Sources ledger />} />
        <Route path="/build/ledgers/:id" element={<Ledger />} />
        <Route path="/build/specials" element={<Specials />} />
        <Route path="/projects" element={<Projects key={scope} />} />
        <Route path="/work" element={<Work key={scope} />} />
        <Route path="/projects/:id" element={<ProjectDossier key={scope + pathname} />} />
        <Route path="/build/tasks/:id" element={<TaskDossier key={scope + pathname} />} />
        <Route path="/tasks/:id" element={<TaskDossier key={scope + pathname} />} />
        <Route path="/build/specials/:id" element={<Special key={scope + pathname} />} />
        <Route path="/build/scenarios" element={<Scenes />} />
        <Route path="/build/scenarios/:id/tasks/:taskId" element={<TaskPage />} />
        <Route path="/build/scenarios/:id" element={<ScenePage />} />
        <Route path="/build/scenarios/:id/guide" element={<ScenePage />} />
        <Route path="/build/scenarios/:id/assistant" element={<AssistantPage assistant="builder" />} />
        <Route path="/build/skills" element={<SkillDesk />} />
        <Route path="/build/skills/:id" element={<SkillDesk />} />
        <Route path="/apply/skills" element={<SkillDesk shelf />} />
        <Route path="/build/authority" element={<AuthorityDesk />} />
        <Route
          path="/build/assistant"
          element={
            principal.permissions.includes('agent.builder.use') ? (
              <AssistantPage assistant="builder" />
            ) : (
              forbidden
            )
          }
        />
        <Route path="/apply/assistant" element={<AnalystRoute />} />
        <Route path="/applications" element={<ApplicationsRedirect />} />
        <Route path="/build/intake" element={<IntakePage />} />
        <Route path="/build/changesets/:id" element={<ChangesetPage />} />
        <Route path="/govern/reviews" element={<ReviewsPage />} />
        <Route path="/apply/analysis" element={<AnalysisPage />} />
        <Route path="/apply/events" element={<EventsPage />} />
        <Route path="/govern/feedback" element={<FeedbackPage />} />
        <Route path="/apply/value" element={canViewValue ? <ValueLedger /> : forbidden} />
        <Route path="/govern/value" element={canViewValue ? <ValueLedger /> : forbidden} />
        <Route path="/apply/artifacts" element={<ReportsPage />} />
        <Route path="/apply/artifacts/:id" element={<ReportsPage />} />
        {primaryNavigation(principal.role)
          .filter((entry) => entry.key !== 'home')
          .map((entry) => (
            <Route
              key={entry.key}
              path={entry.href}
              element={
                <WorkspaceLanding
                  entries={secondaryNavigation(entry.key, principal, completedAdministration)}
                />
              }
            />
          ))}
        {['/security', '/administration', '/settings', '/integration-applications'].map((path) => (
          <Route key={path} path={path} element={<LegacyRedirect />} />
        ))}
        <Route path="/account/security" element={<Security />} />
        <Route
          path="/admin/users"
          element={
            principal.role === 'admin' && principal.permissions.includes('admin.users') ? (
              <Administration />
            ) : (
              forbidden
            )
          }
        />
        <Route path="/admin/model" element={<ModelPage />} />
        <Route path="/admin/backup" element={<BackupPage />} />
        <Route path="/admin/system" element={<SystemPage />} />
        <Route path="/admin/demo" element={<DemoPage />} />
        <Route path="/admin/integrations" element={<IntegrationApplicationsPage />} />
        <Route path="/admin/orgs" element={<Organizations />} />
        <Route path="/admin/audit" element={<Audit />} />
        <Route path="/assets/:id" element={<EntityDossierRoute />} />
        {retained.map(({ path, component: Page }) => (
          <Route
            key={path}
            path={path}
            element={
              <LegacyPage>
                <Page />
              </LegacyPage>
            }
          />
        ))}
        <Route
          path="*"
          element={
            <StateBlock
              state="empty"
              description={terms.labels.shell_not_found}
              action={{ label: terms.actions.shell_back_home, onClick: () => navigate('/') }}
            />
          }
        />
      </Routes>
    </Suspense>
  );
}
