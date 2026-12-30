import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { ChevronDown, ChevronUp, ChevronsUpDown } from "lucide-react";
import type { MenuItem } from "@/components/ui/Menu";
import { useContextMenu } from "@/components/ui/useContextMenu";
import { useFlip } from "@/components/ui/useFlip";
import { nextSort, sortRows, type SortState, type SortValue } from "@/lib/sort";

export type { SortState } from "@/lib/sort";

export interface Column<T> {
  header: string;
  accessor: (row: T) => ReactNode;
  align?: "left" | "right" | "center";
  className?: string;
  /** makes the column sortable here: the value its rows are ordered by */
  sortValue?: (row: T) => SortValue;
  /** makes the column sortable by the data source (with onSortChange): the key it gets */
  sortKey?: string;
}

interface TableProps<T> {
  columns: readonly Column<T>[];
  rows: readonly T[];
  rowKey: (row: T) => string | number;
  loading?: boolean;
  emptyMessage?: string;
  onRowClick?: (row: T) => void;
  /** actions for a row, shown on right-click (or the keyboard's menu key) */
  rowMenu?: (row: T) => MenuItem[];
  /** sorting done by the data source, for paged lists: the rows arrive in order */
  sort?: SortState | null;
  onSortChange?: (sort: SortState | null) => void;
}

const sortKeyOf = <T,>(col: Column<T>) => col.sortKey ?? col.header;
const isSortable = <T,>(col: Column<T>) => Boolean(col.sortValue || col.sortKey);
const alignClasses = { left: "", right: "text-right", center: "text-center" } as const;
const alignClass = (align: Column<unknown>["align"]) => alignClasses[align ?? "left"];
const ariaSort = { asc: "ascending", desc: "descending" } as const;
const iconClass = "size-3";
const interactiveRowTargets =
  "a, button, input, select, textarea, summary, [role='button'], [role='menuitem'], [data-row-ignore]";
const EXPAND_DURATION_MS = 440;
const SHRINK_DURATION_MS = 280;

/** The arrow beside a sortable header: which way it is sorted, or that it can be */
function SortIcon({ dir }: Readonly<{ dir: SortState["dir"] | null }>) {
  if (dir === "asc") return <ChevronUp className={iconClass} strokeWidth={2} aria-hidden />;
  if (dir === "desc") return <ChevronDown className={iconClass} strokeWidth={2} aria-hidden />;
  return (
    <ChevronsUpDown
      className={`${iconClass} opacity-40 transition-opacity group-hover/sort:opacity-80 group-focus-visible/sort:opacity-80`}
      strokeWidth={2}
      aria-hidden
    />
  );
}

/** The nearest ancestor that scrolls vertically: the shell's main, a panel body */
function scrollParent(el: HTMLElement): HTMLElement | Window {
  for (let p = el.parentElement; p; p = p.parentElement) {
    if (/(auto|scroll)/.test(getComputedStyle(p).overflowY)) return p;
  }
  return window;
}

