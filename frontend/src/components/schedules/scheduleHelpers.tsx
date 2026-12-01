import React, { useEffect, useState } from 'react';
import { Input } from '../ui';

export type SettingPrimitive = string | number | boolean;

export interface NumberFieldProps {
  value: number;
  onChange: (next: number) => void;
  min?: number;
  max?: number;
  fallback?: number;
  pad2?: boolean;
  className?: string;
  placeholder?: string;
  ariaLabel?: string;
  disabled?: boolean;
}

/**
 * Controlled numeric input that keeps raw digits while focused so users can freely
 * delete `0` or type multi-digit numbers without premature `01` / `0` snapping.
 */
export const NumberField: React.FC<NumberFieldProps> = ({
  value,
  onChange,
  min,
  max,
  fallback,
  pad2 = false,
  className,
  placeholder,
  ariaLabel,
  disabled,
}) => {
  const formatOut = (n: number) => {
    const safe = Number.isFinite(n) ? n : fallback ?? min ?? 0;
    return pad2 ? String(safe).padStart(2, '0') : String(safe);
  };

  const [focused, setFocused] = useState(false);
  const [draft, setDraft] = useState<string>(() => formatOut(value));

  useEffect(() => {
    if (!focused) {
      setDraft(formatOut(value));
    }
  }, [value, focused, pad2]);

  const clampVal = (n: number): number => {
    let out = n;
    if (min !== undefined && out < min) out = min;
    if (max !== undefined && out > max) out = max;
    return out;
  };

  return (
    <Input
      type="text"
      inputMode="numeric"
      aria-label={ariaLabel}
      placeholder={placeholder}
      disabled={disabled}
      value={draft}
      onFocus={(e) => {
        setFocused(true);
        e.currentTarget.select();
      }}
      onChange={(e) => {
        const raw = e.target.value.replace(/[^\d]/g, '');
        setDraft(raw);
        if (raw === '') return;
        const parsed = parseInt(raw, 10);
        if (!Number.isFinite(parsed)) return;
        const withinMin = min === undefined || parsed >= min;
        const withinMax = max === undefined || parsed <= max;
        if (withinMin && withinMax) {
          onChange(parsed);
        }
      }}
      onBlur={() => {
        setFocused(false);
        const rawNum = draft === '' ? fallback ?? min ?? 0 : parseInt(draft, 10);
        const clamped = clampVal(Number.isFinite(rawNum) ? rawNum : fallback ?? min ?? 0);
        onChange(clamped);
        setDraft(formatOut(clamped));
      }}
      className={className}
    />
  );
};

const WEEKDAY_NAMES = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];

export function formatClock12h(hour: number, minute: number): string {
  const h24 = ((Math.trunc(hour) % 24) + 24) % 24;
  const mm = String(((Math.trunc(minute) % 60) + 60) % 60).padStart(2, '0');
  const period = h24 >= 12 ? 'PM' : 'AM';
  const h12 = h24 % 12 === 0 ? 12 : h24 % 12;
  return `${h12}:${mm} ${period}`;
}

export function describeCronReadable(expr: string): string {
  const parts = expr.trim().split(/\s+/);
  if (parts.length !== 5) return 'Invalid cron (needs 5 fields)';
  const [min, hour, dom, mon, dow] = parts;

  if (min.startsWith('*/') && hour === '*' && dom === '*' && mon === '*' && dow === '*') {
    const n = Number(min.slice(2));
    if (Number.isFinite(n) && n > 0) return `Every ${n} minute${n === 1 ? '' : 's'}`;
  }
  if (/^\d+$/.test(min) && hour === '*' && dom === '*' && mon === '*' && dow === '*') {
    return `Every hour at :${min.padStart(2, '0')}`;
  }
  if (/^\d+$/.test(min) && /^\d+$/.test(hour) && dom === '*' && mon === '*' && dow === '*') {
    return `Daily at ${formatClock12h(Number(hour), Number(min))}`;
  }
  if (/^\d+$/.test(min) && /^\d+$/.test(hour) && dom === '*' && mon === '*' && /^[0-6]$/.test(dow)) {
    const dayName = WEEKDAY_NAMES[Number(dow)] || `Day ${dow}`;
    return `Every ${dayName} at ${formatClock12h(Number(hour), Number(min))}`;
  }
  return `Custom (${expr})`;
}

export interface SettingMeta {
  label: string;
  hint: string;
  min?: number;
  max?: number;
  unit?: string;
}

