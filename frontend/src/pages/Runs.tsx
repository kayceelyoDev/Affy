import React, { useState, useEffect, useRef } from 'react';
import {
  PlayCircle,
  RefreshCw,
  Terminal,
  ArrowRight,
  Layers,
  X,
  Play,
} from 'lucide-react';
import {
  Button,
  Card,
  Badge,
  Table,
  PageHeader,
  PageContainer,
  SectionGroup,
  PageGuideBanner,
  EmptyState,
  ErrorBanner,
  LoadingState,
  useToast,
  ToastContainer,
} from '../components/ui';
import { api } from '../api/client';

interface LogItem {
  id?: number;
  timestamp: string;
  level: string;
  message: string;
}

interface RunItem {
  id: string;
  job_name: string;
  trigger_type: string;
  status: string;
  started_at: string;
  completed_at?: string;
  error_message?: string;
  logs?: LogItem[];
}

export const RunsPage: React.FC = () => {
  const [runs, setRuns] = useState<RunItem[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [isChainRunning, setIsChainRunning] = useState(false);
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [liveLogs, setLiveLogs] = useState<LogItem[]>([]);
  const terminalEndRef = useRef<HTMLDivElement>(null);
  const eventSourceRef = useRef<EventSource | null>(null);
  const toast = useToast();

  const formatUtcTime = (iso?: string | null) => {
    if (!iso) return '—';
    const normalized = iso.endsWith('Z') || /[+-]\d{2}:\d{2}$/.test(iso) ? iso : `${iso}Z`;
    const d = new Date(normalized);
    return Number.isNaN(d.getTime()) ? iso : d.toLocaleTimeString();
  };

  const fetchRuns = async () => {
    setIsLoading(true);
    try {
      const data = await api.get<RunItem[]>('/api/runs?limit=50');
      setRuns(data || []);
      setError(null);
    } catch (e: any) {
      setError(`Failed to load runs: ${e?.message || 'Unknown error'}`);
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    fetchRuns();
    const interval = setInterval(fetchRuns, 10000);
    return () => clearInterval(interval);
  }, []);

  const runChain = async () => {
    setIsChainRunning(true);
    setError(null);
    toast.push('Running Autonomous Pipeline Chain...', 'info');
    try {
      const data = await api.post<any>('/api/schedules/chain');
      if (data && data.run_id) {
        openLogs(data.run_id);
      }
      if (data && data.ok === false) {
        const msg = data.error || data.summary || 'Pipeline chain failed';
        setError(msg);
        toast.push(msg, 'error');
      } else {
        toast.push(data?.summary || 'Pipeline chain completed.', 'success');
      }
      await fetchRuns();
    } catch (e: any) {
      const msg = `Failed to trigger chain: ${e?.message || 'Unknown error'}`;
      setError(msg);
      toast.push(msg, 'error');
    } finally {
      setIsChainRunning(false);
    }
  };

  const openLogs = (runId: string) => {
    setActiveRunId(runId);
    setLiveLogs([]);

    if (eventSourceRef.current) {
      eventSourceRef.current.close();
    }

    const es = new EventSource(`/api/runs/${runId}/logs/stream`);
    eventSourceRef.current = es;

    es.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data);
        if (data._type === 'DONE') {
          fetchRuns();
          es.close();
        } else if (data.message) {
          setLiveLogs((prev) => [...prev, data]);
        }
      } catch (err) {
        // Heartbeat or raw string
      }
    };

    es.onerror = () => {
      es.close();
    };
  };

  const closeLogs = () => {
    if (eventSourceRef.current) {
      eventSourceRef.current.close();
    }
    setActiveRunId(null);
  };

  useEffect(() => {
    if (activeRunId) {
      terminalEndRef.current?.scrollIntoView({ behavior: 'smooth' });
    }
  }, [liveLogs, activeRunId]);

  const formatJobName = (name: string) => {
    return name
      .replace(/_/g, ' ')
      .replace(/\b\w/g, (c) => c.toUpperCase());
  };

  return (
    <PageContainer>
      {/* Header */}
      <PageHeader
        title="Pipeline & Runs"
        subtitle="Real-time background execution queue, worker telemetry, and live SSE streaming logs."
        icon={<PlayCircle className="w-5 h-5 text-sky-500" />}
        actions={
          <div className="flex items-center gap-2 w-full sm:w-auto">
            <Button
              onClick={runChain}
              disabled={isChainRunning}
              size="sm"
              className="gap-1.5 flex-1 sm:flex-initial"
            >
              <Play className={`w-3.5 h-3.5 fill-current ${isChainRunning ? 'animate-spin' : ''}`} />
              Run as Chain
            </Button>
            <Button onClick={fetchRuns} variant="secondary" size="sm" className="gap-1.5 flex-1 sm:flex-initial">
              <RefreshCw className={`w-3.5 h-3.5 ${isLoading ? 'animate-spin' : ''}`} />
              Refresh
            </Button>
          </div>
        }
      />

      <PageGuideBanner
        storageKey="runs"
        title="Inspect background cron jobs & live logs"
        summary="Every scheduled or manual job creates a run record here. Click Inspect on any failed or completed row to read step-by-step worker logs."
      />

      <ErrorBanner error={error} onRetry={fetchRuns} onDismiss={() => setError(null)} />

      {/* Chain Info Banner */}
      <SectionGroup title="Autonomous Chain Pipeline">
      <Card className="p-4 bg-gradient-to-r from-sky-500/[0.04] via-transparent to-violet-500/[0.04]">
        <div className="flex flex-col md:flex-row items-start md:items-center justify-between gap-3">
          <div className="space-y-1">
            <span className="text-xs uppercase tracking-wider text-neutral-500 font-semibold flex items-center gap-1.5">
              <Layers className="w-3.5 h-3.5 text-sky-500" /> Autonomous Chain Pipeline
            </span>
            <p className="text-xs text-neutral-600 dark:text-neutral-400">
              One-click autonomous flow: Storage Sync <ArrowRight className="inline w-3 h-3" /> Daily Brain Planner <ArrowRight className="inline w-3 h-3" /> Auto-Edit Render <ArrowRight className="inline w-3 h-3" /> Buffer Schedule.
            </p>
          </div>
          <Badge variant="outline" className="font-mono text-[11px]">
            6 Slots Daily Quota
          </Badge>
        </div>
      </Card>
      </SectionGroup>

      {/* Runs Card */}
      <SectionGroup
        title="Execution History & Live Telemetry"
        subtitle="Inspect background job states or stream live worker SSE logs."
      >
      {isLoading && runs.length === 0 ? (
        <LoadingState label="Loading pipeline runs..." />
      ) : (
      <Card className="overflow-hidden">
        {/* Mobile Run Cards */}
        <div className="md:hidden divide-y divide-black/[0.06] dark:divide-white/[0.06]">
          {runs.length === 0 ? (
            <EmptyState
              icon={<PlayCircle className="w-5 h-5" />}
              title="No pipeline runs recorded"
              description="Click Run as Chain to trigger an autonomous end-to-end pipeline run."
            />
          ) : (
            runs.map((r) => (
              <div key={r.id} className="p-4 space-y-2.5">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="text-sm font-semibold text-neutral-900 dark:text-neutral-100">
                      {formatJobName(r.job_name)}
                    </div>
                    <div className="font-mono text-[11px] text-neutral-400 mt-0.5">
                      {r.id.slice(0, 8)} · {r.trigger_type}
                    </div>
                    {r.error_message && (
                      <div className="text-[11px] text-red-500 mt-1 break-words">{r.error_message}</div>
                    )}
                  </div>
                  <Badge
                    variant={
                      r.status === 'completed'
                        ? 'success'
                        : r.status === 'running' || r.status === 'pending'
                        ? 'warning'
                        : 'destructive'
                    }
                    className="capitalize shrink-0"
                  >
                    {r.status}
                  </Badge>
                </div>
                <div className="flex items-center justify-between text-[11px] text-neutral-500">
                  <span className="inline-flex items-center gap-1">
                    {formatUtcTime(r.started_at)}
                    <ArrowRight className="w-3 h-3" />
                    {r.completed_at ? formatUtcTime(r.completed_at) : 'Running'}
                  </span>
                  <Button size="sm" variant="secondary" onClick={() => openLogs(r.id)} className="h-7 px-2.5 text-xs gap-1">
                    <Terminal className="w-3 h-3" /> Inspect
                  </Button>
                </div>
              </div>
            ))
          )}
        </div>

        <div className="hidden md:block overflow-x-auto">
          <Table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-black/[0.06] dark:border-white/[0.08] bg-neutral-50/70 dark:bg-[#19191F] text-neutral-500 text-[11px] uppercase tracking-wider font-semibold">
                <th className="p-3">Run ID</th>
                <th className="p-3">Job Name</th>
                <th className="p-3">Trigger</th>
                <th className="p-3">Status</th>
                <th className="p-3">Started At</th>
                <th className="p-3">Completed At</th>
                <th className="p-3 text-right">Live Logs</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-black/[0.05] dark:divide-white/[0.06]">
              {runs.length === 0 ? (
                <tr>
                  <td colSpan={7} className="p-8 text-center text-neutral-400">
                    No pipeline runs recorded.
                  </td>
                </tr>
              ) : (
                runs.map((r) => (
                  <tr key={r.id} className="hover:bg-neutral-50/80 dark:hover:bg-white/[0.02] transition-colors">
                    <td className="p-3 font-mono text-[11px] text-neutral-500">
                      {r.id.slice(0, 8)}...
                    </td>
                    <td className="p-3 font-medium text-neutral-900 dark:text-neutral-100">
                      <div>{formatJobName(r.job_name)}</div>
                      {r.error_message && (
                        <div className="text-[11px] text-red-500 font-normal mt-0.5 max-w-md truncate" title={r.error_message}>
                          {r.error_message}
                        </div>
                      )}
                    </td>
                    <td className="p-3">
                      <Badge variant="outline" className="text-[10px] capitalize">
                        {r.trigger_type}
                      </Badge>
                    </td>
                    <td className="p-3">
                      <Badge
                        variant={
                          r.status === 'completed'
                            ? 'success'
                            : r.status === 'running' || r.status === 'pending'
                            ? 'warning'
                            : 'destructive'
                        }
                        className="capitalize text-[10px]"
                      >
                        {r.status}
                      </Badge>
                    </td>
                    <td className="p-3 text-neutral-500 text-[11px] tabular-nums">
                      {formatUtcTime(r.started_at)}
                    </td>
                    <td className="p-3 text-neutral-500 text-[11px] tabular-nums">
                      {r.completed_at ? formatUtcTime(r.completed_at) : 'In Progress'}
                    </td>
                    <td className="p-3 text-right">
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => openLogs(r.id)}
                        className="text-xs h-7 px-2.5 gap-1.5"
                      >
                        <Terminal className="w-3.5 h-3.5" />
                        Inspect
                      </Button>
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

      {/* Live SSE Streaming Terminal Drawer */}
      {activeRunId && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-2 sm:p-4">
          <Card className="w-full max-w-3xl bg-neutral-950 border-neutral-800 text-neutral-100 p-0 overflow-hidden flex flex-col h-[520px] shadow-2xl">
            {/* Terminal Top Bar */}
            <div className="p-3 bg-neutral-900 border-b border-neutral-800 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Terminal className="w-4 h-4 text-emerald-400" />
                <span className="font-mono text-xs text-neutral-300">
                  Live Log Stream: {activeRunId.slice(0, 8)}
                </span>
                <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse" />
              </div>
              <button
                onClick={closeLogs}
                className="w-7 h-7 rounded-full bg-neutral-800 flex items-center justify-center hover:bg-neutral-700 transition"
              >
                <X className="w-4 h-4 text-neutral-400" />
              </button>
            </div>

            {/* Terminal Body */}
            <div className="flex-1 p-4 font-mono text-xs overflow-y-auto space-y-2 bg-neutral-950 text-neutral-300">
              {liveLogs.length === 0 ? (
                <div className="text-neutral-500 italic">Streaming live telemetry output...</div>
              ) : (
                liveLogs.map((log, idx) => (
                  <div key={idx} className="flex items-start gap-2 leading-relaxed">
                    <span className="text-neutral-500 select-none text-[10px]">
                      {formatUtcTime(log.timestamp)}
                    </span>
                    <span
                      className={`text-[10px] px-1 rounded select-none ${
                        log.level === 'ERROR'
                          ? 'bg-red-950 text-red-400'
                          : log.level === 'WARNING'
                          ? 'bg-amber-950 text-amber-400'
                          : 'bg-neutral-800 text-neutral-400'
                      }`}
                    >
                      {log.level}
                    </span>
                    <span className="flex-1 break-all text-neutral-200">{log.message}</span>
                  </div>
                ))
              )}
              <div ref={terminalEndRef} />
            </div>

            {/* Terminal Footer */}
            <div className="p-2.5 bg-neutral-900/80 border-t border-neutral-800 flex items-center justify-between text-[11px] text-neutral-400">
              <span>SSE Connection Active (Server-Sent Events)</span>
              <Button size="sm" variant="ghost" onClick={() => setLiveLogs([])} className="h-6 text-[10px] text-neutral-400">
                Clear View
              </Button>
            </div>
          </Card>
        </div>
      )}
      <ToastContainer toasts={toast.toasts} onDismiss={toast.dismiss} />
    </PageContainer>
  );
};
