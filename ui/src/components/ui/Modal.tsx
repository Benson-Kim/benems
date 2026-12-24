import { type ReactNode } from "react";
import { createPortal } from "react-dom";
import { X } from "lucide-react";
import { keepKeysInDialog, useDialog } from "./useDialog";
import { usePresence } from "./usePresence";
import { IconButton } from "@/components/ui/Button";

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
  const { mounted, closing, done } = usePresence(open);

  if (!mounted || typeof document === "undefined" || !document.body) return null;

  return createPortal(
    <div
      inert={closing}
      // Prevent React portal synthetic events from bubbling back to ancestor cards, rows, or forms.
      onClick={(e) => e.stopPropagation()}
      onContextMenu={(e) => e.stopPropagation()}
      onKeyDown={keepKeysInDialog}
      onSubmit={(e) => e.stopPropagation()}
      className={`fixed inset-0 z-50 flex items-center justify-center p-4 ${closing ? "pointer-events-none" : ""}`}
    >
      <div
        className={`absolute inset-0 bg-brand-navy/40 ${closing ? "animate-backdrop-out" : "animate-backdrop-in"}`}
        onClick={() => !closing && onClose()}
        aria-hidden="true"
      />
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        onAnimationEnd={(e) => closing && e.target === e.currentTarget && !e.pseudoElement && e.animationName === "dialog-out" && done()}
        className={`relative w-full ${sizes[size]} max-h-[90vh] overflow-y-auto rounded-xl bg-surface shadow-xl outline-none ${
          closing ? "animate-dialog-out" : "animate-dialog-in"
        }`}
      >
        <div className="flex items-center justify-between gap-3 border-b border-line px-6 py-4">
          <h2
            id={titleId}
            className="flex items-center gap-2 text-base font-semibold text-ink"
          >
            {icon}
            {title}
          </h2>
          <IconButton
            size="md"
            onClick={() => !closing && onClose()}
            aria-label="Close"
          >
            <X className="size-5" />
          </IconButton>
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
    </div>,
    document.body,
  );
}

