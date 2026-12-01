import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  CheckSquare,
  Download,
  Heart,
  Loader2,
  Music,
  Pause,
  Play,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  Square,
  Trash2,
  Upload,
} from 'lucide-react';
import { api } from '../api/client';
import { Badge, Button, Card, ConfirmDialog, Input, Skeleton, ToastContainer, useToast, PageHeader, PageContainer, SectionGroup } from '../components/ui';
import { MusicTrack, useMusicTracks } from '../hooks/useMusicTracks';

const WaveformScrubBar: React.FC<{
  peaks: number[];
  progress: number;
  active: boolean;
  onSeek: (ratio: number) => void;
}> = ({ peaks, progress, active, onSeek }) => {
  const bars = peaks && peaks.length > 0 ? peaks : Array.from({ length: 48 }, () => 0.35);
  return (
    <div
      className="h-9 flex items-end gap-[2px] cursor-pointer select-none px-1 py-1 rounded-control bg-black/5 dark:bg-white/5"
      onClick={(e) => {
        const rect = e.currentTarget.getBoundingClientRect();
        const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
        onSeek(ratio);
      }}
      title="Click waveform to seek"
    >
      {bars.slice(0, 64).map((p, idx) => {
        const barRatio = idx / Math.min(bars.length, 64);
        const played = active && barRatio <= progress;
        const hPct = Math.max(15, Math.round(p * 100));
        return (
          <div
            key={idx}
            style={{ height: `${hPct}%` }}
            className={`flex-1 rounded-sm transition-colors ${
              played
                ? 'bg-indigo-500'
                : active
                  ? 'bg-indigo-300/60 dark:bg-indigo-400/35'
                  : 'bg-neutral-400/50 dark:bg-neutral-500/50 hover:bg-indigo-400/60'
            }`}
          />
        );
      })}
    </div>
  );
};

