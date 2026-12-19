import { QueryClientProvider } from '@tanstack/react-query'
import { BrowserRouter, Routes, Route } from 'react-router-dom'
import { queryClient } from '@/lib/queryClient'
import { Shell } from '@/components/layout/Shell'
import { BeneficiaryDocuments } from '@/pages/BeneficiaryDocuments'
import { BeneficiariesList } from '@/pages/BeneficiariesList'
import { Graduates } from '@/pages/Graduates'
import { AcademicProgress } from '@/pages/AcademicProgress'
import { Dashboard } from '@/pages/Dashboard'
import { EducationProgress } from '@/pages/EducationProgress'
import { Engagement } from '@/pages/Engagement'
import { Volunteers } from '@/pages/Volunteers'
import { TeamDuties } from '@/pages/TeamDuties'
import { Scholarships } from '@/pages/Scholarships'
import { MissionTrips } from '@/pages/MissionTrips'
import { MissionWorkspace } from '@/pages/MissionWorkspace'
import { Events } from '@/pages/Events'
import { EventDetail } from '@/pages/EventDetail'
import { Schools } from '@/pages/Schools'
import { SchoolCommunications } from '@/pages/SchoolCommunications'
import { Reports } from '@/pages/Reports'
import { MetricDefinitions } from '@/pages/MetricDefinitions'
import { ReportLabels } from '@/pages/ReportLabels'
import { PublicProjection } from '@/pages/PublicProjection'
import { Exports } from '@/pages/Exports'
import { RoleDefinitions } from '@/pages/RoleDefinitions'
import { UsersRoles } from '@/pages/UsersRoles'
import { MySurveys } from '@/pages/MySurveys'
import { MyTranscripts } from '@/pages/MyTranscripts'
import { MyApply } from '@/pages/MyApply'
import { MyAwards } from '@/pages/MyAwards'
import { MyMessages } from '@/pages/MyMessages'
import { Settings } from '@/pages/Settings'
import { Messages } from '@/pages/Messages'
import { NotFound } from '@/pages/NotFound'
import { AddFamilyNote } from '@/pages/AddFamilyNote'
import { AddFamilyMemberNote } from '@/pages/AddFamilyMemberNote'
import { AddEditFamilyMember } from '@/pages/AddEditFamilyMember'
import { AcademicRecordDetails } from '@/pages/AcademicRecordDetails'
import { EditAcademicRecord } from '@/pages/EditAcademicRecord'
import { UploadReportCard } from '@/pages/UploadReportCard'
import { AddObservation } from '@/pages/AddObservation'

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Shell>
          <Routes>
            <Route path="/" element={<Dashboard />} />
            <Route path="/beneficiaries" element={<BeneficiariesList />} />
            <Route path="/beneficiaries/:beneficiaryId" element={<BeneficiaryDocuments />} />
            <Route path="/graduates" element={<Graduates />} />
            <Route path="/academic-progress" element={<AcademicProgress />} />
            <Route path="/family/note" element={<AddFamilyNote />} />
            <Route path="/family/member-note" element={<AddFamilyMemberNote />} />
            <Route path="/family/member/new" element={<AddEditFamilyMember />} />
            <Route path="/family/member/edit" element={<AddEditFamilyMember />} />
            <Route path="/education" element={<EducationProgress />} />
            <Route path="/education/:recordId" element={<AcademicRecordDetails />} />
            <Route path="/education/:recordId/edit" element={<EditAcademicRecord />} />
            <Route path="/education/:recordId/upload-report-card" element={<UploadReportCard />} />
            <Route path="/education/:recordId/observations/new" element={<AddObservation />} />
            <Route path="/engagement" element={<Engagement />} />
            <Route path="/volunteers" element={<Volunteers />} />
            <Route path="/team" element={<TeamDuties />} />
            <Route path="/scholarships" element={<Scholarships />} />
            <Route path="/missions" element={<MissionTrips />} />
            <Route path="/missions/:missionId" element={<MissionWorkspace />} />
            <Route path="/events" element={<Events />} />
            <Route path="/events/:eventId" element={<EventDetail />} />
            <Route path="/schools" element={<Schools />} />
            <Route path="/communications" element={<SchoolCommunications />} />
            <Route path="/reports" element={<Reports />} />
            <Route path="/metric-definitions" element={<MetricDefinitions />} />
            <Route path="/report-labels" element={<ReportLabels />} />
            <Route path="/public-projection" element={<PublicProjection />} />
            <Route path="/exports" element={<Exports />} />
            <Route path="/users" element={<UsersRoles />} />
            <Route path="/role-definitions" element={<RoleDefinitions />} />
            <Route path="/settings" element={<Settings />} />
            <Route path="/messages" element={<Messages />} />
            <Route path="/my/surveys" element={<MySurveys />} />
            <Route path="/my/transcripts" element={<MyTranscripts />} />
            <Route path="/my/apply" element={<MyApply />} />
            <Route path="/my/awards" element={<MyAwards />} />
            <Route path="/my/messages" element={<MyMessages />} />
            <Route path="*" element={<NotFound />} />
          </Routes>
        </Shell>
      </BrowserRouter>
    </QueryClientProvider>
  )
}
