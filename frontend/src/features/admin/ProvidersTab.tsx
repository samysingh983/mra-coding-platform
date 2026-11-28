import type { AdminProvider } from "./api";

interface Props {
  providers: AdminProvider[];
}

/** Provider -> coder coverage. The warning badge is how an admin spots work nobody can see. */
export default function ProvidersTab({ providers }: Props) {
  if (providers.length === 0) {
    return <div className="card muted">No providers yet. They are created when a CSV is uploaded.</div>;
  }

  const unassigned = providers.filter((p) => p.unassigned_work);

  return (
    <div className="stack">
      {unassigned.length > 0 && (
        <div className="alert alert-warn">
          {unassigned.length} provider{unassigned.length === 1 ? " has" : "s have"} open opportunities but no active
          coder: {unassigned.map((p) => p.name).join(", ")}. Assign a coder from the Users tab.
        </div>
      )}
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>Provider</th>
              <th>Group</th>
              <th>Assigned coders</th>
              <th className="num">Open opportunities</th>
            </tr>
          </thead>
          <tbody>
            {providers.map((p) => (
              <tr key={p.id}>
                <td>
                  {p.name}{" "}
                  {p.unassigned_work && <span className="badge badge-warn">Unassigned work</span>}
                </td>
                <td>{p.provider_group}</td>
                <td>
                  {p.coders.length === 0 ? (
                    <span className="muted small">No coder assigned</span>
                  ) : (
                    <div className="chips">
                      {p.coders.map((c) => (
                        <span
                          key={c.id}
                          className={`chip ${c.is_active ? "" : "chip-inactive"}`}
                          title={c.is_active ? c.email : `${c.email} (inactive)`}
                        >
                          {c.full_name}
                          {!c.is_active && " (inactive)"}
                        </span>
                      ))}
                    </div>
                  )}
                </td>
                <td className="num">{p.open_opportunities}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
