import { graduateRows } from './graduates'

export interface PortalGraduate {
  id: string
  name: string
}

export const portalGraduates = (): PortalGraduate[] => graduateRows().map((g) => ({ id: g.id, name: g.name }))

export const isPortalGraduate = (graduateId: string) => portalGraduates().some((g) => g.id === graduateId)
