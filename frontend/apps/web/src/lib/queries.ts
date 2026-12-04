import { useInfiniteQuery, useQueries, useQuery, useQueryClient, type InfiniteData } from "@tanstack/react-query";
import { api } from "./api";
import type { Application } from "./applications";
import { discoverQuery, type Campaign, type Filters } from "./campaigns";
import { ApiError, apiErrorFrom } from "./errors";
import type { Memo } from "./deals";
import type { Role } from "./session";

// Server data lives in one query cache (docs/standards/frontend.md section 9). Each screen asks for what it shows, and nothing here
// is copied into another store. A failed call becomes an ApiError that says what kind of failure it was.
async function unwrap<T>(request: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<T> {
  let result: { data?: T; error?: unknown; response: Response };
  try {
    result = await request;
  } catch {
    throw new ApiError("network");
  }
  if (result.data !== undefined) return result.data;
  throw apiErrorFrom(result.response, result.error);
}

export type Profile = { found: true; name: string } | { found: false };

/** The person's own profile. A new account has none yet (404), which is a state and not an error. */
export function useProfile(role: Role) {
  return useQuery({
    queryKey: ["profile", role],
    staleTime: 5 * 60_000,
    queryFn: async (): Promise<Profile> => {
      try {
        if (role === "creator") return { found: true, name: (await unwrap(api.GET("/api/v1/creators/me"))).display_name };
        return { found: true, name: (await unwrap(api.GET("/api/v1/brands/me"))).name };
      } catch (error) {
        if (error instanceof ApiError && error.kind === "not_found") return { found: false };
        throw error;
      }
    },
  });
}

/** What is waiting on the person, most urgent first. Worked out fresh each time, so it also refreshes when the tab regains focus. */
export const useAttention = () => useQuery({ queryKey: ["attention"], queryFn: () => unwrap(api.GET("/api/v1/me/attention")) });

export const usePaymentTotals = () => useQuery({ queryKey: ["payment-totals"], queryFn: () => unwrap(api.GET("/api/v1/payments/mine/totals")) });

export const useUnreadCount = () =>
  useQuery({ queryKey: ["unread"], queryFn: () => unwrap(api.GET("/api/v1/notifications/unread-count")), refetchInterval: 60_000, refetchIntervalInBackground: false });

/** Every deal the person is in. Pilot scale: up to five pages of a hundred, then it stops. */
export const useDeals = () =>
  useQuery({
    queryKey: ["deals"],
    queryFn: async () => {
      const memos: Memo[] = [];
      let cursor: string | undefined;
      for (let page = 0; page < 5; page++) {
        const result = await unwrap(api.GET("/api/v1/deal-memos/mine", { params: { query: { limit: 100, cursor } } }));
        memos.push(...result.items);
        if (!result.next_cursor) break;
        cursor = result.next_cursor;
      }
      return memos;
    },
  });

/** The newest payments, each with its campaign, brand and creator, so a table needs no call per row. */
export const usePayments = () => useQuery({ queryKey: ["payments"], queryFn: async () => (await unwrap(api.GET("/api/v1/payments/mine", { params: { query: { limit: 100 } } }))).items });

// ---- Finding work and applying (screen-plan C0 to C5) ----

/** Cities where creators have published Passports, to suggest while typing. A suggestion only: any city may be typed. Read only once
 *  a city field is used (`enabled`), so it never counts against a screen's two calls. */
export const useCities = (enabled = true) => useQuery({ queryKey: ["cities"], enabled, staleTime: 60 * 60_000, queryFn: () => unwrap(api.GET("/api/v1/cities")) });

/** Open campaigns, twenty at a time by cursor, for these filters. */
export const useDiscover = (filters: Filters) =>
  useInfiniteQuery({
    queryKey: ["discover", filters],
    initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam }) => unwrap(api.GET("/api/v1/campaigns/discover", { params: { query: discoverQuery(filters, pageParam) } })),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });

const campaignQuery = (id: string) => ({ queryKey: ["campaign", id], staleTime: 60_000, queryFn: () => unwrap(api.GET("/api/v1/campaigns/{campaign_id}", { params: { path: { campaign_id: id } } })) });

/** One campaign. Opened from Discover, it starts from the card Discover already holds (placeholder data), so the brand is known at
 *  once and the brand's record is asked for in parallel, not after the campaign (frontend.md section 4: in parallel, never a chain).
 *  Opened from a link, the record waits for the campaign: a chain of two, until the backend carries the record on the campaign. */
export const useCampaign = (id: string) => {
  const client = useQueryClient();
  return useQuery({
    ...campaignQuery(id),
    placeholderData: () => {
      for (const [, data] of client.getQueriesData<InfiniteData<{ items: Campaign[] }>>({ queryKey: ["discover"] })) {
        const found = data?.pages.flatMap((p) => p.items).find((c) => c.id === id);
        if (found) return found;
      }
      return undefined;
    },
  });
};

/** A brand's payment record. Read only once the campaign has said which brand it is. */
export const useReliability = (brandId: string | undefined) =>
  useQuery({ queryKey: ["reliability", brandId], enabled: !!brandId, staleTime: 5 * 60_000, queryFn: () => unwrap(api.GET("/api/v1/brands/{brand_id}/reliability", { params: { path: { brand_id: brandId ?? "" } } })) });

/** Every application the creator sent. Pilot scale: up to five pages of a hundred, as Deals does. Shared by Discover (to mark what
 *  was applied to), a campaign (to show your application) and My applications. */
export const useMyApplications = (enabled = true) =>
  useQuery({
    queryKey: ["my-applications"],
    enabled,
    queryFn: async () => {
      const items: Application[] = [];
      let cursor: string | undefined;
      for (let page = 0; page < 5; page++) {
        const result = await unwrap(api.GET("/api/v1/applications/me", { params: { query: { limit: 100, cursor } } }));
        items.push(...result.items);
        if (!result.next_cursor) break;
        cursor = result.next_cursor;
      }
      return items;
    },
  });

