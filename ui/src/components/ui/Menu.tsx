import {
  cloneElement,
  isValidElement,
  useCallback,
  useEffect,
  useEffectEvent,
  useId,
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
  disabled?: boolean;
  "aria-label"?: string;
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
  /** registers the active submenu's back handler for capture-phase Escape */
  subBackRef?: RefObject<(() => void) | null>;
}


const initialPill = { y: 0, h: 0, on: false, glide: false, danger: false };

function MenuList({ sections, onChoose, onBack, initialFocus, host, subBackRef }: ListProps) {
  const listRef = useRef<HTMLDivElement>(null);
  const subMenuId = useId();
  const [pill, setPill] = useState(initialPill);
  const [sub, setSub] = useState<{ key: string; label: string; items: MenuItem[]; top: number; left: number; focus: Focus; triggerEl: HTMLElement } | null>(null);
  const typed = useRef<{ text: string; at: number } | null>(null);

  const rows = () => Array.from(listRef.current?.querySelectorAll<HTMLElement>(itemSelector) ?? []);

  useLayoutEffect(() => {
    if (!subBackRef || !sub) return;
    const prev = subBackRef.current;
    subBackRef.current = () => {
      const parent = sub.triggerEl;
      setSub(null);
      parent.focus({ preventScroll: true });
    };
    return () => {
      subBackRef.current = prev;
    };
  }, [sub, subBackRef]);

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
    const y = row.top - top;
    const h = row.height;
    const danger = el.dataset.variant === "danger";
    setPill((p) => {
      const glide = p.on;
      if (p.on && p.y === y && p.h === h && p.glide === glide && p.danger === danger) return p;
      // Glide only between rows; appearing from hidden starts in place
      return { y, h, on: true, glide, danger };
    });
  };

  const openSub = (key: string, el: HTMLElement, item: MenuItem, focus: Focus) => {
    if (!host || !item.submenu || item.disabled) return;
    const row = el.getBoundingClientRect();
    const box = host.getBoundingClientRect();
    setSub({ key, label: item.label, items: item.submenu, top: row.top - box.top - 7, left: row.right - box.left + 4, focus, triggerEl: el });
  };

  const onKeyDown = (e: ReactKeyboardEvent<HTMLDivElement>) => {
    // Keys pressed inside a flyout bubble here through the portal: leave them to it
    if (!listRef.current?.contains(e.target as Node)) return;
    const items = rows();
    const i = items.indexOf(document.activeElement as HTMLElement);
    const go = (n: number) => {
      if (items.length === 0) return;
      items[(n + items.length) % items.length]?.focus();
    };
    const current = i >= 0 ? items[i] : null;

    if (e.key === "ArrowDown") go(i + 1);
    else if (e.key === "ArrowUp") go(i < 0 ? -1 : i - 1);
    else if (e.key === "Home") go(0);
    else if (e.key === "End") go(-1);
    else if (e.key === "ArrowRight" && current?.getAttribute("aria-haspopup")) current.click();
    else if ((e.key === "ArrowLeft" || e.key === "Escape") && onBack) onBack();
    else if (e.key.length === 1 && /\S/.test(e.key) && !e.ctrlKey && !e.metaKey && !e.altKey) {
      if (items.length === 0) return;
      // Type-ahead: jump to the next row starting with the typed letters
      const now = Date.now();
      const prevTyped = typed.current;
      const nextText = (prevTyped && now - prevTyped.at < 600 ? prevTyped.text : "") + e.key.toLowerCase();
      typed.current = { text: nextText, at: now };
      const start = nextText.length > 1 ? Math.max(i, 0) : i + 1;
      const order = [...items.slice(start), ...items.slice(0, start)];
      order.find((el) => el.textContent?.trim().toLowerCase().startsWith(nextText))?.focus();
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
          {section.items.map((item, itemIndex) => {
            const End = item.submenu ? ChevronRight : item.endIcon;
            const rowKey = `${si}-${itemIndex}`;
            const open = sub?.key === rowKey;
            return (
              <button
                key={`${item.label}-${itemIndex}`}
                type="button"
                role="menuitem"
                tabIndex={-1}
                disabled={item.disabled}
                data-variant={item.variant}
                aria-haspopup={item.submenu ? "menu" : undefined}
                aria-expanded={item.submenu ? open : undefined}
                aria-controls={item.submenu && open ? `${subMenuId}-${rowKey}` : undefined}
                onMouseEnter={(e) => {
                  if (item.disabled) return;
                  e.currentTarget.focus({ preventScroll: true });
                  if (item.submenu) openSub(rowKey, e.currentTarget, item, "none");
                  else setSub(null);
                }}
                onFocus={(e) => {
                  if (item.disabled) return;
                  highlight(e.currentTarget);
                  if (!item.submenu && sub) setSub(null);
                }}
                onClick={(e) => {
                  e.stopPropagation();
                  if (item.disabled) return;
                  if (item.submenu) openSub(rowKey, e.currentTarget, item, "first");
                  else onChoose(item);
                }}
                // Rows match the small button's size
                className={`relative flex h-8 w-full cursor-pointer items-center gap-1.5 rounded-md px-3 text-left text-[13px] outline-none disabled:cursor-not-allowed disabled:opacity-50 ${
                  item.variant === "danger" ? "text-brand-red" : "text-ink"
                }`}
              >
                {item.icon && <item.icon className="size-3.5 shrink-0" strokeWidth={2} aria-hidden="true" />}
                <span className="flex-1 whitespace-nowrap">{item.label}</span>
                {item.hint && <span className="pl-3 font-mono text-[11px] text-ink-soft">{item.hint}</span>}
                {End && <End className="size-3 shrink-0 text-ink-soft" aria-hidden="true" />}
              </button>
            );
          })}
        </div>
      ))}

      {sub &&
        host &&
        createPortal(
          <Flyout
            key={sub.key}
            id={`${subMenuId}-${sub.key}`}
            top={sub.top}
            left={sub.left}
            label={sub.label}
          >
            <MenuList
              sections={toSections(sub.items)}
              onChoose={onChoose}
              initialFocus={sub.focus}
              host={host}
              subBackRef={subBackRef}
              onBack={() => {
                const parent = sub.triggerEl;
                setSub(null);
                parent.focus({ preventScroll: true });
              }}
            />
          </Flyout>,
          host,
        )}
    </div>
  );
}

