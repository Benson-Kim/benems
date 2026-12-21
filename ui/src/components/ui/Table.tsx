import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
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
  columns: Column<T>[];
  rows: T[];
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
  const active = sortedBySource ? (sort ?? null) : ownSort;
  const shown = useMemo(() => {
    const col = active && columns.find((c) => sortKeyOf(c) === active.key);
    if (sortedBySource || !active || !col?.sortValue) return rows;
    return sortRows(rows, col.sortValue, active.dir);
  }, [rows, columns, active, sortedBySource]);
  const sortBy = (key: string) => {
    const next = nextSort(active, key);
    if (sortedBySource) onSortChange(next);
    else setOwnSort(next);
  };
  const flip = useFlip(shown.map(rowKey).join("\u0000"));

  // The header pins to the page as it scrolls. That needs the box not to be a
  // scroller itself, so it only scrolls sideways when the table is too wide.
  const boxRef = useRef<HTMLDivElement>(null);
  const tableRef = useRef<HTMLTableElement>(null);
  const [wide, setWide] = useState(false);
  useEffect(() => {
    const box = boxRef.current;
    const table = tableRef.current;
    if (!box || !table) return;
    const measure = () => setWide(table.scrollWidth > box.clientWidth + 1);
    const ro = new ResizeObserver(measure);
    ro.observe(box);
    ro.observe(table);
    return () => ro.disconnect();
  }, []);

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
    pin();
    update();
    scroller.addEventListener("scroll", update, { passive: true });
    window.addEventListener("resize", pin);
    return () => {
      scroller.removeEventListener("scroll", update);
      window.removeEventListener("resize", pin);
    };
  }, [wide]);

  let body: ReactNode;
  if (loading) {
    body = (
      Array.from({ length: 5 }).map((_, i) => (
        <tr key={i}>
          {columns.map((col) => (
            <td key={col.header} className="px-4 py-3">
              <div className="skeleton h-3 w-3/4 rounded" />
            </td>
          ))}
        </tr>
      ))
    );
  } else if (shown.length === 0) {
    body = (
      <tr>
        <td colSpan={columns.length} className="px-4 py-12 text-center text-xs text-ink-soft">
          {emptyMessage}
        </td>
      </tr>
    );
  } else {
    body = (
      shown.map((row) => (
        <tr
          key={rowKey(row)}
          ref={flip(rowKey(row))}
          onClick={() => onRowClick?.(row)}
          onContextMenu={rowMenu && ((e) => context.openAt(e, rowMenu(row), rowKey(row)))}
          className={`${onRowClick ? "cursor-pointer hover:bg-surface-muted/60" : ""} ${
            context.activeKey === rowKey(row) ? "bg-surface-muted" : ""
          }`}
        >
          {columns.map((col) => (
            <td
              key={col.header}
              className={`px-4 py-2.5 text-ink [&_button]:whitespace-nowrap [&_.text-sm:not(button)]:text-xs [&_.text-xs]:text-[11px] [&_.font-semibold]:font-medium ${alignClass(col.align)} ${col.className ?? ""}`}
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
            {columns.map((col) => {
              const key = sortKeyOf(col);
              const sorted = isSortable(col) && active?.key === key ? active.dir : null;
              return (
                <th
                  key={col.header}
                  scope="col"
                  aria-sort={isSortable(col) ? (sorted && ariaSort[sorted]) || "none" : undefined}
                  className={`sticky top-[var(--pin-top,0px)] z-10 whitespace-nowrap bg-[color-mix(in_srgb,var(--color-surface-muted)_60%,var(--color-surface))] px-4 py-2 text-[11px] font-medium text-ink-soft shadow-[inset_0_-1px_0_var(--color-line)] transition-shadow group-data-[stuck]/table:shadow-[inset_0_-1px_0_var(--color-line),0_4px_6px_-4px_rgb(0_0_0/0.12)] ${alignClass(col.align)} ${col.className ?? ""}`}
                >
                  {isSortable(col) ? (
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
