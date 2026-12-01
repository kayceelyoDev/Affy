import React from 'react';
import { Link, useInRouterContext } from 'react-router-dom';
import { clsx } from 'clsx';
import { twMerge } from 'tailwind-merge';
import { X, AlertTriangle, Loader2, RefreshCw, CheckCircle2, ChevronRight, HelpCircle } from 'lucide-react';

export function cn(...inputs: any[]) {
  return twMerge(clsx(inputs));
}

// --- BUTTON ---
export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: 'primary' | 'secondary' | 'ghost' | 'destructive';
  size?: 'sm' | 'md' | 'lg';
}

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant = 'primary', size = 'md', ...props }, ref) => {
    const base =
      'inline-flex items-center justify-center font-medium rounded-control transition-standard active:scale-[0.98] disabled:opacity-40 disabled:cursor-not-allowed select-none cursor-pointer whitespace-nowrap focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/60 focus-visible:ring-offset-1';

    const variants = {
      primary:
        'bg-[var(--btn-bg)] text-[var(--btn-text)] hover:opacity-90 shadow-sm',
      secondary:
        'hairline-border bg-[var(--raised)] text-[var(--text-primary)] hover:bg-neutral-50 dark:hover:bg-white/[0.06] shadow-[0_1px_2px_rgba(20,20,22,0.04)]',
      ghost:
        'bg-transparent text-neutral-600 dark:text-neutral-300 hover:bg-black/[0.04] dark:hover:bg-white/[0.06] hover:text-neutral-950 dark:hover:text-white',
      destructive: 'bg-red-600 text-white hover:bg-red-700 shadow-sm',
    };

    const sizes = {
      sm: 'text-xs px-3 py-1.5 h-8 gap-1.5',
      md: 'text-xs sm:text-sm px-3.5 py-2 h-9 gap-2',
      lg: 'text-sm sm:text-base px-5 py-2.5 h-11 gap-2.5',
    };

    return (
      <button
        ref={ref}
        className={cn(base, variants[variant], sizes[size], className)}
        {...props}
      />
    );
  }
);

// --- CARD ---
export const Card: React.FC<React.HTMLAttributes<HTMLDivElement>> = ({
  className,
  children,
  ...props
}) => {
  return (
    <div
      className={cn(
        'rounded-card hairline-border bg-[var(--raised)] p-4 sm:p-5 shadow-apple transition-standard',
        className
      )}
      {...props}
    >
      {children}
    </div>
  );
};

// --- HERO SUMMARY BAND ---
export const HeroSummaryBand: React.FC<React.HTMLAttributes<HTMLDivElement>> = ({
  className,
  children,
  ...props
}) => {
  return (
    <div
      className={cn(
        'bg-[var(--hero-band)] hairline-border rounded-2xl p-5 sm:p-6 shadow-apple transition-standard',
        className
      )}
      {...props}
    >
      {children}
    </div>
  );
};

// --- GROUP HEADER ---
export interface GroupHeaderProps {
  title: React.ReactNode;
  count?: number | string;
  subtitle?: React.ReactNode;
  icon?: React.ReactNode;
  action?: React.ReactNode;
  actions?: React.ReactNode;
  className?: string;
}

export const GroupHeader: React.FC<GroupHeaderProps> = ({
  title,
  count,
  subtitle,
  icon,
  action,
  actions,
  className,
}) => {
  const rightSlot = actions ?? action;
  return (
    <div className={cn('flex items-center justify-between gap-3', className)}>
      <div className="min-w-0">
        <div className="flex items-center gap-2">
          {icon && (
            <span className="text-neutral-500 dark:text-neutral-400 shrink-0">{icon}</span>
          )}
          <h3 className="text-xs sm:text-[13px] font-semibold uppercase tracking-wider text-neutral-700 dark:text-neutral-200 truncate">
            {title}
          </h3>
          {count !== undefined && (
            <span className="inline-flex items-center justify-center px-2 py-0.5 rounded-full text-[11px] font-semibold tabular-nums bg-[var(--well)] text-neutral-700 dark:text-neutral-200 hairline-border">
              {count}
            </span>
          )}
        </div>
        {subtitle && (
          <p className="text-[11px] text-neutral-500 dark:text-neutral-400 mt-0.5 truncate">
            {subtitle}
          </p>
        )}
      </div>
      {rightSlot && <div className="flex items-center gap-2 shrink-0">{rightSlot}</div>}
    </div>
  );
};

// --- PAGE CONTAINER ---
export const PageContainer: React.FC<{
  children: React.ReactNode;
  size?: 'default' | 'wide' | 'narrow';
  className?: string;
}> = ({ children, size = 'default', className }) => {
  const widths = {
    narrow: 'max-w-5xl',
    default: 'max-w-[1380px]',
    wide: 'max-w-[1600px]',
  };
  return (
    <div className={cn(widths[size], 'mx-auto w-full space-y-6', className)}>
      {children}
    </div>
  );
};

