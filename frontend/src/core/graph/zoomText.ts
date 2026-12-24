// The graph's text styles at a zoom (docs/user_guide/graph.md, "Zoom and
// fit"): sizes divided by the zoom keep captions one size on screen, and
// relationship labels hide below EDGE_LABEL_ZOOM, where they would overlap.

const EDGE_LABEL_ZOOM = 0.6

export function zoomText(zoom: number) {
  const shown = zoom >= EDGE_LABEL_ZOOM ? 1 : 0
  return {
    node: {
      'font-size': 11 / zoom,
      'text-margin-y': 4 / zoom,
      'text-max-width': `${120 / zoom}px`,
    },
    edge: {
      'font-size': 9 / zoom,
      'text-background-padding': `${2 / zoom}px`,
      'text-opacity': shown,
      'text-background-opacity': shown,
    },
  }
}
