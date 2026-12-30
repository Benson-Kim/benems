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
import { Menu, type MenuItem } from "@/components/ui/Menu";
import { Table, type Column } from "@/components/ui/Table";
import { usePagedRows } from "@/components/ui/usePagedRows";
import { contactLabel } from "@/lib/familyStore";
import type { FamilyMember } from "@/lib/familyTypes";
import { Button, IconButton } from "@/components/ui/Button";

interface Props {
  members: FamilyMember[];
  /** As the overview names them. */
  primaryContact: string;
  onAddMember?: () => void;
  onViewDetails: (m: FamilyMember) => void;
  onEdit?: (m: FamilyMember) => void;
  onAddNote?: (m: FamilyMember) => void;
  onMarkPrimary?: (m: FamilyMember) => void;
  onDeactivate?: (m: FamilyMember) => void;
  onDelete?: (m: FamilyMember) => void;
}

const occupationOrSchool = (m: FamilyMember) =>
  m.occupation?.trim() || [m.school, m.grade].map((s) => s?.trim()).filter(Boolean).join(", ");

const memberColumns = (primaryContact: string): Column<FamilyMember>[] => [
  {
    header: "Member",
    sortValue: (m) => m.name,
    accessor: (m) => (
      <div className="flex items-center gap-3">
        <span
          className={`flex size-10 shrink-0 items-center justify-center rounded-full text-sm font-bold ${
            m.avatarColor ?? "bg-blue-100 text-blue-700"
          }`}
        >
          {m.initials}
        </span>
        <div>
          <p className="font-semibold text-ink">{m.name}</p>
          {(primaryContact === contactLabel(m) || primaryContact === m.name) && (
            <p className="text-xs font-medium text-action">Primary contact</p>
          )}
        </div>
      </div>
    ),
  },
  {
    header: "Relationship",
    sortValue: (m) => m.relationship,
    accessor: (m) => (
      <span className="rounded-md bg-action/10 px-2 py-0.5 text-xs font-medium text-action">
        {m.relationship}
      </span>
    ),
  },
  {
    header: "Occupation/School",
    sortValue: (m) => occupationOrSchool(m) || null,
    accessor: (m) => (
      <span className="text-sm text-ink-soft">{occupationOrSchool(m) || "—"}</span>
    ),
  },
  {
    header: "Age (years)",
    sortValue: (m) => m.age ?? null,
    accessor: (m) => <span className="text-sm text-ink-soft">{m.age ?? "—"}</span>,
  },
  {
    header: "Phone Number",
    sortValue: (m) => m.phone || null,
    accessor: (m) => <p className="text-sm text-ink-soft">{m.phone || "—"}</p>,
  },
];

export function FamilyMembersCard({
  members,
  primaryContact,
  onAddMember,
  onViewDetails,
  onEdit,
  onAddNote,
  onMarkPrimary,
  onDeactivate,
  onDelete,
}: Readonly<Props>) {
  const actionsFor = (m: FamilyMember): MenuItem[] => {
    const items: MenuItem[] = [
      { label: "View Details", icon: Eye, onClick: () => onViewDetails(m) },
    ];
    if (onEdit) items.push({ label: "Edit Member", icon: Pencil, onClick: () => onEdit(m) });
    if (onAddNote) items.push({ label: "Add Note", icon: FileEdit, onClick: () => onAddNote(m) });
    if (onMarkPrimary) items.push({ label: "Mark as Primary Contact", icon: Star, onClick: () => onMarkPrimary(m) });
    if (onDeactivate) items.push({ label: "Deactivate Member", icon: UserX, onClick: () => onDeactivate(m) });
    if (onDelete) {
      items.push({
        label: "Delete Member",
        icon: Trash2,
        onClick: () => onDelete(m),
        variant: "danger",
        divider: true,
      });
    }
    return items;
  };

  const columns: Column<FamilyMember>[] = [
    ...memberColumns(primaryContact),
    {
      header: "Actions",
      align: "right",
      accessor: (m) => (
        <Menu
          trigger={
            <IconButton aria-label="Member actions">
              <MoreVertical className="size-4" />
            </IconButton>
          }
          items={actionsFor(m)}
        />
      ),
    },
  ];
  const paged = usePagedRows(members, "family members", columns);

  return (
    <div className="space-y-4 rounded-xl border border-line bg-surface p-4">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2.5">
          <span aria-hidden="true" className="flex size-8 items-center justify-center rounded-lg bg-action/10 text-action">
            <Users className="size-4" />
          </span>
          <h2 className="text-sm font-semibold text-ink">Family Members</h2>
        </div>
        {onAddMember && (
          <Button type="button" onClick={onAddMember} variant="primary">
            <UserPlus className="size-4" /> Add Member
          </Button>
        )}
      </div>
      <Table
        columns={columns}
        rows={paged.rows}
        {...paged.sortProps}
        rowKey={(m) => m.id}
        rowMenu={actionsFor}
        emptyMessage="No family members added yet."
      />
      {paged.pagination}
    </div>
  );
}
