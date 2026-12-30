export interface Edges {
  top: number
  bottom: number
}

/** Between trigger and panel, and between panel and edge. */
const GAPS = 14
/** Less than this shows a search box and hardly a choice, so the list then reaches past the edge and is scrolled to. */
const LEAST_ROOM = 144

/** Below the trigger, or above it when the panel does not fit below and there is more room above. */
export function placeBeside(trigger: Edges, edges: Edges, height: number): { flipUp: boolean; room: number } {
  const below = edges.bottom - trigger.bottom - GAPS
  const above = trigger.top - edges.top - GAPS
  // What reaches past the lower edge can be scrolled to; what reaches past the upper one cannot
  const flipUp = height > below && above > below && above >= Math.min(height, LEAST_ROOM)
  return { flipUp, room: Math.max(LEAST_ROOM, flipUp ? above : below) }
}

/** What can be seen around an element: the window, less what the scrolling areas around the element cut off. */
export function visibleEdges(element: Element): Edges {
  const edges = { top: 0, bottom: window.innerHeight }
  for (let around = element.parentElement; around && around !== document.body; around = around.parentElement) {
    if (getComputedStyle(around).overflowY === 'visible') continue
    const rect = around.getBoundingClientRect()
    edges.top = Math.max(edges.top, rect.top)
    edges.bottom = Math.min(edges.bottom, rect.bottom)
  }
  return edges
}
