import { useState } from "react";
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
  return new Date().toLocaleDateString("en-GB", {
    day: "2-digit",
    month: "short",
    year: "numeric",
  });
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

  // Clear the wizard whenever it's dismissed, by way of either path,
  // so it always restarts at the first step with a fresh date next time (no effect needed).
  const reset = () => {
    setStep(1);
    setCategory(null);
    setFile(null);
    setDocumentName("");
    setRelatedMember(null);
    setUploadedDate(formatToday());
  };

  const handleClose = () => {
    reset();
    onClose();
  };

  const detailsFilled = documentName.trim().length > 0;

  return (
    <Modal
      open={open}
      onClose={handleClose}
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
                  className={`relative flex w-full items-center gap-4 rounded-xl border px-5 py-3 text-left transition-colors ${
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
                    <p className="font-semibold text-ink">{c.key}</p>
                    <p className="text-sm text-ink-soft">{c.desc}</p>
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
          <AttachmentsDropzone onFileSelect={setFile} />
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
            <label className={labelClass}>
              Document Name <span className="text-brand-red">*</span>
            </label>
            <input
              value={documentName}
              onChange={(e) => setDocumentName(e.target.value)}
              placeholder="e.g. Parent ID - Father"
              className={inputClass}
            />
          </div>

          <div className="space-y-1.5">
            <label className={labelClass}>
              Related Family Member (Optional)
            </label>
            <MemberSelect
              members={members}
              value={relatedMember}
              onChange={setRelatedMember}
            />
          </div>

          <div className="space-y-1.5">
            <label className={labelClass}>Date Uploaded</label>
            <DateField
              value={isoOfDisplay(uploadedDate) ?? ""}
              max={localTodayIso()}
              onChange={(iso) => setUploadedDate(iso ? formatDate(iso) : "")}
            />
          </div>
        </div>
      )}

      <div className="mt-6 flex justify-between gap-3 border-t border-line pt-5">
        <Button
          variant="secondary"
          onClick={() => (step === 1 ? handleClose() : setStep((s) => s - 1))}
        >
          {step === 1 ? "Cancel" : "Back"}
        </Button>

        {step < 3 ? (
          <Button
            variant="primary"
            disabled={step === 1 ? !category : !file}
            onClick={() => setStep((s) => s + 1)}
          >
            Continue
          </Button>
        ) : (
          <Button
            variant="primary"
            disabled={!detailsFilled}
            onClick={() => {
              if (!category || !file) return;
              onComplete({
                category,
                file,
                documentName,
                relatedMember: relatedMember
                  ? `${relatedMember.name} (${relatedMember.relationship})`
                  : "",
                uploadedDate,
              });
              reset();
            }}
          >
            Add Document
          </Button>
        )}
      </div>
    </Modal>
  );
}
