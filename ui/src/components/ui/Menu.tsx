import {
  cloneElement,
  isValidElement,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type MouseEvent as ReactMouseEvent,
  type ReactNode,
  type RefObject,
} from "react";
import { createPortal } from "react-dom";
import { ChevronRight } from "lucide-react";
import { toSections, useMenuState, type Focus, type MenuItem, type MenuSection, type Placement } from "./menuState";

export type { MenuItem, MenuSection } from "./menuState";


interface MenuProps {
  trigger: ReactNode;
  items?: MenuItem[];
  sections?: MenuSection[];
  align?: "left" | "right";
  /** minimum width class; the panel grows to fit its longest row */
  width?: string;
}

const itemSelector = '[role="menuitem"]:not(:disabled)';
const panelClass = "rounded-xl border border-line bg-surface shadow-lg";


// The list of rows: a highlight pill that follows the pointer and focus,
// arrow-key movement, type-ahead, and flyout submenus.

interface ListProps {
  sections: MenuSection[];
  /** an item was chosen: close everything */
  onChoose: (item: MenuItem) => void;
  /** Escape or Left in a submenu: close just this list */
  onBack?: () => void;
  initialFocus: Focus;
  /** element the flyouts are positioned in and rendered into */
  host: HTMLElement | null;
}


function MenuList({ sections, onChoose, onBack, initialFocus, host }: ListProps) {
  const listRef = useRef<HTMLDivElement>(null);
  const [pill, setPill] = useState({ y: 0, h: 0, on: false, glide: false, danger: false });
  const [sub, setSub] = useState<{ label: string; items: MenuItem[]; top: number; left: number; focus: Focus } | null>(null);
  const typed = useRef({ text: "", at: 0 });

  const rows = () => Array.from(listRef.current?.querySelectorAll<HTMLElement>(itemSelector) ?? []);

  useLayoutEffect(() => {
    const list = listRef.current;
    if (!list || initialFocus === "none") return;
    if (initialFocus === "list") list.focus({ preventScroll: true });
    else Array.from(list.querySelectorAll<HTMLElement>(itemSelector)).at(initialFocus === "first" ? 0 : -1)?.focus({ preventScroll: true });
  }, [initialFocus]);

  // Measured from boxes, not offsetTop, which rounds to whole pixels
  const highlight = (el: HTMLElement) => {
    const row = el.getBoundingClientRect();
    const top = listRef.current?.getBoundingClientRect().top ?? row.top;
    setPill((p) => ({
      y: row.top - top,
      h: row.height,
      on: true,
      // Glide only between rows; appearing from hidden starts in place
      glide: p.on,
      danger: el.dataset.variant === "danger",
    }));
  };

  const openSub = (el: HTMLElement, item: MenuItem, focus: Focus) => {
    if (!host || !item.submenu) return;
    const row = el.getBoundingClientRect();
    const box = host.getBoundingClientRect();
    setSub({ label: item.label, items: item.submenu, top: row.top - box.top - 7, left: row.right - box.left + 10, focus });
  };

  const onKeyDown = (e: ReactKeyboardEvent<HTMLDivElement>) => {
    // Keys pressed inside a flyout bubble here through the portal: leave them to it
    if (!listRef.current?.contains(e.target as Node)) return;
    const items = rows();
    const i = items.indexOf(document.activeElement as HTMLElement);
    const go = (n: number) => items[(n + items.length) % items.length]?.focus();
    const current = i >= 0 ? items[i] : null;

    if (e.key === "ArrowDown") go(i + 1);
    else if (e.key === "ArrowUp") go(i < 0 ? -1 : i - 1);
    else if (e.key === "Home") go(0);
    else if (e.key === "End") go(-1);
    else if (e.key === "ArrowRight" && current?.getAttribute("aria-haspopup")) current.click();
    else if ((e.key === "ArrowLeft" || e.key === "Escape") && onBack) onBack();
    else if (e.key.length === 1 && /\S/.test(e.key) && !e.ctrlKey && !e.metaKey && !e.altKey) {
      // Type-ahead: jump to the next row starting with the typed letters
      const now = Date.now();
      typed.current = { text: (now - typed.current.at < 600 ? typed.current.text : "") + e.key.toLowerCase(), at: now };
      const start = typed.current.text.length > 1 ? Math.max(i, 0) : i + 1;
      const order = [...items.slice(start), ...items.slice(0, start)];
      order.find((el) => el.textContent?.trim().toLowerCase().startsWith(typed.current.text))?.focus();
    } else return;
    e.preventDefault();
    e.stopPropagation();
  };

  return (
    <div
      ref={listRef}
      tabIndex={-1}
      onKeyDown={onKeyDown}
      onMouseLeave={() => !sub && setPill((p) => ({ ...p, on: false, glide: false }))}
      className="relative outline-none"
    >
      <span
        aria-hidden
        className={`pointer-events-none absolute inset-x-0 top-0 rounded-md ${pill.danger ? "bg-brand-red/[0.07]" : "bg-line/40"} ${pill.glide ? "pill-glide" : ""}`}
        style={{
          height: pill.h,
          transform: `translateY(${pill.y}px)`,
          opacity: pill.on ? 1 : 0,
          transition: pill.glide ? undefined : "opacity 110ms ease",
        }}
      />
      {sections.map((section, si) => (
        <div key={section.label ?? si} role="group" aria-label={section.label}>
          {si > 0 && <div role="separator" className="-mx-1.5 my-1.5 h-px bg-line" />}
          {section.label && (
            <p className="px-3 pb-1 pt-1.5 text-[11px] font-semibold uppercase tracking-wide text-ink-soft">
              {section.label}
            </p>
          )}
          {section.items.map((item) => {
            const End = item.submenu ? ChevronRight : item.endIcon;
            const open = sub?.label === item.label;
            return (
              <button
                key={item.label}
                type="button"
                role="menuitem"
                tabIndex={-1}
                disabled={item.disabled}
                data-variant={item.variant}
                aria-haspopup={item.submenu ? "menu" : undefined}
                aria-expanded={item.submenu ? open : undefined}
                onMouseEnter={(e) => {
                  e.currentTarget.focus({ preventScroll: true });
                  if (item.submenu) openSub(e.currentTarget, item, "none");
                  else setSub(null);
                }}
                onFocus={(e) => {
                  highlight(e.currentTarget);
                  if (!item.submenu && sub) setSub(null);
                }}
                onClick={(e) => {
                  e.stopPropagation();
                  if (item.submenu) openSub(e.currentTarget, item, "first");
                  else onChoose(item);
                }}
                // Rows match the small button's size
                className={`relative flex h-8 w-full cursor-pointer items-center gap-1.5 rounded-md px-3 text-left text-[13px] outline-none disabled:cursor-not-allowed disabled:opacity-50 ${
                  item.variant === "danger" ? "text-brand-red" : "text-ink"
                }`}
              >
                {item.icon && <item.icon className="size-3.5 shrink-0" strokeWidth={2} />}
                <span className="flex-1 whitespace-nowrap">{item.label}</span>
                {item.hint && <span className="pl-3 font-mono text-[11px] text-ink-soft">{item.hint}</span>}
                {End && <End className="size-3 shrink-0 text-ink-soft" />}
              </button>
            );
          })}
        </div>
      ))}

      {sub &&
        host &&
        createPortal(
          <Flyout
            key={sub.label}
            top={sub.top}
            left={sub.left}
            label={sub.label}
          >
            <MenuList
              sections={toSections(sub.items)}
              onChoose={onChoose}
              initialFocus={sub.focus}
              host={host}
              onBack={() => {
                const parent = rows().find((el) => el.textContent?.trim() === sub.label);
                setSub(null);
                parent?.focus({ preventScroll: true });
              }}
            />
          </Flyout>,
          host,
        )}
    </div>
  );
}

