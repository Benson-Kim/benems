import { useState } from "react";
import { ArrowLeft } from "lucide-react";
import { useLocation, useNavigate } from "react-router-dom";
import { BeneficiaryHeader } from "@/components/beneficiary/BeneficiaryHeader";
import { FamilyMemberSummaryCard } from "@/components/family/FamilyMemberSummaryCard";
import { DateField } from "@/components/ui/DateField";
import { InfoPanel } from "@/components/ui/InfoPanel";
import { ModalButton } from "@/components/ui/Modal";
import { beneficiary } from "@/lib/familyData";
import { inputClass, labelClass } from "@/lib/formStyles";
import type { FamilyMember } from "@/lib/familyTypes";

const relationships = [
  "Father",
  "Mother",
  "Guardian",
  "Sister",
  "Brother",
  "Grandparent",
  "Other",
];
const genders = ["Male", "Female"];
const maritalStatuses = [
  "Single",
  "Married",
  "Widowed",
  "Divorced",
  "Separated",
];
const employmentStatuses = [
  "Employed",
  "Self Employed",
  "Unemployed",
  "Retired",
  "Student",
];
const educationLevels = [
  "None",
  "Primary",
  "Secondary",
  "Tertiary",
  "University",
];
const incomeRanges = [
  "Below KSh 15,000",
  "KSh 15,000 - 30,000",
  "KSh 30,000 - 60,000",
  "Above KSh 60,000",
];

