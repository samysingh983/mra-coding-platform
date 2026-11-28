import { Fragment, useState } from "react";
import { errorMessage } from "../../api/client";
import { useUser } from "../../auth/AuthContext";
import type { ProviderRef } from "../../types";
import { useAdminUsers, useUpdateUser, type AdminUser } from "./api";
import NewUserForm from "./NewUserForm";
import UserRowEditor, { type EditMode } from "./UserRowEditor";

export type Flash = { kind: "success" | "error"; text: string } | null;

interface Props {
  providers: ProviderRef[];
  onFlash: (flash: Flash) => void;
}

export default function UsersTab({ providers, onFlash }: Props) {
  const me = useUser();
  const users = useAdminUsers();
  const update = useUpdateUser();
  const [showNew, setShowNew] = useState(false);
  const [editing, setEditing] = useState<{ userId: number; mode: EditMode } | null>(null);

  const startEdit = (userId: number, mode: EditMode) => {
    onFlash(null);
    setEditing({ userId, mode });
  };

  const toggleActive = (user: AdminUser) => {
    const verb = user.is_active ? "Deactivate" : "Reactivate";
    const consequence = user.is_active ? " They will be signed out immediately." : "";
    if (!window.confirm(`${verb} ${user.full_name}?${consequence}`)) return;
    update.mutate(
      { id: user.id, patch: { is_active: !user.is_active } },
      {
        onSuccess: (u) => onFlash({ kind: "success", text: `${u.full_name} ${u.is_active ? "reactivated" : "deactivated"}.` }),
        onError: (err) => onFlash({ kind: "error", text: errorMessage(err) }),
      },
    );
  };

  if (users.isLoading) return <div className="center muted">Loading users…</div>;
  if (users.isError) return <div className="alert alert-error">{errorMessage(users.error)}</div>;

  return (
    <div className="stack">
      {showNew ? (
        <NewUserForm
          providers={providers}
          onCancel={() => setShowNew(false)}
          onCreated={(u) => {
            setShowNew(false);
            onFlash({ kind: "success", text: `Created ${u.role} ${u.email}. They can sign in now.` });
          }}
        />
      ) : (
        <div>
          <button className="btn btn-primary" onClick={() => {
              onFlash(null);
              setShowNew(true);
            }}
          >
            + New user
          </button>
        </div>
      )}

      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>Name</th>
              <th>Email</th>
              <th>Role</th>
              <th>Status</th>
              <th>Assigned providers</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {users.data!.map((u) => {
              const isSelf = u.id === me.id;
              const isEditing = editing?.userId === u.id;
              return (
                <Fragment key={u.id}>
                  <tr className={u.is_active ? undefined : "user-inactive"}>
                    <td>
                      {u.full_name} {isSelf && <span className="muted small">(you)</span>}
                    </td>
                    <td>{u.email}</td>
                    <td>
                      <span className={`role-badge role-${u.role}`}>{u.role}</span>
                    </td>
                    <td>
                      {u.is_active ? (
                        <span className="badge badge-confirmed">Active</span>
                      ) : (
                        <span className="badge">Inactive</span>
                      )}
                    </td>
                    <td>
                      {u.role === "admin" ? (
                        <span className="muted small">All providers</span>
                      ) : u.providers.length === 0 ? (
                        <span className="badge badge-warn">None, queue is empty</span>
                      ) : (
                        <div className="chips">
                          {u.providers.map((p) => (
                            <span key={p.id} className="chip" title={p.provider_group}>
                              {p.name}
                            </span>
                          ))}
                        </div>
                      )}
                    </td>
                    <td>
                      <div className="row-actions">
                        {u.role === "coder" && (
                          <button className="btn btn-sm" onClick={() => startEdit(u.id, "providers")}>
                            Providers
                          </button>
                        )}
                        <button
                          className="btn btn-sm"
                          disabled={isSelf}
                          title={isSelf ? "You cannot change your own role" : undefined}
                          onClick={() => startEdit(u.id, "role")}
                        >
                          Role
                        </button>
                        <button className="btn btn-sm" onClick={() => startEdit(u.id, "password")}>
                          Reset password
                        </button>
                        <button
                          className={`btn btn-sm ${u.is_active ? "btn-danger" : ""}`}
                          disabled={isSelf || update.isPending}
                          title={isSelf ? "You cannot deactivate your own account" : undefined}
                          onClick={() => toggleActive(u)}
                        >
                          {u.is_active ? "Deactivate" : "Reactivate"}
                        </button>
                      </div>
                    </td>
                  </tr>
                  {isEditing && (
                    <tr className="editor-row">
                      <td colSpan={6}>
                        <UserRowEditor
                          // Remount when switching mode so the form starts from the saved values.
                          key={editing.mode}
                          user={u}
                          mode={editing.mode}
                          providers={providers}
                          onCancel={() => setEditing(null)}
                          onDone={(text) => {
                            setEditing(null);
                            onFlash({ kind: "success", text });
                          }}
                        />
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
