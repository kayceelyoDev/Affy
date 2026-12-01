import React, { useMemo, useState } from 'react';
import { cn } from './index';

export interface ChartPoint {
  label: string;
  value: number;
  secondary?: string;
}

interface AreaPerformanceChartProps {
  data: ChartPoint[];
  valuePrefix?: string;
  valueSuffix?: string;
  seriesLabel?: string;
  accentColor?: 'sky' | 'emerald' | 'violet';
  height?: number;
  className?: string;
}

/**
 * Clean Apple + Notion smooth SVG area chart with interactive hover popover.
 */
export const AreaPerformanceChart: React.FC<AreaPerformanceChartProps> = ({
  data,
  valuePrefix = '',
  valueSuffix = '',
  seriesLabel = 'Value',
  accentColor = 'sky',
  height = 210,
  className,
}) => {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  const palette = {
    sky: { stroke: '#0EA5E9', fillStart: 'rgba(14, 165, 233, 0.20)', fillEnd: 'rgba(14, 165, 233, 0.0)' },
    emerald: { stroke: '#10B981', fillStart: 'rgba(16, 185, 129, 0.20)', fillEnd: 'rgba(16, 185, 129, 0.0)' },
    violet: { stroke: '#8B5CF6', fillStart: 'rgba(139, 92, 246, 0.20)', fillEnd: 'rgba(139, 92, 246, 0.0)' },
  }[accentColor];

  const { coords, pathD, areaD, yTicks, width, padLeft, padRight, padTop, padBottom } = useMemo(() => {
    const w = 680;
    const pl = 44;
    const pr = 16;
    const pt = 18;
    const pb = 28;
    const plotW = w - pl - pr;
    const plotH = height - pt - pb;

    const safeData = data.length >= 2 ? data : [
      { label: 'Start', value: 0 },
      { label: 'Today', value: data[0]?.value ?? 0 },
    ];

    const maxRaw = Math.max(...safeData.map((d) => d.value), 1);
    const maxVal = maxRaw <= 4 ? 4 : Math.ceil(maxRaw * 1.15);

    const pts = safeData.map((d, i) => {
      const x = pl + (i / Math.max(1, safeData.length - 1)) * plotW;
      const y = pt + plotH - (d.value / maxVal) * plotH;
      return { x, y, ...d };
    });

    const line = pts
      .map((p, idx) => `${idx === 0 ? 'M' : 'L'} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`)
      .join(' ');
    const area = `${line} L ${pts[pts.length - 1].x.toFixed(1)} ${(pt + plotH).toFixed(1)} L ${pts[0].x.toFixed(1)} ${(pt + plotH).toFixed(1)} Z`;

    const ticks = [0, 0.33, 0.66, 1].map((t) => ({
      val: Math.round(maxVal * t),
      y: pt + plotH - t * plotH,
    }));

    return {
      coords: pts,
      pathD: line,
      areaD: area,
      yTicks: ticks,
      width: w,
      padLeft: pl,
      padRight: pr,
      padTop: pt,
      padBottom: pb,
    };
  }, [data, height]);

  const activePoint = hoverIdx !== null ? coords[hoverIdx] : null;
  const gradId = `area-grad-${accentColor}`;

  const formatVal = (n: number) => {
    if (n >= 1000000) return `${valuePrefix}${(n / 1000000).toFixed(1)}M${valueSuffix}`;
    if (n >= 1000 && !valuePrefix) return `${(n / 1000).toFixed(1)}K${valueSuffix}`;
    return `${valuePrefix}${n.toLocaleString()}${valueSuffix}`;
  };

  return (
    <div className={cn('relative w-full select-none', className)}>
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="w-full h-auto overflow-visible"
        onMouseLeave={() => setHoverIdx(null)}
      >
        <defs>
          <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={palette.fillStart} />
            <stop offset="100%" stopColor={palette.fillEnd} />
          </linearGradient>
        </defs>

        {/* Horizontal Gridlines & Y Labels */}
        {yTicks.map((tick, i) => (
          <g key={i}>
            <line
              x1={padLeft}
              x2={width - padRight}
              y1={tick.y}
              y2={tick.y}
              stroke="currentColor"
              className="text-black/[0.05] dark:text-white/[0.06]"
              strokeWidth="1"
            />
            <text
              x={padLeft - 8}
              y={tick.y + 3.5}
              textAnchor="end"
              className="fill-neutral-400 dark:fill-neutral-500 text-[10px] font-medium tabular-nums"
            >
              {tick.val >= 1000 ? `${(tick.val / 1000).toFixed(tick.val % 1000 === 0 ? 0 : 1)}k` : tick.val}
            </text>
          </g>
        ))}

        {/* Highlight band on hover */}
        {activePoint && (
          <line
            x1={activePoint.x}
            x2={activePoint.x}
            y1={padTop}
            y2={height - padBottom}
            stroke={palette.stroke}
            strokeOpacity="0.35"
            strokeWidth="1"
            strokeDasharray="3 3"
          />
        )}

        {/* Area & Line */}
        <path d={areaD} fill={`url(#${gradId})`} />
        <path
          d={pathD}
          fill="none"
          stroke={palette.stroke}
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
        />

        {/* Points + X Labels + Invisible Hover Targets */}
        {coords.map((pt, i) => {
          const isHovered = hoverIdx === i;
          const showXLabel =
            coords.length <= 8 || i === 0 || i === coords.length - 1 || i % Math.ceil(coords.length / 6) === 0;
          return (
            <g key={i}>
              {showXLabel && (
                <text
                  x={pt.x}
                  y={height - 6}
                  textAnchor="middle"
                  className="fill-neutral-400 dark:fill-neutral-500 text-[10px] font-medium"
                >
                  {pt.label}
                </text>
              )}
              {isHovered && (
                <>
                  <circle cx={pt.x} cy={pt.y} r="7" fill={palette.stroke} fillOpacity="0.18" />
                  <circle cx={pt.x} cy={pt.y} r="3.5" fill="#FFFFFF" stroke={palette.stroke} strokeWidth="2" />
                </>
              )}
              <rect
                x={pt.x - Math.max(12, (width - padLeft - padRight) / Math.max(2, coords.length * 2))}
                y={padTop}
                width={Math.max(24, (width - padLeft - padRight) / Math.max(1, coords.length))}
                height={height - padTop - padBottom}
                fill="transparent"
                className="cursor-crosshair"
                onMouseEnter={() => setHoverIdx(i)}
                onClick={() => setHoverIdx(i)}
              />
            </g>
          );
        })}
      </svg>

      {/* Floating Apple-style Hover Popover */}
      {activePoint && (
        <div
          className="pointer-events-none absolute top-2 z-10 rounded-xl bg-white/95 dark:bg-[#1C1C22]/95 backdrop-blur-md hairline-border shadow-lg px-3 py-2 text-xs transition-all duration-100"
          style={{
            left: `${Math.min(72, Math.max(10, (activePoint.x / width) * 100))}%`,
          }}
        >
          <div className="text-[11px] font-medium text-neutral-500 dark:text-neutral-400">
            {activePoint.label}
          </div>
          <div className="font-semibold text-sky-600 dark:text-sky-400 tabular-nums">
            {seriesLabel}: {formatVal(activePoint.value)}
          </div>
          {activePoint.secondary && (
            <div className="text-[10px] text-neutral-400 mt-0.5">{activePoint.secondary}</div>
          )}
        </div>
      )}
    </div>
  );
};
