// Types for the work queue. Mirrors backend/app/schemas/queue.py.
import type { DispositionStatus, Opportunity } from "../../types";

/** "open_work" = Open + Pending Chart + Referred (the default view); "all" = no status filter. */
export type StatusFilter = "open_work" | "all" | DispositionStatus;

/** Filters as they live in the URL (strings so they round-trip through search params unchanged). */
export interface QueueFilters {
  provider_id: string;
  payer_id: string;
  initiative: string;
  status: StatusFilter;
  payment_year: string;
  search: string;
  include_non_hcc: boolean;
  drop_off_only: boolean;
  conflict_only: boolean;
}

export interface FilterOptions {
  providers: { id: number; name: string; provider_group: string }[];
  payers: { id: number; name: string }[];
  initiatives: string[];
  statuses: DispositionStatus[];
  payment_years: number[];
}

export interface MemberQueueItem {
  member_id: string;
  full_name: string;
  date_of_birth: string | null;
  payer_names: string[];
  provider_names: string[];
  open_count: number;
  total_count: number;
  has_drop_off: boolean;
  has_conflict: boolean;
  has_new_evidence: boolean;
}

export interface MemberQueuePage {
  items: MemberQueueItem[];
  next_cursor: string | null;
  total_members: number;
  /** true when there are more members than total_members (shown as "1,000+"). */
  total_is_capped: boolean;
}

export interface MemberDetail {
  member_id: string;
  full_name: string;
  date_of_birth: string | null;
  identity_warning: string | null;
  coverages: { payer_name: string; policy_number: string }[];
  opportunities: Opportunity[];
}
