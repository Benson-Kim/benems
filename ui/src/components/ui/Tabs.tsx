import { useState, type ReactNode } from "react";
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
}

const tabId = (id: string, value: string) => `${id}-tab-${value.replace(/\s+/g, "-")}`;

export function Tabs({ items, value, onChange, id }: TabsProps) {
  const { containerRef, registerItem, markerStyle, markerClass } = useSlidingPill(value);
  return (
    <div
      ref={containerRef}
      role="tablist"
      onKeyDown={(e) => arrowNav(e, true)}
      className="relative flex gap-1 overflow-x-auto shadow-[inset_0_-1px_0_var(--color-line)]"
    >
      {items.map((item) => {
        const active = item.value === value;
        return (
          <button
            key={item.value}
            ref={registerItem(item.value)}
            type="button"
            role="tab"
            id={id && tabId(id, item.value)}
            aria-controls={id && active ? `${id}-panel` : undefined}
            aria-selected={active}
            tabIndex={active ? 0 : -1}
            onClick={() => onChange(item.value)}
            className={`shrink-0 px-5 py-3.5 text-sm font-medium transition-colors ${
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
    const order = items.map((i) => i.value);
    setDirection(order.indexOf(value) >= order.indexOf(shown) ? "right" : "left");
    setShown(value);
  }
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