export const MusicLibrary: React.FC = () => {
  const { tracks, loading, syncing, loadTracks, syncFromDisk } = useMusicTracks(true);
  const { toasts, push, dismiss } = useToast();

  const [query, setQuery] = useState('');
  const [filterMode, setFilterMode] = useState<'all' | 'safe' | 'caution' | 'favorites'>('all');
  const [sortBy, setSortBy] = useState<'newest' | 'title' | 'bpm' | 'duration' | 'most_used'>('newest');
  const [selectedIds, setSelectedIds] = useState<number[]>([]);

  const [uploading, setUploading] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const [dlUrl, setDlUrl] = useState('');
  const [dlTitle, setDlTitle] = useState('');
  const [downloading, setDownloading] = useState(false);
  const [tiktokAudioEnabled, setTiktokAudioEnabled] = useState(true);
  const [localMusicDir, setLocalMusicDir] = useState('data/music');
  const [driveMusicFolderId, setDriveMusicFolderId] = useState('');
  const [driveCredConnected, setDriveCredConnected] = useState(false);
  const [savingSource, setSavingSource] = useState(false);

  const [editingId, setEditingId] = useState<number | null>(null);
  const [editTitle, setEditTitle] = useState('');
  const [editTags, setEditTags] = useState('');

  // Single shared audio element
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const [playingId, setPlayingId] = useState<number | null>(null);
  const [isPaused, setIsPaused] = useState(true);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [confirmDeleteTrack, setConfirmDeleteTrack] = useState<MusicTrack | null>(null);
  const [confirmBulkDelete, setConfirmBulkDelete] = useState(false);
  const [deletingBusy, setDeletingBusy] = useState(false);

  useEffect(() => {
    api.get('/api/music/settings/tiktok-audio').then((r) => setTiktokAudioEnabled(!!r.enabled)).catch(() => {});
    api.get<{
      local_music_dir?: string;
      drive_music_folder_id?: string;
      drive_credential_connected?: boolean;
    }>('/api/music/settings/source')
      .then((r) => {
        if (r.local_music_dir) setLocalMusicDir(r.local_music_dir);
        setDriveMusicFolderId(r.drive_music_folder_id || '');
        setDriveCredConnected(!!r.drive_credential_connected);
      })
      .catch(() => {});
  }, []);

  const handleSaveMusicSource = async (e: React.FormEvent) => {
    e.preventDefault();
    setSavingSource(true);
    try {
      const res = await api.put<{
        local_music_dir?: string;
        drive_music_folder_id?: string;
        drive_credential_connected?: boolean;
      }>('/api/music/settings/source', {
        drive_music_folder_id: driveMusicFolderId.trim(),
      });
      if (res.local_music_dir) setLocalMusicDir(res.local_music_dir);
      setDriveMusicFolderId(res.drive_music_folder_id || '');
      setDriveCredConnected(!!res.drive_credential_connected);
      push('Saved Google Drive music folder for this account', 'success');
    } catch (err: any) {
      push(err.message || 'Failed to save music source', 'error');
    } finally {
      setSavingSource(false);
    }
  };

  useEffect(() => {
    const audio = new Audio();
    audioRef.current = audio;
    const onTime = () => setCurrentTime(audio.currentTime || 0);
    const onMeta = () => setDuration(audio.duration || 0);
    const onEnded = () => {
      setIsPaused(true);
      setCurrentTime(0);
    };
    audio.addEventListener('timeupdate', onTime);
    audio.addEventListener('loadedmetadata', onMeta);
    audio.addEventListener('ended', onEnded);
    return () => {
      audio.pause();
      audio.removeEventListener('timeupdate', onTime);
      audio.removeEventListener('loadedmetadata', onMeta);
      audio.removeEventListener('ended', onEnded);
    };
  }, []);

  const filteredTracks = useMemo(() => {
    let list = [...tracks];
    const q = query.trim().toLowerCase();
    if (q) {
      list = list.filter(
        (t) =>
          t.title.toLowerCase().includes(q) ||
          t.filename.toLowerCase().includes(q) ||
          (t.tags || '').toLowerCase().includes(q)
      );
    }
    if (filterMode === 'safe') list = list.filter((t) => t.safe_to_use);
    if (filterMode === 'caution') list = list.filter((t) => !t.safe_to_use);
    if (filterMode === 'favorites') list = list.filter((t) => t.favorite);

    if (sortBy === 'title') list.sort((a, b) => a.title.localeCompare(b.title));
    else if (sortBy === 'bpm') list.sort((a, b) => b.bpm - a.bpm);
    else if (sortBy === 'duration') list.sort((a, b) => b.duration - a.duration);
    else if (sortBy === 'most_used') list.sort((a, b) => b.use_count - a.use_count);
    else list.sort((a, b) => b.id - a.id);

    return list;
  }, [tracks, query, filterMode, sortBy]);

  const counts = useMemo(
    () => ({
      all: tracks.length,
      safe: tracks.filter((t) => t.safe_to_use).length,
      caution: tracks.filter((t) => !t.safe_to_use).length,
      favorites: tracks.filter((t) => t.favorite).length,
    }),
    [tracks]
  );

  const togglePlay = async (track: MusicTrack) => {
    const audio = audioRef.current;
    if (!audio) return;
    if (playingId === track.id) {
      if (isPaused) {
        await audio.play();
        setIsPaused(false);
      } else {
        audio.pause();
        setIsPaused(true);
      }
      return;
    }
    audio.src = track.stream_url || `/api/music/${track.id}/audio`;
    audio.currentTime = 0;
    setPlayingId(track.id);
    setCurrentTime(0);
    setDuration(track.duration || 0);
    try {
      await audio.play();
      setIsPaused(false);
    } catch (err: any) {
      push(err?.message || 'Failed to stream audio', 'error');
    }
  };

  const seekTrack = async (track: MusicTrack, ratio: number) => {
    const audio = audioRef.current;
    if (!audio) return;
    if (playingId !== track.id) {
      await togglePlay(track);
    }
    const targetDur = audio.duration || track.duration || 0;
    if (targetDur > 0) {
      audio.currentTime = Math.max(0, Math.min(targetDur, ratio * targetDur));
      setCurrentTime(audio.currentTime);
    }
  };

  const handleSync = async (forceReanalyze = false) => {
    try {
      const r = await syncFromDisk(forceReanalyze);
      push(
        `Synced: ${r.imported ?? 0} imported, ${r.repaired ?? 0} updated (${r.total_tracks ?? tracks.length} total)`,
        'success'
      );
    } catch (err: any) {
      push(err?.message || 'Disk sync failed', 'error');
    }
  };

  const handleFilesUpload = async (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0) return;
    setUploading(true);
    try {
      const fd = new FormData();
      Array.from(fileList).forEach((f) => fd.append('files', f));
      const res = await api.post(`/api/music/upload?safe_to_use=true`, fd);
      push(`Uploaded ${res.uploaded_count ?? 1} audio track(s)`, 'success');
      await loadTracks();
    } catch (err: any) {
      push(err?.message || 'Upload failed', 'error');
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  };

  const handleUrlDownload = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!dlUrl.trim()) return;
    setDownloading(true);
    try {
      await api.post('/api/music/download-url', { url: dlUrl.trim(), title: dlTitle.trim() || undefined });
      setDlUrl('');
      setDlTitle('');
      push('Audio downloaded & beat-mapped (marked Caution by default)', 'success');
      await loadTracks();
    } catch (err: any) {
      push(err?.message || 'Download failed', 'error');
    } finally {
      setDownloading(false);
    }
  };

  const patchTrack = async (trackId: number, payload: Partial<{ title: string; safe_to_use: boolean; favorite: boolean; tags: string }>) => {
    try {
      await api.patch(`/api/music/${trackId}`, payload);
      await loadTracks();
    } catch (err: any) {
      push(err?.message || 'Update failed', 'error');
    }
  };

  const deleteTrack = (track: MusicTrack) => {
    setConfirmDeleteTrack(track);
  };

  const confirmAndDeleteTrack = async () => {
    if (!confirmDeleteTrack) return;
    setDeletingBusy(true);
    try {
      if (playingId === confirmDeleteTrack.id && audioRef.current) {
        audioRef.current.pause();
        setPlayingId(null);
      }
      await api.delete(`/api/music/${confirmDeleteTrack.id}?delete_file=true`);
      setSelectedIds((prev) => prev.filter((id) => id !== confirmDeleteTrack.id));
      push(`Deleted "${confirmDeleteTrack.title}"`, 'info');
      setConfirmDeleteTrack(null);
      await loadTracks();
    } catch (err: any) {
      push(err?.message || 'Delete failed', 'error');
    } finally {
      setDeletingBusy(false);
    }
  };

  const executeBulk = async (action: 'mark_safe' | 'mark_caution' | 'delete') => {
    if (selectedIds.length === 0) return;
    setDeletingBusy(true);
    try {
      const res = await api.post('/api/music/bulk', { track_ids: selectedIds, action });
      setSelectedIds([]);
      setConfirmBulkDelete(false);
      push(`Updated ${res.affected} track(s)`, 'success');
      await loadTracks();
    } catch (err: any) {
      push(err?.message || 'Bulk action failed', 'error');
    } finally {
      setDeletingBusy(false);
    }
  };

  const runBulk = async (action: 'mark_safe' | 'mark_caution' | 'delete') => {
    if (selectedIds.length === 0) return;
    if (action === 'delete') {
      setConfirmBulkDelete(true);
      return;
    }
    await executeBulk(action);
  };

  const formatTime = (sec: number) => {
    const s = Math.max(0, Math.floor(sec || 0));
    const m = Math.floor(s / 60);
    const rem = s % 60;
    return `${m}:${String(rem).padStart(2, '0')}`;
  };

  const toggleSelect = (id: number) =>
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));

  return (
    <PageContainer className="pb-20">
      <ToastContainer toasts={toasts} onDismiss={dismiss} />

      {/* Header */}
      <PageHeader
        title="Music & Beat Library"
        subtitle={
          <>
            Synced from <code className="px-1.5 py-0.5 rounded bg-neutral-100 dark:bg-white/10 text-[11px]">{localMusicDir}</code> — isolated per account with Style Studio & Render Queue.
          </>
        }
        icon={<Music className="w-5 h-5 text-sky-500" />}
        actions={
          <div className="flex flex-wrap items-center gap-2 w-full sm:w-auto">
            <Button variant="secondary" size="sm" onClick={() => handleSync(false)} disabled={syncing} className="flex-1 sm:flex-initial">
              <RefreshCw className={`w-3.5 h-3.5 ${syncing ? 'animate-spin' : ''}`} />
              {syncing ? 'Syncing Disk...' : 'Scan Disk'}
            </Button>
            <Button variant="secondary" size="sm" onClick={() => handleSync(true)} disabled={syncing} className="flex-1 sm:flex-initial">
              Re-analyze Beats
            </Button>
            <Button size="sm" onClick={() => fileInputRef.current?.click()} disabled={uploading} className="w-full sm:w-auto">
              {uploading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Upload className="w-3.5 h-3.5" />}
              Upload Audio
            </Button>
            <input
              ref={fileInputRef}
              type="file"
              multiple
              accept=".mp3,.wav,.m4a,.aac,.ogg,.flac,audio/*"
              className="hidden"
              onChange={(e) => handleFilesUpload(e.target.files)}
            />
          </div>
        }
      />

      {/* Upload Dropzone + URL Importer */}
      <SectionGroup
        title="Import Audio & Beat Analysis"
        subtitle="Drop audio files or fetch external tracks for librosa beat-mapping and -14 LUFS loudness normalization."
      >
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <Card
          className={`border-dashed transition-standard cursor-pointer flex flex-col items-center justify-center text-center py-6 ${
            dragOver ? 'ring-2 ring-indigo-500 bg-indigo-500/5' : ''
          }`}
          onDragOver={(e) => {
            e.preventDefault();
            setDragOver(true);
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragOver(false);
            handleFilesUpload(e.dataTransfer.files);
          }}
          onClick={() => fileInputRef.current?.click()}
        >
          <Upload className="w-6 h-6 text-indigo-500 mb-2" />
          <div className="text-sm font-semibold">Drop MP3, WAV, or M4A tracks here</div>
          <div className="text-xs text-neutral-500 mt-1">
            Auto-normalized to -14 LUFS and beat-mapped with librosa
          </div>
        </Card>

        <Card>
          <div className="flex items-center justify-between mb-2">
            <div className="text-sm font-semibold flex items-center gap-2">
              <Download className="w-4 h-4 text-indigo-500" /> Import Sound from URL
            </div>
            <label className="flex items-center gap-1.5 text-xs text-neutral-500 cursor-pointer">
              <input
                type="checkbox"
                checked={tiktokAudioEnabled}
                onChange={async (e) => {
                  const enabled = e.target.checked;
                  setTiktokAudioEnabled(enabled);
                  await api.post(`/api/music/settings/tiktok-audio?enabled=${enabled}`);
                }}
              />
              Allow External URLs
            </label>
          </div>
          <form onSubmit={handleUrlDownload} className="space-y-2">
            <Input
              value={dlUrl}
              onChange={(e) => setDlUrl(e.target.value)}
              placeholder="Paste TikTok, YouTube, or Instagram reel URL..."
              disabled={!tiktokAudioEnabled}
            />
            <div className="flex gap-2">
              <Input
                value={dlTitle}
                onChange={(e) => setDlTitle(e.target.value)}
                placeholder="Optional custom title"
                disabled={!tiktokAudioEnabled}
              />
              <Button type="submit" size="sm" disabled={!tiktokAudioEnabled || downloading || !dlUrl.trim()}>
                {downloading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : 'Fetch'}
              </Button>
            </div>
          </form>
        </Card>
      </div>
      <Card className="mt-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 mb-2">
          <div>
            <div className="text-sm font-semibold">Account Google Drive Music / Sounds Folder (Optional)</div>
            <div className="text-xs text-neutral-500">
              Each account syncs audio from its own Drive folder into <code className="px-1 py-0.5 rounded bg-neutral-100 dark:bg-white/10">{localMusicDir}</code>.
            </div>
          </div>
          <Badge variant={driveCredConnected ? 'success' : 'neutral'}>
            {driveCredConnected ? 'Drive Credential Ready' : 'Connect Drive in Storage'}
          </Badge>
        </div>
        <form onSubmit={handleSaveMusicSource} className="flex flex-col sm:flex-row gap-2">
          <Input
            value={driveMusicFolderId}
            onChange={(e) => setDriveMusicFolderId(e.target.value)}
            placeholder="Paste Google Drive folder URL or Folder ID for this account's music..."
            className="flex-1"
          />
          <Button type="submit" size="sm" variant="secondary" disabled={savingSource}>
            {savingSource ? 'Saving...' : 'Save Drive Source'}
          </Button>
        </form>
      </Card>
      </SectionGroup>

      {/* Filter / Search Toolbar + Track List */}
      <SectionGroup title="Normalized Track Catalog">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-1.5">
          {([
            ['all', `All (${counts.all})`],
            ['safe', `Safe (${counts.safe})`],
            ['caution', `Caution (${counts.caution})`],
            ['favorites', `Favorites (${counts.favorites})`],
          ] as const).map(([key, label]) => (
            <button
              key={key}
              onClick={() => setFilterMode(key)}
              className={`px-3 py-1.5 rounded-full text-xs font-medium hairline-border transition-standard cursor-pointer ${
                filterMode === key
                  ? 'bg-black text-white dark:bg-white dark:text-black'
                  : 'hover:bg-black/5 dark:hover:bg-white/5 text-neutral-600 dark:text-neutral-300'
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-2 w-full md:w-auto">
          <div className="relative flex-1 md:w-64">
            <Search className="w-3.5 h-3.5 text-neutral-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
            <Input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search title, filename, tags..."
              className="pl-8"
            />
          </div>
          <select
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value as any)}
            className="h-9 px-2.5 text-xs rounded-xl border border-black/[0.08] dark:border-white/[0.1] bg-neutral-100/80 dark:bg-[#19191F]"
          >
            <option value="newest">Newest</option>
            <option value="title">Title (A-Z)</option>
            <option value="bpm">BPM (High-Low)</option>
            <option value="duration">Duration</option>
            <option value="most_used">Most Used</option>
          </select>
        </div>
      </div>

      {/* Track List */}
      <Card className="p-0 overflow-hidden">
        {loading ? (
          <div className="p-5 space-y-3">
            {Array.from({ length: 5 }).map((_, i) => (
              <Skeleton key={i} className="h-14 w-full" />
            ))}
          </div>
        ) : filteredTracks.length === 0 ? (
          <div className="p-12 text-center">
            <Music className="w-8 h-8 text-neutral-400 mx-auto mb-2" />
            <div className="text-sm font-medium">No tracks match this filter</div>
            <p className="text-xs text-neutral-500 mt-1 mb-4">
              Click Scan Disk to import existing files in data/music or upload new audio above.
            </p>
            <Button size="sm" variant="secondary" onClick={() => handleSync(false)}>
              Scan Disk Now
            </Button>
          </div>
        ) : (
          <div className="divide-y divide-black/10 dark:divide-white/10">
            {filteredTracks.map((t) => {
              const isPlaying = playingId === t.id && !isPaused;
              const isSelected = selectedIds.includes(t.id);
              const activeTrack = playingId === t.id;
              const progress = activeTrack && duration > 0 ? Math.min(1, currentTime / duration) : 0;
              const isEditing = editingId === t.id;

              return (
                <div
                  key={t.id}
                  className={`px-4 py-3 flex flex-col lg:flex-row lg:items-center gap-3 transition-colors ${
                    activeTrack ? 'bg-indigo-500/[0.04]' : 'hover:bg-black/[0.02] dark:hover:bg-white/[0.02]'
                  }`}
                >
                  {/* Left: checkbox + play + metadata */}
                  <div className="flex items-center gap-3 min-w-0 lg:w-80">
                    <button
                      onClick={() => toggleSelect(t.id)}
                      className="text-neutral-400 hover:text-current cursor-pointer shrink-0"
                    >
                      {isSelected ? <CheckSquare className="w-4 h-4 text-indigo-500" /> : <Square className="w-4 h-4" />}
                    </button>

                    <button
                      onClick={() => togglePlay(t)}
                      className={`w-9 h-9 rounded-full flex items-center justify-center shrink-0 cursor-pointer transition-standard ${
                        isPlaying
                          ? 'bg-indigo-600 text-white'
                          : 'bg-black/5 dark:bg-white/10 hover:bg-indigo-500/20'
                      }`}
                    >
                      {isPlaying ? <Pause className="w-4 h-4" /> : <Play className="w-4 h-4 ml-0.5" />}
                    </button>

                    <div className="min-w-0 flex-1">
                      {isEditing ? (
                        <div className="flex items-center gap-1.5">
                          <Input
                            value={editTitle}
                            onChange={(e) => setEditTitle(e.target.value)}
                            className="h-7 text-xs"
                          />
                          <Input
                            value={editTags}
                            onChange={(e) => setEditTags(e.target.value)}
                            placeholder="tags..."
                            className="h-7 text-xs w-28"
                          />
                          <Button
                            size="sm"
                            onClick={async () => {
                              await patchTrack(t.id, { title: editTitle, tags: editTags });
                              setEditingId(null);
                              push('Track updated', 'success');
                            }}
                          >
                            Save
                          </Button>
                        </div>
                      ) : (
                        <>
                          <div
                            className="text-sm font-medium truncate cursor-pointer hover:text-indigo-500"
                            onClick={() => {
                              setEditingId(t.id);
                              setEditTitle(t.title);
                              setEditTags(t.tags || '');
                            }}
                            title="Click to rename or edit tags"
                          >
                            {t.title}
                          </div>
                          <div className="text-[11px] text-neutral-500 flex items-center gap-2 truncate">
                            <span className="truncate">{t.filename}</span>
                            {t.tags && <span className="text-indigo-500">#{t.tags}</span>}
                          </div>
                        </>
                      )}
                    </div>
                  </div>

                  {/* Middle: Waveform */}
                  <div className="flex-1 min-w-[200px]">
                    <WaveformScrubBar
                      peaks={t.peaks}
                      progress={progress}
                      active={activeTrack}
                      onSeek={(ratio) => seekTrack(t, ratio)}
                    />
                  </div>

                  {/* Right: BPM, Duration, Safe Toggle, Actions */}
                  <div className="flex flex-wrap items-center justify-between lg:justify-end gap-2.5 shrink-0">
                    <div className="text-xs font-mono text-neutral-500 w-16 text-right">
                      {activeTrack ? formatTime(currentTime) : formatTime(t.duration)}
                    </div>

                    <Badge variant={t.beat_ok ? 'neutral' : 'warning'} title={t.beat_ok ? 'Beat-synced' : 'Low beat confidence (uses fixed pacing fallback)'}>
                      {Math.round(t.bpm)} BPM
                    </Badge>

                    <button
                      onClick={() => patchTrack(t.id, { safe_to_use: !t.safe_to_use })}
                      className="cursor-pointer"
                      title="Toggle Commercial Safe / Caution status"
                    >
                      <Badge variant={t.safe_to_use ? 'secondary' : 'warning'} className="gap-1">
                        {t.safe_to_use ? (
                          <>
                            <ShieldCheck className="w-3 h-3 text-emerald-500" /> Safe
                          </>
                        ) : (
                          <>
                            <ShieldAlert className="w-3 h-3 text-amber-500" /> Caution
                          </>
                        )}
                      </Badge>
                    </button>

                    <button
                      onClick={() => patchTrack(t.id, { favorite: !t.favorite })}
                      className={`p-1.5 rounded hover:bg-black/5 dark:hover:bg-white/10 cursor-pointer ${
                        t.favorite ? 'text-rose-500' : 'text-neutral-400'
                      }`}
                      title="Favorite track"
                    >
                      <Heart className={`w-4 h-4 ${t.favorite ? 'fill-current' : ''}`} />
                    </button>

                    <button
                      onClick={() => deleteTrack(t)}
                      className="p-1.5 rounded hover:bg-red-500/10 text-neutral-400 hover:text-red-500 cursor-pointer"
                      title="Delete track"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </Card>
      </SectionGroup>

      {/* Bulk Floating Action Bar */}
      {selectedIds.length > 0 && (
        <div className="fixed bottom-16 md:bottom-5 left-1/2 -translate-x-1/2 z-40 rounded-full px-4 py-2 bg-neutral-900/95 backdrop-blur-md text-white shadow-2xl border border-white/15 flex flex-wrap items-center justify-center gap-2.5 text-xs max-w-[92vw]">
          <span className="font-semibold">{selectedIds.length} selected</span>
          <Button size="sm" variant="secondary" className="text-white border-white/20" onClick={() => runBulk('mark_safe')}>
            Mark Safe
          </Button>
          <Button size="sm" variant="secondary" className="text-white border-white/20" onClick={() => runBulk('mark_caution')}>
            Mark Caution
          </Button>
          <Button size="sm" variant="destructive" onClick={() => runBulk('delete')}>
            Delete
          </Button>
          <button onClick={() => setSelectedIds([])} className="text-neutral-400 hover:text-white px-1.5 cursor-pointer">
            Clear
          </button>
        </div>
      )}

      <ConfirmDialog
        open={Boolean(confirmDeleteTrack)}
        onClose={() => !deletingBusy && setConfirmDeleteTrack(null)}
        onConfirm={confirmAndDeleteTrack}
        title="Delete Audio Track"
        description={
          confirmDeleteTrack
            ? `Delete "${confirmDeleteTrack.title}" from your music library and remove its audio file?`
            : ''
        }
        confirmLabel="Delete Track"
        variant="danger"
        loading={deletingBusy}
      />

      <ConfirmDialog
        open={confirmBulkDelete}
        onClose={() => !deletingBusy && setConfirmBulkDelete(false)}
        onConfirm={() => executeBulk('delete')}
        title={`Delete ${selectedIds.length} Track(s)`}
        description={`Delete ${selectedIds.length} selected track(s) and their audio files?`}
        confirmLabel="Delete Selected"
        variant="danger"
        loading={deletingBusy}
      />
    </PageContainer>
  );
};

export const MusicLibraryPage = MusicLibrary;
