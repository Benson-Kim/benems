import { useState } from "react";
import {
  CheckCircle2,
  Clock,
  Flag,
  GraduationCap,
  DoorOpen,
  ArrowLeftRight,
  MinusCircle,
  type LucideIcon,
} from "lucide-react";
import { SidePanel } from "@/components/ui/SidePanel";
import { ModalButton } from "@/components/ui/Modal";
import { DateField } from "@/components/ui/DateField";
import { labelClass } from "@/lib/formStyles";
import {
  beneficiaryStatuses,
  type BeneficiaryStatus,
} from "@/lib/beneficiaryStatus";

interface StatusDetail {
  description: string;
  icon: LucideIcon;
  color: string;
}

const statusDetails: Record<BeneficiaryStatus, StatusDetail> = {
  Active: {
    description: "Student is actively enrolled and receiving support.",
    icon: CheckCircle2,
    color: "text-success",
  },
  "On Hold": {
    description: "Temporary pause in support or engagement.",
    icon: Clock,
    color: "text-warning",
  },
  "Needs Follow-up": {
    description: "Requires attention or follow-up action.",
    icon: Flag,
    color: "text-action",
  },
  "Graduated Secondary": {
    description: "Completed secondary education.",
    icon: GraduationCap,
    color: "text-violet-600",
  },
  "Awaiting Placement": {
    description: "Completed studies, awaiting placement.",
    icon: DoorOpen,
    color: "text-action",
  },
  Transferred: {
    description: "Transferred to another school or program.",
    icon: ArrowLeftRight,
    color: "text-teal-600",
  },
  Inactive: {
    description: "No longer engaged or unreachable.",
    icon: MinusCircle,
    color: "text-ink-soft",
  },
};

const statusOptions = beneficiaryStatuses.map((key) => ({
  key,
  label: key,
  ...statusDetails[key],
}));

const NOTES_LIMIT = 250;

interface Props {
  open: boolean;
  beneficiaryName: string;
  currentStatus: string;
  onClose: () => void;
  onUpdate: (status: string, effectiveDate: string, reason: string) => void;
}

export function ChangeStatusPanel({
  open,
  beneficiaryName,
  currentStatus,
  onClose,
  onUpdate,
}: Props) {
  const [selected, setSelected] = useState(currentStatus);
  const [reason, setReason] = useState("");

  // Reset the draft selection back to the live status whenever the panel closes,
  // so the next time it opens it reflects the current value (no effect needed).
  const handleClose = () => {
    setSelected(currentStatus);
    setReason("");
    onClose();
  };

  return (
    <SidePanel
      open={open}
      onClose={handleClose}
      title="Change Status"
      subtitle={`Update ${beneficiaryName}'s current status`}
      footer={
        <>
          <ModalButton variant="secondary" onClick={handleClose}>
            Cancel
          </ModalButton>
          <ModalButton
            variant="primary"
            onClick={() => onUpdate(selected, "2 May 2025", reason)}
          >
            Update Status
          </ModalButton>
        </>
      }
    >
      <div className="space-y-6">
        <div className="space-y-1.5">
          <p className={labelClass}>Select New Status</p>
          <div className="space-y-2.5">
            {statusOptions.map((opt) => {
              const isSelected = selected === opt.key;
              return (
                <button
                  key={opt.key}
                  type="button"
                  onClick={() => setSelected(opt.key)}
                  className={`flex w-full items-start gap-3 rounded-xl border px-5 py-3.5 text-left transition-colors ${
                    isSelected
                      ? "border-action bg-action/5"
                      : "border-line hover:bg-surface-muted"
                  }`}
                >
                  <span
                    className={`mt-0.5 flex size-4 shrink-0 items-center justify-center rounded-full border-2 ${
                      isSelected ? "border-action" : "border-line"
                    }`}
                  >
                    {isSelected && (
                      <span className="size-2 rounded-full bg-action" />
                    )}
                  </span>
                  <opt.icon className={`mt-0.5 size-5 shrink-0 ${opt.color}`} />
                  <div className="min-w-0">
                    <p className="font-semibold text-ink">{opt.label}</p>
                    <p className="text-sm text-ink-soft">{opt.description}</p>
                  </div>
                </button>
              );
            })}
          </div>
        </div>

        <div className="space-y-1.5">
          <label className={labelClass}>Effective Date</label>
          <DateField value="2 May 2025" />
        </div>

        <div className="space-y-1.5">
          <label className={labelClass}>Reason (Optional)</label>
          <div className="relative">
            <textarea
              value={reason}
              maxLength={NOTES_LIMIT}
              onChange={(e) => setReason(e.target.value)}
              placeholder="Add a reason for this status change..."
              rows={3}
              className="w-full resize-none rounded-lg border border-line bg-surface px-3.5 py-2.5 pb-6 text-sm text-ink placeholder:text-ink-soft focus:border-action focus:outline-none"
            />
            <span className="pointer-events-none absolute bottom-2 right-3 text-xs text-ink-soft">
              {reason.length}/{NOTES_LIMIT}
            </span>
          </div>
        </div>
      </div>
    </SidePanel>
  );
}