export const SETTING_META: Record<string, SettingMeta> = {
  safe_mode_skip_missed: {
    label: 'Skip Missed Windows (Safe Mode)',
    hint: 'Automatically skip expired runs/slots once older than the grace buffer.',
  },
  missed_grace_minutes: {
    label: 'Missed Grace Buffer',
    hint: 'Minutes after scheduled time a delayed run or post is still allowed to fire.',
    min: 1,
    max: 120,
    unit: 'min',
  },
  min_post_spacing_minutes: {
    label: 'Min Post Spacing',
    hint: 'Minimum cooldown between Zernio TikTok posts to prevent burst uploads.',
    min: 0,
    max: 240,
    unit: 'min',
  },
  max_posts_per_tick: {
    label: 'Max Posts per Check',
    hint: 'Maximum due posts published in a single 2-minute dispatcher tick.',
    min: 1,
    max: 10,
  },
  daily_post_cap: {
    label: 'Daily Post Cap (24h)',
    hint: 'Hard ceiling on automated Zernio posts per rolling 24-hour window.',
    min: 1,
    max: 50,
  },
  auto_edit_upcoming_slots: {
    label: 'Auto-Edit Before Slot',
    hint: 'Automatically render upcoming unrendered slots ahead of their scheduled time.',
  },
  auto_edit_lead_minutes: {
    label: 'Auto-Edit Lead Time',
    hint: 'How many minutes before a slot time FFmpeg rendering begins.',
    min: 5,
    max: 240,
    unit: 'min',
  },
  slots_per_day: {
    label: 'Daily Video Slots',
    hint: 'Number of video slots generated each day when custom times are not set.',
    min: 1,
    max: 15,
  },
  discovery_slots: {
    label: 'Zero-Sales Discovery Slots',
    hint: 'Slots reserved to test newer products with zero recent affiliate orders.',
    min: 0,
    max: 10,
  },
  avoid_consecutive_days: {
    label: 'Rotate Products Daily',
    hint: 'Avoid scheduling the exact same product back-to-back across consecutive days.',
  },
  auto_approve: {
    label: 'Auto-Approve Plan',
    hint: 'Approve newly generated daily slots automatically so renders can start.',
  },
  prioritize_top_gmv: {
    label: 'Prioritize Top GMV Winners',
    hint: 'Give higher slot weight to products generating top recent commission.',
  },
  max_renders_per_run: {
    label: 'Max Renders per Run',
    hint: 'Maximum FFmpeg render jobs queued per pipeline run.',
    min: 1,
    max: 15,
  },
  default_style_id: {
    label: 'Default Render Style',
    hint: 'Template applied when a slot does not specify its own style.',
  },
  auto_sync_beat: {
    label: 'Beat-Sync Cuts to Music',
    hint: 'Align clip cuts to detected music beats when style supports beat sync.',
  },
  random_music_fallback: {
    label: 'Random Music Fallback',
    hint: 'Pick another library track if the style track or BPM filter finds no match.',
  },
  publish_mode: {
    label: 'Publisher Delivery Mode',
    hint: 'Queue, schedule exact slot times, or save uploads as drafts.',
  },
  batch_limit: {
    label: 'Batch Limit per Run',
    hint: 'Maximum items processed in a single scheduled sync or publish run.',
    min: 1,
    max: 100,
  },
  require_fingerprint: {
    label: 'Require Unique Caption ID',
    hint: 'Attach a hidden attribution code to track post-level TikTok conversions.',
  },
  notify_telegram: {
    label: 'Telegram Notifications',
    hint: 'Send status summaries and alerts for this job to Telegram.',
  },
  always_remind: {
    label: 'Always Send Reminder',
    hint: 'Send reminder even if daily order screenshots were already uploaded.',
  },
  include_pending_slots: {
    label: 'Include Pending Slots Count',
    hint: 'Show remaining unrendered/unposted slots inside the nightly pulse message.',
  },
  lookback_days: {
    label: 'Lookback Window',
    hint: 'How many past days of orders or post metrics to inspect per run.',
    min: 1,
    max: 90,
    unit: 'days',
  },
  auto_reconcile: {
    label: 'Auto-Link Orders to Posts',
    hint: 'Automatically match imported TikTok orders back to products and posts.',
  },
  update_hook_bandit: {
    label: 'Update Hook Scores',
    hint: 'Feed post views and orders back into winning hook recommendations.',
  },
  include_ai_recommendations: {
    label: 'AI Strategy Summary',
    hint: 'Include weekly product and hook insights in the Sunday report.',
  },
  retention_days: {
    label: 'Temp File Retention',
    hint: 'Delete preview and temporary render files older than this many days.',
    min: 1,
    max: 90,
    unit: 'days',
  },
  clean_preview_cache: {
    label: 'Clean Preview Cache',
    hint: 'Include expired Style Studio draft previews during cleanup.',
  },
  dry_run: {
    label: 'Dry Run Only',
    hint: 'Scan and report matching files without deleting anything on disk.',
  },
  max_files_per_sync: {
    label: 'Max Files per Sync',
    hint: 'Limit new Drive files downloaded per 5-minute sync cycle.',
    min: 1,
    max: 100,
  },
  dedupe_sha256: {
    label: 'Deduplicate by File Hash',
    hint: 'Skip downloading clips whose SHA-256 hash already exists locally.',
  },
  auto_generate_thumbs: {
    label: 'Generate Clip Thumbnails',
    hint: 'Create JPEG preview thumbnails automatically for newly synced clips.',
  },
  auto_parse_captions: {
    label: 'Auto-Parse Uploaded Files',
    hint: 'Run OCR / spreadsheet extraction immediately on inbox files.',
  },
  retry_on_failure: {
    label: 'Retry on Error',
    hint: 'Automatically retry transient failures before sending an error alert.',
  },
  max_retries: {
    label: 'Max Retries',
    hint: 'How many extra retry attempts to run when Retry on Error is enabled.',
    min: 0,
    max: 5,
  },
  timeout_minutes: {
    label: 'Execution Timeout',
    hint: 'Abort a stalled job if it takes longer than this duration.',
    min: 1,
    max: 120,
    unit: 'min',
  },
  channel: {
    label: 'Release Channel',
    hint: 'Select stable or nightly update channel for tool checks.',
  },
  verify_binary: {
    label: 'Verify Downloader Binary',
    hint: 'Check that yt-dlp responds cleanly on container startup/schedule.',
  },
};

