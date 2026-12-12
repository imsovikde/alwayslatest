import React, { useEffect, useRef } from 'react';

const FOCUSABLE_SELECTOR = [
  'button:not([disabled])',
  '[href]',
  'input:not([disabled]):not([type="hidden"])',
  'select:not([disabled])',
  'textarea:not([disabled])',
  '[tabindex]:not([tabindex="-1"])',
].join(', ');

export function ModalDialog({ open, onClose, ariaLabel, returnFocusRef, children }) {
  const dialogRef = useRef(null);
  const previousActiveElementRef = useRef(null);
  const wasOpenRef = useRef(false);
  const onCloseRef = useRef(onClose);
  const returnFocusRefLatest = useRef(returnFocusRef);

  useEffect(() => {
    onCloseRef.current = onClose;
  }, [onClose]);

  useEffect(() => {
    returnFocusRefLatest.current = returnFocusRef;
  }, [returnFocusRef]);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return undefined;

    const handleCancel = (event) => {
      event.preventDefault();
      onCloseRef.current?.();
    };

    dialog.addEventListener('cancel', handleCancel);
    return () => {
      dialog.removeEventListener('cancel', handleCancel);
    };
  }, []);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return undefined;

    if (open) {
      const activeElement = document.activeElement;
      if (activeElement instanceof HTMLElement && !dialog.contains(activeElement)) {
        previousActiveElementRef.current = activeElement;
      }

      if (!dialog.open) {
        dialog.showModal();
      }
      wasOpenRef.current = true;

      const originalOverflow = document.body.style.overflow;
      document.body.style.overflow = 'hidden';

      const firstFocusable = dialog.querySelector(FOCUSABLE_SELECTOR);
      if (firstFocusable instanceof HTMLElement) {
        firstFocusable.focus();
      } else {
        dialog.focus();
      }

      return () => {
        document.body.style.overflow = originalOverflow;
        if (dialog.open) {
          dialog.close();
        }
      };
    }

    if (dialog.open) {
      dialog.close();
    }

    if (wasOpenRef.current) {
      wasOpenRef.current = false;
      const explicitTarget = returnFocusRefLatest.current?.current;
      const fallbackTarget = previousActiveElementRef.current;
      previousActiveElementRef.current = null;

      const target =
        (explicitTarget?.isConnected ? explicitTarget : null) ||
        (fallbackTarget?.isConnected ? fallbackTarget : null);

      if (target && typeof target.focus === 'function') {
        target.focus();
      }
    }

    return undefined;
  }, [open]);

  const handleBackdropClick = (event) => {
    if (event.target === dialogRef.current) {
      onClose?.();
    }
  };

  return (
    <dialog
      ref={dialogRef}
      aria-label={ariaLabel}
      tabIndex={-1}
      onClick={handleBackdropClick}
      className="fixed inset-0 m-0 h-full w-full max-h-none max-w-none border-0 p-3.5 sm:p-6 bg-transparent text-foreground open:flex items-center justify-center backdrop:bg-black/75 backdrop:backdrop-blur-xs focus:outline-none"
    >
      {open && (
        <div className="bg-card text-foreground border border-border rounded-2xl w-full max-w-lg p-5 sm:p-6 relative max-h-[88dvh] overflow-y-auto shadow-2xl">
          {children}
        </div>
      )}
    </dialog>
  );
}
