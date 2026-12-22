import { useSyncExternalStore } from 'react'
import { registerMockReset } from '@/lib/mockStore'
import { subscribeSession } from '@/lib/session'

export interface Toast {
  id: number
  message: string
  undo?: () => void
}

export const lifetime = 6000
let current: Toast | null = null
let nextId = 1
const listeners = new Set<() => void>()
const emit = () => {
  for (const l of [...listeners]) l()
}

export function showUndoToast(message: string, undo?: () => void) {
  if (!message.trim()) return
  current = { id: nextId++, message, undo }
  emit()
}

export const dismissToast = (id: number) => {
  if (current?.id !== id) return
  current = null
  emit()
}

export function clearUndoToast() {
  if (current === null) return
  current = null
  emit()
}

registerMockReset('undoToast', clearUndoToast)
subscribeSession(clearUndoToast)

const subscribe = (l: () => void) => {
  listeners.add(l)
  return () => {
    listeners.delete(l)
  }
}

const getSnapshot = () => current

export const useCurrentToast = () => useSyncExternalStore(subscribe, getSnapshot, getSnapshot)
