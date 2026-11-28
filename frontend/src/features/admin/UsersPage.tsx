import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { errorMessage } from "../../api/client";
import { useAdminProviders } from "./api";
import ProvidersTab from "./ProvidersTab";
import UsersTab, { type Flash } from "./UsersTab";
import "./admin.css";

type Tab = "users" | "providers";

/** Users & Access: user accounts and provider-to-coder mapping (admin only). */
export default function UsersPage() {
  // Tab lives in the URL so it survives reloads and can be linked to.
  const [params, setParams] = useSearchParams();
  const tab: Tab = params.get("tab") === "providers" ? "providers" : "users";
  const [flash, setFlash] = useState<Flash>(null);
  const providers = useAdminProviders();
  const unassignedCount = providers.data?.filter((p) => p.unassigned_work).length ?? 0;

  const selectTab = (next: Tab) => {
    setFlash(null);
    setParams(next === "users" ? {} : { tab: next }, { replace: true });
  };

  return (
    <div className="stack">
      <div className="page-header">
        <div>
          <h1>Users &amp; Access</h1>
          <p className="muted small">
            Coders only see opportunities for the providers assigned to them. Changes apply on their next request.
          </p>
        </div>
      </div>

      <div className="tabs" role="tablist">
        <button role="tab" aria-selected={tab === "users"} className="tab" onClick={() => selectTab("users")}>
          Users
        </button>
        <button role="tab" aria-selected={tab === "providers"} className="tab" onClick={() => selectTab("providers")}>
          Providers {unassignedCount > 0 && <span className="badge badge-warn">{unassignedCount} unassigned</span>}
        </button>
      </div>

      {flash && (
        <div className={`alert alert-${flash.kind}`} role="status">
          {flash.text}
        </div>
      )}

      {providers.isLoading ? (
        <div className="center muted">Loading…</div>
      ) : providers.isError ? (
        <div className="alert alert-error">{errorMessage(providers.error)}</div>
      ) : tab === "users" ? (
        <UsersTab providers={providers.data!} onFlash={setFlash} />
      ) : (
        <ProvidersTab providers={providers.data!} />
      )}
    </div>
  );
}
