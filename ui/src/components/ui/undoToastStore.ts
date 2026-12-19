import { useSyncExternalStore } from 'react'

export interface Toast {
  id: number
  message: string
  undo?: () => void
}

export const lifetime = 6000
let current: Toast | null = null
let nextId = 1
const listeners = new Set<() => void>()
const emit = () => listeners.forEach((l) => l())

export function showUndoToast(message: string, undo?: () => void) {
  current = { id: nextId++, message, undo }
  emit()
}

export const dismissToast = (id: number) => {
  if (current?.id !== id) return
  current = null
  emit()
}

const subscribe = (l: () => void) => {
  listeners.add(l)
  return () => listeners.delete(l)
}

export const useCurrentToast = () => useSyncExternalStore(subscribe, () => current)
