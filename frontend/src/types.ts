// Types shared across features. Mirrors backend/app/schemas/common.py and schemas/auth.py.

export type Role = "admin" | "coder";

export interface ProviderRef {
  id: number;
  name: string;
  provider_group: string;
}

export interface User {
  id: number;
  email: string;
  full_name: string;
  role: Role;
  providers: ProviderRef[];
}

export type DispositionStatus = "open" | "confirmed" | "denied" | "pending_chart" | "referred_to_provider";

export const STATUS_LABELS: Record<DispositionStatus, string> = {
  open: "Open",
  confirmed: "Confirmed",
  denied: "Denied",
  pending_chart: "Pending Chart",
  referred_to_provider: "Referred to Provider",
};

/** Statuses a coder can set, in keyboard-shortcut order (1-4). */
export const SETTABLE_STATUSES: DispositionStatus[] = ["confirmed", "denied", "pending_chart", "referred_to_provider"];

/** Pending Chart / Referred are still unresolved work, so they count as open. */
export const OPEN_STATUSES: DispositionStatus[] = ["open", "pending_chart", "referred_to_provider"];

export type RolloverState = "current" | "recaptured" | "dropped";

export interface OpportunitySource {
  id: number;
  source_file: string | null;
  initiative: string;
  evidence: string | null;
  last_dos: string | null;
  payer_name: string;
  policy_number: string;
  provider_name: string;
  reported_hcc_code: string | null;
  reported_hcc_description: string | null;
  batch_id: number;
  loaded_at: string;
}

export interface Opportunity {
  id: number;
  member_id: string;
  payment_year: number;
  icd_10: string;
  icd_10_description: string | null;
  hcc_code: string | null;
  hcc_description: string | null;
  is_hcc: boolean;
  hcc_conflict: boolean;
  conflicting_hcc_codes: string[];
  initiatives: string[];
  payer_names: string[];
  provider_name: string;
  provider_group: string;
  last_dos: string | null;
  status: DispositionStatus;
  version: number;
  rollover_state: RolloverState;
  has_new_evidence: boolean;
  last_dispositioned_at: string | null;
  last_dispositioned_by: string | null;
  sources: OpportunitySource[];
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso.length === 10 ? `${iso}T00:00:00` : iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString();
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString();
}
