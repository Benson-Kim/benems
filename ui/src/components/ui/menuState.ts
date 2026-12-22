import { useCallback, useEffect, useRef, useState, type CSSProperties } from "react";
import type { LucideIcon } from "lucide-react";

export interface MenuItem {
  label: string;
  icon?: LucideIcon;
  /** not needed when the item opens a `submenu` */
  onClick?: () => void;
  variant?: "default" | "danger";
  /** render a divider line above this item (only used with flat `items`) */
  divider?: boolean;
  /** trailing icon, e.g. ChevronRight to indicate the item opens a flyout */
  endIcon?: LucideIcon;
  /** small trailing text, e.g. a file extension or a shortcut */
  hint?: string;
  disabled?: boolean;
  /** items shown in a flyout beside this one */
  submenu?: MenuItem[];
}

export interface MenuSection {
  label?: string;
  items: MenuItem[];
}

/** Where the panel sits and which corner it grows from. */
export interface Placement {
  style: CSSProperties;
  origin: string;
  up: boolean;
}

/** Where focus goes on open: a row, the list itself (arrow keys then start), or nowhere (a flyout opened by hover). */
export type Focus = "first" | "last" | "list" | "none";

export interface MenuPanelState<T = undefined> {
  id: number;
  placement: Placement;
  focus: Focus;
  closing: boolean;
  data: T;
}

export function toSections(items?: MenuItem[], sections?: MenuSection[]): MenuSection[] {
  if (sections) return sections.filter((s) => s.items.length > 0);
  // A divider on a flat item starts a new unlabelled section
  const out: MenuSection[] = [];
  for (const item of items ?? []) {
    if (item.divider || out.length === 0) out.push({ items: [] });
    out[out.length - 1].items.push(item);
  }
  return out;
}

/** Open and closing state for a panel; closing keeps it mounted until its exit animation ends. */
export function useMenuState<T = undefined>() {
  const [state, setState] = useState<MenuPanelState<T> | null>(null);
  const nextIdRef = useRef(0);
  // A new monotonic id per opening remounts the panel, so a second right-click starts fresh where it was made
  const open = useCallback((placement: Placement, focus: Focus, ...rest: T extends undefined ? [data?: T] : [data: T]) => {
    nextIdRef.current += 1;
    const id = nextIdRef.current;
    setState({ id, placement, focus, closing: false, data: rest[0] as T });
  }, []);
  const close = useCallback(() => setState((s) => (s && !s.closing ? { ...s, closing: true } : s)), []);
  const closed = useCallback(
    (closingId?: number) => setState((s) => (s?.closing && (closingId === undefined || s.id === closingId) ? null : s)),
    [],
  );
  const reset = useCallback(() => setState(null), []);

  // Safety-net unmount if CSS menu-out animationend is skipped (background tab, reduced motion, tests)
  useEffect(() => {
    if (!state?.closing) return;
    const closingId = state.id;
    const timer = globalThis.setTimeout(() => setState((s) => (s && s.id === closingId && s.closing ? null : s)), 220);
    return () => globalThis.clearTimeout(timer);
  }, [state?.closing, state?.id]);

  return { state, open, close, closed, reset };
}
