import { useEffect, useState, type RefObject } from "react";
import { STATUS_LABELS, type DispositionStatus } from "../../types";
import { DEFAULT_FILTERS } from "./queueApi";
import type { FilterOptions, QueueFilters, StatusFilter } from "./queueTypes";

interface Props {
  filters: QueueFilters;
  options: FilterOptions | undefined;
  onChange: (patch: Partial<QueueFilters>) => void;
  searchRef: RefObject<HTMLInputElement>;
}

const SEARCH_DEBOUNCE_MS = 300;

export default function FilterBar({ filters, options, onChange, searchRef }: Props) {
  // Search is typed locally and pushed to the URL after a pause, so we don't query on every keystroke.
  const [search, setSearch] = useState(filters.search);
  useEffect(() => setSearch(filters.search), [filters.search]);
  useEffect(() => {
    if (search === filters.search) return;
    const timer = window.setTimeout(() => onChange({ search }), SEARCH_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [search, filters.search, onChange]);

  const isFiltered = JSON.stringify({ ...filters, search }) !== JSON.stringify(DEFAULT_FILTERS);

  return (
    <div className="queue-filters">
      <label className="queue-search">
        Search
        <input
          ref={searchRef}
          type="search"
          placeholder="Member ID or name  ( / )"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
      </label>
      <label>
        Status
        <select value={filters.status} onChange={(e) => onChange({ status: e.target.value as StatusFilter })}>
          <option value="open_work">Open work</option>
          <option value="all">All statuses</option>
          {(options?.statuses ?? (Object.keys(STATUS_LABELS) as DispositionStatus[])).map((s) => (
            <option key={s} value={s}>
              {STATUS_LABELS[s]}
            </option>
          ))}
        </select>
      </label>
      <label>
        Provider
        <select value={filters.provider_id} onChange={(e) => onChange({ provider_id: e.target.value })}>
          <option value="">All providers</option>
          {options?.providers.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name} ({p.provider_group})
            </option>
          ))}
        </select>
      </label>
      <label>
        Payer
        <select value={filters.payer_id} onChange={(e) => onChange({ payer_id: e.target.value })}>
          <option value="">All payers</option>
          {options?.payers.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
      </label>
      <label>
        Initiative
        <select value={filters.initiative} onChange={(e) => onChange({ initiative: e.target.value })}>
          <option value="">All initiatives</option>
          {options?.initiatives.map((i) => (
            <option key={i} value={i}>
              {i}
            </option>
          ))}
        </select>
      </label>
      <label>
        Payment year
        <select value={filters.payment_year} onChange={(e) => onChange({ payment_year: e.target.value })}>
          <option value="">All years</option>
          {options?.payment_years.map((y) => (
            <option key={y} value={y}>
              {y}
            </option>
          ))}
        </select>
      </label>
      <div className="queue-toggles">
        <label className="inline">
          <input
            type="checkbox"
            checked={filters.drop_off_only}
            onChange={(e) => onChange({ drop_off_only: e.target.checked })}
          />
          Drop-offs only
        </label>
        <label className="inline">
          <input
            type="checkbox"
            checked={filters.conflict_only}
            onChange={(e) => onChange({ conflict_only: e.target.checked })}
          />
          HCC conflicts only
        </label>
        <label className="inline">
          <input
            type="checkbox"
            checked={filters.include_non_hcc}
            onChange={(e) => onChange({ include_non_hcc: e.target.checked })}
          />
          Include Non-HCC
        </label>
        {isFiltered && (
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => onChange(DEFAULT_FILTERS)}>
            Reset filters
          </button>
        )}
      </div>
    </div>
  );
}
