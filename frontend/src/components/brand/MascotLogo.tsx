import React from 'react';
import { cn } from '../ui';

interface MascotLogoProps {
  size?: number;
  withWordmark?: boolean;
  subtitle?: string;
  className?: string;
}

/**
 * Minimalist monoline owl mascot logo inspired by Notion/Apple ink illustrations.
 * Adapts automatically between light and dark themes.
 */
export const MascotLogo: React.FC<MascotLogoProps> = ({
  size = 28,
  withWordmark = false,
  subtitle,
  className,
}) => {
  return (
    <div className={cn('inline-flex items-center gap-2.5 select-none', className)}>
      <div
        className="relative flex items-center justify-center rounded-xl bg-white dark:bg-[#18181B] border border-black/10 dark:border-white/15 shadow-sm shrink-0"
        style={{ width: size + 6, height: size + 6 }}
      >
        <svg
          width={size}
          height={size}
          viewBox="0 0 64 64"
          fill="none"
          aria-hidden="true"
          className="text-neutral-900 dark:text-neutral-100"
        >
          {/* Ground shadow */}
          <ellipse cx="32" cy="52" rx="13" ry="2.2" fill="currentColor" opacity="0.85" />
          {/* Owl body */}
          <path
            d="M21 24C21 17.8 25.9 13.5 32 13.5C38.1 13.5 43 17.8 43 24V38.5C43 44.5 38.2 49 32 49C25.8 49 21 44.5 21 38.5V24Z"
            fill="currentColor"
            fillOpacity="0.04"
            stroke="currentColor"
            strokeWidth="2.8"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          {/* Ear tufts */}
          <path
            d="M22.5 19.5L19.5 14.5L25.5 16"
            stroke="currentColor"
            strokeWidth="2.6"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          <path
            d="M41.5 19.5L44.5 14.5L38.5 16"
            stroke="currentColor"
            strokeWidth="2.6"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          {/* Wings */}
          <path
            d="M21 29.5C17.2 31.5 16.5 37.5 20.5 41"
            stroke="currentColor"
            strokeWidth="2.6"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          <path
            d="M43 29.5C46.8 31.5 47.5 37.5 43.5 41"
            stroke="currentColor"
            strokeWidth="2.6"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          {/* Happy closed eyes */}
          <path
            d="M25.5 24.5C26 26.3 28.5 26.3 29 24.5"
            stroke="currentColor"
            strokeWidth="2.6"
            strokeLinecap="round"
          />
          <path
            d="M35 24.5C35.5 26.3 38 26.3 38.5 24.5"
            stroke="currentColor"
            strokeWidth="2.6"
            strokeLinecap="round"
          />
          {/* Beak */}
          <path
            d="M30.2 27.5L32 30.2L33.8 27.5Z"
            fill="currentColor"
            stroke="currentColor"
            strokeWidth="1.5"
            strokeLinejoin="round"
          />
          {/* Belly feather details */}
          <path
            d="M29 38.5C29.5 39.5 30.5 39.5 31 38.5"
            stroke="currentColor"
            strokeWidth="2.2"
            strokeLinecap="round"
          />
          <path
            d="M33 38.5C33.5 39.5 34.5 39.5 35 38.5"
            stroke="currentColor"
            strokeWidth="2.2"
            strokeLinecap="round"
          />
          {/* Feet */}
          <path
            d="M27.5 48.5V51M36.5 48.5V51"
            stroke="currentColor"
            strokeWidth="2.6"
            strokeLinecap="round"
          />
        </svg>
      </div>

      {withWordmark && (
        <div className="flex flex-col leading-none">
          <span className="text-[15px] font-semibold tracking-tight text-neutral-950 dark:text-white">
            autopilot
          </span>
          {subtitle && (
            <span className="text-[10px] font-medium text-neutral-400 dark:text-neutral-500 mt-0.5">
              {subtitle}
            </span>
          )}
        </div>
      )}
    </div>
  );
};
