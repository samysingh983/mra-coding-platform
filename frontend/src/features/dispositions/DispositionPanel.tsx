// CONTRACT between the work queue (C2) and the disposition workflow (C3).
// C2 renders <DispositionPanel> for the selected opportunity in the member drill-down.
// C3 owns the implementation; the props below must not change without updating both sides.
//
// Keyboard flow for coders: 1-4 pick a status (focus jumps to the note), type the justification,
// Ctrl+Enter saves. Keys are handled on the panel element only, so page-level shortcuts (j/k/n) still work.
import { useRef, useState, type KeyboardEvent } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { errorMessage } from "../../api/client";
import { formatDateTime, SETTABLE_STATUSES, STATUS_LABELS, type DispositionStatus, type Opportunity } from "../../types";
import { asConflict, historyQueryKey, NOTE_MAX_LENGTH, NOTE_MIN_LENGTH, setDisposition, type ConflictDetail } from "./api";
import HistoryTimeline from "./HistoryTimeline";
import "./dispositions.css";

export interface DispositionPanelProps {
  opportunity: Opportunity;
  /** true for admins (view-only): show history, hide the form. */
  readOnly: boolean;
  /** Called with the updated opportunity after a successful save; C2 uses it to refresh the
   *  list and move to the next open opportunity. */
  onSaved: (updated: Opportunity) => void;
}

/** One-click starting points for the justification; the coder completes them. */
const NOTE_STARTERS: Partial<Record<DispositionStatus, string[]>> = {
  confirmed: ["Documented in DOS __ progress note; MEAT criteria met: ", "Supported by specialist consult dated "],
  denied: ["No supporting documentation in chart for ", "Condition resolved / not active in "],
  pending_chart: ["Requested chart from provider office on "],
  referred_to_provider: ["Referred to provider to evaluate/document "],
};

export default function DispositionPanel(props: DispositionPanelProps) {
  // Keying by id resets the form (status, note, errors) whenever the coder moves to another opportunity.
  return <DispositionPanelInner key={props.opportunity.id} {...props} />;
}

function DispositionPanelInner({ opportunity, readOnly, onSaved }: DispositionPanelProps) {
  return (
    <div className="stack">
      <CurrentStatus opportunity={opportunity} />
      {!readOnly && <DispositionForm opportunity={opportunity} onSaved={onSaved} />}
      <div className="stack">
        <h3>Disposition history</h3>
        <HistoryTimeline opportunityId={opportunity.id} />
      </div>
    </div>
  );
}

function CurrentStatus({ opportunity }: { opportunity: Opportunity }) {
  return (
    <div className="stack">
      <div className="row">
        <span className={`badge badge-${opportunity.status}`}>{STATUS_LABELS[opportunity.status]}</span>
        {opportunity.last_dispositioned_by && (
          <span className="muted small">
            Last set by {opportunity.last_dispositioned_by} on {formatDateTime(opportunity.last_dispositioned_at)}
          </span>
        )}
      </div>
      {opportunity.has_new_evidence && (
        <div className="alert alert-warn">New evidence arrived after the last disposition — please re-review.</div>
      )}
    </div>
  );
}

