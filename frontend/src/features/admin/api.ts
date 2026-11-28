// Admin types (mirror backend/app/schemas/admin.py) and react-query hooks.
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, qs } from "../../api/client";
import type { ProviderRef, Role } from "../../types";

export const PASSWORD_MIN_LENGTH = 8;

export interface AdminUser {
  id: number;
  email: string;
  full_name: string;
  role: Role;
  is_active: boolean;
  created_at: string;
  providers: ProviderRef[];
}

export interface NewUser {
  email: string;
  full_name: string;
  role: Role;
  password: string;
  provider_ids: number[];
}

export type UserPatch = Partial<Pick<AdminUser, "full_name" | "role" | "is_active">> & { password?: string };

export interface CoderRef {
  id: number;
  full_name: string;
  email: string;
  is_active: boolean;
}

export interface AdminProvider extends ProviderRef {
  coders: CoderRef[];
  open_opportunities: number;
  /** Open work exists but no active coder is assigned, so nobody will see it. */
  unassigned_work: boolean;
}

export interface AccessLogEntry {
  id: number;
  created_at: string;
  user_id: number | null;
  user_email: string | null;
  user_name: string | null;
  action: string;
  resource_type: string | null;
  resource_id: string | null;
  ip_address: string | null;
  details: Record<string, unknown> | null;
}

export interface AccessLogPage {
  items: AccessLogEntry[];
  next_cursor: number | null;
}

const keys = {
  users: ["admin", "users"] as const,
  providers: ["admin", "providers"] as const,
  accessLog: (filters: AccessLogFilters) => ["admin", "access-log", filters] as const,
  actions: ["admin", "access-log-actions"] as const,
};

export function useAdminUsers() {
  return useQuery({ queryKey: keys.users, queryFn: () => api<AdminUser[]>("/api/admin/users") });
}

export function useAdminProviders() {
  return useQuery({ queryKey: keys.providers, queryFn: () => api<AdminProvider[]>("/api/admin/providers") });
}

/** Users and providers reference each other (chips, coder lists, warnings), so refresh both. */
function useInvalidateAdmin() {
  const qc = useQueryClient();
  return () => {
    qc.invalidateQueries({ queryKey: keys.users });
    qc.invalidateQueries({ queryKey: keys.providers });
  };
}

export function useCreateUser() {
  const invalidate = useInvalidateAdmin();
  return useMutation({
    mutationFn: (body: NewUser) => api<AdminUser>("/api/admin/users", { method: "POST", body: JSON.stringify(body) }),
    onSuccess: invalidate,
  });
}

export function useUpdateUser() {
  const invalidate = useInvalidateAdmin();
  return useMutation({
    mutationFn: ({ id, patch }: { id: number; patch: UserPatch }) =>
      api<AdminUser>(`/api/admin/users/${id}`, { method: "PATCH", body: JSON.stringify(patch) }),
    onSuccess: invalidate,
  });
}

export function useSetUserProviders() {
  const invalidate = useInvalidateAdmin();
  return useMutation({
    mutationFn: ({ id, providerIds }: { id: number; providerIds: number[] }) =>
      api<AdminUser>(`/api/admin/users/${id}/providers`, {
        method: "PUT",
        body: JSON.stringify({ provider_ids: providerIds }),
      }),
    onSuccess: invalidate,
  });
}

export interface AccessLogFilters {
  userId: string;
  action: string;
}

const ACCESS_LOG_PAGE_SIZE = 50;

/** Keyset pagination: each page passes the last id it saw as `cursor`. */
export function useAccessLog(filters: AccessLogFilters) {
  return useInfiniteQuery({
    queryKey: keys.accessLog(filters),
    queryFn: ({ pageParam }) =>
      api<AccessLogPage>(
        `/api/admin/access-log${qs({
          user_id: filters.userId,
          action: filters.action,
          cursor: pageParam,
          limit: ACCESS_LOG_PAGE_SIZE,
        })}`,
      ),
    initialPageParam: null as number | null,
    getNextPageParam: (last) => last.next_cursor,
    staleTime: 0,
  });
}

export function useAccessLogActions() {
  return useQuery({ queryKey: keys.actions, queryFn: () => api<string[]>("/api/admin/access-log/actions") });
}
