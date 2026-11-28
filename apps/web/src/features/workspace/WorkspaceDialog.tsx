import { useEffect, useRef, type ReactNode } from 'react';

export function WorkspaceDialog({
  title,
  pending = false,
  close,
  children,
}: {
  title: string;
  pending?: boolean;
  close: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);
  return (
    <dialog
      ref={ref}
      className="workspace-dialog"
      aria-label={title}
      onCancel={(event) => {
        if (pending) event.preventDefault();
        else close();
      }}
    >
      {children}
    </dialog>
  );
}
