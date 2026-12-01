import { Alert, Spin, Table } from 'antd';
import { Link } from 'react-router-dom';
import { terms } from '../../i18n/zh-CN';
import { PageHeader, PageLayout } from '../../ui';
import { useRead } from '../ontology/objects/model';
import { EffectComparison, type Effect } from '../showcase/EffectComparison';

const c = terms.labels;
const categories = {
  qa: c.r9_qa,
  analysis: c.r9_analysis_event,
  check_run: c.r9_check_run,
  artifact: c.r9_artifact,
};
type Ledger = { counts: Partial<Record<keyof typeof categories, number>>; effect: Effect | null };

export default function ValueLedger() {
  const read = useRead<Ledger>('value.overview', {});
  const data = read.data;
  return (
    <PageLayout variant="list" header={<PageHeader title={terms.valueLedger.title} />}>
      {read.error && <Alert type="error" title={read.error.message} />}
      {read.isPending && <Spin />}
      {data && (
        <>
          <section aria-label={terms.valueLedger.period}>
            <h2>{terms.valueLedger.period}</h2>
            <Table
              size="small"
              rowKey="id"
              pagination={false}
              dataSource={(Object.keys(categories) as Array<keyof typeof categories>).map((id) => ({
                id,
                title: categories[id],
                count: data.counts[id] ?? 0,
              }))}
              columns={[
                { title: c.r9_type, dataIndex: 'title' },
                { title: terms.valueLedger.count, dataIndex: 'count' },
              ]}
            />
            <Link to="/apply/events">{terms.valueLedger.events}</Link>
          </section>
          {data.effect && <EffectComparison result={data.effect} />}
        </>
      )}
    </PageLayout>
  );
}
