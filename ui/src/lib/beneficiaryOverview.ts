import type { BeneficiarySummary } from './beneficiaryList'
import { currentTerm, fetchBeneficiaryProgress, type EducationProgressRow } from './educationProgress'
import { contactWindowDays, fetchBeneficiaryEngagement, type BeneficiaryEngagement } from './engagement'

export interface BeneficiaryOverview {
  progress: EducationProgressRow | null
  engagement: BeneficiaryEngagement
  attention: string[]
}

function attentionPoints(progress: EducationProgressRow | null, engagement: BeneficiaryEngagement) {
  const points: string[] = []
  if (engagement.overdue) {
    const since = engagement.daysSinceContact === null ? 'No contact recorded' : `No contact in ${engagement.daysSinceContact} days`
    points.push(`${since}. Contact is due every ${contactWindowDays} days.`)
  }
  if (progress?.reportCard === 'Missing') points.push(`${currentTerm} report card not received.`)
  if (progress?.trend === 'Declining' && progress.change !== null) {
    points.push(`Results down ${Math.abs(progress.change)} points since the previous term.`)
  }
  return points
}

export async function fetchBeneficiaryOverview(beneficiary: BeneficiarySummary): Promise<BeneficiaryOverview> {
  const [progress, engagement] = await Promise.all([
    fetchBeneficiaryProgress(beneficiary),
    fetchBeneficiaryEngagement(beneficiary),
  ])
  return { progress, engagement, attention: attentionPoints(progress, engagement) }
}
