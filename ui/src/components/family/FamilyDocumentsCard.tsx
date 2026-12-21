import { Folder, FileText, Plus } from "lucide-react";
import type { FamilyDocumentEntry } from "@/lib/familyTypes";
import { Button } from "@/components/ui/Button";

interface Props {
  documents: FamilyDocumentEntry[];
  onAddDocument?: () => void;
  onViewAllDocuments?: () => void;
}

export function FamilyDocumentsCard({
  documents,
  onAddDocument,
  onViewAllDocuments,
}: Readonly<Props>) {
  return (
    <div className="rounded-xl border border-line bg-surface p-4">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <span aria-hidden="true" className="flex size-8 items-center justify-center rounded-lg bg-action/10 text-action">
            <Folder className="size-4" />
          </span>
          <h2 className="text-sm font-semibold text-ink">Family Documents</h2>
        </div>
        <div className="flex items-center gap-3">
          {onViewAllDocuments && (
            <Button type="button" variant="secondary" onClick={onViewAllDocuments}>
              View all documents
            </Button>
          )}
          {onAddDocument && (
            <Button type="button" onClick={onAddDocument} variant="primary">
              <Plus className="size-4" /> Add Document
            </Button>
          )}
        </div>
      </div>
      {documents.length === 0 ? (
        <p className="rounded-lg bg-surface-muted px-4 py-6 text-center text-xs text-ink-soft">
          No family documents uploaded yet.
        </p>
      ) : (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {documents.map((doc) => {
            const meta = [doc.category, doc.relatedMember, doc.size]
              .filter(Boolean)
              .join(" · ");
            return (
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
                  {meta && (
                    <p className="mt-0.5 truncate text-xs text-ink-soft">
                      {meta}
                    </p>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
