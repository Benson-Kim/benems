import { useSubmitLock } from "@/lib/useSubmitLock";
import { BeneficiaryNotFound } from "@/components/beneficiary/BeneficiaryNotFound";
import { useId, useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { normalizeRoutePathname, readStateRecord, readStateString } from "@/lib/routeState";
import { BeneficiaryHeader } from "@/components/beneficiary/BeneficiaryHeader";
import { FamilyMemberSummaryCard } from "@/components/family/FamilyMemberSummaryCard";
import { DateField } from "@/components/ui/DateField";
import { InfoPanel } from "@/components/ui/InfoPanel";
import {
  useBeneficiaryHeader,
  useIsBeneficiaryArchived,
  type ResolvedBeneficiaryHeader,
} from "@/lib/beneficiaryProfileStore";
import { saveFamilyMember } from "@/features/beneficiaries/familyRecords";
import { getFamilyState, initialsOf, makeId, useFamilyStoreVersion } from "@/lib/familyStore";
import { useKeyedIdempotency } from "@/lib/idempotency";
import { useSignedInUser } from "@/lib/session";
import { inputClass, labelClass } from "@/lib/formStyles";
import type { FamilyMember } from "@/lib/familyTypes";
import { isServerApiMode } from "@/lib/apiMode";
import { formatPhone } from "@/lib/masks";
import { Button } from "@/components/ui/Button";
import { TextArea } from "@/components/ui/TextArea";
import { RadioGroup } from "@/components/ui/Toggles";
import { formatDate, isoOfDisplay, localTodayIso } from "@/lib/dates";
import { UserFacingError } from "@/lib/errors";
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
/** The choices, with a stored value that is not one of them, so that opening the form never hides it. */
const withStored = (choices: readonly string[], stored: string | undefined) =>
  stored && !choices.includes(stored) ? [stored, ...choices] : choices;

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

const incomeRanges = [
  "Below KSh 15,000",
  "KSh 15,000 - 30,000",
  "KSh 30,000 - 60,000",
  "Above KSh 60,000",
];

function ageFromIso(iso: string): number | undefined {
  if (!iso || !/^\d{4}-\d{2}-\d{2}$/.test(iso)) return undefined;
  const [y, m, d] = iso.split("-").map(Number);
  const today = new Date();
  let age = today.getFullYear() - y;
  const monthDiff = today.getMonth() + 1 - m;
  if (monthDiff < 0 || (monthDiff === 0 && today.getDate() < d)) age -= 1;
  return age >= 0 && age <= 120 ? age : undefined;
}

export function AddEditFamilyMember() {
  useFamilyStoreVersion();
  const location = useLocation();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const isEditRoute = normalizeRoutePathname(location.pathname).endsWith("/edit");
  const stateMember = readStateRecord<FamilyMember>(location.state, "member");
  const beneficiaryId = searchParams.get("beneficiary")?.trim() || readStateString(location.state, "beneficiaryId");
  const headerBeneficiary = useBeneficiaryHeader(beneficiaryId);
  if (!beneficiaryId || !headerBeneficiary) return <BeneficiaryNotFound id={beneficiaryId ?? ""} />;

  const requestedMemberId = searchParams.get("member")?.trim() || stateMember?.id.trim() || null;
  const editing = !isEditRoute || !requestedMemberId
    ? null
    : (getFamilyState(beneficiaryId).members.find((m) => m.id === requestedMemberId) ?? null);

  if (isEditRoute && !editing) {
    const backHref = `/beneficiaries/${encodeURIComponent(beneficiaryId)}?tab=family`;
    return (
      <div className="mx-auto max-w-3xl space-y-4 rounded-xl border border-line bg-surface p-6">
        <Button onClick={() => navigate(backHref)} variant="link">
          <ArrowLeft className="size-4" /> Back to Family
        </Button>
        <h1 className="text-xl font-bold text-ink">Family member not found</h1>
        <p className="text-sm text-ink-soft">
          This family member record could not be found. It may have been deleted.
        </p>
      </div>
    );
  }

  return (
    <AddEditFamilyMemberForm
      key={`${beneficiaryId}:${editing?.id ?? "new"}`}
      beneficiaryId={beneficiaryId}
      headerBeneficiary={headerBeneficiary}
      editing={editing}
    />
  );
}

function AddEditFamilyMemberForm({
  beneficiaryId,
  headerBeneficiary,
  editing,
}: {
  beneficiaryId: string;
  headerBeneficiary: ResolvedBeneficiaryHeader;
  editing: FamilyMember | null;
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const user = useSignedInUser();
  const fieldId = useId();
  const isArchived = useIsBeneficiaryArchived(beneficiaryId);
  const backHref = `/beneficiaries/${encodeURIComponent(beneficiaryId)}?tab=family`;

  const [fullName, setFullName] = useState(editing?.name ?? "");
  const [relationship, setRelationship] = useState(
    editing?.relationship ?? relationships[0],
  );
  // The member and version this form was filled from, so a newer one is never overwritten unseen
  const [original] = useState(editing);
  const [gender, setGender] = useState(editing?.gender ?? "");
  const [dobIso, setDobIso] = useState(() => isoOfDisplay(editing?.dob ?? ""));
  const [dobTouched, setDobTouched] = useState(false);
  const [maritalStatus, setMaritalStatus] = useState(
    editing?.maritalStatus ?? "",
  );
  const [occupation, setOccupation] = useState(editing?.occupation ?? "");
  const [employmentStatus, setEmploymentStatus] = useState(
    editing?.employmentStatus ?? "",
  );
  const [phone, setPhone] = useState(editing?.phone ?? "");
  const [email, setEmail] = useState(editing?.email ?? "");
  const [educationLevel, setEducationLevel] = useState(
    editing?.educationLevel ?? "",
  );
  const [monthlyIncome, setMonthlyIncome] = useState(
    editing?.monthlyIncome ?? "",
  );
  const [idNumber, setIdNumber] = useState(editing?.idNumber ?? "");
  const [notes, setNotes] = useState(editing?.notes ?? "");
  const [error, setError] = useState<string | null>(null);

  const resolvedDob = dobIso ? formatDate(dobIso) : dobTouched ? undefined : editing?.dob;
  const computedAge = dobIso ? ageFromIso(dobIso) : dobTouched ? undefined : editing?.age;

  const submitLock = useSubmitLock();
  const { keyFor } = useKeyedIdempotency();
  const [memberId] = useState(() => editing?.id ?? makeId("fm"));
  const handleSave = async (e?: FormEvent) => {
    e?.preventDefault();
    if (isArchived) {
      setError("Restore this beneficiary before editing family records.");
      return;
    }
    const trimmedName = fullName.trim();
    if (!trimmedName) {
      setError("Enter the family member's full name before saving.");
      return;
    }
    if (!relationship) {
      setError("Select the relationship to the student before saving.");
      return;
    }
    // The server keeps members whose gender or phone nobody knows
    if (!gender && !isServerApiMode) {
      setError("Select a gender before saving.");
      return;
    }
    const phoneDigits = phone.replace(/\D/g, "");
    if (phoneDigits.length < 9 && phone.trim() !== (original?.phone ?? "") && !(isServerApiMode && !phone.trim())) {
      setError("Enter a valid phone number before saving.");
      return;
    }
    const trimmedEmail = email.trim();
    if (trimmedEmail && !EMAIL_RE.test(trimmedEmail)) {
      setError("Enter a valid email address, or leave the email field blank.");
      return;
    }
    if (!submitLock.claim()) return;
    try {
      const member: FamilyMember = {
        id: memberId,
        version: original?.version,
        name: trimmedName,
        initials: initialsOf(trimmedName),
        relationship,
        gender: gender || undefined,
        dob: resolvedDob,
        age: computedAge,
        maritalStatus: maritalStatus || undefined,
        occupation: occupation.trim() || undefined,
        employmentStatus: employmentStatus || undefined,
        phone: phone.trim() || undefined,
        email: trimmedEmail || undefined,
        educationLevel: educationLevel || undefined,
        monthlyIncome: monthlyIncome || undefined,
        idNumber: idNumber.trim() || undefined,
        notes: notes.trim() || undefined,
        addedBy: editing?.addedBy ?? user.name,
        dateAdded: editing?.dateAdded ?? formatDate(localTodayIso()),
        avatarColor: editing?.avatarColor,
        status: editing?.status ?? "Active",
      };
      await saveFamilyMember(beneficiaryId, member, original, keyFor(JSON.stringify(member)));
      void queryClient.invalidateQueries({ queryKey: ["beneficiary", beneficiaryId, "overview"] });
      void queryClient.invalidateQueries({ queryKey: ["beneficiary", beneficiaryId, "timeline"] });
      void navigate(backHref, { replace: true });
    } catch (err) {
      submitLock.release();
      setError(err instanceof UserFacingError ? err.message : "Could not save this family member.");
    }
  };

  if (isArchived) {
    return (
      <div className="mx-auto max-w-3xl space-y-4 rounded-xl border border-line bg-surface p-6">
        <Button onClick={() => navigate(backHref)} variant="link">
          <ArrowLeft className="size-4" /> Back to Family
        </Button>
        <h1 className="text-xl font-bold text-ink">Archived beneficiary</h1>
        <p className="text-sm text-ink-soft">
          Restore this beneficiary before adding or editing family members.
        </p>
      </div>
    );
  }

  const livePreview: FamilyMember = {
    id: editing?.id ?? "preview",
    name: fullName.trim() || "New Family Member",
    initials: fullName.trim() ? initialsOf(fullName) : "NM",
    relationship: relationship || "Other",
    gender: gender || undefined,
    dob: resolvedDob,
    age: computedAge,
    maritalStatus: maritalStatus || undefined,
    occupation: occupation.trim() || undefined,
    phone: phone.trim() || undefined,
    employmentStatus: employmentStatus || undefined,
    monthlyIncome: monthlyIncome || undefined,
    educationLevel: educationLevel || undefined,
    email: email.trim() || undefined,
    idNumber: idNumber.trim() || undefined,
    notes: notes.trim() || undefined,
    grade: editing?.grade,
    school: editing?.school,
    avatarColor: editing?.avatarColor,
    status: editing?.status,
    addedBy: editing?.addedBy ?? user.name,
    dateAdded: editing?.dateAdded ?? formatDate(localTodayIso()),
  };

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <Button onClick={() => navigate(backHref)} variant="link">
        <ArrowLeft className="size-4" /> Back to Family
      </Button>

      <div>
        <h1 className="text-2xl font-bold text-ink">
          {editing ? "Edit Family Member" : "Add Family Member"}
        </h1>
        <p className="text-sm text-ink-soft">
          Enter the family member's details.
        </p>
      </div>

      <BeneficiaryHeader
        name={headerBeneficiary.name}
        initials={headerBeneficiary.initials}
        status={headerBeneficiary.status}
        typeBadge={headerBeneficiary.typeBadge}
        id={headerBeneficiary.id}
        info={headerBeneficiary.info}
        showActions={false}
      />

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <form noValidate onSubmit={(e) => void handleSave(e)} className="space-y-5 rounded-xl border border-line bg-surface p-4 lg:col-span-2">
          <h2 className="text-sm font-semibold text-ink">
            Family Member Information
          </h2>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-name`} className={labelClass}>
                Full Name <span className="text-brand-red">*</span>
              </label>
              <input
                id={`${fieldId}-name`}
                autoComplete="name"
                maxLength={120}
                value={fullName}
                onChange={(e) => {
                  setFullName(e.target.value);
                  if (error) setError(null);
                }}
                placeholder="e.g. Nancy Kamau"
                className={inputClass}
              />
            </div>
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-rel`} className={labelClass}>
                Relationship to Student{" "}
                <span className="text-brand-red">*</span>
              </label>
              <Select
                id={`${fieldId}-rel`}
                value={relationship}
                onChange={(v) => {
                  setRelationship(v);
                  if (error) setError(null);
                }}
              >
                <option value="" disabled>
                  Select relationship
                </option>
                {withStored(relationships, original?.relationship).map((r) => (
                  <option key={r} value={r}>
                    {r}
                  </option>
                ))}
              </Select>
            </div>
            <RadioGroup
              name="gender"
              legend={
                <>
                  Gender {!isServerApiMode && <span className="text-brand-red">*</span>}
                </>
              }
              options={withStored(genders, original?.gender)}
              value={gender}
              onChange={(v) => {
                setGender(v);
                if (error) setError(null);
              }}
            />
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-dob`} className={labelClass}>Date of Birth</label>
              <DateField
                id={`${fieldId}-dob`}
                value={dobIso}
                onChange={(iso) => {
                  setDobIso(iso);
                  setDobTouched(true);
                }}
                max={localTodayIso()}
              />
            </div>
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-age`} className={labelClass}>Age</label>
              <input
                id={`${fieldId}-age`}
                disabled
                value={computedAge !== undefined ? `${computedAge} years` : ""}
                placeholder="Auto-calculated"
                className={inputClass}
              />
            </div>
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-marital`} className={labelClass}>Marital Status</label>
              <Select
                id={`${fieldId}-marital`}
                value={maritalStatus}
                onChange={(v) => setMaritalStatus(v)}
              >
                <option value="" disabled>
                  Select marital status
                </option>
                {withStored(maritalStatuses, original?.maritalStatus).map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </Select>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-occ`} className={labelClass}>Occupation</label>
              <input
                id={`${fieldId}-occ`}
                maxLength={120}
                value={occupation}
                onChange={(e) => setOccupation(e.target.value)}
                placeholder="e.g. Tailor"
                className={inputClass}
              />
            </div>
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-emp`} className={labelClass}>Employment Status</label>
              <Select
                id={`${fieldId}-emp`}
                value={employmentStatus}
                onChange={(v) => setEmploymentStatus(v)}
              >
                <option value="" disabled>
                  Select employment status
                </option>
                {withStored(employmentStatuses, original?.employmentStatus).map((e) => (
                  <option key={e} value={e}>
                    {e}
                  </option>
                ))}
              </Select>
            </div>
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-phone`} className={labelClass}>
                Phone Number {!isServerApiMode && <span className="text-brand-red">*</span>}
              </label>
              <input
                id={`${fieldId}-phone`}
                type="tel"
                inputMode="tel"
                autoComplete="tel"
                value={phone}
                onChange={(e) => {
                  setPhone(formatPhone(e.target.value));
                  if (error) setError(null);
                }}
                placeholder="e.g. +254 722 456 789"
                className={inputClass}
              />
            </div>
          </div>

          <div className="space-y-1.5">
            <label htmlFor={`${fieldId}-email`} className={labelClass}>Email (Optional)</label>
            <input
              id={`${fieldId}-email`}
              type="email"
              autoComplete="email"
              autoCapitalize="none"
              spellCheck={false}
              maxLength={254}
              value={email}
              onChange={(e) => {
                setEmail(e.target.value);
                if (error) setError(null);
              }}
              placeholder="e.g. nancy.kamau@example.com"
              className={inputClass}
            />
          </div>

          <h3 className="border-t border-line pt-5 text-sm font-semibold text-ink">
            Additional Information
          </h3>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-edu`} className={labelClass}>Education Level</label>
              <Select
                id={`${fieldId}-edu`}
                value={educationLevel}
                onChange={(v) => setEducationLevel(v)}
              >
                <option value="" disabled>
                  Select education level
                </option>
                {withStored(educationLevels, original?.educationLevel).map((e) => (
                  <option key={e} value={e}>
                    {e}
                  </option>
                ))}
              </Select>
            </div>
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-income`} className={labelClass}>Monthly Income</label>
              <Select
                id={`${fieldId}-income`}
                value={monthlyIncome}
                onChange={(v) => setMonthlyIncome(v)}
              >
                <option value="" disabled>
                  Select income range
                </option>
                {withStored(incomeRanges, original?.monthlyIncome).map((i) => (
                  <option key={i} value={i}>
                    {i}
                  </option>
                ))}
              </Select>
            </div>
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-idnum`} className={labelClass}>ID Number (Optional)</label>
              <input
                id={`${fieldId}-idnum`}
                autoComplete="off"
                spellCheck={false}
                maxLength={32}
                value={idNumber}
                onChange={(e) => setIdNumber(e.target.value)}
                placeholder="e.g. 12345678"
                className={inputClass}
              />
            </div>
          </div>

          <div className="space-y-1.5">
            <label htmlFor={`${fieldId}-notes`} className={labelClass}>Notes (Optional)</label>
            <TextArea
              id={`${fieldId}-notes`}
              value={notes}
              maxLength={isServerApiMode ? 4000 : 500}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Add any additional notes about this family member..."
              rows={3}
            />
          </div>

          {error && (
            <p
              role="alert"
              className="rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger"
            >
              {error}
            </p>
          )}
          <div className="flex justify-end gap-3 border-t border-line pt-5">
            <Button type="button" variant="secondary" onClick={() => navigate(backHref)}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" disabled={submitLock.busy}>
              Save Member
            </Button>
          </div>
        </form>

        <div className="space-y-6">
          <FamilyMemberSummaryCard
            member={livePreview}
            variant="edit"
            onViewAll={() => navigate(backHref)}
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
