import { useId, useState, type FormEvent } from "react";
import { Filter as FilterIcon, ChevronDown, X } from "lucide-react";
import { labelClass } from "@/lib/formStyles";
import { type DocumentFilters, defaultDocumentFilters, activeFilterCount } from "@/lib/documentFilters";
import { Button, IconButton } from "@/components/ui/Button";
import { Popover } from "@/components/ui/Popover";
import { DateRangeField } from "@/components/ui/DateField";
import { SearchInput } from "@/components/ui/SearchInput";
import { Select } from "@/components/ui/Select";

const categoryOptions = [
  "All Categories",
  "Admission",
  "Identity",
  "Academic",
  "Health",
  "Other",
];
const dateRangeOptions = [
  "Any time",
  "Today",
  "Last 7 days",
  "Last 30 days",
  "This term",
  "Custom range",
];

interface Props {
  value: DocumentFilters;
  uploaders?: string[];
  onApply: (filters: DocumentFilters) => void;
}

export function FilterPopover({ value, uploaders = [], onApply }: Readonly<Props>) {
  const fieldId = useId();
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState(value);
  const extraUploader = draft.uploadedBy !== "All Users" ? [draft.uploadedBy] : [];
  const userOptions = [
    "All Users",
    ...Array.from(new Set([...uploaders, ...extraUploader].filter(Boolean))).sort(),
  ];

  const set = <K extends keyof DocumentFilters>(
    key: K,
    v: DocumentFilters[K],
  ) => setDraft((d) => ({ ...d, [key]: v }));

  const handleApply = (e?: FormEvent) => {
    e?.preventDefault();
    onApply(draft);
    setOpen(false);
  };

  const count = activeFilterCount(value);

  return (
    <Popover
      open={open}
      onClose={() => setOpen(false)}
      label="Filter documents"
      className="w-[320px]"
      trigger={
        <Button
          type="button"
          onClick={() => {
            // Seed the draft from the latest applied value each time the
            // popover opens (no effect needed — this is the only place `open`
            // transitions from false to true).
            if (!open) setDraft(value);
            setOpen((v) => !v);
          }}
        >
          <FilterIcon className="size-4" aria-hidden="true" /> Filter
          {count > 0 && (
            <span className="flex h-4 min-w-4 items-center justify-center rounded-full bg-action px-1 text-[0.625rem] font-semibold tabular-nums text-white">
              {count}
            </span>
          )}
          <ChevronDown className={`size-3.5 transition-transform ${open ? "rotate-180" : ""}`} aria-hidden="true" />
        </Button>
      }
    >
      <form onSubmit={handleApply}>
        <div className="flex items-center justify-between border-b border-line px-4 py-3">
          <h3 className="text-sm font-semibold text-ink">Filters</h3>
          <IconButton
            type="button"
            onClick={() => setOpen(false)}
            aria-label="Close"
          >
            <X className="size-4" />
          </IconButton>
        </div>

        <div className="max-h-[60vh] space-y-4 overflow-y-auto px-4 py-4">
          <div className="space-y-1.5">
            <label htmlFor={`${fieldId}-search`} className={labelClass}>Search</label>
            <SearchInput
              id={`${fieldId}-search`}
              value={draft.search}
              onChange={(v) => set("search", v)}
              placeholder="Search by document name..."
            />
          </div>

          <div className="space-y-1.5">
            <label htmlFor={`${fieldId}-category`} className={labelClass}>Category</label>
            <Select
              id={`${fieldId}-category`}
              value={draft.category}
              onChange={(v) => set("category", v)}
            >
              {categoryOptions.map((c) => (
                <option key={c}>{c}</option>
              ))}
            </Select>
          </div>

          <div className="space-y-1.5">
            <label htmlFor={`${fieldId}-uploader`} className={labelClass}>Uploaded By</label>
            <Select
              id={`${fieldId}-uploader`}
              value={draft.uploadedBy}
              onChange={(v) => set("uploadedBy", v)}
            >
              {userOptions.map((u) => (
                <option key={u}>{u}</option>
              ))}
            </Select>
          </div>

          <div className="space-y-1.5">
            <label htmlFor={`${fieldId}-range`} className={labelClass}>Date Range</label>
            <Select
              id={`${fieldId}-range`}
              value={draft.dateRange}
              onChange={(v) =>
                setDraft((d) => ({
                  ...d,
                  dateRange: v,
                  ...(v === "Custom range" ? {} : { fromDate: "", toDate: "" }),
                }))
              }
            >
              {dateRangeOptions.map((d) => (
                <option key={d}>{d}</option>
              ))}
            </Select>
            {draft.dateRange === "Custom range" && (
              <div className="pt-1">
                <DateRangeField
                  value={{ from: draft.fromDate, to: draft.toDate }}
                  onChange={({ from, to }) => setDraft((d) => ({ ...d, fromDate: from, toDate: to }))}
                />
              </div>
            )}
          </div>
        </div>

        <div className="flex items-center justify-between border-t border-line px-4 py-2.5">
          <Button
            type="button"
            onClick={() => setDraft(defaultDocumentFilters)}
            variant="ghost"
            size="sm"
          >
            Clear filters
          </Button>
          <Button type="submit" variant="primary" size="sm">
            Apply Filters
          </Button>
        </div>
      </form>
    </Popover>
  );
}
