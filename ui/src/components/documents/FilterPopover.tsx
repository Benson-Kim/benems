import { useState } from "react";
import { Filter as FilterIcon, ChevronDown, Search, X } from "lucide-react";
import { inputClass, labelClass } from "@/lib/formStyles";
import { type DocumentFilters, defaultDocumentFilters, activeFilterCount } from "@/lib/documentFilters";
import { Button, IconButton } from "@/components/ui/Button";
import { Popover } from "@/components/ui/Popover";
import { DateRangeField } from "@/components/ui/DateField";
import { Select } from "@/components/ui/Select";

const categoryOptions = [
  "All Categories",
  "Admission",
  "Identity",
  "Academic",
  "Health",
  "Other",
];
const userOptions = ["All Users", "Grace Wanjiku", "Peter Kamau"];
const dateRangeOptions = [
  "Any time",
  "Today",
  "Last 7 days",
  "Last 30 days",
  "This term",
  "Custom range",
];
const expiryOptions = ["All", "Valid", "Expiring Soon", "Expired", "No Expiry"];
const fileTypeOptions = ["All Types", "PDF", "Image", "Word Document"];


interface Props {
  value: DocumentFilters;
  onApply: (filters: DocumentFilters) => void;
}

export function FilterPopover({ value, onApply }: Readonly<Props>) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState(value);
  const [advancedOpen, setAdvancedOpen] = useState(false);


  const set = <K extends keyof DocumentFilters>(
    key: K,
    v: DocumentFilters[K],
  ) => setDraft((d) => ({ ...d, [key]: v }));

  const count = activeFilterCount(value);

  return (
    <Popover
      open={open}
      onClose={() => setOpen(false)}
      label="Filter documents"
      className="w-[320px]"
      trigger={
        <Button
          onClick={() => {
            // Seed the draft from the latest applied value each time the
            // popover opens (no effect needed — this is the only place `open`
            // transitions from false to true).
            setDraft(value);
            setOpen((v) => !v);
          }}
        >
          <FilterIcon className="size-4" /> Filter
          {count > 0 && (
            <span className="flex size-4 items-center justify-center rounded-full bg-action text-[10px] font-semibold text-white">
              {count}
            </span>
          )}
          <ChevronDown className="size-3.5" />
        </Button>
      }
    >
      <div className="flex items-center justify-between border-b border-line px-4 py-3">
        <h3 className="text-sm font-semibold text-ink">Filters</h3>
        <IconButton
          onClick={() => setOpen(false)}
          aria-label="Close"
        >
          <X className="size-4" />
        </IconButton>
      </div>

      <div className="max-h-[60vh] space-y-4 overflow-y-auto px-4 py-4">
        <div className="space-y-1.5">
          <label className={labelClass}>Search</label>
          <div className="relative">
            <Search className="pointer-events-none absolute left-3 top-1/2 size-3.5 -translate-y-1/2 text-ink-soft" />
            <input
              value={draft.search}
              onChange={(e) => set("search", e.target.value)}
              placeholder="Search by document name..."
              className={`${inputClass} pl-9`}
            />
          </div>
        </div>

        <div className="space-y-1.5">
          <label className={labelClass}>Category</label>
          <Select
            value={draft.category}
            onChange={(v) => set("category", v)}
          >
            {categoryOptions.map((c) => (
              <option key={c}>{c}</option>
            ))}
          </Select>
        </div>

        <div className="space-y-1.5">
          <label className={labelClass}>Uploaded By</label>
          <Select
            value={draft.uploadedBy}
            onChange={(v) => set("uploadedBy", v)}
          >
            {userOptions.map((u) => (
              <option key={u}>{u}</option>
            ))}
          </Select>
        </div>

        <div className="space-y-1.5">
          <label className={labelClass}>Date Range</label>
          <Select
            value={draft.dateRange}
            onChange={(v) => set("dateRange", v)}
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

        <div className="border-t border-line pt-3">
          <button
            type="button"
            onClick={() => setAdvancedOpen((v) => !v)}
            className="flex w-full items-center justify-between text-xs font-semibold uppercase tracking-wide text-ink-soft hover:text-ink"
          >
            Advanced filters
            <ChevronDown
              className={`size-3.5 transition-transform ${advancedOpen ? "rotate-180" : ""}`}
            />
          </button>

          {advancedOpen && (
            <div className="mt-3 space-y-4">
              <div className="space-y-1.5">
                <label className={labelClass}>Expiry Status</label>
                <Select
                  value={draft.expiryStatus}
                  onChange={(v) => set("expiryStatus", v)}
                >
                  {expiryOptions.map((s) => (
                    <option key={s}>{s}</option>
                  ))}
                </Select>
              </div>
              <div className="space-y-1.5">
                <label className={labelClass}>File Type</label>
                <Select
                  value={draft.fileType}
                  onChange={(v) => set("fileType", v)}
                >
                  {fileTypeOptions.map((t) => (
                    <option key={t}>{t}</option>
                  ))}
                </Select>
              </div>
            </div>
          )}
        </div>
      </div>

      <div className="flex items-center justify-between border-t border-line px-4 py-2.5">
        <Button
          onClick={() => setDraft(defaultDocumentFilters)} variant="ghost" size="sm"
        >
          Clear filters
        </Button>
        <Button
          onClick={() => {
            onApply(draft);
            setOpen(false);
          }} variant="primary" size="sm"
        >
          Apply Filters
        </Button>
      </div>
    </Popover>
  );
}
