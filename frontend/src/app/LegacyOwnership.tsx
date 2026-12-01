import { useLocation } from 'react-router-dom';
import { useSessionStore } from '../state/session';
import AssetVisibility from '../features/ontology/AssetVisibility';

export function LegacyOwnership() {
  const session = useSessionStore((state) => state.session);
  const { pathname } = useLocation();
  const match =
    pathname.match(/^\/(?:assets|authority|materials|datasets|projects|tasks)\/([^/]+)$/) ??
    pathname.match(/^\/knowledge\/collections\/([^/]+)$/);
  if (!match || !session) return null;
  return (
    <AssetVisibility
      entityId={decodeURIComponent(match[1])}
      tenantId={session.workspace.tenant_id}
      canEdit={session.permissions.can_edit}
    />
  );
}
