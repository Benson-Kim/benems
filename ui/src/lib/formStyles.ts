// The 9px padding keeps a one-line field 36px tall, the height of a md button beside it.
// Inputs and selects are also pinned to 36px because a native select renders 1px taller
// than the padding alone gives. A field marked aria-invalid shakes once (index.css).
export const inputClass =
  'w-full rounded-lg [&:is(input,select)]:h-9 border border-line bg-surface px-3 py-[9px] text-xs text-ink transition-[border-color,box-shadow] placeholder:text-ink-soft focus:border-action focus:outline-none focus:ring-2 focus:ring-action/15 disabled:cursor-not-allowed disabled:bg-surface-muted disabled:text-ink-soft aria-[invalid=true]:border-danger aria-[invalid=true]:ring-2 aria-[invalid=true]:ring-danger/15'

export const labelClass = 'text-[0.6875rem] font-medium text-ink-soft'
