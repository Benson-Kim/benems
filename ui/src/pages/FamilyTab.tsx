import { useMemo, useState } from "react";
import { ReasonModal } from "@/components/ui/RecordActions";
import { useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { FamilyOverviewCard } from "@/components/family/FamilyOverviewCard";
import { FamilyMembersCard } from "@/components/family/FamilyMembersCard";
import { FamilyNotesCard } from "@/components/family/FamilyNotesCard";
import { FamilyDocumentsCard } from "@/components/family/FamilyDocumentsCard";
import { AddFamilyDocumentModal } from "@/components/family/AddFamilyDocumentModal";
import { MarkPrimaryContactModal } from "@/components/family/MarkPrimaryContactModal";
import { DeactivateMemberModal } from "@/components/family/DeactivateMemberModal";
import { DeleteMemberModal } from "@/components/family/DeleteMemberModal";
import { FamilyMemberSummaryCard } from "@/components/family/FamilyMemberSummaryCard";
import { SidePanel } from "@/components/ui/SidePanel";
import { useKept } from "@/components/ui/usePresence";
import { Button } from "@/components/ui/Button";
import { mayArchiveEntry } from "@/features/beneficiaries/entryAccess";
import { useKeyedIdempotency } from "@/lib/idempotency";
import { UserFacingError } from "@/lib/errors";
import { isServerApiMode } from "@/lib/apiMode";
import { beneficiaryContext, keepsProfileExtras } from "@/lib/beneficiaryProfileStore";
import {
  choosePrimaryContact,
  deactivateMember,
  reactivateMember,
  removeFamilyNote,
} from "@/features/beneficiaries/familyRecords";
import {
  addFamilyDocument,
  getFamilyState,
  useFamilyOverview,
  makeId,
  removeFamilyMember,
  useFamilyStoreVersion,
} from "@/lib/familyStore";
import { can } from "@/lib/permissions";
import { useSignedInUser } from "@/lib/session";
import type { FamilyMember, FamilyNoteEntry } from "@/lib/familyTypes";

export function FamilyTab({
  beneficiaryId,
  beneficiaryName,
  readOnly = false,
  onViewAllDocuments,
}: {
  beneficiaryId: string;
  beneficiaryName: string;
  readOnly?: boolean;
  onViewAllDocuments?: () => void;
}) {
  const familyStoreVersion = useFamilyStoreVersion();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const user = useSignedInUser();
  const scope = beneficiaryContext(beneficiaryId);
  const canEdit = !readOnly && can(user, "beneficiary.edit", scope);
  const canNote = !readOnly && can(user, "beneficiary.note", scope);
  const canRemoveNotes = isServerApiMode ? canNote : canEdit;
  const { sendOnce } = useKeyedIdempotency();

  const familyState = useMemo(() => {
    void familyStoreVersion;
    void user;
    return getFamilyState(beneficiaryId);
  }, [beneficiaryId, familyStoreVersion, user]);
  const [primaryModalOpen, setPrimaryModalOpen] = useState(false);
  const [addDocumentOpen, setAddDocumentOpen] = useState(false);
  const [deactivateTarget, setDeactivateTarget] = useState<FamilyMember | null>(
    null,
  );
  const [deleteTarget, setDeleteTarget] = useState<FamilyMember | null>(null);
  const [archiveNote, setArchiveNote] = useState<FamilyNoteEntry | null>(null);
  const [saving, setSaving] = useState(false);
  const [detailTarget, setDetailTarget] = useState<FamilyMember | null>(null);
  const keptDetailTarget = useKept(detailTarget);
  const [actionError, setActionError] = useState<string | null>(null);

  const [prevBeneficiaryId, setPrevBeneficiaryId] = useState(beneficiaryId);
  if (beneficiaryId !== prevBeneficiaryId) {
    setPrevBeneficiaryId(beneficiaryId);
    setPrimaryModalOpen(false);
    setAddDocumentOpen(false);
    setDeactivateTarget(null);
    setDeleteTarget(null);
    setDetailTarget(null);
    setArchiveNote(null);
    setActionError(null);
  }

  const { members, notes, documents, primaryContact } = familyState;
  const activeMembers = useMemo(
    () => members.filter((m) => m.status !== "Inactive"),
    [members],
  );
  const inactiveMembers = members.filter((m) => m.status === "Inactive");
  const beneficiaryQuery = beneficiaryId
    ? `?beneficiary=${encodeURIComponent(beneficiaryId)}`
    : "";
  const liveOverview = useFamilyOverview(beneficiaryId);

  const runFamilyMutation = async (fn: () => unknown, fallback: string): Promise<boolean> => {
    if (saving) return false;
    setActionError(null);
    setSaving(true);
    try {
      await fn();
      if (beneficiaryId) {
        void queryClient.invalidateQueries({ queryKey: ["beneficiary", beneficiaryId, "overview"] });
        void queryClient.invalidateQueries({ queryKey: ["beneficiary", beneficiaryId, "timeline"] });
      }
      return true;
    } catch (err) {
      setActionError(err instanceof UserFacingError ? err.message : fallback);
      return false;
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
      {actionError && (
        <p role="alert" className="rounded-lg bg-danger/10 px-3.5 py-2.5 text-sm text-danger lg:col-span-3">
          {actionError}
        </p>
      )}
      <FamilyOverviewCard data={liveOverview} />
      <div className="space-y-6 lg:col-span-2">
        <FamilyNotesCard
          notes={notes}
          onAddNote={canNote ? () => navigate(`/family/note${beneficiaryQuery}`, { state: { beneficiaryId } }) : undefined}
          onEditNote={canEdit && keepsProfileExtras ? (n) => navigate(`/family/note${beneficiaryQuery ? `${beneficiaryQuery}&note=${encodeURIComponent(n.id)}` : `?note=${encodeURIComponent(n.id)}`}`, { state: { note: n, beneficiaryId } }) : undefined}
          deleteLabel={isServerApiMode ? "Archive Note" : undefined}
          canDeleteNote={(n) => mayArchiveEntry(user, n)}
          onDeleteNote={canRemoveNotes ? (n) => {
            if (isServerApiMode) setArchiveNote(n);
            else void runFamilyMutation(() => removeFamilyNote(beneficiaryId, n, ""), "Could not delete this family note.");
          } : undefined}
        />
      </div>

      <div className="space-y-4 lg:col-span-3">
        <FamilyMembersCard
          key={beneficiaryId}
          members={activeMembers}
          primaryContact={primaryContact}
          onAddMember={canEdit ? () => navigate(`/family/member/new${beneficiaryQuery}`, { state: { beneficiaryId } }) : undefined}
          onViewDetails={(m) => setDetailTarget(m)}
          onEdit={canEdit ? (m) => navigate(`/family/member/edit${beneficiaryQuery ? `${beneficiaryQuery}&member=${encodeURIComponent(m.id)}` : `?member=${encodeURIComponent(m.id)}`}`, { state: { member: m, beneficiaryId } }) : undefined}
          onAddNote={canNote ? (m) => navigate(`/family/member-note${beneficiaryQuery ? `${beneficiaryQuery}&member=${encodeURIComponent(m.id)}` : `?member=${encodeURIComponent(m.id)}`}`, { state: { member: m, beneficiaryId } }) : undefined}
          onMarkPrimary={canEdit ? () => setPrimaryModalOpen(true) : undefined}
          onDeactivate={canEdit ? (m) => { setActionError(null); setDeactivateTarget(m); } : undefined}
          onDelete={canEdit && keepsProfileExtras ? (m) => setDeleteTarget(m) : undefined}
        />

        {inactiveMembers.length > 0 && (
          <div className="rounded-xl border border-line bg-surface p-4">
            <h3 className="text-sm font-semibold text-ink">
              Inactive family members ({inactiveMembers.length})
            </h3>
            <p className="mt-0.5 text-xs text-ink-soft">
              Hidden from active primary contact lists; historical details remain preserved.
            </p>
            <ul className="mt-3 divide-y divide-line">
              {inactiveMembers.map((m) => (
                <li
                  key={m.id}
                  className="flex flex-wrap items-center justify-between gap-3 py-2.5 text-sm"
                >
                  <div>
                    <p className="font-medium text-ink">
                      {m.name}{" "}
                      <span className="text-xs font-normal text-ink-soft">
                        ({m.relationship})
                      </span>
                    </p>
                    {m.deactivationReason && (
                      <p className="text-xs text-ink-soft">
                        Reason: {m.deactivationReason}
                        {m.deactivationNotes ? ` — ${m.deactivationNotes}` : ""}
                      </p>
                    )}
                  </div>
                  <div className="flex items-center gap-2">
                    <Button size="sm" onClick={() => setDetailTarget(m)}>
                      View
                    </Button>
                    {canEdit && (
                      <Button
                        size="sm"
                        variant="secondary"
                        disabled={saving}
                        onClick={() =>
                          void runFamilyMutation(
                            () => sendOnce(["restore", m.id, m.version], (key) => reactivateMember(beneficiaryId, m, key)),
                            "Could not reactivate this family member.",
                          )
                        }
                      >
                        Reactivate
                      </Button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>

      {keepsProfileExtras && (
        <div className="lg:col-span-3">
          <FamilyDocumentsCard
            documents={documents}
            onAddDocument={canEdit ? () => setAddDocumentOpen(true) : undefined}
            onViewAllDocuments={onViewAllDocuments}
          />
        </div>
      )}

      <MarkPrimaryContactModal
        open={primaryModalOpen}
        beneficiaryName={beneficiaryName}
        members={activeMembers}
        currentPrimaryContact={primaryContact}
        onClose={() => setPrimaryModalOpen(false)}
        onConfirm={(m) => {
          if (canEdit) {
            void runFamilyMutation(
              () => sendOnce(["primary", m.id, m.version], (key) => choosePrimaryContact(beneficiaryId, m, key)),
              "Could not update the primary family contact.",
            );
          }
          setPrimaryModalOpen(false);
        }}
      />

      <AddFamilyDocumentModal
        open={addDocumentOpen}
        members={activeMembers}
        onClose={() => setAddDocumentOpen(false)}
        onComplete={({ category, file, documentName, relatedMember, uploadedDate }) => {
          if (canEdit) {
            void runFamilyMutation(
              () =>
                addFamilyDocument(beneficiaryId, {
                  id: makeId("fd"),
                  name: documentName,
                  uploadedDate,
                  category,
                  relatedMember: relatedMember || undefined,
                  size: `${Math.max(1, Math.round(file.size / 1024))} KB`,
                }),
              "Could not add this family document.",
            );
          }
          setAddDocumentOpen(false);
        }}
      />

      <DeactivateMemberModal
        member={deactivateTarget}
        busy={saving}
        error={actionError}
        onClose={() => setDeactivateTarget(null)}
        onDeactivate={(reason, notes) => {
          if (!canEdit || !deactivateTarget) return setDeactivateTarget(null);
          void runFamilyMutation(
            () =>
              sendOnce(["archive", deactivateTarget.id, deactivateTarget.version, reason, notes], (key) =>
                deactivateMember(beneficiaryId, deactivateTarget, reason, notes, key),
              ),
            "Could not deactivate this family member.",
          ).then((saved) => {
            if (saved) setDeactivateTarget(null);
          });
        }}
      />

      <DeleteMemberModal
        member={deleteTarget}
        beneficiaryName={beneficiaryName}
        onClose={() => setDeleteTarget(null)}
        onDelete={() => {
          if (canEdit && deleteTarget) {
            void runFamilyMutation(
              () => removeFamilyMember(beneficiaryId, deleteTarget.id),
              "Could not delete this family member.",
            );
          }
          setDeleteTarget(null);
        }}
      />

      <ReasonModal
        record={archiveNote && { id: archiveNote.id, name: "this note", note: archiveNote }}
        onClose={() => setArchiveNote(null)}
        onConfirm={({ note }, reason) =>
          runFamilyMutation(
            () => sendOnce(["archive-note", note.id, note.version, reason], (key) => removeFamilyNote(beneficiaryId, note, reason, key)),
            "Could not archive this family note.",
          )
        }
        busy={saving}
        refusal={actionError}
        fieldId="archive-note"
        title="Archive note"
        confirmLabel="Archive"
        placeholder="Why the note no longer applies"
        explain={() => "The note leaves this list. The reason is kept with it."}
      />

      <SidePanel
        open={detailTarget !== null}
        onClose={() => setDetailTarget(null)}
        title={keptDetailTarget?.name ?? "Family member"}
        subtitle={keptDetailTarget?.relationship}
      >
        {keptDetailTarget && (
          <FamilyMemberSummaryCard member={keptDetailTarget} variant="edit" />
        )}
      </SidePanel>
    </div>
  );
}
