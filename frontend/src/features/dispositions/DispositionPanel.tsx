// CONTRACT between the work queue (C2) and the disposition workflow (C3).
// C2 renders <DispositionPanel> for the selected opportunity in the member drill-down.
// C3 owns the implementation; the props below must not change without updating both sides.
import type { Opportunity } from "../../types";

export interface DispositionPanelProps {
  opportunity: Opportunity;
  /** true for admins (view-only): show history, hide the form. */
  readOnly: boolean;
  /** Called with the updated opportunity after a successful save; C2 uses it to refresh the
   *  list and move to the next open opportunity. */
  onSaved: (updated: Opportunity) => void;
}

export default function DispositionPanel({ opportunity }: DispositionPanelProps) {
  return <div className="muted small">Disposition panel for {opportunity.icd_10}: coming in C3.</div>;
}
