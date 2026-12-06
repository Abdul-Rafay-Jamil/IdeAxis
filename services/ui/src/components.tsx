import { useEffect, useRef, type ReactNode } from "react";
import { ArrowUpRight, CircleAlert, Command, LoaderCircle, X, type LucideIcon } from "lucide-react";
import { statusLabels, type Status } from "./api";

const tones: Record<Status, string> = {
  succeeded: "success", failed: "danger", cancelled: "neutral",
  waiting_for_approval: "warning", waiting_for_answer: "warning",
  queued: "neutral", running: "accent",
};

export function Brand() {
  return <span className="brand"><span className="brand-mark"><Command size={18} strokeWidth={2.4} /></span>IdeAxis</span>;
}
export function IconTile({ icon: Icon, tone = "" }: { icon: LucideIcon; tone?: string }) {
  return <span aria-hidden="true" className={`icon-tile ${tone}`}><Icon size={22} strokeWidth={1.8} /></span>;
}
export function Badge({ status }: { status: Status }) {
  return <span className={`badge ${tones[status]}`}><span className="badge-dot" />{statusLabels[status]}</span>;
}
export function Alert({ children }: { children: ReactNode }) {
  return <div className="alert" role="alert"><CircleAlert size={17} aria-hidden="true" /> <div>{children}</div></div>;
}
export function Busy({ children }: { children: ReactNode }) {
  return <span className="busy"><LoaderCircle size={17} aria-hidden="true" />{children}</span>;
}
export function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    if (dialog && !dialog.open) dialog.showModal();
    return () => { if (dialog?.open) dialog.close(); };
  }, []);
  return (
    <dialog ref={ref} aria-labelledby="dialog-title" onCancel={(event) => { event.preventDefault(); onClose(); }}>
      <div className="dialog-heading">
        <h2 id="dialog-title">{title}</h2>
        <button className="icon-button" type="button" aria-label="Close dialog" onClick={onClose}><X size={19} /></button>
      </div>
      {children}
    </dialog>
  );
}
export function ExternalArrow() {
  return <span className="action-arrow" aria-hidden="true"><ArrowUpRight size={19} /></span>;
}
