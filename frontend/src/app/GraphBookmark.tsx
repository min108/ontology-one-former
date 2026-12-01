import { lazy } from 'react';
import { useSearchParams } from 'react-router-dom';
import { LegacyPage } from './LegacyPage';

const Workbench = lazy(() => import('@legacy/pages/Graph'));
const Instances = lazy(() => import('../features/ontology/graph/InstanceGraphPage'));

export default function GraphBookmark() {
  const [params] = useSearchParams();
  return params.get('view') === 'instances' ? (
    <Instances />
  ) : (
    <LegacyPage>
      <Workbench />
    </LegacyPage>
  );
}