// --- SECTION HEADER ---
export const SectionHeader: React.FC<{
  title: React.ReactNode;
  subtitle?: React.ReactNode;
  icon?: React.ReactNode;
  badge?: React.ReactNode;
  actions?: React.ReactNode;
  className?: string;
}> = ({ title, subtitle, icon, badge, actions, className }) => (
  <div
    className={cn(
      'flex flex-col sm:flex-row sm:items-center justify-between gap-2.5',
      className
    )}
  >
    <div className="min-w-0 space-y-0.5">
      <div className="flex items-center gap-2 flex-wrap">
        {icon && (
          <div className="w-7 h-7 rounded-lg bg-neutral-100/90 dark:bg-white/[0.07] hairline-border flex items-center justify-center text-neutral-700 dark:text-neutral-200 shrink-0">
            {icon}
          </div>
        )}
        <h2 className="text-sm sm:text-[15px] font-semibold tracking-tight text-neutral-950 dark:text-white">
          {title}
        </h2>
        {badge}
      </div>
      {subtitle && (
        <p className="text-xs text-neutral-500 dark:text-neutral-400 leading-relaxed">
          {subtitle}
        </p>
      )}
    </div>
    {actions && (
      <div className="flex flex-wrap items-center gap-2 shrink-0 sm:justify-end">
        {actions}
      </div>
    )}
  </div>
);

// --- SECTION GROUP ---
export const SectionGroup: React.FC<{
  title?: React.ReactNode;
  subtitle?: React.ReactNode;
  icon?: React.ReactNode;
  badge?: React.ReactNode;
  actions?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
}> = ({ title, subtitle, icon, badge, actions, children, className }) => (
  <section className={cn('space-y-3.5', className)}>
    {(title || actions) && (
      <SectionHeader
        title={title}
        subtitle={subtitle}
        icon={icon}
        badge={badge}
        actions={actions}
      />
    )}
    {children}
  </section>
);

// --- FILTER TOOLBAR ---
export const FilterToolbar: React.FC<{
  children: React.ReactNode;
  className?: string;
}> = ({ children, className }) => (
  <div
    className={cn(
      'flex flex-col lg:flex-row lg:items-center justify-between gap-2.5 p-3 rounded-2xl bg-white dark:bg-[#15151B] hairline-border shadow-apple',
      className
    )}
  >
    {children}
  </div>
);

// --- PIPELINE STEPPER ---
export interface PipelineStepItem {
  id: string;
  step: number;
  label: string;
  metric: string;
  status: 'done' | 'active' | 'pending' | 'warn';
  href: string;
}

export const PipelineStepper: React.FC<{
  steps: PipelineStepItem[];
  className?: string;
}> = ({ steps, className }) => {
  const inRouter = useInRouterContext();
  const statusStyles: Record<PipelineStepItem['status'], string> = {
    done: 'bg-emerald-500/12 text-emerald-700 dark:text-emerald-300 border-emerald-500/25',
    active: 'bg-sky-500/12 text-sky-700 dark:text-sky-300 border-sky-500/25',
    warn: 'bg-amber-500/12 text-amber-700 dark:text-amber-300 border-amber-500/25',
    pending: 'bg-neutral-100 dark:bg-white/[0.06] text-neutral-500 dark:text-neutral-400 border-black/[0.06] dark:border-white/[0.08]',
  };

  return (
    <div className={cn('grid grid-cols-2 lg:grid-cols-4 gap-2.5 sm:gap-3', className)}>
      {steps.map((s) => {
        const inner = (
          <div className="group flex items-center justify-between gap-2.5 p-3 rounded-2xl bg-white dark:bg-[#15151B] hairline-border shadow-apple hover:shadow-apple-hover transition-standard">
            <div className="flex items-center gap-2.5 min-w-0">
              <span
                className={cn(
                  'w-7 h-7 rounded-xl border text-xs font-semibold flex items-center justify-center shrink-0 tabular-nums',
                  statusStyles[s.status]
                )}
              >
                {s.status === 'done' ? <CheckCircle2 className="w-3.5 h-3.5" /> : s.step}
              </span>
              <div className="min-w-0">
                <div className="text-[11px] font-medium text-neutral-500 dark:text-neutral-400 truncate">
                  {s.label}
                </div>
                <div className="text-xs sm:text-[13px] font-semibold text-neutral-950 dark:text-white tabular-nums truncate">
                  {s.metric}
                </div>
              </div>
            </div>
            <ChevronRight className="w-3.5 h-3.5 text-neutral-300 dark:text-neutral-600 group-hover:text-neutral-600 dark:group-hover:text-neutral-300 transition-colors shrink-0" />
          </div>
        );

        return inRouter ? (
          <Link key={s.id} to={s.href} className="block min-w-0">
            {inner}
          </Link>
        ) : (
          <a key={s.id} href={s.href} className="block min-w-0">
            {inner}
          </a>
        );
      })}
    </div>
  );
};

