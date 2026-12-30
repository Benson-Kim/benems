export interface Edges {
  top: number
  bottom: number
}

export interface Sides {
  left: number
  right: number
}

const SIDE_GAP = 8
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

/** How far a panel has to move sideways to stay inside. When it is wider than what can be seen, its start stays visible. */
export function nudge(panel: Sides, edges: Sides): number {
  const left = edges.left + SIDE_GAP
  const right = edges.right - SIDE_GAP
  return Math.max(Math.min(0, right - panel.right), left - panel.left)
}

/** What can be seen around an element: the window, less what the scrolling areas around the element cut off. */
export function visibleEdges(element: Element): Edges & Sides {
  const edges = { top: 0, bottom: window.innerHeight, left: 0, right: window.innerWidth }
  for (let around = element.parentElement; around && around !== document.body; around = around.parentElement) {
    if (getComputedStyle(around).overflowY === 'visible') continue
    const rect = around.getBoundingClientRect()
    edges.top = Math.max(edges.top, rect.top)
    edges.bottom = Math.min(edges.bottom, rect.bottom)
    edges.left = Math.max(edges.left, rect.left)
    edges.right = Math.min(edges.right, rect.right)
  }
  return edges
}
