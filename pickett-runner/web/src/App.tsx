import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  ChevronDown,
  Command,
  FileSliders,
  FlaskConical,
  FolderOpen,
  GitCompareArrows,
  Globe,
  Info,
  Monitor,
  Moon,
  Play,
  SlidersHorizontal,
  Square,
  Sun,
} from 'lucide-react';
import { createBackend } from './api/session';
import {
  ApiClientError,
  type ArtifactAction,
  type BootstrapData,
  type CapabilityKey,
  type CompareData,
  type DraftKind,
  type DraftOp,
  type DuplicateConfirmationPrompt,
  type InputKind,
  type JobData,
  type JobFinishedEventPayload,
  type JobState,
  type Lang,
  type ModeId,
  type PickettBackend,
  type PickettEvent,
  type PreflightData,
  type PreflightDuplicateItem,
  type ProjectConfig,
  type RunDetailData,
  type RunJobRequest,
  type RunMetaPatch,
  type RunsListData,
  type RunSummary,
  type ThemeMode,
  type UpdatesData,
  type WorkspaceData,
} from './api/types';
import { CompareView } from './components/CompareView';
import { DiagnosticsView } from './components/DiagnosticsView';
import {
  AboutUpdatesModal,
  CommandPaletteModal,
  DuplicateConfirmModal,
  ReuseInputsModal,
  type CommandItem,
} from './components/Modals';
import { TimelineRail } from './components/TimelineRail';
import { WorkspaceView } from './components/WorkspaceView';
import { formatApiError, tr } from './i18n';

type ActiveView = 'diagnostics' | 'workspace' | 'compare';

interface ToastItem {
  id: number;
  level: 'info' | 'success' | 'warn' | 'danger';
  message: string;
}

function resolveEffectiveTheme(theme: ThemeMode): 'light' | 'dark' {
  if (theme === 'light' || theme === 'dark') return theme;
  if (typeof window !== 'undefined' && window.matchMedia?.('(prefers-color-scheme: dark)').matches) {
    return 'dark';
  }
  return 'light';
}

function folderBasename(path: string | null): string {
  if (!path) return '';
  const cleaned = path.replace(/[\\/]+$/, '');
  const parts = cleaned.split(/[\\/]/);
  return parts[parts.length - 1] || cleaned;
}

function isTerminalJobState(state: JobState): boolean {
  return state === 'done' || state === 'failed' || state === 'cancelled';
}

function parseDuplicatePrompt(
  params: Record<string, unknown>,
  workspaceId: string,
): DuplicateConfirmationPrompt | null {
  if (typeof params.confirmation_id !== 'string' || !params.confirmation_id) return null;
  const rawDups = Array.isArray(params.duplicates) ? params.duplicates : [];
  const duplicates: PreflightDuplicateItem[] = rawDups.map((item) => {
    const rec = (item ?? {}) as Record<string, unknown>;
    return {
      key: typeof rec.key === 'string' ? rec.key : String(rec.key ?? ''),
      count: typeof rec.count === 'number' ? rec.count : 2,
      line_nos: Array.isArray(rec.line_nos)
        ? rec.line_nos.filter((n): n is number => typeof n === 'number')
        : [],
    };
  });
  const count =
    typeof params.duplicate_count === 'number'
      ? params.duplicate_count
      : duplicates.reduce((acc, d) => acc + Math.max(1, d.count - 1), 0);
  return {
    workspace_id: workspaceId,
    confirmation_id: params.confirmation_id,
    duplicate_count: count,
    duplicates,
  };
}

