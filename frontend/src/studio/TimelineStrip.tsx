import React, { useCallback, useEffect, useRef } from 'react';
import { Music, Scissors, Sparkles, Sticker, Type, Zap } from 'lucide-react';
import { Badge, Card } from '../components/ui';
import { MusicTrack } from '../hooks/useMusicTracks';
import { SelectedLayerRef } from './CanvasStage';
import { PlanPreviewResponse, StyleSpec } from './types';

interface TimelineStripProps {
  plan: PlanPreviewResponse | null;
  spec: StyleSpec;
  track: MusicTrack | null;
  currentTime: number;
  isPlaying: boolean;
  loop: boolean;
  musicMuted?: boolean;
  selected: SelectedLayerRef;
  onSelect: (ref: SelectedLayerRef) => void;
  onUpdateSpec: (updater: (prev: StyleSpec) => StyleSpec, recordHistory?: boolean) => void;
  onSeek: (time: number) => void;
  onPlayingChange: (playing: boolean) => void;
  onOpenCutsTab?: () => void;
  onAutoSyncBeats?: () => void;
  onError?: (msg: string) => void;
}

function playBeatSynthHit(ctx: AudioContext, strong: boolean) {
  try {
    if (ctx.state === 'suspended') {
      ctx.resume().catch(() => {});
    }
    const now = ctx.currentTime;
    // Soft punch kick
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = 'sine';
    osc.frequency.setValueAtTime(strong ? 135 : 95, now);
    osc.frequency.exponentialRampToValueAtTime(42, now + 0.09);
    gain.gain.setValueAtTime(strong ? 0.24 : 0.14, now);
    gain.gain.exponentialRampToValueAtTime(0.001, now + 0.11);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(now);
    osc.stop(now + 0.12);

    // Subtle hi-hat tick on strong beats
    if (strong) {
      const tickOsc = ctx.createOscillator();
      const tickGain = ctx.createGain();
      tickOsc.type = 'triangle';
      tickOsc.frequency.setValueAtTime(1100, now);
      tickOsc.frequency.exponentialRampToValueAtTime(400, now + 0.03);
      tickGain.gain.setValueAtTime(0.05, now);
      tickGain.gain.exponentialRampToValueAtTime(0.001, now + 0.035);
      tickOsc.connect(tickGain);
      tickGain.connect(ctx.destination);
      tickOsc.start(now);
      tickOsc.stop(now + 0.04);
    }
  } catch {
    /* ignore WebAudio errors */
  }
}