export function Table<T>({
  columns,
  rows,
  rowKey,
  loading,
  emptyMessage = "No records found.",
  onRowClick,
  rowMenu,
  sort,
  onSortChange,
}: TableProps<T>) {
  const context = useContextMenu<string | number>();
  // Rows that replace the skeleton fade in; rows shown straight away do not
  const [hadSkeleton, setHadSkeleton] = useState(Boolean(loading));
  if (loading && !hadSkeleton) setHadSkeleton(true);

  const [ownSort, setOwnSort] = useState<SortState | null>(null);
  const sortedBySource = onSortChange !== undefined;
  const candidate = sortedBySource ? (sort ?? null) : ownSort;
  const rawActive = candidate && (candidate.dir === "asc" || candidate.dir === "desc") ? candidate : null;
  const sortValue = !sortedBySource && rawActive
    ? columns.find((c) => c.sortValue && sortKeyOf(c) === rawActive.key)?.sortValue
    : undefined;
  if (!sortedBySource && ownSort && !sortValue) {
    setOwnSort(null);
  }
  const active = sortedBySource ? rawActive : (sortValue ? rawActive : null);
  const sortDir = active?.dir;
  const shown = useMemo(() => {
    if (!sortValue || !sortDir) return rows;
    return sortRows(rows, sortValue, sortDir);
  }, [rows, sortValue, sortDir]);
  const sortBy = (key: string) => {
    const next = nextSort(active, key);
    if (sortedBySource) onSortChange(next);
    else setOwnSort(next);
  };
  const rowSignature = loading ? "" : shown.map(rowKey).join("\u0000");
  const flip = useFlip(rowSignature);

  // The header pins to the page as it scrolls. That needs the box not to be a
  // scroller itself, so it only scrolls sideways when the table is too wide.
  const boxRef = useRef<HTMLDivElement>(null);
  const tableRef = useRef<HTMLTableElement>(null);
  const animatingHeightRef = useRef(false);
  const prevHeightRef = useRef<number | null>(null);
  const prevKeysRef = useRef<Set<string> | null>(null);
  const [wide, setWide] = useState(false);

  useLayoutEffect(() => {
    const box = boxRef.current;
    const table = tableRef.current;
    if (!box || !table) return;
    const measure = () => {
      setWide(table.scrollWidth > box.clientWidth + 1);
      if (!animatingHeightRef.current) {
        prevHeightRef.current = box.getBoundingClientRect().height;
      }
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(measure);
    ro.observe(box);
    ro.observe(table);
    return () => ro.disconnect();
  }, []);

  // Elastic expand when more records are shown; crisp shrink when fewer are shown
  useLayoutEffect(() => {
    const box = boxRef.current;
    const table = tableRef.current;
    if (!box || !table) return;

    const currentKeySet = new Set(rowSignature ? rowSignature.split("\u0000") : []);
    const prevKeySet = prevKeysRef.current;
    prevKeysRef.current = currentKeySet;

    const borderY = box.offsetHeight - box.clientHeight;
    const targetHeight = table.offsetHeight + borderY;
    const fromHeight = prevHeightRef.current;

    const reducedMotion =
      typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

    if (fromHeight === null || reducedMotion || Math.abs(targetHeight - fromHeight) < 2) {
      prevHeightRef.current = targetHeight;
      return;
    }

    const growing = targetHeight > fromHeight;
    const duration = growing ? EXPAND_DURATION_MS : SHRINK_DURATION_MS;
    const easing = growing ? "cubic-bezier(0.34, 1.56, 0.64, 1)" : "cubic-bezier(0.22, 1, 0.36, 1)";

    // Stagger newly appearing rows during elastic expansion
    const enteredRowCleanups: Array<() => void> = [];
    if (growing && !loading && prevKeySet) {
      const trs = table.tBodies[0]?.querySelectorAll<HTMLTableRowElement>("tr[data-row-key]") ?? [];
      let staggerIndex = 0;
      trs.forEach((tr) => {
        const key = tr.dataset.rowKey;
        if (key && !prevKeySet.has(key)) {
          tr.style.setProperty("--row-delay", `${Math.min(staggerIndex, 8) * 18}ms`);
          tr.classList.add("table-elastic-row");
          staggerIndex += 1;
          const cleanupRow = () => {
            tr.classList.remove("table-elastic-row");
            tr.style.removeProperty("--row-delay");
            tr.removeEventListener("animationend", onAnimEnd);
            window.clearTimeout(rowTimer);
          };
          const onAnimEnd = (e: AnimationEvent) => {
            if (e.target === tr) cleanupRow();
          };
          tr.addEventListener("animationend", onAnimEnd);
          const rowTimer = window.setTimeout(cleanupRow, duration + 200);
          enteredRowCleanups.push(cleanupRow);
        }
      });
    }

    animatingHeightRef.current = true;
    box.setAttribute("data-table-motion", growing ? "expand" : "shrink");
    box.style.overflowY = "hidden";
    box.style.transition = "none";
    box.style.height = `${fromHeight}px`;
    void box.offsetHeight;
    box.style.transition = `height ${duration}ms ${easing}`;
    box.style.height = `${targetHeight}px`;

    let finished = false;
    const finish = () => {
      if (finished) return;
      finished = true;
      animatingHeightRef.current = false;
      box.style.height = "";
      box.style.transition = "";
      box.style.overflowY = "";
      box.removeAttribute("data-table-motion");
      prevHeightRef.current = box.getBoundingClientRect().height;
      box.removeEventListener("transitionend", onEnd);
      window.clearTimeout(timer);
    };
    const onEnd = (e: TransitionEvent) => {
      if (e.target === box && e.propertyName === "height") finish();
    };
    box.addEventListener("transitionend", onEnd);
    const timer = window.setTimeout(finish, duration + 80);

    return () => {
      if (!finished) {
        prevHeightRef.current = box.getBoundingClientRect().height;
        animatingHeightRef.current = false;
        box.style.transition = "";
        box.style.height = "";
        box.style.overflowY = "";
        box.removeAttribute("data-table-motion");
      }
      box.removeEventListener("transitionend", onEnd);
      window.clearTimeout(timer);
      enteredRowCleanups.forEach((fn) => fn());
    };
  }, [loading, shown.length, rowSignature]);

  // A shadow under the header only while it is pinned
  useEffect(() => {
    const box = boxRef.current;
    const table = tableRef.current;
    // the cells are what pin; the header group itself stays put
    const head = table?.tHead?.querySelector("th");
    if (!box || !table || !head) return;
    const scroller = scrollParent(box);
    // A sticky header pins inside the scroller's padding; pull it up by that
    // much so it sits flush with the top edge instead of leaving a gap
    const pin = () => {
      const pad = scroller instanceof HTMLElement ? parseFloat(getComputedStyle(scroller).paddingTop) || 0 : 0;
      box.style.setProperty("--pin-top", `${-pad}px`);
    };
    const update = () => {
      const stuck = head.getBoundingClientRect().top - table.getBoundingClientRect().top > 0.5;
      box.toggleAttribute("data-stuck", stuck);
    };
    const onResize = () => {
      pin();
      update();
    };
    pin();
    update();
    scroller.addEventListener("scroll", update, { passive: true });
    window.addEventListener("resize", onResize);
    return () => {
      scroller.removeEventListener("scroll", update);
      window.removeEventListener("resize", onResize);
      box.removeAttribute("data-stuck");
    };
  }, [wide, loading, shown.length]);

  let body: ReactNode;
  if (loading) {
    body = (
      Array.from({ length: 5 }).map((_, i) => (
        <tr key={i}>
          {columns.map((col, colIndex) => (
            <td key={`${col.header}-${colIndex}`} className="px-4 py-3">
              <div className="skeleton h-3 w-3/4 rounded" />
            </td>
          ))}
        </tr>
      ))
    );
  } else if (shown.length === 0) {
    body = (
      <tr>
        <td colSpan={Math.max(1, columns.length)} className="px-4 py-12 text-center text-xs text-ink-soft">
          {emptyMessage}
        </td>
      </tr>
    );
  } else {
    body = (
      shown.map((row) => (
        <tr
          key={rowKey(row)}
          data-row-key={String(rowKey(row))}
          ref={flip(rowKey(row))}
          tabIndex={onRowClick ? 0 : undefined}
          onClick={
            onRowClick
              ? (e) => {
                  const target = e.target as HTMLElement | null;
                  if (target?.closest(interactiveRowTargets)) return;
                  if (window.getSelection()?.toString()) return;
                  onRowClick(row);
                }
              : undefined
          }
          onKeyDown={
            onRowClick
              ? (e) => {
                  if (e.target !== e.currentTarget) return;
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    onRowClick(row);
                  }
                }
              : undefined
          }
          onContextMenu={rowMenu && ((e) => context.openAt(e, rowMenu(row), rowKey(row)))}
          className={`${onRowClick ? "cursor-pointer hover:bg-surface-muted/60 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-action" : ""} ${
            context.activeKey === rowKey(row) ? "bg-surface-muted" : ""
          }`}
        >
          {columns.map((col, colIndex) => (
            <td
              key={`${col.header}-${colIndex}`}
              className={`px-4 py-2.5 text-ink [&_button]:whitespace-nowrap [&_.text-sm:not(button)]:text-xs [&_.text-xs]:text-[0.6875rem] [&_.font-semibold]:font-medium ${alignClass(col.align)} ${col.className ?? ""}`}
            >
              {col.accessor(row)}
            </td>
          ))}
        </tr>
      ))
    );
  }

  return (
    <div
      ref={boxRef}
      className={`group/table rounded-xl border border-line bg-surface ${wide ? "overflow-x-auto" : "overflow-clip"}`}
    >
      <table ref={tableRef} className="w-full text-left text-xs">
        <thead>
          <tr>
            {columns.map((col, colIndex) => {
              const key = sortKeyOf(col);
              const sortable = sortedBySource ? isSortable(col) : Boolean(col.sortValue);
              const sorted = sortable && active?.key === key ? active.dir : null;
              return (
                <th
                  key={`${col.header}-${colIndex}`}
                  scope="col"
                  aria-sort={sortable ? (sorted && ariaSort[sorted]) || "none" : undefined}
                  className={`sticky top-[var(--pin-top,0px)] z-10 whitespace-nowrap bg-[color-mix(in_srgb,var(--color-surface-muted)_60%,var(--color-surface))] px-4 py-2 text-[0.6875rem] font-medium text-ink-soft shadow-[inset_0_-1px_0_var(--color-line)] transition-shadow group-data-[stuck]/table:shadow-[inset_0_-1px_0_var(--color-line),0_4px_6px_-4px_rgb(0_0_0/0.12)] ${alignClass(col.align)} ${col.className ?? ""}`}
                >
                  {sortable ? (
                    <button
                      type="button"
                      onClick={() => sortBy(key)}
                      className={`group/sort -mx-1 inline-flex items-center gap-1 rounded px-1 transition-colors hover:text-ink ${
                        col.align === "right" ? "flex-row-reverse" : ""
                      } ${sorted ? "text-ink" : ""}`}
                    >
                      {col.header}
                      <SortIcon dir={sorted} />
                    </button>
                  ) : (
                    col.header
                  )}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody
          key={loading ? "loading" : "rows"}
          className={`divide-y divide-line ${!loading && hadSkeleton ? "animate-content-in" : ""}`}
        >
          {body}
        </tbody>
      </table>
      {context.menu}
    </div>
  );
}
