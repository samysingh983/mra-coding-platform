import { useQueryClient } from "@tanstack/react-query";
import { Fragment, useEffect, useRef, useState } from "react";
import { ApiError, errorMessage } from "../../api/client";
import { formatDate, STATUS_LABELS, type Opportunity } from "../../types";
import DispositionPanel from "../dispositions/DispositionPanel";
import { isOpenWork, queueKeys, useMemberDetail } from "./queueApi";
import type { MemberDetail } from "./queueTypes";
import { isTypingTarget } from "./keyboard";

interface Props {
  memberId: string;
  includeNonHcc: boolean;
  readOnly: boolean;
  onNextMember: () => void;
}

/** Right pane: member header, all opportunities, evidence and the disposition panel for the selected one.
 *  Rendered with key={memberId}, so selection state resets when the member changes. */
export default function MemberDetailPane({ memberId, includeNonHcc, readOnly, onNextMember }: Props) {
  const queryClient = useQueryClient();
  const { data: member, isLoading, error } = useMemberDetail(memberId);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const rowRefs = useRef(new Map<number, HTMLTableRowElement>());

  const opportunities = member?.opportunities ?? [];
  const openWork = opportunities.filter((o) => isOpenWork(o, includeNonHcc));
  const latestYear = Math.max(...opportunities.map((o) => o.payment_year));

  // Land on the first piece of open work (the API sorts open work first).
  useEffect(() => {
    if (member && selectedId === null && member.opportunities.length > 0) {
      setSelectedId((member.opportunities.find((o) => isOpenWork(o, includeNonHcc)) ?? member.opportunities[0]).id);
    }
  }, [member, selectedId, includeNonHcc]);

  useEffect(() => {
    if (selectedId !== null) rowRefs.current.get(selectedId)?.scrollIntoView({ block: "nearest" });
  }, [selectedId]);

  // j / k (or arrow keys) move between opportunities.
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (isTypingTarget(e) || opportunities.length === 0) return;
      const step = e.key === "j" || e.key === "ArrowDown" ? 1 : e.key === "k" || e.key === "ArrowUp" ? -1 : 0;
      if (!step) return;
      e.preventDefault();
      const index = opportunities.findIndex((o) => o.id === selectedId);
      const next = Math.min(Math.max(index + step, 0), opportunities.length - 1);
      setSelectedId(opportunities[next].id);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [opportunities, selectedId]);

  function handleSaved(updated: Opportunity) {
    const merged = opportunities.map((o) => (o.id === updated.id ? updated : o));
    queryClient.setQueryData<MemberDetail>(queueKeys.member(memberId), (old) =>
      old ? { ...old, opportunities: merged } : old,
    );
    queryClient.invalidateQueries({ queryKey: queueKeys.members }); // open counts changed
    // Move on to the next open opportunity (wrapping around); stay put if nothing is left.
    const start = merged.findIndex((o) => o.id === updated.id);
    for (let i = 1; i < merged.length; i++) {
      const candidate = merged[(start + i) % merged.length];
      if (isOpenWork(candidate, includeNonHcc)) {
        setSelectedId(candidate.id);
        return;
      }
    }
  }

  if (isLoading) return <div className="card center muted">Loading member…</div>;
  if (error) {
    const notFound = error instanceof ApiError && error.status === 404;
    return (
      <div className="alert alert-error">
        {notFound ? "Member not found, or not assigned to your providers." : errorMessage(error)}
      </div>
    );
  }
  if (!member) return null;

  const payerCount = new Set(member.coverages.map((c) => c.payer_name)).size;

  return (
    <div className="stack">
      <div className="card queue-member-header">
        <div className="row">
          <h2>{member.full_name}</h2>
          <span className="mono muted">{member.member_id}</span>
          <span className="muted">DOB {formatDate(member.date_of_birth)}</span>
          <span className="spacer" />
          <span className={openWork.length ? "badge badge-open" : "badge badge-confirmed"}>
            {openWork.length} open of {opportunities.length}
          </span>
        </div>
        <div className="row small">
          {payerCount > 1 && <span className="badge badge-warn">Dual coverage</span>}
          {member.coverages.map((c) => (
            <span key={`${c.payer_name}-${c.policy_number}`} className="queue-coverage">
              <strong>{c.payer_name}</strong> <span className="mono">{c.policy_number}</span>
            </span>
          ))}
        </div>
        {member.identity_warning && (
          <div className="alert alert-warn small">Identity check: {member.identity_warning}</div>
        )}
      </div>

      {openWork.length === 0 && (
        <div className="alert alert-success row">
          <span>All done for this member — no open work left.</span>
          <span className="spacer" />
          <button type="button" className="btn btn-primary btn-sm" autoFocus onClick={onNextMember}>
            Next member → <kbd>n</kbd>
          </button>
        </div>
      )}

      <div className="table-wrap">
        <table className="table queue-opp-table">
          <thead>
            <tr>
              <th>Status</th>
              <th>ICD-10</th>
              <th>HCC</th>
              <th>Initiatives</th>
              <th>PY</th>
              <th>Last DOS</th>
              <th>Flags</th>
            </tr>
          </thead>
          <tbody>
            {opportunities.map((opp) => {
              const selected = opp.id === selectedId;
              const greyed = opp.rollover_state === "recaptured" || (!opp.is_hcc && !includeNonHcc);
              const classes = ["clickable", selected && "selected", greyed && "queue-opp-muted"].filter(Boolean);
              return (
                <Fragment key={opp.id}>
                  <tr
                    ref={(el) => {
                      if (el) rowRefs.current.set(opp.id, el);
                      else rowRefs.current.delete(opp.id);
                    }}
                    className={classes.join(" ")}
                    onClick={() => setSelectedId(opp.id)}
                  >
                    <td>
                      <span className={`badge badge-${opp.status}`}>{STATUS_LABELS[opp.status]}</span>
                    </td>
                    <td>
                      <span className="mono">{opp.icd_10}</span>
                      <div className="small muted">{opp.icd_10_description}</div>
                    </td>
                    <td>
                      {opp.is_hcc ? <span className="mono">HCC {opp.hcc_code}</span> : <span className="badge">Non-HCC</span>}
                      {opp.is_hcc && <div className="small muted">{opp.hcc_description}</div>}
                    </td>
                    <td className="small">{opp.initiatives.join(", ")}</td>
                    <td>
                      {opp.payment_year}
                      {opp.payment_year < latestYear && <div className="small muted">prior year</div>}
                    </td>
                    <td>{formatDate(opp.last_dos)}</td>
                    <td className="queue-flags">
                      {opp.hcc_conflict && (
                        <span className="badge badge-warn" title="Sources disagree on the HCC for this ICD-10">
                          HCC {opp.conflicting_hcc_codes.join(" vs ")}
                        </span>
                      )}
                      {opp.rollover_state === "dropped" && (
                        <span className="badge badge-danger" title="Prior-year condition not seen in the latest year">
                          Dropped
                        </span>
                      )}
                      {opp.rollover_state === "recaptured" && (
                        <span className="badge" title="Also present in a later payment year; superseded">
                          Recaptured
                        </span>
                      )}
                      {opp.has_new_evidence && (
                        <span className="badge badge-referred_to_provider" title="Evidence arrived after the last disposition">
                          New evidence
                        </span>
                      )}
                    </td>
                  </tr>
                  {selected && (
                    <tr className="queue-opp-expanded">
                      <td colSpan={7}>
                        <OpportunityDetail opportunity={opp} readOnly={readOnly} onSaved={handleSaved} />
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="muted small">
        <kbd>j</kbd>/<kbd>k</kbd> or <kbd>↓</kbd>/<kbd>↑</kbd> move between opportunities · <kbd>n</kbd> next member ·{" "}
        <kbd>/</kbd> search
      </p>
    </div>
  );
}

function OpportunityDetail({
  opportunity,
  readOnly,
  onSaved,
}: {
  opportunity: Opportunity;
  readOnly: boolean;
  onSaved: (updated: Opportunity) => void;
}) {
  return (
    <div className="queue-opp-detail">
      <div>
        <h3>Evidence ({opportunity.sources.length})</h3>
        <table className="table queue-evidence-table">
          <thead>
            <tr>
              <th>Source file</th>
              <th>Payer / policy</th>
              <th>Initiative</th>
              <th>Evidence</th>
              <th>DOS</th>
            </tr>
          </thead>
          <tbody>
            {opportunity.sources.map((s) => (
              <tr key={s.id}>
                <td className="mono small">{s.source_file ?? "—"}</td>
                <td className="small">
                  {s.payer_name} <span className="mono">{s.policy_number}</span>
                </td>
                <td className="small">
                  {s.initiative}
                  {s.reported_hcc_code && opportunity.hcc_conflict && (
                    <div className="muted">reports HCC {s.reported_hcc_code}</div>
                  )}
                </td>
                <td>{s.evidence ?? <span className="muted">No evidence text</span>}</td>
                <td>{formatDate(s.last_dos)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="muted small">
          Attributed to {opportunity.provider_name} ({opportunity.provider_group})
        </div>
      </div>
      <DispositionPanel opportunity={opportunity} readOnly={readOnly} onSaved={onSaved} />
    </div>
  );
}
