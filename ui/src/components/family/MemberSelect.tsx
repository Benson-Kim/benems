import { useEffect, useRef, useState } from "react";
import { ChevronDown } from "lucide-react";
import type { FamilyMember } from "@/lib/familyTypes";

interface Props {
  members: FamilyMember[];
  value: FamilyMember | null;
  onChange: (member: FamilyMember) => void;
}

export function MemberSelect({ members, value, onChange }: Readonly<Props>) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onClick = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node))
        setOpen(false);
    };
    document.addEventListener("mousedown", onClick);
    return () => document.removeEventListener("mousedown", onClick);
  }, [open]);

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center justify-between gap-3 rounded-lg border border-line bg-surface px-5 py-3.5 text-left hover:border-action/40"
      >
        {value ? (
          <span className="flex min-w-0 items-center gap-3">
            <span
              className={`flex size-9 shrink-0 items-center justify-center rounded-full text-sm font-bold ${
                value.avatarColor ?? "bg-blue-100 text-blue-700"
              }`}
            >
              {value.initials}
            </span>
            <span className="min-w-0">
              <span className="flex flex-wrap items-center gap-2">
                <span className="font-semibold text-ink">{value.name}</span>
                <span className="rounded-md bg-action/10 px-2 py-0.5 text-xs font-medium text-action">
                  {value.relationship}
                </span>
              </span>
              <span className="block text-sm text-ink-soft">
                Occupation: {value.occupation ?? "—"}
                {value.phone && <>&nbsp;&middot;&nbsp; Phone: {value.phone}</>}
              </span>
            </span>
          </span>
        ) : (
          <span className="text-sm text-ink-soft">Select family member</span>
        )}
        <ChevronDown className="size-4 shrink-0 text-ink-soft" />
      </button>

      {open && (
        <div className="absolute z-20 mt-1.5 w-full overflow-hidden rounded-lg border border-line bg-surface py-1 shadow-lg">
          {members.map((m) => (
            <button
              key={m.id}
              type="button"
              onClick={() => {
                onChange(m);
                setOpen(false);
              }}
              className="flex w-full items-center gap-3 px-4 py-2.5 text-left hover:bg-surface-muted"
            >
              <span
                className={`flex size-8 shrink-0 items-center justify-center rounded-full text-xs font-bold ${
                  m.avatarColor ?? "bg-blue-100 text-blue-700"
                }`}
              >
                {m.initials}
              </span>
              <span className="flex items-center gap-2">
                <span className="text-sm font-medium text-ink">{m.name}</span>
                <span className="rounded-md bg-action/10 px-1.5 py-0.5 text-[11px] font-medium text-action">
                  {m.relationship}
                </span>
              </span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
