import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { FamilyOverviewCard } from "@/components/family/FamilyOverviewCard";
import { FamilyMembersCard } from "@/components/family/FamilyMembersCard";
import { FamilyNotesCard } from "@/components/family/FamilyNotesCard";
import { FamilyDocumentsCard } from "@/components/family/FamilyDocumentsCard";
import { AddFamilyDocumentModal } from "@/components/family/AddFamilyDocumentModal";
// import { InfoPanel } from "@/components/ui/InfoPanel";
import { MarkPrimaryContactModal } from "@/components/family/MarkPrimaryContactModal";
import { DeactivateMemberModal } from "@/components/family/DeactivateMemberModal";
import { DeleteMemberModal } from "@/components/family/DeleteMemberModal";
import {
  familyOverview,
  familyMembers,
  familyNotes,
  familyDocuments,
  currentPrimaryContact,
} from "@/lib/familyData";
import type { FamilyMember } from "@/lib/familyTypes";

export function FamilyTab({ beneficiaryName }: { beneficiaryName: string }) {
  const navigate = useNavigate();

  const [members, setMembers] = useState(familyMembers);
  const [notes, setNotes] = useState(familyNotes);
  const [documents, setDocuments] = useState(familyDocuments);
  const [primaryContact, setPrimaryContact] = useState(currentPrimaryContact);

  const [primaryModalOpen, setPrimaryModalOpen] = useState(false);
  const [addDocumentOpen, setAddDocumentOpen] = useState(false);
  const [deactivateTarget, setDeactivateTarget] = useState<FamilyMember | null>(
    null,
  );
  const [deleteTarget, setDeleteTarget] = useState<FamilyMember | null>(null);

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
      <FamilyOverviewCard data={familyOverview} />
      <div className="space-y-6 lg:col-span-2">
        <FamilyNotesCard
          notes={notes}
          onAddNote={() => navigate("/family/note")}
          onEditNote={() => navigate("/family/note")}
          onDeleteNote={(n) =>
            setNotes((prev) => prev.filter((note) => note.id !== n.id))
          }
        />
      </div>

      {/* <div className="space-y-6">
        <InfoPanel title="About Family Information">
          <p>
            Accurate family information helps us understand the student's
            background and provide appropriate support.
          </p>
          <p>Please keep the information updated.</p>
        </InfoPanel>
      </div> */}

      <div className="lg:col-span-3">
        <FamilyMembersCard
          members={members}
          onAddMember={() => navigate("/family/member/new")}
          onViewDetails={() => {}}
          onEdit={(m) =>
            navigate("/family/member/edit", { state: { member: m } })
          }
          onAddNote={(m) =>
            navigate("/family/member-note", { state: { member: m } })
          }
          onMarkPrimary={() => setPrimaryModalOpen(true)}
          onDeactivate={(m) => setDeactivateTarget(m)}
          onDelete={(m) => setDeleteTarget(m)}
        />
      </div>

      <div className="lg:col-span-3">
        <FamilyDocumentsCard
          documents={documents}
          onAddDocument={() => setAddDocumentOpen(true)}
        />
      </div>

      <MarkPrimaryContactModal
        open={primaryModalOpen}
        beneficiaryName={beneficiaryName}
        members={members}
        currentPrimaryContact={primaryContact}
        onClose={() => setPrimaryModalOpen(false)}
        onConfirm={(m) => {
          setPrimaryContact(`${m.name} (${m.relationship})`);
          setPrimaryModalOpen(false);
        }}
      />

      <AddFamilyDocumentModal
        open={addDocumentOpen}
        members={members}
        onClose={() => setAddDocumentOpen(false)}
        onComplete={({ documentName, uploadedDate }) => {
          setDocuments((prev) => [
            ...prev,
            {
              id: `fd-${Date.now()}`,
              name: documentName,
              uploadedDate,
            },
          ]);
          setAddDocumentOpen(false);
        }}
      />

      <DeactivateMemberModal
        member={deactivateTarget}
        onClose={() => setDeactivateTarget(null)}
        onDeactivate={() => setDeactivateTarget(null)}
      />

      <DeleteMemberModal
        member={deleteTarget}
        beneficiaryName={beneficiaryName}
        onClose={() => setDeleteTarget(null)}
        onDelete={() => {
          setMembers((prev) => prev.filter((m) => m.id !== deleteTarget?.id));
          setDeleteTarget(null);
        }}
      />
    </div>
  );
}