export function AddEditFamilyMember() {
  const navigate = useNavigate();
  const location = useLocation();
  const editing =
    (location.state as { member?: FamilyMember } | null)?.member ?? null;

  const [fullName, setFullName] = useState(editing?.name ?? "");
  const [notes, setNotes] = useState(editing?.notes ?? "");

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <button
        onClick={() => navigate("/")}
        className="inline-flex items-center gap-1.5 text-sm font-medium text-action hover:text-action-hover"
      >
        <ArrowLeft className="size-4" /> Back to Family
      </button>

      <div>
        <h1 className="text-2xl font-bold text-ink">
          Add / Edit Family Member
        </h1>
        <p className="text-sm text-ink-soft">
          Enter the family member's details.
        </p>
      </div>

      <BeneficiaryHeader
        name={beneficiary.name}
        initials={beneficiary.initials}
        status={beneficiary.status}
        typeBadge={beneficiary.typeBadge}
        id={beneficiary.id}
        info={beneficiary.info}
        showActions={false}
      />

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <div className="space-y-5 rounded-xl border border-line bg-surface p-5 lg:col-span-2">
          <h2 className="text-base font-semibold text-ink">
            Family Member Information
          </h2>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div className="space-y-1.5">
              <label className={labelClass}>
                Full Name <span className="text-brand-red">*</span>
              </label>
              <input
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="e.g. Nancy Kamau"
                className={inputClass}
              />
            </div>
            <div className="space-y-1.5">
              <label className={labelClass}>
                Relationship to Student{" "}
                <span className="text-brand-red">*</span>
              </label>
              <select
                defaultValue={editing?.relationship ?? ""}
                className={inputClass}
              >
                <option value="" disabled>
                  Select relationship
                </option>
                {relationships.map((r) => (
                  <option key={r} value={r}>
                    {r}
                  </option>
                ))}
              </select>
            </div>
            <div className="space-y-1.5">
              <label className={labelClass}>
                Gender <span className="text-brand-red">*</span>
              </label>
              <select
                defaultValue={editing?.gender ?? ""}
                className={inputClass}
              >
                <option value="" disabled>
                  Select gender
                </option>
                {genders.map((g) => (
                  <option key={g} value={g}>
                    {g}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div className="space-y-1.5">
              <label className={labelClass}>Date of Birth</label>
              <DateField value={editing?.dob ?? "dd/mm/yyyy"} />
            </div>
            <div className="space-y-1.5">
              <label className={labelClass}>Age</label>
              <input
                disabled
                value={editing?.age ? `${editing.age} years` : ""}
                placeholder="Auto-calculated"
                className={inputClass}
              />
            </div>
            <div className="space-y-1.5">
              <label className={labelClass}>Marital Status</label>
              <select
                defaultValue={editing?.maritalStatus ?? ""}
                className={inputClass}
              >
                <option value="" disabled>
                  Select marital status
                </option>
                {maritalStatuses.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div className="space-y-1.5">
              <label className={labelClass}>Occupation</label>
              <input
                defaultValue={editing?.occupation ?? ""}
                placeholder="e.g. Tailor"
                className={inputClass}
              />
            </div>
            <div className="space-y-1.5">
              <label className={labelClass}>Employment Status</label>
              <select
                defaultValue={editing?.employmentStatus ?? ""}
                className={inputClass}
              >
                <option value="" disabled>
                  Select employment status
                </option>
                {employmentStatuses.map((e) => (
                  <option key={e} value={e}>
                    {e}
                  </option>
                ))}
              </select>
            </div>
            <div className="space-y-1.5">
              <label className={labelClass}>
                Phone Number <span className="text-brand-red">*</span>
              </label>
              <input
                defaultValue={editing?.phone ?? ""}
                placeholder="e.g. +254 722 456 789"
                className={inputClass}
              />
            </div>
          </div>

          <div className="space-y-1.5">
            <label className={labelClass}>Email (Optional)</label>
            <input
              defaultValue={editing?.email ?? ""}
              placeholder="e.g. nancy.kamau@example.com"
              className={inputClass}
            />
          </div>

          <h3 className="border-t border-line pt-5 text-base font-semibold text-ink">
            Additional Information
          </h3>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div className="space-y-1.5">
              <label className={labelClass}>Education Level</label>
              <select
                defaultValue={editing?.educationLevel ?? ""}
                className={inputClass}
              >
                <option value="" disabled>
                  Select education level
                </option>
                {educationLevels.map((e) => (
                  <option key={e} value={e}>
                    {e}
                  </option>
                ))}
              </select>
            </div>
            <div className="space-y-1.5">
              <label className={labelClass}>Monthly Income</label>
              <select
                defaultValue={editing?.monthlyIncome ?? ""}
                className={inputClass}
              >
                <option value="" disabled>
                  Select income range
                </option>
                {incomeRanges.map((i) => (
                  <option key={i} value={i}>
                    {i}
                  </option>
                ))}
              </select>
            </div>
            <div className="space-y-1.5">
              <label className={labelClass}>ID Number (Optional)</label>
              <input
                defaultValue={editing?.idNumber ?? ""}
                placeholder="e.g. 12345678"
                className={inputClass}
              />
            </div>
          </div>

          <div className="space-y-1.5">
            <label className={labelClass}>Notes (Optional)</label>
            <div className="relative">
              <textarea
                value={notes}
                maxLength={500}
                onChange={(e) => setNotes(e.target.value)}
                placeholder="Add any additional notes about this family member..."
                rows={3}
                className={`${inputClass} resize-none pb-6`}
              />
              <span className="pointer-events-none absolute bottom-2 right-3 text-xs text-ink-soft">
                {notes.length}/500
              </span>
            </div>
          </div>

          <div className="flex justify-end gap-3 border-t border-line pt-5">
            <ModalButton variant="secondary" onClick={() => navigate("/")}>
              Cancel
            </ModalButton>
            <ModalButton variant="primary" onClick={() => navigate("/")}>
              Save Member
            </ModalButton>
          </div>
        </div>

        <div className="space-y-6">
          <FamilyMemberSummaryCard
            member={
              editing ?? {
                id: "preview",
                name: fullName || "New Family Member",
                initials: "NM",
                relationship: "Mother",
                occupation: "Tailor",
                phone: "+254 722 456 789",
                employmentStatus: "Self Employed",
                monthlyIncome: "KSh 15,000 - 30,000",
                educationLevel: "Secondary",
                addedBy: "Grace Wanjiku",
                dateAdded: "15 Apr 2025",
              }
            }
            variant="edit"
            onViewAll={() => navigate("/")}
          />
          <InfoPanel title="About Family Members">
            <p>
              Keeping family member information up to date helps us understand
              the student's home environment and provide better support.
            </p>
            <p>Ensure all details are accurate before saving.</p>
          </InfoPanel>
        </div>
      </div>
    </div>
  );
}
