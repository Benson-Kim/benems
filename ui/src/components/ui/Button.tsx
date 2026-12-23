import type { ButtonHTMLAttributes } from 'react'
import {
  buttonClass,
  iconButtonClass,
  type ButtonSize,
  type ButtonVariant,
  type IconButtonTone,
} from '@/lib/buttonStyles'

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & { variant?: ButtonVariant; size?: ButtonSize }

/** Never submits a form unless asked to with `type="submit"`. */
export function Button({ variant = 'secondary', size = 'md', type = 'button', className = '', ...props }: ButtonProps) {
  return <button type={type} className={buttonClass(variant, size, className)} {...props} />
}

type IconButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  /** Icon-only buttons need a name for screen readers */
  'aria-label': string
  tone?: IconButtonTone
  size?: ButtonSize
}

/** A square button holding just an icon: row actions, close, header tools. */
export function IconButton({ tone = 'neutral', size = 'sm', type = 'button', className = '', ...props }: IconButtonProps) {
  // The label doubles as the hover tooltip
  return <button type={type} data-tooltip={props['aria-label']} className={iconButtonClass(tone, size, className)} {...props} />
}