/** A submenu panel beside its row; moves to the left side when there is no room on the right. */
function Flyout({ top, left, label, children }: { top: number; left: number; label: string; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  const [x, setX] = useState(left);

  useLayoutEffect(() => {
    const el = ref.current;
    const host = el?.parentElement;
    if (!el || !host) return;
    const box = host.getBoundingClientRect();
    if (box.left + left + el.offsetWidth > window.innerWidth - 8) setX(Math.max(-el.offsetWidth - 4, -box.left + 8));
  }, [left]);

  return (
    <div
      ref={ref}
      role="menu"
      aria-label={label}
      style={{ position: "absolute", top, left: x, transformOrigin: x < 0 ? "top right" : "top left" }}
      className={`menu-in min-w-40 p-1.5 ${panelClass}`}
    >
      {children}
    </div>
  );
}

// The floating panel shared by the dropdown and the context menu: portal,
// fixed placement, open and close animation, outside click, scroll and resize.

interface PanelProps {
  placement: Placement;
  closing: boolean;
  width: string;
  sections: MenuSection[];
  initialFocus: Focus;
  /** the trigger: clicks on it count as inside */
  anchorRef?: RefObject<HTMLElement | null>;
  /** shift the panel back inside the window once it has a size (context menus) */
  fit?: boolean;
  onDismiss: (restoreFocus: boolean) => void;
  onClosed: () => void;
}

export function MenuPanel({ placement: requested, closing, width, sections, initialFocus, anchorRef, fit, onDismiss, onClosed }: PanelProps) {
  const [host, setHost] = useState<HTMLDivElement | null>(null);
  const hostRef = useRef<HTMLDivElement | null>(null);
  const placement = requested;

  // Context menus start at the pointer, hidden, then flip left or up from it when they would overflow.
  // Set on the element directly: React leaves these alone as long as the placement prop is unchanged.
  useLayoutEffect(() => {
    const el = hostRef.current;
    if (!fit || !el) return;
    const { left, top } = requested.style as { left: number; top: number };
    const flipX = left + el.offsetWidth > window.innerWidth - 8;
    const flipY = top + el.offsetHeight > window.innerHeight - 8;
    el.style.left = `${flipX ? Math.max(8, left - el.offsetWidth) : left}px`;
    el.style.top = `${flipY ? Math.max(8, top - el.offsetHeight) : top}px`;
    el.style.transformOrigin = `${flipY ? "bottom" : "top"} ${flipX ? "right" : "left"}`;
    el.style.setProperty("--menu-dy", flipY ? "4px" : "-4px");
    el.style.visibility = "visible";
  }, [fit, host, requested]);
  const dismiss = useRef(onDismiss);
  useLayoutEffect(() => {
    dismiss.current = onDismiss;
  });

  useEffect(() => {
    if (closing) return;
    const inside = (target: EventTarget | null) =>
      target instanceof Node && Boolean(anchorRef?.current?.contains(target) || host?.contains(target));
    const onDown = (e: MouseEvent) => !inside(e.target) && dismiss.current(false);
    // Escape with focus in the menu is handled on the panel; this covers focus left elsewhere
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && !inside(document.activeElement) && dismiss.current(true);
    const onMove = (e: Event) => !inside(e.target) && dismiss.current(false);
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    window.addEventListener("scroll", onMove, true);
    window.addEventListener("resize", onMove);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
      window.removeEventListener("scroll", onMove, true);
      window.removeEventListener("resize", onMove);
    };
  }, [closing, anchorRef, host]);

  return createPortal(
    <div
      ref={(el) => {
        hostRef.current = el;
        setHost(el);
      }}
      style={{
        ...placement.style,
        transformOrigin: placement.origin,
        visibility: fit ? "hidden" : undefined,
        ["--menu-dy" as string]: placement.up ? "4px" : "-4px",
      }}
      // Clicks and right-clicks in the menu must not reach a table row behind it in the React tree
      onClick={(e) => e.stopPropagation()}
      onContextMenu={(e) => {
        e.preventDefault();
        e.stopPropagation();
      }}
      onKeyDown={(e) => {
        if (e.key === "Tab") onDismiss(true);
        else if (e.key === "Escape") {
          e.stopPropagation();
          onDismiss(true);
        }
      }}
      onAnimationEnd={(e) => e.target === e.currentTarget && closing && onClosed()}
      className={`z-[70] ${closing ? "menu-out pointer-events-none" : "menu-in"}`}
    >
      <div
        role="menu"
        style={{ maxHeight: placement.style.maxHeight }}
        className={`w-max max-w-[calc(100vw-16px)] ${width} overflow-y-auto p-1.5 ${panelClass}`}
      >
        <MenuList
          sections={sections}
          initialFocus={initialFocus}
          host={host}
          onChoose={(item) => {
            onDismiss(true);
            item.onClick?.();
          }}
        />
      </div>
    </div>,
    document.body,
  );
}


