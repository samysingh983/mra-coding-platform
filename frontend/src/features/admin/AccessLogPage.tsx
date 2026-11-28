import { useState } from "react";
import { errorMessage } from "../../api/client";
import { formatDateTime } from "../../types";
import { useAccessLog, useAccessLogActions, useAdminUsers, type AccessLogEntry, type AccessLogFilters } from "./api";
import "./admin.css";

/** HIPAA access log: who viewed or changed what, and when. Newest first. */
export default function AccessLogPage() {
  const [filters, setFilters] = useState<AccessLogFilters>({ userId: "", action: "" });
  const log = useAccessLog(filters);
  const users = useAdminUsers();
  const actions = useAccessLogActions();
  const entries = log.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <div className="stack">
      <div className="page-header">
        <div>
          <h1>Access Log</h1>
          <p className="muted small">Every PHI view, disposition, upload, login and admin change. Entries cannot be edited.</p>
        </div>
        <button className="btn" onClick={() => log.refetch()} disabled={log.isFetching}>
          Refresh
        </button>
      </div>

      <div className="row">
        <label>
          User
          <select value={filters.userId} onChange={(e) => setFilters({ ...filters, userId: e.target.value })}>
            <option value="">All users</option>
            {users.data?.map((u) => (
              <option key={u.id} value={u.id}>
                {u.full_name} ({u.email})
              </option>
            ))}
          </select>
        </label>
        <label>
          Action
          <select value={filters.action} onChange={(e) => setFilters({ ...filters, action: e.target.value })}>
            <option value="">All actions</option>
            {actions.data?.map((a) => (
              <option key={a} value={a}>
                {a}
              </option>
            ))}
          </select>
        </label>
      </div>

      {log.isLoading ? (
        <div className="center muted">Loading access log…</div>
      ) : !log.data ? (
        <div className="alert alert-error">{errorMessage(log.error)}</div>
      ) : entries.length === 0 ? (
        <div className="card muted">No entries match these filters.</div>
      ) : (
        <>
          <div className="table-wrap">
            <table className="table access-log">
              <thead>
                <tr>
                  <th>Time</th>
                  <th>User</th>
                  <th>Action</th>
                  <th>Resource</th>
                  <th>IP</th>
                  <th>Details</th>
                </tr>
              </thead>
              <tbody>
                {entries.map((e) => (
                  <LogRow key={e.id} entry={e} />
                ))}
              </tbody>
            </table>
          </div>
          <div className="row">
            <span className="muted small">{entries.length} entries shown</span>
            {log.hasNextPage && (
              <button className="btn" onClick={() => log.fetchNextPage()} disabled={log.isFetchingNextPage}>
                {log.isFetchingNextPage ? "Loading…" : "Load more"}
              </button>
            )}
          </div>
          {log.isError && <div className="alert alert-error">{errorMessage(log.error)}</div>}
        </>
      )}
    </div>
  );
}

function LogRow({ entry }: { entry: AccessLogEntry }) {
  const failed = entry.action === "login_failed";
  return (
    <tr>
      <td className="nowrap">{formatDateTime(entry.created_at)}</td>
      <td>
        {entry.user_email ? (
          <>
            {entry.user_name}
            <div className="muted small">{entry.user_email}</div>
          </>
        ) : (
          <span className="muted">— (not signed in)</span>
        )}
      </td>
      <td>
        <span className={`badge ${failed ? "badge-danger" : ""}`}>{entry.action}</span>
      </td>
      <td className="mono">
        {entry.resource_type ? `${entry.resource_type}${entry.resource_id ? ` ${entry.resource_id}` : ""}` : "—"}
      </td>
      <td className="mono">{entry.ip_address ?? "—"}</td>
      <td className="mono small log-details">{entry.details ? JSON.stringify(entry.details) : ""}</td>
    </tr>
  );
}
