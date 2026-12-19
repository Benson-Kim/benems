import { Folder, Upload } from "lucide-react";
import { FilterPopover } from "./FilterPopover";
import { type DocumentFilters } from "@/lib/documentFilters";

interface DocumentsHeaderProps {
  filters: DocumentFilters;
  onApplyFilters: (filters: DocumentFilters) => void;
  onUpload?: () => void;
}

export function DocumentsHeader({
  filters,
  onApplyFilters,
  onUpload,
}: DocumentsHeaderProps) {
  return (
    <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
      <div className="flex items-start gap-3">
        <span className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-action/10 text-action">
          <Folder className="size-5" />
        </span>
        <div>
          <h2 className="text-base font-semibold text-ink">All Documents</h2>
          <p className="text-sm text-ink-soft">
            View and manage all documents uploaded for this beneficiary.
          </p>
        </div>
      </div>

      <div className="flex shrink-0 items-center gap-2.5">
        <FilterPopover value={filters} onApply={onApplyFilters} />
        <button
          onClick={onUpload}
          className="flex items-center gap-1.5 rounded-lg bg-action px-5 py-3 text-sm font-medium text-white hover:bg-action-hover whitespace-nowrap disabled:cursor-not-allowed"
        >
          <Upload className="size-4" /> Upload Document
        </button>
      </div>
    </div>
  );
}
