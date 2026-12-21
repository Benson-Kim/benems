import { Folder, Upload } from "lucide-react";
import { FilterPopover } from "./FilterPopover";
import { type DocumentFilters } from "@/lib/documentFilters";
import { Button } from "@/components/ui/Button";

interface DocumentsHeaderProps {
  filters: DocumentFilters;
  uploaders?: string[];
  onApplyFilters: (filters: DocumentFilters) => void;
  onUpload?: () => void;
}

export function DocumentsHeader({
  filters,
  uploaders,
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
          <h2 className="text-sm font-semibold text-ink">All Documents</h2>
          <p className="text-sm text-ink-soft">
            View and manage all documents uploaded for this beneficiary.
          </p>
        </div>
      </div>

      <div className="flex shrink-0 items-center gap-2.5">
        <FilterPopover value={filters} uploaders={uploaders} onApply={onApplyFilters} />
        {onUpload && (
          <Button
            onClick={onUpload} variant="primary"
          >
            <Upload className="size-4" /> Upload Document
          </Button>
        )}
      </div>
    </div>
  );
}
