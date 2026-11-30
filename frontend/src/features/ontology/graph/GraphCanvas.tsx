import { Graph, NodeEvent, type IPointerEvent } from './engine';
import { useEffect, useRef, useState } from 'react';
import { Alert } from 'antd';
import { terms } from '../../../i18n/zh-CN';
import styles from './Graph.module.css';

export type CanvasNode = { id: string; title: string; kind: string; status: string };
export type GraphData = {
  nodes: CanvasNode[];
  edges: { id: string; source: string; target: string; label: string }[];
  focused: string;
  total: number;
  groups: Record<string, number>;
  edge_limit: boolean;
};
export function GraphCanvas({
  data,
  onSelect,
  onOpen,
}: {
  data: GraphData;
  onSelect: (id: string) => void;
  onOpen: (id: string) => void;
}) {
  const host = useRef<HTMLDivElement>(null);
  const handlers = useRef({ onSelect, onOpen });
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    handlers.current = { onSelect, onOpen };
  }, [onSelect, onOpen]);
  useEffect(() => {
    const element = host.current;
    if (!element || !data.nodes.length) return;
    element.setAttribute('aria-busy', 'true');
    const tokens = getComputedStyle(element);
    const token = (key: string) => tokens.getPropertyValue('--zy-' + key).trim();
    const size = (key: string) => parseFloat(token(key));
    const hasEdges = data.edges.length > 0;
    const graph = new Graph({
      container: element,
      width: element.clientWidth,
      height: element.clientHeight,
      animation: false,
      autoFit: { type: 'view', options: { when: 'overflow', direction: 'both' } },
      padding: 24,
      layout: hasEdges
        ? { type: 'antv-dagre', rankdir: 'LR', ranksep: 55, nodesep: 26 }
        : {
            type: 'grid',
            cols: Math.min(3, data.nodes.length),
            preventOverlap: true,
            nodeSize: [174, 66],
            condense: true,
          },
      behaviors: ['drag-canvas', 'zoom-canvas'],
      data: {
        nodes: data.nodes.map((n) => ({
          id: n.id,
          data: { ...n },
          style: {
            stroke: n.id === data.focused ? token('color-border-strong') : token('color-border-control'),
          },
        })),
        edges: data.edges.map((e) => ({
          id: e.id,
          source: e.source,
          target: e.target,
          data: { label: e.label },
        })),
      },
      node: {
        type: 'rect',
        style: {
          size: [160, 48],
          radius: size('radius-card'),
          fill: token('color-surface'),
          lineWidth: size('border-width'),
          label: true,
          labelPlacement: 'center',
          labelText: (n) => String(n.data?.title ?? ''),
          labelFill: token('color-text'),
          labelFontFamily: token('font-family'),
          labelFontSize: size('font-body'),
          labelWordWrap: true,
          labelMaxWidth: 142,
          labelMaxLines: 2,
          badge: true,
          badges: (n) => [
            {
              placement: 'left-top',
              text: '●',
              fill: n.data?.status === 'published' ? token('success-700') : token('color-text-secondary'),
              fontSize: size('font-caption'),
              backgroundFill: token('color-surface'),
            },
          ],
        },
      },
      edge: {
        type: 'quadratic',
        style: {
          stroke: token('color-border-control'),
          endArrow: true,
          label: true,
          labelText: (e) => String(e.data?.label ?? ''),
          labelFontSize: size('font-caption'),
          labelFill: token('color-text-secondary'),
          labelBackground: true,
          labelBackgroundFill: token('color-surface-sunken'),
        },
      },
    });
    graph.on(NodeEvent.CLICK, (event: IPointerEvent) => {
      if ('id' in event.target) handlers.current.onSelect(event.target.id);
    });
    graph.on(NodeEvent.DBLCLICK, (event: IPointerEvent) => {
      if ('id' in event.target) handlers.current.onOpen(event.target.id);
    });
    let closed = false;
    let ready = false;
    const watch = new ResizeObserver(() => {
      if (!closed && ready && element.clientWidth && element.clientHeight)
        graph.resize(element.clientWidth, element.clientHeight);
    });
    watch.observe(element);
    async function render() {
      try {
        await graph.render();
        ready = true;
        if (!closed) element?.setAttribute('aria-busy', 'false');
      } catch {
        if (!closed) setFailed(true);
      } finally {
        if (closed && !graph.destroyed) graph.destroy();
      }
    }
    void render();
    return () => {
      closed = true;
      watch.disconnect();
      if (ready && !graph.destroyed) graph.destroy();
    };
  }, [data]);
  return (
    <>
      {failed && <Alert type="warning" title={terms.labels.r5_graph_fallback} />}
      <div className={styles.canvas} ref={host} aria-label={terms.labels.r5_graph_canvas} role="img" />
    </>
  );
}
