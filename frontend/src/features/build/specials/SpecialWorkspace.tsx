import { Button, Space } from 'antd';
import { useEffect } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { PageHeader, PageLayout } from '../../../ui';
import { useSessionStore } from '../../../state/session';
import { ResourceState, useResource } from '../../admin/shared';
import { useBuildIdentity } from '../shared';
import Candidates from './Candidates';
import Matters from './Matters';
import { Scope, MaterialsPanel } from './ScopeMaterials';
import { Refinement, Delivery } from './Results';
import { c, statusText, type SpecialData } from './shared';
import styles from '../Build.module.css';
const panels = {
  overview: c.scopeStep,
  materials: c.collectStep,
  matters: c.mattersStep,
  refinement: c.refineStep,
  review: c.reviewStep,
  delivery: c.deliveryStep,
};
export default function SpecialWorkspace() {
  const { id = '' } = useParams(),
    [params] = useSearchParams(),
    identity = useBuildIdentity();
  const resource = useResource<SpecialData>('/special-projects/' + encodeURIComponent(id) + '/workspace');
  const canReview = useSessionStore((s) => s.permission_keys.includes('review.decide'));
  const data = resource.data;
  const reload = resource.reload;
  const working = data?.jobs.some((j) => ['queued', 'running'].includes(j.status));
  useEffect(() => {
    if (!working) return;
    const timer = window.setInterval(reload, 4000);
    return () => window.clearInterval(timer);
  }, [working, reload]);
  const selected = params.get('panel') ?? 'overview';
  const panel = Object.hasOwn(panels, selected) ? selected : 'overview';
  const locked = ['archived', 'completed', 'published'].includes(data?.project.status ?? '');
  const props = data
    ? {
        data,
        reload,
        canEdit: identity.canEdit && !locked,
        canReview: canReview && !locked,
      }
    : undefined;
  return (
    <PageLayout
      variant="workbench"
      header={
        <PageHeader
          title={data?.project.title ?? c.title}
          back={{ label: c.back, href: '/build/specials' }}
          status={data ? statusText(data.project.status) : undefined}
        />
      }
    >
      {!data || resource.error || !props ? (
        <ResourceState error={resource.error} reload={reload} />
      ) : (
        <>
          <nav aria-label={c.title}>
            <Space wrap>
              {Object.entries(panels).map(([key, value]) => (
                <Link aria-current={panel === key ? 'step' : undefined} key={key} to={'?panel=' + key}>
                  {value}
                </Link>
              ))}
            </Space>
          </nav>
          {panel === 'overview' && <Scope {...props} />}
          {panel === 'materials' && <MaterialsPanel {...props} />}
          {panel === 'matters' && <Matters {...props} />}
          {panel === 'refinement' && <Refinement {...props} />}
          {panel === 'review' && <Candidates {...props} proposal={params.get('proposal') ?? ''} />}
          {panel === 'delivery' && <Delivery {...props} canReopen={identity.canEdit && locked} />}
          <details className={styles.card}>
            <summary>{c.history}</summary>
            <ul>
              {data.activities.map((event) => (
                <li key={event.id}>
                  {event.created_at} · {event.actor} · {event.action} {event.detail}
                </li>
              ))}
            </ul>
            <Space wrap>
              <Link to={'/graph?' + new URLSearchParams({ node: id })}>{c.projectGraph}</Link>
              <Link to="/projects">{c.allScenes}</Link>
            </Space>
          </details>
          <Button onClick={reload} loading={resource.refreshing}>
            {c.refresh}
          </Button>
        </>
      )}
    </PageLayout>
  );
}