function DispositionForm({ opportunity, onSaved }: Pick<DispositionPanelProps, "opportunity" | "onSaved">) {
  const queryClient = useQueryClient();
  const noteRef = useRef<HTMLTextAreaElement>(null);
  const [status, setStatus] = useState<DispositionStatus | null>(null);
  const [note, setNote] = useState("");
  const [conflict, setConflict] = useState<ConflictDetail | null>(null);

  const save = useMutation({
    mutationFn: () =>
      setDisposition(opportunity.id, { status: status!, note: note.trim(), expected_version: opportunity.version }),
    onSuccess: (updated) => {
      setNote("");
      setStatus(null);
      setConflict(null);
      queryClient.invalidateQueries({ queryKey: historyQueryKey(opportunity.id) });
      onSaved(updated);
    },
    onError: (err) => setConflict(asConflict(err)),
  });

  const noteLength = note.trim().length;
  const canSave = status !== null && noteLength >= NOTE_MIN_LENGTH && noteLength <= NOTE_MAX_LENGTH && !save.isPending;

  function submit() {
    if (canSave) save.mutate();
  }

  function pickStatus(s: DispositionStatus) {
    setStatus(s);
    noteRef.current?.focus();
  }

  function insertStarter(text: string) {
    const next = note.trim() ? `${note.trimEnd()}\n${text}` : text;
    setNote(next);
    // Put the caret at the end so the coder can keep typing immediately.
    requestAnimationFrame(() => {
      noteRef.current?.focus();
      noteRef.current?.setSelectionRange(next.length, next.length);
    });
  }

  function loadLatest() {
    if (!conflict) return;
    onSaved(conflict.current); // parent refreshes; we keep the typed note so nothing is lost
    setConflict(null);
    save.reset();
  }

  function onKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      submit();
      return;
    }
    const target = e.target as HTMLElement;
    const typing = target.tagName === "TEXTAREA" || target.tagName === "INPUT" || target.isContentEditable;
    const index = Number(e.key) - 1;
    if (!typing && !e.ctrlKey && !e.metaKey && !e.altKey && index >= 0 && index < SETTABLE_STATUSES.length) {
      e.preventDefault();
      pickStatus(SETTABLE_STATUSES[index]);
    }
  }

  const otherError = save.isError && !conflict ? errorMessage(save.error) : null;

  return (
    <div className="stack disp-panel" tabIndex={-1} onKeyDown={onKeyDown}>
      <div className="disp-status-buttons" role="group" aria-label="Disposition">
        {SETTABLE_STATUSES.map((s, i) => (
          <button key={s} type="button" className="btn btn-sm" aria-pressed={status === s} onClick={() => pickStatus(s)}>
            <kbd>{i + 1}</kbd> {STATUS_LABELS[s]}
          </button>
        ))}
      </div>

      {status && NOTE_STARTERS[status] && (
        <div className="disp-starters">
          {NOTE_STARTERS[status]!.map((text) => (
            <button key={text} type="button" className="btn btn-sm btn-ghost" onClick={() => insertStarter(text)}>
              + {text.trim()}
            </button>
          ))}
        </div>
      )}

      <label className="disp-note">
        Justification note
        <textarea
          ref={noteRef}
          value={note}
          maxLength={NOTE_MAX_LENGTH}
          placeholder="Why does this disposition fit this specific opportunity?"
          onChange={(e) => setNote(e.target.value)}
        />
        <span className="disp-note-meta small">
          <span className={noteLength < NOTE_MIN_LENGTH ? "short" : "muted"}>
            {noteLength < NOTE_MIN_LENGTH
              ? `${NOTE_MIN_LENGTH - noteLength} more character${NOTE_MIN_LENGTH - noteLength === 1 ? "" : "s"} needed`
              : "Ready"}
          </span>
          <span className="muted">
            {noteLength}/{NOTE_MAX_LENGTH}
          </span>
        </span>
      </label>

      {conflict && (
        <div className="alert alert-warn row">
          <span>{conflict.message}</span>
          <button type="button" className="btn btn-sm" onClick={loadLatest}>
            Load latest
          </button>
        </div>
      )}
      {otherError && <div className="alert alert-error">{otherError}</div>}

      <div className="row">
        <button type="button" className="btn btn-primary" disabled={!canSave} onClick={submit}>
          {save.isPending ? "Saving…" : "Save disposition"}
        </button>
        <span className="muted small">
          <kbd>1</kbd>–<kbd>4</kbd> status · <kbd>Ctrl</kbd>+<kbd>Enter</kbd> save
        </span>
      </div>
    </div>
  );
}
