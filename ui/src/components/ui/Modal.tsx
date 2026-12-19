import { type ReactNode } from "react";
import { X } from "lucide-react";
import { useDialog } from "./useDialog";

interface ModalProps {
  open: boolean;
  onClose: () => void;
  title: string;
  icon?: ReactNode;
  size?: "sm" | "md" | "lg";
  children: ReactNode;
  footer?: ReactNode;
}

const sizes = { sm: "max-w-sm", md: "max-w-lg", lg: "max-w-2xl" };

export function Modal({
  open,
  onClose,
  title,
  icon,
  size = "md",
  children,
  footer,
}: ModalProps) {
  const { dialogRef, bodyRef, titleId } = useDialog(open, onClose);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div
        className="absolute inset-0 bg-brand-navy/40"
        onClick={onClose}
        aria-hidden="true"
      />
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className={`relative w-full ${sizes[size]} max-h-[90vh] overflow-y-auto rounded-xl bg-surface shadow-xl outline-none`}
      >
        <div className="flex items-center justify-between gap-3 border-b border-line px-6 py-4">
          <h2
            id={titleId}
            className="flex items-center gap-2 text-base font-semibold text-ink"
          >
            {icon}
            {title}
          </h2>
          <button
            onClick={onClose}
            aria-label="Close"
            className="rounded-md p-1 text-ink-soft hover:bg-surface-muted"
          >
            <X className="size-5" />
          </button>
        </div>

        <div ref={bodyRef} className="px-6 py-5">
          {children}
        </div>

        {footer && (
          <div className="flex justify-end gap-3 border-t border-line px-6 py-4">
            {footer}
          </div>
        )}
      </div>
    </div>
  );
}

export function ModalButton({
  variant = "secondary",
  className = "",
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "danger";
}) {
  const styles = {
    primary: "bg-action text-white hover:bg-action-hover",
    secondary: "border border-line bg-surface text-ink hover:bg-surface-muted",
    danger: "bg-brand-red text-white hover:bg-brand-red/90",
  };
  return (
    <button
      className={`rounded-lg px-5 py-3 text-sm font-medium transition-colors cursor-pointer disabled:cursor-not-allowed disabled:opacity-50 ${styles[variant]} ${className}`}
      {...props}
    />
  );
}