// --- PAGE HEADER (Responsive Apple + Notion Header) ---
export interface PageHeaderProps {
  title: React.ReactNode;
  subtitle?: React.ReactNode;
  icon?: React.ReactNode;
  actions?: React.ReactNode;
  badge?: React.ReactNode;
  className?: string;
}

export const PageHeader: React.FC<PageHeaderProps> = ({
  title,
  subtitle,
  icon,
  actions,
  badge,
  className,
}) => {
  return (
    <div
      className={cn(
        'flex flex-col lg:flex-row lg:items-center justify-between gap-3.5 pb-1',
        className
      )}
    >
      <div className="min-w-0 space-y-1">
        <div className="flex items-center gap-2.5 flex-wrap">
          {icon && (
            <div className="w-8 h-8 rounded-xl bg-[var(--raised)] hairline-border shadow-sm flex items-center justify-center text-neutral-700 dark:text-neutral-200 shrink-0">
              {icon}
            </div>
          )}
          <h1 className="text-lg sm:text-xl font-semibold tracking-tight text-neutral-950 dark:text-white truncate">
            {title}
          </h1>
          {badge}
        </div>
        {subtitle && (
          <p className="text-xs sm:text-[13px] text-neutral-500 dark:text-neutral-400 leading-relaxed max-w-2xl">
            {subtitle}
          </p>
        )}
      </div>
      {actions && (
        <div className="flex flex-wrap items-center gap-2 w-full lg:w-auto lg:justify-end">
          {actions}
        </div>
      )}
    </div>
  );
};

// --- STAT CARD (Inspired by Image 2 / Apple + Notion KPI Tile) ---
export interface StatCardProps {
  label: string;
  value: React.ReactNode;
  icon?: React.ReactNode;
  tone?: 'orange' | 'sky' | 'emerald' | 'violet' | 'amber' | 'neutral';
  delta?: React.ReactNode;
  deltaTone?: 'positive' | 'warning' | 'negative' | 'neutral';
  subtitle?: React.ReactNode;
  onClick?: () => void;
  className?: string;
}

export const StatCard: React.FC<StatCardProps> = ({
  label,
  value,
  icon,
  tone = 'neutral',
  delta,
  deltaTone = 'positive',
  subtitle,
  onClick,
  className,
}) => {
  const iconTones = {
    orange: 'bg-orange-50 text-orange-500 dark:bg-orange-500/15 dark:text-orange-400',
    sky: 'bg-sky-50 text-sky-500 dark:bg-sky-500/15 dark:text-sky-400',
    emerald: 'bg-emerald-50 text-emerald-600 dark:bg-emerald-500/15 dark:text-emerald-400',
    violet: 'bg-violet-50 text-violet-500 dark:bg-violet-500/15 dark:text-violet-400',
    amber: 'bg-amber-50 text-amber-600 dark:bg-amber-500/15 dark:text-amber-400',
    neutral: 'bg-neutral-100 text-neutral-600 dark:bg-white/10 dark:text-neutral-300',
  };

  const deltaTones = {
    positive: 'bg-emerald-50 text-emerald-600 dark:bg-emerald-500/15 dark:text-emerald-400',
    warning: 'bg-amber-50 text-amber-600 dark:bg-amber-500/15 dark:text-amber-400',
    negative: 'bg-rose-50 text-rose-600 dark:bg-rose-500/15 dark:text-rose-400',
    neutral: 'bg-neutral-100 text-neutral-600 dark:bg-white/10 dark:text-neutral-300',
  };

  return (
    <Card
      onClick={onClick}
      className={cn(
        'p-3.5 sm:p-4 flex flex-col justify-between gap-2.5 hover:shadow-apple-hover',
        onClick && 'cursor-pointer',
        className
      )}
    >
      <div className="flex items-center justify-between gap-2">
        {icon ? (
          <div
            className={cn(
              'w-8 h-8 rounded-xl flex items-center justify-center shrink-0',
              iconTones[tone]
            )}
          >
            {icon}
          </div>
        ) : (
          <span />
        )}
        {delta && (
          <span
            className={cn(
              'inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium tabular-nums shrink-0',
              deltaTones[deltaTone]
            )}
          >
            {delta}
          </span>
        )}
      </div>

      <div className="space-y-0.5 min-w-0">
        <div className="text-[11px] sm:text-xs font-medium text-neutral-500 dark:text-neutral-400 truncate">
          {label}
        </div>
        <div className="text-xl sm:text-2xl font-semibold tracking-tight text-neutral-950 dark:text-white tabular-nums truncate">
          {value}
        </div>
        {subtitle && (
          <div className="text-[11px] text-neutral-400 dark:text-neutral-500 truncate pt-0.5">
            {subtitle}
          </div>
        )}
      </div>
    </Card>
  );
};

