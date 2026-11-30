import SampleWorkspace from './SampleWorkspace';
import { PageLayout } from '../../../ui/PageLayout';
import { PageHeader } from '../../../ui/PageHeader';
import { DemoSection } from './DemoSpace';
import { terms } from '../../../i18n/zh-CN';
import { copy } from '../shared';

export default function DemoPage() {
  return (
    <PageLayout variant="archive" header={<PageHeader title={copy.admin_demo_title} />}>
      <DemoSection manage />
      <details>
        <summary>{terms.labels.r5_demo_micro}</summary>
        <SampleWorkspace />
      </details>
    </PageLayout>
  );
}