export function App() {
  const backendRef = useRef<PickettBackend | null>(null);
  const [backendReady, setBackendReady] = useState(false);
  const [isMock, setIsMock] = useState(false);
  const [bootstrap, setBootstrap] = useState<BootstrapData | null>(null);
  const [lang, setLang] = useState<Lang>('zh');
  const [theme, setTheme] = useState<ThemeMode>('system');
  const [sseStatus, setSseStatus] = useState<'connecting' | 'open' | 'reconnecting' | 'closed'>('connecting');

  const [workspace, setWorkspace] = useState<WorkspaceData | null>(null);
  const [projectSwitching, setProjectSwitching] = useState(false);
  const [preflight, setPreflight] = useState<PreflightData | null>(null);
  const [preflightWorkspaceId, setPreflightWorkspaceId] = useState<string | null>(null);
  const [preflightLoading, setPreflightLoading] = useState(false);
  const [runsData, setRunsData] = useState<RunsListData | null>(null);
  const [runsLoading, setRunsLoading] = useState(false);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [runDetail, setRunDetail] = useState<RunDetailData | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);

  const [activeView, setActiveView] = useState<ActiveView>('diagnostics');
  const [activeDraftKind, setActiveDraftKind] = useState<DraftKind>('par');
  const [draftReloadSignal, setDraftReloadSignal] = useState(0);

  const [projectMenuOpen, setProjectMenuOpen] = useState(false);
  const [demoMenuOpen, setDemoMenuOpen] = useState(false);
  const [cmdOpen, setCmdOpen] = useState(false);
  const [aboutOpen, setAboutOpen] = useState(false);
  const [updates, setUpdates] = useState<UpdatesData | null>(null);
  const [updatesChecking, setUpdatesChecking] = useState(false);
  const [hasUpdateBadge, setHasUpdateBadge] = useState(false);
  const [toasts, setToasts] = useState<ToastItem[]>([]);

  // Phase 2 states: jobs, duplicate confirmation, reuse, publish, compare
  const [activeJob, setActiveJob] = useState<JobData | null>(null);
  const [jobSubmitting, setJobSubmitting] = useState(false);
  const [cancellingJob, setCancellingJob] = useState(false);
  const [dupPrompt, setDupPrompt] = useState<DuplicateConfirmationPrompt | null>(null);
  const [dupRefreshedNotice, setDupRefreshedNotice] = useState(false);
  const [publishingRunId, setPublishingRunId] = useState<string | null>(null);
  const [reusingRun, setReusingRun] = useState(false);
  const [reuseInputsTarget, setReuseInputsTarget] = useState<RunSummary | null>(null);

  const [compareRunA, setCompareRunA] = useState<string | null>(null);
  const [compareRunB, setCompareRunB] = useState<string | null>(null);
  const [compareData, setCompareData] = useState<CompareData | null>(null);
  const [compareLoading, setCompareLoading] = useState(false);
  const [compareError, setCompareError] = useState<string | null>(null);

  const toastSeq = useRef(0);
  const detailReqSeq = useRef(0);
  const runsReqSeq = useRef(0);
  const preflightReqSeq = useRef(0);
  const compareReqSeq = useRef(0);
  const jobSubmitSeq = useRef(0);
  const openTicketSeq = useRef(0);
  const workspaceRef = useRef<WorkspaceData | null>(null);
  const langRef = useRef<Lang>('zh');
  const activeJobRef = useRef<JobData | null>(null);
  const earlyJobEventsRef = useRef<Map<string, JobData>>(new Map());
  const handledFinishedJobsRef = useRef<Set<string>>(new Set());
  const updateTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  workspaceRef.current = workspace;
  langRef.current = lang;
  activeJobRef.current = activeJob;

  const caps = bootstrap?.capabilities ?? [];
  const hasCap = useCallback((key: CapabilityKey) => caps.includes(key), [caps]);

  const notify = useCallback((level: ToastItem['level'], message: string) => {
    const id = ++toastSeq.current;
    setToasts((prev) => [...prev.slice(-3), { id, level, message }]);
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 4200);
  }, []);

  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);

  // Apply theme to document root + respond to OS prefers-color-scheme changes
  useEffect(() => {
    const apply = () => {
      document.documentElement.setAttribute('data-theme', resolveEffectiveTheme(theme));
    };
    apply();
    if (theme !== 'system' || !window.matchMedia) return;
    const mq = window.matchMedia('(prefers-color-scheme: dark)');
    mq.addEventListener('change', apply);
    return () => mq.removeEventListener('change', apply);
  }, [theme]);

  // Global Ctrl+K shortcut
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setCmdOpen((v) => !v);
      } else if (e.key === 'Escape') {
        setProjectMenuOpen(false);
        setDemoMenuOpen(false);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const loadRunDetail = useCallback(
    async (runId: string, expectedWorkspaceId?: string) => {
      const backend = backendRef.current;
      const reqWorkspaceId = expectedWorkspaceId ?? workspaceRef.current?.workspace_id;
      if (!backend || !reqWorkspaceId) return;
      const req = ++detailReqSeq.current;
      setDetailLoading(true);
      try {
        const detail = await backend.getRunDetail(runId, reqWorkspaceId);
        if (
          req === detailReqSeq.current &&
          workspaceRef.current?.workspace_id === reqWorkspaceId
        ) {
          setRunDetail(detail);
        }
      } catch (err) {
        if (
          req === detailReqSeq.current &&
          workspaceRef.current?.workspace_id === reqWorkspaceId
        ) {
          const code =
            err instanceof ApiClientError
              ? formatApiError(langRef.current, err.code, err.params)
              : String(err);
          notify('danger', `${tr(langRef.current, 'toast.errorPrefix')}: ${code}`);
        }
      } finally {
        if (
          req === detailReqSeq.current &&
          workspaceRef.current?.workspace_id === reqWorkspaceId
        ) {
          setDetailLoading(false);
        }
      }
    },
    [notify],
  );

  const refreshPreflight = useCallback(
    async (expectedWorkspaceId?: string) => {
      const backend = backendRef.current;
      const reqWorkspaceId = expectedWorkspaceId ?? workspaceRef.current?.workspace_id;
      if (!backend || !reqWorkspaceId) return;
      const req = ++preflightReqSeq.current;
      setPreflightLoading(true);
      try {
        const pf = await backend.runPreflight(reqWorkspaceId);
        if (
          req !== preflightReqSeq.current ||
          workspaceRef.current?.workspace_id !== reqWorkspaceId
        ) {
          return;
        }
        setPreflight(pf);
        setPreflightWorkspaceId(reqWorkspaceId);
        setWorkspace((w) =>
          w && w.workspace_id === reqWorkspaceId ? { ...w, drafts: pf.drafts } : w,
        );
      } catch (err) {
        if (
          req === preflightReqSeq.current &&
          workspaceRef.current?.workspace_id === reqWorkspaceId &&
          err instanceof ApiClientError &&
          err.status === 409 &&
          err.code === 'workspace.stale'
        ) {
          notify('warn', tr(langRef.current, 'toast.workspaceStale'));
        }
      } finally {
        if (
          req === preflightReqSeq.current &&
          workspaceRef.current?.workspace_id === reqWorkspaceId
        ) {
          setPreflightLoading(false);
        }
      }
    },
    [notify],
  );

  const refreshRuns = useCallback(
    async (preserveSelection = true, preferRunId?: string, expectedWorkspaceId?: string) => {
      const backend = backendRef.current;
      const reqWorkspaceId = expectedWorkspaceId ?? workspaceRef.current?.workspace_id;
      if (!backend || !reqWorkspaceId) return;
      const req = ++runsReqSeq.current;
      setRunsLoading(true);
      try {
        const list = await backend.listRuns(reqWorkspaceId);
        if (
          req !== runsReqSeq.current ||
          workspaceRef.current?.workspace_id !== reqWorkspaceId
        ) {
          return;
        }
        setRunsData(list);
        setSelectedRunId((prev) => {
          if (preferRunId && list.items.some((r) => r.run_id === preferRunId)) {
            void loadRunDetail(preferRunId, reqWorkspaceId);
            return preferRunId;
          }
          if (preserveSelection && prev && list.items.some((r) => r.run_id === prev)) {
            void loadRunDetail(prev, reqWorkspaceId);
            return prev;
          }
          const next = list.current_published_run_id ?? list.items[0]?.run_id ?? null;
          if (next) {
            void loadRunDetail(next, reqWorkspaceId);
          } else {
            setRunDetail(null);
          }
          return next;
        });
      } catch {
        // Ignore stale workspace failures after project switch
      } finally {
        if (
          req === runsReqSeq.current &&
          workspaceRef.current?.workspace_id === reqWorkspaceId
        ) {
          setRunsLoading(false);
        }
      }
    },
    [loadRunDetail],
  );

  const handleJobTerminal = useCallback(
    (job: JobData) => {
      if (handledFinishedJobsRef.current.has(job.job_id)) return;
      handledFinishedJobsRef.current.add(job.job_id);
      earlyJobEventsRef.current.set(job.job_id, job);
      setActiveJob((prev) => (prev?.job_id === job.job_id ? null : prev));
      setCancellingJob(false);

      const activeWs = workspaceRef.current;
      if (activeWs?.project_id !== job.project_id) {
        return;
      }

      if (job.state === 'done') {
        notify('success', tr(langRef.current, 'job.finishedDone'));
      } else if (job.state === 'cancelled') {
        notify('warn', tr(langRef.current, 'job.finishedCancelled'));
      } else if (job.state === 'failed') {
        const reason = job.error_info
          ? formatApiError(langRef.current, job.error_info.code, job.error_info.params)
          : tr(langRef.current, 'status.failed');
        notify('danger', tr(langRef.current, 'job.finishedFailed', { reason }));
      }

      void refreshRuns(false, job.run_id, activeWs.workspace_id);
      void refreshPreflight(activeWs.workspace_id);
    },
    [notify, refreshPreflight, refreshRuns],
  );

  const applyJobUpdate = useCallback(
    (candidate: JobData, reqWorkspaceId: string, onlyIfMatchingCurrent = false) => {
      if (workspaceRef.current?.workspace_id !== reqWorkspaceId) return;
      if (handledFinishedJobsRef.current.has(candidate.job_id)) return;
      const early = earlyJobEventsRef.current.get(candidate.job_id);
      if (early && isTerminalJobState(early.state)) {
        handleJobTerminal(early);
        return;
      }
      if (isTerminalJobState(candidate.state)) {
        handleJobTerminal(candidate);
        return;
      }
      setActiveJob((cur) => {
        if (onlyIfMatchingCurrent && cur?.job_id !== candidate.job_id) return cur;
        if (
          cur?.job_id === candidate.job_id &&
          cur.state === 'cancelling' &&
          candidate.state !== 'cancelling'
        ) {
          return { ...candidate, state: 'cancelling' };
        }
        return candidate;
      });
    },
    [handleJobTerminal],
  );

  // Poll GET /jobs/{job_id} while observing an active job so cross-instance completions/cancellations converge
  useEffect(() => {
    const jobId = activeJob?.job_id;
    const wsId = workspace?.workspace_id;
    if (!jobId || !wsId || !activeJob || isTerminalJobState(activeJob.state)) return;
    let cancelled = false;
    const timer = setInterval(() => {
      const backend = backendRef.current;
      if (
        cancelled ||
        !backend ||
        workspaceRef.current?.workspace_id !== wsId ||
        handledFinishedJobsRef.current.has(jobId)
      ) {
        return;
      }
      void backend
        .getJob(jobId, wsId)
        .then((polled) => {
          if (cancelled || workspaceRef.current?.workspace_id !== wsId) return;
          applyJobUpdate(polled, wsId, true);
        })
        .catch(() => {
          // Non-fatal during polling
        });
    }, 450);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [activeJob?.job_id, workspace?.workspace_id, applyJobUpdate]);

  // Serialized project open keeping only the latest workspace_id
  const openProjectPath = useCallback(
    async (path: string) => {
      const backend = backendRef.current;
      if (!backend) return;
      const ticket = ++openTicketSeq.current;
      setProjectMenuOpen(false);
      setProjectSwitching(true);
      // Immediately invalidate outgoing project's preflight and modal dialogs
      setPreflight(null);
      setPreflightWorkspaceId(null);
      setDupPrompt(null);
      setDupRefreshedNotice(false);
      setReuseInputsTarget(null);
      try {
        const ws = await backend.openProject(path);
        if (ticket !== openTicketSeq.current) return;
        detailReqSeq.current += 1;
        runsReqSeq.current += 1;
        preflightReqSeq.current += 1;
        compareReqSeq.current += 1;
        jobSubmitSeq.current += 1;
        setWorkspace(ws);
        workspaceRef.current = ws;
        setPreflight(null);
        setPreflightWorkspaceId(null);
        setPreflightLoading(true);
        setRunsData(null);
        setSelectedRunId(null);
        setRunDetail(null);
        setDetailLoading(false);
        setRunsLoading(false);
        setActiveJob(null);
        setJobSubmitting(false);
        setCancellingJob(false);
        setPublishingRunId(null);
        setReusingRun(false);
        setDupPrompt(null);
        setDupRefreshedNotice(false);
        setReuseInputsTarget(null);
        setCompareRunA(null);
        setCompareRunB(null);
        setCompareData(null);
        setCompareError(null);
        setBootstrap((prev) => {
          if (!prev) return prev;
          const recent = [ws.path, ...prev.recent_projects.filter((p) => p !== ws.path)].slice(0, 8);
          return { ...prev, last_project: ws.path, recent_projects: recent };
        });
        setProjectSwitching(false);
        await Promise.all([
          refreshRuns(false, undefined, ws.workspace_id),
          refreshPreflight(ws.workspace_id),
        ]);
        if (ticket !== openTicketSeq.current || workspaceRef.current?.workspace_id !== ws.workspace_id) return;
        setDraftReloadSignal((n) => n + 1);

        // Recover live job progress if workspace reports active_job_id
        if (ws.active_job_id) {
          try {
            const recovered = await backend.getJob(ws.active_job_id, ws.workspace_id);
            if (ticket !== openTicketSeq.current || workspaceRef.current?.workspace_id !== ws.workspace_id) {
              return;
            }
            if (isTerminalJobState(recovered.state)) {
              await refreshRuns(true, undefined, ws.workspace_id);
            } else {
              applyJobUpdate(recovered, ws.workspace_id, false);
              notify('info', tr(langRef.current, 'job.recovered'));
            }
          } catch {
            // Non-fatal if archived/expired between open and getJob
          }
        }
      } catch (err) {
        if (ticket === openTicketSeq.current) {
          setProjectSwitching(false);
          if (workspaceRef.current) {
            void refreshPreflight(workspaceRef.current.workspace_id);
          }
          const code =
            err instanceof ApiClientError
              ? formatApiError(langRef.current, err.code, err.params)
              : String(err);
          notify('danger', `${tr(langRef.current, 'toast.errorPrefix')}: ${code}`);
        }
      }
    },
    [applyJobUpdate, notify, refreshPreflight, refreshRuns],
  );

  const checkUpdates = useCallback(async () => {
    const backend = backendRef.current;
    if (!backend) return;
    if (updateTimerRef.current) {
      clearTimeout(updateTimerRef.current);
      updateTimerRef.current = null;
    }
    setUpdatesChecking(true);
    try {
      const res = await backend.getUpdates();
      setUpdates(res.data);
      if (res.data.has_update) {
        setHasUpdateBadge(true);
      }
      if (res.status === 202 || res.data.state === 'checking') {
        const waitMs = Math.max(500, (res.retryAfterSec ?? 1) * 1000);
        updateTimerRef.current = setTimeout(() => {
          void checkUpdates();
        }, waitMs);
      } else {
        setUpdatesChecking(false);
      }
    } catch {
      setUpdatesChecking(false);
    }
  }, []);

  // Bootstrap session + subscribe SSE
  useEffect(() => {
    let cancelled = false;
    let unsubscribeSse: (() => void) | null = null;

    const init = async () => {
      const backend = await createBackend();
      if (cancelled) return;
      backendRef.current = backend;
      setIsMock(backend.isMock);

      const boot = await backend.getBootstrap();
      if (cancelled) return;
      setBootstrap(boot);
      setLang(boot.lang);
      setTheme(boot.theme);
      setBackendReady(true);

      if (boot.capabilities.includes('events.stream')) {
        unsubscribeSse = backend.subscribeEvents({
          onStatusChange: (status) => {
            if (!cancelled) setSseStatus(status);
          },
          onCursorExpired: async () => {
            if (cancelled) return;
            notify('info', tr(langRef.current, 'toast.cursorExpired'));
            const ws = workspaceRef.current;
            if (ws) {
              await Promise.all([
                refreshRuns(true, undefined, ws.workspace_id),
                refreshPreflight(ws.workspace_id),
              ]);
              const curJob = activeJobRef.current;
              if (curJob && workspaceRef.current?.workspace_id === ws.workspace_id) {
                try {
                  const latest = await backend.getJob(curJob.job_id, ws.workspace_id);
                  applyJobUpdate(latest, ws.workspace_id, true);
                } catch {
                  // ignore
                }
              }
            }
          },
          onEvent: (event: PickettEvent) => {
            if (cancelled) return;
            if (event.type === 'update.available' && event.project_id === null) {
              setHasUpdateBadge(true);
              const payload = event.data as { release_tag?: string; release_url?: string };
              setUpdates((prev) => ({
                state: 'available',
                has_update: true,
                repo: prev?.repo ?? null,
                release: {
                  tag: payload.release_tag ?? '',
                  name: payload.release_tag ?? '',
                  url: payload.release_url ?? '',
                  date: '',
                  notes: '',
                },
                latest_commit: null,
                error_info: null,
              }));
              return;
            }
            if (event.type === 'file.changed') {
              const ws = workspaceRef.current;
              const payload = event.data as { workspace_id?: string; kind?: 'lin' | 'current_cat' };
              if (!ws || event.project_id !== ws.project_id || payload.workspace_id !== ws.workspace_id) {
                return;
              }
              if (payload.kind === 'lin') {
                notify('info', tr(langRef.current, 'toast.fileLinChanged'));
                void refreshPreflight(ws.workspace_id);
              } else if (payload.kind === 'current_cat') {
                notify('warn', tr(langRef.current, 'toast.fileCatChanged'));
                void refreshRuns(true, undefined, ws.workspace_id);
              }
              return;
            }
            if (event.type === 'job.stage' || event.type === 'job.finished') {
              const ws = workspaceRef.current;
              if (!ws || event.project_id !== ws.project_id) return;
              const payload = event.data as JobData | JobFinishedEventPayload;
              if (!payload?.job_id) return;
              // Never overwrite a cached terminal event with a stale non-terminal stage
              const prevCached = earlyJobEventsRef.current.get(payload.job_id);
              if (!prevCached || !isTerminalJobState(prevCached.state) || isTerminalJobState(payload.state)) {
                earlyJobEventsRef.current.set(payload.job_id, payload);
              }
              if (earlyJobEventsRef.current.size > 30) {
                const oldestKey = earlyJobEventsRef.current.keys().next().value;
                if (oldestKey) earlyJobEventsRef.current.delete(oldestKey);
              }
              if (event.type === 'job.stage') {
                applyJobUpdate(payload, ws.workspace_id, true);
              } else {
                if (activeJobRef.current?.job_id === payload.job_id) {
                  handleJobTerminal(payload);
                } else if (!handledFinishedJobsRef.current.has(payload.job_id)) {
                  // Another window/session or fast-finish before 202 completed; refresh history
                  void refreshRuns(true, undefined, ws.workspace_id);
                }
              }
            }
          },
        });
      }

      if (boot.last_project && boot.capabilities.includes('project.open')) {
        await openProjectPath(boot.last_project);
      }
    };

    void init();
    return () => {
      cancelled = true;
      unsubscribeSse?.();
      if (updateTimerRef.current) clearTimeout(updateTimerRef.current);
    };
  }, [applyJobUpdate, handleJobTerminal, notify, openProjectPath, refreshPreflight, refreshRuns]);

  const handleSelectRun = useCallback(
    (runId: string) => {
      setSelectedRunId(runId);
      setActiveView('diagnostics');
      void loadRunDetail(runId);
    },
    [loadRunDetail],
  );

  const handleToggleLang = useCallback(async () => {
    const next: Lang = lang === 'zh' ? 'en' : 'zh';
    setLang(next);
    if (hasCap('app.prefs') && backendRef.current) {
      try {
        await backendRef.current.patchPrefs({ lang: next });
      } catch {
        // non-blocking preference save
      }
    }
  }, [hasCap, lang]);

  const handleCycleTheme = useCallback(async () => {
    const order: ThemeMode[] = ['light', 'dark', 'system'];
    const next = order[(order.indexOf(theme) + 1) % order.length];
    setTheme(next);
    if (hasCap('app.prefs') && backendRef.current) {
      try {
        await backendRef.current.patchPrefs({ theme: next });
      } catch {
        // non-blocking
      }
    }
  }, [hasCap, theme]);

  const handleModeChange = useCallback(
    async (modeId: ModeId) => {
      const backend = backendRef.current;
      const ws = workspaceRef.current;
      if (!backend || !ws || !hasCap('project.config')) return;
      const reqWorkspaceId = ws.workspace_id;
      const nextCfg: ProjectConfig = { ...ws.config, mode_id: modeId };
      try {
        const updated = await backend.saveConfig(nextCfg, reqWorkspaceId);
        if (workspaceRef.current?.workspace_id !== reqWorkspaceId) return;
        setWorkspace(updated);
        workspaceRef.current = updated;
        await refreshPreflight(updated.workspace_id);
      } catch (err) {
        if (workspaceRef.current?.workspace_id !== reqWorkspaceId) return;
        const code = err instanceof ApiClientError ? formatApiError(lang, err.code, err.params) : String(err);
        notify('danger', `${tr(lang, 'toast.errorPrefix')}: ${code}`);
      }
    },
    [hasCap, lang, notify, refreshPreflight],
  );

  const handleSaveConfig = useCallback(
    async (cfg: ProjectConfig) => {
      const backend = backendRef.current;
      const ws = workspaceRef.current;
      if (!backend || !ws) return;
      const reqWorkspaceId = ws.workspace_id;
      try {
        const updated = await backend.saveConfig(cfg, reqWorkspaceId);
        if (workspaceRef.current?.workspace_id !== reqWorkspaceId) return;
        setWorkspace(updated);
        workspaceRef.current = updated;
        await refreshPreflight(updated.workspace_id);
        notify('success', tr(lang, 'ws.configSaved'));
      } catch (err) {
        if (workspaceRef.current?.workspace_id !== reqWorkspaceId) return;
        const code = err instanceof ApiClientError ? formatApiError(lang, err.code, err.params) : String(err);
        notify('danger', `${tr(lang, 'toast.errorPrefix')}: ${code}`);
      }
    },
    [lang, notify, refreshPreflight],
  );

  const handleChooseProject = useCallback(async () => {
    const backend = backendRef.current;
    if (!backend) return;
    setProjectMenuOpen(false);
    try {
      const path = await backend.chooseProject();
      if (path) {
        await openProjectPath(path);
      }
    } catch (err) {
      const code = err instanceof ApiClientError ? err.code : String(err);
      notify('danger', `${tr(lang, 'toast.errorPrefix')}: ${code}`);
    }
  }, [lang, notify, openProjectPath]);

  const handleBrowseInput = useCallback(
    async (kind: InputKind) => {
      const backend = backendRef.current;
      const ws = workspaceRef.current;
      if (!backend || !ws) return;
      const reqWorkspaceId = ws.workspace_id;
      try {
        const path = await backend.chooseInput(kind, reqWorkspaceId);
        if (!path || workspaceRef.current?.workspace_id !== reqWorkspaceId) return;
        const nextCfg: ProjectConfig = {
          ...workspaceRef.current.config,
          paths: { ...workspaceRef.current.config.paths, [kind]: path },
        };
        await handleSaveConfig(nextCfg);
        if (workspaceRef.current?.workspace_id === reqWorkspaceId) {
          setDraftReloadSignal((n) => n + 1);
        }
      } catch (err) {
        if (workspaceRef.current?.workspace_id !== reqWorkspaceId) return;
        const code = err instanceof ApiClientError ? formatApiError(lang, err.code, err.params) : String(err);
        notify('danger', `${tr(lang, 'toast.errorPrefix')}: ${code}`);
      }
    },
    [handleSaveConfig, lang, notify],
  );

  const handleCopySummary = useCallback(async () => {
    const backend = backendRef.current;
    const ws = workspaceRef.current;
    if (!backend || !ws || !selectedRunId) return;
    const reqWorkspaceId = ws.workspace_id;
    try {
      const text = await backend.exportRunText(selectedRunId, lang, reqWorkspaceId);
      if (workspaceRef.current?.workspace_id !== reqWorkspaceId) return;
      await navigator.clipboard.writeText(text);
      notify('success', tr(lang, 'diag.copied'));
    } catch (err) {
      if (workspaceRef.current?.workspace_id !== reqWorkspaceId) return;
      const code = err instanceof ApiClientError ? formatApiError(lang, err.code, err.params) : String(err);
      notify('danger', `${tr(lang, 'toast.errorPrefix')}: ${code}`);
    }
  }, [lang, notify, selectedRunId]);

  const handleExportSummary = useCallback(async () => {
    const backend = backendRef.current;
    const ws = workspaceRef.current;
    if (!backend || !ws || !selectedRunId) return;
    const reqWorkspaceId = ws.workspace_id;
    const targetRunId = selectedRunId;
    const runName =
      runDetail?.summary.run_id === targetRunId
        ? runDetail.summary.folder_name
        : runsData?.items.find((r) => r.run_id === targetRunId)?.folder_name ?? targetRunId;
    try {
      const text = await backend.exportRunText(targetRunId, lang, reqWorkspaceId);
      if (workspaceRef.current?.workspace_id !== reqWorkspaceId) return;
      const suggestedName = `${runName}.txt`;
      if (hasCap('native.save_text')) {
        const saved = await backend.saveText(suggestedName, text);
        if (saved) notify('success', tr(lang, 'diag.exported'));
      } else {
        const blob = new Blob([text], { type: 'text/plain;charset=utf-8' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = suggestedName;
        a.click();
        URL.revokeObjectURL(url);
        notify('success', tr(lang, 'diag.exported'));
      }
    } catch (err) {
      if (workspaceRef.current?.workspace_id !== reqWorkspaceId) return;
      const code = err instanceof ApiClientError ? formatApiError(lang, err.code, err.params) : String(err);
      notify('danger', `${tr(lang, 'toast.errorPrefix')}: ${code}`);
    }
  }, [hasCap, lang, notify, runDetail, runsData, selectedRunId]);

  const handleOpenArtifact = useCallback(
    async (action: ArtifactAction, runId: string | null) => {
      const backend = backendRef.current;
      const ws = workspaceRef.current;
      if (!backend || !ws || !hasCap('native.open_artifact')) return;
      const reqWorkspaceId = ws.workspace_id;
      try {
        await backend.openArtifact(action, runId, reqWorkspaceId);
      } catch (err) {
        if (workspaceRef.current?.workspace_id !== reqWorkspaceId) return;
        const code = err instanceof ApiClientError ? formatApiError(lang, err.code, err.params) : String(err);
        notify('danger', `${tr(lang, 'toast.errorPrefix')}: ${code}`);
      }
    },
    [hasCap, lang, notify],
  );

  // Phase 2: Submit run job (pinned to originating workspace_id; terminal-wins race reconciliation)
  const submitJob = useCallback(
    async (req: RunJobRequest = {}, expectedWorkspaceId?: string, isStaleRetry = false) => {
      const backend = backendRef.current;
      const ws = workspaceRef.current;
      if (!backend || !ws || !hasCap('jobs.run')) return;
      const reqWorkspaceId = expectedWorkspaceId ?? ws.workspace_id;
      // Reject stale duplicate confirmation if project/workspace switched
      if (ws.workspace_id !== reqWorkspaceId) {
        setDupPrompt(null);
        setDupRefreshedNotice(false);
        return;
      }
      const seq = ++jobSubmitSeq.current;
      setJobSubmitting(true);
      try {
        const job = await backend.startJob(req, reqWorkspaceId);
        if (workspaceRef.current?.workspace_id !== reqWorkspaceId) return;
        setDupPrompt(null);
        setDupRefreshedNotice(false);

        const early = earlyJobEventsRef.current.get(job.job_id);
        if (early && isTerminalJobState(early.state)) {
          handleJobTerminal(early);
          return;
        }
        applyJobUpdate(early ?? job, reqWorkspaceId, false);
        notify('info', tr(langRef.current, 'job.started'));

        // Reconcile fast-finish race (v2-phase2.md): query GET /jobs/{job_id} once after 202
        try {
          const polled = await backend.getJob(job.job_id, reqWorkspaceId);
          if (workspaceRef.current?.workspace_id !== reqWorkspaceId) return;
          applyJobUpdate(polled, reqWorkspaceId, true);
        } catch {
          // Non-fatal; SSE stream & observer poll continue tracking
        }
      } catch (err) {
        // Drop any late error/challenge belonging to a previous workspace
        if (workspaceRef.current?.workspace_id !== reqWorkspaceId) return;
        if (err instanceof ApiClientError) {
          if (err.status === 409 && err.code === 'job.duplicates_confirmation_required') {
            const prompt = parseDuplicatePrompt(err.params, reqWorkspaceId);
            if (prompt) {
              setDupRefreshedNotice(dupPrompt !== null && dupPrompt.workspace_id === reqWorkspaceId);
              setDupPrompt(prompt);
              return;
            }
          }
          if (err.status === 409 && err.code === 'job.confirmation_stale') {
            setDupPrompt(null);
            setDupRefreshedNotice(false);
            notify('info', formatApiError(langRef.current, err.code, err.params));
            await refreshPreflight(reqWorkspaceId);
            if (!isStaleRetry && workspaceRef.current?.workspace_id === reqWorkspaceId) {
              setJobSubmitting(false);
              await submitJob({}, reqWorkspaceId, true);
              return;
            }
          }
          if (err.status === 422 && err.code === 'job.preflight_failed') {
            if (err.params.preflight && typeof err.params.preflight === 'object') {
              const pf = err.params.preflight as PreflightData;
              setPreflight(pf);
              setPreflightWorkspaceId(reqWorkspaceId);
              setWorkspace((w) =>
                w && w.workspace_id === reqWorkspaceId ? { ...w, drafts: pf.drafts } : w,
              );
            }
            setDupPrompt(null);
            setActiveView('workspace');
            notify('danger', formatApiError(langRef.current, err.code, err.params));
            return;
          }
          if (err.status === 409 && err.code === 'job.busy') {
            const busyJobId = typeof err.params.job_id === 'string' ? err.params.job_id : '';
            if (busyJobId) {
              try {
                const runningJob = await backend.getJob(busyJobId, reqWorkspaceId);
                if (workspaceRef.current?.workspace_id !== reqWorkspaceId) return;
                if (!isTerminalJobState(runningJob.state)) {
                  applyJobUpdate(runningJob, reqWorkspaceId, false);
                  notify('warn', tr(langRef.current, 'job.busyAttached'));
                  return;
                }
              } catch {
                // fall through to busy toast
              }
            }
            notify('warn', formatApiError(langRef.current, err.code, err.params));
            return;
          }
          notify(
            'danger',
            `${tr(langRef.current, 'toast.errorPrefix')}: ${formatApiError(langRef.current, err.code, err.params)}`,
          );
        } else {
          notify('danger', `${tr(langRef.current, 'toast.errorPrefix')}: ${String(err)}`);
        }
      } finally {
        if (seq === jobSubmitSeq.current && workspaceRef.current?.workspace_id === reqWorkspaceId) {
          setJobSubmitting(false);
        }
      }
    },
    [applyJobUpdate, dupPrompt, handleJobTerminal, hasCap, notify, refreshPreflight],
  );

  // Phase 2: Cancel active job (terminal-state-always-wins so late cancel 202 cannot revive cancelling)
  const handleCancelJob = useCallback(async () => {
    const backend = backendRef.current;
    const ws = workspaceRef.current;
    const job = activeJobRef.current;
    if (!backend || !ws || !job || !hasCap('jobs.cancel')) return;
    const reqWorkspaceId = ws.workspace_id;
    setCancellingJob(true);
    try {
      const updated = await backend.cancelJob(job.job_id, reqWorkspaceId);
      if (workspaceRef.current?.workspace_id !== reqWorkspaceId) return;
      applyJobUpdate(updated, reqWorkspaceId, true);
      if (handledFinishedJobsRef.current.has(job.job_id) || isTerminalJobState(updated.state)) {
        setCancellingJob(false);
      }
    } catch (err) {
      if (workspaceRef.current?.workspace_id !== reqWorkspaceId) return;
      if (err instanceof ApiClientError && err.status === 409 && err.code === 'job.too_late_to_cancel') {
        notify('warn', formatApiError(langRef.current, err.code, err.params));
        try {
          const latest = await backend.getJob(job.job_id, reqWorkspaceId);
          applyJobUpdate(latest, reqWorkspaceId, true);
        } catch {
          void refreshRuns(true, undefined, reqWorkspaceId);
        }
      } else if (err instanceof ApiClientError && err.status === 409 && err.code === 'job.other_session') {
        notify('warn', formatApiError(langRef.current, err.code, err.params));
      } else {
        const msg =
          err instanceof ApiClientError
            ? formatApiError(langRef.current, err.code, err.params)
            : String(err);
        notify('danger', `${tr(langRef.current, 'toast.errorPrefix')}: ${msg}`);
      }
      setCancellingJob(false);
    }
  }, [applyJobUpdate, hasCap, notify, refreshRuns]);

  // Phase 2: Publish historical run as current.cat
  const handlePublishRun = useCallback(
    async (runId: string) => {
      const backend = backendRef.current;
      const ws = workspaceRef.current;
      if (!backend || !ws || !hasCap('runs.publish')) return;
      const reqWorkspaceId = ws.workspace_id;
      setPublishingRunId(runId);
      try {
        const res = await backend.publishRun(runId, reqWorkspaceId);
        if (workspaceRef.current?.workspace_id !== reqWorkspaceId) return;
        setRunsData((prev) =>
          prev
            ? {
                ...prev,
                publish_state: res.publish_state,
                current_published_run_id: res.current_published_run_id,
                current_cat_exists: res.current_cat_exists,
                items: prev.items.map((r) => ({
                  ...r,
                  published: r.run_id === res.run_id ? true : r.published,
                  is_current_published: r.run_id === res.current_published_run_id,
                })),
              }
            : prev,
        );
        const target = runsData?.items.find((r) => r.run_id === runId);
        notify(
          'success',
          tr(langRef.current, 'diag.publishedSuccess', {
            seq: String(target?.seq ?? 0).padStart(3, '0'),
          }),
        );
        await refreshRuns(true, undefined, reqWorkspaceId);
      } catch (err) {
        if (workspaceRef.current?.workspace_id !== reqWorkspaceId) return;
        if (err instanceof ApiClientError && err.status === 409 && err.code === 'publish.unmatched') {
          notify('warn', formatApiError(langRef.current, err.code, err.params));
          await refreshRuns(true, undefined, reqWorkspaceId);
        } else if (err instanceof ApiClientError && err.status === 409 && err.code === 'publish.in_use') {
          notify('warn', formatApiError(langRef.current, err.code, err.params));
        } else {
          const msg =
            err instanceof ApiClientError
              ? formatApiError(langRef.current, err.code, err.params)
              : String(err);
          notify('danger', `${tr(langRef.current, 'toast.errorPrefix')}: ${msg}`);
        }
      } finally {
        if (workspaceRef.current?.workspace_id === reqWorkspaceId) {
          setPublishingRunId(null);
        }
      }
    },
    [hasCap, notify, refreshRuns, runsData],
  );

  // Phase 2: Reuse fitted PAR or archived inputs (pinned to originating workspace_id)
  const handleReuseRun = useCallback(
    async (runId: string, req: { kind: 'fitted_par' } | { kind: 'inputs'; include_lin: boolean }) => {
      const backend = backendRef.current;
      const ws = workspaceRef.current;
      if (!backend || !ws || !hasCap('runs.reuse')) return;
      const reqWorkspaceId = ws.workspace_id;
      setReusingRun(true);
      try {
        const updatedWs = await backend.reuseRun(runId, req, reqWorkspaceId);
        if (workspaceRef.current?.workspace_id !== reqWorkspaceId) return;
        setWorkspace(updatedWs);
        workspaceRef.current = updatedWs;
        setReuseInputsTarget(null);
        setActiveView('workspace');
        setDraftReloadSignal((n) => n + 1);
        await refreshPreflight(updatedWs.workspace_id);
        if (workspaceRef.current?.workspace_id !== updatedWs.workspace_id) return;
        const target = runsData?.items.find((r) => r.run_id === runId);
        const seq = String(target?.seq ?? 0).padStart(3, '0');
        notify(
          'success',
          tr(langRef.current, req.kind === 'fitted_par' ? 'diag.reusedPar' : 'diag.reusedInputs', { seq }),
        );
      } catch (err) {
        if (workspaceRef.current?.workspace_id !== reqWorkspaceId) return;
        const msg =
          err instanceof ApiClientError
            ? formatApiError(langRef.current, err.code, err.params)
            : String(err);
        notify('danger', `${tr(langRef.current, 'toast.errorPrefix')}: ${msg}`);
      } finally {
        if (
          workspaceRef.current?.workspace_id === reqWorkspaceId ||
          workspaceRef.current?.project_id === ws.project_id
        ) {
          setReusingRun(false);
        }
      }
    },
    [hasCap, notify, refreshPreflight, runsData],
  );

  // Phase 2: Patch run meta (returns boolean so DiagnosticsView keeps edits open on write error)
  const handlePatchRunMeta = useCallback(
    async (runId: string, patch: RunMetaPatch): Promise<boolean> => {
      const backend = backendRef.current;
      const ws = workspaceRef.current;
      if (!backend || !ws || !hasCap('runs.meta')) return false;
      const reqWorkspaceId = ws.workspace_id;
      try {
        const updated = await backend.patchRunMeta(runId, patch, reqWorkspaceId);
        if (workspaceRef.current?.workspace_id !== reqWorkspaceId) return false;
        setRunsData((prev) =>
          prev
            ? {
                ...prev,
                items: prev.items.map((r) =>
                  r.run_id === runId
                    ? { ...updated, is_current_published: r.run_id === prev.current_published_run_id }
                    : r,
                ),
              }
            : prev,
        );
        setRunDetail((prev) =>
          prev && prev.summary.run_id === runId
            ? {
                ...prev,
                summary: {
                  ...updated,
                  is_current_published:
                    runsData?.current_published_run_id !== null &&
                    updated.run_id === runsData?.current_published_run_id,
                },
              }
            : prev,
        );
        notify('success', tr(langRef.current, 'diag.metaSaved'));
        return true;
      } catch (err) {
        if (workspaceRef.current?.workspace_id !== reqWorkspaceId) return false;
        const msg =
          err instanceof ApiClientError
            ? formatApiError(langRef.current, err.code, err.params)
            : String(err);
        notify('danger', `${tr(langRef.current, 'toast.errorPrefix')}: ${msg}`);
        return false;
      }
    },
    [hasCap, notify, runsData?.current_published_run_id],
  );

  // Phase 2: Compare runs
  const fetchCompare = useCallback(
    async (a: string, b: string, targetLang: Lang) => {
      const backend = backendRef.current;
      const ws = workspaceRef.current;
      if (!backend || !hasCap('runs.compare') || !ws) return;
      const reqWorkspaceId = ws.workspace_id;
      const reqSeq = ++compareReqSeq.current;
      setCompareLoading(true);
      setCompareError(null);
      try {
        const res = await backend.compareRuns(a, b, targetLang, reqWorkspaceId);
        if (
          reqSeq === compareReqSeq.current &&
          workspaceRef.current?.workspace_id === reqWorkspaceId
        ) {
          setCompareData(res);
        }
      } catch (err) {
        if (
          reqSeq === compareReqSeq.current &&
          workspaceRef.current?.workspace_id === reqWorkspaceId
        ) {
          const msg =
            err instanceof ApiClientError
              ? formatApiError(targetLang, err.code, err.params)
              : String(err);
          setCompareError(msg);
          setCompareData(null);
        }
      } finally {
        if (
          reqSeq === compareReqSeq.current &&
          workspaceRef.current?.workspace_id === reqWorkspaceId
        ) {
          setCompareLoading(false);
        }
      }
    },
    [hasCap],
  );

  // Auto-select sensible default runs when entering Compare view
  useEffect(() => {
    if (activeView !== 'compare' || !hasCap('runs.compare')) return;
    const items = runsData?.items ?? [];
    if (items.length < 2) return;
    const validIds = new Set(items.map((r) => r.run_id));
    let nextA = compareRunA && validIds.has(compareRunA) ? compareRunA : null;
    let nextB = compareRunB && validIds.has(compareRunB) ? compareRunB : null;
    if (!nextB) nextB = items[0].run_id;
    if (!nextA || nextA === nextB) {
      nextA = items.find((r) => r.run_id !== nextB)?.run_id ?? items[1].run_id;
    }
    if (nextA !== compareRunA) setCompareRunA(nextA);
    if (nextB !== compareRunB) setCompareRunB(nextB);
  }, [activeView, compareRunA, compareRunB, hasCap, runsData]);

  useEffect(() => {
    if (activeView !== 'compare' || !hasCap('runs.compare')) return;
    if (!compareRunA || !compareRunB || !workspace) return;
    void fetchCompare(compareRunA, compareRunB, lang);
  }, [activeView, compareRunA, compareRunB, fetchCompare, hasCap, lang, workspace]);

  const handleOpenCompareForRun = useCallback(
    (runId: string) => {
      const items = runsData?.items ?? [];
      if (items.length < 2) {
        setActiveView('compare');
        return;
      }
      const target = items.find((r) => r.run_id === runId);
      let baselineId: string | null = null;
      if (target?.parent_run_id && items.some((r) => r.run_id === target.parent_run_id)) {
        baselineId = target.parent_run_id;
      } else {
        const idx = items.findIndex((r) => r.run_id === runId);
        baselineId = items[idx + 1]?.run_id ?? items.find((r) => r.run_id !== runId)?.run_id ?? null;
      }
      setCompareRunA(baselineId);
      setCompareRunB(runId);
      setActiveView('compare');
    },
    [runsData],
  );

  const handleCopyText = useCallback(
    async (text: string, successKey: string) => {
      try {
        await navigator.clipboard.writeText(text);
        notify('success', tr(lang, successKey));
      } catch (err) {
        notify('danger', `${tr(lang, 'toast.errorPrefix')}: ${String(err)}`);
      }
    },
    [lang, notify],
  );

  const handleSaveTextFile = useCallback(
    async (suggestedName: string, text: string, successKey: string) => {
      const backend = backendRef.current;
      if (!backend) return;
      try {
        if (hasCap('native.save_text')) {
          const saved = await backend.saveText(suggestedName, text);
          if (saved) notify('success', tr(lang, successKey));
        } else {
          const blob = new Blob([text], { type: 'text/plain;charset=utf-8' });
          const url = URL.createObjectURL(blob);
          const a = document.createElement('a');
          a.href = url;
          a.download = suggestedName;
          a.click();
          URL.revokeObjectURL(url);
          notify('success', tr(lang, successKey));
        }
      } catch (err) {
        const msg = err instanceof ApiClientError ? formatApiError(lang, err.code, err.params) : String(err);
        notify('danger', `${tr(lang, 'toast.errorPrefix')}: ${msg}`);
      }
    },
    [hasCap, lang, notify],
  );

  const commands = useMemo<CommandItem[]>(() => {
    const list: CommandItem[] = [
      {
        id: 'view-diagnostics',
        label: tr(lang, 'nav.diagnostics'),
        hint: tr(lang, 'cmd.hint.view'),
        keywords: 'diagnostics results residuals',
        run: () => setActiveView('diagnostics'),
      },
      {
        id: 'view-workspace',
        label: tr(lang, 'nav.workspace'),
        hint: tr(lang, 'cmd.hint.view'),
        keywords: 'workspace draft par int lin preflight',
        run: () => setActiveView('workspace'),
      },
      {
        id: 'view-compare',
        label: tr(lang, 'nav.compare'),
        hint: tr(lang, 'cmd.hint.view'),
        keywords: 'compare diff delta runs',
        run: () => setActiveView('compare'),
      },
      {
        id: 'draft-par',
        label: `${tr(lang, 'draft.title')} · PAR`,
        hint: tr(lang, 'cmd.hint.editor'),
        keywords: 'par parameters constraint',
        run: () => {
          setActiveDraftKind('par');
          setActiveView('workspace');
        },
      },
      {
        id: 'draft-int',
        label: `${tr(lang, 'draft.title')} · INT`,
        hint: tr(lang, 'cmd.hint.editor'),
        keywords: 'int fqlim fend temp',
        run: () => {
          setActiveDraftKind('int');
          setActiveView('workspace');
        },
      },
      {
        id: 'draft-lin',
        label: `${tr(lang, 'draft.title')} · LIN`,
        hint: tr(lang, 'cmd.hint.editor'),
        keywords: 'lin transitions lines',
        run: () => {
          setActiveDraftKind('lin');
          setActiveView('workspace');
        },
      },
      {
        id: 'toggle-lang',
        label: lang === 'zh' ? 'Switch Language → English' : '切换界面语言 → 简体中文',
        hint: 'ZH / EN',
        keywords: 'language english chinese',
        run: () => void handleToggleLang(),
      },
      {
        id: 'cycle-theme',
        label: tr(lang, `app.theme.${theme === 'light' ? 'dark' : theme === 'dark' ? 'system' : 'light'}`),
        hint: tr(lang, 'cmd.hint.theme'),
        keywords: 'dark light theme appearance',
        run: () => void handleCycleTheme(),
      },
      {
        id: 'open-about',
        label: tr(lang, 'app.about'),
        hint: 'GitHub',
        keywords: 'about updates version',
        run: () => {
          setAboutOpen(true);
          if (hasCap('app.updates')) void checkUpdates();
        },
      },
    ];

    if (selectedRunId && hasCap('runs.export_text')) {
      list.push({
        id: 'copy-summary',
        label: tr(lang, 'diag.btn.copy'),
        hint: tr(lang, 'cmd.hint.clipboard'),
        keywords: 'copy report summary',
        run: () => void handleCopySummary(),
      });
    }

    for (const run of (runsData?.items ?? []).slice(0, 20)) {
      list.push({
        id: `run-${run.run_id}`,
        label: `#${String(run.seq).padStart(3, '0')} · ${run.note || run.folder_name}`,
        hint: run.rms_khz !== null ? `${run.rms_khz.toFixed(3)} kHz` : run.status_id,
        keywords: `${run.folder_name} ${run.seq}`,
        run: () => handleSelectRun(run.run_id),
      });
    }
    return list;
  }, [
    checkUpdates,
    handleCopySummary,
    handleCycleTheme,
    handleSelectRun,
    handleToggleLang,
    hasCap,
    lang,
    runsData,
    selectedRunId,
    theme,
  ]);

  const activePreflight =
    preflight && workspace && preflightWorkspaceId === workspace.workspace_id ? preflight : null;
  const isJobActive = activeJob !== null;
  const canRunJob =
    hasCap('jobs.run') &&
    Boolean(workspace) &&
    !projectSwitching &&
    !runsLoading &&
    !preflightLoading &&
    !isJobActive &&
    !jobSubmitting &&
    Boolean(activePreflight?.can_run);
  const currentMode: ModeId = workspace?.config.mode_id ?? 'fit_predict';
  const parentRunLabel = useMemo(() => {
    if (!workspace?.parent_run_id) return null;
    const found = runsData?.items.find((r) => r.run_id === workspace.parent_run_id);
    if (!found) return workspace.parent_run_id;
    return `#${String(found.seq).padStart(3, '0')} ${found.note || found.folder_name}`;
  }, [runsData, workspace?.parent_run_id]);
  const activeJobLabel = activeJob
    ? activeJob.state === 'cancelling'
      ? tr(lang, 'job.state.cancelling')
      : activeJob.stage
        ? tr(lang, `job.stage.${activeJob.stage}`)
        : tr(lang, `job.state.${activeJob.state}`)
    : '';

  return (
    <div className="app-shell">
      {/* Top Command Header */}
      <header className="top-bar">
        <div className="top-left">
          <div className="brand-mark">
            <div className="brand-icon" aria-hidden="true">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4">
                <path d="M2 16h3l2.5-10 3 14 3.5-12 2.5 8H22" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            </div>
            <span>Pickett Runner</span>
          </div>

          <div className="divider-v" />

          {/* Project Switcher */}
          <div className="project-switcher-wrap">
            <button
              type="button"
              className="project-pill"
              title={workspace?.path ?? ''}
              onClick={() => setProjectMenuOpen((v) => !v)}
            >
              <span
                className={`pulse-dot ${
                  sseStatus === 'open' ? '' : sseStatus === 'reconnecting' ? 'warn' : 'danger'
                }`}
              />
              <span className="project-pill-name">
                {workspace ? folderBasename(workspace.path) : tr(lang, 'app.noProject')}
              </span>
              <ChevronDown size={13} style={{ color: 'var(--text-muted)', flexShrink: 0 }} />
            </button>

            {projectMenuOpen && (
              <div className="popover-menu">
                <div className="popover-heading">{tr(lang, 'app.recentProjects')}</div>
                {(bootstrap?.recent_projects ?? []).length === 0 ? (
                  <div style={{ padding: '8px', fontSize: 12, color: 'var(--text-muted)' }}>
                    {tr(lang, 'app.noRecent')}
                  </div>
                ) : (
                  (bootstrap?.recent_projects ?? []).map((p) => (
                    <button
                      key={p}
                      type="button"
                      className={`popover-item ${workspace?.path === p ? 'active' : ''}`}
                      onClick={() => void openProjectPath(p)}
                    >
                      <div style={{ minWidth: 0 }}>
                        <div style={{ fontWeight: 600 }}>{folderBasename(p)}</div>
                        <div className="popover-item-path mono">{p}</div>
                      </div>
                    </button>
                  ))
                )}
                {(hasCap('native.choose_project') || isMock) && (
                  <>
                    <div className="popover-sep" />
                    <button type="button" className="popover-item" onClick={() => void handleChooseProject()}>
                      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 7, fontWeight: 600 }}>
                        <FolderOpen size={14} />
                        {tr(lang, 'app.chooseProject')}
                      </span>
                    </button>
                  </>
                )}
              </div>
            )}
          </div>

          {isMock && (
            <div className="project-switcher-wrap">
              <button
                type="button"
                className="badge badge-warn"
                style={{ border: '1px solid rgba(217,119,6,0.3)', cursor: 'pointer' }}
                onClick={() => setDemoMenuOpen((v) => !v)}
              >
                <FlaskConical size={11} />
                {tr(lang, 'app.mockBadge')}
              </button>
              {demoMenuOpen && (
                <div className="popover-menu" style={{ minWidth: 230 }}>
                  <div className="popover-heading">{tr(lang, 'demo.tools')}</div>
                  <button
                    type="button"
                    className="popover-item"
                    onClick={() => {
                      backendRef.current?.simulateExternalDraftChange?.(activeDraftKind);
                      setDemoMenuOpen(false);
                      notify('warn', tr(lang, 'demo.sim412Toast', { kind: activeDraftKind.toUpperCase() }));
                    }}
                  >
                    {tr(lang, 'demo.sim412')}
                  </button>
                  <button
                    type="button"
                    className="popover-item"
                    onClick={() => {
                      backendRef.current?.simulateExternalFileEvent?.('lin');
                      setDemoMenuOpen(false);
                    }}
                  >
                    {tr(lang, 'demo.simLin')}
                  </button>
                  <button
                    type="button"
                    className="popover-item"
                    onClick={() => {
                      backendRef.current?.simulateExternalFileEvent?.('current_cat');
                      setDemoMenuOpen(false);
                    }}
                  >
                    {tr(lang, 'demo.simCat')}
                  </button>
                </div>
              )}
            </div>
          )}
        </div>

        {/* Center Segmented Mode Switcher */}
        <div className="top-center">
          <div className="segmented">
            {(['fit_predict', 'fit_only', 'predict_only'] as ModeId[]).map((m) => (
              <button
                key={m}
                type="button"
                className={`segmented-btn ${currentMode === m ? 'active' : ''}`}
                disabled={!workspace || !hasCap('project.config') || isJobActive}
                onClick={() => void handleModeChange(m)}
              >
                {tr(lang, `mode.${m}`)}
              </button>
            ))}
          </div>
        </div>

        {/* Right Actions */}
        <div className="top-right">
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => setCmdOpen(true)}
            title={tr(lang, 'app.commandPalette')}
          >
            <Command size={13} />
            <span className="kbd">Ctrl+K</span>
          </button>

          {activeJob ? (
            <div className="job-live-group">
              <span className={`job-stage-pill ${activeJob.state === 'cancelling' ? 'cancelling' : ''}`}>
                <span className="job-live-dot" />
                {activeJobLabel}
              </span>
              {hasCap('jobs.cancel') && (
                <button
                  type="button"
                  className="btn btn-danger"
                  disabled={cancellingJob || activeJob.state === 'cancelling'}
                  onClick={() => void handleCancelJob()}
                >
                  <Square size={12} fill="currentColor" />
                  {activeJob.state === 'cancelling' || cancellingJob
                    ? tr(lang, 'job.stopping')
                    : tr(lang, 'job.stop')}
                </button>
              )}
            </div>
          ) : (
            <button
              type="button"
              className="btn btn-primary"
              disabled={!canRunJob}
              title={!hasCap('jobs.run') ? tr(lang, 'app.phase2Locked') : undefined}
              onClick={() => void submitJob({})}
            >
              <Play size={13} fill="currentColor" />
              {tr(lang, `run.action.${currentMode}`)}
            </button>
          )}

          <div className="divider-v" />

          <button
            type="button"
            className="btn btn-sm btn-ghost"
            onClick={() => void handleToggleLang()}
            title="中文 / English"
          >
            <Globe size={14} />
            <span className="mono">{lang === 'zh' ? '中' : 'EN'}</span>
          </button>

          <button
            type="button"
            className="btn btn-icon btn-ghost"
            onClick={() => void handleCycleTheme()}
            title={tr(lang, `app.theme.${theme}`)}
          >
            {theme === 'dark' ? <Moon size={15} /> : theme === 'light' ? <Sun size={15} /> : <Monitor size={15} />}
          </button>

          <button
            type="button"
            className={`btn btn-sm ${hasUpdateBadge ? 'btn-warn' : 'btn-ghost'}`}
            onClick={() => {
              setAboutOpen(true);
              if (hasCap('app.updates')) void checkUpdates();
            }}
          >
            <Info size={14} />
            {hasUpdateBadge ? tr(lang, 'app.updateAvailable') : null}
          </button>
        </div>
      </header>

      {/* Main 2-Column Workbench */}
      <div className="workbench-body">
        <TimelineRail
          runsData={runsData}
          selectedRunId={selectedRunId}
          onSelectRun={handleSelectRun}
          canOpenArtifact={hasCap('native.open_artifact')}
          onRevealCurrentCat={() => void handleOpenArtifact('reveal_current_cat', null)}
          onOpenProjectDir={() => void handleOpenArtifact('open_project_dir', null)}
          lang={lang}
          loading={runsLoading}
        />

        <main className="main-canvas">
          <div className="canvas-toolbar">
            <div className="segmented">
              <button
                type="button"
                className={`segmented-btn ${activeView === 'diagnostics' ? 'active' : ''}`}
                onClick={() => setActiveView('diagnostics')}
              >
                <Activity size={13} />
                {tr(lang, 'nav.diagnostics')}
              </button>
              <button
                type="button"
                className={`segmented-btn ${activeView === 'workspace' ? 'active' : ''}`}
                onClick={() => setActiveView('workspace')}
              >
                <SlidersHorizontal size={13} />
                {tr(lang, 'nav.workspace')}
                {workspace && (workspace.drafts.par.is_edited || workspace.drafts.int.is_edited || workspace.drafts.lin.is_edited) && (
                  <span style={{ width: 6, height: 6, borderRadius: '50%', background: 'var(--warn)' }} />
                )}
              </button>
              <button
                type="button"
                className={`segmented-btn ${activeView === 'compare' ? 'active' : ''}`}
                onClick={() => setActiveView('compare')}
              >
                <GitCompareArrows size={13} />
                {tr(lang, 'nav.compare')}
              </button>
            </div>

            {activePreflight && (
              <button
                type="button"
                className={`badge ${
                  !activePreflight.can_run
                    ? 'badge-danger'
                    : activePreflight.diagnostics.length > 0
                      ? 'badge-warn'
                      : 'badge-success'
                }`}
                style={{ border: 'none', cursor: 'pointer' }}
                onClick={() => setActiveView('workspace')}
              >
                <FileSliders size={11} />
                {!activePreflight.can_run
                  ? tr(lang, 'ws.blocked')
                  : activePreflight.diagnostics.length > 0
                    ? `${tr(lang, 'ws.warn')} (${activePreflight.diagnostics.length})`
                    : tr(lang, 'ws.ready')}
              </button>
            )}
          </div>

          <div className="canvas-scroll">
            {!backendReady ? (
              <div className="empty-state">Initializing…</div>
            ) : activeView === 'diagnostics' ? (
              <DiagnosticsView
                runsData={runsData}
                selectedRunId={selectedRunId}
                detail={runDetail}
                loading={detailLoading}
                lang={lang}
                canExportText={hasCap('runs.export_text')}
                canOpenArtifact={hasCap('native.open_artifact')}
                canPublish={hasCap('runs.publish')}
                canReuse={hasCap('runs.reuse')}
                canCompare={hasCap('runs.compare')}
                canEditMeta={hasCap('runs.meta')}
                jobBusy={isJobActive}
                publishing={publishingRunId !== null}
                reusing={reusingRun}
                onSelectRun={handleSelectRun}
                onCopySummary={() => void handleCopySummary()}
                onExportSummary={() => void handleExportSummary()}
                onOpenArtifact={(action, runId) => void handleOpenArtifact(action, runId)}
                onPublishRun={(runId) => void handlePublishRun(runId)}
                onReuseFittedPar={(runId) => void handleReuseRun(runId, { kind: 'fitted_par' })}
                onRequestReuseInputs={(run) => setReuseInputsTarget(run)}
                onCompareRun={handleOpenCompareForRun}
                onPatchRunMeta={handlePatchRunMeta}
              />
            ) : activeView === 'workspace' && workspace ? (
              <WorkspaceView
                workspace={workspace}
                preflight={activePreflight}
                preflightLoading={preflightLoading}
                lang={lang}
                canSaveConfig={hasCap('project.config')}
                canChooseInput={hasCap('native.choose_input')}
                canReadDraft={hasCap('draft.read')}
                canWriteDraft={hasCap('draft.write_text')}
                canWriteOps={hasCap('draft.write_ops')}
                canDiscardDraft={hasCap('draft.discard')}
                parentRunLabel={parentRunLabel}
                activeDraftKind={activeDraftKind}
                onChangeDraftKind={setActiveDraftKind}
                onSaveConfig={handleSaveConfig}
                onBrowseInput={handleBrowseInput}
                onRecheckPreflight={() => refreshPreflight(workspace.workspace_id)}
                loadDraft={(k, wsId) => backendRef.current!.getDraft(k, wsId)}
                saveDraftText={async (k, text, etag, wsId) => {
                  const res = await backendRef.current!.putDraftText(k, text, etag, wsId);
                  if (workspaceRef.current?.workspace_id === wsId) {
                    await refreshPreflight(wsId);
                  }
                  return res;
                }}
                saveDraftOps={async (k: 'par' | 'int', ops: DraftOp[], etag: string, wsId: string) => {
                  const res = await backendRef.current!.putDraftOps(k, ops, etag, wsId);
                  if (workspaceRef.current?.workspace_id === wsId) {
                    await refreshPreflight(wsId);
                  }
                  return res;
                }}
                discardDraft={async (k, etag, wsId) => {
                  const res = await backendRef.current!.discardDraft(k, etag, wsId);
                  if (workspaceRef.current?.workspace_id === wsId) {
                    await refreshPreflight(wsId);
                  }
                  return res;
                }}
                onNotify={notify}
                draftReloadSignal={draftReloadSignal}
              />
            ) : activeView === 'compare' ? (
              hasCap('runs.compare') ? (
                <CompareView
                  runs={runsData?.items ?? []}
                  runA={compareRunA}
                  runB={compareRunB}
                  onChangeRunA={setCompareRunA}
                  onChangeRunB={setCompareRunB}
                  onSwap={() => {
                    const prevA = compareRunA;
                    const prevB = compareRunB;
                    setCompareRunA(prevB);
                    setCompareRunB(prevA);
                  }}
                  data={compareData}
                  loading={compareLoading}
                  error={compareError}
                  onRefresh={() => {
                    if (compareRunA && compareRunB) {
                      void fetchCompare(compareRunA, compareRunB, lang);
                    }
                  }}
                  onCopyExport={(text) => void handleCopyText(text, 'compare.copied')}
                  onSaveExport={(name, text) => void handleSaveTextFile(name, text, 'compare.exported')}
                  lang={lang}
                />
              ) : (
                <div className="panel-card">
                  <div className="empty-state" style={{ padding: '48px 24px' }}>
                    <GitCompareArrows size={28} style={{ color: 'var(--accent)' }} />
                    <div style={{ fontSize: 15, fontWeight: 700, color: 'var(--text)' }}>
                      {tr(lang, 'compare.phase2Title')}
                    </div>
                    <div style={{ maxWidth: 460, fontSize: 12.5 }}>{tr(lang, 'compare.phase2Body')}</div>
                  </div>
                </div>
              )
            ) : (
              <div className="panel-card">
                <div className="empty-state">
                  <span>{tr(lang, 'app.noProject')}</span>
                </div>
              </div>
            )}
          </div>
        </main>
      </div>

      {/* Modals */}
      <CommandPaletteModal open={cmdOpen} onClose={() => setCmdOpen(false)} commands={commands} lang={lang} />
      <AboutUpdatesModal
        open={aboutOpen}
        onClose={() => setAboutOpen(false)}
        bootstrap={bootstrap}
        updates={updates}
        checking={updatesChecking}
        canCheckUpdates={hasCap('app.updates')}
        onCheckUpdates={() => void checkUpdates()}
        lang={lang}
      />
      <DuplicateConfirmModal
        prompt={dupPrompt && dupPrompt.workspace_id === workspace?.workspace_id ? dupPrompt : null}
        refreshedNotice={dupRefreshedNotice}
        submitting={jobSubmitting}
        onConfirm={(confirmationId, promptWorkspaceId) =>
          void submitJob(
            { allow_duplicates: true, confirmation_id: confirmationId },
            promptWorkspaceId,
          )
        }
        onCancel={() => {
          setDupPrompt(null);
          setDupRefreshedNotice(false);
        }}
        lang={lang}
      />
      <ReuseInputsModal
        run={reuseInputsTarget}
        submitting={reusingRun}
        onSelect={(includeLin) => {
          if (reuseInputsTarget) {
            void handleReuseRun(reuseInputsTarget.run_id, { kind: 'inputs', include_lin: includeLin });
          }
        }}
        onCancel={() => setReuseInputsTarget(null)}
        lang={lang}
      />

      {/* Toasts */}
      {toasts.length > 0 && (
        <div className="toast-stack">
          {toasts.map((t) => (
            <div key={t.id} className={`toast ${t.level}`}>
              <span>{t.message}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export default App;
