import { StickyNote, MoreVertical, Pencil, Trash2 } from 'lucide-react'
import { Menu, type MenuItem } from '@/components/ui/Menu'
import { useContextMenu } from '@/components/ui/useContextMenu'
import type { FamilyNoteEntry } from '@/lib/familyTypes'
import { Button, IconButton } from '@/components/ui/Button'

interface Props {
  notes: FamilyNoteEntry[]
  onAddNote: () => void
  onEditNote: (n: FamilyNoteEntry) => void
  onDeleteNote: (n: FamilyNoteEntry) => void
}

export function FamilyNotesCard({ notes, onAddNote, onEditNote, onDeleteNote }: Readonly<Props>) {
  const context = useContextMenu()

  const actionsFor = (note: FamilyNoteEntry): MenuItem[] => [
    { label: 'Edit Note', icon: Pencil, onClick: () => onEditNote(note) },
    { label: 'Delete Note', icon: Trash2, onClick: () => onDeleteNote(note), variant: 'danger', divider: true },
  ]

  return (
    <div className="rounded-xl border border-line bg-surface p-5">
      <div className="mb-4 flex items-center justify-between">
        <div className="flex items-center gap-2.5">
          <span className="flex size-8 items-center justify-center rounded-lg bg-action/10 text-action">
            <StickyNote className="size-4" />
          </span>
          <h2 className="text-base font-semibold text-ink">Family Notes</h2>
        </div>
        <Button onClick={onAddNote} variant="link">
          Add Note
        </Button>
      </div>

      {notes.length === 0 ? (
        <p className="rounded-lg bg-surface-muted px-4 py-6 text-center text-sm text-ink-soft">No notes yet.</p>
      ) : (
        <div className="space-y-3">
          {notes.map((note) => (
            <div
              key={note.id}
              onContextMenu={(e) => context.openAt(e, actionsFor(note), note.id)}
              className={`flex items-start justify-between gap-3 rounded-lg bg-amber-50 px-4 py-3 transition-shadow ${context.activeKey === note.id ? "ring-2 ring-action/25" : ""}`}
            >
              <div>
                <p className="text-sm text-ink">{note.text}</p>
                <p className="mt-1 text-xs text-ink-soft">
                  By {note.author} &middot; {note.timestamp}
                </p>
              </div>
              <Menu
                align="right"
                trigger={
                  <IconButton aria-label="Note actions">
                    <MoreVertical className="size-4" />
                  </IconButton>
                }
                items={actionsFor(note)}
              />
            </div>
          ))}
        </div>
      )}
      {context.menu}
    </div>
  )
}