// --- EMPTY STATE ---
export const EmptyState: React.FC<{
  icon?: React.ReactNode;
  title: string;
  description?: string;
  action?: React.ReactNode;
  className?: string;
}> = ({ icon, title, description, action, className }) => (
  <div className={cn('py-10 px-4 text-center flex flex-col items-center justify-center gap-2.5', className)}>
    {icon && (
      <div className="w-11 h-11 rounded-2xl bg-neutral-100 dark:bg-white/[0.06] flex items-center justify-center text-neutral-400 dark:text-neutral-500 mb-1">
        {icon}
      </div>
    )}
    <h3 className="text-sm font-semibold text-neutral-800 dark:text-neutral-100">{title}</h3>
    {description && (
      <p className="text-xs text-neutral-500 dark:text-neutral-400 max-w-sm leading-relaxed">
        {description}
      </p>
    )}
    {action && <div className="pt-1.5">{action}</div>}
  </div>
);

// --- INPUT ---
export const Input = React.forwardRef<HTMLInputElement, React.InputHTMLAttributes<HTMLInputElement>>(
  ({ className, ...props }, ref) => {
    return (
      <input
        ref={ref}
        className={cn(
          'w-full h-9 px-3 text-xs sm:text-sm rounded-xl hairline-border bg-[var(--raised)] text-[var(--text-primary)] placeholder:text-neutral-400 dark:placeholder:text-neutral-500 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/60 transition-standard',
          className
        )}
        {...props}
      />
    );
  }
);
Input.displayName = 'Input';

// --- SELECT ---
export interface SelectProps extends React.SelectHTMLAttributes<HTMLSelectElement> {
  label?: string;
  hint?: string;
  error?: string;
}

export const Select = React.forwardRef<HTMLSelectElement, SelectProps>(
  ({ className, label, hint, error, id, children, ...props }, ref) => {
    const autoId = React.useId();
    const selectId = id || autoId;
    const descId = error ? `${selectId}-error` : hint ? `${selectId}-hint` : undefined;
    return (
      <div className="space-y-1">
        {label && (
          <label
            htmlFor={selectId}
            className="block text-xs font-medium text-neutral-600 dark:text-neutral-300"
          >
            {label}
          </label>
        )}
        <select
          ref={ref}
          id={selectId}
          aria-invalid={Boolean(error) || undefined}
          aria-describedby={descId}
          className={cn(
            'w-full h-9 px-3 text-xs sm:text-sm rounded-xl hairline-border bg-[var(--raised)] text-[var(--text-primary)] focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/60 transition-standard disabled:opacity-50 disabled:cursor-not-allowed',
            error && 'border-rose-500/70 focus-visible:ring-rose-500/60',
            className
          )}
          {...props}
        >
          {children}
        </select>
        {error ? (
          <p id={`${selectId}-error`} className="text-[11px] text-rose-600 dark:text-rose-400">
            {error}
          </p>
        ) : hint ? (
          <p id={`${selectId}-hint`} className="text-[11px] text-neutral-500 dark:text-neutral-400">
            {hint}
          </p>
        ) : null}
      </div>
    );
  }
);
Select.displayName = 'Select';

// --- TEXTAREA ---
export interface TextareaProps extends React.TextareaHTMLAttributes<HTMLTextAreaElement> {
  label?: string;
  hint?: string;
  error?: string;
}

export const Textarea = React.forwardRef<HTMLTextAreaElement, TextareaProps>(
  ({ className, label, hint, error, id, ...props }, ref) => {
    const autoId = React.useId();
    const areaId = id || autoId;
    const descId = error ? `${areaId}-error` : hint ? `${areaId}-hint` : undefined;
    return (
      <div className="space-y-1">
        {label && (
          <label
            htmlFor={areaId}
            className="block text-xs font-medium text-neutral-600 dark:text-neutral-300"
          >
            {label}
          </label>
        )}
        <textarea
          ref={ref}
          id={areaId}
          aria-invalid={Boolean(error) || undefined}
          aria-describedby={descId}
          className={cn(
            'w-full min-h-[84px] px-3 py-2 text-xs sm:text-sm rounded-xl hairline-border bg-[var(--raised)] text-[var(--text-primary)] placeholder:text-neutral-400 dark:placeholder:text-neutral-500 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/60 transition-standard disabled:opacity-50 disabled:cursor-not-allowed',
            error && 'border-rose-500/70 focus-visible:ring-rose-500/60',
            className
          )}
          {...props}
        />
        {error ? (
          <p id={`${areaId}-error`} className="text-[11px] text-rose-600 dark:text-rose-400">
            {error}
          </p>
        ) : hint ? (
          <p id={`${areaId}-hint`} className="text-[11px] text-neutral-500 dark:text-neutral-400">
            {hint}
          </p>
        ) : null}
      </div>
    );
  }
);
Textarea.displayName = 'Textarea';

