const elements = new Set([
  'data',
  'rule',
  'algorithm',
  'skill',
  'knowledge',
  'term',
  'metric',
  'object_type',
  'link_type',
  'process',
  'position',
  'party',
]);
const routes = new Map([
  ['task', '/tasks/'],
  ['project', '/projects/'],
  ['dataset', '/datasets/'],
  ['collection', '/ontology/collections/'],
  ['person', '/authority?person='],
  ['material', '/materials/'],
]);

export function elementHref(id: string, kind: string, reader = false): string {
  if (reader && kind !== 'material' && kind !== 'collection')
    return '/ontology/elements/' + encodeURIComponent(id);
  const prefix = routes.get(kind) ?? (elements.has(kind) ? '/ontology/elements/' : '/assets/');
  return prefix + encodeURIComponent(id);
}
