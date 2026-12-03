import { useEffect, useRef, type ReactNode } from "react";
import type { LucideIcon } from "lucide-react";
import { ApiError, categories, type Source } from "../api/client";
import { useSession } from "../stores/workspace";
export function IconButton({
  icon: Icon,
  label,
  onClick,
  disabled = false,
}: {
  icon: LucideIcon;
  label: string;
  onClick: () => void;
  disabled?: boolean;
}) {
  return (
    <button
      className="icon-button"
      data-tooltip={label}
      aria-label={label}
      onClick={onClick}
      disabled={disabled}
    >
      <Icon size={18} />
    </button>
  );
}
export function ErrorBox({
  error,
  retry,
}: {
  error: unknown;
  retry?: () => void;
}) {
  return (
    <div className="error-box" role="alert">
      <strong>
        {error instanceof ApiError ? error.message : "Операция не выполнена"}
      </strong>
      {retry && <button onClick={retry}>Повторить</button>}
    </div>
  );
}
export function Status({ source }: { source: Source }) {
  const check = useSession((s) => s.checks[source.id]);
  const code =
    check && check.version !== source.updated_at
      ? "stale"
      : (check?.code ?? "unchecked");
  return (
    <span
      className={`badge ${code === "success" ? "success" : code === "running" ? "running" : code === "unchecked" || code === "stale" ? "neutral" : "error"}`}
    >
      {categories[code]}
    </span>
  );
}
export function Dialog({
  title,
  children,
  onClose,
}: {
  title: string;
  children: ReactNode;
  onClose: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    ref.current?.showModal();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-label={title}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
    >
      <h2>{title}</h2>
      {children}
    </dialog>
  );
}
