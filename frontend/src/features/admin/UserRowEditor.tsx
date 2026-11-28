import { useState, type FormEvent } from "react";
import { errorMessage } from "../../api/client";
import type { ProviderRef, Role } from "../../types";
import { PASSWORD_MIN_LENGTH, useSetUserProviders, useUpdateUser, type AdminUser } from "./api";
import ProviderChecklist from "./ProviderChecklist";

export type EditMode = "providers" | "role" | "password";

interface Props {
  user: AdminUser;
  mode: EditMode;
  providers: ProviderRef[];
  onDone: (message: string) => void;
  onCancel: () => void;
}

/** Inline editor shown under a user's row for one action at a time. */
export default function UserRowEditor({ user, mode, providers, onDone, onCancel }: Props) {
  const [providerIds, setProviderIds] = useState(user.providers.map((p) => p.id));
  const [role, setRole] = useState<Role>(user.role);
  const [password, setPassword] = useState("");
  const setProviders = useSetUserProviders();
  const update = useUpdateUser();
  const mutation = mode === "providers" ? setProviders : update;

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (mode === "providers") {
      setProviders.mutate(
        { id: user.id, providerIds },
        { onSuccess: () => onDone(`Provider assignments saved for ${user.full_name}. They apply on their next request.`) },
      );
    } else if (mode === "role") {
      update.mutate(
        { id: user.id, patch: { role } },
        { onSuccess: () => onDone(`${user.full_name} is now ${role === "admin" ? "an admin" : "a coder"}.`) },
      );
    } else {
      update.mutate(
        { id: user.id, patch: { password } },
        { onSuccess: () => onDone(`Password reset for ${user.full_name}.`) },
      );
    }
  };

  return (
    <form className="stack row-editor" onSubmit={submit}>
      {mode === "providers" && (
        <>
          <strong>Providers for {user.full_name}</strong>
          <ProviderChecklist providers={providers} selected={providerIds} onChange={setProviderIds} />
          {providerIds.length === 0 && (
            <div className="alert alert-warn small">With no providers this coder's queue will be empty.</div>
          )}
        </>
      )}
      {mode === "role" && (
        <label>
          Role for {user.full_name}
          <select value={role} onChange={(e) => setRole(e.target.value as Role)} autoFocus>
            <option value="coder">Coder</option>
            <option value="admin">Admin</option>
          </select>
          {role === "admin" && user.role === "coder" && (
            <span className="muted small">Admins see all providers; this coder's provider mapping will be cleared.</span>
          )}
        </label>
      )}
      {mode === "password" && (
        <label>
          New temporary password for {user.full_name}
          <input
            type="password"
            required
            autoFocus
            minLength={PASSWORD_MIN_LENGTH}
            autoComplete="new-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
      )}
      {mutation.isError && <div className="alert alert-error">{errorMessage(mutation.error)}</div>}
      <div className="row">
        <button
          className="btn btn-primary btn-sm"
          type="submit"
          disabled={mutation.isPending || (mode === "role" && role === user.role)}
        >
          {mutation.isPending ? "Saving…" : "Save"}
        </button>
        <button className="btn btn-sm" type="button" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}