// --- APPLE SWITCH ---
export const Switch: React.FC<{
  checked: boolean;
  onChange: (checked: boolean) => void;
  disabled?: boolean;
  label?: string;
}> = ({ checked, onChange, disabled, label }) => (
  <button
    type="button"
    role="switch"
    aria-checked={checked}
    aria-label={label}
    disabled={disabled}
    onClick={() => onChange(!checked)}
    className={cn(
      'relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/60 focus-visible:ring-offset-1 disabled:opacity-40 disabled:cursor-not-allowed',
      checked ? 'bg-emerald-500' : 'bg-neutral-300 dark:bg-neutral-700'
    )}
  >
    <span
      className={cn(
        'pointer-events-none inline-block h-4 w-4 transform rounded-full bg-white shadow-sm ring-0 transition duration-200 ease-in-out',
        checked ? 'translate-x-4' : 'translate-x-0'
      )}
    />
  </button>
);

// --- STATUS DOT ---
export interface StatusDotProps {
  status: 'active' | 'warning' | 'error' | 'idle';
  grayscale?: boolean;
  label?: string;
}

export const StatusDot: React.FC<StatusDotProps> = ({ status, grayscale = false, label }) => {
  const colors = {
    active: grayscale ? 'bg-neutral-400' : 'bg-emerald-500',
    warning: grayscale ? 'bg-neutral-400' : 'bg-amber-500',
    error: grayscale ? 'bg-neutral-400' : 'bg-rose-500',
    idle: 'bg-neutral-400',
  };

  return (
    <span className="inline-flex items-center gap-2">
      <span className={cn('w-1.5 h-1.5 rounded-full inline-block', colors[status])} />
      {label && (
        <span className="text-xs font-medium uppercase tracking-wider text-neutral-400">{label}</span>
      )}
    </span>
  );
};

// --- BADGE ---
export interface BadgeProps extends React.HTMLAttributes<HTMLSpanElement> {
  variant?: 'default' | 'secondary' | 'outline' | 'warning' | 'destructive' | 'neutral' | 'success' | 'info';
}

export const Badge: React.FC<BadgeProps> = ({
  children,
  variant = 'default',
  className,
  ...props
}) => {
  const variants = {
    default: 'bg-neutral-900 text-white border-transparent dark:bg-white dark:text-neutral-950',
    secondary:
      'bg-neutral-100/90 dark:bg-white/[0.07] text-neutral-700 dark:text-neutral-200 border-black/[0.05] dark:border-white/[0.08]',
    outline:
      'border border-neutral-200 dark:border-neutral-700 text-neutral-600 dark:text-neutral-300 bg-transparent',
    warning:
      'bg-amber-50 text-amber-700 border-amber-200/80 dark:bg-amber-500/15 dark:text-amber-300 dark:border-amber-500/25',
    destructive:
      'bg-rose-50 text-rose-700 border-rose-200/80 dark:bg-rose-500/15 dark:text-rose-300 dark:border-rose-500/25',
    neutral:
      'bg-neutral-100 text-neutral-600 border-neutral-200/70 dark:bg-neutral-800/80 dark:text-neutral-300 dark:border-neutral-700/70',
    success:
      'bg-emerald-50 text-emerald-700 border-emerald-200/80 dark:bg-emerald-500/15 dark:text-emerald-300 dark:border-emerald-500/25',
    info:
      'bg-sky-50 text-sky-700 border-sky-200/80 dark:bg-sky-500/15 dark:text-sky-300 dark:border-sky-500/25',
  };

  return (
    <span
      className={cn(
        'inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium border whitespace-nowrap',
        variants[variant],
        className
      )}
      {...props}
    >
      {children}
    </span>
  );
};

// --- TABLE ---
export const Table: React.FC<React.TableHTMLAttributes<HTMLTableElement>> = ({
  className,
  children,
  ...props
}) => {
  return (
    <table className={cn('w-full border-collapse text-left', className)} {...props}>
      {children}
    </table>
  );
};

// --- SKELETON ---
export const Skeleton: React.FC<{ className?: string }> = ({ className }) => (
  <div className={cn('animate-pulse rounded-control bg-black/[0.05] dark:bg-white/10', className)} />
);

// --- TOAST ---
export interface ToastItem {
  id: number;
  message: string;
  tone?: 'info' | 'success' | 'error';
}

export function useToast() {
  const [toasts, setToasts] = React.useState<ToastItem[]>([]);
  const push = React.useCallback((message: string, tone: ToastItem['tone'] = 'info') => {
    const id = Date.now() + Math.floor(Math.random() * 1000);
    setToasts((prev) => [...prev.slice(-3), { id, message, tone }]);
    window.setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 3800);
  }, []);
  const dismiss = React.useCallback((id: number) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);
  return { toasts, push, dismiss };
}

