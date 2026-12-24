import { useSubmitLock } from "@/lib/useSubmitLock";
import { BeneficiaryNotFound } from "@/components/beneficiary/BeneficiaryNotFound";
import { useId, useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { readStateRecord, readStateString } from "@/lib/routeState";
import { BeneficiaryHeader } from "@/components/beneficiary/BeneficiaryHeader";
import { FamilyOverviewCard } from "@/components/family/FamilyOverviewCard";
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
import { getFamilyState, makeId, useFamilyOverview, useFamilyStoreVersion } from "@/lib/familyStore";
import type { FamilyNoteEntry } from "@/lib/familyTypes";
import { useSignedInUser } from "@/lib/session";
import { inputClass, labelClass } from "@/lib/formStyles";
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
  "General Family Note",
  "Financial Update",
  "Health Update",
  "Behavioral Note",
  "Other",
];

export function AddFamilyNote() {
  useFamilyStoreVersion();
  const location = useLocation();
  const [searchParams] = useSearchParams();
  const stateNote = readStateRecord<FamilyNoteEntry>(location.state, "note");
  const beneficiaryId = searchParams.get("beneficiary")?.trim() || readStateString(location.state, "beneficiaryId");
  const headerBeneficiary = useBeneficiaryHeader(beneficiaryId);
  if (!beneficiaryId || !headerBeneficiary) return <BeneficiaryNotFound id={beneficiaryId ?? ""} />;

  const requestedNoteId = searchParams.get("note")?.trim() || stateNote?.id.trim() || null;
  // The server keeps notes as they were written, so there is nothing to edit there
  const editingNote = requestedNoteId && !isServerApiMode
    ? (getFamilyState(beneficiaryId).notes.find((n) => n.id === requestedNoteId) ?? null)
    : null;

  return (
    <AddFamilyNoteForm
      key={`${beneficiaryId}:${editingNote?.id ?? "new"}`}
      beneficiaryId={beneficiaryId}
      headerBeneficiary={headerBeneficiary}
      editingNote={editingNote}
    />
  );
}

function AddFamilyNoteForm({
  beneficiaryId,
  headerBeneficiary,
  editingNote,
}: {
  beneficiaryId: string;
  headerBeneficiary: ResolvedBeneficiaryHeader;
  editingNote: FamilyNoteEntry | null;
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const user = useSignedInUser();
  const fieldId = useId();
  const isArchived = useIsBeneficiaryArchived(beneficiaryId);
  const liveOverview = useFamilyOverview(beneficiaryId);

  const backHref = `/beneficiaries/${encodeURIComponent(beneficiaryId)}?tab=family`;

  const [noteType, setNoteType] = useState(noteTypes[0]);
  const [title, setTitle] = useState("");
  const [note, setNote] = useState(editingNote?.text ?? "");
  const [visibility, setVisibility] = useState<
    (typeof visibilityOptions)[number]
  >(
    (editingNote?.visibility as (typeof visibilityOptions)[number]) ||
      "Visible to School Staff",
  );
  const [noteDate, setNoteDate] = useState(
    () => editingNote?.date ?? localTodayIso(),
  );
  const [attachment, setAttachment] = useState<File | null>(null);
  const [reminder, setReminder] = useState<FollowUpReminderValue>(() => ({
    enabled: Boolean(editingNote?.reminderDate),
    date: editingNote?.reminderDate ?? "",
    assignee: editingNote?.reminderTo ?? "",
  }));
  const [error, setError] = useState<string | null>(null);

  const submitLock = useSubmitLock();
  const { keyFor } = useKeyedIdempotency();
  const [noteId] = useState(() => editingNote?.id ?? makeId("fn"));
  const handleSave = async (e?: FormEvent) => {
    e?.preventDefault();
    if (isArchived) {
      setError("Restore this beneficiary before adding or editing family notes.");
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
    const baseText = editingNote
      ? note.trim()
      : title.trim()
        ? `${noteType} — ${title.trim()}: ${note.trim()}`
        : `${noteType}: ${note.trim()}`;
    const extras: string[] = [];
    const attachmentName = attachment?.name ?? editingNote?.attachmentName;
    if (attachment) extras.push(`Attachment: ${attachment.name}`);
    if (reminder.enabled && reminder.date) {
      extras.push(
        `Follow-up: ${formatDate(reminder.date)}${reminder.assignee ? ` (${reminder.assignee})` : ""}`,
      );
    }
    const text =
      !editingNote && extras.length > 0
        ? `${baseText} [${extras.join(" · ")}]`
        : baseText;

    if (!submitLock.claim()) return;
    try {
      const saved: FamilyNoteEntry = {
        id: noteId,
        text,
        author: editingNote?.author ?? user.name,
        timestamp: noteDate ? formatDate(noteDate) : formatDate(localTodayIso()),
        visibility,
        date: noteDate || undefined,
        attachmentName,
        reminderDate: reminder.enabled ? reminder.date || undefined : undefined,
        reminderTo: reminder.enabled ? reminder.assignee || undefined : undefined,
      };
      await saveFamilyNote(beneficiaryId, saved, keyFor(JSON.stringify(saved)));
      void queryClient.invalidateQueries({ queryKey: ["beneficiary", beneficiaryId, "overview"] });
      void queryClient.invalidateQueries({ queryKey: ["beneficiary", beneficiaryId, "timeline"] });
      void navigate(backHref, { replace: true });
    } catch (err) {
      submitLock.release();
      setError(err instanceof UserFacingError ? err.message : "Could not save this family note.");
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
          Restore this beneficiary before adding or editing family notes.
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
        <h1 className="text-2xl font-bold text-ink">
          {editingNote ? "Edit Family Note" : "Add Family Note"}
        </h1>
        <p className="text-sm text-ink-soft">
          Add a general note about the family.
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
          <h2 className="text-sm font-semibold text-ink">Note Details</h2>

          {!editingNote && (
            <>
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
                  placeholder="e.g. Update on Family Situation"
                  className={inputClass}
                />
              </div>
            </>
          )}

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
              placeholder="Write your note here..."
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
          <FamilyOverviewCard data={liveOverview} />
          <InfoPanel title="About Family Notes">
            <p>
              Family notes capture important information about the household
              environment, challenges, and other general observations.
            </p>
            <p>
              These notes help provide better support and track changes over
              time.
            </p>
          </InfoPanel>
        </div>
      </div>
    </div>
  );
}
