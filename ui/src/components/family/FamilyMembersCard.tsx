import {
  MoreVertical,
  Eye,
  Pencil,
  FileEdit,
  Star,
  UserX,
  Trash2,
  UserPlus,
  Users,
} from "lucide-react";
import { Menu } from "@/components/ui/Menu";
import { Table, type Column } from "@/components/ui/Table";
import { usePagedRows } from "@/components/ui/usePagedRows";
import type { FamilyMember } from "@/lib/familyTypes";

interface Props {
  members: FamilyMember[];
  onAddMember: () => void;
  onViewDetails: (m: FamilyMember) => void;
  onEdit: (m: FamilyMember) => void;
  onAddNote: (m: FamilyMember) => void;
  onMarkPrimary: (m: FamilyMember) => void;
  onDeactivate: (m: FamilyMember) => void;
  onDelete: (m: FamilyMember) => void;
}

export function FamilyMembersCard({
  members,
  onAddMember,
  onViewDetails,
  onEdit,
  onAddNote,
  onMarkPrimary,
  onDeactivate,
  onDelete,
}: Props) {
  const paged = usePagedRows(members, "family members");
  const columns: Column<FamilyMember>[] = [
    {
      header: "Member",
      accessor: (m) => (
        <div className="flex items-center gap-3">
          <span
            className={`flex size-10 shrink-0 items-center justify-center rounded-full text-sm font-bold ${
              m.avatarColor ?? "bg-blue-100 text-blue-700"
            }`}
          >
            {m.initials}
          </span>
          <p className="font-semibold text-ink">{m.name}</p>
        </div>
      ),
    },
    {
      header: "Relationship",
      accessor: (m) => (
        <span className="rounded-md bg-action/10 px-2 py-0.5 text-xs font-medium text-action">
          {m.relationship}
        </span>
      ),
    },
    {
      header: "Occupation/School",
      accessor: (m) =>
        m.occupation ? (
          <span className="text-sm text-ink-soft">{m.occupation}</span>
        ) : (
          <span className="text-sm text-ink-soft">
            {" "}
            {m.school}, {m.grade}{" "}
          </span>
        ),
    },
    {
      header: "Age (years)",
      accessor: (m) =>
        !m.occupation && (
          <span className="text-sm text-ink-soft text-center">{m.age}</span>
        ),
    },
    {
      header: "Phone Number",
      accessor: (m) =>
        m.occupation && (
          <p className="text-sm text-ink-soft">{m.phone && m.phone}</p>
        ),
    },
    {
      header: "Actions",
      align: "right",
      accessor: (m) => (
        <Menu
          trigger={
            <button
              className="rounded-md p-1.5 text-ink-soft hover:bg-surface-muted"
              aria-label="Member actions"
            >
              <MoreVertical className="size-4" />
            </button>
          }
          items={[
            {
              label: "View Details",
              icon: Eye,
              onClick: () => onViewDetails(m),
            },
            { label: "Edit Member", icon: Pencil, onClick: () => onEdit(m) },
            { label: "Add Note", icon: FileEdit, onClick: () => onAddNote(m) },
            {
              label: "Mark as Primary Contact",
              icon: Star,
              onClick: () => onMarkPrimary(m),
            },
            {
              label: "Deactivate Member",
              icon: UserX,
              onClick: () => onDeactivate(m),
            },
            {
              label: "Delete Member",
              icon: Trash2,
              onClick: () => onDelete(m),
              variant: "danger",
              divider: true,
            },
          ]}
        />
      ),
    },
  ];

  return (
    <div className="space-y-4 rounded-xl border border-line bg-surface p-5">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2.5">
          <span className="flex size-8 items-center justify-center rounded-lg bg-violet-100 text-violet-600">
            <Users className="size-4" />
          </span>
          <h2 className="text-base font-semibold text-ink">Family Members</h2>
        </div>
        <button
          onClick={onAddMember}
          className="flex items-center gap-1.5 rounded-lg bg-action px-4 py-2.5 text-sm font-medium text-white hover:bg-action-hover cursor-pointer"
        >
          <UserPlus className="size-4" /> Add Member
        </button>
      </div>
      <Table
        columns={columns}
        rows={paged.rows}
        rowKey={(m) => m.id}
        emptyMessage="No family members added yet."
      />
      {paged.pagination}
    </div>
  );
}
