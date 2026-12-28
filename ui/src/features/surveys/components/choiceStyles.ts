/** A radio button drawn as a button. Large enough for a thumb on a phone. */
export const choiceClass =
  'relative flex min-h-11 cursor-pointer items-center border border-line bg-surface text-sm text-ink transition-colors select-none ' +
  'has-checked:border-action has-checked:bg-action has-checked:font-medium has-checked:text-white has-enabled:not-has-checked:hover:border-action ' +
  'has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-action has-disabled:cursor-not-allowed has-disabled:opacity-55 ' +
  // Forced colours take the background away
  'forced-colors:has-checked:outline-4'
