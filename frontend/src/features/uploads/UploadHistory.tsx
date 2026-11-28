import { useState } from "react";
import { errorMessage } from "../../api/client";
import { formatDateTime } from "../../types";
import { useUploadDetail, useUploadHistory, type UploadBatch } from "./api";
import RowErrorsTable from "./RowErrorsTable";

const PAGE_SIZE = 20;

export function StatusBadge({ status }: { status: UploadBatch["status"] }) {
  return <span className={`badge ${status === "completed" ? "badge-confirmed" : "badge-danger"}`}>{status}</span>;
}

export default function UploadHistory() {
  const [offset, setOffset] = useState(0);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const history = useUploadHistory(PAGE_SIZE, offset);

  const toggle = (id: number) => setSelectedId((current) => (current === id ? null : id));

  return (
    <section className="card stack">
      <div className="page-header uploads-history-header">
        <h2>Upload history</h2>
        {history.data && history.data.total > PAGE_SIZE && (
          <div className="row">
            <span className="muted small">
              {offset + 1}–{Math.min(offset + PAGE_SIZE, history.data.total)} of {history.data.total}
            </span>
            <button className="btn btn-sm" disabled={offset === 0} onClick={() => setOffset(offset - PAGE_SIZE)}>
              Newer
            </button>
            <button
              className="btn btn-sm"
              disabled={offset + PAGE_SIZE >= history.data.total}
              onClick={() => setOffset(offset + PAGE_SIZE)}
            >
              Older
            </button>
          </div>
        )}
      </div>

      {history.isLoading && <p className="muted">Loading history…</p>}
      {history.isError && <div className="alert alert-error">{errorMessage(history.error)}</div>}
      {history.data && history.data.items.length === 0 && <p className="muted">No files have been uploaded yet.</p>}

      {history.data && history.data.items.length > 0 && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>File</th>
                <th>Uploaded by</th>
                <th>When</th>
                <th>Status</th>
                <th>Rows</th>
                <th>New</th>
                <th>Merged</th>
                <th>Duplicates</th>
                <th>Rejected</th>
              </tr>
            </thead>
            <tbody>
              {history.data.items.map((b) => (
                <tr
                  key={b.id}
                  className={`uploads-history-row ${b.id === selectedId ? "selected" : ""}`}
                  tabIndex={0}
                  aria-expanded={b.id === selectedId}
                  onClick={() => toggle(b.id)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      toggle(b.id);
                    }
                  }}
                >
                  <td>
                    <div>{b.filename}</div>
                    {b.error_message && <div className="small uploads-error-text">{b.error_message}</div>}
                  </td>
                  <td>
                    <div>{b.uploaded_by.full_name}</div>
                    <div className="small muted">{b.uploaded_by.email}</div>
                  </td>
                  <td className="small">{formatDateTime(b.uploaded_at)}</td>
                  <td>
                    <StatusBadge status={b.status} />
                  </td>
                  <td>{b.total_rows}</td>
                  <td>{b.new_opportunities}</td>
                  <td>{b.merged_rows}</td>
                  <td>{b.duplicate_rows}</td>
                  <td>{b.rejected_rows > 0 ? <span className="badge badge-warn">{b.rejected_rows}</span> : 0}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {selectedId !== null && <BatchErrors batchId={selectedId} />}
    </section>
  );
}

function BatchErrors({ batchId }: { batchId: number }) {
  const detail = useUploadDetail(batchId);

  if (detail.isLoading) return <p className="muted">Loading upload #{batchId}…</p>;
  if (detail.isError) return <div className="alert alert-error">{errorMessage(detail.error)}</div>;
  if (!detail.data) return null;

  const batch = detail.data;
  return (
    <div className="stack">
      <h3>
        Upload #{batch.id}: {batch.filename}
      </h3>
      {batch.error_message && <div className="alert alert-error">{batch.error_message}</div>}
      {batch.warnings.length > 0 && (
        <div className="alert alert-warn">
          <ul className="uploads-warnings">
            {batch.warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </div>
      )}
      {batch.status === "completed" && batch.row_errors.length === 0 && (
        <p className="muted">Every row in this file loaded (or was a duplicate). No rejected rows.</p>
      )}
      {batch.row_errors.length > 0 && <RowErrorsTable errors={batch.row_errors} />}
    </div>
  );
}
