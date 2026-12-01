import React, { useState, useEffect, useCallback, useMemo } from "react";
import {
  Search,
  ShoppingBag,
  DollarSign,
  Clock,
  CheckCircle2,
  RefreshCw,
  Link2,
  X,
  Plus,
  Edit2,
  Trash2,
} from "lucide-react";
import {
  Button,
  Card,
  Badge,
  Table,
  PageHeader,
  PageContainer,
  SectionGroup,
  HeroSummaryBand,
  PageGuideBanner,
  GroupHeader,
  StatCard,
  EmptyState,
  ErrorBanner,
  LoadingState,
  Modal,
  ConfirmDialog,
  Input,
  Select,
  Textarea,
  ToastContainer,
  useToast,
} from "../components/ui";
import { StackedDistributionBar } from "../components/ui/Charts";
import { ExportMenu } from "../components/ui/ExportMenu";
import { api } from "../api/client";
import { useWorkspace } from "../context/WorkspaceContext";

interface OrderItem {
  id: number;
  order_id: string;
  status_stage: string;
  product_id?: number | null;
  product_name: string;
  shop_name?: string | null;
  order_type?: string | null;
  is_shop_ads?: boolean;
  source?: string | null;
  order_date?: string | null;
  content_id?: string | null;
  price: number;
  quantity: number;
  gmv: number;
  commission_rate: number;
  est_commission: number | null;
  actual_commission: number | null;
  settle_date_est: string | null;
  settlement_date_actual?: string | null;
  settle_date_changes: number;
  created_at: string;
  notes?: string | null;
}

interface SummaryData {
  total_orders: number;
  total_gmv: number;
  total_est_commission: number;
  total_settled_commission: number;
}

interface ProductOption {
  id: number;
  name: string;
  commission_rate?: number;
}

const ORDER_STAGE_COLORS: Record<string, string> = {
  settled: "#10B981",
  delivered: "#0EA5E9",
  shipped: "#38BDF8",
  to_ship: "#F59E0B",
  unpaid: "#A1A1AA",
  cancelled: "#F43F5E",
  refunded: "#FB7185",
};

const ORDER_STAGES = ["unpaid", "to_ship", "shipped", "delivered", "settled", "cancelled", "refunded"];

