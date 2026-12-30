import { useEffect, useRef, useState, type ReactNode } from "react";
import { arrowNav } from "@/lib/arrowNav";
import { useSlidingPill } from "@/lib/useSlidingPill";

export interface TabItem {
  value: string;
  label: string;
  count?: number;
}

interface TabsProps {
  items: TabItem[];
  value: string;
  onChange: (value: string) => void;
  /** Shared with the matching TabPanel, so each tab names its panel for screen readers. */
  id?: string;
  /** Accessible name for the tablist when multiple tablists appear on a page. */
  "aria-label"?: string;
}

// Bijective encoding so distinct tab values (e.g. "a b", "a/b", "a_b") can never collide on DOM id.
const tabId = (id: string, value: string) =>
  `${id}-tab-${value.replace(/[^a-zA-Z0-9-]/g, (ch) => `_${ch.codePointAt(0)!.toString(16)}_`)}`;

const prefersReducedMotion = () =>
  typeof window !== "undefined" &&
  typeof window.matchMedia === "function" &&
  window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** More tabs than this stand closer together, so that the last one is still seen on a laptop. */
const MANY = 8;

export function Tabs({ items, value, onChange, id, "aria-label": ariaLabel }: TabsProps) {
  const { containerRef, registerItem, scrollItemIntoView, markerStyle, markerClass } = useSlidingPill(value);
  const prevValue = useRef(value);
  const hasActive = items.some((t) => t.value === value);

  useEffect(() => {
    const switched = prevValue.current !== value;
    prevValue.current = value;
    if (!hasActive) return;
    // Scroll only the horizontal tablist; never hijack vertical <main> scroll on initial load.
    scrollItemIntoView(value, switched && !prefersReducedMotion() ? "smooth" : "auto");
  }, [value, hasActive, scrollItemIntoView]);

  if (items.length === 0) return null;

  return (
    <div
      ref={containerRef}
      role="tablist"
      aria-label={ariaLabel}
      onKeyDown={(e) => arrowNav(e, true)}
      className="relative flex gap-1 overflow-x-auto shadow-[inset_0_-1px_0_var(--color-line)]"
    >
      {items.map((item, index) => {
        const active = item.value === value;
        const tabbable = active || (!hasActive && index === 0);
        return (
          <button
            key={item.value}
            ref={registerItem(item.value)}
            type="button"
            role="tab"
            id={id && tabId(id, item.value)}
            aria-controls={id && active ? `${id}-panel` : undefined}
            aria-selected={active}
            tabIndex={tabbable ? 0 : -1}
            onClick={() => {
              if (item.value !== value) onChange(item.value);
            }}
            className={`shrink-0 rounded-t-md ${items.length > MANY ? "px-3.5" : "px-5"} py-3.5 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-action/50 ${
              active ? "text-action" : "text-ink-soft hover:text-ink"
            }`}
          >
            {item.label}
            {item.count !== undefined && (
              <span
                className={`ml-1.5 rounded-full px-1.5 py-0.5 text-xs transition-colors ${
                  active
                    ? "bg-action/10 text-action"
                    : "bg-surface-muted text-ink-soft"
                }`}
              >
                {item.count}
              </span>
            )}
          </button>
        );
      })}
      <span
        aria-hidden="true"
        className={`${markerClass} pointer-events-none absolute bottom-0 left-0 h-0.5 rounded-full bg-action`}
        style={markerStyle}
      />
    </div>
  );
}

interface TabPanelProps {
  items: TabItem[];
  value: string;
  id?: string;
  className?: string;
  children: ReactNode;
}

/** The content under Tabs: a new tab's content slides in from the side of the tab you moved to. */
export function TabPanel({ items, value, id, className = "", children }: TabPanelProps) {
  const [shown, setShown] = useState(value);
  const [direction, setDirection] = useState<"left" | "right" | null>(null);
  if (value !== shown) {
    if (prefersReducedMotion()) {
      setDirection(null);
    } else {
      const order = items.map((i) => i.value);
      const nextIdx = order.indexOf(value);
      const prevIdx = order.indexOf(shown);
      setDirection(nextIdx === -1 || prevIdx === -1 ? null : nextIdx >= prevIdx ? "right" : "left");
    }
    setShown(value);
  }

  // Guarantee overflow-x-clip clears even if onAnimationEnd never fires (reduced motion, backgrounded tab, jsdom).
  useEffect(() => {
    if (!direction) return;
    const timer = window.setTimeout(() => setDirection(null), 260);
    return () => window.clearTimeout(timer);
  }, [direction, value]);

  return (
    // Clip sideways only while sliding, so menus and popovers are never cut off.
    <div className={direction ? "overflow-x-clip" : undefined}>
      <div
        key={value}
        role="tabpanel"
        id={id && `${id}-panel`}
        aria-labelledby={id && tabId(id, value)}
        onAnimationEnd={(e) => {
          if (e.target === e.currentTarget) setDirection(null);
        }}
        className={`${direction ? `slide-from-${direction}` : ""} ${className}`}
      >
        {children}
      </div>
    </div>
  );
}
