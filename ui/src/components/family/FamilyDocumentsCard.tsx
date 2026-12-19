import { Folder, FileText, Plus } from "lucide-react";
import type { FamilyDocumentEntry } from "@/lib/familyTypes";
import { Button } from "@/components/ui/Button";

interface Props {
  documents: FamilyDocumentEntry[];
  onAddDocument: () => void;
}

export function FamilyDocumentsCard({ documents, onAddDocument }: Readonly<Props>) {
  return (
    <div className="rounded-xl border border-line bg-surface p-5">
      <div className="mb-4 flex items-center justify-between">
        <div className="flex items-center gap-2.5">
          <span className="flex size-8 items-center justify-center rounded-lg bg-action/10 text-action">
            <Folder className="size-4" />
          </span>
          <h2 className="text-base font-semibold text-ink">Family Documents</h2>
        </div>
        <div className="flex items-center gap-4">
          <a
            href="#"
            className="text-sm font-medium flex items-center rounded-lg px-4 py-2.5 bg-surface-muted text-action hover:text-action-hover"
          >
            View all documents
          </a>
          <Button
            onClick={onAddDocument} variant="primary"
          >
            <Plus className="size-4" /> Add Document
          </Button>
        </div>
      </div>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {documents.map((doc) => (
          <div
            key={doc.id}
            className="flex items-start gap-2.5 rounded-lg border border-line p-3"
          >
            <FileText className="mt-0.5 size-5 shrink-0 text-action" />
            <div className="min-w-0">
              <p className="truncate text-sm font-medium text-ink">
                {doc.name}
              </p>
              <p className="text-xs text-ink-soft">
                Uploaded on {doc.uploadedDate}
              </p>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
