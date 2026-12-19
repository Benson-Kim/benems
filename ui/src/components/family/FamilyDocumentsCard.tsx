import { Folder, FileText, Plus } from "lucide-react";
import type { FamilyDocumentEntry } from "@/lib/familyTypes";

interface Props {
  documents: FamilyDocumentEntry[];
  onAddDocument: () => void;
}

export function FamilyDocumentsCard({ documents, onAddDocument }: Props) {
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
          <button
            onClick={onAddDocument}
            className="flex items-center gap-1.5 rounded-lg bg-action px-4 py-2.5 text-sm font-medium text-white cursor-pointer hover:bg-action-hover"
          >
            <Plus className="size-4" /> Add Document
          </button>
        </div>
      </div>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {documents.map((doc) => (
          <div
            key={doc.id}
            className="flex items-start gap-2.5 rounded-lg border border-line p-3"
          >
            <FileText className="mt-0.5 size-5 shrink-0 text-brand-red" />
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
