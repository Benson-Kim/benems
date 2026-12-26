import { QuietNote } from './parts'

/** What stands in place of an event's money for someone who may not see it, or an event the server does not know yet. */
export function EventNote({ title, keepsEvent }: Readonly<{ title: string; keepsEvent: boolean }>) {
  return (
    <section aria-label={title} className="space-y-1">
      <h2 className="text-sm font-semibold text-ink">{title}</h2>
      <QuietNote>
        {keepsEvent ? "Only event, mission, retreat or leadership coordinators can see an event's finances." : 'Money can be recorded here once this event is kept on the server.'}
      </QuietNote>
    </section>
  )
}
