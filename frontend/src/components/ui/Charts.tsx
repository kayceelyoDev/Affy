import React, { useId, useMemo, useState } from 'react';
import { cn } from './index';

// ============================================================================
// 1. HatchedBarChart (Multi-bar grouped comparison with hatched baseline)
// ============================================================================
export interface HatchedBarChartDatum {
  label: string;
  current: number;
  previous?: number;
  hint?: string;
}

export interface HatchedBarChartProps {
  data: HatchedBarChartDatum[];
  height?: number;
  currentLabel?: string;
  previousLabel?: string;
  valueFormatter?: (v: number) => string;
  accentColor?: string;
  className?: string;
  emptyLabel?: string;
}

export const HatchedBarChart: React.FC<HatchedBarChartProps> = ({
  data,
  height = 220,
  currentLabel = 'Current',
  previousLabel = 'Previous',
  valueFormatter = (v) => v.toLocaleString(),
  accentColor,
  className,
  emptyLabel = 'No period data available yet.',
}) => {
  const patternId = useId().replace(/:/g, '');
  const [hoveredIdx, setHoveredIdx] = useState<number | null>(null);

  const hasPrevious = useMemo(
    () => data.some((d) => typeof d.previous === 'number' && !Number.isNaN(d.previous)),
    [data]
  );

  const maxVal = useMemo(() => {
    const vals = data.flatMap((d) => [
      Math.max(0, Number(d.current) || 0),
      Math.max(0, Number(d.previous) || 0),
    ]);
    const peak = Math.max(0, ...vals);
    return peak > 0 ? peak * 1.12 : 10;
  }, [data]);

  if (!data || data.length === 0) {
    return (
      <div
        className={cn(
          'flex items-center justify-center rounded-xl bg-[var(--well)]/60 text-xs text-neutral-500 dark:text-neutral-400',
          className
        )}
        style={{ height }}
      >
        {emptyLabel}
      </div>
    );
  }

  const svgWidth = 640;
  const svgHeight = height;
  const padLeft = 10;
  const padRight = 56;
  const padTop = 14;
  const padBottom = 28;
  const plotW = svgWidth - padLeft - padRight;
  const plotH = Math.max(60, svgHeight - padTop - padBottom);
  const groupW = plotW / data.length;
  const barGap = hasPrevious ? Math.min(6, groupW * 0.08) : 0;
  const singleBarW = hasPrevious
    ? Math.max(8, Math.min(26, (groupW * 0.64 - barGap) / 2))
    : Math.max(10, Math.min(34, groupW * 0.46));

  const ticks = [0, 0.5, 1];
  const hoveredDatum = hoveredIdx !== null ? data[hoveredIdx] : null;

  return (
    <div className={cn('relative w-full select-none', className)}>
      {/* Legend + Active Tooltip */}
      <div className="flex flex-wrap items-center justify-between gap-2 mb-2 text-[11px]">
        <div className="flex items-center gap-3 text-neutral-600 dark:text-neutral-300">
          <span className="inline-flex items-center gap-1.5 font-medium">
            <span
              className="w-2.5 h-2.5 rounded-[3px] inline-block bg-[var(--text-primary)]"
              style={accentColor ? { backgroundColor: accentColor } : undefined}
            />
            {currentLabel}
          </span>
          {hasPrevious && (
            <span className="inline-flex items-center gap-1.5 text-neutral-500 dark:text-neutral-400">
              <span
                className="w-2.5 h-2.5 rounded-[3px] inline-block border border-neutral-400/60"
                style={{
                  backgroundImage:
                    'repeating-linear-gradient(135deg, rgba(113,113,122,0.45) 0 2px, transparent 2px 4px)',
                }}
              />
              {previousLabel}
            </span>
          )}
        </div>
        {hoveredDatum && (
          <div className="inline-flex items-center gap-2 px-2.5 py-0.5 rounded-full bg-[var(--well)] hairline-border text-[11px] font-medium tabular-nums text-[var(--text-primary)]">
            <span className="font-semibold">{hoveredDatum.label}</span>
            <span>{valueFormatter(hoveredDatum.current)}</span>
            {typeof hoveredDatum.previous === 'number' && (
              <span className="text-neutral-500 dark:text-neutral-400">
                vs {valueFormatter(hoveredDatum.previous)}
              </span>
            )}
            {hoveredDatum.hint && (
              <span className="text-neutral-400 dark:text-neutral-500">· {hoveredDatum.hint}</span>
            )}
          </div>
        )}
      </div>

      <svg
        viewBox={`0 0 ${svgWidth} ${svgHeight}`}
        className="w-full h-auto overflow-visible"
        role="img"
        aria-label={`${currentLabel} comparison bar chart`}
      >
        <defs>
          <pattern
            id={patternId}
            width="6"
            height="6"
            patternTransform="rotate(45 0 0)"
            patternUnits="userSpaceOnUse"
          >
            <line
              x1="0"
              y1="0"
              x2="0"
              y2="6"
              stroke="currentColor"
              strokeWidth="2"
              className="text-neutral-400/55 dark:text-neutral-500/55"
            />
          </pattern>
        </defs>

        {/* Horizontal dashed gridlines & right-aligned Y-axis labels */}
        {ticks.map((ratio) => {
          const y = padTop + plotH * (1 - ratio);
          const tickValue = maxVal * ratio;
          return (
            <g key={ratio}>
              <line
                x1={padLeft}
                y1={y}
                x2={svgWidth - padRight}
                y2={y}
                stroke="currentColor"
                strokeDasharray={ratio === 0 ? undefined : '3 3'}
                className="text-black/[0.08] dark:text-white/[0.08]"
              />
              <text
                x={svgWidth - padRight + 8}
                y={y + 3.5}
                textAnchor="start"
                className="fill-neutral-400 dark:fill-neutral-500 text-[10px] tabular-nums"
              >
                {valueFormatter(Math.round(tickValue))}
              </text>
            </g>
          );
        })}

        {/* Grouped Bars */}
        {data.map((d, idx) => {
          const cx = padLeft + groupW * idx + groupW / 2;
          const currVal = Math.max(0, Number(d.current) || 0);
          const prevVal = Math.max(0, Number(d.previous) || 0);
          const currH = Math.max(currVal > 0 ? 3 : 0, (currVal / maxVal) * plotH);
          const prevH = Math.max(prevVal > 0 ? 3 : 0, (prevVal / maxVal) * plotH);

          const totalGroupBarW = hasPrevious ? singleBarW * 2 + barGap : singleBarW;
          const startX = cx - totalGroupBarW / 2;
          const prevX = startX;
          const currX = hasPrevious ? startX + singleBarW + barGap : startX;
          const isHovered = hoveredIdx === idx;

          return (
            <g
              key={`${d.label}-${idx}`}
              onMouseEnter={() => setHoveredIdx(idx)}
              onMouseLeave={() => setHoveredIdx(null)}
              className="cursor-pointer"
            >
              {/* Hover column backdrop */}
              <rect
                x={padLeft + groupW * idx + 2}
                y={padTop}
                width={Math.max(4, groupW - 4)}
                height={plotH}
                rx={6}
                className={cn(
                  'transition-opacity duration-150',
                  isHovered
                    ? 'fill-black/[0.035] dark:fill-white/[0.05] opacity-100'
                    : 'opacity-0'
                )}
              />

              {/* Hatched Previous / Baseline Bar */}
              {hasPrevious && (
                <rect
                  x={prevX}
                  y={padTop + plotH - prevH}
                  width={singleBarW}
                  height={prevH}
                  rx={4}
                  fill={`url(#${patternId})`}
                  stroke="currentColor"
                  strokeWidth={1}
                  className="text-neutral-400/55 dark:text-neutral-500/55"
                />
              )}

              {/* Solid Current Bar */}
              <rect
                x={currX}
                y={padTop + plotH - currH}
                width={singleBarW}
                height={currH}
                rx={4}
                fill={accentColor || 'var(--text-primary)'}
                className={cn(
                  'transition-opacity duration-150',
                  hoveredIdx !== null && !isHovered ? 'opacity-55' : 'opacity-100'
                )}
              />

              {/* X-Axis Label */}
              <text
                x={cx}
                y={svgHeight - 8}
                textAnchor="middle"
                className={cn(
                  'text-[10.5px] tabular-nums transition-colors',
                  isHovered
                    ? 'fill-[var(--text-primary)] font-semibold'
                    : 'fill-neutral-500 dark:fill-neutral-400'
                )}
              >
                {d.label}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
};

// ============================================================================
// 2. RadialArcGauge (180-degree tick-mark semicircular arc gauge)
// ============================================================================
export interface RadialArcGaugeProps {
  value: number;
  max?: number;
  label?: string;
  subtitle?: string;
  activeColor?: string;
  tickCount?: number;
  size?: number;
  className?: string;
}

export const RadialArcGauge: React.FC<RadialArcGaugeProps> = ({
  value,
  max = 100,
  label,
  subtitle,
  activeColor = '#10B981',
  tickCount = 34,
  size = 216,
  className,
}) => {
  const safeMax = max > 0 ? max : 100;
  const pct = Math.max(0, Math.min(100, (Number(value) / safeMax) * 100));
  const activeTicks = Math.round((pct / 100) * tickCount);
  const displayLabel = label ?? `${Math.round(pct)}%`;

  const w = size;
  const h = Math.round(size * 0.58);
  const cx = w / 2;
  const cy = h - 14;
  const outerR = w * 0.43;
  const innerR = outerR - 14;

  const ticks = Array.from({ length: tickCount }, (_, i) => {
    // Sweep from 180 deg (left) to 0 deg (right)
    const ratio = tickCount > 1 ? i / (tickCount - 1) : 0;
    const angle = Math.PI - ratio * Math.PI;
    const x1 = cx + innerR * Math.cos(angle);
    const y1 = cy - innerR * Math.sin(angle);
    const x2 = cx + outerR * Math.cos(angle);
    const y2 = cy - outerR * Math.sin(angle);
    const isActive = i < activeTicks;
    return { i, x1, y1, x2, y2, isActive };
  });

  return (
    <div className={cn('inline-flex flex-col items-center justify-center', className)}>
      <svg
        width={w}
        height={h}
        viewBox={`0 0 ${w} ${h}`}
        className="overflow-visible"
        role="img"
        aria-label={`${displayLabel}${subtitle ? ` ${subtitle}` : ''}`}
      >
        {ticks.map((t) => (
          <line
            key={t.i}
            x1={t.x1}
            y1={t.y1}
            x2={t.x2}
            y2={t.y2}
            stroke={t.isActive ? activeColor : 'currentColor'}
            strokeWidth={3}
            strokeLinecap="round"
            className={
              t.isActive
                ? 'transition-colors duration-300'
                : 'text-black/[0.11] dark:text-white/[0.12]'
            }
          />
        ))}
        <text
          x={cx}
          y={cy - 18}
          textAnchor="middle"
          className="fill-[var(--text-primary)] text-[26px] font-bold tracking-tight tabular-nums"
        >
          {displayLabel}
        </text>
        {subtitle && (
          <text
            x={cx}
            y={cy + 2}
            textAnchor="middle"
            className="fill-neutral-500 dark:fill-neutral-400 text-[11px]"
          >
            {subtitle}
          </text>
        )}
      </svg>
    </div>
  );
};

// ============================================================================
// 3. HorizontalBarChart (Supports positive & diverging +/- values)
// ============================================================================
export interface HorizontalBarDatum {
  label: string;
  value: number;
  secondaryLabel?: string;
  hint?: string;
  color?: string;
}

export interface HorizontalBarChartProps {
  data: HorizontalBarDatum[];
  valueFormatter?: (v: number) => string;
  diverging?: boolean;
  positiveColor?: string;
  negativeColor?: string;
  className?: string;
  emptyLabel?: string;
}

export const HorizontalBarChart: React.FC<HorizontalBarChartProps> = ({
  data,
  valueFormatter = (v) => v.toLocaleString(),
  diverging,
  positiveColor = '#10B981',
  negativeColor = '#F43F5E',
  className,
  emptyLabel = 'No items to rank yet.',
}) => {
  if (!data || data.length === 0) {
    return (
      <div
        className={cn(
          'py-8 text-center text-xs text-neutral-500 dark:text-neutral-400 rounded-xl bg-[var(--well)]/60',
          className
        )}
      >
        {emptyLabel}
      </div>
    );
  }

  const isDiverging =
    diverging ?? data.some((d) => Number(d.value) < 0);
  const maxAbs = Math.max(
    1,
    ...data.map((d) => Math.abs(Number(d.value) || 0))
  );

  return (
    <div className={cn('space-y-2.5', className)} role="list">
      {data.map((item, idx) => {
        const val = Number(item.value) || 0;
        const absPct = Math.min(100, (Math.abs(val) / maxAbs) * 100);
        const barColor =
          item.color || (val >= 0 ? positiveColor : negativeColor);

        return (
          <div
            key={`${item.label}-${idx}`}
            role="listitem"
            className="group space-y-1"
          >
            <div className="flex items-center justify-between gap-2 text-xs">
              <div className="flex items-center gap-2 min-w-0">
                <span className="font-medium text-[var(--text-primary)] truncate">
                  {item.label}
                </span>
                {item.secondaryLabel && (
                  <span className="text-[11px] text-neutral-400 dark:text-neutral-500 truncate">
                    {item.secondaryLabel}
                  </span>
                )}
              </div>
              <div className="flex items-center gap-2 shrink-0 tabular-nums">
                {item.hint && (
                  <span className="text-[10.5px] text-neutral-400 dark:text-neutral-500 hidden sm:inline">
                    {item.hint}
                  </span>
                )}
                <span
                  className={cn(
                    'font-semibold',
                    val < 0
                      ? 'text-rose-600 dark:text-rose-400'
                      : 'text-[var(--text-primary)]'
                  )}
                >
                  {valueFormatter(val)}
                </span>
              </div>
            </div>

            {isDiverging ? (
              <div className="relative h-2.5 rounded-full bg-[var(--well)] overflow-hidden flex items-center">
                {/* Center 0-axis line */}
                <div className="absolute left-1/2 top-0 bottom-0 w-px bg-neutral-400/50 z-10" />
                {val >= 0 ? (
                  <div
                    className="absolute left-1/2 h-full rounded-r-full transition-all duration-300"
                    style={{
                      width: `${absPct / 2}%`,
                      backgroundColor: barColor,
                    }}
                  />
                ) : (
                  <div
                    className="absolute right-1/2 h-full rounded-l-full transition-all duration-300"
                    style={{
                      width: `${absPct / 2}%`,
                      backgroundColor: barColor,
                    }}
                  />
                )}
              </div>
            ) : (
              <div className="h-2.5 rounded-full bg-[var(--well)] overflow-hidden">
                <div
                  className="h-full rounded-full transition-all duration-300"
                  style={{
                    width: `${Math.max(val > 0 ? 3 : 0, absPct)}%`,
                    backgroundColor: barColor,
                  }}
                />
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
};

// ============================================================================
// 4. StackedDistributionBar (Proportional bar + interactive legend pills)
// ============================================================================
export interface StackedSegment {
  id?: string;
  label: string;
  value: number;
  color: string;
  hint?: string;
}

export interface StackedDistributionBarProps {
  segments: StackedSegment[];
  valueFormatter?: (v: number) => string;
  height?: number;
  className?: string;
  emptyLabel?: string;
}

export const StackedDistributionBar: React.FC<StackedDistributionBarProps> = ({
  segments,
  valueFormatter = (v) => v.toLocaleString(),
  height = 12,
  className,
  emptyLabel = 'No distribution data yet.',
}) => {
  const [activeKey, setActiveKey] = useState<string | null>(null);

  const total = useMemo(
    () => segments.reduce((acc, s) => acc + Math.max(0, Number(s.value) || 0), 0),
    [segments]
  );

  if (!segments.length || total <= 0) {
    return (
      <div
        className={cn(
          'py-4 px-3 text-center text-xs text-neutral-500 dark:text-neutral-400 rounded-xl bg-[var(--well)]/60',
          className
        )}
      >
        {emptyLabel}
      </div>
    );
  }

  return (
    <div className={cn('space-y-3', className)}>
      {/* Segmented Track */}
      <div
        className="w-full rounded-full overflow-hidden bg-[var(--well)] flex gap-0.5 p-0.5"
        style={{ height: height + 4 }}
        role="img"
        aria-label="Distribution breakdown"
      >
        {segments.map((seg, idx) => {
          const val = Math.max(0, Number(seg.value) || 0);
          if (val <= 0) return null;
          const pct = (val / total) * 100;
          const key = seg.id || `${seg.label}-${idx}`;
          const dimmed = activeKey !== null && activeKey !== key;
          return (
            <div
              key={key}
              onMouseEnter={() => setActiveKey(key)}
              onMouseLeave={() => setActiveKey(null)}
              title={`${seg.label}: ${valueFormatter(val)} (${pct.toFixed(1)}%)`}
              className="h-full rounded-full transition-all duration-200 cursor-pointer"
              style={{
                width: `${Math.max(pct, 1.5)}%`,
                backgroundColor: seg.color,
                opacity: dimmed ? 0.35 : 1,
              }}
            />
          );
        })}
      </div>

      {/* Interactive Legend Pills */}
      <div className="flex flex-wrap items-center gap-2">
        {segments.map((seg, idx) => {
          const val = Math.max(0, Number(seg.value) || 0);
          const pct = total > 0 ? (val / total) * 100 : 0;
          const key = seg.id || `${seg.label}-${idx}`;
          const isActive = activeKey === key;
          return (
            <button
              key={key}
              type="button"
              onMouseEnter={() => setActiveKey(key)}
              onMouseLeave={() => setActiveKey(null)}
              onFocus={() => setActiveKey(key)}
              onBlur={() => setActiveKey(null)}
              className={cn(
                'inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] hairline-border transition-standard tabular-nums cursor-pointer',
                isActive
                  ? 'bg-[var(--raised)] shadow-sm text-[var(--text-primary)] font-semibold'
                  : 'bg-[var(--well)]/70 text-neutral-600 dark:text-neutral-300'
              )}
            >
              <span
                className="w-2 h-2 rounded-full shrink-0"
                style={{ backgroundColor: seg.color }}
              />
              <span>{seg.label}</span>
              <span className="text-neutral-400 dark:text-neutral-500">
                {pct.toFixed(0)}%
              </span>
              <span className="font-medium text-[var(--text-primary)]">
                {valueFormatter(val)}
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
};

// ============================================================================
// 5. Timeline24hStrip (00:00–24:00 strip for scheduled slots & cron markers)
// ============================================================================
export interface Timeline24hMarker {
  id?: string;
  hour: number;
  label: string;
  detail?: string;
  status?: 'scheduled' | 'done' | 'active' | 'warning' | 'muted';
}

export interface Timeline24hStripProps {
  markers: Timeline24hMarker[];
  currentHour?: number;
  currentTimeLabel?: string;
  timezoneLabel?: string;
  className?: string;
}

export const Timeline24hStrip: React.FC<Timeline24hStripProps> = ({
  markers,
  currentHour,
  currentTimeLabel,
  timezoneLabel,
  className,
}) => {
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const hourTicks = [0, 6, 12, 18, 24];

  const statusTone: Record<NonNullable<Timeline24hMarker['status']>, string> = {
    done: 'bg-emerald-500 ring-emerald-500/25',
    active: 'bg-sky-500 ring-sky-500/30',
    scheduled: 'bg-[var(--text-primary)] ring-neutral-500/20',
    warning: 'bg-amber-500 ring-amber-500/25',
    muted: 'bg-neutral-400 ring-neutral-400/20',
  };

  const activeMarker = useMemo(
    () => markers.find((m, i) => (m.id || `${m.label}-${i}`) === hoveredId) || null,
    [markers, hoveredId]
  );

  const clampedNowPct =
    typeof currentHour === 'number' && Number.isFinite(currentHour)
      ? Math.max(0, Math.min(100, (currentHour / 24) * 100))
      : null;

  return (
    <div className={cn('space-y-2', className)}>
      <div className="flex items-center justify-between gap-2 text-[11px] min-h-[20px]">
        <div className="text-neutral-500 dark:text-neutral-400 flex items-center gap-1.5">
          {timezoneLabel && <span className="font-medium">{timezoneLabel}</span>}
          {currentTimeLabel && (
            <span className="tabular-nums text-sky-600 dark:text-sky-400 font-medium">
              Now: {currentTimeLabel}
            </span>
          )}
        </div>
        {activeMarker ? (
          <div className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-[var(--well)] hairline-border text-[11px] font-medium text-[var(--text-primary)] tabular-nums">
            <span>{activeMarker.label}</span>
            {activeMarker.detail && (
              <span className="text-neutral-500 dark:text-neutral-400">
                · {activeMarker.detail}
              </span>
            )}
          </div>
        ) : (
          <span className="text-neutral-400 dark:text-neutral-500 tabular-nums">
            {markers.length} scheduled marker{markers.length === 1 ? '' : 's'}
          </span>
        )}
      </div>

      <div className="relative pt-2 pb-5 px-2 rounded-xl bg-[var(--well)]/75 hairline-border">
        {/* Track */}
        <div className="relative h-6 flex items-center">
          <div className="w-full h-1.5 rounded-full bg-black/[0.07] dark:bg-white/[0.08]" />

          {/* Current Local Time Indicator */}
          {clampedNowPct !== null && (
            <div
              className="absolute top-0 bottom-0 w-0.5 bg-sky-500 z-10 pointer-events-none"
              style={{ left: `${clampedNowPct}%` }}
              title={currentTimeLabel ? `Current time (${currentTimeLabel})` : 'Current time'}
            >
              <span className="absolute -top-1 -left-[3px] w-2 h-2 rounded-full bg-sky-500" />
            </div>
          )}

          {/* Markers */}
          {markers.map((marker, idx) => {
            const id = marker.id || `${marker.label}-${idx}`;
            const clampedHour = Math.max(0, Math.min(24, Number(marker.hour) || 0));
            const leftPct = (clampedHour / 24) * 100;
            const tone = statusTone[marker.status || 'scheduled'];
            return (
              <button
                key={id}
                type="button"
                onMouseEnter={() => setHoveredId(id)}
                onMouseLeave={() => setHoveredId(null)}
                onFocus={() => setHoveredId(id)}
                onBlur={() => setHoveredId(null)}
                aria-label={`${marker.label}${marker.detail ? ` (${marker.detail})` : ''}`}
                className={cn(
                  'absolute -translate-x-1/2 w-3.5 h-3.5 rounded-full ring-4 transition-transform hover:scale-125 focus-visible:scale-125 focus-visible:outline-none cursor-pointer z-20',
                  tone
                )}
                style={{ left: `${leftPct}%` }}
              />
            );
          })}
        </div>

        {/* Hour Axis Labels */}
        <div className="relative mt-1 h-3">
          {hourTicks.map((hr) => {
            const leftPct = (hr / 24) * 100;
            const translateClass =
              hr === 0 ? 'translate-x-0' : hr === 24 ? '-translate-x-full' : '-translate-x-1/2';
            return (
              <span
                key={hr}
                className={cn(
                  'absolute text-[10px] text-neutral-400 dark:text-neutral-500 tabular-nums',
                  translateClass
                )}
                style={{ left: `${leftPct}%` }}
              >
                {String(hr).padStart(2, '0')}:00
              </span>
            );
          })}
        </div>
      </div>
    </div>
  );
};