export const ToastContainer: React.FC<{ toasts: ToastItem[]; onDismiss: (id: number) => void }> = ({
  toasts,
  onDismiss,
}) => {
  if (!toasts.length) return null;
  return (
    <div className="fixed bottom-16 md:bottom-5 right-3 sm:right-5 z-50 flex flex-col gap-2 max-w-sm">
      {toasts.map((t) => (
        <div
          key={t.id}
          onClick={() => onDismiss(t.id)}
          className={cn(
            'cursor-pointer rounded-xl px-3.5 py-2.5 text-xs font-medium shadow-xl border backdrop-blur-md transition-standard',
            t.tone === 'error'
              ? 'bg-rose-600/95 text-white border-rose-500'
              : t.tone === 'success'
                ? 'bg-emerald-600/95 text-white border-emerald-500'
                : 'bg-neutral-900/95 text-white border-neutral-700'
          )}
        >
          {t.message}
        </div>
      ))}
    </div>
  );
};

// --- MODAL ---
export const Modal: React.FC<{
  open: boolean;
  onClose: () => void;
  title?: string;
  children: React.ReactNode;
  className?: string;
}> = ({ open, onClose, title, children, className }) => {
  React.useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  if (!open) return null;
  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={title || 'Dialog'}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm p-2.5 sm:p-4 overflow-y-auto"
      onClick={onClose}
    >
      <div
        className={cn(
          'w-full max-w-2xl rounded-2xl hairline-border bg-[var(--raised)] p-4 sm:p-5 shadow-2xl max-h-[92vh] overflow-y-auto my-auto',
          className
        )}
        onClick={(e) => e.stopPropagation()}
      >
        {title && (
          <div className="flex items-center justify-between mb-4 pb-3 border-b border-black/[0.06] dark:border-white/[0.08]">
            <h3 className="text-sm font-semibold text-neutral-900 dark:text-white">{title}</h3>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close modal"
              className="p-1.5 rounded-lg text-neutral-400 hover:text-neutral-900 dark:hover:text-white hover:bg-black/5 dark:hover:bg-white/10 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/60"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        )}
        {children}
      </div>
    </div>
  );
};

// --- DRAWER ---
export const Drawer: React.FC<{
  open: boolean;
  onClose: () => void;
  title?: string;
  children: React.ReactNode;
  widthClass?: string;
}> = ({ open, onClose, title, children, widthClass = 'max-w-lg' }) => {
  React.useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  if (!open) return null;
  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={title || 'Drawer'}
      className="fixed inset-0 z-50 flex justify-end bg-black/45 backdrop-blur-sm"
      onClick={onClose}
    >
      <div
        className={cn(
          'w-full h-full bg-[var(--raised)] border-l border-black/[0.08] dark:border-white/[0.08] p-4 sm:p-5 overflow-y-auto shadow-2xl flex flex-col',
          widthClass
        )}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between mb-4 pb-3 border-b border-black/[0.06] dark:border-white/[0.08]">
          <h3 className="text-sm font-semibold truncate pr-4 text-neutral-900 dark:text-white">{title}</h3>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close drawer"
            className="inline-flex items-center gap-1 text-xs px-2.5 py-1 rounded-lg text-neutral-500 hover:text-neutral-900 dark:hover:text-white hover:bg-black/5 dark:hover:bg-white/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/60"
          >
            <X className="w-3.5 h-3.5" />
            <span>Close</span>
          </button>
        </div>
        <div className="flex-1 min-h-0">{children}</div>
      </div>
    </div>
  );
};

// --- TABS (Image 2 Notion/Apple Pill Switcher) ---
export interface TabItem {
  id: string;
  label: string;
  badge?: string | number;
}

export const Tabs: React.FC<{
  items: TabItem[];
  value: string;
  onChange: (id: string) => void;
  className?: string;
}> = ({ items, value, onChange, className }) => (
  <div
    className={cn(
      'inline-flex items-center gap-1 rounded-xl p-1 bg-neutral-100/85 dark:bg-white/[0.05] hairline-border overflow-x-auto max-w-full',
      className
    )}
  >
    {items.map((item) => {
      const active = item.id === value;
      return (
        <button
          key={item.id}
          type="button"
          onClick={() => onChange(item.id)}
          className={cn(
            'px-3 py-1 rounded-lg text-xs font-medium transition-standard inline-flex items-center gap-1.5 cursor-pointer whitespace-nowrap focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/60',
            active
              ? 'bg-[var(--raised)] text-neutral-950 shadow-sm dark:bg-white/15 dark:text-white font-semibold'
              : 'text-neutral-500 dark:text-neutral-400 hover:text-neutral-900 dark:hover:text-white'
          )}
        >
          <span>{item.label}</span>
          {item.badge !== undefined && (
            <span
              className={cn(
                'text-[10px] px-1.5 py-0.2 rounded-full tabular-nums',
                active
                  ? 'bg-neutral-100 dark:bg-white/15 text-neutral-700 dark:text-neutral-200'
                  : 'bg-black/[0.06] dark:bg-white/10'
              )}
            >
              {item.badge}
            </span>
          )}
        </button>
      );
    })}
  </div>
);

