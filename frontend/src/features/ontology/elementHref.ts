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
  ['collection', '/knowledge/collections/'],
  ['person', '/authority?person='],
  ['material', '/materials/'],
]);

export function elementHref(id: string, kind: string): string {
  const prefix = routes.get(kind) ?? (elements.has(kind) ? '/ontology/elements/' : '/assets/');
  return prefix + encodeURIComponent(id);
}
