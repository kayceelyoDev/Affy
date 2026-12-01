import React, { useState, useEffect, useMemo } from 'react';
import { Link } from 'react-router-dom';
import {
  Card,
  Button,
  Input,
  Select,
  Badge,
  PageHeader,
  PageContainer,
  SectionGroup,
  HeroSummaryBand,
  PageGuideBanner,
  GroupHeader,
  Modal,
  ConfirmDialog,
  ToastContainer,
  useToast,
  Table,
  EmptyState,
} from '../components/ui';
import { StackedDistributionBar } from '../components/ui/Charts';
import { ExportMenu } from '../components/ui/ExportMenu';
import { api } from '../api/client';
import { Plus, Trash2, Edit2, Check, X, Film, AlertTriangle, RefreshCw, Package, Tag } from 'lucide-react';

interface ProductItem {
  id: number;
  name: string;
  category: string;
  folder_path: string;
  commission_rate: number;
  margin_rate: number;
  target_demographic?: string;
  active: boolean;
  tiktok_product_id?: string | null;
  tiktok_product_url?: string | null;
  clip_count: number;
  usable_duration: number;
}

interface AliasItem {
  id: number;
  product_id?: number | null;
  raw_alias: string;
  confidence: number;
  status: string;
}

export const ProductsPage: React.FC = () => {
  const { toasts, push, dismiss } = useToast();
  const [products, setProducts] = useState<ProductItem[]>([]);
  const [aliases, setAliases] = useState<AliasItem[]>([]);
  const [aliasFilter, setAliasFilter] = useState<'all' | 'pending_review' | 'linked'>('pending_review');
  const [editingId, setEditingId] = useState<number | null>(null);
  const [editName, setEditName] = useState('');
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [isScanning, setIsScanning] = useState(false);

  // Full Edit Product Modal state
  const [editProduct, setEditProduct] = useState<ProductItem | null>(null);
  const [epName, setEpName] = useState('');
  const [epCategory, setEpCategory] = useState('Electronics');
  const [epCommRate, setEpCommRate] = useState('0.15');
  const [epMarginRate, setEpMarginRate] = useState('0.20');
  const [epDemo, setEpDemo] = useState('');
  const [epActive, setEpActive] = useState(true);
  const [epTtId, setEpTtId] = useState('');
  const [epTtUrl, setEpTtUrl] = useState('');
  const [savingProduct, setSavingProduct] = useState(false);

  // Delete Product ConfirmDialog
  const [deleteProdTarget, setDeleteProdTarget] = useState<ProductItem | null>(null);
  const [deletingProd, setDeletingProd] = useState(false);

  // Alias CRUD Modal & Confirm
  const [aliasModalOpen, setAliasModalOpen] = useState(false);
  const [editingAlias, setEditingAlias] = useState<AliasItem | null>(null);
  const [aRaw, setARaw] = useState('');
  const [aProdId, setAProdId] = useState('');
  const [savingAlias, setSavingAlias] = useState(false);
  const [deleteAliasTarget, setDeleteAliasTarget] = useState<AliasItem | null>(null);
  const [deletingAlias, setDeletingAlias] = useState(false);

  // New product form & Yellow Basket ID edit
  const [showNewModal, setShowNewModal] = useState(false);
  const [newName, setNewName] = useState('');
  const [newCategory, setNewCategory] = useState('Electronics');
  const [newCommission, setNewCommission] = useState('0.15');
  const [newTiktokProductId, setNewTiktokProductId] = useState('');
  const [editingBasketId, setEditingBasketId] = useState<number | null>(null);
  const [editBasketVal, setEditBasketVal] = useState('');

  useEffect(() => {
    fetchProducts();
    fetchAliases();
  }, []);

  useEffect(() => {
    fetchAliases();
  }, [aliasFilter]);

  const fetchProducts = async () => {
    try {
      const data = await api.get<ProductItem[]>('/api/catalog/products');
      setProducts(data);
    } catch (e: any) {
      setErrorBanner(`Failed to load products: ${e?.message || 'Unknown error'}`);
    }
  };

  const fetchAliases = async () => {
    try {
      const q = aliasFilter === 'all' ? '' : `?status_filter=${aliasFilter}`;
      const data = await api.get<AliasItem[]>(`/api/catalog/aliases${q}`);
      setAliases(Array.isArray(data) ? data : []);
    } catch (e: any) {
      setErrorBanner(`Failed to load aliases: ${e?.message || 'Unknown error'}`);
    }
  };

  const handleRename = async (id: number) => {
    if (!editName.trim()) return;
    try {
      await api.put(`/api/catalog/products/${id}`, { name: editName.trim() });
      setEditingId(null);
      push('Product renamed.', 'success');
      await fetchProducts();
    } catch (e: any) {
      setErrorBanner(e.message);
    }
  };

  const openEditProductModal = (p: ProductItem) => {
    setEditProduct(p);
    setEpName(p.name);
    setEpCategory(p.category || 'Electronics');
    setEpCommRate(String(p.commission_rate ?? 0.15));
    setEpMarginRate(String(p.margin_rate ?? 0.2));
    setEpDemo(p.target_demographic || '');
    setEpActive(Boolean(p.active));
    setEpTtId(p.tiktok_product_id || '');
    setEpTtUrl(p.tiktok_product_url || '');
  };

  const handleSaveEditProduct = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editProduct || !epName.trim()) return;
    setSavingProduct(true);
    try {
      await api.put(`/api/catalog/products/${editProduct.id}`, {
        name: epName.trim(),
        category: epCategory,
        commission_rate: parseFloat(epCommRate) || 0.15,
        margin_rate: parseFloat(epMarginRate) || 0.2,
        target_demographic: epDemo.trim() || null,
        active: epActive,
        tiktok_product_id: epTtId.trim() || null,
        tiktok_product_url: epTtUrl.trim() || null,
      });
      push(`Updated "${epName.trim()}".`, 'success');
      setEditProduct(null);
      await fetchProducts();
    } catch (err: any) {
      setErrorBanner(err?.message || 'Update failed');
    } finally {
      setSavingProduct(false);
    }
  };

  const requestDelete = (p: ProductItem) => {
    if (p.clip_count > 0) {
      setErrorBanner(`Delete Guard Triggered: Cannot delete "${p.name}" because it contains ${p.clip_count} active clips.`);
      return;
    }
    setDeleteProdTarget(p);
  };

  const confirmDeleteProduct = async () => {
    if (!deleteProdTarget) return;
    setDeletingProd(true);
    try {
      await api.delete(`/api/catalog/products/${deleteProdTarget.id}`);
      push(`Deleted "${deleteProdTarget.name}".`, 'success');
      setDeleteProdTarget(null);
      await fetchProducts();
    } catch (e: any) {
      setErrorBanner(e.message);
    } finally {
      setDeletingProd(false);
    }
  };

  const handleSaveAlias = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!aRaw.trim()) return;
    setSavingAlias(true);
    try {
      if (editingAlias) {
        await api.patch(`/api/catalog/aliases/${editingAlias.id}`, {
          raw_alias: aRaw.trim(),
          product_id: aProdId ? Number(aProdId) : null,
        });
        push('Alias updated.', 'success');
      } else {
        await api.post('/api/catalog/aliases', {
          raw_alias: aRaw.trim(),
          product_id: aProdId ? Number(aProdId) : null,
        });
        push('Alias created.', 'success');
      }
      setAliasModalOpen(false);
      await fetchAliases();
    } catch (e: any) {
      setErrorBanner(e?.message || 'Alias save failed');
    } finally {
      setSavingAlias(false);
    }
  };

  const confirmDeleteAlias = async () => {
    if (!deleteAliasTarget) return;
    setDeletingAlias(true);
    try {
      await api.delete(`/api/catalog/aliases/${deleteAliasTarget.id}`);
      push('Alias deleted.', 'success');
      setDeleteAliasTarget(null);
      await fetchAliases();
    } catch (e: any) {
      setErrorBanner(e?.message || 'Alias delete failed');
    } finally {
      setDeletingAlias(false);
    }
  };

  const catalogSegments = useMemo(() => {
    let ready = 0;
    let low = 0;
    let empty = 0;
    let inactive = 0;
    for (const p of products) {
      if (!p.active) inactive += 1;
      else if ((p.clip_count || 0) >= 4) ready += 1;
      else if ((p.clip_count || 0) > 0) low += 1;
      else empty += 1;
    }
    return [
      { id: 'ready', label: 'Ready (4+ clips)', value: ready, color: '#10B981' },
      { id: 'low', label: 'Low Clips (1-3)', value: low, color: '#F59E0B' },
      { id: 'empty', label: 'Empty (0)', value: empty, color: '#F43F5E' },
      { id: 'inactive', label: 'Inactive', value: inactive, color: '#71717A' },
    ];
  }, [products]);

  const handleSaveBasketId = async (id: number) => {
    try {
      await api.put(`/api/catalog/products/${id}`, { tiktok_product_id: editBasketVal.trim() });
      setEditingBasketId(null);
      await fetchProducts();
    } catch (e: any) {
      setErrorBanner(e.message);
    }
  };

  const handleCreateProduct = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newName.trim()) return;
    setErrorBanner(null);
    try {
      await api.post('/api/catalog/products', {
        name: newName.trim(),
        category: newCategory,
        commission_rate: parseFloat(newCommission) || 0.15,
        tiktok_product_id: newTiktokProductId.trim() || null,
      });
      setShowNewModal(false);
      setNewName('');
      setNewTiktokProductId('');
      await fetchProducts();
    } catch (e: any) {
      setErrorBanner(e.message);
    }
  };

  const handleRescan = async () => {
    setIsScanning(true);
    try {
      await api.post('/api/catalog/rescan');
      await fetchProducts();
    } catch (e: any) {
      setErrorBanner(e.message);
    } finally {
      setIsScanning(false);
    }
  };

  const handleLinkAlias = async (aliasId: number, productId: number) => {
    try {
      await api.post(`/api/catalog/aliases/${aliasId}/link?product_id=${productId}`);
      push('Alias linked to product.', 'success');
      await fetchAliases();
    } catch (e: any) {
      setErrorBanner(e.message);
    }
  };

  return (
    <PageContainer className="pb-16">
      <ToastContainer toasts={toasts} onDismiss={dismiss} />
      {/* Header */}
      <PageHeader
        title="Products & Catalog"
        subtitle="Products mapped to folder structure, clip duration inventories, Yellow Basket IDs, and title aliases."
        icon={<Package className="w-5 h-5 text-violet-500" />}
        actions={
          <div className="flex flex-wrap items-center gap-2 w-full sm:w-auto">
            <ExportMenu dataset="products" />
            <Button variant="secondary" size="sm" onClick={handleRescan} disabled={isScanning} className="flex-1 sm:flex-initial">
              <RefreshCw size={14} className={isScanning ? 'animate-spin mr-1.5' : 'mr-1.5'} />
              Rescan Disk
            </Button>
            <Button variant="primary" size="sm" onClick={() => setShowNewModal(true)} className="flex-1 sm:flex-initial">
              <Plus size={14} className="mr-1.5" />
              New Product
            </Button>
          </div>
        }
      />

      <PageGuideBanner
        storageKey="products"
        title="Keep products, B-roll clips & Yellow Basket IDs linked"
        summary="Add each affiliate product's TikTok Product ID for instant Yellow Basket copy alerts, and link any Pending Review title aliases so orders attribute accurately."
      />

      {/* Catalog Health Summary */}
      {products.length > 0 && (
        <HeroSummaryBand className="space-y-3">
          <GroupHeader title="Catalog Clip Readiness" count={products.length} />
          <StackedDistributionBar segments={catalogSegments} />
        </HeroSummaryBand>
      )}

      {/* Error / Delete Guard Alert */}
      {errorBanner && (
        <div className="rounded-2xl p-3.5 bg-rose-500/10 border border-rose-500/20 text-rose-600 dark:text-rose-400 text-xs flex items-center justify-between">
          <div className="flex items-center gap-2">
            <AlertTriangle size={16} />
            <span>{errorBanner}</span>
          </div>
          <button onClick={() => setErrorBanner(null)} className="p-1 hover:opacity-80">
            <X size={14} />
          </button>
        </div>
      )}

      {/* Title Aliases Manager (Full CRUD) */}
      <SectionGroup
        title="Product Title Aliases"
        subtitle="Map raw TikTok Shop order titles to canonical catalog products."
        actions={
          <div className="flex items-center gap-2">
            <Select
              aria-label="Filter aliases"
              value={aliasFilter}
              onChange={(e) => setAliasFilter(e.target.value as any)}
              className="h-8 text-xs"
            >
              <option value="pending_review">Pending Review</option>
              <option value="linked">Linked</option>
              <option value="all">All Aliases</option>
            </Select>
            <Button
              size="sm"
              variant="secondary"
              onClick={() => {
                setEditingAlias(null);
                setARaw('');
                setAProdId(products[0]?.id ? String(products[0].id) : '');
                setAliasModalOpen(true);
              }}
            >
              <Tag className="w-3.5 h-3.5" /> Add Alias
            </Button>
          </div>
        }
      >
        <Card className="p-4 space-y-2.5">
          {aliases.length === 0 ? (
            <div className="text-xs text-neutral-400 py-3 text-center">
              No aliases in "{aliasFilter.replace(/_/g, ' ')}" filter.
            </div>
          ) : (
            <div className="space-y-2 max-h-60 overflow-y-auto">
              {aliases.map((a) => (
                <div
                  key={a.id}
                  className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 p-2.5 rounded-xl bg-[var(--well)] hairline-border text-xs"
                >
                  <div className="min-w-0 flex-1">
                    <div className="truncate font-mono text-[11px] font-medium text-[var(--text-primary)]">
                      {a.raw_alias}
                    </div>
                    <div className="text-[10px] text-neutral-500">
                      Status: {a.status} · Confidence: {(a.confidence * 100).toFixed(0)}%
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    <select
                      className="h-8 text-xs rounded-lg hairline-border bg-[var(--raised)] px-2"
                      value={a.product_id || ''}
                      onChange={(e) => e.target.value && handleLinkAlias(a.id, parseInt(e.target.value))}
                    >
                      <option value="" disabled>Link to product...</option>
                      {products.map((p) => (
                        <option key={p.id} value={p.id}>{p.name}</option>
                      ))}
                    </select>
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => {
                        setEditingAlias(a);
                        setARaw(a.raw_alias);
                        setAProdId(a.product_id ? String(a.product_id) : '');
                        setAliasModalOpen(true);
                      }}
                      title="Edit alias"
                    >
                      <Edit2 size={13} />
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => setDeleteAliasTarget(a)}
                      className="text-rose-500"
                      title="Delete alias"
                    >
                      <Trash2 size={13} />
                    </Button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </Card>
      </SectionGroup>

      {/* Products Card */}
      <SectionGroup
        title="Active Product Catalog"
        subtitle="Mapped disk folders, usable clip durations, and commission/margin rates."
      >
      <Card className="p-0 overflow-hidden">
        {/* Mobile Product Cards */}
        <div className="md:hidden divide-y divide-black/[0.06] dark:divide-white/[0.06]">
          {products.length === 0 ? (
            <EmptyState
              icon={<Package className="w-5 h-5" />}
              title="No products found"
              description="Click Rescan Disk or New Product to populate your catalog."
            />
          ) : (
            products.map((p) => (
              <div key={p.id} className="p-4 space-y-2.5">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0 flex-1">
                    {editingId === p.id ? (
                      <div className="flex items-center gap-2">
                        <Input
                          value={editName}
                          onChange={(e) => setEditName(e.target.value)}
                          className="h-8 text-xs"
                          autoFocus
                        />
                        <button onClick={() => handleRename(p.id)} className="p-1.5 text-emerald-500">
                          <Check size={14} />
                        </button>
                        <button onClick={() => setEditingId(null)} className="p-1.5 text-rose-500">
                          <X size={14} />
                        </button>
                      </div>
                    ) : (
                      <div className="flex items-center gap-1.5">
                        <span className={`inline-block w-2 h-2 rounded-full shrink-0 ${p.active ? 'bg-emerald-500' : 'bg-neutral-400'}`} />
                        <span className="text-sm font-semibold truncate">{p.name}</span>
                        <button
                          onClick={() => {
                            setEditingId(p.id);
                            setEditName(p.name);
                          }}
                          className="text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-200 p-1"
                        >
                          <Edit2 size={12} />
                        </button>
                      </div>
                    )}
                    <div className="mt-1">
                      <Badge>{p.category}</Badge>
                    </div>
                  </div>
                  <div className="flex items-center gap-1 shrink-0">
                    <button
                      onClick={() => openEditProductModal(p)}
                      className="text-neutral-400 hover:text-neutral-800 dark:hover:text-white p-1"
                      title="Edit full product details"
                    >
                      <Edit2 size={14} />
                    </button>
                    <button
                      onClick={() => requestDelete(p)}
                      className="text-neutral-400 hover:text-rose-500 p-1"
                      title={p.clip_count > 0 ? "Cannot delete: delete guard active" : "Delete product"}
                    >
                      <Trash2 size={14} />
                    </button>
                  </div>
                </div>

                <div className="grid grid-cols-4 gap-2 text-xs pt-1 tabular-nums">
                  <div>
                    <span className="text-[10px] text-neutral-400 block">Clips</span>
                    <span className="font-mono font-medium">{p.clip_count}</span>
                  </div>
                  <div>
                    <span className="text-[10px] text-neutral-400 block">Usable</span>
                    <span className="font-mono">{p.usable_duration}s</span>
                  </div>
                  <div>
                    <span className="text-[10px] text-neutral-400 block">Comm</span>
                    <span className="font-mono">{(p.commission_rate * 100).toFixed(0)}%</span>
                  </div>
                  <div>
                    <span className="text-[10px] text-neutral-400 block">Margin</span>
                    <span className="font-mono">{(p.margin_rate * 100).toFixed(0)}%</span>
                  </div>
                </div>

                <div className="pt-1">
                  <Link
                    to="/clips"
                    className="inline-flex items-center gap-1 text-xs font-medium text-sky-600 dark:text-sky-400 hover:underline"
                  >
                    + Manage Clips in Library
                  </Link>
                </div>
              </div>
            ))
          )}
        </div>

        <div className="hidden md:block p-4 overflow-x-auto">
          <Table>
            <thead>
              <tr className="border-b border-black/[0.06] dark:border-white/[0.08] text-neutral-500 text-[11px] uppercase tracking-wider font-semibold">
                <th className="py-2.5 text-left">Product Name</th>
                <th className="py-2.5 text-left">Category</th>
                <th className="py-2.5 text-left">Clips</th>
                <th className="py-2.5 text-left">Usable Dur</th>
                <th className="py-2.5 text-left">Commission</th>
                <th className="py-2.5 text-left">Margin</th>
                <th className="py-2.5 text-left">Yellow Basket ID</th>
                <th className="py-2.5 text-left">Status</th>
                <th className="py-2.5 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-black/[0.05] dark:divide-white/[0.06] text-xs">
              {products.length === 0 ? (
                <tr>
                  <td colSpan={9} className="py-8 text-center text-neutral-400 font-sans">
                    No products found. Click "Rescan Disk" or "New Product".
                  </td>
                </tr>
              ) : (
                products.map((p) => (
                  <tr key={p.id} className="hover:bg-neutral-50/80 dark:hover:bg-white/[0.02]">
                    <td className="py-3 font-medium">
                      {editingId === p.id ? (
                        <div className="flex items-center gap-2">
                          <Input
                            value={editName}
                            onChange={(e) => setEditName(e.target.value)}
                            className="h-7 text-xs w-48"
                            autoFocus
                          />
                          <button onClick={() => handleRename(p.id)} className="p-1 hover:text-emerald-500">
                            <Check size={14} />
                          </button>
                          <button onClick={() => setEditingId(null)} className="p-1 hover:text-rose-500">
                            <X size={14} />
                          </button>
                        </div>
                      ) : (
                        <div className="flex items-center gap-2">
                          <span>{p.name}</span>
                          <button
                            onClick={() => {
                              setEditingId(p.id);
                              setEditName(p.name);
                            }}
                            className="opacity-40 hover:opacity-100 p-0.5"
                            title="Rename product & folder"
                          >
                            <Edit2 size={12} />
                          </button>
                        </div>
                      )}
                    </td>
                    <td className="py-3"><Badge>{p.category}</Badge></td>
                    <td className="py-3">
                      <span className="flex items-center gap-1 font-mono tabular-nums">
                        <Film size={12} className="text-neutral-400" />
                        {p.clip_count}
                      </span>
                    </td>
                    <td className="py-3 font-mono tabular-nums text-neutral-500">{p.usable_duration}s</td>
                    <td className="py-3 font-mono tabular-nums">{(p.commission_rate * 100).toFixed(0)}%</td>
                    <td className="py-3 font-mono tabular-nums">{(p.margin_rate * 100).toFixed(0)}%</td>
                    <td className="py-3 font-mono text-[11px]">
                      {editingBasketId === p.id ? (
                        <div className="flex items-center gap-1">
                          <Input
                            value={editBasketVal}
                            onChange={(e) => setEditBasketVal(e.target.value)}
                            placeholder="TikTok Product ID"
                            className="h-7 text-[11px] w-36 font-mono"
                            autoFocus
                          />
                          <button onClick={() => handleSaveBasketId(p.id)} className="p-1 text-emerald-500">
                            <Check size={13} />
                          </button>
                          <button onClick={() => setEditingBasketId(null)} className="p-1 text-rose-500">
                            <X size={13} />
                          </button>
                        </div>
                      ) : (
                        <button
                          type="button"
                          onClick={() => {
                            setEditingBasketId(p.id);
                            setEditBasketVal(p.tiktok_product_id || '');
                          }}
                          className="text-left hover:underline text-neutral-600 dark:text-neutral-300 cursor-pointer"
                          title="Click to edit TikTok Shop Product ID for Yellow Basket Assist"
                        >
                          {p.tiktok_product_id || <span className="text-neutral-400 italic">+ Set ID</span>}
                        </button>
                      )}
                    </td>
                    <td className="py-3">
                      <span className={`inline-block w-2 h-2 rounded-full ${p.active ? 'bg-emerald-500' : 'bg-neutral-400'}`} />
                    </td>
                    <td className="py-3 text-right space-x-2 whitespace-nowrap">
                      <Link
                        to="/clips"
                        className="text-[11px] font-medium text-sky-600 dark:text-sky-400 hover:underline"
                      >
                        + Add Clips
                      </Link>
                      <button
                        onClick={() => openEditProductModal(p)}
                        className="text-neutral-400 hover:text-neutral-800 dark:hover:text-white p-1"
                        title="Edit product settings & Yellow Basket ID"
                      >
                        <Edit2 size={13} />
                      </button>
                      <button
                        onClick={() => requestDelete(p)}
                        className="text-neutral-400 hover:text-rose-500 p-1"
                        title={p.clip_count > 0 ? "Cannot delete: delete guard active" : "Delete product"}
                      >
                        <Trash2 size={13} />
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </Table>
        </div>
      </Card>
      </SectionGroup>

      {/* New Product Modal */}
      {showNewModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/45 backdrop-blur-md">
          <div className="w-full max-w-md rounded-card border border-black/[0.08] dark:border-white/[0.08] bg-white dark:bg-[#131317] shadow-2xl p-5 space-y-4">
            <div className="flex items-center justify-between border-b border-black/[0.06] dark:border-white/[0.08] pb-3">
              <h2 className="text-sm font-semibold">Create New Product Folder</h2>
              <button onClick={() => setShowNewModal(false)} className="p-1 rounded-full hover:bg-neutral-100 dark:hover:bg-white/[0.08]">
                <X size={16} />
              </button>
            </div>
            <form onSubmit={handleCreateProduct} className="space-y-3">
              <div className="space-y-1">
                <label className="text-xs font-medium text-neutral-600 dark:text-neutral-300">Product Name</label>
                <Input
                  required
                  placeholder="e.g. Wireless Noise Cancelling Earbuds"
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div className="space-y-1">
                  <label className="text-xs font-medium text-neutral-600 dark:text-neutral-300">Category</label>
                  <select
                    className="w-full h-9 px-3 text-xs rounded-xl border border-black/[0.08] dark:border-white/[0.1] bg-neutral-100/80 dark:bg-[#19191F] focus:outline-none"
                    value={newCategory}
                    onChange={(e) => setNewCategory(e.target.value)}
                  >
                    <option value="Electronics">Electronics</option>
                    <option value="Beauty">Beauty</option>
                    <option value="Home">Home</option>
                    <option value="Fashion">Fashion</option>
                  </select>
                </div>
                <div className="space-y-1">
                  <label className="text-xs font-medium text-neutral-600 dark:text-neutral-300">Commission Rate</label>
                  <Input
                    type="number"
                    step="0.01"
                    value={newCommission}
                    onChange={(e) => setNewCommission(e.target.value)}
                  />
                </div>
              </div>
              <div className="space-y-1">
                <label className="text-xs font-medium text-neutral-600 dark:text-neutral-300">
                  TikTok Shop Product ID (Optional — for Yellow Basket Assist)
                </label>
                <Input
                  placeholder="e.g. 172948271928371"
                  value={newTiktokProductId}
                  onChange={(e) => setNewTiktokProductId(e.target.value)}
                  className="font-mono text-xs"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <Button type="button" variant="secondary" size="sm" onClick={() => setShowNewModal(false)}>
                  Cancel
                </Button>
                <Button type="submit" variant="primary" size="sm">
                  Create Folder & Product
                </Button>
              </div>
            </form>
          </div>
        </div>
      )}
      {/* Full Edit Product Modal */}
      <Modal
        open={Boolean(editProduct)}
        onClose={() => !savingProduct && setEditProduct(null)}
        title={editProduct ? `Edit Product · ${editProduct.name}` : 'Edit Product'}
      >
        <form onSubmit={handleSaveEditProduct} className="space-y-3 text-xs">
          <div className="space-y-1">
            <label className="block font-medium text-neutral-600 dark:text-neutral-300">Product Name</label>
            <Input required value={epName} onChange={(e) => setEpName(e.target.value)} />
          </div>
          <div className="grid grid-cols-3 gap-2.5">
            <Select label="Category" value={epCategory} onChange={(e) => setEpCategory(e.target.value)}>
              <option value="Electronics">Electronics</option>
              <option value="Beauty">Beauty</option>
              <option value="Home">Home</option>
              <option value="Fashion">Fashion</option>
              <option value="Tech">Tech</option>
              <option value="Studio">Studio</option>
              <option value="Other">Other</option>
            </Select>
            <div className="space-y-1">
              <label className="block font-medium text-neutral-600 dark:text-neutral-300">Commission Rate</label>
              <Input type="number" step="0.01" value={epCommRate} onChange={(e) => setEpCommRate(e.target.value)} />
            </div>
            <div className="space-y-1">
              <label className="block font-medium text-neutral-600 dark:text-neutral-300">Margin Rate</label>
              <Input type="number" step="0.01" value={epMarginRate} onChange={(e) => setEpMarginRate(e.target.value)} />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-2.5">
            <div className="space-y-1">
              <label className="block font-medium text-neutral-600 dark:text-neutral-300">Yellow Basket Product ID</label>
              <Input
                value={epTtId}
                onChange={(e) => setEpTtId(e.target.value)}
                placeholder="1729..."
                className="font-mono"
              />
            </div>
            <div className="space-y-1">
              <label className="block font-medium text-neutral-600 dark:text-neutral-300">Target Demographic</label>
              <Input value={epDemo} onChange={(e) => setEpDemo(e.target.value)} placeholder="Optional" />
            </div>
          </div>
          <div className="space-y-1">
            <label className="block font-medium text-neutral-600 dark:text-neutral-300">TikTok Shop Product URL</label>
            <Input
              value={epTtUrl}
              onChange={(e) => setEpTtUrl(e.target.value)}
              placeholder="https://shop.tiktok.com/..."
            />
          </div>
          <label className="flex items-center gap-2 pt-1 cursor-pointer select-none">
            <input
              type="checkbox"
              checked={epActive}
              onChange={(e) => setEpActive(e.target.checked)}
              className="rounded border-neutral-300 text-sky-500"
            />
            <span className="text-neutral-600 dark:text-neutral-300">Active for Daily Planner rotation</span>
          </label>
          <div className="flex justify-end gap-2 pt-2 hairline-t">
            <Button type="button" variant="secondary" size="sm" onClick={() => setEditProduct(null)} disabled={savingProduct}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" size="sm" disabled={savingProduct}>
              {savingProduct ? 'Saving...' : 'Save Changes'}
            </Button>
          </div>
        </form>
      </Modal>

      {/* Alias Create / Edit Modal */}
      <Modal
        open={aliasModalOpen}
        onClose={() => !savingAlias && setAliasModalOpen(false)}
        title={editingAlias ? 'Edit Title Alias' : 'Create Product Alias'}
      >
        <form onSubmit={handleSaveAlias} className="space-y-3 text-xs">
          <div className="space-y-1">
            <label className="block font-medium text-neutral-600 dark:text-neutral-300">Raw TikTok Order Title</label>
            <Input
              required
              value={aRaw}
              onChange={(e) => setARaw(e.target.value)}
              placeholder="Exact product title from XLSX/screenshot"
            />
          </div>
          <Select label="Map to Product" value={aProdId} onChange={(e) => setAProdId(e.target.value)}>
            <option value="">-- Pending Review (Unmapped) --</option>
            {products.map((p) => (
              <option key={p.id} value={p.id}>{p.name}</option>
            ))}
          </Select>
          <div className="flex justify-end gap-2 pt-2 hairline-t">
            <Button type="button" variant="secondary" size="sm" onClick={() => setAliasModalOpen(false)} disabled={savingAlias}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" size="sm" disabled={savingAlias}>
              {savingAlias ? 'Saving...' : 'Save Alias'}
            </Button>
          </div>
        </form>
      </Modal>

      <ConfirmDialog
        open={Boolean(deleteProdTarget)}
        onClose={() => !deletingProd && setDeleteProdTarget(null)}
        onConfirm={confirmDeleteProduct}
        title="Delete Product?"
        description={
          deleteProdTarget
            ? `Are you sure you want to delete "${deleteProdTarget.name}" from your catalog?`
            : undefined
        }
        confirmLabel="Delete Product"
        variant="danger"
        loading={deletingProd}
      />

      <ConfirmDialog
        open={Boolean(deleteAliasTarget)}
        onClose={() => !deletingAlias && setDeleteAliasTarget(null)}
        onConfirm={confirmDeleteAlias}
        title="Delete Title Alias?"
        description={
          deleteAliasTarget
            ? `Remove alias "${deleteAliasTarget.raw_alias}"?`
            : undefined
        }
        confirmLabel="Delete Alias"
        variant="danger"
        loading={deletingAlias}
      />
    </PageContainer>
  );
};
