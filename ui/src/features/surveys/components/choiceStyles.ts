/** A radio button drawn as a button. The filled shape behind the chosen one is the marker of its ChoiceGroup. */
const choice =
  'relative flex cursor-pointer items-center text-sm text-ink transition-colors select-none has-checked:text-white ' +
  'has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-action has-disabled:cursor-not-allowed ' +
  // Forced colours take the background away
  'forced-colors:has-checked:outline-4 '

/** With the options below: as high as a field or button beside it, and enough for a thumb on a phone. */
export const trayClass = 'rounded-lg border border-line bg-line/40 p-[3px]'
export const inTrayClass = `${choice} min-h-9 grow justify-center rounded-md text-center font-medium has-enabled:not-has-checked:hover:bg-surface/70 sm:min-h-7`

/** An option with a border of its own, of the same height. */
export const aloneClass = `${choice} min-h-11 rounded-lg border border-line px-4 py-1.5 wrap-anywhere has-checked:border-action has-enabled:not-has-checked:hover:border-action sm:min-h-9`

/** The buttons under the questions grow with the options on a phone. */
export const thumbClass = 'max-sm:h-11'
