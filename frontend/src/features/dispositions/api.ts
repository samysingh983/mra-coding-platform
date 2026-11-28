// API calls + types for the disposition workflow (C3). Mirrors backend/app/schemas/dispositions.py.
import { api, ApiError } from "../../api/client";
import type { DispositionStatus, Opportunity } from "../../types";

export const NOTE_MIN_LENGTH = 10;
export const NOTE_MAX_LENGTH = 2000;

export interface DispositionEvent {
  id: number;
  previous_status: DispositionStatus;
  new_status: DispositionStatus;
  note: string;
  user_full_name: string;
  user_email: string;
  created_at: string;
}

export const historyQueryKey = (opportunityId: number) => ["opportunity-history", opportunityId] as const;

export function fetchHistory(opportunityId: number): Promise<DispositionEvent[]> {
  return api<DispositionEvent[]>(`/api/opportunities/${opportunityId}/history`);
}

export function setDisposition(
  opportunityId: number,
  body: { status: DispositionStatus; note: string; expected_version: number },
): Promise<Opportunity> {
  return api<Opportunity>(`/api/opportunities/${opportunityId}/disposition`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

/** 409 body: someone else saved first; `current` is the latest server state. */
export interface ConflictDetail {
  message: string;
  current: Opportunity;
}

export function asConflict(err: unknown): ConflictDetail | null {
  if (err instanceof ApiError && err.status === 409 && err.detail && typeof err.detail === "object") {
    const detail = err.detail as Partial<ConflictDetail>;
    if (typeof detail.message === "string" && detail.current) return detail as ConflictDetail;
  }
  return null;
}
