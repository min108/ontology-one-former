import { Button } from 'antd';
import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';

import type { DescribeResult, EffectiveEdition } from '../../api/generated/types';
import { terms } from '../../i18n/zh-CN';
import { BusinessDatePicker, FoldRow, PageHeader, PageLayout } from '../../ui';
import { ResourceState, useResource } from '../admin/shared';
import styles from '../build/Build.module.css';

const c = terms.labels;
const url = (id: string, day: string) =>
  '/ontology/elements/' + encodeURIComponent(id) + '?' + new URLSearchParams({ as_of: day });

export function EditionPicker({ id, initial = '' }: { id: string; initial?: string }) {
  const [day, setDay] = useState(initial);
  const navigate = useNavigate();
  return (
    <FoldRow title={c.r12_effective_edition} summary={initial || undefined}>
      <div className={styles.actions}>
        <BusinessDatePicker aria-label={c.r5_business_date} value={day} onChange={setDay} />
        <Button disabled={!day} onClick={() => navigate(url(id, day))}>
          {c.r12_effective_edition}
        </Button>
      </div>
    </FoldRow>
  );
}

export function EditionBasis({ basis, link = false }: { basis: EffectiveEdition; link?: boolean }) {
  const citation = basis.entity_id + ' · ' + c.r2_report_version + ' ' + basis.version;
  return (
    <div>
      <p>
        {c.r12_applied_edition} ·{' '}
        {link ? <Link to={url(basis.requested_id, basis.as_of)}>{citation}</Link> : citation}
      </p>
      <p>
        {c.r5_business_date} · {basis.as_of}
      </p>
      {basis.valid_from && (
        <p>
          {c.r4_rule_valid_from} · {basis.valid_from}
        </p>
      )}
      {basis.valid_to && (
        <p>
          {c.r12_record_effective_to} · {basis.valid_to}
        </p>
      )}
      {basis.notice && <p>{basis.notice}</p>}
    </div>
  );
}

export function EffectiveEditionPage({ id, day }: { id: string; day: string }) {
  const current = '/ontology/elements/' + encodeURIComponent(id);
  const query = useResource<DescribeResult>(
    '/v2/elements/' + encodeURIComponent(id) + '/edition?' + new URLSearchParams({ as_of: day }),
  );
  const data = !query.error && !query.refreshing ? query.data : undefined;
  const title = String(
    (data?.card.header as { title?: string } | undefined)?.title || c.r12_effective_edition,
  );
  const points = Array.isArray(data?.card.points)
    ? data.card.points.filter((point): point is string => typeof point === 'string')
    : [];
  return (
    <PageLayout
      variant="archive"
      header={<PageHeader title={title} back={{ label: c.r4a1_legacy_details_link, href: current }} />}
    >
      {data?.edition ? (
        <article className={styles.card}>
          <EditionBasis basis={data.edition} />
          <p>{String(data.card.one_liner || '')}</p>
          {points.length > 0 && (
            <ul>
              {points.map((point) => (
                <li key={point}>{point}</li>
              ))}
            </ul>
          )}
        </article>
      ) : (
        <ResourceState error={query.error} reload={query.reload} />
      )}
      <EditionPicker id={id} initial={day} />
    </PageLayout>
  );
}