export const useApplicationFeedback = () => useQuery({ queryKey: ["application-feedback"], queryFn: () => unwrap(api.GET("/api/v1/applications/me/feedback")) });

/** STOPGAP for request R7: an application carries no campaign title or brand name, so each distinct campaign is read once (shared
 *  with the campaign screen's cache). This breaks ux.md's two-call rule and goes when the backend adds the names. */
//  Bounded so it cannot exhaust the campaign read's limit (60 a minute an account): read once, kept 10 minutes, not read again when the
//  tab regains focus, never retried. A creator with more campaigns than that limit sees "didn't load" on the rest until R7.
export const useCampaignsFor = (ids: string[]) =>
  useQueries({
    queries: ids.map((id) => ({ ...campaignQuery(id), staleTime: 10 * 60_000, refetchOnWindowFocus: false, retry: false })),
    combine: (results) => new Map(ids.map((id, i) => [id, results[i]])),
  });

// ---- The dashboards (frontend/design/dashboard-plan.md) ----

/** The brand's own campaigns, newest first. Pilot scale: the first fifty. */
export const useMyCampaigns = (enabled = true) =>
  useQuery({ queryKey: ["my-campaigns"], enabled, queryFn: async () => (await unwrap(api.GET("/api/v1/campaigns", { params: { query: { limit: 50 } } }))).items });

/** One report per campaign, read together: each carries the applications, every deal's stage and what the screenshots said, so a
 *  campaign card needs no second call. A campaign whose report did not load is counted in `failed`, never left out silently. */
export const useCampaignReports = (ids: string[]) =>
  useQueries({
    // The backend allows 20 report reads a minute per account (report_router.py): a report is kept for five minutes and not read again
    // just because the window regained focus, so a dashboard of six campaigns cannot run into the limit by being looked at.
    queries: ids.map((id) => ({
      queryKey: ["campaign-report", id],
      staleTime: 5 * 60_000,
      refetchOnWindowFocus: false,
      retry: false,
      queryFn: () => unwrap(api.GET("/api/v1/campaigns/{campaign_id}/report", { params: { path: { campaign_id: id } } })),
    })),
    combine: (results) => ({
      reports: results.flatMap((r) => (r.data ? [r.data] : [])),
      pending: results.some((r) => r.isPending),
      failed: results.filter((r) => r.isError).length,
      /** Reads again only the reports that failed. */
      retry: () => { for (const r of results) if (r.isError) void r.refetch(); },
    }),
  });

/** What stands behind a post: its approved proofs and the files on them, each with the numbers read from the screenshot and the checks
 *  the backend ran. Read only when a brand opens a post (`memoId` set), because it is up to four calls. */
export const usePostEvidence = (memoId: string | null) =>
  useQuery({
    queryKey: ["post-evidence", memoId],
    enabled: !!memoId,
    staleTime: 60_000,
    retry: false,
    queryFn: async () => {
      const id = memoId ?? "";
      // Only approved work: the figures beside it come from approved work alone (the campaign report), so a submission the brand sent back
      // never appears as if it counted.
      const proofs = (await unwrap(api.GET("/api/v1/deal-memos/{memo_id}/proof", { params: { path: { memo_id: id } } }))).filter((p) => p.status === "approved").slice(0, 3);
      const files = await Promise.all(proofs.map((p) => unwrap(api.GET("/api/v1/deal-memos/{memo_id}/proof/{proof_id}/files", { params: { path: { memo_id: id, proof_id: p.id } } }))));
      return { proofs, files: files.flat() };
    },
  });

// ---- One deal's page (screen-plan C7 and B10) ----

/** Everything one deal's page shows, read together: the memo (its stage and whose move it is), the payment (none until the work is
 *  approved: a 404 is that state, not an error), the work sent, and the sealed record. Four reads in parallel, never a chain. */
/** A deal's four reads. Opened from a list that already holds the memo (the Deals drawer), the memo is seeded from it and not read again
 *  for half a minute, so the drawer makes three calls, not four. */
export const useDealPage = (id: string, listed?: Memo) =>
  useQueries({
    queries: [
      { queryKey: ["deal", id], queryFn: () => unwrap(api.GET("/api/v1/deal-memos/{memo_id}", { params: { path: { memo_id: id } } })), ...(listed ? { initialData: listed, staleTime: 30_000 } : {}) },
      {
        queryKey: ["deal-payment", id],
        queryFn: async () => {
          try {
            return await unwrap(api.GET("/api/v1/deal-memos/{memo_id}/payment", { params: { path: { memo_id: id } } }));
          } catch (error) {
            if (error instanceof ApiError && error.kind === "not_found") return null;
            throw error;
          }
        },
      },
      { queryKey: ["deal-proof", id], queryFn: () => unwrap(api.GET("/api/v1/deal-memos/{memo_id}/proof", { params: { path: { memo_id: id } } })) },
      { queryKey: ["deal-record", id], queryFn: () => unwrap(api.GET("/api/v1/deal-memos/{memo_id}/record", { params: { path: { memo_id: id } } })) },
    ],
    combine: ([memo, payment, proof, record]) => ({ memo: memo!, payment: payment!, proof: proof!, record: record! }), // four queries, four results
  });

/** A dispute's timeline, read only when the memo says one is open. */
export const useDealDispute = (id: string, enabled: boolean) =>
  useQuery({ queryKey: ["deal-dispute", id], enabled, queryFn: () => unwrap(api.GET("/api/v1/deal-memos/{memo_id}/payment/dispute", { params: { path: { memo_id: id } } })) });
