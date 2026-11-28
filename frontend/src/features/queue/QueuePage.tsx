// Work queue (C2): member list on the left, member drill-down on the right.
// Filters live in the URL (reload / back / shareable links work); paging uses the API's keyset cursors.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useUser } from "../../auth/AuthContext";
import FilterBar from "./FilterBar";
import { isTypingTarget } from "./keyboard";
import MemberDetailPane from "./MemberDetailPane";
import MemberList from "./MemberList";
import { filtersFromParams, filtersToParams, useFilterOptions, useMemberPage } from "./queueApi";
import type { QueueFilters } from "./queueTypes";
import "./queue.css";

export default function QueuePage() {
  const user = useUser();
  const { memberId } = useParams();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const filters = useMemo(() => filtersFromParams(searchParams), [searchParams]);
  const filterKey = filtersToParams(filters).toString();
  const searchRef = useRef<HTMLInputElement>(null);

  // Keyset paging can't jump to page N, so "Previous" needs the cursors of the pages we came through.
  // The stack is tied to the filter set: changing a filter starts again at page 1.
  const [paging, setPaging] = useState<{ filterKey: string; cursors: (string | null)[] }>({
    filterKey,
    cursors: [null],
  });
  const cursors = paging.filterKey === filterKey ? paging.cursors : [null];
  const cursor = cursors[cursors.length - 1];

  const options = useFilterOptions();
  const members = useMemberPage(filters, cursor);
  const page = members.data;

  const updateFilters = useCallback(
    (patch: Partial<QueueFilters>) => setSearchParams(filtersToParams({ ...filters, ...patch })),
    [filters, setSearchParams],
  );

  const selectMember = useCallback(
    (id: string) => navigate({ pathname: `/queue/${encodeURIComponent(id)}`, search: searchParams.toString() }),
    [navigate, searchParams],
  );

  function goToNextPage() {
    if (page?.next_cursor) setPaging({ filterKey, cursors: [...cursors, page.next_cursor] });
  }

  // "Next member" past the end of the page: load the next page, then open its first member.
  const [selectFirstOnLoad, setSelectFirstOnLoad] = useState(false);
  useEffect(() => {
    if (selectFirstOnLoad && page && !members.isPlaceholderData) {
      setSelectFirstOnLoad(false);
      if (page.items.length > 0) selectMember(page.items[0].member_id);
    }
  }, [selectFirstOnLoad, page, members.isPlaceholderData, selectMember]);

  const nextMember = useCallback(() => {
    const items = page?.items ?? [];
    const index = items.findIndex((m) => m.member_id === memberId);
    // The current member may have just dropped out of the list (no open work left); the list is
    // ordered by member_id, so the next one is simply the first id after it.
    const next = index >= 0 ? items[index + 1] : items.find((m) => !memberId || m.member_id > memberId);
    if (next) selectMember(next.member_id);
    else if (page?.next_cursor) {
      setPaging({ filterKey, cursors: [...cursors, page.next_cursor] });
      setSelectFirstOnLoad(true);
    }
  }, [page, memberId, selectMember, filterKey, cursors]);

  // Page-level shortcuts: n = next member, / = search. (j/k live in the detail pane.)
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (isTypingTarget(e)) return;
      if (e.key === "n") {
        e.preventDefault();
        nextMember();
      } else if (e.key === "/") {
        e.preventDefault();
        searchRef.current?.focus();
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [nextMember]);

  return (
    <div className="queue-page">
      <FilterBar filters={filters} options={options.data} onChange={updateFilters} searchRef={searchRef} />
      <div className="queue-split">
        <MemberList
          page={page}
          isLoading={members.isLoading}
          isFetching={members.isFetching}
          error={members.error}
          selectedMemberId={memberId}
          pageNumber={cursors.length}
          onSelect={selectMember}
          onNext={goToNextPage}
          onPrevious={() => setPaging({ filterKey, cursors: cursors.slice(0, -1) })}
        />
        <div className="queue-detail">
          {memberId ? (
            <MemberDetailPane
              key={memberId}
              memberId={memberId}
              includeNonHcc={filters.include_non_hcc}
              readOnly={user.role === "admin"}
              onNextMember={nextMember}
            />
          ) : (
            <div className="card center muted">
              {/* Wrapped in one element: .center is a grid, so bare text + <kbd> would become separate rows. */}
              <p>
                Select a member to see their opportunities — or press <kbd>n</kbd> to start with the first one.
              </p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
