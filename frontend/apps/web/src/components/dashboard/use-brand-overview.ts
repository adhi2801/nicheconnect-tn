"use client";

import { useMemo } from "react";
import { ongoing } from "@/lib/dashboard";
import { useCampaignReports, useMyCampaigns } from "@/lib/queries";

/** The brand's ongoing campaigns and each one's report, read once and shared by every card that needs them (the cache dedupes the reads). */
export function useBrandOverview() {
  const campaigns = useMyCampaigns();
  const list = useMemo(() => (campaigns.data ? ongoing(campaigns.data) : []), [campaigns.data]);
  const ongoingTotal = (campaigns.data ?? []).filter((c) => c.status === "open" || c.status === "closed").length;
  const { reports, pending, failed, retry } = useCampaignReports(list.map((c) => c.id));
  return {
    list,
    /** Every campaign the brand has, any status; undefined until they load. */
    total: campaigns.data?.length,
    reports,
    byId: useMemo(() => new Map(reports.map((r) => [r.campaign_id, r])), [reports]),
    loading: campaigns.isPending || (list.length > 0 && pending),
    failedLoad: campaigns.isError,
    failedReports: failed,
    /** Ongoing campaigns in all; the cards and numbers cover only the newest ONGOING_LIMIT of them. */
    ongoingTotal,
    retryReports: retry,
  };
}
