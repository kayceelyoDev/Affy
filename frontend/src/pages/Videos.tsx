import React, { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Video,
  Play,
  Copy,
  Check,
  RefreshCw,
  Search,
  X,
  Film,
  Send,
  AlertCircle,
  CheckCircle2,
  Clock,
  RotateCcw,
  Trash2,
  ChevronDown,
  Sparkles,
  Music,
  Sliders,
  Calendar,
  Fingerprint,
  ShoppingBag,
  Zap,
  Edit3,
} from 'lucide-react';
import { useAccount } from '../context/AccountContext';
import { useWorkspace } from '../context/WorkspaceContext';
import {
  Button,
  Card,
  Input,
  Badge,
  Table,
  PageHeader,
  PageContainer,
  SectionGroup,
  PageGuideBanner,
  StatCard,
  Tabs,
  EmptyState,
  ConfirmDialog,
  Modal,
  Textarea,
  Select,
} from '../components/ui';
import { ExportMenu } from '../components/ui/ExportMenu';
import { api } from '../api/client';

interface PostItem {
  id: number;
  product_id?: number;
  product_name?: string;
  tiktok_product_id?: string | null;
  render_id?: number;
  publish_provider?: string;
  buffer_post_id?: string;
  zernio_post_id?: string;
  tiktok_video_id?: string;
  publish_status_detail?: string;
  external_link?: string;
  caption?: string;
  caption_fingerprint?: string;
  hook_style?: string;
  style_id?: string;
  music_track?: string | null;
  media_url?: string;
  mode: string;
  scheduled_for?: string;
  posted_at?: string;
  status: string;
  error_message?: string;
  created_at: string;
}

interface RenderJobItem {
  id: number;
  product_id: number;
  plan_slot_id?: number;
  style_id: string;
  music_track?: string | null;
  title: string;
  subtitle: string;
  status: string;
  progress_pct: number;
  duration?: number;
  output_path?: string;
  error_message?: string;
  created_at: string;
}

interface StyleOption {
  id: string;
  name: string;
  is_custom?: boolean;
}

interface MusicOption {
  id: string;
  filename: string;
  name?: string;
  title?: string;
  bpm?: number | null;
  size_kb?: number;
}

interface RemixModalState {
  isOpen: boolean;
  jobId?: number;
  postId?: number;
  productId?: number;
  productName: string;
  videoUrl: string;
  styleId: string;
  musicTrack: string;
  title: string;
  subtitle: string;
  caption?: string;
  duration?: number;
  status?: string;
}

const formatStyleName = (styleId?: string) => {
  if (!styleId) return 'Punchy Zoom';
  const clean = styleId.replace('template:', '');
  const map: Record<string, string> = {
    classic_hook: 'Classic Hook',
    style_1_classic_hook: 'Classic Hook',
    clean_showcase: 'Clean Showcase',
    promo_pop: 'Promo Pop',
    punchy_zoom: 'Punchy Zoom',
    smooth_flow: 'Smooth Flow',
    flash_sale: 'Flash Sale Urgency',
    minimalist_aesthetic: 'Minimalist Aesthetic',
    tech_review: 'Tech Review Crisp',
    cinematic_dark: 'Cinematic Dark Luxe',
    dynamic_split: 'Dynamic Split Fast',
    random: 'Random / Diverse',
    default: 'Default Style',
  };
  return map[clean.toLowerCase()] || clean.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
};

