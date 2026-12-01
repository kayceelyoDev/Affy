import { useCallback, useEffect, useState } from 'react';
import { api } from '../api/client';

export interface MusicTrack {
  id: number;
  title: string;
  filename: string;
  bpm: number;
  duration: number;
  beats_count: number;
  beat_ok: boolean;
  safe_to_use: boolean;
  favorite: boolean;
  use_count: number;
  tags: string;
  source_kind: string;
  status: string;
  error_message?: string | null;
  peaks: number[];
  stream_url: string;
}

export function useMusicTracks(autoSyncOnMount = false) {
  const [tracks, setTracks] = useState<MusicTrack[]>([]);
  const [loading, setLoading] = useState(true);
  const [syncing, setSyncing] = useState(false);

  const loadTracks = useCallback(async (params?: { q?: string; safe_only?: boolean; favorites_only?: boolean; sort?: string }) => {
    setLoading(true);
    try {
      const qs = new URLSearchParams();
      if (params?.q) qs.set('q', params.q);
      if (params?.safe_only) qs.set('safe_only', 'true');
      if (params?.favorites_only) qs.set('favorites_only', 'true');
      if (params?.sort) qs.set('sort', params.sort);
      const query = qs.toString() ? `?${qs.toString()}` : '';
      const res = await api.get<MusicTrack[]>(`/api/music${query}`);
      setTracks(res || []);
    } finally {
      setLoading(false);
    }
  }, []);

  const syncFromDisk = useCallback(async (forceReanalyze = false) => {
    setSyncing(true);
    try {
      const report = await api.post(`/api/music/sync?force_reanalyze=${forceReanalyze ? 'true' : 'false'}`);
      await loadTracks();
      return report;
    } finally {
      setSyncing(false);
    }
  }, [loadTracks]);

  useEffect(() => {
    if (autoSyncOnMount) {
      syncFromDisk(false).catch(() => loadTracks());
    } else {
      loadTracks().catch(() => {});
    }
  }, [autoSyncOnMount, loadTracks, syncFromDisk]);

  return { tracks, loading, syncing, loadTracks, syncFromDisk, setTracks };
}
