import { useState } from "react";
import { Info, CheckCircle2 } from "lucide-react";
import { Modal } from "@/components/ui/Modal";
import { MemberSelect } from "./MemberSelect";
import type { FamilyMember } from "@/lib/familyTypes";
import { Button } from "@/components/ui/Button";

interface Props {
  open: boolean;
  beneficiaryName: string;
  members: FamilyMember[];
  currentPrimaryContact: string;
  onClose: () => void;
  onConfirm: (member: FamilyMember) => void;
}

export function MarkPrimaryContactModal({
  open,
  beneficiaryName,
  members,
  currentPrimaryContact,
  onClose,
  onConfirm,
}: Readonly<Props>) {
  const [selected, setSelected] = useState<FamilyMember | null>(
    members[0] ?? null,
  );

  // Re-seed the selection whenever the modal is dismissed, by way of either path,
  // so the next time it opens it defaults sensibly again (no effect needed).
  const handleClose = () => {
    setSelected(members[0] ?? null);
    onClose();
  };

  return (
    <Modal
      open={open}
      onClose={handleClose}
      title="Mark Family Member as Primary Contact"
      footer={
        <>
          <Button variant="secondary" onClick={handleClose}>
            Cancel
          </Button>
          <Button
            variant="primary"
            disabled={!selected}
            onClick={() => {
              if (!selected) return;
              onConfirm(selected);
              setSelected(members[0] ?? null);
            }}
          >
            Mark as Primary Contact
          </Button>
        </>
      }
    >
      <div className="space-y-5">
        <div className="flex items-start gap-2.5 rounded-lg bg-action/5 px-4 py-3">
          <Info className="mt-0.5 size-4 shrink-0 text-action" />
          <p className="text-sm text-action">
            The primary contact is the main person we will reach out to
            regarding {beneficiaryName}. Only one family member can be set as
            the primary contact.
          </p>
        </div>

        <div className="space-y-1.5">
          <label className="text-sm font-medium text-ink">
            Select Family Member <span className="text-brand-red">*</span>
          </label>
          <MemberSelect
            members={members}
            value={selected}
            onChange={setSelected}
          />
        </div>

        <div className="flex items-center gap-2.5 rounded-lg bg-success/10 px-5 py-3.5 text-sm text-success">
          <CheckCircle2 className="size-4 shrink-0" />
          <span>
            Current Primary Contact:{" "}
            <strong className="font-semibold">{currentPrimaryContact}</strong>
          </span>
        </div>
      </div>
    </Modal>
  );
}
