import {
  ArrangeDrawOrder,
  CollapseExpandCombo,
  CollapseExpandNode,
  GetEdgeActualEnds,
  UpdateRelatedEdge,
} from '@antv/g6/esm/transforms';
import {
  AntVDagreLayout,
  DragCanvas,
  ExtensionCategory as C,
  GridLayout,
  Quadratic,
  Rect,
  ZoomCanvas,
  register,
} from '@antv/g6/esm/exports';
import { light } from '@antv/g6/esm/themes/light';

register(C.NODE, 'rect', Rect);
register(C.EDGE, 'quadratic', Quadratic);
register(C.LAYOUT, 'antv-dagre', AntVDagreLayout);
register(C.LAYOUT, 'grid', GridLayout);
register(C.BEHAVIOR, 'drag-canvas', DragCanvas);
register(C.BEHAVIOR, 'zoom-canvas', ZoomCanvas);
register(C.THEME, 'light', light);
register(C.TRANSFORM, 'arrange-draw-order', ArrangeDrawOrder);
register(C.TRANSFORM, 'collapse-expand-combo', CollapseExpandCombo);
register(C.TRANSFORM, 'collapse-expand-node', CollapseExpandNode);
register(C.TRANSFORM, 'get-edge-actual-ends', GetEdgeActualEnds);
register(C.TRANSFORM, 'update-related-edges', UpdateRelatedEdge);
export { Graph, NodeEvent, type IPointerEvent } from '@antv/g6/esm/exports';
