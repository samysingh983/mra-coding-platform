import { useRef, useState, type DragEvent } from "react";
import { errorMessage } from "../../api/client";
import { useUploadFile, type UploadResult } from "./api";
import RowErrorsTable from "./RowErrorsTable";
import UploadHistory, { StatusBadge } from "./UploadHistory";
import "./uploads.css";

export default function UploadsPage() {
  return (
    <div className="stack">
      <div className="page-header">
        <div>
          <h1>Data uploads</h1>
          <p className="muted small">
            Load MAO-004, gap and audit CSV files. Bad rows are rejected with a reason; good rows still load. Re-uploading
            a file is safe: rows already loaded are skipped.
          </p>
        </div>
      </div>
      <UploadForm />
      <UploadHistory />
    </div>
  );
}

function UploadForm() {
  const [file, setFile] = useState<File | null>(null);
  const [dragging, setDragging] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const upload = useUploadFile();

  const choose = (picked: File | null | undefined) => {
    setFile(picked ?? null);
    upload.reset(); // the previous result no longer applies
  };

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDragging(false);
    choose(e.dataTransfer.files[0]);
  };

  const submit = () => {
    if (!file) return;
    upload.mutate(file, {
      onSuccess: () => {
        setFile(null);
        if (inputRef.current) inputRef.current.value = "";
      },
    });
  };

  return (
    <section className="card stack">
      <label
        className={`uploads-dropzone ${dragging ? "dragging" : ""}`}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
      >
        <input
          ref={inputRef}
          type="file"
          accept=".csv,text/csv"
          className="uploads-file-input"
          onChange={(e) => choose(e.target.files?.[0])}
        />
        {file ? (
          <span>
            <strong>{file.name}</strong> <span className="muted">({formatSize(file.size)})</span>
          </span>
        ) : (
          <span>
            <strong>Drop a CSV file here</strong> <span className="muted">or click to choose one</span>
          </span>
        )}
      </label>

      <div className="row">
        <button className="btn btn-primary" disabled={!file || upload.isPending} onClick={submit}>
          {upload.isPending ? "Uploading and validating…" : "Upload"}
        </button>
        {upload.isPending && <span className="muted small">Large files can take a little while.</span>}
      </div>

      {upload.isError && <div className="alert alert-error">Upload failed: {errorMessage(upload.error)}</div>}
      {upload.data && <UploadResultCard result={upload.data} />}
    </section>
  );
}

function UploadResultCard({ result }: { result: UploadResult }) {
  const stats = [
    { label: "Rows", value: result.total_rows },
    { label: "New opportunities", value: result.new_opportunities },
    { label: "Merged into existing", value: result.merged_rows },
    { label: "Duplicates skipped", value: result.duplicate_rows },
    { label: "Rejected", value: result.rejected_rows, warn: result.rejected_rows > 0 },
  ];

  return (
    <div className="stack uploads-result" role="status">
      <div className="row">
        <h3>
          Upload #{result.id}: {result.filename}
        </h3>
        <StatusBadge status={result.status} />
      </div>

      <div className="uploads-stats">
        {stats.map((s) => (
          <div key={s.label} className={`uploads-stat ${s.warn ? "warn" : ""}`}>
            <div className="uploads-stat-value">{s.value}</div>
            <div className="small muted">{s.label}</div>
          </div>
        ))}
      </div>

      {result.warnings.length > 0 && (
        <div className="alert alert-warn">
          <ul className="uploads-warnings">
            {result.warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </div>
      )}

      {result.row_errors_total > 0 && (
        <>
          <h3>Rejected rows</h3>
          {result.row_errors_total > result.row_errors.length && (
            <p className="muted small">
              Showing the first {result.row_errors.length} of {result.row_errors_total}. Open this upload in the
              history below to see all of them.
            </p>
          )}
          <RowErrorsTable errors={result.row_errors} />
        </>
      )}
    </div>
  );
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