const gap = 6;
const roomToOpenDown = 320;

function placeMenu(trigger: DOMRect, align: "left" | "right"): Placement {
  const below = window.innerHeight - trigger.bottom - gap * 2;
  const above = trigger.top - gap * 2;
  const up = below < roomToOpenDown && above > below;
  return {
    up,
    origin: `${up ? "bottom" : "top"} ${align}`,
    style: {
      position: "fixed",
      ...(up ? { bottom: window.innerHeight - trigger.top + gap } : { top: trigger.bottom + gap }),
      ...(align === "right" ? { right: window.innerWidth - trigger.right } : { left: trigger.left }),
      maxHeight: Math.max(up ? above : below, 120),
    },
  };
}

export function Menu({
  trigger,
  items,
  sections,
  align = "right",
  width = "min-w-48",
}: MenuProps) {
  const ref = useRef<HTMLSpanElement>(null);
  const { state, open, close, closed } = useMenuState();
  const isOpen = Boolean(state && !state.closing);

  const show = (focus: Focus) => ref.current && open(placeMenu(ref.current.getBoundingClientRect(), align), focus);
  const focusTrigger = () => ref.current?.querySelector<HTMLElement>("button, a, [tabindex]")?.focus({ preventScroll: true });

  const button = isValidElement<Record<string, unknown>>(trigger)
    ? cloneElement(trigger, { "aria-haspopup": "menu", "aria-expanded": isOpen })
    : trigger;

  return (
    <span
      ref={ref}
      className="relative inline-block"
      onClick={(e: ReactMouseEvent) => {
        e.stopPropagation();
        // A keyboard press (Enter or Space) reports no click count: start on the first row
        if (isOpen) close();
        else show(e.detail === 0 ? "first" : "list");
      }}
      onKeyDown={(e) => {
        if (isOpen || (e.key !== "ArrowDown" && e.key !== "ArrowUp")) return;
        e.preventDefault();
        show(e.key === "ArrowDown" ? "first" : "last");
      }}
    >
      {button}
      {state && (
        <MenuPanel
          key={state.id}
          placement={state.placement}
          closing={state.closing}
          width={width}
          sections={toSections(items, sections)}
          initialFocus={state.focus}
          anchorRef={ref}
          onDismiss={(restore) => {
            close();
            if (restore) focusTrigger();
          }}
          onClosed={closed}
        />
      )}
    </span>
  );
}

