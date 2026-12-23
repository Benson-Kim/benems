import { useMemo, useState } from "react";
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
import { UserFacingError } from "@/lib/errors";
import { beneficiaryContext } from "@/lib/beneficiaryProfileStore";
import {
  addFamilyDocument,
  deactivateFamilyMember,
  deleteFamilyNote,
  getFamilyState,
  useFamilyOverview,
  makeId,
  reactivateFamilyMember,
  removeFamilyMember,
  setPrimaryFamilyContact,
  useFamilyStoreVersion,
} from "@/lib/familyStore";
import { can } from "@/lib/permissions";
import { useSignedInUser } from "@/lib/session";
import type { FamilyMember } from "@/lib/familyTypes";

export function FamilyTab({
  beneficiaryId,
  beneficiaryName,
  readOnly = false,
  onViewAllDocuments,
}: {
  beneficiaryId?: string;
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

  const runFamilyMutation = (fn: () => ReturnType<typeof getFamilyState>, fallback: string): boolean => {
    setActionError(null);
    try {
      fn();
      if (beneficiaryId) {
        void queryClient.invalidateQueries({ queryKey: ["beneficiary", beneficiaryId, "overview"] });
        void queryClient.invalidateQueries({ queryKey: ["beneficiary", beneficiaryId, "timeline"] });
      }
      return true;
    } catch (err) {
      setActionError(err instanceof UserFacingError ? err.message : fallback);
      return false;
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
          onEditNote={canEdit ? (n) => navigate(`/family/note${beneficiaryQuery ? `${beneficiaryQuery}&note=${encodeURIComponent(n.id)}` : `?note=${encodeURIComponent(n.id)}`}`, { state: { note: n, beneficiaryId } }) : undefined}
          onDeleteNote={canEdit ? (n) => { runFamilyMutation(() => deleteFamilyNote(beneficiaryId, n.id), "Could not delete this family note."); } : undefined}
        />
      </div>

      <div className="space-y-4 lg:col-span-3">
        <FamilyMembersCard
          key={beneficiaryId}
          members={activeMembers}
          onAddMember={canEdit ? () => navigate(`/family/member/new${beneficiaryQuery}`, { state: { beneficiaryId } }) : undefined}
          onViewDetails={(m) => setDetailTarget(m)}
          onEdit={canEdit ? (m) => navigate(`/family/member/edit${beneficiaryQuery ? `${beneficiaryQuery}&member=${encodeURIComponent(m.id)}` : `?member=${encodeURIComponent(m.id)}`}`, { state: { member: m, beneficiaryId } }) : undefined}
          onAddNote={canNote ? (m) => navigate(`/family/member-note${beneficiaryQuery ? `${beneficiaryQuery}&member=${encodeURIComponent(m.id)}` : `?member=${encodeURIComponent(m.id)}`}`, { state: { member: m, beneficiaryId } }) : undefined}
          onMarkPrimary={canEdit ? () => setPrimaryModalOpen(true) : undefined}
          onDeactivate={canEdit ? (m) => setDeactivateTarget(m) : undefined}
          onDelete={canEdit ? (m) => setDeleteTarget(m) : undefined}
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
                        onClick={() =>
                          runFamilyMutation(
                            () => reactivateFamilyMember(beneficiaryId, m.id),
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

      <div className="lg:col-span-3">
        <FamilyDocumentsCard
          documents={documents}
          onAddDocument={canEdit ? () => setAddDocumentOpen(true) : undefined}
          onViewAllDocuments={onViewAllDocuments}
        />
      </div>

      <MarkPrimaryContactModal
        open={primaryModalOpen}
        beneficiaryName={beneficiaryName}
        members={activeMembers}
        currentPrimaryContact={primaryContact}
        onClose={() => setPrimaryModalOpen(false)}
        onConfirm={(m) => {
          if (canEdit) {
            runFamilyMutation(
              () => setPrimaryFamilyContact(beneficiaryId, `${m.name} (${m.relationship})`),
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
            runFamilyMutation(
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
        onClose={() => setDeactivateTarget(null)}
        onDeactivate={(reason, notes) => {
          if (canEdit && deactivateTarget) {
            runFamilyMutation(
              () => deactivateFamilyMember(beneficiaryId, deactivateTarget.id, reason, notes),
              "Could not deactivate this family member.",
            );
          }
          setDeactivateTarget(null);
        }}
      />

      <DeleteMemberModal
        member={deleteTarget}
        beneficiaryName={beneficiaryName}
        onClose={() => setDeleteTarget(null)}
        onDelete={() => {
          if (canEdit && deleteTarget) {
            runFamilyMutation(
              () => removeFamilyMember(beneficiaryId, deleteTarget.id),
              "Could not delete this family member.",
            );
          }
          setDeleteTarget(null);
        }}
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
