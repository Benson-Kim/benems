import { useCallback, type MouseEvent as ReactMouseEvent } from "react";
import { MenuPanel } from "./Menu";
import { toSections, useMenuState, type MenuItem, type MenuSection } from "./menuState";

/** Right-clicks on these keep the browser's own menu (open link in new tab, paste, ...). */
const nativeMenuTargets = "a[href], input, textarea, select";

interface ContextMenuContent<K> {
  sections: MenuSection[];
  key?: K;
  returnTo: HTMLElement | null;
}

const clamp = (value: number, min: number, max: number) => Math.min(Math.max(value, min), Math.max(min, max));

const canRestoreFocus = (el: HTMLElement | null): el is HTMLElement =>
  Boolean(
    el &&
      el.isConnected &&
      !el.hasAttribute("disabled") &&
      !el.closest("[inert], fieldset:disabled") &&
      el.getClientRects().length > 0 &&
      globalThis.getComputedStyle(el).visibility !== "hidden",
  );

/** A menu at the pointer on right-click, or under the focused element for the menu key: spread `openAt` as an onContextMenu handler and render `menu`; `activeKey` names the open target. */
export function useContextMenu<K = string>(width = "min-w-48") {
  const { state, open, close, closed } = useMenuState<ContextMenuContent<K>>();

  const openAt = useCallback(
    (e: ReactMouseEvent, menu: MenuItem[] | MenuSection[], key?: K) => {
      const target = e.target instanceof Element ? e.target : e.target instanceof Node ? e.target.parentElement : null;
      const isEditable = target instanceof HTMLElement && target.isContentEditable;
      const selection = window.getSelection();
      const hasSelectionOnTarget = Boolean(
        selection &&
          selection.toString().trim() !== "" &&
          (typeof selection.containsNode === "function" ? selection.containsNode(e.currentTarget, true) : true),
      );
      if (isEditable || target?.closest(nativeMenuTargets) || hasSelectionOnTarget) return;
      const sections =
        menu.length > 0 && "items" in menu[0]
          ? toSections(undefined, menu as MenuSection[])
          : toSections(menu as MenuItem[]);
      if (sections.length === 0) return;
      e.preventDefault();
      e.stopPropagation();
      const native = e.nativeEvent as MouseEvent & { pointerType?: string };
      const fromKeyboard = (e.clientX === 0 && e.clientY === 0) || native.pointerType === "";
      const activeEl =
        document.activeElement instanceof HTMLElement &&
        document.activeElement !== document.body &&
        document.activeElement !== document.documentElement
          ? document.activeElement
          : null;
      // Never capture an item inside an open/closing menu portal as the focus-return target;
      // fall back to a focusable currentTarget (e.g. a table row) when right-clicking from another menu.
      const active = activeEl && !activeEl.closest('[role="menu"]') ? activeEl : null;
      const fallbackTarget =
        e.currentTarget instanceof HTMLElement && e.currentTarget.tabIndex >= 0 ? e.currentTarget : null;
      const returnTo = active ?? fallbackTarget;
      const anchor = fromKeyboard && active && e.currentTarget.contains(active) ? active : (e.currentTarget as HTMLElement);
      const box = anchor.getBoundingClientRect();
      const rawX = fromKeyboard ? box.left + 16 : e.clientX;
      const rawY = fromKeyboard ? box.bottom : e.clientY;
      const x = clamp(rawX, 8, window.innerWidth - 8);
      const y = clamp(rawY, 8, window.innerHeight - 8);
      open(
        { up: false, origin: "top left", style: { position: "fixed", left: x, top: y, maxHeight: Math.max(120, window.innerHeight - 16) } },
        fromKeyboard ? "first" : "list",
        { sections, key, returnTo },
      );
    },
    [open],
  );

  const menu = state && (
    <MenuPanel
      key={state.id}
      fit
      placement={state.placement}
      closing={state.closing}
      width={width}
      sections={state.data.sections}
      initialFocus={state.focus}
      onDismiss={(restore) => {
        if (state.closing) return;
        close();
        if (restore && canRestoreFocus(state.data.returnTo)) {
          state.data.returnTo.focus({ preventScroll: true });
        }
      }}
      onClosed={() => closed(state.id)}
    />
  );

  return { openAt, menu, activeKey: state && !state.closing ? state.data.key : undefined };
}