// --- SLIDER ---
export const Slider: React.FC<{
  label?: string;
  value: number;
  min: number;
  max: number;
  step?: number;
  suffix?: string;
  onChange: (v: number) => void;
}> = ({ label, value, min, max, step = 1, suffix = '', onChange }) => (
  <label className="block space-y-1">
    {label && (
      <div className="flex items-center justify-between text-[11px] text-neutral-500">
        <span>{label}</span>
        <span className="font-mono text-current tabular-nums">
          {value}
          {suffix}
        </span>
      </div>
    )}
    <input
      type="range"
      min={min}
      max={max}
      step={step}
      value={value}
      onChange={(e) => onChange(Number(e.target.value))}
      className="w-full accent-sky-500 cursor-pointer"
    />
  </label>
);

// --- ERROR BANNER ---
export const ErrorBanner: React.FC<{
  error: string | null | undefined;
  title?: string;
  onRetry?: () => void;
  onDismiss?: () => void;
  className?: string;
}> = ({ error, title = 'Something went wrong', onRetry, onDismiss, className }) => {
  if (!error) return null;
  return (
    <div
      role="alert"
      className={cn(
        'flex flex-col sm:flex-row sm:items-center justify-between gap-3 p-3.5 rounded-card border border-rose-500/25 bg-rose-50/90 dark:bg-rose-500/10 text-rose-800 dark:text-rose-200 text-xs',
        className
      )}
    >
      <div className="flex items-start gap-2.5 min-w-0">
        <AlertTriangle className="w-4 h-4 text-rose-600 dark:text-rose-400 shrink-0 mt-0.5" />
        <div className="min-w-0">
          <div className="font-semibold text-rose-900 dark:text-rose-100">{title}</div>
          <div className="text-rose-700 dark:text-rose-300 break-words mt-0.5">{error}</div>
        </div>
      </div>
      <div className="flex items-center gap-2 shrink-0">
        {onRetry && (
          <Button variant="secondary" size="sm" onClick={onRetry}>
            <RefreshCw className="w-3 h-3" /> Retry
          </Button>
        )}
        {onDismiss && (
          <button
            type="button"
            onClick={onDismiss}
            aria-label="Dismiss error"
            className="p-1 rounded-md hover:bg-rose-500/15 text-rose-600 dark:text-rose-300 cursor-pointer"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        )}
      </div>
    </div>
  );
};

// --- LOADING STATE ---
export const LoadingState: React.FC<{
  label?: string;
  compact?: boolean;
  className?: string;
}> = ({ label = 'Loading...', compact = false, className }) => (
  <div
    className={cn(
      'flex items-center justify-center gap-2.5 text-neutral-500 dark:text-neutral-400 text-xs',
      compact ? 'py-4' : 'py-10',
      className
    )}
  >
    <Loader2 className="w-4 h-4 animate-spin text-sky-500 shrink-0" />
    <span>{label}</span>
  </div>
);

// --- CONFIRM DIALOG ---
export interface ConfirmDialogProps {
  open: boolean;
  onClose: () => void;
  onConfirm: () => void | Promise<void>;
  title: string;
  description?: React.ReactNode;
  confirmPhrase?: string;
  confirmLabel?: string;
  cancelLabel?: string;
  variant?: 'danger' | 'primary';
  loading?: boolean;
}