export function getSettingMeta(key: string): SettingMeta {
  if (SETTING_META[key]) return SETTING_META[key];
  const label = key
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (c) => c.toUpperCase());
  return { label, hint: `Custom parameter (${key}).` };
}

export function formatCompactSettingBadges(
  settings: Record<string, SettingPrimitive>
): { key: string; label: string; value: string }[] {
  const priorityOrder = [
    'missed_grace_minutes',
    'min_post_spacing_minutes',
    'daily_post_cap',
    'auto_edit_lead_minutes',
    'slots_per_day',
    'max_renders_per_run',
    'default_style_id',
    'batch_limit',
    'lookback_days',
    'retention_days',
    'timeout_minutes',
    'notify_telegram',
  ];

  const entries = Object.entries(settings || {}).filter(([k, v]) => {
    if (v === false && ['always_remind', 'retry_on_failure', 'dry_run'].includes(k)) return false;
    if (k === 'max_retries' && Number(v) === 0 && !settings.retry_on_failure) return false;
    if (k === 'safe_mode_skip_missed' && v === true) return false;
    return true;
  });

  entries.sort(([a], [b]) => {
    const ia = priorityOrder.indexOf(a);
    const ib = priorityOrder.indexOf(b);
    return (ia === -1 ? 999 : ia) - (ib === -1 ? 999 : ib);
  });

  return entries.slice(0, 3).map(([k, v]) => {
    const meta = getSettingMeta(k);
    let displayVal: string;
    if (typeof v === 'boolean') {
      displayVal = v ? 'On' : 'Off';
    } else if (meta.unit) {
      displayVal = `${v} ${meta.unit}`;
    } else {
      displayVal = String(v);
    }
    return { key: k, label: meta.label, value: displayVal };
  });
}

export const JOB_PLAIN_DESCRIPTIONS: Record<string, string> = {
  upload_reminder_daily: 'Checks if daily order screenshots were uploaded and sends a Telegram reminder if missing.',
  nightly_orders_sync: 'Reconciles pending order spreadsheets and links sales back to products and posts.',
  nightly_reminder: 'Sends an end-of-day GMV, commission, and pending slot recap to Telegram.',
  upload_reminder_weekly_xlsx: 'Weekly reminder to export and upload last week’s official TikTok Affiliate Orders XLSX.',
  daily_planner: 'Scores top winners plus zero-sales discovery items to generate today’s posting schedule.',
  video_render_pipeline: 'Queues FFmpeg beat-synced video edits with AI SEO hooks for today’s approved slots.',
  buffer_poster_sync: 'Pushes rendered videos to Buffer Queue or queues them in your Zernio schedule.',
  app_slot_dispatcher: 'Pre-renders upcoming slots ahead of time and posts due videos to TikTok via Zernio (skips missed windows).',
  zernio_live_metrics_sync: 'Refreshes live TikTok views and engagement stats from Zernio every 15 minutes.',
  media_cleanup: 'Removes expired draft previews and old temporary render files to keep disk usage healthy.',
  metrics_sync: 'Pulls daily TikTok post metrics from Zernio or Buffer to update scorecards and hook points.',
  weekly_report: 'Compiles Sunday weekly GMV growth, winning hooks, low-clip warnings, and automatic backup snapshots.',
  ingest_check: 'Watches the inbox folder for newly dropped order files and processes them automatically.',
  drive_sync: 'Downloads new raw product clips from your account Google Drive folder and skips duplicates.',
  ytdlp_update: 'Verifies that the audio downloader binary is installed and responsive.',
};
