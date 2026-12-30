import { useEffect, useId, useRef, useState } from "react";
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
import { DateField } from "@/components/ui/DateField";
import { labelClass } from "@/lib/formStyles";
import {
  beneficiaryStatuses,
  type BeneficiaryStatus,
} from "@/lib/beneficiaryStatus";
import { orgTodayIso } from "@/lib/dates";
import { Button } from "@/components/ui/Button";
import { TextArea } from "@/components/ui/TextArea";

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
  busy?: boolean;
  onClose: () => void;
  error?: string | null;
  /** Resolves to false when the change was refused, so that it can be sent again. */
  onUpdate: (status: string, effectiveDate: string, reason: string) => Promise<boolean>;
}

export function ChangeStatusPanel({
  open,
  beneficiaryName,
  currentStatus,
  busy = false,
  error,
  onClose,
  onUpdate,
}: Readonly<Props>) {
  const fieldId = useId();
  const submittedRef = useRef(false);
  useEffect(() => {
    submittedRef.current = false;
  }, [open]);
  const [selected, setSelected] = useState(currentStatus);
  const [effectiveDate, setEffectiveDate] = useState(() => orgTodayIso());
  const [isDateHeld, setIsDateHeld] = useState(false);
  const [reason, setReason] = useState("");

  const [prevKey, setPrevKey] = useState(`${open}:${currentStatus}`);
  const nextKey = `${open}:${currentStatus}`;
  if (nextKey !== prevKey) {
    setPrevKey(nextKey);
    if (open) {
      setSelected(currentStatus);
      setEffectiveDate(orgTodayIso());
      setReason("");
    }
  }

  return (
    <SidePanel
      open={open}
      onClose={onClose}
      title="Change Status"
      subtitle={`Update ${beneficiaryName}'s current status`}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            variant="primary"
            disabled={!open || busy || isDateHeld || selected === currentStatus}
            onClick={() => {
              if (!open || busy || submittedRef.current || selected === currentStatus) return;
              submittedRef.current = true;
              void onUpdate(selected, effectiveDate || orgTodayIso(), reason.trim()).then((saved) => {
                if (!saved) submittedRef.current = false;
              });
            }}
          >
            Update Status
          </Button>
        </>
      }
    >
      <div className="space-y-6">
        {error && <p role="alert" className="text-sm text-danger">{error}</p>}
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
                  className={`flex w-full items-start gap-3 rounded-xl border px-4 py-3 text-left transition-colors ${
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
                    <p className="text-sm font-semibold text-ink">{opt.label}</p>
                    <p className="text-xs text-ink-soft">{opt.description}</p>
                  </div>
                </button>
              );
            })}
          </div>
        </div>

        <div className="space-y-1.5">
          <label htmlFor={`${fieldId}-date`} className={labelClass}>Effective Date</label>
          <DateField
            id={`${fieldId}-date`}
            value={effectiveDate}
            onChange={setEffectiveDate}
            max={orgTodayIso()}
            onHeld={setIsDateHeld}
          />
        </div>

        <div className="space-y-1.5">
          <label htmlFor={`${fieldId}-reason`} className={labelClass}>Reason (Optional)</label>
          <TextArea
            id={`${fieldId}-reason`}
            value={reason}
            maxLength={NOTES_LIMIT}
            onChange={(e) => setReason(e.target.value)}
            placeholder="Add a reason for this status change..."
            rows={3}
          />
        </div>
      </div>
    </SidePanel>
  );
}
