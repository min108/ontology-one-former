import { Graph, NodeEvent, type IPointerEvent } from './engine';
import { useEffect, useRef, useState } from 'react';
import { Alert, Button } from 'antd';
import { terms } from '../../../i18n/zh-CN';
import styles from './Graph.module.css';

export type CanvasNode = {
  id: string;
  title: string;
  kind: string;
  status: string;
  position?: { x: number; y: number };
};
export type Viewport = { x: number; y: number; zoom: number };
export type InstanceView = { initial?: Viewport; save: (view: Viewport) => void };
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
  instanceView,
}: {
  data: GraphData;
  onSelect: (id: string) => void;
  onOpen: (id: string) => void;
  instanceView?: InstanceView;
}) {
  const host = useRef<HTMLDivElement>(null);
  const handlers = useRef({ onSelect, onOpen, instanceView });
  const live = useRef<Graph | null>(null);
  const instances = Boolean(instanceView);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    handlers.current = { onSelect, onOpen, instanceView };
  }, [onSelect, onOpen, instanceView]);
  useEffect(() => {
    const element = host.current;
    if (!element || !data.nodes.length) return;
    element.setAttribute('aria-busy', 'true');
    const tokens = getComputedStyle(element);
    const token = (key: string) => tokens.getPropertyValue('--zy-' + key).trim();
    const size = (key: string) => parseFloat(token(key));
    const hasEdges = data.edges.length > 0;
    setFailed(false);
    const graph = new Graph({
      container: element,
      width: element.clientWidth,
      height: element.clientHeight,
      animation: false,
      autoFit: { type: 'view', options: { when: 'overflow', direction: 'both' } },
      padding: 24,
      ...(instances ? { zoomRange: [0.3, 1.6] as [number, number] } : {}),
      layout: instances
        ? undefined
        : hasEdges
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
            ...n.position,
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
          size: instances ? [236, 100] : [160, 48],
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
          labelMaxWidth: instances ? 214 : 142,
          labelMaxLines: instances ? 3 : 2,
          badge: !instances,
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
        if (closed) return;
        const view = handlers.current.instanceView?.initial;
        if (instances && view) {
          await graph.zoomTo(view.zoom, false);
          if (closed) return;
          const [left, top] = graph.getViewportByCanvas([0, 0]);
          await graph.translateBy([view.x - left, view.y - top], false);
          if (closed) return;
        }
        ready = true;
        live.current = graph;
        if (instances) {
          graph.on('aftertransform', () => {
            if (closed) return;
            const [x, y] = graph.getViewportByCanvas([0, 0]);
            handlers.current.instanceView?.save({ x, y, zoom: graph.getZoom() });
          });
        }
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
      if (live.current === graph) live.current = null;
      watch.disconnect();
      if (ready && !graph.destroyed) graph.destroy();
    };
  }, [data, instances]);
  return (
    <>
      {failed && <Alert type="warning" title={terms.labels.r5_graph_fallback} />}
      {instances && (
        <div className={styles.controls}>
          <Button onClick={() => void live.current?.zoomBy(1.25, false)}>{terms.instanceGraph.in}</Button>
          <Button onClick={() => void live.current?.zoomBy(0.8, false)}>{terms.instanceGraph.out}</Button>
          <Button onClick={() => void live.current?.fitView({}, false)}>{terms.instanceGraph.fit}</Button>
        </div>
      )}
      <div
        className={styles.canvas}
        ref={host}
        aria-label={instances ? terms.instanceGraph.canvas : terms.labels.r5_graph_canvas}
        role="img"
      />
    </>
  );
}