export const OrdersPage: React.FC = () => {
  const { currencySymbol, formatInTimezone } = useWorkspace();
  const { toasts, push, dismiss } = useToast();
  const [orders, setOrders] = useState<OrderItem[]>([]);
  const [products, setProducts] = useState<ProductOption[]>([]);
  const [summary, setSummary] = useState<SummaryData | null>(null);
  const [loading, setLoading] = useState(true);
  const [relinking, setRelinking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [infoMsg, setInfoMsg] = useState<string | null>(null);

  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [orderTypeFilter, setOrderTypeFilter] = useState("");
  const [sourceFilter, setSourceFilter] = useState("");
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);

  const [selectedOrder, setSelectedOrder] = useState<OrderItem | null>(null);
  const [orderEvents, setOrderEvents] = useState<any[]>([]);
  const [eventsLoading, setEventsLoading] = useState(false);

  // Create / Edit Order CRUD State
  const [crudOpen, setCrudOpen] = useState(false);
  const [editingOrder, setEditingOrder] = useState<OrderItem | null>(null);
  const [savingOrder, setSavingOrder] = useState(false);
  const [fOrderId, setFOrderId] = useState("");
  const [fProductId, setFProductId] = useState<string>("");
  const [fProductName, setFProductName] = useState("");
  const [fStage, setFStage] = useState("unpaid");
  const [fGmv, setFGmv] = useState("");
  const [fCommRate, setFCommRate] = useState("0.10");
  const [fEstComm, setFEstComm] = useState("");
  const [fActComm, setFActComm] = useState("");
  const [fOrderDate, setFOrderDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [fSettleEst, setFSettleEst] = useState("");
  const [fShopName, setFShopName] = useState("");
  const [fIsShopAds, setFIsShopAds] = useState(false);
  const [fNotes, setFNotes] = useState("");

  const [deleteTarget, setDeleteTarget] = useState<OrderItem | null>(null);
  const [deletingOrder, setDeletingOrder] = useState(false);

  const fetchOrders = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      let url = `/api/orders?page=${page}&page_size=30`;
      if (search) url += `&search=${encodeURIComponent(search)}`;
      if (statusFilter) url += `&status=${encodeURIComponent(statusFilter)}`;
      if (orderTypeFilter) url += `&order_type=${encodeURIComponent(orderTypeFilter)}`;
      if (sourceFilter) url += `&source=${encodeURIComponent(sourceFilter)}`;
      if (startDate) url += `&start_date=${encodeURIComponent(startDate)}`;
      if (endDate) url += `&end_date=${encodeURIComponent(endDate)}`;

      const sumParams = new URLSearchParams();
      if (startDate) sumParams.set("start_date", startDate);
      if (endDate) sumParams.set("end_date", endDate);
      const sumQ = sumParams.toString();

      const [ordersData, summaryData] = await Promise.all([
        api.get<any>(url),
        api.get<any>(`/api/orders/summary${sumQ ? `?${sumQ}` : ""}`),
      ]);

      if (ordersData) {
        setOrders(ordersData.items || []);
        setTotal(ordersData.total || 0);
      }
      if (summaryData) {
        setSummary(summaryData);
      }
    } catch (err: any) {
      setError(err?.message || "Failed to load orders");
    } finally {
      setLoading(false);
    }
  }, [page, search, statusFilter, orderTypeFilter, sourceFilter, startDate, endDate]);

  useEffect(() => {
    api.get<ProductOption[]>("/api/catalog/products").then((res) => {
      if (Array.isArray(res)) setProducts(res);
    }).catch(() => {});
  }, []);

  useEffect(() => {
    fetchOrders();
  }, [page, statusFilter, orderTypeFilter, sourceFilter, startDate, endDate]);

  const openCreateModal = () => {
    setEditingOrder(null);
    setFOrderId("");
    setFProductId("");
    setFProductName("");
    setFStage("unpaid");
    setFGmv("");
    setFCommRate("0.10");
    setFEstComm("");
    setFActComm("");
    setFOrderDate(new Date().toISOString().slice(0, 10));
    setFSettleEst("");
    setFShopName("");
    setFIsShopAds(false);
    setFNotes("");
    setCrudOpen(true);
  };

  const openEditModal = (o: OrderItem) => {
    setEditingOrder(o);
    setFOrderId(o.order_id);
    setFProductId(o.product_id ? String(o.product_id) : "");
    setFProductName(o.product_name || "");
    setFStage(o.status_stage || "unpaid");
    setFGmv(String(o.gmv ?? 0));
    setFCommRate(String(o.commission_rate ?? 0.1));
    setFEstComm(o.est_commission != null ? String(o.est_commission) : "");
    setFActComm(o.actual_commission != null ? String(o.actual_commission) : "");
    setFOrderDate(o.order_date || "");
    setFSettleEst(o.settle_date_est || "");
    setFShopName(o.shop_name || "");
    setFIsShopAds(Boolean(o.is_shop_ads));
    setFNotes(o.notes || "");
    setCrudOpen(true);
  };

  const handleSaveOrder = async (e: React.FormEvent) => {
    e.preventDefault();
    setSavingOrder(true);
    try {
      const payload: Record<string, any> = {
        status_stage: fStage,
        product_id: fProductId ? Number(fProductId) : null,
        product_name_raw: fProductName.trim() || undefined,
        gmv: parseFloat(fGmv) || 0,
        commission_rate: parseFloat(fCommRate) || 0.1,
        est_commission: fEstComm.trim() ? parseFloat(fEstComm) : null,
        actual_commission: fActComm.trim() ? parseFloat(fActComm) : null,
        order_date: fOrderDate.trim() || null,
        settle_date_est: fSettleEst.trim() || null,
        shop_name: fShopName.trim() || null,
        is_shop_ads: fIsShopAds,
        notes: fNotes.trim() || null,
      };
      if (editingOrder) {
        await api.patch(`/api/orders/${encodeURIComponent(editingOrder.order_id)}`, payload);
        push(`Updated order ${editingOrder.order_id}.`, "success");
      } else {
        if (fOrderId.trim()) payload.order_id = fOrderId.trim();
        await api.post("/api/orders", payload);
        push("Created new manual order.", "success");
      }
      setCrudOpen(false);
      await fetchOrders();
    } catch (err: any) {
      push(err?.message || "Failed to save order", "error");
    } finally {
      setSavingOrder(false);
    }
  };

  const handleDeleteOrder = async () => {
    if (!deleteTarget) return;
    setDeletingOrder(true);
    try {
      await api.delete(`/api/orders/${encodeURIComponent(deleteTarget.order_id)}`);
      push(`Deleted order ${deleteTarget.order_id}.`, "success");
      setDeleteTarget(null);
      await fetchOrders();
    } catch (err: any) {
      push(err?.message || "Failed to delete order", "error");
    } finally {
      setDeletingOrder(false);
    }
  };

  const stageSegments = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const o of orders) {
      const st = o.status_stage || "unpaid";
      counts[st] = (counts[st] || 0) + 1;
    }
    return Object.entries(counts).map(([st, cnt]) => ({
      id: st,
      label: st.replace(/_/g, " ").toUpperCase(),
      value: cnt,
      color: ORDER_STAGE_COLORS[st] || "#71717A",
    }));
  }, [orders]);

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setPage(1);
    fetchOrders();
  };

  const handleRelinkProducts = async () => {
    setRelinking(true);
    setError(null);
    setInfoMsg(null);
    try {
      const res = await api.post<any>("/api/orders/relink-products", {});
      setInfoMsg(`Product linking sweep complete: ${res.relinked_products ?? 0} order(s) linked, ${res.relinked_posts ?? 0} post(s) matched.`);
      await fetchOrders();
    } catch (err: any) {
      setError(err?.message || "Failed to re-link products");
    } finally {
      setRelinking(false);
    }
  };

  const openOrderEvents = async (o: OrderItem) => {
    setSelectedOrder(o);
    setEventsLoading(true);
    setOrderEvents([]);
    try {
      const res = await api.get<any>(`/api/orders/${encodeURIComponent(o.order_id)}/events`);
      setOrderEvents(res.events || []);
    } catch (err: any) {
      setError(`Could not load audit trail for ${o.order_id}: ${err?.message || "Unknown error"}`);
    } finally {
      setEventsLoading(false);
    }
  };

  return (
    <PageContainer>
      <ToastContainer toasts={toasts} onDismiss={dismiss} />
      <PageHeader
        title="Orders Ledger"
        subtitle="TikTok Shop Affiliate orders ingested from mobile screenshots, XLSX exports, or manual entry."
        icon={<ShoppingBag className="w-5 h-5 text-emerald-500" />}
        actions={
          <div className="flex flex-wrap items-center gap-2 w-full sm:w-auto">
            <ExportMenu
              dataset="orders"
              filters={{
                start_date: startDate || undefined,
                end_date: endDate || undefined,
                status: statusFilter || undefined,
                source: sourceFilter || undefined,
              }}
            />
            <Button variant="secondary" size="sm" onClick={handleRelinkProducts} disabled={relinking} className="flex-1 sm:flex-initial">
              <Link2 className="w-3.5 h-3.5 mr-1.5" />
              {relinking ? "Re-linking..." : "Re-link Products"}
            </Button>
            <Button variant="secondary" size="sm" onClick={fetchOrders} disabled={loading} className="flex-1 sm:flex-initial">
              <RefreshCw className={`w-3.5 h-3.5 mr-1.5 ${loading ? "animate-spin" : ""}`} /> Refresh
            </Button>
            <Button variant="primary" size="sm" onClick={openCreateModal} className="flex-1 sm:flex-initial">
              <Plus className="w-3.5 h-3.5 mr-1" /> Add Order
            </Button>
          </div>
        }
      />

      <PageGuideBanner
        storageKey="orders"
        title="How your affiliate Orders Ledger reconciles"
        summary="Orders from mobile screenshots and official XLSX exports merge here by Order ID. Click any row to inspect its status change history from Unpaid to Settled."
      />

      <ErrorBanner error={error} onRetry={fetchOrders} onDismiss={() => setError(null)} />

      {infoMsg && (
        <div className="p-3 rounded-2xl bg-emerald-500/10 border border-emerald-500/20 text-xs text-emerald-700 dark:text-emerald-300">
          {infoMsg}
        </div>
      )}

      {/* Summary Metrics + Stage Distribution */}
      <HeroSummaryBand className="space-y-4">
        <GroupHeader
          title="Commission & Settlement Summary"
          count={summary?.total_orders ?? 0}
          subtitle={startDate || endDate ? `${startDate || "..."} → ${endDate || "today"}` : "All historical dates"}
        />
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3 sm:gap-4">
          <StatCard
            label="Total Orders"
            value={summary?.total_orders.toLocaleString() ?? "0"}
            tone="sky"
            icon={<ShoppingBag className="w-4 h-4" />}
          />
          <StatCard
            label="Gross GMV"
            value={`${currencySymbol}${summary?.total_gmv.toLocaleString(undefined, { minimumFractionDigits: 2 }) ?? "0.00"}`}
            tone="violet"
            icon={<DollarSign className="w-4 h-4" />}
          />
          <StatCard
            label="Est. Commission"
            value={`${currencySymbol}${summary?.total_est_commission.toLocaleString(undefined, { minimumFractionDigits: 2 }) ?? "0.00"}`}
            tone="amber"
            icon={<Clock className="w-4 h-4" />}
          />
          <StatCard
            label="Settled Payouts"
            value={`${currencySymbol}${summary?.total_settled_commission.toLocaleString(undefined, { minimumFractionDigits: 2 }) ?? "0.00"}`}
            tone="emerald"
            icon={<CheckCircle2 className="w-4 h-4" />}
          />
        </div>
        {stageSegments.length > 0 && (
          <div className="p-3.5 rounded-2xl bg-[var(--raised)] hairline-border space-y-2">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-neutral-500">
              Page Stage Breakdown
            </div>
            <StackedDistributionBar segments={stageSegments} />
          </div>
        )}
      </HeroSummaryBand>

      {/* Filter and Search Bar */}
      <SectionGroup title="Filter & Search">
      <Card className="p-4">
        <form onSubmit={handleSearchSubmit} className="grid grid-cols-1 md:grid-cols-12 gap-2.5">
          <div className="relative md:col-span-4">
            <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-neutral-400" />
            <input
              type="text"
              placeholder="Search Order ID, Product, or Shop..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="w-full pl-9 pr-4 py-2 border border-black/[0.08] dark:border-white/[0.1] rounded-xl text-xs bg-neutral-100/80 dark:bg-[#19191F] text-neutral-900 dark:text-neutral-100 focus:outline-none focus:ring-2 focus:ring-sky-500/25"
            />
          </div>

          <select
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value);
              setPage(1);
            }}
            className="md:col-span-2 px-3 py-2 border border-black/[0.08] dark:border-white/[0.1] rounded-xl text-xs bg-neutral-100/80 dark:bg-[#19191F] text-neutral-900 dark:text-neutral-100 focus:outline-none"
          >
            <option value="">All Stages</option>
            <option value="unpaid">Awaiting Payment</option>
            <option value="to_ship">To Ship</option>
            <option value="shipped">In Transit</option>
            <option value="delivered">Delivered</option>
            <option value="settled">Settled</option>
            <option value="cancelled">Cancelled</option>
            <option value="refunded">Refunded</option>
          </select>

          <select
            value={orderTypeFilter}
            onChange={(e) => {
              setOrderTypeFilter(e.target.value);
              setPage(1);
            }}
            className="md:col-span-2 px-3 py-2 border border-black/[0.08] dark:border-white/[0.1] rounded-xl text-xs bg-neutral-100/80 dark:bg-[#19191F] text-neutral-900 dark:text-neutral-100 focus:outline-none"
          >
            <option value="">All Order Types</option>
            <option value="affiliate">Affiliate Orders</option>
            <option value="shop_ads">Shop Ads Orders</option>
          </select>

          <select
            value={sourceFilter}
            onChange={(e) => {
              setSourceFilter(e.target.value);
              setPage(1);
            }}
            className="md:col-span-2 px-3 py-2 border border-black/[0.08] dark:border-white/[0.1] rounded-xl text-xs bg-neutral-100/80 dark:bg-[#19191F] text-neutral-900 dark:text-neutral-100 focus:outline-none"
          >
            <option value="">All Sources</option>
            <option value="xlsx">Weekly XLSX</option>
            <option value="csv">CSV</option>
            <option value="vision">Screenshot OCR</option>
          </select>

          <div className="md:col-span-2 flex items-center gap-2">
            <Button type="submit" size="sm" className="w-full justify-center">Search</Button>
          </div>

          <div className="md:col-span-12 flex flex-wrap items-center gap-2 pt-1 text-[11px] text-neutral-500">
            <span>Order Date Range:</span>
            <input
              type="date"
              value={startDate}
              onChange={(e) => {
                setStartDate(e.target.value);
                setPage(1);
              }}
              className="px-2 py-1 rounded-lg border border-black/[0.08] dark:border-white/[0.1] bg-neutral-100/80 dark:bg-[#19191F] text-xs"
            />
            <span>to</span>
            <input
              type="date"
              value={endDate}
              onChange={(e) => {
                setEndDate(e.target.value);
                setPage(1);
              }}
              className="px-2 py-1 rounded-lg border border-black/[0.08] dark:border-white/[0.1] bg-neutral-100/80 dark:bg-[#19191F] text-xs"
            />
            {(startDate || endDate || orderTypeFilter || sourceFilter || statusFilter || search) && (
              <button
                type="button"
                onClick={() => {
                  setSearch("");
                  setStatusFilter("");
                  setOrderTypeFilter("");
                  setSourceFilter("");
                  setStartDate("");
                  setEndDate("");
                  setPage(1);
                }}
                className="text-sky-500 hover:underline ml-2 cursor-pointer"
              >
                Reset filters
              </button>
            )}
          </div>
        </form>
      </Card>
      </SectionGroup>

      {/* Orders Card */}
      <SectionGroup
        title="Orders Ledger"
        subtitle="Click any Order ID to inspect ingestion audit events."
      >
      <Card className="overflow-hidden">
        {loading && orders.length === 0 ? (
          <LoadingState label="Loading orders ledger..." />
        ) : null}
        {/* Mobile Order Cards */}
        <div className="md:hidden divide-y divide-black/[0.06] dark:divide-white/[0.06]">
          {orders.length === 0 && !loading ? (
            <EmptyState
              icon={<ShoppingBag className="w-5 h-5" />}
              title="No orders found"
              description="Upload TikTok Shop order screenshots or XLSX exports to populate the ledger."
            />
          ) : (
            orders.map((o) => (
              <div key={o.id} className="p-4 space-y-2">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <button
                      type="button"
                      onClick={() => openOrderEvents(o)}
                      className="text-xs font-mono text-sky-500 hover:underline cursor-pointer"
                    >
                      {o.order_id}
                    </button>
                    <div className="text-sm font-medium text-neutral-900 dark:text-neutral-100 line-clamp-1 mt-0.5">
                      {o.product_name}
                    </div>
                    <div className="text-[11px] text-neutral-400">
                      {o.order_date || "—"} · {o.shop_name || "Unknown shop"} · {o.is_shop_ads ? "Shop Ads" : "Affiliate"} ({o.source || "manual"})
                    </div>
                  </div>
                  <Badge
                    variant={
                      o.status_stage === "settled"
                        ? "success"
                        : o.status_stage === "shipped" || o.status_stage === "delivered"
                        ? "info"
                        : o.status_stage === "cancelled" || o.status_stage === "refunded"
                        ? "destructive"
                        : "warning"
                    }
                    className="capitalize shrink-0"
                  >
                    {o.status_stage.replace(/_/g, " ")}
                  </Badge>
                </div>
                <div className="grid grid-cols-3 gap-2 pt-1 text-xs tabular-nums">
                  <div>
                    <span className="text-[10px] text-neutral-400 block">GMV</span>
                    <span className="font-semibold">₱{o.gmv.toFixed(2)}</span>
                  </div>
                  <div>
                    <span className="text-[10px] text-neutral-400 block">Est. Comm</span>
                    <span className="text-amber-600 dark:text-amber-400 font-medium">
                      {o.est_commission ? `₱${o.est_commission.toFixed(2)}` : "-"}
                    </span>
                  </div>
                  <div>
                    <span className="text-[10px] text-neutral-400 block">Settled</span>
                    <span className="text-emerald-600 dark:text-emerald-400 font-semibold">
                      {o.actual_commission ? `${currencySymbol}${o.actual_commission.toFixed(2)}` : "-"}
                    </span>
                  </div>
                </div>
                <div className="flex items-center justify-end gap-1.5 pt-1">
                  <Button variant="secondary" size="sm" onClick={() => openEditModal(o)}>
                    <Edit2 className="w-3 h-3" /> Edit
                  </Button>
                  <Button variant="ghost" size="sm" onClick={() => setDeleteTarget(o)} className="text-rose-500">
                    <Trash2 className="w-3 h-3" />
                  </Button>
                </div>
              </div>
            ))
          )}
        </div>

        <div className="hidden md:block p-4 overflow-x-auto">
          <Table>
            <thead>
              <tr className="border-b border-black/[0.06] dark:border-white/[0.08] text-left text-[11px] uppercase tracking-wider font-semibold text-neutral-500">
                <th className="py-2.5">Order ID / Date</th>
                <th className="py-2.5">Stage</th>
                <th className="py-2.5">Product &amp; Shop</th>
                <th className="py-2.5">Type / Source</th>
                <th className="py-2.5 text-right">GMV</th>
                <th className="py-2.5 text-right">Est. Comm</th>
                <th className="py-2.5 text-right">Settled Comm</th>
                <th className="py-2.5 pl-4">Settle Date</th>
                <th className="py-2.5 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-black/[0.05] dark:divide-white/[0.06] text-xs">
              {orders.map((o) => (
                <tr key={o.id} className="hover:bg-neutral-50/80 dark:hover:bg-white/[0.02]">
                  <td className="py-3">
                    <button
                      type="button"
                      onClick={() => openOrderEvents(o)}
                      className="font-mono font-medium text-sky-600 dark:text-sky-400 hover:underline cursor-pointer block"
                      title="Inspect order audit trail"
                    >
                      {o.order_id}
                    </button>
                    <span className="text-[11px] text-neutral-400 tabular-nums">{o.order_date || "-"}</span>
                  </td>
                  <td className="py-3">
                    <Badge
                      variant={
                        o.status_stage === "settled"
                          ? "success"
                          : o.status_stage === "shipped" || o.status_stage === "delivered"
                          ? "info"
                          : o.status_stage === "cancelled" || o.status_stage === "refunded"
                          ? "destructive"
                          : "warning"
                      }
                      className="capitalize"
                    >
                      {o.status_stage.replace(/_/g, " ")}
                    </Badge>
                  </td>
                  <td className="py-3 max-w-xs">
                    <div className="truncate font-medium" title={o.product_name}>
                      {o.product_name}
                    </div>
                    <div className="text-[11px] text-neutral-400 truncate">
                      {o.shop_name || "—"} {o.product_id ? "· Linked" : "· Unlinked"}
                    </div>
                  </td>
                  <td className="py-3">
                    <div className="flex flex-col gap-1 items-start">
                      <Badge variant={o.is_shop_ads ? "warning" : "outline"}>
                        {o.is_shop_ads ? "Shop Ads" : "Affiliate"}
                      </Badge>
                      <span className="text-[10px] font-mono text-neutral-400">{o.source || "manual"}</span>
                    </div>
                  </td>
                  <td className="py-3 text-right font-medium tabular-nums">{currencySymbol}{o.gmv.toFixed(2)}</td>
                  <td className="py-3 text-right text-amber-600 dark:text-amber-400 tabular-nums">
                    {o.est_commission ? `${currencySymbol}${o.est_commission.toFixed(2)}` : "-"}
                  </td>
                  <td className="py-3 text-right text-emerald-600 dark:text-emerald-400 font-medium tabular-nums">
                    {o.actual_commission ? `${currencySymbol}${o.actual_commission.toFixed(2)}` : "-"}
                  </td>
                  <td className="py-3 pl-4 text-neutral-400 text-[11px] tabular-nums">
                    {o.settlement_date_actual || o.settle_date_est || "-"}
                    {o.settle_date_changes > 0 && (
                      <span className="ml-1 text-amber-500 font-semibold" title={`Changed ${o.settle_date_changes} times`}>
                        ({o.settle_date_changes}x)
                      </span>
                    )}
                  </td>
                  <td className="py-3 text-right whitespace-nowrap space-x-1">
                    <Button variant="ghost" size="sm" onClick={() => openEditModal(o)} title="Edit order">
                      <Edit2 className="w-3.5 h-3.5" />
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => setDeleteTarget(o)}
                      className="text-rose-500"
                      title="Delete order"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </Button>
                  </td>
                </tr>
              ))}
              {orders.length === 0 && !loading && (
                <tr>
                  <td colSpan={9} className="py-8 text-center text-neutral-400">
                    No orders found.
                  </td>
                </tr>
              )}
            </tbody>
          </Table>
        </div>

        {/* Pagination */}
        <div className="flex items-center justify-between p-4 border-t border-black/[0.06] dark:border-white/[0.08] text-xs text-neutral-500">
          <div>Showing {orders.length} of {total} orders</div>
          <div className="flex gap-2">
            <Button
              variant="secondary"
              size="sm"
              disabled={page <= 1}
              onClick={() => setPage(page - 1)}
            >
              Previous
            </Button>
            <Button
              variant="secondary"
              size="sm"
              disabled={orders.length < 30 || page * 30 >= total}
              onClick={() => setPage(page + 1)}
            >
              Next
            </Button>
          </div>
        </div>
      </Card>
      </SectionGroup>

      {/* Order Event History Modal */}
      {selectedOrder && (
        <div
          className="fixed inset-0 z-50 bg-black/50 backdrop-blur-sm flex items-center justify-center p-4"
          onClick={() => setSelectedOrder(null)}
        >
          <div
            className="w-full max-w-lg rounded-2xl bg-[var(--raised)] hairline-border shadow-2xl p-5 space-y-4"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-2">
              <div>
                <div className="text-xs font-mono text-sky-500">{selectedOrder.order_id}</div>
                <h3 className="text-sm font-semibold text-neutral-900 dark:text-white mt-0.5 line-clamp-1">
                  {selectedOrder.product_name}
                </h3>
                <div className="text-[11px] text-neutral-400 mt-0.5">
                  Shop: {selectedOrder.shop_name || "—"} · Content ID: {selectedOrder.content_id || "—"}
                </div>
              </div>
              <button
                type="button"
                onClick={() => setSelectedOrder(null)}
                className="p-1 rounded-lg hover:bg-black/[0.05] dark:hover:bg-white/[0.08] cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="border-t border-black/[0.06] dark:border-white/[0.08] pt-3">
              <div className="text-xs font-semibold text-neutral-500 mb-2">Audit Timeline</div>
              {eventsLoading ? (
                <LoadingState label="Loading event history..." compact />
              ) : orderEvents.length === 0 ? (
                <div className="text-xs text-neutral-400 py-4 text-center">No stage transitions recorded yet.</div>
              ) : (
                <div className="space-y-2 max-h-64 overflow-y-auto">
                  {orderEvents.map((ev, idx) => (
                    <div
                      key={idx}
                      className="p-2.5 rounded-xl bg-[var(--well)] hairline-border text-xs space-y-1"
                    >
                      <div className="flex items-center justify-between">
                        <span className="font-mono text-[11px] text-sky-500">
                          {ev.source} · {ev.old_stage || "new"} → {ev.new_stage || "unchanged"}
                        </span>
                        <span className="text-[10px] text-neutral-400 tabular-nums">
                          {ev.created_at ? formatInTimezone(ev.created_at) : ""}
                        </span>
                      </div>
                      {ev.changes_json && (
                        <div className="text-[11px] font-mono text-neutral-500 break-all">{ev.changes_json}</div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Create / Edit Order Modal */}
      <Modal
        open={crudOpen}
        onClose={() => !savingOrder && setCrudOpen(false)}
        title={editingOrder ? `Edit Order ${editingOrder.order_id}` : "Add Manual Order"}
      >
        <form onSubmit={handleSaveOrder} className="space-y-3 text-xs">
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1">
              <label className="block font-medium text-neutral-600 dark:text-neutral-300">Order ID</label>
              <Input
                value={fOrderId}
                onChange={(e) => setFOrderId(e.target.value)}
                disabled={Boolean(editingOrder)}
                placeholder="Auto-generated if blank"
                className="font-mono"
              />
            </div>
            <Select
              label="Stage"
              value={fStage}
              onChange={(e) => setFStage(e.target.value)}
            >
              {ORDER_STAGES.map((st) => (
                <option key={st} value={st}>{st.replace(/_/g, " ")}</option>
              ))}
            </Select>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <Select
              label="Linked Catalog Product"
              value={fProductId}
              onChange={(e) => {
                const pid = e.target.value;
                setFProductId(pid);
                const match = products.find((p) => String(p.id) === pid);
                if (match && !fProductName.trim()) setFProductName(match.name);
              }}
            >
              <option value="">-- Unlinked / Custom --</option>
              {products.map((p) => (
                <option key={p.id} value={p.id}>{p.name}</option>
              ))}
            </Select>
            <div className="space-y-1">
              <label className="block font-medium text-neutral-600 dark:text-neutral-300">Product Title</label>
              <Input
                value={fProductName}
                onChange={(e) => setFProductName(e.target.value)}
                placeholder="TikTok Shop item name"
              />
            </div>
          </div>

          <div className="grid grid-cols-3 gap-2.5">
            <div className="space-y-1">
              <label className="block font-medium text-neutral-600 dark:text-neutral-300">GMV ({currencySymbol})</label>
              <Input type="number" step="0.01" required value={fGmv} onChange={(e) => setFGmv(e.target.value)} />
            </div>
            <div className="space-y-1">
              <label className="block font-medium text-neutral-600 dark:text-neutral-300">Est. Comm</label>
              <Input type="number" step="0.01" value={fEstComm} onChange={(e) => setFEstComm(e.target.value)} />
            </div>
            <div className="space-y-1">
              <label className="block font-medium text-neutral-600 dark:text-neutral-300">Settled Comm</label>
              <Input type="number" step="0.01" value={fActComm} onChange={(e) => setFActComm(e.target.value)} />
            </div>
          </div>

          <div className="grid grid-cols-3 gap-2.5">
            <div className="space-y-1">
              <label className="block font-medium text-neutral-600 dark:text-neutral-300">Order Date</label>
              <Input type="date" value={fOrderDate} onChange={(e) => setFOrderDate(e.target.value)} />
            </div>
            <div className="space-y-1">
              <label className="block font-medium text-neutral-600 dark:text-neutral-300">Settle Date Est.</label>
              <Input type="date" value={fSettleEst} onChange={(e) => setFSettleEst(e.target.value)} />
            </div>
            <div className="space-y-1">
              <label className="block font-medium text-neutral-600 dark:text-neutral-300">Shop Name</label>
              <Input value={fShopName} onChange={(e) => setFShopName(e.target.value)} placeholder="Optional" />
            </div>
          </div>

          <label className="flex items-center gap-2 cursor-pointer select-none pt-1">
            <input
              type="checkbox"
              checked={fIsShopAds}
              onChange={(e) => setFIsShopAds(e.target.checked)}
              className="rounded border-neutral-300 text-sky-500"
            />
            <span className="text-neutral-600 dark:text-neutral-300">Attributed to Shop Ads</span>
          </label>

          <Textarea label="Notes" rows={2} value={fNotes} onChange={(e) => setFNotes(e.target.value)} />

          <div className="flex justify-end gap-2 pt-2 hairline-t">
            <Button type="button" variant="secondary" size="sm" onClick={() => setCrudOpen(false)} disabled={savingOrder}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" size="sm" disabled={savingOrder}>
              {savingOrder ? "Saving..." : editingOrder ? "Save Order" : "Create Order"}
            </Button>
          </div>
        </form>
      </Modal>

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        onClose={() => !deletingOrder && setDeleteTarget(null)}
        onConfirm={handleDeleteOrder}
        title="Delete Order Record?"
        description={
          deleteTarget
            ? `Permanently delete order ${deleteTarget.order_id} (${deleteTarget.product_name}) and recalculate daily sales?`
            : undefined
        }
        confirmLabel="Delete Order"
        variant="danger"
        loading={deletingOrder}
      />
    </PageContainer>
  );
};
