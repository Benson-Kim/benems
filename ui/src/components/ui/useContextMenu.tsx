import { useCallback, useState, type MouseEvent as ReactMouseEvent } from "react";
import { MenuPanel } from "./Menu";
import { toSections, useMenuState, type MenuItem, type MenuSection } from "./menuState";

/** Right-clicks on these keep the browser's own menu (open link in new tab, paste, ...). */
const nativeMenuTargets = "a[href], input, textarea, select, [contenteditable='true']";

/** A menu at the pointer on right-click, or under the focused element for the menu key: spread `openAt` as an onContextMenu handler and render `menu`; `activeKey` names the open target. */
export function useContextMenu<K = string>(width = "min-w-48") {
  const { state, open, close, closed } = useMenuState();
  const [content, setContent] = useState<{ sections: MenuSection[]; key?: K; returnTo: HTMLElement | null }>({
    sections: [],
    returnTo: null,
  });

  const openAt = useCallback(
    (e: ReactMouseEvent, menu: MenuItem[] | MenuSection[], key?: K) => {
      const target = e.target as HTMLElement;
      if (target.closest(nativeMenuTargets) || window.getSelection()?.toString()) return;
      e.preventDefault();
      e.stopPropagation();
      const fromKeyboard = e.clientX === 0 && e.clientY === 0;
      const box = (e.currentTarget as HTMLElement).getBoundingClientRect();
      const x = fromKeyboard ? box.left + 16 : e.clientX;
      const y = fromKeyboard ? box.bottom : e.clientY;
      const sections = menu.length > 0 && "items" in menu[0] ? (menu as MenuSection[]) : toSections(menu as MenuItem[]);
      const returnTo = document.activeElement instanceof HTMLElement && document.activeElement !== document.body ? document.activeElement : null;
      setContent({ sections, key, returnTo });
      open(
        { up: false, origin: "top left", style: { position: "fixed", left: x, top: y, maxHeight: window.innerHeight - 16 } },
        fromKeyboard ? "first" : "list",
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
      sections={content.sections}
      initialFocus={state.focus}
      onDismiss={(restore) => {
        close();
        if (restore) content.returnTo?.focus({ preventScroll: true });
      }}
      onClosed={closed}
    />
  );

  return { openAt, menu, activeKey: state && !state.closing ? content.key : undefined };
}
