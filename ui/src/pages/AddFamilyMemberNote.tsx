import { useSubmitLock } from "@/lib/useSubmitLock";
import { BeneficiaryNotFound } from "@/components/beneficiary/BeneficiaryNotFound";
import { useId, useMemo, useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { readStateRecord, readStateString } from "@/lib/routeState";
import { BeneficiaryHeader } from "@/components/beneficiary/BeneficiaryHeader";
import { MemberSelect } from "@/components/family/MemberSelect";
import { FamilyMemberSummaryCard } from "@/components/family/FamilyMemberSummaryCard";
import { AttachmentsDropzone } from "@/components/family/AttachmentsDropzone";
import {
  FollowUpReminder,
  type FollowUpReminderValue,
} from "@/components/family/FollowUpReminder";
import { DateField } from "@/components/ui/DateField";
import { InfoPanel } from "@/components/ui/InfoPanel";
import {
  useBeneficiaryHeader,
  useIsBeneficiaryArchived,
  type ResolvedBeneficiaryHeader,
} from "@/lib/beneficiaryProfileStore";
import { isServerApiMode } from "@/lib/apiMode";
import { saveFamilyNote } from "@/features/beneficiaries/familyRecords";
import { useKeyedIdempotency } from "@/lib/idempotency";
import { getFamilyState, makeId, useFamilyStoreVersion } from "@/lib/familyStore";
import { canAccessSection } from "@/lib/permissions";
import { useSignedInUser } from "@/lib/session";
import { inputClass, labelClass } from "@/lib/formStyles";
import type { FamilyMember, FamilyNoteEntry } from "@/lib/familyTypes";
import { Button } from "@/components/ui/Button";
import { TextArea } from "@/components/ui/TextArea";
import { RadioGroup } from "@/components/ui/Toggles";
import { Select } from "@/components/ui/Select";
import { formatDate, localTodayIso } from "@/lib/dates";
import { UserFacingError } from "@/lib/errors";

const visibilityOptions = [
  "Visible to School Staff",
  "Visible to All Staff",
  "Private (Admin Only)",
] as const;

const noteTypes = [
  "Family Member Note",
  "Health Update",
  "Education Update",
  "Wellbeing Note",
  "Other",
];

const emptyMembers: FamilyMember[] = [];

export function AddFamilyMemberNote() {
  useFamilyStoreVersion();
  const location = useLocation();
  const [searchParams] = useSearchParams();
  const stateMember = readStateRecord<FamilyMember>(location.state, "member");
  const beneficiaryId = searchParams.get("beneficiary")?.trim() || readStateString(location.state, "beneficiaryId");
  const headerBeneficiary = useBeneficiaryHeader(beneficiaryId);
  if (!beneficiaryId || !headerBeneficiary) return <BeneficiaryNotFound id={beneficiaryId ?? ""} />;

  const requestedMemberId = searchParams.get("member")?.trim() || stateMember?.id.trim() || undefined;
  const preselected = requestedMemberId
    ? getFamilyState(beneficiaryId).members.find((m) => m.id === requestedMemberId)
    : undefined;

  return (
    <AddFamilyMemberNoteForm
      key={`${beneficiaryId}:${preselected?.id ?? "first"}`}
      beneficiaryId={beneficiaryId}
      headerBeneficiary={headerBeneficiary}
      preselected={preselected}
    />
  );
}

function AddFamilyMemberNoteForm({
  beneficiaryId,
  headerBeneficiary,
  preselected,
}: {
  beneficiaryId: string;
  headerBeneficiary: ResolvedBeneficiaryHeader;
  preselected: FamilyMember | undefined;
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const user = useSignedInUser();
  const fieldId = useId();
  const isArchived = useIsBeneficiaryArchived(beneficiaryId);
  const backHref = `/beneficiaries/${encodeURIComponent(beneficiaryId)}?tab=family`;
  const familyMembers = useMemo(
    () =>
      canAccessSection(user, "Beneficiaries")
        ? getFamilyState(beneficiaryId).members.filter(
            (m) => m.status !== "Inactive",
          )
        : emptyMembers,
    [beneficiaryId, user],
  );

  const [selected, setSelected] = useState<FamilyMember | null>(() => {
    if (preselected) {
      const activeMatch = familyMembers.find((m) => m.id === preselected.id);
      if (activeMatch) return activeMatch;
    }
    return familyMembers[0] ?? null;
  });
  const [noteType, setNoteType] = useState(noteTypes[0]);
  const [title, setTitle] = useState("");
  const [note, setNote] = useState("");
  const [visibility, setVisibility] = useState<
    (typeof visibilityOptions)[number]
  >("Visible to School Staff");
  const [noteDate, setNoteDate] = useState(localTodayIso);
  const [attachment, setAttachment] = useState<File | null>(null);
  const [reminder, setReminder] = useState<FollowUpReminderValue>(() => ({
    enabled: false,
    date: "",
    assignee: "",
  }));
  const [error, setError] = useState<string | null>(null);

  const submitLock = useSubmitLock();
  const { keyFor } = useKeyedIdempotency();
  const [noteId] = useState(() => makeId("fn"));
  const handleSave = async (e?: FormEvent) => {
    e?.preventDefault();
    if (isArchived) {
      setError("Restore this beneficiary before adding family member notes.");
      return;
    }
    if (!selected) {
      setError("Select an active family member before saving.");
      return;
    }
    if (!note.trim()) {
      setError("Enter note details before saving.");
      return;
    }
    if (!noteDate) {
      setError("Choose a date for this note before saving.");
      return;
    }
    if (reminder.enabled && !reminder.date) {
      setError("Choose a follow-up reminder date, or turn off the reminder.");
      return;
    }
    const prefix = [selected?.name, noteType, title.trim()]
      .filter(Boolean)
      .join(" — ");
    const extras: string[] = [];
    if (attachment) extras.push(`Attachment: ${attachment.name}`);
    if (reminder.enabled && reminder.date) {
      extras.push(
        `Follow-up: ${formatDate(reminder.date)}${reminder.assignee ? ` (${reminder.assignee})` : ""}`,
      );
    }
    const body = prefix ? `${prefix}: ${note.trim()}` : note.trim();
    const fullText = extras.length > 0 ? `${body} [${extras.join(" · ")}]` : body;

    if (!submitLock.claim()) return;
    try {
      const saved: FamilyNoteEntry = {
        id: noteId,
        memberId: selected.id,
        text: fullText,
        author: user.name,
        timestamp: noteDate ? formatDate(noteDate) : formatDate(localTodayIso()),
        visibility,
        date: noteDate || undefined,
        attachmentName: attachment?.name,
        reminderDate: reminder.enabled ? reminder.date || undefined : undefined,
        reminderTo: reminder.enabled ? reminder.assignee || undefined : undefined,
      };
      await saveFamilyNote(beneficiaryId, saved, keyFor(JSON.stringify(saved)));
      void queryClient.invalidateQueries({ queryKey: ["beneficiary", beneficiaryId, "overview"] });
      void queryClient.invalidateQueries({ queryKey: ["beneficiary", beneficiaryId, "timeline"] });
      void navigate(backHref, { replace: true });
    } catch (err) {
      submitLock.release();
      setError(err instanceof UserFacingError ? err.message : "Could not save this family member note.");
    }
  };

  if (isArchived) {
    return (
      <div className="mx-auto max-w-3xl space-y-4 rounded-xl border border-line bg-surface p-6">
        <Button onClick={() => navigate(backHref)} variant="link">
          <ArrowLeft className="size-4" /> Back to Family
        </Button>
        <h1 className="text-xl font-bold text-ink">Archived beneficiary</h1>
        <p className="text-sm text-ink-soft">
          Restore this beneficiary before adding family member notes.
        </p>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <Button onClick={() => navigate(backHref)} variant="link">
        <ArrowLeft className="size-4" /> Back to Family
      </Button>

      <div>
        <h1 className="text-2xl font-bold text-ink">Add Family Member Note</h1>
        <p className="text-sm text-ink-soft">
          Add a note about a specific family member.
        </p>
      </div>

      <BeneficiaryHeader
        name={headerBeneficiary.name}
        initials={headerBeneficiary.initials}
        status={headerBeneficiary.status}
        typeBadge={headerBeneficiary.typeBadge}
        id={headerBeneficiary.id}
        info={headerBeneficiary.info}
        showActions={false}
      />

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <form noValidate onSubmit={(e) => void handleSave(e)} className="space-y-5 rounded-xl border border-line bg-surface p-4 lg:col-span-2">
          <div className="space-y-1.5">
            <span className={labelClass}>
              Select Family Member <span className="text-brand-red">*</span>
            </span>
            <MemberSelect
              aria-label="Family member"
              members={familyMembers}
              value={selected}
              onChange={(m) => {
                setSelected(m);
                if (error) setError(null);
              }}
            />
          </div>

          <h2 className="border-t border-line pt-5 text-sm font-semibold text-ink">
            Note Details
          </h2>

          <div className="space-y-1.5">
            <label htmlFor={`${fieldId}-type`} className={labelClass}>
              Note Type <span className="text-brand-red">*</span>
            </label>
            <Select id={`${fieldId}-type`} value={noteType} onChange={(v) => setNoteType(v)}>
              {noteTypes.map((t) => (
                <option key={t}>{t}</option>
              ))}
            </Select>
          </div>

          <div className="space-y-1.5">
            <label htmlFor={`${fieldId}-title`} className={labelClass}>Title (Optional)</label>
            <input
              id={`${fieldId}-title`}
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="e.g. Health Update"
              className={inputClass}
            />
          </div>

          <div className="space-y-1.5">
            <label htmlFor={`${fieldId}-note`} className={labelClass}>
              Note <span className="text-brand-red">*</span>
            </label>
            <TextArea
              id={`${fieldId}-note`}
              value={note}
              maxLength={2000}
              onChange={(e) => {
                setNote(e.target.value);
                if (error) setError(null);
              }}
              placeholder="Write your note about this family member..."
              rows={4}
            />
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <RadioGroup
              name="visibility"
              legend={
                <>
                  Visibility <span className="text-brand-red">*</span>
                </>
              }
              options={visibilityOptions}
              value={visibility}
              onChange={(v) => setVisibility(v)}
            />
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-date`} className={labelClass}>
                Date <span className="text-brand-red">*</span>
              </label>
              <DateField
                id={`${fieldId}-date`}
                value={noteDate}
                onChange={(iso) => {
                  setNoteDate(iso);
                  if (error) setError(null);
                }}
                max={localTodayIso()}
              />
            </div>
          </div>

          {!isServerApiMode && (
            <div className="space-y-1.5">
              <span className={labelClass}>Attachments (Optional)</span>
              <AttachmentsDropzone file={attachment} onFileSelect={setAttachment} />
            </div>
          )}

          {/* Nothing on the server would send the reminder */}
          {!isServerApiMode && (
            <div className="space-y-3 border-t border-line pt-5">
              <span className={labelClass}>
                Add Follow-up Reminder (Optional)
              </span>
              <FollowUpReminder
                value={reminder}
                onChange={(next) => {
                  setReminder(next);
                  if (error) setError(null);
                }}
              />
            </div>
          )}

          {error && (
            <p
              role="alert"
              className="rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger"
            >
              {error}
            </p>
          )}
          <div className="flex justify-end gap-3 border-t border-line pt-5">
            <Button type="button" variant="secondary" onClick={() => navigate(backHref)}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" disabled={submitLock.busy}>
              Save Note
            </Button>
          </div>
        </form>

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