/** A submenu panel beside its row; moves to the left side when there is no room on the right. */
function Flyout({ id, top, left, label, children }: { id?: string; top: number; left: number; label: string; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    const el = ref.current;
    const host = el?.parentElement;
    if (!el || !host) return;
    const box = host.getBoundingClientRect();
    const nextX =
      box.left + left + el.offsetWidth > window.innerWidth - 8
        ? Math.max(-el.offsetWidth - 4, -box.left + 8)
        : left;
    const overflowY = box.top + top + el.offsetHeight - (window.innerHeight - 8);
    const nextY = overflowY > 0 ? Math.max(-box.top + 8, top - overflowY) : top;
    el.style.left = `${nextX}px`;
    el.style.top = `${nextY}px`;
    el.style.transformOrigin = nextX < 0 ? "top right" : "top left";
  }, [left, top]);

  return (
    <div
      ref={ref}
      id={id}
      role="menu"
      aria-label={label}
      style={{ position: "absolute" }}
      className={`menu-in max-h-[calc(100vh-16px)] min-w-40 overflow-y-auto p-1.5 ${panelClass}`}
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
  id?: string;
  "aria-label"?: string;
  onDismiss: (restoreFocus: boolean) => void;
  onClosed: () => void;
}

export function MenuPanel({ id, placement: requested, closing, width, sections, initialFocus, anchorRef, fit, "aria-label": ariaLabel, onDismiss, onClosed }: PanelProps) {
  const [host, setHost] = useState<HTMLDivElement | null>(null);
  const hostRef = useRef<HTMLDivElement | null>(null);
  const attachHost = useCallback((el: HTMLDivElement | null) => {
    hostRef.current = el;
    setHost(el);
    return () => {
      hostRef.current = null;
    };
  }, []);
  const subBackRef = useRef<(() => void) | null>(null);
  const placement = requested;

  // Context menus flip left or up from the pointer before first paint when they would overflow.
  // Keeping the panel visible during commit ensures child MenuList's useLayoutEffect (which runs
  // before this parent layout effect) can successfully focus the menu or its first item.
  useLayoutEffect(() => {
    const el = hostRef.current;
    if (!el) return;
    if (fit) {
      const { left, top } = requested.style as { left: number; top: number };
      const flipX = left + el.offsetWidth > window.innerWidth - 8;
      const flipY = top + el.offsetHeight > window.innerHeight - 8;
      el.style.left = `${flipX ? Math.max(8, left - el.offsetWidth) : left}px`;
      el.style.top = `${flipY ? Math.max(8, top - el.offsetHeight) : top}px`;
      el.style.transformOrigin = `${flipY ? "bottom" : "top"} ${flipX ? "right" : "left"}`;
      el.style.setProperty("--menu-dy", flipY ? "4px" : "-4px");
      return;
    }
    // Clamp non-fit dropdown menus within horizontal viewport bounds on narrow screens
    const rect = el.getBoundingClientRect();
    if (rect.left < 8) {
      el.style.right = "auto";
      el.style.left = "8px";
    } else if (rect.right > window.innerWidth - 8) {
      el.style.left = "auto";
      el.style.right = "8px";
    }
  }, [fit, requested]);
  const onOutsideEvent = useEffectEvent((target: EventTarget | null) => {
    const inside =
      target instanceof Node && Boolean(anchorRef?.current?.contains(target) || hostRef.current?.contains(target));
    if (!inside) onDismiss(false);
  });
  const onEscapeEvent = useEffectEvent(() => {
    if (subBackRef.current) subBackRef.current();
    else onDismiss(true);
  });

  useEffect(() => {
    if (closing) return;
    const onDown = (e: PointerEvent) => onOutsideEvent(e.target);
    // Capture-phase Escape closes only the submenu or menu without closing an enclosing Modal/SidePanel.
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.preventDefault();
      e.stopPropagation();
      onEscapeEvent();
    };
    const onMove = (e: Event) => onOutsideEvent(e.target);
    document.addEventListener("pointerdown", onDown);
    document.addEventListener("keydown", onKey, true);
    window.addEventListener("scroll", onMove, true);
    window.addEventListener("resize", onMove);
    return () => {
      document.removeEventListener("pointerdown", onDown);
      document.removeEventListener("keydown", onKey, true);
      window.removeEventListener("scroll", onMove, true);
      window.removeEventListener("resize", onMove);
    };
  }, [closing]);

  if (typeof document === "undefined" || !document.body) return null;

  return createPortal(
    <div
      ref={attachHost}
      style={{
        ...placement.style,
        transformOrigin: placement.origin,
        ["--menu-dy" as string]: placement.up ? "4px" : "-4px",
      }}
      // Clicks and right-clicks in the menu must not reach a table row behind it in the React tree
      onClick={(e) => e.stopPropagation()}
      onContextMenu={(e) => {
        e.preventDefault();
        e.stopPropagation();
      }}
      onKeyDown={(e) => {
        e.stopPropagation();
        if (e.key === "Tab" || e.key === "Escape") onDismiss(true);
      }}
      inert={closing}
      onAnimationEnd={(e) => e.target === e.currentTarget && !e.pseudoElement && e.animationName === "menu-out" && closing && onClosed()}
      className={`z-[70] ${closing ? "menu-out pointer-events-none" : "menu-in"}`}
    >
      <div
        id={id}
        role="menu"
        aria-label={ariaLabel}
        style={{ maxHeight: placement.style.maxHeight }}
        className={`w-max max-w-[calc(100vw-16px)] ${width} overflow-y-auto p-1.5 ${panelClass}`}
      >
        <MenuList
          sections={sections}
          initialFocus={initialFocus}
          host={host}
          subBackRef={subBackRef}
          onChoose={(item) => {
            if (closing || item.disabled) return;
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
  disabled = false,
  "aria-label": ariaLabel,
}: MenuProps) {
  const ref = useRef<HTMLSpanElement>(null);
  const menuId = useId();
  const { state, open, close, closed, reset } = useMenuState();
  const resolvedSections = toSections(items, sections);
  const triggerElement = isValidElement<Record<string, unknown>>(trigger) && typeof trigger.type !== "symbol" ? trigger : null;
  const triggerNativeDisabled = Boolean(triggerElement?.props.disabled);
  const triggerAriaDisabled = Boolean(
    triggerElement &&
      (triggerElement.props["aria-disabled"] === true || triggerElement.props["aria-disabled"] === "true"),
  );
  const effectiveDisabled = disabled || triggerNativeDisabled || triggerAriaDisabled || resolvedSections.length === 0;
  const shouldDisableTrigger = disabled || triggerNativeDisabled || resolvedSections.length === 0;
  const isOpen = Boolean(state && !state.closing);

  if (state && resolvedSections.length === 0) {
    reset();
  } else if (effectiveDisabled && isOpen) {
    close();
  }

  const show = (focus: Focus) => {
    if (effectiveDisabled || !ref.current) return;
    open(placeMenu(ref.current.getBoundingClientRect(), align), focus);
  };
  const focusTrigger = () =>
    ref.current
      ?.querySelector<HTMLElement>('button:not(:disabled), a[href], [tabindex]:not([tabindex="-1"])')
      ?.focus({ preventScroll: true });

  const button = triggerElement
    ? cloneElement(triggerElement, {
        "aria-haspopup": "menu",
        "aria-expanded": isOpen,
        "aria-controls": isOpen ? menuId : undefined,
        ...(effectiveDisabled
          ? {
              "aria-disabled": true,
              ...(shouldDisableTrigger && (triggerElement.type === "button" || typeof triggerElement.type !== "string") ? { disabled: true } : {}),
            }
          : {}),
      })
    : trigger;

  return (
    <span
      ref={ref}
      className="relative inline-block"
      onClick={(e: ReactMouseEvent) => {
        e.stopPropagation();
        if (effectiveDisabled) return;
        // A keyboard press (Enter or Space) reports no click count: start on the first row
        if (isOpen) close();
        else show(e.detail === 0 ? "first" : "list");
      }}
      onKeyDown={(e) => {
        if (effectiveDisabled || isOpen || (e.key !== "ArrowDown" && e.key !== "ArrowUp")) return;
        e.preventDefault();
        show(e.key === "ArrowDown" ? "first" : "last");
      }}
    >
      {button}
      {state && resolvedSections.length > 0 && (
        <MenuPanel
          key={state.id}
          id={menuId}
          placement={state.placement}
          closing={state.closing}
          width={width}
          sections={resolvedSections}
          initialFocus={state.focus}
          anchorRef={ref}
          aria-label={ariaLabel}
          onDismiss={(restore) => {
            if (state.closing) return;
            close();
            if (restore) focusTrigger();
          }}
          onClosed={() => closed(state.id)}
        />
      )}
    </span>
  );
}
