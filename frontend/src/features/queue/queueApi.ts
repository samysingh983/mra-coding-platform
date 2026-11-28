// Data access for the work queue: URL <-> filters, and react-query hooks.
// All query keys start with "queue" so a disposition save can invalidate them together.
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api, qs } from "../../api/client";
import { OPEN_STATUSES, type Opportunity } from "../../types";
import type { FilterOptions, MemberDetail, MemberQueuePage, QueueFilters, StatusFilter } from "./queueTypes";

export const PAGE_SIZE = 50;

export const DEFAULT_FILTERS: QueueFilters = {
  provider_id: "",
  payer_id: "",
  initiative: "",
  status: "open_work",
  payment_year: "",
  search: "",
  include_non_hcc: false,
  drop_off_only: false,
  conflict_only: false,
};

const BOOLEAN_KEYS = ["include_non_hcc", "drop_off_only", "conflict_only"] as const;
const STRING_KEYS = ["provider_id", "payer_id", "initiative", "payment_year", "search"] as const;

export const queueKeys = {
  all: ["queue"] as const,
  filterOptions: ["queue", "filter-options"] as const,
  members: ["queue", "members"] as const,
  memberPage: (filters: QueueFilters, cursor: string | null) => ["queue", "members", filters, cursor] as const,
  member: (memberId: string) => ["queue", "member", memberId] as const,
};

export function filtersFromParams(params: URLSearchParams): QueueFilters {
  const filters: QueueFilters = { ...DEFAULT_FILTERS };
  for (const key of STRING_KEYS) filters[key] = params.get(key) ?? "";
  for (const key of BOOLEAN_KEYS) filters[key] = params.get(key) === "true";
  filters.status = (params.get("status") as StatusFilter | null) ?? DEFAULT_FILTERS.status;
  return filters;
}

/** Only non-default values go in the URL, so links stay short and readable. */
export function filtersToParams(filters: QueueFilters): URLSearchParams {
  const params = new URLSearchParams();
  for (const key of STRING_KEYS) if (filters[key]) params.set(key, filters[key]);
  for (const key of BOOLEAN_KEYS) if (filters[key]) params.set(key, "true");
  if (filters.status !== DEFAULT_FILTERS.status) params.set("status", filters.status);
  return params;
}

export function useFilterOptions() {
  return useQuery({
    queryKey: queueKeys.filterOptions,
    queryFn: () => api<FilterOptions>("/api/queue/filter-options"),
    staleTime: 5 * 60_000, // providers / payers / initiatives rarely change during a shift
  });
}

export function useMemberPage(filters: QueueFilters, cursor: string | null) {
  return useQuery({
    queryKey: queueKeys.memberPage(filters, cursor),
    queryFn: () =>
      api<MemberQueuePage>(
        "/api/queue/members" +
          qs({
            ...filters,
            include_non_hcc: filters.include_non_hcc || undefined,
            drop_off_only: filters.drop_off_only || undefined,
            conflict_only: filters.conflict_only || undefined,
            cursor,
            limit: PAGE_SIZE,
          }),
      ),
    placeholderData: keepPreviousData, // keep the old page on screen while the next one loads
  });
}

export function useMemberDetail(memberId: string | undefined) {
  return useQuery({
    queryKey: queueKeys.member(memberId ?? ""),
    queryFn: () => api<MemberDetail>(`/api/queue/members/${encodeURIComponent(memberId ?? "")}`),
    enabled: Boolean(memberId),
  });
}

/** Work the coder still has to do on this opportunity, consistent with the list's open_count. */
export function isOpenWork(opp: Opportunity, includeNonHcc: boolean): boolean {
  return (
    OPEN_STATUSES.includes(opp.status) && opp.rollover_state !== "recaptured" && (opp.is_hcc || includeNonHcc)
  );
}
