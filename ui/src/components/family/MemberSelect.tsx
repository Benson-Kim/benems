import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { ChevronDown, X } from "lucide-react";
import type { FamilyMember } from "@/lib/familyTypes";

interface Props {
  id?: string;
  "aria-label"?: string;
  members: FamilyMember[];
  value: FamilyMember | null;
  onChange: (member: FamilyMember) => void;
  /** Optional clear handler for non-required member fields */
  onClear?: () => void;
  disabled?: boolean;
}

export function MemberSelect({ id, "aria-label": ariaLabel, members, value, onChange, onClear, disabled }: Readonly<Props>) {
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const ref = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const listId = useId();
  if (disabled && open) {
    setOpen(false);
    setActive(0);
  }

  const safeActive = members.length === 0 ? -1 : Math.min(active, members.length - 1);

  useEffect(() => {
    if (!open) return;
    const onPointer = (e: PointerEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node))
        setOpen(false);
    };
    document.addEventListener("pointerdown", onPointer);
    return () => document.removeEventListener("pointerdown", onPointer);
  }, [open]);

  useEffect(() => {
    if (!open || safeActive < 0) return;
    document.getElementById(`${listId}-${safeActive}`)?.scrollIntoView?.({ block: "nearest" });
  }, [open, safeActive, listId]);

  const openMenu = () => {
    if (disabled) return;
    const idx = value ? members.findIndex((m) => m.id === value.id) : -1;
    setActive(Math.max(0, idx));
    setOpen(true);
  };

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key === "Escape" && open) {
      e.preventDefault();
      e.stopPropagation();
      e.nativeEvent.stopPropagation();
      setOpen(false);
      triggerRef.current?.focus();
    } else if (e.key === "Tab" && open) {
      setOpen(false);
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      if (!open) openMenu();
      else if (members.length > 0) setActive((i) => Math.min(members.length - 1, Math.min(members.length - 1, Math.max(0, i)) + 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      if (!open) openMenu();
      else if (members.length > 0) setActive((i) => Math.max(0, Math.min(members.length - 1, i) - 1));
    } else if (e.key === "Home" && open && members.length > 0) {
      e.preventDefault();
      setActive(0);
    } else if (e.key === "End" && open && members.length > 0) {
      e.preventDefault();
      setActive(members.length - 1);
    } else if ((e.key === "Enter" || e.key === " ") && open && safeActive >= 0 && members[safeActive]) {
      e.preventDefault();
      onChange(members[safeActive]);
      setOpen(false);
      triggerRef.current?.focus();
    }
  };

  const activeId = open && safeActive >= 0 ? `${listId}-${safeActive}` : undefined;

  return (
    <div
      ref={ref}
      className="relative"
      onKeyDown={onKeyDown}
      onBlur={(e) => {
        if (!ref.current?.contains(e.relatedTarget)) setOpen(false);
      }}
    >
      <div className="relative">
        <button
          ref={triggerRef}
          id={id}
          type="button"
          disabled={disabled}
          aria-label={ariaLabel}
          aria-haspopup="listbox"
          aria-expanded={open}
          aria-controls={open ? listId : undefined}
          aria-activedescendant={activeId}
          onClick={() => (open ? setOpen(false) : openMenu())}
          className={`flex w-full items-center justify-between gap-3 rounded-lg border border-line bg-surface px-5 py-3.5 text-left hover:border-action/40 disabled:cursor-not-allowed disabled:opacity-50 ${
            value && onClear ? "pr-16" : ""
          }`}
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
          <ChevronDown
            aria-hidden="true"
            className={`size-4 shrink-0 text-ink-soft transition-transform ${open ? "rotate-180" : ""}`}
          />
        </button>
        {value && onClear && !disabled && (
          <button
            type="button"
            aria-label="Clear selected family member"
            onClick={(e) => {
              e.stopPropagation();
              onClear();
              setOpen(false);
              triggerRef.current?.focus();
            }}
            className="absolute right-10 top-1/2 -translate-y-1/2 rounded-full p-1 text-ink-soft hover:bg-surface-muted hover:text-ink"
          >
            <X aria-hidden="true" className="size-3.5" />
          </button>
        )}
      </div>

      {open && (
        <div
          id={listId}
          role="listbox"
          aria-label={ariaLabel ?? "Family members"}
          className="absolute z-20 mt-1.5 max-h-60 w-full overflow-y-auto rounded-lg border border-line bg-surface py-1 shadow-lg"
        >
          {members.length === 0 ? (
            <p className="px-4 py-2.5 text-sm text-ink-soft">No family members available</p>
          ) : (
            members.map((m, idx) => (
              <button
                key={m.id}
                id={`${listId}-${idx}`}
                type="button"
                role="option"
                tabIndex={-1}
                aria-selected={value?.id === m.id}
                onMouseEnter={() => setActive(idx)}
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => {
                  onChange(m);
                  setOpen(false);
                  triggerRef.current?.focus();
                }}
                className={`flex w-full items-center gap-3 px-4 py-2.5 text-left hover:bg-surface-muted ${
                  idx === safeActive ? "bg-surface-muted" : ""
                }`}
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
                  <span className="rounded-md bg-action/10 px-1.5 py-0.5 text-[0.6875rem] font-medium text-action">
                    {m.relationship}
                  </span>
                </span>
              </button>
            ))
          )}
        </div>
      )}
    </div>
  );
}
