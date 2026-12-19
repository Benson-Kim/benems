import {
  ArrowLeft,
  Pencil,
  FileEdit,
  MoreVertical,
  ChevronDown,
  Home,
  UserCheck,
  LifeBuoy,
} from "lucide-react";
import { Link } from "react-router-dom";
import { Menu, type MenuItem, type MenuSection } from "@/components/ui/Menu";
import { EditedStamp } from "@/components/ui/EditedStamp";
import type { StoredRecord } from "@/lib/mockStore";
import { BeneficiaryStatusBadge } from "./BeneficiaryStatusBadge";

interface InfoItem {
  icon: typeof Home;
  label: string;
  value: string;
}

interface BeneficiaryHeaderProps {
  name: string;
  initials: string;
  status: string;
  typeBadge: string;
  id: string;
  info: InfoItem[];
  back?: { label: string; to: string };
  showActions?: boolean;
  ownerName?: string;
  caseBadge?: string;
  onEdit?: () => void;
  onAddNote?: () => void;
  moreItems?: MenuItem[];
  moreSections?: MenuSection[];
  stamp?: Pick<StoredRecord, "version" | "edited">;
}

export function BeneficiaryHeader({
  name,
  initials,
  status,
  typeBadge,
  id,
  info,
  back,
  showActions = true,
  ownerName,
  caseBadge,
  onEdit,
  onAddNote,
  moreItems,
  moreSections,
  stamp,
}: BeneficiaryHeaderProps) {
  return (
    <div className="space-y-5">
      {back && (
        <Link
          to={back.to}
          className="inline-flex items-center gap-1.5 text-sm font-medium text-action hover:text-action-hover"
        >
          <ArrowLeft className="size-4" />
          {back.label}
        </Link>
      )}

      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div className="flex items-start gap-4">
          <div className="relative shrink-0">
            <div className="flex size-[68px] items-center justify-center rounded-full bg-action/10 text-xl font-bold text-brand-navy">
              {initials}
            </div>
            {status === "Active" && (
              <span className="absolute bottom-0.5 right-0.5 size-3.5 rounded-full border-2 border-surface bg-success" />
            )}
          </div>

          <div className="space-y-1.5 pt-1">
            <div className="flex flex-wrap items-center gap-2.5">
              <h1 className="text-2xl font-bold text-ink">{name}</h1>
              <BeneficiaryStatusBadge status={status} />
              {caseBadge && (
                <span className="inline-flex items-center gap-1.5 rounded-full bg-brand-red/10 px-2.5 py-0.5 text-xs font-medium text-brand-red">
                  <LifeBuoy className="size-3" />
                  {caseBadge} Case
                </span>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <span className="rounded-md bg-action/10 px-2 py-0.5 font-medium text-action">
                {typeBadge}
              </span>
              <span className="text-ink-soft">
                ID: <span className="font-medium text-ink">{id}</span>
              </span>
              {ownerName && (
                <span className="inline-flex items-center gap-1 text-ink-soft">
                  <UserCheck className="size-3.5" />
                  Owner:{" "}
                  <span className="font-medium text-ink">{ownerName}</span>
                </span>
              )}
            </div>
            {stamp && <EditedStamp record={stamp} />}
          </div>
        </div>

        {showActions && (
          <div className="flex shrink-0 items-center gap-2.5">
            <button
              onClick={onEdit}
              className="flex items-center gap-1.5 rounded-lg border border-line bg-surface px-5 py-3.5 text-sm font-medium text-ink hover:bg-surface-muted"
            >
              <Pencil className="size-4" /> Edit
            </button>
            <button
              onClick={onAddNote}
              className="flex items-center gap-1.5 rounded-lg border border-line bg-surface px-5 py-3.5 text-sm font-medium text-ink hover:bg-surface-muted"
            >
              <FileEdit className="size-4" /> Add Note
            </button>
            <Menu
              align="right"
              width="w-72"
              trigger={
                <button className="flex items-center gap-1.5 rounded-lg border border-line bg-surface px-3 py-2 text-sm font-medium text-ink hover:bg-surface-muted">
                  <MoreVertical className="size-4" /> More{" "}
                  <ChevronDown className="size-3.5" />
                </button>
              }
              items={moreItems}
              sections={moreSections}
            />
          </div>
        )}
      </div>

      <div className="grid grid-cols-2 gap-y-4 border-t border-line pt-5 sm:grid-cols-4">
        {info.map((item) => (
          <div key={item.label} className="flex items-start gap-2.5">
            <item.icon
              className="mt-0.5 size-[18px] shrink-0 text-ink-soft"
              strokeWidth={2}
            />
            <div>
              <p className="text-xs text-ink-soft">{item.label}</p>
              <p className="text-sm font-semibold text-ink">{item.value}</p>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
