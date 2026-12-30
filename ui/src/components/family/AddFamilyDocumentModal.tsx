import { useId, useState } from "react";
import {
  IdCard,
  Receipt,
  Image as ImageIcon,
  FileQuestion,
  Check,
  type LucideIcon,
} from "lucide-react";
import { Modal } from "@/components/ui/Modal";
import { AttachmentsDropzone } from "@/components/family/AttachmentsDropzone";
import { DateField } from "@/components/ui/DateField";
import { MemberSelect } from "@/components/family/MemberSelect";
import { inputClass, labelClass } from "@/lib/formStyles";
import type { FamilyMember } from "@/lib/familyTypes";
import { Button } from "@/components/ui/Button";
import { formatDate, isoOfDisplay, localTodayIso } from "@/lib/dates";

type Category = "Identity" | "Proof of Residence" | "Photo" | "Other";

interface CategoryOption {
  key: Category;
  icon: LucideIcon;
  desc: string;
}

const categoryOptions: CategoryOption[] = [
  {
    key: "Identity",
    icon: IdCard,
    desc: "Parent or guardian ID, birth certificates",
  },
  {
    key: "Proof of Residence",
    icon: Receipt,
    desc: "Utility bills, tenancy agreements",
  },
  { key: "Photo", icon: ImageIcon, desc: "Family photo or household image" },
  {
    key: "Other",
    icon: FileQuestion,
    desc: "Anything that doesn't fit the categories above",
  },
];

const steps = ["Document Type", "Upload File", "Details"];

function formatToday() {
  return formatDate(localTodayIso());
}

interface Props {
  open: boolean;
  members: FamilyMember[];
  onClose: () => void;
  onComplete: (data: {
    category: Category;
    file: File;
    documentName: string;
    relatedMember: string;
    uploadedDate: string;
  }) => void;
}

