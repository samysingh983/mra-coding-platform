import type { RowError } from "./api";

// The fields an admin needs to find the row in the source file.
const KEY_FIELDS = ["member_id", "member_name", "icd_10", "payer_name", "source_file"] as const;

export default function RowErrorsTable({ errors }: { errors: RowError[] }) {
  return (
    <div className="table-wrap uploads-errors">
      <table className="table">
        <thead>
          <tr>
            <th>Row #</th>
            <th>Reason</th>
            {KEY_FIELDS.map((f) => (
              <th key={f}>{f}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {errors.map((e) => (
            <tr key={e.row_number}>
              <td className="mono">{e.row_number}</td>
              <td>{e.error}</td>
              {KEY_FIELDS.map((f) => (
                <td key={f} className="small">
                  {String(e.raw_row[f] ?? "") || <span className="muted">—</span>}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
