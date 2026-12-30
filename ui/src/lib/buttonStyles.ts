export type ButtonVariant = 'primary' | 'secondary' | 'danger' | 'ghost' | 'danger-ghost' | 'link'
export type ButtonSize = 'sm' | 'md' | 'lg'
export type IconButtonTone = 'neutral' | 'danger'

const base =
  'inline-flex shrink-0 items-center justify-center whitespace-nowrap font-semibold transition disabled:cursor-not-allowed disabled:opacity-50'

const variants: Record<ButtonVariant, string> = {
  primary: 'bg-action text-white hover:bg-action-hover',
  secondary: 'border border-line bg-surface text-ink hover:bg-surface-muted',
  danger: 'bg-danger text-white hover:bg-danger/90',
  ghost: 'text-action hover:bg-action/10',
  'danger-ghost': 'text-danger hover:bg-danger/10',
  link: 'text-action hover:text-action-hover',
}

// Size tokens: text, icon and gap (all buttons), then the box (height, padding,
// radius) and the press scale, which a link-style button goes without
const content: Record<ButtonSize, string> = {
  sm: 'text-[0.8125rem] gap-1.5 [&_svg]:size-3.5',
  md: 'text-sm gap-2 [&_svg]:size-4',
  lg: 'text-sm gap-2 [&_svg]:size-[18px]',
}
const box: Record<ButtonSize, string> = {
  sm: 'h-8 px-3 rounded-md active:scale-[0.97]',
  md: 'h-9 px-4 rounded-lg active:scale-[0.975]',
  lg: 'h-10 px-5 rounded-lg active:scale-[0.98]',
}
// Icon-only buttons are squares of the same heights
const square: Record<ButtonSize, string> = {
  sm: 'size-8 rounded-md active:scale-[0.97]',
  md: 'size-9 rounded-lg active:scale-[0.975]',
  lg: 'size-10 rounded-lg active:scale-[0.98]',
}

const tones: Record<IconButtonTone, string> = {
  neutral: 'text-ink-soft hover:bg-surface-muted hover:text-ink',
  danger: 'text-danger hover:bg-danger/10',
}

/** The classes of a button, for a router Link that should look like one. */
export function buttonClass(variant: ButtonVariant = 'secondary', size: ButtonSize = 'md', className = '') {
  return `${base} ${variants[variant]} ${content[size]} ${variant === 'link' ? '' : box[size]} ${className}`.trim()
}

export function iconButtonClass(tone: IconButtonTone = 'neutral', size: ButtonSize = 'sm', className = '') {
  return `${base} ${tones[tone]} ${content[size]} ${square[size]} ${className}`.trim()
}