export function AddFamilyDocumentModal({
  open,
  members,
  onClose,
  onComplete,
}: Readonly<Props>) {
  const [step, setStep] = useState(1);
  const [category, setCategory] = useState<Category | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [documentName, setDocumentName] = useState("");
  const [relatedMember, setRelatedMember] = useState<FamilyMember | null>(null);
  const [uploadedDate, setUploadedDate] = useState(formatToday);
  const [isDateHeld, setIsDateHeld] = useState(false);
  const fieldId = useId();

  const [prevOpen, setPrevOpen] = useState(open);
  if (open !== prevOpen) {
    setPrevOpen(open);
    if (open) {
      setStep(1);
      setCategory(null);
      setFile(null);
      setDocumentName("");
      setRelatedMember(null);
      setUploadedDate(formatToday());
    }
  }

  if (relatedMember && !members.some((m) => m.id === relatedMember.id)) {
    setRelatedMember(null);
  }

  const detailsFilled = documentName.trim().length > 0;

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Add Family Document"
      size="lg"
      footer={null}
    >
      <div className="-mt-1 mb-5 flex items-center gap-2">
        {steps.map((label, i) => {
          const n = i + 1;
          const state = n < step ? "done" : n === step ? "active" : "upcoming";
          return (
            <div key={label} className="flex flex-1 items-center gap-2">
              <div className="flex items-center gap-2">
                <span
                  className={`flex size-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${
                    state === "done"
                      ? "bg-action text-white"
                      : state === "active"
                        ? "border-2 border-action text-action"
                        : "border border-line text-ink-soft"
                  }`}
                >
                  {state === "done" ? <Check className="size-3.5" /> : n}
                </span>
                <span
                  className={`text-sm font-medium ${state === "upcoming" ? "text-ink-soft" : "text-ink"}`}
                >
                  {label}
                </span>
              </div>
              {i < steps.length - 1 && <div className="h-px flex-1 bg-line" />}
            </div>
          );
        })}
      </div>

      {step === 1 && (
        <div className="space-y-5">
          <p className="text-sm text-ink-soft">
            Choose the type of document you're adding.
          </p>
          <div className="space-y-2.5">
            {categoryOptions.map((c) => {
              const selected = category === c.key;
              return (
                <button
                  key={c.key}
                  type="button"
                  onClick={() => setCategory(c.key)}
                  className={`relative flex w-full items-center gap-4 rounded-xl border px-4 py-3 text-left transition-colors ${
                    selected
                      ? "border-action bg-action/5"
                      : "border-line hover:bg-surface-muted"
                  }`}
                >
                  <span
                    className={`flex size-11 shrink-0 items-center justify-center rounded-lg ${
                      selected
                        ? "bg-action text-white"
                        : "bg-action/10 text-action"
                    }`}
                  >
                    <c.icon className="size-5" />
                  </span>
                  <div className="min-w-0">
                    <p className="text-sm font-semibold text-ink">{c.key}</p>
                    <p className="text-xs text-ink-soft">{c.desc}</p>
                  </div>
                  {selected && (
                    <span className="absolute right-4 top-1/2 flex size-5 -translate-y-1/2 items-center justify-center rounded-full bg-action text-white">
                      <Check className="size-3.5" />
                    </span>
                  )}
                </button>
              );
            })}
          </div>
        </div>
      )}

      {step === 2 && (
        <div className="space-y-4">
          <p className="text-sm text-ink-soft">
            Upload the file for this {category?.toLowerCase()} document.
          </p>
          <AttachmentsDropzone file={file} onFileSelect={setFile} />
        </div>
      )}

      {step === 3 && category && (
        <div className="space-y-4">
          <div className="flex items-center gap-3 rounded-lg border border-line bg-surface-muted px-4 py-3">
            <span className="flex size-9 shrink-0 items-center justify-center rounded-md bg-action/10 text-action">
              {(() => {
                const Icon = categoryOptions.find(
                  (c) => c.key === category,
                )!.icon;
                return <Icon className="size-5" />;
              })()}
            </span>
            <div className="min-w-0">
              <p className="truncate text-sm font-semibold text-ink">
                {file?.name}
              </p>
              <p className="text-xs text-ink-soft">{category} document</p>
            </div>
          </div>

          <div className="space-y-1.5">
            <label htmlFor={`${fieldId}-name`} className={labelClass}>
              Document Name <span className="text-brand-red">*</span>
            </label>
            <input
              id={`${fieldId}-name`}
              value={documentName}
              onChange={(e) => setDocumentName(e.target.value)}
              placeholder="e.g. Parent ID - Father"
              className={inputClass}
            />
          </div>

          <div className="space-y-1.5">
            <label htmlFor={`${fieldId}-member`} className={labelClass}>
              Related Family Member (Optional)
            </label>
            <MemberSelect
              id={`${fieldId}-member`}
              aria-label="Related family member"
              members={members}
              value={relatedMember}
              onChange={setRelatedMember}
              onClear={() => setRelatedMember(null)}
            />
          </div>

          <div className="space-y-1.5">
            <label htmlFor={`${fieldId}-date`} className={labelClass}>Date Uploaded</label>
            <DateField
              id={`${fieldId}-date`}
              value={isoOfDisplay(uploadedDate) ?? ""}
              max={localTodayIso()}
              onHeld={setIsDateHeld}
              onChange={(iso) => setUploadedDate(iso ? formatDate(iso) : "")}
            />
          </div>
        </div>
      )}

      <div className="mt-6 flex justify-between gap-3 border-t border-line pt-5">
        <Button
          type="button"
          variant="secondary"
          onClick={() => (step === 1 ? onClose() : setStep((s) => s - 1))}
        >
          {step === 1 ? "Cancel" : "Back"}
        </Button>

        {step < 3 ? (
          <Button
            type="button"
            variant="primary"
            disabled={step === 1 ? !category : !file}
            onClick={() => setStep((s) => s + 1)}
          >
            Continue
          </Button>
        ) : (
          <Button
            type="button"
            variant="primary"
            disabled={!detailsFilled || isDateHeld}
            onClick={() => {
              const trimmedName = documentName.trim();
              if (!category || !file || !trimmedName) return;
              const validRelated =
                relatedMember && members.some((m) => m.id === relatedMember.id)
                  ? relatedMember
                  : null;
              onComplete({
                category,
                file,
                documentName: trimmedName,
                relatedMember: validRelated
                  ? `${validRelated.name} (${validRelated.relationship})`
                  : "",
                uploadedDate: uploadedDate || formatToday(),
              });
            }}
          >
            Add Document
          </Button>
        )}
      </div>
    </Modal>
  );
}
