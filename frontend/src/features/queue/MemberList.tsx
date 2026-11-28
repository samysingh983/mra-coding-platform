import { errorMessage } from "../../api/client";
import { formatDate } from "../../types";
import type { MemberQueuePage } from "./queueTypes";

interface Props {
  page: MemberQueuePage | undefined;
  isLoading: boolean;
  isFetching: boolean;
  error: unknown;
  selectedMemberId: string | undefined;
  pageNumber: number;
  onSelect: (memberId: string) => void;
  onNext: () => void;
  onPrevious: () => void;
}

export default function MemberList(props: Props) {
  const { page, isLoading, isFetching, error, selectedMemberId, pageNumber, onSelect, onNext, onPrevious } = props;

  const total = page ? `${page.total_members.toLocaleString()}${page.total_is_capped ? "+" : ""}` : "…";

  return (
    <div className="queue-list">
      <div className="queue-list-header">
        <strong>{total} members</strong>
        <span className="muted small">{isFetching && !isLoading ? "Refreshing…" : `Page ${pageNumber}`}</span>
        <span className="spacer" />
        <button type="button" className="btn btn-sm" disabled={pageNumber === 1} onClick={onPrevious}>
          ← Previous
        </button>
        <button type="button" className="btn btn-sm" disabled={!page?.next_cursor} onClick={onNext}>
          Next →
        </button>
      </div>

      {error ? (
        <div className="alert alert-error">Could not load the queue: {errorMessage(error)}</div>
      ) : isLoading ? (
        <div className="center muted">Loading members…</div>
      ) : !page || page.items.length === 0 ? (
        <div className="center muted">No members match these filters.</div>
      ) : (
        <div className="table-wrap queue-scroll">
          <table className="table queue-member-table">
            <thead>
              <tr>
                <th>Member</th>
                <th>DOB</th>
                <th>Payers</th>
                <th title="Open opportunities matching the filters">Open</th>
                <th>Flags</th>
              </tr>
            </thead>
            <tbody>
              {page.items.map((m) => (
                <tr
                  key={m.member_id}
                  className={m.member_id === selectedMemberId ? "selected clickable" : "clickable"}
                  onClick={() => onSelect(m.member_id)}
                >
                  <td>
                    <div className="queue-member-name">{m.full_name}</div>
                    <div className="mono muted small">{m.member_id}</div>
                  </td>
                  <td>{formatDate(m.date_of_birth)}</td>
                  <td>
                    {m.payer_names.join(", ")}
                    {m.payer_names.length > 1 && <span className="badge badge-warn queue-gap">Dual</span>}
                  </td>
                  <td>
                    <span className={m.open_count > 0 ? "queue-count" : "queue-count queue-count-zero"}>
                      {m.open_count}
                    </span>
                    {m.total_count !== m.open_count && <span className="muted small"> / {m.total_count}</span>}
                  </td>
                  <td className="queue-flags">
                    {m.has_drop_off && <span className="badge badge-danger">Dropped</span>}
                    {m.has_conflict && <span className="badge badge-warn">HCC conflict</span>}
                    {m.has_new_evidence && <span className="badge badge-referred_to_provider">New evidence</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
