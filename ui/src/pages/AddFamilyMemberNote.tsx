import { useState } from "react";
import { ArrowLeft } from "lucide-react";
import { useLocation, useNavigate } from "react-router-dom";
import { BeneficiaryHeader } from "@/components/beneficiary/BeneficiaryHeader";
import { MemberSelect } from "@/components/family/MemberSelect";
import { FamilyMemberSummaryCard } from "@/components/family/FamilyMemberSummaryCard";
import { AttachmentsDropzone } from "@/components/family/AttachmentsDropzone";
import { FollowUpReminder } from "@/components/family/FollowUpReminder";
import { DateField } from "@/components/ui/DateField";
import { InfoPanel } from "@/components/ui/InfoPanel";
import { ModalButton } from "@/components/ui/Modal";
import { beneficiary, familyMembers } from "@/lib/familyData";
import { inputClass, labelClass } from "@/lib/formStyles";
import type { FamilyMember } from "@/lib/familyTypes";

const noteTypes = [
  "Family Member Note",
  "Health Update",
  "Education Update",
  "Wellbeing Note",
  "Other",
];

export function AddFamilyMemberNote() {
  const navigate = useNavigate();
  const location = useLocation();
  const preselected = (location.state as { member?: FamilyMember } | null)
    ?.member;

  const [selected, setSelected] = useState<FamilyMember | null>(
    preselected ?? familyMembers[1] ?? null,
  );
  const [noteType, setNoteType] = useState(noteTypes[0]);
  const [title, setTitle] = useState("");
  const [note, setNote] = useState("");

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <button
        onClick={() => navigate("/")}
        className="inline-flex items-center gap-1.5 text-sm font-medium text-action hover:text-action-hover"
      >
        <ArrowLeft className="size-4" /> Back to Family
      </button>

      <div>
        <h1 className="text-2xl font-bold text-ink">Add Family Member Note</h1>
        <p className="text-sm text-ink-soft">
          Add a note about a specific family member.
        </p>
      </div>

      <BeneficiaryHeader
        name={beneficiary.name}
        initials={beneficiary.initials}
        status={beneficiary.status}
        typeBadge={beneficiary.typeBadge}
        id={beneficiary.id}
        info={beneficiary.info}
        showActions={false}
      />

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <div className="space-y-5 rounded-xl border border-line bg-surface p-5 lg:col-span-2">
          <div className="space-y-1.5">
            <label className={labelClass}>
              Select Family Member <span className="text-brand-red">*</span>
            </label>
            <MemberSelect
              members={familyMembers}
              value={selected}
              onChange={setSelected}
            />
          </div>

          <h2 className="border-t border-line pt-5 text-base font-semibold text-ink">
            Note Details
          </h2>

          <div className="space-y-1.5">
            <label className={labelClass}>
              Note Type <span className="text-brand-red">*</span>
            </label>
            <select
              value={noteType}
              onChange={(e) => setNoteType(e.target.value)}
              className={inputClass}
            >
              {noteTypes.map((t) => (
                <option key={t}>{t}</option>
              ))}
            </select>
          </div>

          <div className="space-y-1.5">
            <label className={labelClass}>Title (Optional)</label>
            <input
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="e.g. Health Update"
              className={inputClass}
            />
          </div>

          <div className="space-y-1.5">
            <label className={labelClass}>
              Note <span className="text-brand-red">*</span>
            </label>
            <div className="relative">
              <textarea
                value={note}
                maxLength={2000}
                onChange={(e) => setNote(e.target.value)}
                placeholder="Write your note about this family member..."
                rows={4}
                className={`${inputClass} resize-none pb-6`}
              />
              <span className="pointer-events-none absolute bottom-2 right-3 text-xs text-ink-soft">
                {note.length}/2000
              </span>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <label className={labelClass}>
                Visibility <span className="text-brand-red">*</span>
              </label>
              <select
                defaultValue="Visible to School Staff"
                className={inputClass}
              >
                <option>Visible to School Staff</option>
                <option>Visible to All Staff</option>
                <option>Private (Admin Only)</option>
              </select>
            </div>
            <div className="space-y-1.5">
              <label className={labelClass}>
                Date <span className="text-brand-red">*</span>
              </label>
              <DateField value="15 Apr 2025" />
            </div>
          </div>

          <div className="space-y-1.5">
            <label className={labelClass}>Attachments (Optional)</label>
            <AttachmentsDropzone />
          </div>

          <div className="space-y-3 border-t border-line pt-5">
            <label className={labelClass}>
              Add Follow-up Reminder (Optional)
            </label>
            <FollowUpReminder />
          </div>

          <div className="flex justify-end gap-3 border-t border-line pt-5">
            <ModalButton variant="secondary" onClick={() => navigate("/")}>
              Cancel
            </ModalButton>
            <ModalButton variant="primary" onClick={() => navigate("/")}>
              Save Note
            </ModalButton>
          </div>
        </div>

        <div className="space-y-6">
          {selected && <FamilyMemberSummaryCard member={selected} />}
          <InfoPanel title="About Member Notes">
            <p>
              Member notes help track important information about individual
              family members including their wellbeing, needs, progress, and any
              concerns.
            </p>
            <p>This information is valuable for providing targeted support.</p>
          </InfoPanel>
        </div>
      </div>
    </div>
  );
}
