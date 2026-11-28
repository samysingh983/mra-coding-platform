// Full disposition audit trail for one opportunity (newest first). Visible to coders and admins.
import { useQuery } from "@tanstack/react-query";
import { errorMessage } from "../../api/client";
import { formatDateTime, STATUS_LABELS } from "../../types";
import { fetchHistory, historyQueryKey } from "./api";

export default function HistoryTimeline({ opportunityId }: { opportunityId: number }) {
  const history = useQuery({ queryKey: historyQueryKey(opportunityId), queryFn: () => fetchHistory(opportunityId) });

  if (history.isPending) return <div className="muted small">Loading history…</div>;
  if (history.isError) return <div className="alert alert-error">{errorMessage(history.error)}</div>;
  if (history.data.length === 0) return <div className="muted small">No dispositions yet</div>;

  return (
    <ol className="disp-timeline">
      {history.data.map((e) => (
        <li key={e.id}>
          <div className="row disp-timeline-head">
            <span className={`badge badge-${e.previous_status}`}>{STATUS_LABELS[e.previous_status]}</span>
            <span aria-hidden>→</span>
            <span className={`badge badge-${e.new_status}`}>{STATUS_LABELS[e.new_status]}</span>
          </div>
          <div className="disp-timeline-note">{e.note}</div>
          <div className="muted small" title={e.user_email}>
            {e.user_full_name} · {formatDateTime(e.created_at)}
          </div>
        </li>
      ))}
    </ol>
  );
}
