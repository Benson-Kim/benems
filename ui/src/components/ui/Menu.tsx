import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { createPortal } from "react-dom";
import type { LucideIcon } from "lucide-react";

export interface MenuItem {
  label: string;
  icon: LucideIcon;
  onClick: () => void;
  variant?: "default" | "danger";
  /** render a divider line above this item (only used with flat `items`) */
  divider?: boolean;
  /** trailing icon, e.g. ChevronRight to indicate the item opens a flyout */
  endIcon?: LucideIcon;
}

export interface MenuSection {
  label?: string;
  items: MenuItem[];
}

interface MenuProps {
  trigger: ReactNode;
  items?: MenuItem[];
  sections?: MenuSection[];
  align?: "left" | "right";
  width?: string;
}

function MenuRow({ item, onSelect }: { item: MenuItem; onSelect: () => void }) {
  return (
    <button
      role="menuitem"
      onClick={(e) => {
        e.stopPropagation()
        onSelect();
        item.onClick();
      }}
      className={`flex w-full items-center gap-2.5 px-5 py-3.5 text-left text-sm cursor-pointer transition-colors ${
        item.variant === "danger"
          ? "text-brand-red hover:bg-brand-red/5"
          : "text-ink hover:bg-surface-muted"
      }`}
    >
      <item.icon className="size-4 shrink-0" strokeWidth={2} />
      <span className="flex-1">{item.label}</span>
      {item.endIcon && (
        <item.endIcon className="size-3.5 shrink-0 text-ink-soft" />
      )}
    </button>
  );
}

const gap = 6;
const roomToOpenDown = 320;

function placeMenu(trigger: DOMRect, align: "left" | "right"): CSSProperties {
  const below = window.innerHeight - trigger.bottom - gap * 2;
  const above = trigger.top - gap * 2;
  const up = below < roomToOpenDown && above > below;
  return {
    position: "fixed",
    ...(up ? { bottom: window.innerHeight - trigger.top + gap } : { top: trigger.bottom + gap }),
    ...(align === "right" ? { right: window.innerWidth - trigger.right } : { left: trigger.left }),
    maxHeight: Math.max(up ? above : below, 120),
  };
}

export function Menu({
  trigger,
  items,
  sections,
  align = "right",
  width = "w-56",
}: MenuProps) {
  const [place, setPlace] = useState<CSSProperties | null>(null);
  const ref = useRef<HTMLDivElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const open = place !== null;

  useEffect(() => {
    if (!open) return;
    const inside = (target: EventTarget | null) =>
      target instanceof Node && (ref.current?.contains(target) || menuRef.current?.contains(target));
    const onClick = (e: MouseEvent) => !inside(e.target) && setPlace(null);
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setPlace(null);
    const onMove = (e: Event) => !inside(e.target) && setPlace(null);
    document.addEventListener("mousedown", onClick);
    document.addEventListener("keydown", onKey);
    window.addEventListener("scroll", onMove, true);
    window.addEventListener("resize", onMove);
    return () => {
      document.removeEventListener("mousedown", onClick);
      document.removeEventListener("keydown", onKey);
      window.removeEventListener("scroll", onMove, true);
      window.removeEventListener("resize", onMove);
    };
  }, [open]);

  const close = () => setPlace(null);

  return (
    <div ref={ref} className="relative inline-block">
      <span
        onClick={(e) => {
          e.stopPropagation()
          setPlace((current) => (current || !ref.current ? null : placeMenu(ref.current.getBoundingClientRect(), align)))
        }}
      >
        {trigger}
      </span>

      {place && createPortal(
        <div
          ref={menuRef}
          role="menu"
          style={place}
          onClick={(e) => e.stopPropagation()}
          className={`z-[70] ${width} overflow-y-auto rounded-lg border border-line bg-surface py-1.5 shadow-lg`}
        >
          {sections
            ? sections.map((section, i) => (
                <div key={section.label ?? i}>
                  {i > 0 && <div className="my-1.5 border-t border-line" />}
                  {section.label && (
                    <p className="px-3.5 pb-1 pt-1.5 text-[11px] font-semibold uppercase tracking-wide text-ink-soft">
                      {section.label}
                    </p>
                  )}
                  {section.items.map((item) => (
                    <MenuRow key={item.label} item={item} onSelect={close} />
                  ))}
                </div>
              ))
            : items?.map((item) => (
                <div key={item.label}>
                  {item.divider && (
                    <div className="my-1.5 border-t border-line" />
                  )}
                  <MenuRow item={item} onSelect={close} />
                </div>
              ))}
        </div>,
        document.body,
      )}
    </div>
  );
}