export const VideosPage: React.FC = () => {
  const navigate = useNavigate();
  const { activeAccount } = useAccount();
  const { timezone } = useWorkspace();
  const isZernio = activeAccount?.publisher_provider === 'zernio';
  const [activeTab, setActiveTab] = useState<'posts' | 'renders'>('posts');
  const [posts, setPosts] = useState<PostItem[]>([]);
  const [renderJobs, setRenderJobs] = useState<RenderJobItem[]>([]);
  const [stylesList, setStylesList] = useState<StyleOption[]>([]);
  const [musicList, setMusicList] = useState<MusicOption[]>([]);
  const [defaultStyleName, setDefaultStyleName] = useState<string>('Punchy Zoom');
  const [selectedBatchStyle, setSelectedBatchStyle] = useState('default');
  const [confirmDeletePostId, setConfirmDeletePostId] = useState<number | null>(null);
  const [confirmClearAll, setConfirmClearAll] = useState(false);
  const [confirmDeleteJobId, setConfirmDeleteJobId] = useState<number | null>(null);
  const [deletingBusy, setDeletingBusy] = useState(false);
  const [editPostModal, setEditPostModal] = useState<{
    id: number;
    productName: string;
    caption: string;
    hook_style: string;
    scheduled_for: string;
    status: string;
    external_link: string;
  } | null>(null);
  const [savingPostEdit, setSavingPostEdit] = useState(false);
  
  const [totalCount, setTotalCount] = useState(0);
  const [totalPublished, setTotalPublished] = useState(0);
  const [totalScheduled, setTotalScheduled] = useState(0);
  const [isLoading, setIsLoading] = useState(true);
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [copiedId, setCopiedId] = useState<number | null>(null);
  const [regeneratingId, setRegeneratingId] = useState<number | null>(null);
  const [editing, setEditing] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [actionAlert, setActionAlert] = useState<{ type: 'success' | 'error' | 'info'; text: string } | null>(null);

  // Video Preview & Interactive Remix Modal
  const [remixModal, setRemixModal] = useState<RemixModalState | null>(null);
  const [isRemixing, setIsRemixing] = useState(false);

  // Flexible In-App Schedule / Post Now Modal
  const [scheduleModal, setScheduleModal] = useState<{
    open: boolean;
    postId?: number;
    renderId?: number;
    productName: string;
    caption: string;
    scheduledFor: string;
  } | null>(null);
  const [scheduleBusy, setScheduleBusy] = useState(false);
  const [copiedBasketId, setCopiedBasketId] = useState<number | null>(null);

  // Batch Auto-Spread Modal
  const [batchModalOpen, setBatchModalOpen] = useState(false);
  const [batchStartAt, setBatchStartAt] = useState(() => {
    const d = new Date(Date.now() + 60 * 60 * 1000);
    return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  });
  const [batchIntervalMin, setBatchIntervalMin] = useState(120);

  const fetchPosts = async () => {
    setIsLoading(true);
    try {
      const params = new URLSearchParams();
      if (statusFilter !== 'all') params.append('status', statusFilter);
      const data = await api.get<any>(`/api/posts?${params.toString()}`);
      if (data) {
        setPosts(data.posts || []);
        setTotalCount(data.total_count || 0);
        setTotalPublished(data.total_published || 0);
        setTotalScheduled(data.total_scheduled || 0);
      }
    } catch (e: any) {
      setActionAlert({ type: 'error', text: `Failed to load posts: ${e?.message || 'Unknown error'}` });
    } finally {
      setIsLoading(false);
    }
  };

  const fetchRenderJobs = async () => {
    try {
      const jobs = await api.get<RenderJobItem[]>('/api/renders');
      setRenderJobs(jobs || []);
    } catch (e: any) {
      setActionAlert({ type: 'error', text: `Failed to load render jobs: ${e?.message || 'Unknown error'}` });
    }
  };

  const fetchMetadata = async () => {
    try {
      const [stylesData, musicData, settingsData] = await Promise.all([
        api.get<any[]>('/api/styles'),
        api.get<any[]>('/api/styles/music-tracks'),
        api.get<any[]>('/api/settings'),
      ]);

      if (stylesData) setStylesList(stylesData);
      if (musicData) setMusicList(musicData);

      // Determine default style
      const defSetting = settingsData?.find((s: any) => s.key === 'DEFAULT_RENDER_STYLE')?.value;
      if (defSetting) {
        const cleanDef = defSetting.replace('template:', '');
        const matchedStyle = stylesData?.find((s: any) => s.id === cleanDef);
        if (matchedStyle) {
          setDefaultStyleName(matchedStyle.name);
        } else {
          setDefaultStyleName(formatStyleName(cleanDef));
        }
      }
    } catch (e: any) {
      setActionAlert({ type: 'error', text: `Failed to load studio metadata: ${e?.message || 'Unknown error'}` });
    }
  };

  useEffect(() => {
    fetchPosts();
    fetchRenderJobs();
    fetchMetadata();
  }, [statusFilter]);

  const copyCaption = (id: number, text?: string) => {
    if (!text) return;
    navigator.clipboard.writeText(text);
    setCopiedId(id);
    setTimeout(() => setCopiedId(null), 2000);
  };

  const handleRegenerate = async (id: number) => {
    setRegeneratingId(id);
    try {
      await api.post(`/api/posts/${id}/regenerate-caption`);
      await fetchPosts();
    } catch (e: any) {
      setActionAlert({ type: 'error', text: `Failed to regenerate caption: ${e?.message || 'Unknown error'}` });
    } finally {
      setRegeneratingId(null);
    }
  };

  const handleTriggerAutoEdit = async () => {
    setEditing(true);
    setActionAlert({ type: 'info', text: 'Queueing FFmpeg auto-edit for open plan slots...' });
    try {
      const payload: any = {};
      if (selectedBatchStyle !== 'default') {
        payload.style_id = selectedBatchStyle;
      }
      const res = await api.post('/api/renders/auto-edit', payload);
      setActionAlert({
        type: 'success',
        text: res.message || 'Render jobs queued successfully. FFmpeg worker is rendering videos.',
      });
      await fetchRenderJobs();
      await fetchPosts();
    } catch (e: any) {
      setActionAlert({ type: 'error', text: 'Auto-edit failed: ' + e.message });
    } finally {
      setEditing(false);
    }
  };

  const handlePublishAll = async () => {
    setPublishing(true);
    const label = isZernio ? 'Zernio' : 'Buffer queue';
    setActionAlert({ type: 'info', text: `Publishing rendered videos via ${label}...` });
    try {
      const res = await api.post('/api/posts/publish-all', { mode: isZernio ? 'now' : 'queue' });
      setActionAlert({
        type: 'success',
        text: res.message || `Rendered videos scheduled/published via ${label}.`,
      });
      await fetchPosts();
    } catch (e: any) {
      setActionAlert({ type: 'error', text: `${label} publishing failed: ` + e.message });
    } finally {
      setPublishing(false);
    }
  };

  const openScheduleModalForItem = (opts: { postId?: number; renderId?: number; productName?: string; caption?: string }) => {
    const d = new Date(Date.now() + 30 * 60 * 1000);
    const localIso = new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
    setScheduleModal({
      open: true,
      postId: opts.postId,
      renderId: opts.renderId,
      productName: opts.productName || 'Rendered Video',
      caption: opts.caption || '',
      scheduledFor: localIso,
    });
  };

  const handleSubmitScheduleModal = async (publishNow: boolean) => {
    if (!scheduleModal) return;
    setScheduleBusy(true);
    setActionAlert(null);
    try {
      await api.post('/api/posts/schedule-app', {
        post_id: scheduleModal.postId || null,
        render_id: scheduleModal.renderId || null,
        scheduled_for: publishNow ? null : scheduleModal.scheduledFor,
        publish_now: publishNow,
        caption: scheduleModal.caption.trim() || null,
      });
      setScheduleModal(null);
      setActionAlert({
        type: 'success',
        text: publishNow
          ? 'Video published to TikTok via Zernio! Check Telegram for Yellow Basket Assist.'
          : 'Video queued in Autopilot In-App Schedule for automatic Zernio posting.',
      });
      await fetchPosts();
      await fetchRenderJobs();
    } catch (e: any) {
      setActionAlert({ type: 'error', text: `Schedule/Post failed: ${e?.message || 'Unknown error'}` });
    } finally {
      setScheduleBusy(false);
    }
  };

  const handlePublishPostNow = async (postId: number) => {
    setActionAlert({ type: 'info', text: `Publishing Post #${postId} via Zernio...` });
    try {
      await api.post(`/api/posts/${postId}/publish-now`, {});
      setActionAlert({ type: 'success', text: `Post #${postId} published live to TikTok via Zernio!` });
      await fetchPosts();
    } catch (e: any) {
      setActionAlert({ type: 'error', text: `Post Now failed: ${e?.message || 'Unknown error'}` });
    }
  };

  const handleBatchAutoSpread = async (e: React.FormEvent) => {
    e.preventDefault();
    const pendingPostIds = posts.filter((p) => p.status === 'ready_to_post' || p.status === 'draft').map((p) => p.id);
    const unpostedRenderIds = renderJobs
      .filter((r) => r.status === 'completed' && !posts.some((p) => p.render_id === r.id && p.status === 'published'))
      .map((r) => r.id);
    if (pendingPostIds.length === 0 && unpostedRenderIds.length === 0) {
      setActionAlert({ type: 'error', text: 'No draft/ready posts or completed renders found to schedule.' });
      return;
    }
    setScheduleBusy(true);
    try {
      const res = await api.post<{ scheduled_count: number }>('/api/posts/schedule-batch', {
        post_ids: pendingPostIds,
        render_ids: pendingPostIds.length > 0 ? [] : unpostedRenderIds,
        start_at: batchStartAt,
        interval_minutes: batchIntervalMin,
      });
      setBatchModalOpen(false);
      setActionAlert({
        type: 'success',
        text: `Auto-spread ${res.scheduled_count} video(s) into Autopilot In-App Schedule (every ${batchIntervalMin} min).`,
      });
      await fetchPosts();
    } catch (e: any) {
      setActionAlert({ type: 'error', text: `Batch schedule failed: ${e?.message || 'Unknown error'}` });
    } finally {
      setScheduleBusy(false);
    }
  };

  const copyYellowBasketId = (id: number, productIdStr?: string | null) => {
    if (!productIdStr) return;
    navigator.clipboard.writeText(productIdStr);
    setCopiedBasketId(id);
    setTimeout(() => setCopiedBasketId(null), 2000);
  };

  const handleRetryJob = async (jobId: number) => {
    try {
      await api.post(`/api/renders/${jobId}/retry`);
      setActionAlert({ type: 'success', text: `Job #${jobId} requeued for rendering.` });
      await fetchRenderJobs();
    } catch (e: any) {
      setActionAlert({ type: 'error', text: 'Retry failed: ' + e.message });
    }
  };

  const confirmAndDeletePost = async () => {
    if (!confirmDeletePostId) return;
    setDeletingBusy(true);
    try {
      await api.delete(`/api/posts/${confirmDeletePostId}`);
      setActionAlert({ type: 'success', text: `Post #${confirmDeletePostId} deleted.` });
      setConfirmDeletePostId(null);
      await fetchPosts();
    } catch (e: any) {
      setActionAlert({ type: 'error', text: 'Delete failed: ' + e.message });
    } finally {
      setDeletingBusy(false);
    }
  };

  const confirmAndClearAllPosts = async () => {
    setDeletingBusy(true);
    try {
      await api.post('/api/posts/clear');
      setActionAlert({ type: 'success', text: 'All posts cleared successfully.' });
      setConfirmClearAll(false);
      await fetchPosts();
    } catch (e: any) {
      setActionAlert({ type: 'error', text: 'Clear failed: ' + e.message });
    } finally {
      setDeletingBusy(false);
    }
  };

  const confirmAndDeleteRenderJob = async () => {
    if (!confirmDeleteJobId) return;
    setDeletingBusy(true);
    try {
      await api.delete(`/api/renders/${confirmDeleteJobId}`);
      setActionAlert({ type: 'success', text: `Render job #${confirmDeleteJobId} deleted.` });
      setConfirmDeleteJobId(null);
      await fetchRenderJobs();
    } catch (e: any) {
      setActionAlert({ type: 'error', text: 'Delete render job failed: ' + e.message });
    } finally {
      setDeletingBusy(false);
    }
  };

  const openEditPostModal = (post: PostItem) => {
    let localSched = '';
    if (post.scheduled_for) {
      const normalized = post.scheduled_for.endsWith('Z') ? post.scheduled_for : `${post.scheduled_for}Z`;
      const dt = new Date(normalized);
      if (!Number.isNaN(dt.getTime())) {
        localSched = new Date(dt.getTime() - dt.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
      }
    }
    setEditPostModal({
      id: post.id,
      productName: post.product_name || `Post #${post.id}`,
      caption: post.caption || '',
      hook_style: post.hook_style || '',
      scheduled_for: localSched,
      status: post.status || 'ready_to_post',
      external_link: post.external_link || '',
    });
  };

  const handleSavePostEdit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editPostModal) return;
    setSavingPostEdit(true);
    try {
      await api.patch(`/api/posts/${editPostModal.id}`, {
        caption: editPostModal.caption,
        hook_style: editPostModal.hook_style || null,
        scheduled_for: editPostModal.scheduled_for ? new Date(editPostModal.scheduled_for).toISOString() : null,
        status: editPostModal.status,
        external_link: editPostModal.external_link.trim() || null,
      });
      setActionAlert({ type: 'success', text: `Updated Post #${editPostModal.id}.` });
      setEditPostModal(null);
      await fetchPosts();
    } catch (e: any) {
      setActionAlert({ type: 'error', text: 'Failed to update post: ' + (e?.message || 'Unknown error') });
    } finally {
      setSavingPostEdit(false);
    }
  };

  // Open the interactive video remix modal
  const openRemixModal = (item: {
    jobId?: number;
    postId?: number;
    productId?: number;
    productName?: string;
    videoUrl?: string;
    styleId?: string;
    musicTrack?: string | null;
    title?: string;
    subtitle?: string;
    caption?: string;
    duration?: number;
    status?: string;
  }) => {
    const activeStyle = item.styleId || 'punchy_zoom';
    const rawTrack = (item.musicTrack || '').trim();
    const matchedMusic = rawTrack
      ? musicList.find(
          (m) => m.filename === rawTrack || m.title === rawTrack || m.name === rawTrack
        )
      : undefined;
    const initialMusic = matchedMusic?.filename || '';

    const rawUrl = (item.videoUrl || '').trim();
    const isRemoteUrl = rawUrl.startsWith('http://') || rawUrl.startsWith('https://');
    const playableVideoUrl = item.jobId
      ? `/api/renders/${item.jobId}/video?v=${Date.now()}`
      : isRemoteUrl || rawUrl.startsWith('/api/')
      ? rawUrl
      : '';

    setRemixModal({
      isOpen: true,
      jobId: item.jobId,
      postId: item.postId,
      productId: item.productId,
      productName: item.productName || item.title || 'Product Video',
      videoUrl: playableVideoUrl,
      styleId: activeStyle,
      musicTrack: initialMusic,
      title: item.title || item.productName || 'VIRAL AFFILIATE FIND',
      subtitle: item.subtitle || 'LIMITED TIME CREATOR DEAL',
      caption: item.caption,
      duration: item.duration,
      status: item.status,
    });
  };

  // Execute live video remix / regeneration
  const handleExecuteRemix = async () => {
    if (!remixModal) return;
    setIsRemixing(true);
    setActionAlert(null);
    try {
      const res = await api.post('/api/renders/remix', {
        job_id: remixModal.jobId,
        post_id: remixModal.postId,
        product_id: remixModal.productId,
        style_id: remixModal.styleId,
        music_track: remixModal.musicTrack || null,
        title: remixModal.title,
        subtitle: remixModal.subtitle,
      });

      if (res && res.ok) {
        const resTrack = (res.music_track || '').trim();
        const matchedTrack = resTrack
          ? musicList.find(
              (m) => m.filename === resTrack || m.title === resTrack || m.name === resTrack
            )
          : undefined;
        setRemixModal((prev) =>
          prev
            ? {
                ...prev,
                jobId: res.job_id,
                postId: res.post_id || prev.postId,
                videoUrl: `${res.preview_url}&t=${Date.now()}`,
                duration: res.duration,
                title: res.title,
                subtitle: res.subtitle,
                styleId: res.style_id,
                musicTrack: matchedTrack?.filename || resTrack || '',
              }
            : null
        );
        setActionAlert({
          type: 'success',
          text: `Video remixed in ${res.duration}s with ${formatStyleName(res.style_id)}! Player updated.`,
        });
        await fetchPosts();
        await fetchRenderJobs();
      }
    } catch (err: any) {
      setActionAlert({
        type: 'error',
        text: 'Remix failed: ' + (err.message || 'Check video clips and music availability'),
      });
    } finally {
      setIsRemixing(false);
    }
  };

  const filteredPosts = posts.filter((p) => {
    const q = search.toLowerCase();
    return (
      (p.product_name && p.product_name.toLowerCase().includes(q)) ||
      (p.caption && p.caption.toLowerCase().includes(q)) ||
      (p.caption_fingerprint && p.caption_fingerprint.toLowerCase().includes(q)) ||
      (p.hook_style && p.hook_style.toLowerCase().includes(q))
    );
  });

  return (
    <PageContainer>
      {/* Top Header & Workflow Execution Controls */}
      <PageHeader
        title="Video Catalog & Execution"
        subtitle={
          isZernio
            ? 'FFmpeg beat-synced renders, flexible in-app TikTok scheduling, and Zernio instant publishing.'
            : 'FFmpeg beat-synced auto-editing queue and scheduled Buffer distribution.'
        }
        icon={<Video className="w-5 h-5 text-sky-500" />}
        actions={
          <div className="flex flex-col sm:flex-row sm:flex-wrap items-stretch sm:items-center gap-2 w-full lg:w-auto">
            <div className="flex flex-wrap items-center gap-2">
              <Button
                variant="secondary"
                size="sm"
                onClick={() => navigate('/planner')}
                className="gap-1.5 flex-1 sm:flex-initial"
                title="Inspect or adjust Today's slot allocations"
              >
                <Calendar className="w-3.5 h-3.5 text-neutral-400" />
                Today's Plan
              </Button>

              <Button
                variant="secondary"
                size="sm"
                onClick={() => {
                  fetchPosts();
                  fetchRenderJobs();
                }}
                className="gap-1.5 flex-1 sm:flex-initial"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${isLoading ? 'animate-spin' : ''}`} />
                Refresh
              </Button>

              <ExportMenu dataset="posts" size="sm" />

              {posts.length > 0 && (
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => setConfirmClearAll(true)}
                  className="gap-1.5 text-red-500 hover:bg-red-500/10"
                  title="Delete all posts in the queue"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                  Clear All
                </Button>
              )}
            </div>

            {/* Style Selector + Run Auto-Edit (Mobile Safe) */}
            <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-1.5 bg-neutral-100/90 dark:bg-[#19191F] border border-black/[0.06] dark:border-white/[0.08] p-1 rounded-xl w-full sm:w-auto">
              <div className="relative flex items-center flex-1 sm:flex-initial">
                <select
                  value={selectedBatchStyle}
                  onChange={(e) => setSelectedBatchStyle(e.target.value)}
                  className="w-full sm:w-auto text-xs bg-transparent border-0 pl-2.5 pr-7 py-1.5 text-neutral-800 dark:text-neutral-200 cursor-pointer focus:outline-none appearance-none font-medium sm:max-w-[200px] truncate"
                  title="Select editing style for Auto-Edit"
                >
                  <option value="default" className="bg-white dark:bg-[#16161B] text-neutral-900 dark:text-neutral-100">
                    Default ({defaultStyleName})
                  </option>
                  <option value="random" className="bg-white dark:bg-[#16161B] text-neutral-900 dark:text-neutral-100">
                    Random / Diverse (All Styles)
                  </option>

                  {stylesList.map((s) => (
                    <option key={s.id} value={s.id} className="bg-white dark:bg-[#16161B] text-neutral-900 dark:text-neutral-100">
                      {s.name}
                    </option>
                  ))}
                </select>
                <ChevronDown className="w-3.5 h-3.5 absolute right-2 pointer-events-none text-neutral-400" />
              </div>
              <Button
                variant="primary"
                size="sm"
                disabled={editing}
                onClick={handleTriggerAutoEdit}
                className="gap-1.5 whitespace-nowrap shadow-sm w-full sm:w-auto justify-center"
              >
                <Film className={`w-3.5 h-3.5 ${editing ? 'animate-spin' : ''}`} />
                Run Auto-Edit
              </Button>
            </div>

            {isZernio && (
              <Button
                variant="secondary"
                size="sm"
                onClick={() => setBatchModalOpen(true)}
                className="gap-1.5 justify-center"
              >
                <Clock className="w-3.5 h-3.5 text-sky-500" />
                Auto-Spread Schedule
              </Button>
            )}

            <Button
              variant="primary"
              size="sm"
              disabled={publishing}
              onClick={handlePublishAll}
              className="gap-1.5 bg-emerald-600 hover:bg-emerald-700 dark:bg-emerald-500 dark:hover:bg-emerald-600 text-white dark:text-white justify-center"
            >
              <Send className={`w-3.5 h-3.5 ${publishing ? 'animate-spin' : ''}`} />
              {isZernio ? 'Publish All via Zernio' : 'Publish All to Buffer'}
            </Button>
          </div>
        }
      />

      <PageGuideBanner
        storageKey="videos"
        title="Review rendered videos & publish to TikTok"
        summary="Rendered videos from Today's Plan appear here. Preview or remix any video, copy its caption + Yellow Basket Product ID, or schedule/publish directly."
        steps={[
          'Review FFmpeg Renders in the Renders tab',
          'Remix style, hook title, or music if needed',
          `Publish via ${isZernio ? 'Zernio Direct' : 'Buffer Queue'} or set an exact time`,
        ]}
      />

      {/* Action Notification Alert */}
      {actionAlert && (
        <div
          className={`rounded-card p-3.5 text-xs flex items-center justify-between border ${
            actionAlert.type === 'success'
              ? 'bg-emerald-500/10 border-emerald-500/25 text-emerald-700 dark:text-emerald-400'
              : actionAlert.type === 'error'
              ? 'bg-red-500/10 border-red-500/25 text-red-700 dark:text-red-400'
              : 'bg-sky-500/10 border-sky-500/25 text-sky-700 dark:text-sky-400'
          }`}
        >
          <div className="flex items-center gap-2">
            {actionAlert.type === 'success' ? (
              <CheckCircle2 className="w-4 h-4 shrink-0" />
            ) : actionAlert.type === 'error' ? (
              <AlertCircle className="w-4 h-4 shrink-0" />
            ) : (
              <RefreshCw className="w-4 h-4 shrink-0 animate-spin" />
            )}
            <span>{actionAlert.text}</span>
          </div>
          <button onClick={() => setActionAlert(null)} className="text-xs font-medium underline ml-2">
            Dismiss
          </button>
        </div>
      )}

      {/* KPI Summary Cards */}
      <SectionGroup
        title="Render & Publishing Overview"
        subtitle={
          isZernio
            ? 'In-app scheduled posts, live TikTok posts, and caption fingerprint attribution.'
            : 'Scheduled Buffer queue, published TikTok posts, and caption fingerprint attribution.'
        }
      >
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 sm:gap-4">
        <StatCard
          label="Total Assets"
          value={totalCount || renderJobs.length}
          tone="sky"
          icon={<Video className="w-4 h-4" />}
          delta="posts & renders"
          deltaTone="neutral"
        />
        <StatCard
          label="Scheduled"
          value={totalScheduled}
          tone="amber"
          icon={<Clock className="w-4 h-4" />}
          delta={isZernio ? 'In-App / Zernio' : 'Buffer queue'}
          deltaTone="warning"
        />
        <StatCard
          label="Published Live"
          value={totalPublished}
          tone="emerald"
          icon={<CheckCircle2 className="w-4 h-4" />}
          delta="TikTok active"
          deltaTone="positive"
        />
        <StatCard
          label="Attribution"
          value="Fingerprinted"
          tone="violet"
          icon={<Fingerprint className="w-4 h-4" />}
          delta="Caption ID active"
          deltaTone="neutral"
        />
      </div>
      </SectionGroup>

      {/* Tabs Switcher: Buffer Posts vs FFmpeg Jobs */}
      <SectionGroup title="Distribution Queue & FFmpeg Renders">
      <Tabs
        items={[
          { id: 'posts', label: isZernio ? 'TikTok & Zernio Posts' : 'Buffer Posts & Queue', badge: posts.length },
          { id: 'renders', label: 'FFmpeg Render Jobs', badge: renderJobs.length },
        ]}
        value={activeTab}
        onChange={(id) => setActiveTab(id as 'posts' | 'renders')}
      />

      {/* Content View: Posts Table */}
      {activeTab === 'posts' && (
        <Card className="overflow-hidden">
          <div className="p-4 border-b border-black/[0.06] dark:border-white/[0.08] flex flex-col sm:flex-row gap-3 items-stretch sm:items-center justify-between">
            <div className="relative w-full sm:w-80">
              <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-neutral-400" />
              <input
                type="text"
                placeholder="Search product, caption, fingerprint..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                className="w-full text-xs pl-9 pr-4 py-2 bg-neutral-100/80 dark:bg-[#19191F] border border-black/[0.06] dark:border-white/[0.08] rounded-xl focus:outline-none focus:ring-2 focus:ring-sky-500/25"
              />
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              {['all', 'ready_to_post', 'scheduled_app', 'scheduled', 'published', 'failed'].map((st) => (
                <button
                  key={st}
                  onClick={() => setStatusFilter(st)}
                  className={`text-[11px] font-medium px-3 py-1.5 rounded-full capitalize transition-colors ${
                    statusFilter === st
                      ? 'bg-neutral-900 text-white dark:bg-white dark:text-neutral-900 font-semibold shadow-sm'
                      : 'text-neutral-500 hover:text-neutral-900 dark:hover:text-neutral-200 hover:bg-neutral-100 dark:hover:bg-white/5'
                  }`}
                >
                  {st.replace(/_/g, ' ')}
                </button>
              ))}
            </div>
          </div>

          {/* Mobile Card List */}
          <div className="md:hidden divide-y divide-black/[0.06] dark:divide-white/[0.06]">
            {isLoading ? (
              <div className="p-8 text-center text-xs text-neutral-500">Loading video publications...</div>
            ) : filteredPosts.length === 0 ? (
              <EmptyState
                icon={<Video className="w-5 h-5" />}
                title="No video publications"
                description="Run Auto-Edit to render videos from today's plan."
              />
            ) : (
              filteredPosts.map((post) => (
                <div
                  key={post.id}
                  onClick={() =>
                    openRemixModal({
                      postId: post.id,
                      jobId: post.render_id,
                      productId: post.product_id,
                      productName: post.product_name,
                      videoUrl: post.media_url,
                      styleId: post.style_id,
                      musicTrack: post.music_track,
                      title: post.product_name,
                      subtitle: post.hook_style,
                      caption: post.caption,
                      status: post.status,
                    })
                  }
                  className="p-4 space-y-2.5 active:bg-neutral-50 dark:active:bg-white/[0.03] cursor-pointer"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="text-sm font-semibold text-neutral-900 dark:text-neutral-100 truncate">
                        {post.product_name || `Product #${post.product_id}`}
                      </div>
                      <div className="text-[11px] text-neutral-500 mt-0.5">
                        {post.hook_style || 'Direct Pitch'} · {formatStyleName(post.style_id)}
                      </div>
                    </div>
                    <Badge
                      variant={post.status === 'scheduled' ? 'warning' : post.status === 'published' ? 'success' : 'neutral'}
                      className="capitalize shrink-0"
                    >
                      {post.status.replace(/_/g, ' ')}
                    </Badge>
                  </div>
                  <p className="text-xs text-neutral-600 dark:text-neutral-400 line-clamp-2 leading-relaxed">
                    {post.caption || '—'}
                  </p>
                  <div className="flex flex-wrap items-center justify-between gap-2 pt-1" onClick={(e) => e.stopPropagation()}>
                    <span className="font-mono text-[10px] bg-neutral-100 dark:bg-white/[0.06] px-2 py-0.5 rounded-full text-neutral-600 dark:text-neutral-400">
                      {post.caption_fingerprint || 'NO-FP'}
                    </span>
                    <div className="flex flex-wrap items-center gap-1">
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() =>
                          openRemixModal({
                            postId: post.id,
                            jobId: post.render_id,
                            productId: post.product_id,
                            productName: post.product_name,
                            videoUrl: post.media_url,
                            styleId: post.style_id,
                            musicTrack: post.music_track,
                            title: post.product_name,
                            subtitle: post.hook_style,
                            caption: post.caption,
                            status: post.status,
                          })
                        }
                        className="h-7 px-2.5 text-xs gap-1"
                      >
                        <Play className="w-3 h-3" /> Preview
                      </Button>
                      {post.status !== 'published' && (
                        <>
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() =>
                              openScheduleModalForItem({
                                postId: post.id,
                                renderId: post.render_id,
                                productName: post.product_name,
                                caption: post.caption,
                              })
                            }
                            className="h-7 w-7 p-0 text-sky-500"
                            title="Schedule post"
                          >
                            <Clock className="w-3.5 h-3.5" />
                          </Button>
                          {isZernio && (
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => handlePublishPostNow(post.id)}
                              className="h-7 w-7 p-0 text-emerald-500"
                              title="Post now via Zernio"
                            >
                              <Zap className="w-3.5 h-3.5" />
                            </Button>
                          )}
                        </>
                      )}
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => openEditPostModal(post)}
                        className="h-7 w-7 p-0 text-neutral-500"
                        title="Edit post details"
                      >
                        <Edit3 className="w-3.5 h-3.5" />
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => copyCaption(post.id, post.caption)}
                        className="h-7 w-7 p-0"
                        title="Copy caption"
                      >
                        {copiedId === post.id ? <Check className="w-3.5 h-3.5 text-emerald-500" /> : <Copy className="w-3.5 h-3.5" />}
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={regeneratingId === post.id}
                        onClick={() => handleRegenerate(post.id)}
                        className="h-7 w-7 p-0"
                        title="Regenerate caption"
                      >
                        <RefreshCw className={`w-3.5 h-3.5 ${regeneratingId === post.id ? 'animate-spin' : ''}`} />
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => setConfirmDeletePostId(post.id)}
                        className="h-7 w-7 p-0 text-red-500 hover:bg-red-500/10"
                        title="Delete post"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </Button>
                    </div>
                  </div>
                </div>
              ))
            )}
          </div>

          <div className="hidden md:block overflow-x-auto">
            <Table>
              <thead>
                <tr className="border-b border-neutral-200 dark:border-neutral-800 text-neutral-500 text-[11px] uppercase tracking-wider">
                  <th className="p-3 text-left w-10">Play</th>
                  <th className="p-3 text-left">Product</th>
                  <th className="p-3 text-left">Taglish Caption & Fingerprint</th>
                  <th className="p-3 text-left">Hook & Style</th>
                  <th className="p-3 text-left">Status</th>
                  <th className="p-3 text-left">Provider / Post ID</th>
                  <th className="p-3 text-left">Schedule Time</th>
                  <th className="p-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100 dark:divide-neutral-900">
                {isLoading ? (
                  <tr>
                    <td colSpan={8} className="p-8 text-center text-xs text-neutral-500">
                      Loading video publications...
                    </td>
                  </tr>
                ) : filteredPosts.length === 0 ? (
                  <tr>
                    <td colSpan={8} className="p-8 text-center text-xs text-neutral-500">
                      No video publications found. Click "Run Auto-Edit" to render videos from today's plan.
                    </td>
                  </tr>
                ) : (
                  filteredPosts.map((post) => (
                    <tr
                      key={post.id}
                      className="hover:bg-neutral-50/50 dark:hover:bg-neutral-900/50 transition-colors cursor-pointer"
                      onClick={() =>
                        openRemixModal({
                          postId: post.id,
                          jobId: post.render_id,
                          productId: post.product_id,
                          productName: post.product_name,
                          videoUrl: post.media_url,
                          styleId: post.style_id,
                          musicTrack: post.music_track,
                          title: post.product_name,
                          subtitle: post.hook_style,
                          caption: post.caption,
                          status: post.status,
                        })
                      }
                    >
                      <td className="p-3" onClick={(e) => e.stopPropagation()}>
                        <button
                          onClick={() =>
                            openRemixModal({
                              postId: post.id,
                              jobId: post.render_id,
                              productId: post.product_id,
                              productName: post.product_name,
                              videoUrl: post.media_url,
                              styleId: post.style_id,
                              musicTrack: post.music_track,
                              title: post.product_name,
                              subtitle: post.hook_style,
                              caption: post.caption,
                              status: post.status,
                            })
                          }
                          className="w-7 h-7 rounded-full bg-neutral-100 dark:bg-neutral-800 flex items-center justify-center hover:bg-neutral-200 dark:hover:bg-neutral-700 transition-colors"
                          title="Preview & Remix video"
                        >
                          <Play className="w-3.5 h-3.5 text-neutral-700 dark:text-neutral-300 ml-0.5" />
                        </button>
                      </td>
                      <td className="p-3 font-medium text-xs text-neutral-900 dark:text-neutral-100 whitespace-nowrap">
                        <div>{post.product_name || `Product #${post.product_id}`}</div>
                        {post.tiktok_product_id && (
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              copyYellowBasketId(post.id, post.tiktok_product_id);
                            }}
                            className="mt-1 inline-flex items-center gap-1 text-[10px] font-mono px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-600 dark:text-amber-300 hover:bg-amber-500/25 cursor-pointer"
                            title="Copy TikTok Product ID for Yellow Basket"
                          >
                            <ShoppingBag className="w-2.5 h-2.5" />
                            {copiedBasketId === post.id ? 'Copied Basket ID!' : `Basket: ${post.tiktok_product_id}`}
                          </button>
                        )}
                      </td>
                      <td className="p-3 text-xs max-w-sm">
                        <div className="flex items-center gap-1.5 mb-1">
                          <span className="font-mono text-[10px] bg-neutral-100 dark:bg-neutral-800 px-1.5 py-0.5 rounded text-neutral-600 dark:text-neutral-400">
                            {post.caption_fingerprint || 'NO-FP'}
                          </span>
                          <button
                            onClick={(e) => {
                              e.stopPropagation();
                              copyCaption(post.id, post.caption);
                            }}
                            className="text-neutral-400 hover:text-neutral-600 dark:hover:text-neutral-200"
                            title="Copy full caption with fingerprint"
                          >
                            {copiedId === post.id ? (
                              <Check className="w-3 h-3 text-emerald-500" />
                            ) : (
                              <Copy className="w-3 h-3" />
                            )}
                          </button>
                        </div>
                        <p className="line-clamp-2 text-neutral-600 dark:text-neutral-400 text-[11px] leading-relaxed">
                          {post.caption || '—'}
                        </p>
                      </td>
                      <td className="p-3 whitespace-nowrap">
                        <div className="text-xs font-medium text-neutral-800 dark:text-neutral-200">
                          {post.hook_style || 'Direct Pitch'}
                        </div>
                        <div className="text-[10px] text-neutral-400 font-mono mt-0.5">
                          {formatStyleName(post.style_id)}
                        </div>
                      </td>
                      <td className="p-3 whitespace-nowrap">
                        <Badge
                          variant={
                            post.status === 'failed'
                              ? 'destructive'
                              : post.status === 'scheduled' || post.status === 'scheduled_app'
                              ? 'warning'
                              : 'neutral'
                          }
                          className={`capitalize text-[10px] ${
                            post.status === 'published' ? 'text-emerald-500 border-emerald-500/30 bg-emerald-500/10' : ''
                          }`}
                        >
                          {post.status === 'scheduled_app' ? 'In-App Scheduled' : post.status.replace(/_/g, ' ')}
                        </Badge>
                      </td>
                      <td className="p-3 text-xs font-mono text-neutral-500">
                        <div className="flex items-center gap-1.5">
                          <span className="text-[10px] uppercase px-1.5 py-0.5 rounded bg-neutral-100 dark:bg-white/[0.06]">
                            {post.zernio_post_id
                              ? 'zernio'
                              : post.buffer_post_id
                              ? 'buffer'
                              : post.status === 'ready_to_post' || post.status === 'scheduled_app' || post.status === 'failed'
                              ? isZernio
                                ? 'zernio'
                                : 'buffer'
                              : post.publish_provider || (isZernio ? 'zernio' : 'buffer')}
                          </span>
                          {post.zernio_post_id ? (
                            <span className="text-[11px]">{post.zernio_post_id.slice(0, 12)}...</span>
                          ) : post.buffer_post_id ? (
                            <span className="text-[11px]">{post.buffer_post_id.slice(0, 12)}...</span>
                          ) : (
                            <span className="text-neutral-400 italic">Pending</span>
                          )}
                        </div>
                      </td>
                      <td className="p-3 text-[11px] text-neutral-500 whitespace-nowrap">
                        {post.scheduled_for ? (
                          <div className="flex items-center gap-1">
                            <Clock className="w-3 h-3 text-neutral-400" />
                            {new Date(post.scheduled_for.endsWith('Z') ? post.scheduled_for : `${post.scheduled_for}Z`).toLocaleString([], {
                              month: 'short',
                              day: 'numeric',
                              hour: '2-digit',
                              minute: '2-digit',
                            })}
                          </div>
                        ) : (
                          (() => {
                            const effProv = post.zernio_post_id
                              ? 'zernio'
                              : post.buffer_post_id
                              ? 'buffer'
                              : post.status === 'ready_to_post' || post.status === 'scheduled_app' || post.status === 'failed'
                              ? isZernio
                                ? 'zernio'
                                : 'buffer'
                              : post.publish_provider || (isZernio ? 'zernio' : 'buffer');
                            if (effProv === 'zernio') {
                              return post.status === 'published' ? 'Posted via Zernio' : 'Ready (Zernio / In-App)';
                            }
                            return post.status === 'published' ? 'Posted via Buffer' : 'Buffer Queue';
                          })()
                        )}
                      </td>
                      <td className="p-3 text-right whitespace-nowrap" onClick={(e) => e.stopPropagation()}>
                        <div className="flex items-center justify-end gap-1.5">
                          {post.status !== 'published' && (
                            <>
                              <Button
                                size="sm"
                                variant="ghost"
                                onClick={() =>
                                  openScheduleModalForItem({
                                    postId: post.id,
                                    renderId: post.render_id,
                                    productName: post.product_name,
                                    caption: post.caption,
                                  })
                                }
                                className="h-7 px-2 text-xs text-sky-500 hover:bg-sky-500/10"
                                title="Schedule date/time in Autopilot"
                              >
                                <Clock className="w-3.5 h-3.5" />
                              </Button>
                              {isZernio && (
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  onClick={() => handlePublishPostNow(post.id)}
                                  className="h-7 px-2 text-xs text-emerald-500 hover:bg-emerald-500/10"
                                  title="Post Now to TikTok via Zernio"
                                >
                                  <Zap className="w-3.5 h-3.5" />
                                </Button>
                              )}
                            </>
                          )}
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() => openEditPostModal(post)}
                            className="h-7 px-2 text-xs text-neutral-400 hover:text-neutral-700 dark:hover:text-white"
                            title="Edit Post Details"
                          >
                            <Edit3 className="w-3.5 h-3.5" />
                          </Button>
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() =>
                              openRemixModal({
                                postId: post.id,
                                jobId: post.render_id,
                                productId: post.product_id,
                                productName: post.product_name,
                                videoUrl: post.media_url,
                                styleId: post.style_id,
                                musicTrack: post.music_track,
                                title: post.product_name,
                                subtitle: post.hook_style,
                                caption: post.caption,
                                status: post.status,
                              })
                            }
                            className="h-7 px-2 text-xs text-neutral-400 hover:text-neutral-700 dark:hover:text-white"
                            title="Remix & Re-render"
                          >
                            <Sliders className="w-3.5 h-3.5" />
                          </Button>
                          <Button
                            size="sm"
                            variant="ghost"
                            disabled={regeneratingId === post.id}
                            onClick={() => handleRegenerate(post.id)}
                            className="h-7 px-2 text-xs text-neutral-400 hover:text-neutral-600 dark:hover:text-neutral-200"
                            title="Regenerate Taglish Caption & Hook"
                          >
                            <RefreshCw
                              className={`w-3.5 h-3.5 ${regeneratingId === post.id ? 'animate-spin' : ''}`}
                            />
                          </Button>
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() => setConfirmDeletePostId(post.id)}
                            className="h-7 px-2 text-xs text-neutral-400 hover:text-red-500"
                            title="Delete Post"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </Button>
                        </div>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </Table>
          </div>
        </Card>
      )}

      {/* Content View: FFmpeg Render Jobs */}
      {activeTab === 'renders' && (
        <Card className="overflow-hidden">
          <div className="p-4 border-b border-black/[0.06] dark:border-white/[0.08] flex items-center justify-between">
            <span className="text-xs font-semibold text-neutral-600 dark:text-neutral-300">
              Active & Completed Render Jobs ({renderJobs.length})
            </span>
            <Button size="sm" variant="secondary" onClick={fetchRenderJobs} className="gap-1.5 text-xs">
              <RefreshCw className="w-3 h-3" /> Refresh Queue
            </Button>
          </div>

          {/* Mobile Render Jobs Cards */}
          <div className="md:hidden divide-y divide-black/[0.06] dark:divide-white/[0.06]">
            {renderJobs.length === 0 ? (
              <EmptyState
                icon={<Film className="w-5 h-5" />}
                title="No render jobs in queue"
                description="Click Run Auto-Edit to render video slots."
              />
            ) : (
              renderJobs.map((job) => (
                <div
                  key={job.id}
                  onClick={() => {
                    if (job.status === 'completed') {
                      openRemixModal({
                        jobId: job.id,
                        productId: job.product_id,
                        title: job.title,
                        subtitle: job.subtitle,
                        styleId: job.style_id,
                        musicTrack: job.music_track,
                        duration: job.duration,
                      });
                    }
                  }}
                  className="p-4 space-y-2 cursor-pointer"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="text-sm font-semibold text-neutral-900 dark:text-neutral-100 truncate">
                        {job.title}
                      </div>
                      <div className="text-xs text-neutral-500 truncate">{job.subtitle}</div>
                    </div>
                    <Badge
                      variant={
                        job.status === 'failed'
                          ? 'destructive'
                          : job.status === 'completed'
                          ? 'success'
                          : job.status === 'rendering'
                          ? 'warning'
                          : 'neutral'
                      }
                      className="capitalize shrink-0"
                    >
                      {job.status} {job.status === 'rendering' ? `(${job.progress_pct}%)` : ''}
                    </Badge>
                  </div>
                  <div className="flex items-center justify-between text-[11px] text-neutral-500">
                    <span className="font-mono">#{job.id} · {formatStyleName(job.style_id)}</span>
                    <span>{job.duration ? `${job.duration}s` : '—'}</span>
                  </div>
                  {job.status === 'rendering' && (
                    <div className="w-full h-1.5 rounded-full bg-neutral-200 dark:bg-white/10 overflow-hidden">
                      <div
                        className="h-full bg-amber-500 transition-all duration-300"
                        style={{ width: `${Math.min(100, Math.max(5, job.progress_pct || 0))}%` }}
                      />
                    </div>
                  )}
                  {job.error_message && (
                    <p className="text-[11px] text-red-500 truncate">{job.error_message}</p>
                  )}
                  <div className="flex items-center justify-end gap-2 pt-1" onClick={(e) => e.stopPropagation()}>
                    {job.status === 'completed' && (
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() =>
                          openRemixModal({
                            jobId: job.id,
                            productId: job.product_id,
                            title: job.title,
                            subtitle: job.subtitle,
                            styleId: job.style_id,
                            duration: job.duration,
                          })
                        }
                        className="h-7 px-2.5 text-xs gap-1"
                      >
                        <Sliders className="w-3 h-3" /> Remix
                      </Button>
                    )}
                    {job.status === 'failed' && (
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => handleRetryJob(job.id)}
                        className="h-7 px-2.5 text-xs gap-1"
                      >
                        <RotateCcw className="w-3 h-3" /> Retry
                      </Button>
                    )}
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => setConfirmDeleteJobId(job.id)}
                      className="h-7 w-7 p-0 text-red-500 hover:bg-red-500/10"
                      title="Delete render job"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </Button>
                  </div>
                </div>
              ))
            )}
          </div>

          <div className="hidden md:block overflow-x-auto">
            <Table>
              <thead>
                <tr className="border-b border-neutral-200 dark:border-neutral-800 text-neutral-500 text-[11px] uppercase tracking-wider">
                  <th className="p-3 text-left w-10">Play</th>
                  <th className="p-3 text-left">Job ID</th>
                  <th className="p-3 text-left">Product</th>
                  <th className="p-3 text-left">Title Hook / Subtitle</th>
                  <th className="p-3 text-left">Style / Template</th>
                  <th className="p-3 text-left">Status</th>
                  <th className="p-3 text-left">Duration</th>
                  <th className="p-3 text-left">Created</th>
                  <th className="p-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100 dark:divide-neutral-900">
                {renderJobs.length === 0 ? (
                  <tr>
                    <td colSpan={9} className="p-8 text-center text-xs text-neutral-500">
                      No render jobs in queue. Click "Run Auto-Edit" to render video slots.
                    </td>
                  </tr>
                ) : (
                  renderJobs.map((job) => (
                    <tr
                      key={job.id}
                      className="hover:bg-neutral-50/50 dark:hover:bg-neutral-900/50 transition-colors cursor-pointer"
                      onClick={() => {
                        if (job.status === 'completed') {
                          openRemixModal({
                            jobId: job.id,
                            productId: job.product_id,
                            title: job.title,
                            subtitle: job.subtitle,
                            styleId: job.style_id,
                            musicTrack: job.music_track,
                            duration: job.duration,
                          });
                        }
                      }}
                    >
                      <td className="p-3" onClick={(e) => e.stopPropagation()}>
                        {job.status === 'completed' ? (
                          <button
                            onClick={() =>
                              openRemixModal({
                                jobId: job.id,
                                productId: job.product_id,
                                title: job.title,
                                subtitle: job.subtitle,
                                styleId: job.style_id,
                                musicTrack: job.music_track,
                                duration: job.duration,
                              })
                            }
                            className="w-7 h-7 rounded-full bg-neutral-100 dark:bg-neutral-800 flex items-center justify-center hover:bg-neutral-200 dark:hover:bg-neutral-700 transition-colors"
                          >
                            <Play className="w-3.5 h-3.5 text-neutral-700 dark:text-neutral-300 ml-0.5" />
                          </button>
                        ) : (
                          <Clock className="w-4 h-4 text-neutral-400" />
                        )}
                      </td>
                      <td className="p-3 font-mono text-xs text-neutral-500">#{job.id}</td>
                      <td className="p-3 text-xs font-medium text-neutral-800 dark:text-neutral-200">
                        Product #{job.product_id}
                      </td>
                      <td className="p-3 text-xs max-w-xs">
                        <div className="font-semibold text-neutral-900 dark:text-neutral-100 truncate">
                          {job.title}
                        </div>
                        <div className="text-[11px] text-neutral-500 truncate">{job.subtitle}</div>
                      </td>
                      <td className="p-3 text-xs font-mono text-neutral-500">
                        {formatStyleName(job.style_id)}
                      </td>
                      <td className="p-3">
                        <Badge
                          variant={job.status === 'failed' ? 'destructive' : 'neutral'}
                          className={`capitalize text-[10px] ${
                            job.status === 'completed'
                              ? 'text-emerald-500 border-emerald-500/30 bg-emerald-500/10'
                              : job.status === 'rendering'
                              ? 'text-amber-500 border-amber-500/30 bg-amber-500/10'
                              : ''
                          }`}
                        >
                          {job.status} {job.status === 'rendering' ? `(${job.progress_pct}%)` : ''}
                        </Badge>
                        {job.status === 'rendering' && (
                          <div className="mt-1.5 w-24 h-1 rounded-full bg-neutral-200 dark:bg-white/10 overflow-hidden">
                            <div
                              className="h-full bg-amber-500 transition-all duration-300"
                              style={{ width: `${Math.min(100, Math.max(5, job.progress_pct || 0))}%` }}
                            />
                          </div>
                        )}
                        {job.error_message && (
                          <p
                            className="text-[10px] text-red-500 truncate max-w-[200px]"
                            title={job.error_message}
                          >
                            {job.error_message}
                          </p>
                        )}
                      </td>
                      <td className="p-3 text-[11px] text-neutral-500">
                        {job.duration ? `${job.duration}s` : '—'}
                      </td>
                      <td className="p-3 text-[11px] text-neutral-500">
                        {new Date(job.created_at).toLocaleTimeString([], {
                          hour: '2-digit',
                          minute: '2-digit',
                        })}
                      </td>
                      <td className="p-3 text-right" onClick={(e) => e.stopPropagation()}>
                        <div className="flex items-center justify-end gap-1.5">
                          {job.status === 'completed' && (
                            <>
                              <Button
                                size="sm"
                                variant="ghost"
                                onClick={() =>
                                  openScheduleModalForItem({
                                    renderId: job.id,
                                    productName: job.title,
                                  })
                                }
                                className="text-xs h-7 px-2 gap-1 text-emerald-500 hover:bg-emerald-500/10"
                                title="Schedule or Post to TikTok"
                              >
                                <Send className="w-3 h-3" /> Schedule
                              </Button>
                              <Button
                                size="sm"
                                variant="ghost"
                                onClick={() =>
                                  openRemixModal({
                                    jobId: job.id,
                                    productId: job.product_id,
                                    title: job.title,
                                    subtitle: job.subtitle,
                                    styleId: job.style_id,
                                    duration: job.duration,
                                  })
                                }
                                className="text-xs h-7 px-2 gap-1"
                                title="Remix & Re-render"
                              >
                                <Sliders className="w-3 h-3" /> Remix
                              </Button>
                            </>
                          )}
                          {job.status === 'failed' && (
                            <Button
                              size="sm"
                              variant="secondary"
                              onClick={() => handleRetryJob(job.id)}
                              className="text-xs h-7 px-2 gap-1"
                            >
                              <RotateCcw className="w-3 h-3" /> Retry
                            </Button>
                          )}
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() => setConfirmDeleteJobId(job.id)}
                            className="h-7 px-2 text-xs text-neutral-400 hover:text-red-500"
                            title="Delete render job"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </Button>
                        </div>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </Table>
          </div>
        </Card>
      )}
      </SectionGroup>

      {/* Post-Generation Preview & Interactive Remix Modal */}
      {remixModal && remixModal.isOpen && (
        <div className="fixed inset-0 z-50 bg-black/45 backdrop-blur-md flex items-center justify-center p-2 sm:p-4 overflow-y-auto">
          <div className="relative w-full max-w-4xl bg-white dark:bg-[#131317] border border-black/[0.08] dark:border-white/[0.08] rounded-card shadow-2xl p-4 sm:p-6 text-neutral-900 dark:text-neutral-100 max-h-[94vh] flex flex-col md:flex-row gap-4 sm:gap-6 overflow-y-auto md:overflow-hidden my-auto">
            {/* Close Button */}
            <button
              onClick={() => setRemixModal(null)}
              className="absolute top-3 right-3 sm:top-4 sm:right-4 z-10 w-8 h-8 rounded-full bg-neutral-100 dark:bg-white/[0.08] hover:bg-neutral-200 dark:hover:bg-white/[0.15] flex items-center justify-center transition-colors"
            >
              <X className="w-4 h-4 text-neutral-500 dark:text-neutral-300" />
            </button>

            {/* Left Column: Video Player */}
            <div className="w-full md:w-[42%] flex flex-col items-center justify-center bg-neutral-950 rounded-xl p-2.5 border border-black/[0.08] dark:border-white/[0.08] shrink-0">
              <div className="relative aspect-[9/16] w-full max-h-[280px] sm:max-h-[520px] rounded-lg overflow-hidden bg-black flex items-center justify-center shadow-inner">
                {isRemixing ? (
                  <div className="flex flex-col items-center gap-3 p-6 text-center">
                    <RefreshCw className="w-8 h-8 animate-spin text-amber-400" />
                    <span className="text-xs font-medium text-neutral-300">
                      Re-rendering video with custom style & beat cuts...
                    </span>
                    <span className="text-[10px] text-neutral-500">FFmpeg 1080x1920</span>
                  </div>
                ) : remixModal.videoUrl ? (
                  <video
                    key={remixModal.videoUrl}
                    src={remixModal.videoUrl}
                    controls
                    autoPlay
                    loop
                    className="w-full h-full object-contain"
                  />
                ) : (
                  <div className="text-xs text-neutral-500">No video output file available</div>
                )}
              </div>

              {/* Video stats bar */}
              <div className="w-full mt-2.5 flex items-center justify-between text-[11px] text-neutral-400 px-1">
                <span>1080x1920 (30fps)</span>
                <span>{remixModal.duration ? `${remixModal.duration}s` : 'Active'}</span>
                <span className="font-mono text-[10px] bg-white/10 px-2 py-0.5 rounded-full text-neutral-200">
                  {formatStyleName(remixModal.styleId)}
                </span>
              </div>
            </div>

            {/* Right Column: Interactive Studio & Remix Controls */}
            <div className="w-full md:w-[58%] flex flex-col justify-between space-y-4 overflow-y-auto pr-1">
              <div className="space-y-4">
                <div>
                  <span className="text-[10px] uppercase tracking-wider text-sky-600 dark:text-sky-400 font-semibold flex items-center gap-1 mb-1">
                    <Sparkles className="w-3 h-3" /> Post-Generation Video Studio
                  </span>
                  <h2 className="text-lg font-semibold tracking-tight truncate">{remixModal.productName}</h2>
                  <p className="text-xs text-neutral-500 dark:text-neutral-400 mt-0.5">
                    Remix this video's style, template, music, or text overlays, then re-render instantly.
                  </p>
                </div>

                {/* Style Selection */}
                <div className="space-y-1.5">
                  <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300 flex items-center gap-1.5">
                    <Film className="w-3.5 h-3.5 text-neutral-400" />
                    Editing Style
                  </label>
                  <select
                    value={remixModal.styleId}
                    onChange={(e) => {
                      const newStyle = e.target.value;
                      setRemixModal((prev) =>
                        prev
                          ? {
                              ...prev,
                              styleId: newStyle,
                            }
                          : null
                      );
                    }}
                    className="w-full text-xs bg-neutral-100/80 dark:bg-[#19191F] border border-black/[0.08] dark:border-white/[0.1] rounded-xl p-2.5 text-neutral-900 dark:text-neutral-100 focus:outline-none focus:ring-2 focus:ring-sky-500/30"
                  >
                    {stylesList.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.name}
                      </option>
                    ))}
                  </select>
                </div>

                {/* Music Track Selection */}
                <div className="space-y-1.5">
                  <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300 flex items-center gap-1.5">
                    <Music className="w-3.5 h-3.5 text-neutral-400" />
                    Background Music
                  </label>
                  <select
                    value={remixModal.musicTrack}
                    onChange={(e) =>
                      setRemixModal((prev) => (prev ? { ...prev, musicTrack: e.target.value } : null))
                    }
                    className="w-full text-xs bg-neutral-100/80 dark:bg-[#19191F] border border-black/[0.08] dark:border-white/[0.1] rounded-xl p-2.5 text-neutral-900 dark:text-neutral-100 focus:outline-none focus:ring-2 focus:ring-sky-500/30"
                  >
                    <option value="">Random (Style Auto-Pick + Beat Sync)</option>
                    {musicList.map((m) => (
                      <option key={m.id} value={m.filename}>
                        {m.name || m.title} ({m.bpm ? `${Math.round(m.bpm)} BPM` : `${m.size_kb} KB`})
                      </option>
                    ))}
                  </select>
                </div>

                {/* Title & Subtitle Overlays */}
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div className="space-y-1.5">
                    <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300">Title Hook (Line 1)</label>
                    <Input
                      value={remixModal.title}
                      onChange={(e) =>
                        setRemixModal((prev) => (prev ? { ...prev, title: e.target.value } : null))
                      }
                      placeholder="e.g. INPLAY BK680"
                    />
                  </div>
                  <div className="space-y-1.5">
                    <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300">Subtitle / Callout (Line 2)</label>
                    <Input
                      value={remixModal.subtitle}
                      onChange={(e) =>
                        setRemixModal((prev) => (prev ? { ...prev, subtitle: e.target.value } : null))
                      }
                      placeholder="e.g. MUST-HAVE CREATOR DEAL"
                    />
                  </div>
                </div>

                {/* Taglish Caption display if available */}
                {remixModal.caption && (
                  <div className="p-3 bg-neutral-50 dark:bg-[#18181D] rounded-xl border border-black/[0.06] dark:border-white/[0.08] text-xs">
                    <span className="text-[10px] uppercase tracking-wider text-neutral-500 font-semibold block mb-1">
                      Current {isZernio ? 'Zernio / TikTok' : 'Buffer'} Taglish Caption
                    </span>
                    <p className="line-clamp-2 text-neutral-600 dark:text-neutral-300">{remixModal.caption}</p>
                  </div>
                )}
              </div>

              {/* Action Buttons */}
              <div className="pt-3 border-t border-black/[0.06] dark:border-white/[0.08] flex flex-wrap sm:flex-nowrap items-center justify-end gap-2 shrink-0">
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => setRemixModal(null)}
                  disabled={isRemixing}
                  className="text-xs flex-1 sm:flex-initial justify-center"
                >
                  Close
                </Button>
                <Button
                  variant="primary"
                  size="sm"
                  disabled={isRemixing}
                  onClick={handleExecuteRemix}
                  className="gap-1.5 text-xs shadow-sm flex-1 sm:flex-initial justify-center"
                >
                  <RefreshCw className={`w-3.5 h-3.5 ${isRemixing ? 'animate-spin' : ''}`} />
                  {isRemixing ? 'Regenerating...' : 'Regenerate / Remix Video'}
                </Button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Flexible Schedule / Post Now Modal */}
      {scheduleModal?.open && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/65 backdrop-blur-sm"
          onClick={() => !scheduleBusy && setScheduleModal(null)}
        >
          <div
            className="w-full max-w-md rounded-2xl hairline-border bg-white dark:bg-[#131317] shadow-2xl p-5 space-y-4"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-black/[0.06] dark:border-white/[0.08] pb-3">
              <div>
                <h3 className="text-sm font-semibold text-neutral-900 dark:text-white">
                  Schedule or Post to TikTok (Zernio)
                </h3>
                <p className="text-xs text-neutral-500 mt-0.5 truncate">{scheduleModal.productName}</p>
              </div>
              <button
                type="button"
                onClick={() => setScheduleModal(null)}
                className="p-1 rounded-lg hover:bg-neutral-100 dark:hover:bg-white/10 text-neutral-400"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="space-y-3 text-xs">
              <div>
                <label className="block font-medium text-neutral-700 dark:text-neutral-300 mb-1">
                  Date &amp; Time (Asia/Manila)
                </label>
                <input
                  type="datetime-local"
                  value={scheduleModal.scheduledFor}
                  onChange={(e) =>
                    setScheduleModal((prev) => (prev ? { ...prev, scheduledFor: e.target.value } : null))
                  }
                  className="w-full h-9 px-3 rounded-xl hairline-border bg-neutral-50 dark:bg-[#19191F] font-mono text-neutral-900 dark:text-white"
                />
              </div>

              <div>
                <label className="block font-medium text-neutral-700 dark:text-neutral-300 mb-1">
                  TikTok Caption (Optional override)
                </label>
                <textarea
                  rows={3}
                  value={scheduleModal.caption}
                  onChange={(e) =>
                    setScheduleModal((prev) => (prev ? { ...prev, caption: e.target.value } : null))
                  }
                  placeholder="Leave blank to auto-generate Taglish caption..."
                  className="w-full p-2.5 rounded-xl hairline-border bg-neutral-50 dark:bg-[#19191F] text-neutral-900 dark:text-white"
                />
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-end gap-2 pt-2">
              <Button type="button" variant="secondary" size="sm" onClick={() => setScheduleModal(null)} disabled={scheduleBusy}>
                Cancel
              </Button>
              <Button
                type="button"
                variant="secondary"
                size="sm"
                disabled={scheduleBusy}
                onClick={() => handleSubmitScheduleModal(false)}
              >
                <Clock className="w-3.5 h-3.5 mr-1" />
                Queue in App Schedule
              </Button>
              <Button
                type="button"
                variant="primary"
                size="sm"
                disabled={scheduleBusy}
                onClick={() => handleSubmitScheduleModal(true)}
                className="bg-emerald-600 hover:bg-emerald-700 text-white"
              >
                <Zap className="w-3.5 h-3.5 mr-1" />
                Post Now
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* Batch Auto-Spread Schedule Modal */}
      {batchModalOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/65 backdrop-blur-sm"
          onClick={() => !scheduleBusy && setBatchModalOpen(false)}
        >
          <form
            onSubmit={handleBatchAutoSpread}
            className="w-full max-w-md rounded-2xl hairline-border bg-white dark:bg-[#131317] shadow-2xl p-5 space-y-4"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-black/[0.06] dark:border-white/[0.08] pb-3">
              <h3 className="text-sm font-semibold text-neutral-900 dark:text-white">
                Auto-Spread Videos Across Custom Times
              </h3>
              <button
                type="button"
                onClick={() => setBatchModalOpen(false)}
                className="p-1 rounded-lg hover:bg-neutral-100 dark:hover:bg-white/10 text-neutral-400"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="space-y-3 text-xs">
              <div>
                <label className="block font-medium text-neutral-700 dark:text-neutral-300 mb-1">
                  First Video Date &amp; Time ({timezone})
                </label>
                <input
                  type="datetime-local"
                  value={batchStartAt}
                  onChange={(e) => setBatchStartAt(e.target.value)}
                  className="w-full h-9 px-3 rounded-xl hairline-border bg-neutral-50 dark:bg-[#19191F] font-mono text-neutral-900 dark:text-white"
                />
              </div>
              <div>
                <label className="block font-medium text-neutral-700 dark:text-neutral-300 mb-1">
                  Interval Between Videos (minutes)
                </label>
                <Input
                  type="number"
                  min={10}
                  max={1440}
                  value={batchIntervalMin}
                  onChange={(e) => setBatchIntervalMin(Number(e.target.value) || 120)}
                />
              </div>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <Button type="button" variant="secondary" size="sm" onClick={() => setBatchModalOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" variant="primary" size="sm" disabled={scheduleBusy}>
                {scheduleBusy ? 'Scheduling...' : 'Spread & Queue All'}
              </Button>
            </div>
          </form>
        </div>
      )}
      {/* Edit Post Modal */}
      <Modal
        open={Boolean(editPostModal)}
        onClose={() => !savingPostEdit && setEditPostModal(null)}
        title={editPostModal ? `Edit Post #${editPostModal.id} · ${editPostModal.productName}` : 'Edit Post'}
      >
        {editPostModal && (
          <form onSubmit={handleSavePostEdit} className="space-y-3 text-xs">
            <Select
              label="Status"
              value={editPostModal.status}
              onChange={(e) => setEditPostModal({ ...editPostModal, status: e.target.value })}
            >
              <option value="ready_to_post">Ready to Post</option>
              <option value="scheduled_app">Scheduled (In-App)</option>
              <option value="scheduled">Scheduled (Buffer/Cloud)</option>
              <option value="published">Published</option>
              <option value="failed">Failed</option>
              <option value="draft">Draft</option>
            </Select>
            <div className="space-y-1">
              <label className="block font-medium text-neutral-700 dark:text-neutral-300">Hook Angle</label>
              <Input
                value={editPostModal.hook_style}
                onChange={(e) => setEditPostModal({ ...editPostModal, hook_style: e.target.value })}
              />
            </div>
            <Textarea
              label="Caption"
              rows={4}
              value={editPostModal.caption}
              onChange={(e) => setEditPostModal({ ...editPostModal, caption: e.target.value })}
            />
            <div className="space-y-1">
              <label className="block font-medium text-neutral-700 dark:text-neutral-300">
                Scheduled Time ({timezone})
              </label>
              <Input
                type="datetime-local"
                value={editPostModal.scheduled_for}
                onChange={(e) => setEditPostModal({ ...editPostModal, scheduled_for: e.target.value })}
              />
            </div>
            <div className="space-y-1">
              <label className="block font-medium text-neutral-700 dark:text-neutral-300">External TikTok Link</label>
              <Input
                value={editPostModal.external_link}
                onChange={(e) => setEditPostModal({ ...editPostModal, external_link: e.target.value })}
                placeholder="https://www.tiktok.com/@..."
              />
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <Button type="button" size="sm" variant="secondary" onClick={() => setEditPostModal(null)}>
                Cancel
              </Button>
              <Button type="submit" size="sm" variant="primary" disabled={savingPostEdit}>
                {savingPostEdit ? 'Saving...' : 'Save Changes'}
              </Button>
            </div>
          </form>
        )}
      </Modal>

      <ConfirmDialog
        open={confirmDeletePostId !== null}
        onClose={() => !deletingBusy && setConfirmDeletePostId(null)}
        onConfirm={confirmAndDeletePost}
        title={confirmDeletePostId ? `Delete post #${confirmDeletePostId}?` : 'Delete post?'}
        description="This removes the post record from your queue while preserving your product catalog and orders."
        confirmLabel="Delete Post"
        variant="danger"
        loading={deletingBusy}
      />

      <ConfirmDialog
        open={confirmClearAll}
        onClose={() => !deletingBusy && setConfirmClearAll(false)}
        onConfirm={confirmAndClearAllPosts}
        title="Clear all posts in queue?"
        description="This deletes all post rows in the active workspace queue. Historical orders and products remain intact."
        confirmLabel="Clear All Posts"
        variant="danger"
        loading={deletingBusy}
      />

      <ConfirmDialog
        open={confirmDeleteJobId !== null}
        onClose={() => !deletingBusy && setConfirmDeleteJobId(null)}
        onConfirm={confirmAndDeleteRenderJob}
        title={confirmDeleteJobId ? `Delete render job #${confirmDeleteJobId}?` : 'Delete render job?'}
        description="This removes the render job entry (and its rendered file if unlinked) without touching source clips."
        confirmLabel="Delete Render Job"
        variant="danger"
        loading={deletingBusy}
      />
    </PageContainer>
  );
};
