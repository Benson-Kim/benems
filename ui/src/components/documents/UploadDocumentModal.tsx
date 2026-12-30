import { useId, useState } from "react";
import {
  GraduationCap,
  IdCard,
  Banknote,
  HeartPulse,
  FileQuestion,
  Check,
  type LucideIcon,
} from "lucide-react";
import { Modal } from "@/components/ui/Modal";
import { AttachmentsDropzone } from "@/components/family/AttachmentsDropzone";
import { DateField } from "@/components/ui/DateField";
import { inputClass, labelClass } from "@/lib/formStyles";
import { Button } from "@/components/ui/Button";
import { Select } from "@/components/ui/Select";
import { localTodayIso } from "@/lib/dates";

type Category = "Academic" | "Identity" | "Financial" | "Medical" | "Other";

interface CategoryOption {
  key: Category;
  icon: LucideIcon;
  desc: string;
}

const categoryOptions: CategoryOption[] = [
  {
    key: "Academic",
    icon: GraduationCap,
    desc: "Report cards, transcripts, certificates",
  },
  {
    key: "Identity",
    icon: IdCard,
    desc: "Birth certificate, national ID, passport",
  },
  {
    key: "Financial",
    icon: Banknote,
    desc: "Receipts, fee statements, sponsorship letters",
  },
  {
    key: "Medical",
    icon: HeartPulse,
    desc: "Medical reports, immunization records",
  },
  {
    key: "Other",
    icon: FileQuestion,
    desc: "Anything that doesn't fit the categories above",
  },
];

type Field =
  | {
      key: string;
      label: string;
      type: "select";
      options: string[];
      optional?: boolean;
    }
  | { key: string; label: string; type: "date"; optional?: boolean; notFuture?: boolean }
  | {
      key: string;
      label: string;
      type: "text";
      placeholder: string;
      optional?: boolean;
    };

const fieldsByCategory: Record<Category, Field[]> = {
  Academic: [
    {
      key: "documentType",
      label: "Document Type",
      type: "select",
      options: ["Report Card", "Certificate", "Transcript", "Admission Letter"],
    },
    {
      key: "schoolYear",
      label: "School Year",
      type: "select",
      options: Array.from({ length: Math.max(4, Number(localTodayIso().slice(0, 4)) - 2022) }, (_, i) => String(2023 + i)),
    },
    {
      key: "term",
      label: "Term",
      type: "select",
      options: ["Term 1", "Term 2", "Term 3"],
    },
  ],
  Identity: [
    {
      key: "documentType",
      label: "Document Type",
      type: "select",
      options: ["Birth Certificate", "National ID", "Passport", "Student ID"],
    },
    { key: "expiryDate", label: "Expiry Date", type: "date", optional: true },
  ],
  Financial: [
    {
      key: "documentType",
      label: "Document Type",
      type: "select",
      options: [
        "Fee Statement",
        "Receipt",
        "Sponsorship Letter",
        "Bank Statement",
      ],
    },
    { key: "issuedDate", label: "Issued Date", type: "date", optional: true, notFuture: true },
  ],
  Medical: [
    {
      key: "documentType",
      label: "Document Type",
      type: "select",
      options: ["Medical Report", "Immunization Record", "Health Certificate"],
    },
    { key: "issuedDate", label: "Issued Date", type: "date", optional: true, notFuture: true },
  ],
  Other: [
    {
      key: "documentType",
      label: "Document Type",
      type: "text",
      placeholder: "e.g. Consent Form",
    },
    {
      key: "description",
      label: "Description",
      type: "text",
      placeholder: "Brief description (optional)",
      optional: true,
    },
  ],
};

const steps = ["Document Type", "Upload File", "Details"];

interface Props {
  open: boolean;
  onClose: () => void;
  onComplete: (data: {
    category: Category;
    file: File;
    fields: Record<string, string>;
  }) => void;
}

export function UploadDocumentModal({ open, onClose, onComplete }: Readonly<Props>) {
  const fieldId = useId();
  const [step, setStep] = useState(1);
  const [category, setCategory] = useState<Category | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [fields, setFields] = useState<Record<string, string>>({});
  const [isDateHeld, setIsDateHeld] = useState(false);

  const [prevOpen, setPrevOpen] = useState(open);
  if (open !== prevOpen) {
    setPrevOpen(open);
    if (open) {
      setStep(1);
      setCategory(null);
      setFile(null);
      setFields({});
    }
  }

  const activeFields = category ? fieldsByCategory[category] : [];
  const requiredFilled = activeFields.every(
    (f) => f.optional || fields[f.key]?.trim(),
  );

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Upload Document"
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
            Choose the type of document you're uploading.
          </p>
          <div className="space-y-2.5">
            {categoryOptions.map((c) => {
              const selected = category === c.key;
              return (
                <button
                  key={c.key}
                  type="button"
                  onClick={() => { if (c.key !== category) { setCategory(c.key); setFields({}); } }}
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

          {activeFields.map((f) => (
            <div key={f.key} className="space-y-1.5">
              <label htmlFor={`${fieldId}-${f.key}`} className={labelClass}>
                {f.label}{" "}
                {!f.optional && <span className="text-brand-red">*</span>}
                {f.optional && (
                  <span className="font-normal text-ink-soft"> (Optional)</span>
                )}
              </label>
              {f.type === "select" && (
                <Select
                  id={`${fieldId}-${f.key}`}
                  value={fields[f.key] ?? ""}
                  onChange={(v) =>
                    setFields((d) => ({ ...d, [f.key]: v }))
                  }
                >
                  <option value="" disabled>
                    Select {f.label.toLowerCase()}
                  </option>
                  {f.options.map((o) => (
                    <option key={o} value={o}>
                      {o}
                    </option>
                  ))}
                </Select>
              )}
              {f.type === "date" && (
                <DateField
                  id={`${fieldId}-${f.key}`}
                  value={fields[f.key] ?? ""}
                  max={f.notFuture ? localTodayIso() : undefined}
                  onHeld={setIsDateHeld}
                  onChange={(iso) => setFields((d) => ({ ...d, [f.key]: iso }))}
                />
              )}
              {f.type === "text" && (
                <input
                  id={`${fieldId}-${f.key}`}
                  value={fields[f.key] ?? ""}
                  onChange={(e) =>
                    setFields((d) => ({ ...d, [f.key]: e.target.value }))
                  }
                  placeholder={f.placeholder}
                  className={inputClass}
                />
              )}
            </div>
          ))}
        </div>
      )}

      <div className="mt-6 flex justify-between gap-3 border-t border-line pt-5">
        <Button
          variant="secondary"
          onClick={() => (step === 1 ? onClose() : setStep((s) => s - 1))}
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
            disabled={!requiredFilled || isDateHeld}
            onClick={() => {
              if (!category || !file) return;
              onComplete({ category, file, fields });
            }}
          >
            Upload Document
          </Button>
        )}
      </div>
    </Modal>
  );
}
