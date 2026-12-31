// How far one wheel event zooms the graph, as a factor (docs/user_guide/graph.md,
// "Zoom and fit"). Cytoscape's own handler guesses the device, then zooms a mouse
// notch by 3% and 100px of trackpad by 150%; here only the distance counts.

const LINE_PX = 33 // Firefox can count a mouse's scroll in lines, three a notch
const SCROLL_PX = 720 // scrolled to zoom by e: 15% per 100px notch
const PINCH_PX = 100 // the same for a pinch, sent as a wheel event with ctrlKey
const MAX_STEP = 0.25 // for a mouse wheel turned with Ctrl held

export function wheelZoom(e: Pick<WheelEvent, 'deltaY' | 'deltaMode' | 'ctrlKey'>): number {
  const px = e.deltaY * (e.deltaMode ? LINE_PX : 1)
  const step = -px / (e.ctrlKey ? PINCH_PX : SCROLL_PX)
  return Math.exp(Math.max(-MAX_STEP, Math.min(MAX_STEP, step)))
}
