import { useState } from "react";
import { ArrowLeft } from "lucide-react";
import { useLocation, useNavigate } from "react-router-dom";
import { BeneficiaryHeader } from "@/components/beneficiary/BeneficiaryHeader";
import { FamilyMemberSummaryCard } from "@/components/family/FamilyMemberSummaryCard";
import { DateField } from "@/components/ui/DateField";
import { InfoPanel } from "@/components/ui/InfoPanel";
import { beneficiary } from "@/lib/familyData";
import { inputClass, labelClass } from "@/lib/formStyles";
import type { FamilyMember } from "@/lib/familyTypes";
import { formatPhoneKE, maskWith } from "@/lib/masks";
import { Button } from "@/components/ui/Button";
import { TextArea } from "@/components/ui/TextArea";
import { RadioGroup } from "@/components/ui/Toggles";
import { isoOfDisplay, localTodayIso } from "@/lib/dates";
import { Select } from "@/components/ui/Select";

const relationships = [
  "Father",
  "Mother",
  "Guardian",
  "Sister",
  "Brother",
  "Grandparent",
  "Other",
];
const genders = ["Male", "Female"] as const;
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
      <Button
        onClick={() => navigate("/")} variant="link"
      >
        <ArrowLeft className="size-4" /> Back to Family
      </Button>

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
              <Select
                defaultValue={editing?.relationship ?? ""}
              >
                <option value="" disabled>
                  Select relationship
                </option>
                {relationships.map((r) => (
                  <option key={r} value={r}>
                    {r}
                  </option>
                ))}
              </Select>
            </div>
            <RadioGroup
              name="gender"
              legend={<>Gender <span className="text-brand-red">*</span></>}
              options={genders}
              defaultValue={editing?.gender}
            />
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div className="space-y-1.5">
              <label className={labelClass}>Date of Birth</label>
              <DateField defaultValue={isoOfDisplay(editing?.dob ?? "")} max={localTodayIso()} />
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
              <Select
                defaultValue={editing?.maritalStatus ?? ""}
              >
                <option value="" disabled>
                  Select marital status
                </option>
                {maritalStatuses.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </Select>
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
              <Select
                defaultValue={editing?.employmentStatus ?? ""}
              >
                <option value="" disabled>
                  Select employment status
                </option>
                {employmentStatuses.map((e) => (
                  <option key={e} value={e}>
                    {e}
                  </option>
                ))}
              </Select>
            </div>
            <div className="space-y-1.5">
              <label className={labelClass}>
                Phone Number <span className="text-brand-red">*</span>
              </label>
              <input
                type="tel"
                defaultValue={formatPhoneKE(editing?.phone ?? "")}
                placeholder="e.g. +254 722 456 789"
                onChange={maskWith(formatPhoneKE)}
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
              <Select
                defaultValue={editing?.educationLevel ?? ""}
              >
                <option value="" disabled>
                  Select education level
                </option>
                {educationLevels.map((e) => (
                  <option key={e} value={e}>
                    {e}
                  </option>
                ))}
              </Select>
            </div>
            <div className="space-y-1.5">
              <label className={labelClass}>Monthly Income</label>
              <Select
                defaultValue={editing?.monthlyIncome ?? ""}
              >
                <option value="" disabled>
                  Select income range
                </option>
                {incomeRanges.map((i) => (
                  <option key={i} value={i}>
                    {i}
                  </option>
                ))}
              </Select>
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
            <TextArea
                value={notes}
                maxLength={500}
                onChange={(e) => setNotes(e.target.value)}
                placeholder="Add any additional notes about this family member..."
                rows={3}
              />
          </div>

          <div className="flex justify-end gap-3 border-t border-line pt-5">
            <Button variant="secondary" onClick={() => navigate("/")}>
              Cancel
            </Button>
            <Button variant="primary" onClick={() => navigate("/")}>
              Save Member
            </Button>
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