export const TimelineStrip: React.FC<TimelineStripProps> = ({
  plan,
  spec,
  track,
  currentTime,
  isPlaying,
  loop,
  musicMuted = false,
  selected,
  onSelect,
  onUpdateSpec,
  onSeek,
  onPlayingChange,
  onOpenCutsTab,
  onAutoSyncBeats,
  onError,
}) => {
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const laneRef = useRef<HTMLDivElement | null>(null);
  const audioActiveRef = useRef(false);
  const timeRef = useRef(currentTime);
  timeRef.current = currentTime;

  const totalDur = Math.max(1, plan?.total_duration || 12);
  const musicOffset = Math.max(0, plan?.music_offset || 0);
  const musicOffsetRef = useRef(musicOffset);
  musicOffsetRef.current = musicOffset;
  const beatMarkers = plan?.beat_markers || [];
  const beatMarkersRef = useRef(beatMarkers);
  beatMarkersRef.current = beatMarkers;
  const isBeatSynced = spec.cut_logic.mode !== 'fixed';

  const callbacksRef = useRef({
    loop,
    musicMuted,
    onSeek,
    onPlayingChange,
    onError,
  });
  callbacksRef.current = {
    loop,
    musicMuted,
    onSeek,
    onPlayingChange,
    onError,
  };

  const snapToBeat = useCallback(
    (t: number): number => {
      let best = t;
      let minDist = 0.15;
      for (const b of beatMarkers) {
        const d = Math.abs(b - t);
        if (d < minDist) {
          minDist = d;
          best = b;
        }
      }
      return Math.max(0, Math.min(totalDur, +best.toFixed(2)));
    },
    [beatMarkers, totalDur]
  );

  // Keep DOM <audio> mute state synced
  useEffect(() => {
    if (audioRef.current) {
      audioRef.current.muted = musicMuted;
    }
  }, [musicMuted]);

  // Reset audio element only when selected track changes
  useEffect(() => {
    audioActiveRef.current = false;
    const audio = audioRef.current;
    if (audio) {
      audio.pause();
      audio.load();
    }
  }, [track?.id]);

  // Cleanup WebAudio context on unmount
  useEffect(() => {
    return () => {
      try {
        audioCtxRef.current?.close();
      } catch {
        /* noop */
      }
    };
  }, []);

  // Unified Persistent Audio + RAF Clock + Beat Synth Fallback
  // Dependencies intentionally omit callbacks & 60fps currentTime so <audio> is NEVER destroyed mid-playback!
  useEffect(() => {
    if (!isPlaying) {
      audioActiveRef.current = false;
      audioRef.current?.pause();
      return;
    }

    let cancelled = false;
    let rafId = 0;
    let lastTs = performance.now();

    if (!callbacksRef.current.musicMuted && typeof window !== 'undefined') {
      const AudioCtx = window.AudioContext || (window as any).webkitAudioContext;
      if (AudioCtx && !audioCtxRef.current) {
        try {
          audioCtxRef.current = new AudioCtx();
        } catch {
          /* noop */
        }
      }
      if (audioCtxRef.current?.state === 'suspended') {
        audioCtxRef.current.resume().catch(() => {});
      }
    }

    const startAudioIfAvailable = async () => {
      const audio = audioRef.current;
      if (!audio || !track) {
        audioActiveRef.current = false;
        return;
      }
      const targetAudioT = musicOffsetRef.current + timeRef.current;
      if (Number.isFinite(audio.duration) && audio.duration > 0) {
        audio.currentTime = Math.min(Math.max(0, audio.duration - 0.05), targetAudioT % audio.duration);
      } else {
        audio.currentTime = targetAudioT;
      }
      try {
        await audio.play();
        if (!cancelled) audioActiveRef.current = true;
      } catch (err: any) {
        audioActiveRef.current = false;
        if (err?.name !== 'AbortError') {
          callbacksRef.current.onError?.('Track audio blocked or unavailable — playing beat synth preview.');
        }
      }
    };

    startAudioIfAvailable();

    const tick = (now: number) => {
      if (cancelled) return;
      const dt = Math.min(0.1, (now - lastTs) / 1000);
      lastTs = now;

      const prevT = timeRef.current;
      let nextT = prevT;
      const audio = audioRef.current;
      const offset = musicOffsetRef.current;

      if (audioActiveRef.current && audio && !audio.paused && !audio.ended) {
        nextT = Math.max(0, audio.currentTime - offset);
      } else {
        nextT = prevT + dt;
        // Fallback WebAudio beat pulse whenever no real audio track is playing
        if (!callbacksRef.current.musicMuted && audioCtxRef.current) {
          const beats = beatMarkersRef.current;
          for (let i = 0; i < beats.length; i++) {
            const b = beats[i];
            if (b > prevT && b <= nextT) {
              playBeatSynthHit(audioCtxRef.current, i % 4 === 0);
              break;
            }
          }
        }
      }

      if (nextT >= totalDur) {
        if (callbacksRef.current.loop) {
          nextT = 0;
          if (audioActiveRef.current && audio) {
            audio.currentTime = offset;
          }
          callbacksRef.current.onSeek(0);
        } else {
          audioActiveRef.current = false;
          audio?.pause();
          callbacksRef.current.onSeek(totalDur);
          callbacksRef.current.onPlayingChange(false);
          return;
        }
      } else {
        callbacksRef.current.onSeek(+nextT.toFixed(2));
      }

      rafId = window.requestAnimationFrame(tick);
    };

    rafId = window.requestAnimationFrame(tick);
    return () => {
      cancelled = true;
      window.cancelAnimationFrame(rafId);
    };
  }, [isPlaying, track?.id, totalDur]);

  const scrubFromClientX = (clientX: number) => {
    const lane = laneRef.current;
    if (!lane) return;
    const rect = lane.getBoundingClientRect();
    const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / Math.max(1, rect.width)));
    const t = +(ratio * totalDur).toFixed(2);
    onSeek(t);
    if (audioRef.current && audioRef.current.readyState >= 1) {
      const targetAudioT = musicOffset + t;
      const dur = audioRef.current.duration || totalDur;
      audioRef.current.currentTime = Math.min(Math.max(0, dur - 0.05), targetAudioT % Math.max(1, dur));
    }
  };

  const startScrub = (e: React.PointerEvent) => {
    e.preventDefault();
    scrubFromClientX(e.clientX);
    const onMove = (ev: PointerEvent) => scrubFromClientX(ev.clientX);
    const onUp = () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
    };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
  };

  const startLayerTrim = (
    e: React.PointerEvent,
    kind: 'text' | 'graphic',
    index: number,
    edge: 'move' | 'left' | 'right',
    initStart: number,
    initEnd: number
  ) => {
    e.stopPropagation();
    onSelect({ kind, index });
    const lane = laneRef.current;
    if (!lane) return;
    const laneW = Math.max(100, lane.getBoundingClientRect().width);
    const startX = e.clientX;
    const span = Math.max(0.3, initEnd - initStart);

    const onMove = (ev: PointerEvent) => {
      const dt = ((ev.clientX - startX) / laneW) * totalDur;
      let nextStart = initStart;
      let nextEnd = initEnd;

      if (edge === 'move') {
        nextStart = Math.max(0, Math.min(totalDur - span, initStart + dt));
        nextStart = snapToBeat(nextStart);
        nextEnd = Math.min(totalDur, +(nextStart + span).toFixed(2));
      } else if (edge === 'left') {
        nextStart = snapToBeat(Math.max(0, Math.min(initEnd - 0.3, initStart + dt)));
      } else {
        nextEnd = snapToBeat(Math.max(initStart + 0.3, Math.min(totalDur, initEnd + dt)));
      }

      if (kind === 'text') {
        onUpdateSpec((prev) => {
          const arr = [...prev.text_layers];
          if (!arr[index] || arr[index].locked) return prev;
          arr[index] = {
            ...arr[index],
            start: +nextStart.toFixed(2),
            end: +nextEnd.toFixed(2) >= totalDur - 0.05 ? null : +nextEnd.toFixed(2),
          };
          return { ...prev, text_layers: arr };
        }, false);
      } else {
        onUpdateSpec((prev) => {
          const arr = [...prev.graphics];
          if (!arr[index]) return prev;
          arr[index] = {
            ...arr[index],
            start_time: +nextStart.toFixed(2),
            end_time: +nextEnd.toFixed(2),
          };
          return { ...prev, graphics: arr };
        }, false);
      }
    };

    const onUp = () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
    };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
  };

  const tickStep = totalDur <= 8 ? 1 : 2;
  const ticks: number[] = [];
  for (let s = 0; s <= totalDur; s += tickStep) ticks.push(s);

  const playheadPct = Math.max(0, Math.min(100, (currentTime / totalDur) * 100));
  const audioSrc = track ? (track.stream_url || `/api/music/${track.id}/audio`) : undefined;

  return (
    <Card className="p-2 shrink-0 select-none">
      {/* Persistent DOM <audio> so React 60fps time updates never tear down playback */}
      <audio
        ref={audioRef}
        src={audioSrc}
        preload="auto"
        muted={musicMuted}
        onEnded={() => {
          if (callbacksRef.current.loop && audioRef.current) {
            audioRef.current.currentTime = musicOffsetRef.current;
            callbacksRef.current.onSeek(0);
            audioRef.current.play().catch(() => {});
          } else {
            audioActiveRef.current = false;
            callbacksRef.current.onPlayingChange(false);
          }
        }}
        onError={() => {
          if (track && audioActiveRef.current) {
            audioActiveRef.current = false;
            callbacksRef.current.onError?.(`Unable to stream "${track.title}"; switched to beat synth.`);
          }
        }}
      />

      <div className="flex rounded-control hairline-border overflow-hidden bg-black/[0.03] dark:bg-[#0B0B0F]">
        {/* Left Track Header Column */}
        <div className="w-28 shrink-0 border-r border-black/10 dark:border-white/10 bg-black/[0.02] dark:bg-white/[0.02] text-[10px]">
          <div className="h-5 px-2 border-b border-black/10 dark:border-white/10 flex items-center justify-between font-mono text-neutral-500">
            <span>{currentTime.toFixed(1)}s</span>
            {plan?.bpm ? <span className="text-amber-400 font-semibold">{Math.round(plan.bpm)}bpm</span> : null}
          </div>
          <div className="h-7 px-2 border-b border-black/5 dark:border-white/5 flex items-center gap-1.5 font-medium text-indigo-400">
            <Type className="w-3 h-3 shrink-0" />
            <span className="truncate">Text ({spec.text_layers.length})</span>
          </div>
          <div className="h-6 px-2 border-b border-black/5 dark:border-white/5 flex items-center gap-1.5 font-medium text-cyan-400">
            <Sticker className="w-3 h-3 shrink-0" />
            <span className="truncate">Stickers ({spec.graphics.length})</span>
          </div>
          <div className="h-8 px-2 border-b border-black/5 dark:border-white/5 flex items-center justify-between font-medium text-emerald-400">
            <span className="inline-flex items-center gap-1.5 truncate">
              <Scissors className="w-3 h-3 shrink-0" /> Cuts
            </span>
            <Badge variant="neutral" className="text-[9px] px-1 py-0">{plan?.segments.length ?? 0}</Badge>
          </div>
          <div className="h-6 px-2 flex items-center justify-between gap-1 font-medium text-amber-400">
            <span className="inline-flex items-center gap-1 min-w-0">
              <Music className="w-3 h-3 shrink-0" />
              <span className="truncate">{track ? track.title : 'Beat Synth'}</span>
            </span>
            {onAutoSyncBeats && (
              <button
                type="button"
                onClick={onAutoSyncBeats}
                title="Auto sync cuts to the detected music beats"
                className={`px-1.5 py-0.5 rounded text-[9px] font-semibold border shrink-0 transition-colors ${
                  isBeatSynced
                    ? 'bg-amber-500/20 border-amber-400/60 text-amber-300'
                    : 'bg-neutral-500/15 border-neutral-500/30 text-neutral-400 hover:text-amber-300'
                }`}
              >
                {isBeatSynced ? 'Synced' : 'Sync'}
              </button>
            )}
          </div>
        </div>

        {/* Right Timeline Tracks Container */}
        <div ref={laneRef} className="flex-1 relative overflow-hidden">
          {/* Row 0: Interactive Time Ruler + Beat Dots */}
          <div
            onPointerDown={startScrub}
            className="relative h-5 border-b border-black/10 dark:border-white/10 bg-black/5 dark:bg-white/[0.03] cursor-ew-resize"
            title="Click or drag anywhere on ruler to scrub timeline"
          >
            {ticks.map((t) => (
              <div
                key={t}
                style={{ left: `${(t / totalDur) * 100}%` }}
                className="absolute top-0 bottom-0 border-l border-neutral-500/30 pl-1 text-[9px] font-mono text-neutral-400 flex items-center"
              >
                {t}s
              </div>
            ))}
            {beatMarkers.map((b, i) => (
              <div
                key={i}
                style={{ left: `${Math.min(100, (b / totalDur) * 100)}%` }}
                className="absolute bottom-0.5 w-1 h-1 -translate-x-1/2 rounded-full bg-amber-400/90 pointer-events-none"
              />
            ))}
          </div>

          {/* Track 1: Text Layer Clips */}
          <div className="relative h-7 border-b border-black/5 dark:border-white/5">
            {spec.text_layers.map((tl, idx) => {
              const st = Math.max(0, tl.start || 0);
              const en = Math.min(totalDur, tl.end ?? totalDur);
              const leftPct = (st / totalDur) * 100;
              const widthPct = Math.max(3, ((en - st) / totalDur) * 100);
              const isSel = selected?.kind === 'text' && selected.index === idx;

              return (
                <div
                  key={tl.id || `tclip-${idx}`}
                  onPointerDown={(e) => startLayerTrim(e, 'text', idx, 'move', st, en)}
                  style={{ left: `${leftPct}%`, width: `${widthPct}%` }}
                  className={`group absolute top-1 bottom-1 rounded-sm flex items-center px-2 cursor-grab active:cursor-grabbing overflow-hidden border transition-colors ${
                    isSel
                      ? 'bg-indigo-500/45 border-indigo-300 text-white z-10'
                      : 'bg-indigo-600/25 border-indigo-400/50 text-indigo-200 hover:bg-indigo-500/35'
                  }`}
                  title={`${tl.name}: ${st.toFixed(1)}s – ${en.toFixed(1)}s (drag body or edges)`}
                >
                  <div
                    onPointerDown={(e) => startLayerTrim(e, 'text', idx, 'left', st, en)}
                    className="absolute left-0 top-0 bottom-0 w-1.5 bg-white/40 hover:bg-white cursor-ew-resize opacity-0 group-hover:opacity-100"
                  />
                  <span className="text-[10px] font-medium truncate pointer-events-none">
                    {tl.name}: {tl.text || `{${tl.name}}`}
                  </span>
                  <div
                    onPointerDown={(e) => startLayerTrim(e, 'text', idx, 'right', st, en)}
                    className="absolute right-0 top-0 bottom-0 w-1.5 bg-white/40 hover:bg-white cursor-ew-resize opacity-0 group-hover:opacity-100"
                  />
                </div>
              );
            })}
          </div>

          {/* Track 2: Sticker / Overlay Clips */}
          <div className="relative h-6 border-b border-black/5 dark:border-white/5">
            {(spec.graphics || []).map((g, idx) => {
              const st = Math.max(0, g.start_time || 0);
              const en = Math.min(totalDur, Math.max(st + 0.3, g.end_time || totalDur));
              const leftPct = (st / totalDur) * 100;
              const widthPct = Math.max(3, ((en - st) / totalDur) * 100);
              const isSel = selected?.kind === 'graphic' && selected.index === idx;

              return (
                <div
                  key={g.id || `gclip-${idx}`}
                  onPointerDown={(e) => startLayerTrim(e, 'graphic', idx, 'move', st, en)}
                  style={{ left: `${leftPct}%`, width: `${widthPct}%` }}
                  className={`group absolute top-1 bottom-1 rounded-sm flex items-center px-2 cursor-grab active:cursor-grabbing overflow-hidden border ${
                    isSel
                      ? 'bg-cyan-500/45 border-cyan-300 text-white z-10'
                      : 'bg-cyan-600/25 border-cyan-400/50 text-cyan-200 hover:bg-cyan-500/35'
                  }`}
                  title={`${g.name}: ${st.toFixed(1)}s – ${en.toFixed(1)}s`}
                >
                  <div
                    onPointerDown={(e) => startLayerTrim(e, 'graphic', idx, 'left', st, en)}
                    className="absolute left-0 top-0 bottom-0 w-1.5 bg-white/40 hover:bg-white cursor-ew-resize opacity-0 group-hover:opacity-100"
                  />
                  <span className="text-[10px] font-medium truncate pointer-events-none">{g.name}</span>
                  <div
                    onPointerDown={(e) => startLayerTrim(e, 'graphic', idx, 'right', st, en)}
                    className="absolute right-0 top-0 bottom-0 w-1.5 bg-white/40 hover:bg-white cursor-ew-resize opacity-0 group-hover:opacity-100"
                  />
                </div>
              );
            })}
            {(spec.graphics || []).length === 0 && (
              <div className="h-full flex items-center px-2 text-[9px] text-neutral-500/70 italic">
                Add stickers from the left dock to animate overlays here
              </div>
            )}
          </div>

          {/* Track 3: Video Cuts & Clickable Transition Badges */}
          <div className="relative h-8 border-b border-black/5 dark:border-white/5" onPointerDown={startScrub}>
            {beatMarkers.map((b, idx) => (
              <div
                key={`cut-guide-${idx}`}
                style={{ left: `${Math.min(100, (b / totalDur) * 100)}%` }}
                className={`absolute top-0 bottom-0 w-px pointer-events-none ${
                  idx % 4 === 0 ? 'bg-amber-400/35' : 'bg-amber-400/15'
                }`}
              />
            ))}
            {(plan?.segments || []).map((seg, i) => {
              const leftPct = (seg.start / totalDur) * 100;
              const widthPct = Math.max(2, ((seg.end - seg.start) / totalDur) * 100);
              const colors = [
                'bg-emerald-500/25 border-emerald-400/50',
                'bg-teal-500/25 border-teal-400/50',
                'bg-sky-500/25 border-sky-400/50',
              ];
              return (
                <React.Fragment key={seg.index}>
                  <div
                    style={{ left: `${leftPct}%`, width: `${widthPct}%` }}
                    className={`absolute top-1 bottom-1 border-r px-1.5 flex items-center justify-between overflow-hidden rounded-sm ${colors[i % colors.length]}`}
                    title={`${seg.clip_name} (${seg.duration.toFixed(2)}s)`}
                  >
                    <span className="text-[10px] font-medium truncate">{seg.clip_name}</span>
                    <span className="text-[9px] font-mono opacity-75 shrink-0 ml-1">{seg.duration.toFixed(1)}s</span>
                  </div>
                  {i > 0 && (
                    <button
                      type="button"
                      onPointerDown={(e) => e.stopPropagation()}
                      onClick={(e) => {
                        e.stopPropagation();
                        onOpenCutsTab?.();
                      }}
                      style={{ left: `${leftPct}%` }}
                      className={`absolute top-1/2 -translate-x-1/2 -translate-y-1/2 z-15 w-4 h-4 rounded flex items-center justify-center border text-[9px] cursor-pointer transition-transform hover:scale-125 ${
                        spec.transitions.enabled
                          ? 'bg-neutral-900 border-indigo-400 text-indigo-300'
                          : 'bg-neutral-900/80 border-neutral-600 text-neutral-400'
                      }`}
                      title={
                        spec.transitions.enabled
                          ? `Transition: ${spec.transitions.transitions[0]?.type || 'dissolve'} (click to edit)`
                          : 'Click to enable cut transitions'
                      }
                    >
                      {spec.transitions.enabled ? <Zap className="w-2.5 h-2.5" /> : <Sparkles className="w-2.5 h-2.5" />}
                    </button>
                  )}
                </React.Fragment>
              );
            })}
          </div>

          {/* Track 4: Audio Beat Grid */}
          <div
            onPointerDown={startScrub}
            className={`relative h-6 cursor-ew-resize ${track ? 'bg-amber-500/10' : 'bg-transparent'}`}
          >
            {beatMarkers.map((b, idx) => (
              <div
                key={idx}
                style={{ left: `${Math.min(100, (b / totalDur) * 100)}%`, height: idx % 2 === 0 ? '70%' : '45%' }}
                className="absolute bottom-0.5 w-[2px] rounded-full bg-amber-400/75 pointer-events-none"
              />
            ))}
          </div>

          {/* Continuous CapCut Playhead Line */}
          <div
            style={{ left: `${playheadPct}%` }}
            className="absolute top-0 bottom-0 w-0.5 bg-white shadow-[0_0_8px_rgba(255,255,255,0.95)] z-30 pointer-events-none"
          >
            <div className="w-2.5 h-2.5 -translate-x-[4px] bg-white rotate-45 rounded-[1px]" />
          </div>
        </div>
      </div>
    </Card>
  );
};
