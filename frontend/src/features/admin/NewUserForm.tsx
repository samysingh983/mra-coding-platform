import { useState, type FormEvent } from "react";
import { errorMessage } from "../../api/client";
import type { ProviderRef, Role } from "../../types";
import { PASSWORD_MIN_LENGTH, useCreateUser, type AdminUser } from "./api";
import ProviderChecklist from "./ProviderChecklist";

interface Props {
  providers: ProviderRef[];
  onCreated: (user: AdminUser) => void;
  onCancel: () => void;
}

export default function NewUserForm({ providers, onCreated, onCancel }: Props) {
  const [email, setEmail] = useState("");
  const [fullName, setFullName] = useState("");
  const [role, setRole] = useState<Role>("coder");
  const [password, setPassword] = useState("");
  const [providerIds, setProviderIds] = useState<number[]>([]);
  const create = useCreateUser();

  const submit = (e: FormEvent) => {
    e.preventDefault();
    create.mutate(
      // Admins are never provider-scoped, so only coders carry a mapping.
      { email, full_name: fullName, role, password, provider_ids: role === "coder" ? providerIds : [] },
      { onSuccess: onCreated },
    );
  };

  return (
    <form className="card stack admin-form" onSubmit={submit}>
      <h3>New user</h3>
      <div className="admin-form-grid">
        <label>
          Email
          <input type="email" required autoFocus value={email} onChange={(e) => setEmail(e.target.value)} />
        </label>
        <label>
          Full name
          <input required value={fullName} onChange={(e) => setFullName(e.target.value)} />
        </label>
        <label>
          Role
          <select value={role} onChange={(e) => setRole(e.target.value as Role)}>
            <option value="coder">Coder</option>
            <option value="admin">Admin</option>
          </select>
        </label>
        <label>
          Temporary password
          <input
            type="password"
            required
            minLength={PASSWORD_MIN_LENGTH}
            autoComplete="new-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          <span className="muted small">At least {PASSWORD_MIN_LENGTH} characters. Share it securely.</span>
        </label>
      </div>
      {role === "coder" ? (
        <div className="stack">
          <strong>Assigned providers</strong>
          <span className="muted small">The coder only sees opportunities for these providers.</span>
          <ProviderChecklist providers={providers} selected={providerIds} onChange={setProviderIds} />
        </div>
      ) : (
        <p className="muted small">Admins see all providers (read-only on dispositions).</p>
      )}
      {create.isError && <div className="alert alert-error">{errorMessage(create.error)}</div>}
      <div className="row">
        <button className="btn btn-primary" type="submit" disabled={create.isPending}>
          {create.isPending ? "Creating…" : "Create user"}
        </button>
        <button className="btn" type="button" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}
