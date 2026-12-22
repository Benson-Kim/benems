import { useId, useState } from "react";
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
  const defaultMember = () =>
    members.find((m) => m.name !== currentPrimaryContact) ?? members[0] ?? null;

  const memberId = useId();
  const [selected, setSelected] = useState<FamilyMember | null>(defaultMember);

  const memberIds = members.map((m) => m.id).join(",");
  const [prevOpen, setPrevOpen] = useState(open);
  const [prevMemberIds, setPrevMemberIds] = useState(memberIds);
  const [prevPrimary, setPrevPrimary] = useState(currentPrimaryContact);
  if (open !== prevOpen || memberIds !== prevMemberIds || currentPrimaryContact !== prevPrimary) {
    const opening = open && !prevOpen;
    setPrevOpen(open);
    setPrevMemberIds(memberIds);
    setPrevPrimary(currentPrimaryContact);
    if (opening || (open && (!selected || !members.some((m) => m.id === selected.id)))) {
      setSelected(defaultMember());
    }
  }

  const isValidSelection = Boolean(
    selected &&
      members.some((m) => m.id === selected.id) &&
      selected.name !== currentPrimaryContact,
  );

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Mark Family Member as Primary Contact"
      footer={
        <>
          <Button type="button" variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            type="button"
            variant="primary"
            disabled={!open || !isValidSelection}
            onClick={() => {
              if (!open || !selected || !isValidSelection) return;
              onConfirm(selected);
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
          <label htmlFor={memberId} className="text-sm font-medium text-ink">
            Select Family Member <span className="text-brand-red">*</span>
          </label>
          <MemberSelect
            id={memberId}
            aria-label="Primary family contact"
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
