import { Users } from "lucide-react";
import type { FamilyOverview } from "@/lib/familyTypes";

interface Props {
  data: FamilyOverview;
}

export function FamilyOverviewCard({ data }: Readonly<Props>) {
  const rows: {
    label: string;
    value: string;
    badge?: "success" | "warning";
  }[] = [
    { label: "Family Status", value: data.familyStatus, badge: "success" },
    { label: "Household Size", value: data.householdSize },
    { label: "Residence", value: data.residence },
    {
      label: "Socioeconomic Status",
      value: data.socioeconomicStatus,
      badge: "warning",
    },
    { label: "Primary Language", value: data.primaryLanguage },
    { label: "Housing Type", value: data.housingType },
    { label: "Access to Basic Services", value: data.accessToBasicServices },
    { label: "Distance to School", value: data.distanceToSchool },
  ];

  return (
    <div className="rounded-xl border border-line bg-surface p-4">
      <div className="mb-4 flex items-center gap-2.5">
        <span aria-hidden="true" className="flex size-8 items-center justify-center rounded-lg bg-action/10 text-action">
          <Users className="size-4" />
        </span>
        <h2 className="text-sm font-semibold text-ink">Family Overview</h2>
      </div>
      <dl className="space-y-2.5">
        {rows.map((row) => (
          <div
            key={row.label}
            className="flex items-center justify-between gap-3 text-xs"
          >
            <dt className="text-ink-soft">{row.label}</dt>
            <dd>
              {row.badge ? (
                <span
                  className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${
                    row.badge === "success"
                      ? "bg-success/10 text-success"
                      : "bg-warning/10 text-warning"
                  }`}
                >
                  {row.value}
                </span>
              ) : (
                <span className="font-medium text-ink">{row.value}</span>
              )}
            </dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