export const ConfirmDialog: React.FC<ConfirmDialogProps> = ({
  open,
  onClose,
  onConfirm,
  title,
  description,
  confirmPhrase,
  confirmLabel = 'Confirm',
  cancelLabel = 'Cancel',
  variant = 'primary',
  loading = false,
}) => {
  const [typed, setTyped] = React.useState('');
  const titleId = React.useId();
  const descId = React.useId();

  React.useEffect(() => {
    if (!open) {
      setTyped('');
      return;
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !loading) onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, loading, onClose]);

  if (!open) return null;

  const phraseRequired = Boolean(confirmPhrase && confirmPhrase.trim().length > 0);
  const phraseMatches = !phraseRequired || typed.trim() === confirmPhrase?.trim();

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby={titleId}
      aria-describedby={description ? descId : undefined}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm p-3 sm:p-4"
      onClick={() => {
        if (!loading) onClose();
      }}
    >
      <div
        className="w-full max-w-md rounded-2xl hairline-border bg-[var(--raised)] p-5 shadow-2xl space-y-4"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start gap-3">
          {variant === 'danger' && (
            <div className="w-9 h-9 rounded-xl bg-rose-500/10 border border-rose-500/20 flex items-center justify-center text-rose-600 dark:text-rose-400 shrink-0 mt-0.5">
              <AlertTriangle className="w-4 h-4" />
            </div>
          )}
          <div className="min-w-0 flex-1 space-y-1">
            <h3 id={titleId} className="text-sm font-semibold text-neutral-950 dark:text-white">
              {title}
            </h3>
            {description && (
              <div id={descId} className="text-xs text-neutral-600 dark:text-neutral-300 leading-relaxed">
                {description}
              </div>
            )}
          </div>
        </div>

        {phraseRequired && (
          <div className="space-y-1.5 pt-1">
            <label className="block text-[11px] font-medium text-neutral-600 dark:text-neutral-300">
              Type <span className="font-mono font-semibold text-rose-600 dark:text-rose-400">{confirmPhrase}</span> to confirm
            </label>
            <Input
              autoFocus
              value={typed}
              onChange={(e) => setTyped(e.target.value)}
              placeholder={confirmPhrase}
              disabled={loading}
              className="font-mono"
            />
          </div>
        )}

        <div className="flex items-center justify-end gap-2 pt-2 hairline-t">
          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={onClose}
            disabled={loading}
          >
            {cancelLabel}
          </Button>
          <Button
            type="button"
            variant={variant === 'danger' ? 'destructive' : 'primary'}
            size="sm"
            onClick={() => onConfirm()}
            disabled={loading || !phraseMatches}
          >
            {loading && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
            {confirmLabel}
          </Button>
        </div>
      </div>
    </div>
  );
};

// --- PAGE GUIDE BANNER (Plain-English Dismissible Contextual Help) ---
export interface PageGuideBannerProps {
  storageKey: string;
  title: string;
  summary: string;
  steps?: string[];
  action?: React.ReactNode;
  className?: string;
}

export const PageGuideBanner: React.FC<PageGuideBannerProps> = ({
  storageKey,
  title,
  summary,
  steps,
  action,
  className,
}) => {
  const fullKey = `autopilot_guide_${storageKey}`;
  const [dismissed, setDismissed] = React.useState<boolean>(() => {
    try {
      if (typeof window !== 'undefined' && typeof localStorage !== 'undefined') {
        return localStorage.getItem(fullKey) === 'dismissed';
      }
      return false;
    } catch {
      return false;
    }
  });

  const toggle = (nextDismissed: boolean) => {
    setDismissed(nextDismissed);
    try {
      if (typeof localStorage !== 'undefined') {
        if (nextDismissed) {
          localStorage.setItem(fullKey, 'dismissed');
        } else {
          localStorage.removeItem(fullKey);
        }
      }
    } catch {}
  };

  if (dismissed) {
    return (
      <div className={cn('flex justify-end -mt-2', className)}>
        <button
          type="button"
          onClick={() => toggle(false)}
          className="inline-flex items-center gap-1.5 text-[11px] font-medium text-neutral-500 hover:text-neutral-900 dark:text-neutral-400 dark:hover:text-white px-2.5 py-1 rounded-full hairline-border bg-[var(--raised)] transition-standard cursor-pointer"
        >
          <HelpCircle className="w-3 h-3 text-sky-500" />
          <span>Show page guide</span>
        </button>
      </div>
    );
  }

  return (
    <div
      className={cn(
        'rounded-2xl hairline-border bg-[var(--hero-band)]/90 px-4 py-3.5 shadow-sm transition-standard',
        className
      )}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-start gap-2.5 min-w-0">
          <div className="w-7 h-7 rounded-xl bg-sky-500/12 border border-sky-500/25 text-sky-600 dark:text-sky-400 flex items-center justify-center shrink-0 mt-0.5">
            <HelpCircle className="w-3.5 h-3.5" />
          </div>
          <div className="min-w-0 space-y-1.5">
            <div className="text-xs font-semibold text-neutral-900 dark:text-white">
              {title}
            </div>
            <p className="text-xs text-neutral-600 dark:text-neutral-300 leading-relaxed">
              {summary}
            </p>
            {steps && steps.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                {steps.map((step, idx) => (
                  <span
                    key={idx}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-medium bg-[var(--raised)] hairline-border text-neutral-700 dark:text-neutral-200"
                  >
                    <span className="w-4 h-4 rounded-full bg-sky-500/15 text-sky-600 dark:text-sky-400 text-[10px] font-semibold inline-flex items-center justify-center tabular-nums">
                      {idx + 1}
                    </span>
                    <span>{step}</span>
                  </span>
                ))}
              </div>
            )}
          </div>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          {action}
          <button
            type="button"
            onClick={() => toggle(true)}
            className="p-1.5 rounded-lg text-neutral-400 hover:text-neutral-800 dark:hover:text-white hover:bg-black/[0.05] dark:hover:bg-white/[0.08] transition-standard cursor-pointer"
            title="Hide page guide"
            aria-label="Hide page guide"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>
    </div>
  );
};
