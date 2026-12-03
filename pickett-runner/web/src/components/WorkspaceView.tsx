import { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  FileCode2,
  FolderSearch,
  GitBranch,
  Info,
  Pencil,
  Plus,
  RefreshCw,
  RotateCcw,
  Save,
  ShieldAlert,
  X,
} from 'lucide-react';
import {
  ApiClientError,
  type DraftData,
  type DraftKind,
  type DraftOp,
  type DraftWithEtag,
  type InputKind,
  type IntDraftOp,
  type Lang,
  type ModeId,
  type ParParameter,
  type PreflightData,
  type ProjectConfig,
  type WorkspaceData,
} from '../api/types';
import { formatApiError, formatDiagnostic, tr } from '../i18n';

const REQUIRED_INPUTS: Record<ModeId, InputKind[]> = {
  fit_predict: ['lin', 'par', 'int'],
  fit_only: ['lin', 'par'],
  predict_only: ['var', 'int'],
};

function shortName(path: string | null): string {
  if (!path) return '';
  const parts = path.split(/[\\/]/);
  return parts[parts.length - 1] || path;
}

function replaceConstraintOnLine(text: string, lineNo: number, nextConstraint: string): string | null {
  const eol = text.includes('\r\n') ? '\r\n' : '\n';
  const lines = text.split(/\r?\n/);
  const idx = lineNo - 1;
  if (idx < 3 || idx >= lines.length) return null;
  const line = lines[idx];
  const slash = line.indexOf('/');
  const head = slash === -1 ? line : line.slice(0, slash);
  const matches = [...head.matchAll(/[^\s,]+/g)];
  if (matches.length < 3) return null;
  const target = matches[2];
  if (target.index === undefined) return null;
  lines[idx] = line.slice(0, target.index) + nextConstraint + line.slice(target.index + target[0].length);
  return lines.join(eol);
}

function findParamOccurrence(
  params: ParParameter[],
  lineNo: number,
): { param: ParParameter; occurrence: number } | null {
  const counts = new Map<string, number>();
  for (const p of params) {
    const occ = (counts.get(p.code) ?? 0) + 1;
    counts.set(p.code, occ);
    if (p.line_no === lineNo) {
      return { param: p, occurrence: occ };
    }
  }
  return null;
}

function findMatchingLatestLineNo(
  params: ParParameter[],
  code: string,
  occurrence: number,
): number | null {
  let seen = 0;
  for (const p of params) {
    if (p.code === code) {
      seen += 1;
      if (seen === occurrence) return p.line_no;
    }
  }
  return null;
}

type OpsConflictIntent =
  | {
      type: 'par_param';
      op: 'set_value' | 'set_constraint';
      originalLineNo: number;
      code: string;
      occurrence: number;
      comment: string;
      value: string;
    }
  | {
      type: 'par_add';
      code: string;
      value: string;
      constraint: string;
      comment?: string;
    }
  | {
      type: 'int_fields';
      ops: IntDraftOp[];
    };

interface LoadedDraftSnapshot {
  workspaceId: string;
  kind: DraftKind;
  draft: DraftData;
  etag: string;
}

interface ConflictState {
  workspaceId: string;
  kind: DraftKind;
  action: 'save' | 'discard' | 'ops';
  opsIntent?: OpsConflictIntent;
  selectedTargetLineNo?: number | null;
  latest: DraftWithEtag;
  showCompare: boolean;
}

interface WorkspaceViewProps {
  workspace: WorkspaceData;
  preflight: PreflightData | null;
  preflightLoading: boolean;
  lang: Lang;
  canSaveConfig: boolean;
  canChooseInput: boolean;
  canReadDraft: boolean;
  canWriteDraft: boolean;
  canWriteOps: boolean;
  canDiscardDraft: boolean;
  parentRunLabel: string | null;
  activeDraftKind: DraftKind;
  onChangeDraftKind: (kind: DraftKind) => void;
  onSaveConfig: (config: ProjectConfig) => Promise<void>;
  onBrowseInput: (kind: InputKind) => Promise<void>;
  onRecheckPreflight: () => Promise<void>;
  loadDraft: (kind: DraftKind, workspaceId: string) => Promise<DraftWithEtag>;
  saveDraftText: (kind: DraftKind, text: string, etag: string, workspaceId: string) => Promise<DraftWithEtag>;
  saveDraftOps: (
    kind: 'par' | 'int',
    ops: DraftOp[],
    etag: string,
    workspaceId: string,
  ) => Promise<DraftWithEtag>;
  discardDraft: (kind: DraftKind, etag: string, workspaceId: string) => Promise<DraftWithEtag>;
  onNotify: (level: 'info' | 'success' | 'warn' | 'danger', message: string) => void;
  draftReloadSignal: number;
}

export function WorkspaceView({
  workspace,
  preflight,
  preflightLoading,
  lang,
  canSaveConfig,
  canChooseInput,
  canReadDraft,
  canWriteDraft,
  canWriteOps,
  canDiscardDraft,
  parentRunLabel,
  activeDraftKind,
  onChangeDraftKind,
  onSaveConfig,
  onBrowseInput,
  onRecheckPreflight,
  loadDraft,
  saveDraftText,
  saveDraftOps,
  discardDraft,
  onNotify,
  draftReloadSignal,
}: WorkspaceViewProps) {
  const [showFullPaths, setShowFullPaths] = useState(false);
  const [localConfig, setLocalConfig] = useState<ProjectConfig>(workspace.config);
  const [configSaving, setConfigSaving] = useState(false);

  // Draft editor state (snapshot strictly bound to workspace_id + kind + etag)
  const [loadedDraft, setLoadedDraft] = useState<LoadedDraftSnapshot | null>(null);
  const [localText, setLocalText] = useState('');
  const [draftLoading, setDraftLoading] = useState(false);
  const [draftSaving, setDraftSaving] = useState(false);
  const [draftMissing, setDraftMissing] = useState(false);
  const [conflict, setConflict] = useState<ConflictState | null>(null);
  const [activeLine, setActiveLine] = useState(1);

  // Phase 2 structured op states (PAR inline edit, PAR add parameter, INT fields)
  const [editingCell, setEditingCell] = useState<{
    lineNo: number;
    field: 'value' | 'constraint';
    value: string;
  } | null>(null);
  const [addParamOpen, setAddParamOpen] = useState(false);
  const [newParamCode, setNewParamCode] = useState('');
  const [newParamValue, setNewParamValue] = useState('');
  const [newParamConstraint, setNewParamConstraint] = useState('1D+5');
  const [newParamComment, setNewParamComment] = useState('');
  const [intFields, setIntFields] = useState<{ fqlim: string; fend: string; temp: string }>({
    fqlim: '',
    fend: '',
    temp: '',
  });

  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const gutterRef = useRef<HTMLDivElement | null>(null);
  const draftSectionRef = useRef<HTMLDivElement | null>(null);
  const workspaceIdRef = useRef(workspace.workspace_id);
  const activeDraftKindRef = useRef<DraftKind>(activeDraftKind);
  const loadedDraftRef = useRef<LoadedDraftSnapshot | null>(null);
  const draftReqSeqRef = useRef(0);
  const draftSaveSeqRef = useRef(0);
  const configSaveSeqRef = useRef(0);
  workspaceIdRef.current = workspace.workspace_id;
  activeDraftKindRef.current = activeDraftKind;
  loadedDraftRef.current = loadedDraft;

  const activeDraftRecord =
    loadedDraft &&
    loadedDraft.workspaceId === workspace.workspace_id &&
    loadedDraft.kind === activeDraftKind
      ? loadedDraft
      : null;
  const serverDraft = activeDraftRecord?.draft ?? null;
  const etag = activeDraftRecord?.etag ?? '';
  const isDraftReady = Boolean(activeDraftRecord && etag && !draftLoading && !draftMissing);

  const isSameDraftTarget = (reqWorkspaceId: string, reqKind: DraftKind, saveSeq?: number) =>
    workspaceIdRef.current === reqWorkspaceId &&
    activeDraftKindRef.current === reqKind &&
    (saveSeq === undefined || draftSaveSeqRef.current === saveSeq);

  const hasLoadedTargetForWrite = (reqWorkspaceId: string, reqKind: DraftKind, matchEtag: string) => {
    const snap = loadedDraftRef.current;
    return Boolean(
      snap &&
        snap.workspaceId === reqWorkspaceId &&
        snap.kind === reqKind &&
        workspaceIdRef.current === reqWorkspaceId &&
        activeDraftKindRef.current === reqKind &&
        matchEtag,
    );
  };

  useEffect(() => {
    configSaveSeqRef.current += 1;
    setConfigSaving(false);
    setLocalConfig(workspace.config);
  }, [workspace.workspace_id, workspace.config]);

  useEffect(() => {
    setEditingCell(null);
    setAddParamOpen(false);
    if (serverDraft?.kind === 'int') {
      setIntFields({
        fqlim: serverDraft.parsed.fqlim !== null ? String(serverDraft.parsed.fqlim) : '',
        fend: serverDraft.parsed.fend !== null ? String(serverDraft.parsed.fend) : '',
        temp: serverDraft.parsed.temp !== null ? String(serverDraft.parsed.temp) : '',
      });
    }
  }, [serverDraft]);

  const isConfigDirty = useMemo(
    () => JSON.stringify(localConfig) !== JSON.stringify(workspace.config),
    [localConfig, workspace.config],
  );

  const isDraftDirty = isDraftReady && serverDraft !== null && localText !== serverDraft.text;

  const fetchActiveDraft = async (kind: DraftKind, preserveIfDirty = false) => {
    if (!canReadDraft) return;
    const reqWorkspaceId = workspaceIdRef.current;
    const reqSeq = ++draftReqSeqRef.current;
    setDraftLoading(true);
    setDraftMissing(false);
    try {
      const res = await loadDraft(kind, reqWorkspaceId);
      if (
        !isSameDraftTarget(reqWorkspaceId, kind) ||
        reqSeq !== draftReqSeqRef.current
      ) {
        return;
      }
      const nextSnap: LoadedDraftSnapshot = {
        workspaceId: reqWorkspaceId,
        kind,
        draft: res.draft,
        etag: res.etag,
      };
      setLoadedDraft(nextSnap);
      loadedDraftRef.current = nextSnap;
      if (!preserveIfDirty) {
        setLocalText(res.draft.text);
        setConflict(null);
      }
    } catch (err) {
      if (
        !isSameDraftTarget(reqWorkspaceId, kind) ||
        reqSeq !== draftReqSeqRef.current
      ) {
        return;
      }
      if (err instanceof ApiClientError && err.code === 'draft.source_missing') {
        setLoadedDraft(null);
        loadedDraftRef.current = null;
        setLocalText('');
        setConflict(null);
        setDraftMissing(true);
      } else {
        const msg =
          err instanceof ApiClientError ? formatApiError(lang, err.code, err.params) : String(err);
        onNotify('danger', `${tr(lang, 'toast.errorPrefix')}: ${msg}`);
      }
    } finally {
      if (isSameDraftTarget(reqWorkspaceId, kind) && reqSeq === draftReqSeqRef.current) {
        setDraftLoading(false);
      }
    }
  };

  useEffect(() => {
    draftSaveSeqRef.current += 1;
    setLoadedDraft(null);
    loadedDraftRef.current = null;
    setLocalText('');
    setDraftSaving(false);
    setConflict(null);
    setEditingCell(null);
    setAddParamOpen(false);
    void fetchActiveDraft(activeDraftKind, false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workspace.workspace_id, activeDraftKind, draftReloadSignal]);

  const handleCommitConfig = async (next: ProjectConfig) => {
    setLocalConfig(next);
    if (!canSaveConfig) return;
    const reqWorkspaceId = workspaceIdRef.current;
    const reqSeq = ++configSaveSeqRef.current;
    setConfigSaving(true);
    try {
      await onSaveConfig(next);
    } finally {
      if (workspaceIdRef.current === reqWorkspaceId && configSaveSeqRef.current === reqSeq) {
        setConfigSaving(false);
      }
    }
  };

  const handleSaveDraft = async (overrideEtag?: string) => {
    if (!canWriteDraft || draftMissing || draftLoading) return;
    const reqWorkspaceId = workspaceIdRef.current;
    const reqKind = activeDraftKindRef.current;
    const matchEtag = overrideEtag ?? loadedDraftRef.current?.etag ?? '';
    if (!hasLoadedTargetForWrite(reqWorkspaceId, reqKind, matchEtag)) return;
    const saveSeq = ++draftSaveSeqRef.current;
    setDraftSaving(true);
    try {
      const res = await saveDraftText(reqKind, localText, matchEtag, reqWorkspaceId);
      if (!isSameDraftTarget(reqWorkspaceId, reqKind, saveSeq)) return;
      const nextSnap: LoadedDraftSnapshot = {
        workspaceId: reqWorkspaceId,
        kind: reqKind,
        draft: res.draft,
        etag: res.etag,
      };
      setLoadedDraft(nextSnap);
      loadedDraftRef.current = nextSnap;
      setLocalText(res.draft.text);
      setConflict(null);
      onNotify('success', tr(lang, 'draft.saved', { kind: reqKind.toUpperCase() }));
    } catch (err) {
      if (!isSameDraftTarget(reqWorkspaceId, reqKind, saveSeq)) return;
      if (err instanceof ApiClientError && err.status === 412 && err.code === 'draft.changed') {
        // Strictly preserve user's unsaved localText and fetch latest server draft!
        try {
          const latest = await loadDraft(reqKind, reqWorkspaceId);
          if (!isSameDraftTarget(reqWorkspaceId, reqKind, saveSeq)) return;
          setConflict({
            workspaceId: reqWorkspaceId,
            kind: reqKind,
            action: 'save',
            latest,
            showCompare: false,
          });
        } catch {
          if (isSameDraftTarget(reqWorkspaceId, reqKind, saveSeq)) {
            onNotify('danger', `${tr(lang, 'toast.errorPrefix')}: draft.changed`);
          }
        }
      } else {
        const msg =
          err instanceof ApiClientError ? formatApiError(lang, err.code, err.params) : String(err);
        onNotify('danger', `${tr(lang, 'toast.errorPrefix')}: ${msg}`);
      }
    } finally {
      if (isSameDraftTarget(reqWorkspaceId, reqKind, saveSeq)) {
        setDraftSaving(false);
      }
    }
  };

  const handleApplyOps = async (
    kind: 'par' | 'int',
    ops: DraftOp[],
    intent: OpsConflictIntent,
    overrideEtag?: string,
  ): Promise<boolean> => {
    if (!canWriteOps || draftMissing || draftLoading || ops.length === 0) return false;
    const reqWorkspaceId = workspaceIdRef.current;
    const matchEtag = overrideEtag ?? loadedDraftRef.current?.etag ?? '';
    if (!hasLoadedTargetForWrite(reqWorkspaceId, kind, matchEtag)) return false;
    if (isDraftDirty && !overrideEtag) {
      onNotify('warn', tr(lang, 'draft.opsDirtyGuard'));
      return false;
    }
    const saveSeq = ++draftSaveSeqRef.current;
    setDraftSaving(true);
    try {
      const res = await saveDraftOps(kind, ops, matchEtag, reqWorkspaceId);
      if (!isSameDraftTarget(reqWorkspaceId, kind, saveSeq)) return false;
      const nextSnap: LoadedDraftSnapshot = {
        workspaceId: reqWorkspaceId,
        kind,
        draft: res.draft,
        etag: res.etag,
      };
      setLoadedDraft(nextSnap);
      loadedDraftRef.current = nextSnap;
      setLocalText(res.draft.text);
      setConflict(null);
      setEditingCell(null);
      setAddParamOpen(false);
      onNotify('success', tr(lang, 'draft.opsApplied', { kind: kind.toUpperCase() }));
      return true;
    } catch (err) {
      if (!isSameDraftTarget(reqWorkspaceId, kind, saveSeq)) return false;
      if (err instanceof ApiClientError && err.status === 412 && err.code === 'draft.changed') {
        try {
          const latest = await loadDraft(kind, reqWorkspaceId);
          if (!isSameDraftTarget(reqWorkspaceId, kind, saveSeq)) return false;
          let matchedLineNo: number | null = null;
          if (intent.type === 'par_param' && latest.draft.kind === 'par') {
            matchedLineNo = findMatchingLatestLineNo(
              latest.draft.parsed.parameters,
              intent.code,
              intent.occurrence,
            );
          }
          setConflict({
            workspaceId: reqWorkspaceId,
            kind,
            action: 'ops',
            opsIntent: intent,
            selectedTargetLineNo: matchedLineNo,
            latest,
            showCompare: false,
          });
        } catch {
          if (isSameDraftTarget(reqWorkspaceId, kind, saveSeq)) {
            onNotify('danger', `${tr(lang, 'toast.errorPrefix')}: draft.changed`);
          }
        }
      } else {
        const msg =
          err instanceof ApiClientError ? formatApiError(lang, err.code, err.params) : String(err);
        onNotify('danger', `${tr(lang, 'toast.errorPrefix')}: ${msg}`);
      }
      return false;
    } finally {
      if (isSameDraftTarget(reqWorkspaceId, kind, saveSeq)) {
        setDraftSaving(false);
      }
    }
  };

  const handleDiscardDraft = async (overrideEtag?: string) => {
    if (!canDiscardDraft || draftMissing || draftLoading) return;
    const reqWorkspaceId = workspaceIdRef.current;
    const reqKind = activeDraftKindRef.current;
    const matchEtag = overrideEtag ?? loadedDraftRef.current?.etag ?? '';
    if (!hasLoadedTargetForWrite(reqWorkspaceId, reqKind, matchEtag)) return;
    const saveSeq = ++draftSaveSeqRef.current;
    setDraftSaving(true);
    try {
      const res = await discardDraft(reqKind, matchEtag, reqWorkspaceId);
      if (!isSameDraftTarget(reqWorkspaceId, reqKind, saveSeq)) return;
      const nextSnap: LoadedDraftSnapshot = {
        workspaceId: reqWorkspaceId,
        kind: reqKind,
        draft: res.draft,
        etag: res.etag,
      };
      setLoadedDraft(nextSnap);
      loadedDraftRef.current = nextSnap;
      setLocalText(res.draft.text);
      setConflict(null);
      onNotify('info', tr(lang, 'draft.discarded', { kind: reqKind.toUpperCase() }));
    } catch (err) {
      if (!isSameDraftTarget(reqWorkspaceId, reqKind, saveSeq)) return;
      if (err instanceof ApiClientError && err.status === 412 && err.code === 'draft.changed') {
        try {
          const latest = await loadDraft(reqKind, reqWorkspaceId);
          if (!isSameDraftTarget(reqWorkspaceId, reqKind, saveSeq)) return;
          setConflict({
            workspaceId: reqWorkspaceId,
            kind: reqKind,
            action: 'discard',
            latest,
            showCompare: false,
          });
        } catch {
          if (isSameDraftTarget(reqWorkspaceId, reqKind, saveSeq)) {
            onNotify('danger', `${tr(lang, 'toast.errorPrefix')}: draft.changed`);
          }
        }
      } else {
        const msg =
          err instanceof ApiClientError ? formatApiError(lang, err.code, err.params) : String(err);
        onNotify('danger', `${tr(lang, 'toast.errorPrefix')}: ${msg}`);
      }
    } finally {
      if (isSameDraftTarget(reqWorkspaceId, reqKind, saveSeq)) {
        setDraftSaving(false);
      }
    }
  };

  const jumpToLine = (lineNo: number) => {
    setActiveLine(lineNo);
    const el = textareaRef.current;
    if (!el) return;
    const lines = localText.split(/\r?\n/);
    let offset = 0;
    for (let i = 0; i < Math.min(lineNo - 1, lines.length); i++) {
      offset += lines[i].length + (localText.includes('\r\n') ? 2 : 1);
    }
    el.focus();
    el.setSelectionRange(offset, offset + (lines[lineNo - 1]?.length ?? 0));
    el.scrollTop = Math.max(0, (lineNo - 4) * 20);
    if (gutterRef.current) gutterRef.current.scrollTop = el.scrollTop;
  };

  const canUseParOps =
    canWriteOps && isDraftReady && serverDraft?.kind === 'par' && serverDraft.structured_editable;
  const canUseIntOps =
    canWriteOps && isDraftReady && serverDraft?.kind === 'int' && serverDraft.structured_editable;

  const handleQuickToggleConstraint = (param: ParParameter) => {
    if (!isDraftReady || serverDraft?.kind !== 'par') return;
    const nextVal = param.state === 'fixed' ? '1D+30' : '1D-37';
    if (canUseParOps) {
      const occ = findParamOccurrence(serverDraft.parsed.parameters, param.line_no)?.occurrence ?? 1;
      void handleApplyOps(
        'par',
        [{ op: 'set_constraint', line_no: param.line_no, value: nextVal }],
        {
          type: 'par_param',
          op: 'set_constraint',
          originalLineNo: param.line_no,
          code: param.code,
          occurrence: occ,
          comment: param.comment,
          value: nextVal,
        },
      );
      return;
    }
    const updated = replaceConstraintOnLine(localText, param.line_no, nextVal);
    if (updated !== null) {
      setLocalText(updated);
      jumpToLine(param.line_no);
    }
  };

  const handleCommitInlineCell = () => {
    if (!editingCell || serverDraft?.kind !== 'par') return;
    const trimmed = editingCell.value.trim();
    if (!trimmed) return;
    const match = findParamOccurrence(serverDraft.parsed.parameters, editingCell.lineNo);
    const opName = editingCell.field === 'value' ? 'set_value' : 'set_constraint';
    const op: DraftOp =
      opName === 'set_value'
        ? { op: 'set_value', line_no: editingCell.lineNo, value: trimmed }
        : { op: 'set_constraint', line_no: editingCell.lineNo, value: trimmed };
    void handleApplyOps('par', [op], {
      type: 'par_param',
      op: opName,
      originalLineNo: editingCell.lineNo,
      code: match?.param.code ?? '',
      occurrence: match?.occurrence ?? 1,
      comment: match?.param.comment ?? '',
      value: trimmed,
    });
  };

  const handleAddParameter = () => {
    const code = newParamCode.trim();
    const value = newParamValue.trim();
    const constraint = newParamConstraint.trim();
    const comment = newParamComment.trim();
    if (!code || !value || !constraint) return;
    const op: DraftOp = comment
      ? { op: 'add_parameter', code, value, constraint, comment }
      : { op: 'add_parameter', code, value, constraint };
    void handleApplyOps('par', [op], {
      type: 'par_add',
      code,
      value,
      constraint,
      comment: comment || undefined,
    }).then((ok) => {
      if (ok) {
        setNewParamCode('');
        setNewParamValue('');
        setNewParamComment('');
      }
    });
  };

  const pendingIntOps = useMemo<IntDraftOp[]>(() => {
    if (serverDraft?.kind !== 'int' || !serverDraft.structured_editable) return [];
    const ops: IntDraftOp[] = [];
    const checks: Array<{ field: 'fqlim' | 'fend' | 'temp'; current: number | null; next: string }> = [
      { field: 'fqlim', current: serverDraft.parsed.fqlim, next: intFields.fqlim.trim() },
      { field: 'fend', current: serverDraft.parsed.fend, next: intFields.fend.trim() },
      { field: 'temp', current: serverDraft.parsed.temp, next: intFields.temp.trim() },
    ];
    for (const item of checks) {
      const prevStr = item.current !== null ? String(item.current) : '';
      if (item.next !== '' && item.next !== prevStr) {
        ops.push({ op: 'set_int_field', field: item.field, value: item.next });
      }
    }
    return ops;
  }, [intFields, serverDraft]);

  const handleEditorKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
      e.preventDefault();
      if (canWriteDraft && isDraftReady && !draftSaving) {
        void handleSaveDraft();
      }
    }
  };

  const updateCursorLine = () => {
    const el = textareaRef.current;
    if (!el) return;
    const pos = el.selectionStart;
    const ln = el.value.slice(0, pos).split('\n').length;
    setActiveLine(ln);
  };

  const lineCount = Math.max(1, localText.split('\n').length);
  const requiredKeys = REQUIRED_INPUTS[localConfig.mode_id];

  const preflightBadge = !preflight
    ? null
    : !preflight.can_run
      ? { cls: 'badge-danger', text: tr(lang, 'ws.blocked') }
      : preflight.diagnostics.length > 0 || preflight.requires_duplicate_confirmation
        ? { cls: 'badge-warn', text: tr(lang, 'ws.warn') }
        : { cls: 'badge-success', text: tr(lang, 'ws.ready') };

  return (
    <>
      {/* 1. Live Preflight Card */}
      <div className="panel-card">
        <div className="panel-head">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <span className="panel-title">
              <CheckCircle2 size={15} style={{ color: preflight?.can_run ? 'var(--success)' : 'var(--danger)' }} />
              {tr(lang, 'ws.preflightTitle')}
            </span>
            {preflightBadge && <span className={`badge ${preflightBadge.cls}`}>{preflightBadge.text}</span>}
          </div>
          <button
            type="button"
            className="btn btn-sm"
            disabled={preflightLoading}
            onClick={() => void onRecheckPreflight()}
          >
            <RefreshCw size={12} />
            {tr(lang, 'ws.recheck')}
          </button>
        </div>

        <div className="panel-body">
          {preflight ? (
            <>
              {preflight.diagnostics.length > 0 && (
                <div className="diag-chip-list" style={{ marginBottom: 10 }}>
                  {preflight.diagnostics.map((d, idx) => (
                    <span
                      key={idx}
                      className={`badge ${
                        d.severity === 'error'
                          ? 'badge-danger'
                          : d.severity === 'warning'
                            ? 'badge-warn'
                            : 'badge-accent'
                      }`}
                    >
                      {d.severity === 'info' ? <Info size={11} /> : <AlertTriangle size={11} />}
                      {formatDiagnostic(lang, d)}
                    </span>
                  ))}
                </div>
              )}

              <div className="preflight-grid">
                {preflight.lin && (
                  <div className="preflight-tile">
                    <span className="kpi-label">LIN</span>
                    <span className="mono" style={{ fontSize: 15, fontWeight: 700 }}>
                      {tr(lang, 'kpi.linesVal', { count: preflight.lin.line_count })}
                    </span>
                    <span style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>
                      {tr(lang, 'ws.blends', { count: preflight.lin.blend_group_count })}
                      {preflight.lin.added && preflight.lin.added.length > 0
                        ? ` · ${tr(lang, 'ws.added', { count: preflight.lin.added.reduce((a, b) => a + b.count, 0) })}`
                        : ''}
                      {preflight.lin.removed && preflight.lin.removed.length > 0
                        ? ` · ${tr(lang, 'ws.removed', { count: preflight.lin.removed.reduce((a, b) => a + b.count, 0) })}`
                        : ''}
                    </span>
                    {preflight.lin.duplicates.length > 0 && (
                      <span style={{ fontSize: 11.5, color: 'var(--warn)', fontWeight: 600 }}>
                        {tr(lang, 'ws.dupNeedsConfirm', { count: preflight.lin.duplicate_count })}
                      </span>
                    )}
                  </div>
                )}

                {preflight.par && (
                  <div className="preflight-tile">
                    <span className="kpi-label">PAR</span>
                    <span className="mono" style={{ fontSize: 15, fontWeight: 700 }}>
                      NPAR = {preflight.par.npar ?? '—'}
                    </span>
                    <span style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>
                      {preflight.par.capacity_info
                        ? `NLINE ${preflight.par.capacity_info.old} → ${preflight.par.capacity_info.new}`
                        : tr(lang, 'ws.paramsSub', { count: preflight.par.parameter_count })}
                    </span>
                  </div>
                )}

                {preflight.int && (
                  <div className="preflight-tile">
                    <span className="kpi-label">INT</span>
                    <span className="mono" style={{ fontSize: 14, fontWeight: 700 }}>
                      {preflight.int.fqlim !== null ? `${preflight.int.fqlim} GHz` : '—'}
                    </span>
                    <span className="mono" style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>
                      FEND {preflight.int.fend ?? '—'} · TEMP {preflight.int.temp !== null ? `${preflight.int.temp} K` : '—'}
                    </span>
                  </div>
                )}
              </div>
            </>
          ) : (
            <div style={{ color: 'var(--text-muted)', fontSize: 12 }}>—</div>
          )}
        </div>
      </div>

      {/* 2. Input Files & Run Options */}
      <div className="panel-card">
        <div className="panel-head">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <span className="panel-title">{tr(lang, 'ws.inputsTitle')}</span>
            {parentRunLabel && (
              <span className="badge badge-accent mono">
                <GitBranch size={11} />
                {tr(lang, 'ws.lineageBadge', { label: parentRunLabel })}
              </span>
            )}
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <label className="checkbox-label" style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
              <input
                type="checkbox"
                checked={showFullPaths}
                onChange={(e) => setShowFullPaths(e.target.checked)}
              />
              {tr(lang, 'ws.showFullPaths')}
            </label>
            {canSaveConfig && (
              <button
                type="button"
                className={`btn btn-sm ${isConfigDirty ? 'btn-primary' : ''}`}
                disabled={!isConfigDirty || configSaving}
                onClick={() => void handleCommitConfig(localConfig)}
              >
                <Save size={12} />
                {tr(lang, 'ws.saveConfig')}
              </button>
            )}
          </div>
        </div>

        <div className="panel-body">
          {requiredKeys.map((k) => {
            const rawPath = localConfig.paths[k];
            const isDraftEdited = k !== 'var' && workspace.drafts[k]?.is_edited;
            return (
              <div key={k} className="input-row">
                <span style={{ fontWeight: 600, fontSize: 12.5 }}>{tr(lang, `ws.file.${k}`)}</span>
                <div className="input-path-box" title={rawPath ?? ''}>
                  <span
                    className={`input-path-text ${rawPath ? 'mono' : ''}`}
                    style={{ color: rawPath ? 'var(--text)' : 'var(--text-muted)' }}
                  >
                    {rawPath ? (showFullPaths ? rawPath : shortName(rawPath)) : tr(lang, 'ws.notSelected')}
                  </span>
                  {isDraftEdited && <span className="badge badge-warn">{tr(lang, 'ws.editedPill')}</span>}
                </div>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={!canChooseInput}
                  onClick={() => void onBrowseInput(k)}
                >
                  <FolderSearch size={12} />
                  {tr(lang, 'ws.browse')}
                </button>
                {k !== 'var' ? (
                  <button
                    type="button"
                    className={`btn btn-sm ${activeDraftKind === k ? 'btn-warn' : ''}`}
                    disabled={!canReadDraft}
                    onClick={() => {
                      onChangeDraftKind(k);
                      draftSectionRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
                    }}
                  >
                    <FileCode2 size={12} />
                    {tr(lang, 'ws.openEditor')}
                  </button>
                ) : (
                  <span />
                )}
              </div>
            );
          })}

          <div className="options-grid">
            <div className="input-row" style={{ gridTemplateColumns: '132px minmax(0, 1fr)' }}>
              <span style={{ fontWeight: 600, fontSize: 12.5 }}>{tr(lang, 'ws.noteLabel')}</span>
              <input
                type="text"
                className="text-input"
                value={localConfig.note}
                placeholder={tr(lang, 'ws.notePlaceholder')}
                onChange={(e) => setLocalConfig((c) => ({ ...c, note: e.target.value }))}
                onBlur={() => {
                  if (isConfigDirty) void handleCommitConfig(localConfig);
                }}
              />
            </div>

            {requiredKeys.includes('lin') && (
              <div className="option-inline">
                <label className="checkbox-label">
                  <input
                    type="checkbox"
                    checked={localConfig.check_qn}
                    onChange={(e) => void handleCommitConfig({ ...localConfig, check_qn: e.target.checked })}
                  />
                  {tr(lang, 'ws.checkQn')}
                </label>
                {localConfig.check_qn && (
                  <>
                    <span style={{ color: 'var(--text-muted)', fontSize: 12 }}>{tr(lang, 'ws.perLevel')}</span>
                    <div className="stepper">
                      {[1, 2, 3, 4, 5, 6].map((n) => (
                        <button
                          key={n}
                          type="button"
                          className={localConfig.nq === n ? 'active' : ''}
                          onClick={() => void handleCommitConfig({ ...localConfig, nq: n })}
                        >
                          {n}
                        </button>
                      ))}
                    </div>
                    <span style={{ color: 'var(--text-muted)', fontSize: 12 }}>
                      {tr(lang, 'ws.totalQn', { total: localConfig.nq * 2 })}
                    </span>
                  </>
                )}
              </div>
            )}

            {requiredKeys.includes('int') && (
              <div className="option-inline">
                <label className="checkbox-label">
                  <input
                    type="checkbox"
                    checked={localConfig.publish}
                    onChange={(e) => void handleCommitConfig({ ...localConfig, publish: e.target.checked })}
                  />
                  {tr(lang, 'ws.publishCat')}
                </label>
              </div>
            )}
          </div>
        </div>
      </div>

      {/* 3. Working-Copy Draft Editor with Structured Preview + ETag/If-Match + 412 Conflict Recovery */}
      <div className="panel-card" ref={draftSectionRef}>
        <div className="panel-head">
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
            <span className="panel-title">
              <FileCode2 size={15} style={{ color: 'var(--accent)' }} />
              {tr(lang, 'draft.title')}
            </span>
            <div className="segmented">
              {(['par', 'int', 'lin'] as DraftKind[]).map((k) => (
                <button
                  key={k}
                  type="button"
                  className={`segmented-btn ${activeDraftKind === k ? 'active' : ''}`}
                  onClick={() => onChangeDraftKind(k)}
                >
                  {k.toUpperCase()}
                  {workspace.drafts[k]?.is_edited && (
                    <span
                      style={{
                        width: 6,
                        height: 6,
                        borderRadius: '50%',
                        background: 'var(--warn)',
                      }}
                    />
                  )}
                </button>
              ))}
            </div>
            {etag && <span className="badge badge-neutral mono">{tr(lang, 'draft.etag', { etag })}</span>}
            {isDraftDirty ? (
              <span className="badge badge-warn">{tr(lang, 'draft.unsaved')}</span>
            ) : (
              serverDraft && <span className="badge badge-success">{tr(lang, 'draft.synced')}</span>
            )}
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
            <button
              type="button"
              className="btn btn-sm"
              disabled={draftLoading}
              onClick={() => void fetchActiveDraft(activeDraftKind, false)}
            >
              <RefreshCw size={12} />
              {tr(lang, 'draft.reload')}
            </button>
            {canDiscardDraft && (
              <button
                type="button"
                className="btn btn-sm"
                disabled={!isDraftReady || draftSaving || !serverDraft?.is_edited}
                onClick={() => void handleDiscardDraft()}
              >
                <RotateCcw size={12} />
                {tr(lang, 'draft.discard')}
              </button>
            )}
            {canWriteDraft && (
              <button
                type="button"
                className="btn btn-sm btn-primary"
                disabled={!isDraftReady || draftSaving || !isDraftDirty}
                onClick={() => void handleSaveDraft()}
              >
                <Save size={12} />
                {tr(lang, 'draft.save')}
              </button>
            )}
          </div>
        </div>

        <div className="panel-body">
          <div style={{ fontSize: 12, color: 'var(--text-muted)', marginBottom: 10 }}>
            {tr(lang, 'draft.subtitle')}
          </div>

          {/* 412 draft.changed Conflict Banner (preserves localText / ops intent!) */}
          {conflict && conflict.workspaceId === workspace.workspace_id && conflict.kind === activeDraftKind && (
            <div className="conflict-banner">
              <div style={{ display: 'flex', alignItems: 'center', gap: 7, fontWeight: 700, color: 'var(--danger)' }}>
                <ShieldAlert size={16} />
                <span>{tr(lang, 'draft.conflictTitle')}</span>
              </div>
              <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>{tr(lang, 'draft.conflictBody')}</div>

              {/* Structured ops 412: show preserved edit intent and require re-confirming target row */}
              {conflict.action === 'ops' && conflict.opsIntent && (
                <div
                  style={{
                    padding: '9px 11px',
                    borderRadius: 'var(--radius-xs)',
                    background: 'var(--bg-panel)',
                    border: '1px solid var(--border-strong)',
                    display: 'flex',
                    flexDirection: 'column',
                    gap: 8,
                  }}
                >
                  {conflict.opsIntent.type === 'par_param' && conflict.latest.draft.kind === 'par' ? (
                    <>
                      <div style={{ fontSize: 12, fontWeight: 600 }}>
                        {tr(lang, 'draft.conflictOpsIntentParam', {
                          code: conflict.opsIntent.code,
                          field: tr(
                            lang,
                            conflict.opsIntent.op === 'set_value' ? 'draft.field.value' : 'draft.field.constraint',
                          ),
                          value: conflict.opsIntent.value,
                          line: conflict.opsIntent.originalLineNo,
                        })}
                      </div>
                      {conflict.latest.draft.structured_editable ? (
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                          <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                            {tr(lang, 'draft.conflictTargetRow')}:
                          </span>
                          <select
                            className="select-input mono"
                            style={{ height: 28, fontSize: 12, minWidth: 260 }}
                            value={conflict.selectedTargetLineNo ?? ''}
                            onChange={(e) => {
                              const parsed = e.target.value ? Number(e.target.value) : null;
                              setConflict((c) => (c ? { ...c, selectedTargetLineNo: parsed } : null));
                            }}
                          >
                            <option value="">{tr(lang, 'draft.conflictTargetMissing')}</option>
                            {conflict.latest.draft.parsed.parameters.map((p) => (
                              <option key={`${p.line_no}-${p.code}`} value={p.line_no}>
                                L{p.line_no} · {p.code} = {p.value_raw} [{p.constraint_raw}]
                                {p.comment ? ` / ${p.comment}` : ''}
                              </option>
                            ))}
                          </select>
                        </div>
                      ) : (
                        <div style={{ fontSize: 12, color: 'var(--warn)' }}>
                          {tr(lang, 'draft.conflictNowTextOnly')}
                        </div>
                      )}
                    </>
                  ) : conflict.opsIntent.type === 'par_add' ? (
                    <div style={{ fontSize: 12, fontWeight: 600 }}>
                      {tr(lang, 'draft.conflictOpsIntentAdd', {
                        code: conflict.opsIntent.code,
                        value: conflict.opsIntent.value,
                        constraint: conflict.opsIntent.constraint,
                      })}
                    </div>
                  ) : conflict.opsIntent.type === 'int_fields' ? (
                    <div style={{ fontSize: 12, fontWeight: 600 }}>
                      {tr(lang, 'draft.conflictOpsIntentInt', {
                        summary: conflict.opsIntent.ops.map((o) => `${o.field.toUpperCase()}=${o.value}`).join(', '),
                      })}
                    </div>
                  ) : null}
                </div>
              )}

              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => setConflict((c) => (c ? { ...c, showCompare: !c.showCompare } : null))}
                >
                  {tr(lang, conflict.showCompare ? 'draft.conflictHideDiff' : 'draft.conflictToggleDiff')}
                </button>
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => {
                    const nextSnap: LoadedDraftSnapshot = {
                      workspaceId: conflict.workspaceId,
                      kind: conflict.kind,
                      draft: conflict.latest.draft,
                      etag: conflict.latest.etag,
                    };
                    setLoadedDraft(nextSnap);
                    loadedDraftRef.current = nextSnap;
                    setLocalText(conflict.latest.draft.text);
                    setConflict(null);
                  }}
                >
                  {tr(lang, 'draft.conflictReload')}
                </button>

                {conflict.action === 'ops' && conflict.opsIntent ? (
                  conflict.opsIntent.type === 'par_param' &&
                  conflict.latest.draft.kind === 'par' &&
                  conflict.latest.draft.structured_editable ? (
                    <button
                      type="button"
                      className="btn btn-sm btn-primary"
                      disabled={draftSaving || !conflict.selectedTargetLineNo}
                      onClick={() => {
                        const targetLineNo = conflict.selectedTargetLineNo;
                        if (!targetLineNo || conflict.opsIntent?.type !== 'par_param') return;
                        const latestParams =
                          conflict.latest.draft.kind === 'par' ? conflict.latest.draft.parsed.parameters : [];
                        const targetMatch = findParamOccurrence(latestParams, targetLineNo);
                        const op: DraftOp =
                          conflict.opsIntent.op === 'set_value'
                            ? { op: 'set_value', line_no: targetLineNo, value: conflict.opsIntent.value }
                            : { op: 'set_constraint', line_no: targetLineNo, value: conflict.opsIntent.value };
                        void handleApplyOps(
                          'par',
                          [op],
                          {
                            ...conflict.opsIntent,
                            originalLineNo: targetLineNo,
                            code: targetMatch?.param.code ?? conflict.opsIntent.code,
                            occurrence: targetMatch?.occurrence ?? conflict.opsIntent.occurrence,
                          },
                          conflict.latest.etag,
                        );
                      }}
                    >
                      {tr(lang, 'draft.conflictConfirmTarget')}
                    </button>
                  ) : conflict.opsIntent.type === 'par_add' &&
                    conflict.latest.draft.kind === 'par' &&
                    conflict.latest.draft.structured_editable ? (
                    <button
                      type="button"
                      className="btn btn-sm btn-primary"
                      disabled={draftSaving}
                      onClick={() => {
                        if (conflict.opsIntent?.type !== 'par_add') return;
                        const { code, value, constraint, comment } = conflict.opsIntent;
                        const op: DraftOp = comment
                          ? { op: 'add_parameter', code, value, constraint, comment }
                          : { op: 'add_parameter', code, value, constraint };
                        void handleApplyOps('par', [op], conflict.opsIntent, conflict.latest.etag);
                      }}
                    >
                      {tr(lang, 'draft.conflictReapplyOps')}
                    </button>
                  ) : conflict.opsIntent.type === 'int_fields' &&
                    conflict.latest.draft.kind === 'int' &&
                    conflict.latest.draft.structured_editable ? (
                    <button
                      type="button"
                      className="btn btn-sm btn-primary"
                      disabled={draftSaving}
                      onClick={() => {
                        if (conflict.opsIntent?.type !== 'int_fields') return;
                        void handleApplyOps(
                          'int',
                          conflict.opsIntent.ops,
                          conflict.opsIntent,
                          conflict.latest.etag,
                        );
                      }}
                    >
                      {tr(lang, 'draft.conflictReapplyOps')}
                    </button>
                  ) : null
                ) : (
                  <button
                    type="button"
                    className="btn btn-sm btn-danger"
                    disabled={draftSaving}
                    onClick={() => {
                      if (conflict.action === 'discard') {
                        void handleDiscardDraft(conflict.latest.etag);
                      } else {
                        void handleSaveDraft(conflict.latest.etag);
                      }
                    }}
                  >
                    {tr(lang, 'draft.conflictForceSave')}
                  </button>
                )}
              </div>
              {conflict.showCompare && (
                <div className="conflict-compare-grid">
                  <div>
                    <div style={{ fontSize: 11.5, fontWeight: 600 }}>
                      {tr(lang, 'draft.serverLatest', { etag: conflict.latest.etag })}
                    </div>
                    <pre className="conflict-pre">{conflict.latest.draft.text}</pre>
                  </div>
                  <div>
                    <div style={{ fontSize: 11.5, fontWeight: 600 }}>{tr(lang, 'draft.localUnsaved')}</div>
                    <pre className="conflict-pre">{localText}</pre>
                  </div>
                </div>
              )}
            </div>
          )}

          {draftMissing ? (
            <div className="empty-state" style={{ padding: '24px 12px' }}>
              {tr(lang, 'draft.sourceMissing', { kind: activeDraftKind.toUpperCase() })}
            </div>
          ) : (
            <>
              {/* Structured Inspector Section */}
              {serverDraft?.kind === 'par' && (
                <div style={{ marginBottom: 12 }}>
                  {canUseParOps && isDraftDirty && (
                    <div className="ops-dirty-banner">
                      <AlertTriangle size={14} />
                      <span>{tr(lang, 'draft.opsDirtyGuard')}</span>
                    </div>
                  )}
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      gap: 8,
                      marginBottom: 8,
                      flexWrap: 'wrap',
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                      {serverDraft.parsed.control && (
                        <span className="badge badge-accent mono">
                          {tr(lang, 'draft.parControl', {
                            line: serverDraft.parsed.control.line_no,
                            npar: serverDraft.parsed.control.npar,
                            nline: serverDraft.parsed.control.nline,
                          })}
                        </span>
                      )}
                      <span style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>
                        {tr(lang, canUseParOps ? 'draft.parHintOps' : 'draft.parHint')}
                      </span>
                    </div>
                    {canUseParOps && (
                      <button
                        type="button"
                        className="btn btn-sm"
                        disabled={draftSaving || isDraftDirty}
                        onClick={() => setAddParamOpen((v) => !v)}
                      >
                        <Plus size={12} />
                        {tr(lang, 'draft.addParam')}
                      </button>
                    )}
                  </div>
                  {serverDraft.parsed.parameters.length > 0 && (
                    <div
                      className="data-table-wrap"
                      style={{ maxHeight: 220, border: '1px solid var(--border)', borderRadius: 'var(--radius-sm)' }}
                    >
                      <table className="data-table">
                        <thead>
                          <tr>
                            <th className="num">{tr(lang, 'draft.col.line')}</th>
                            <th>{tr(lang, 'draft.col.code')}</th>
                            <th className="num">{tr(lang, 'draft.col.value')}</th>
                            <th className="num">{tr(lang, 'draft.col.constraint')}</th>
                            <th>{tr(lang, 'draft.col.state')}</th>
                            <th>{tr(lang, 'draft.col.comment')}</th>
                            {(canWriteDraft || canUseParOps) && <th>{tr(lang, 'draft.col.quick')}</th>}
                          </tr>
                        </thead>
                        <tbody>
                          {serverDraft.parsed.parameters.map((p) => {
                            const isEditingVal =
                              editingCell?.lineNo === p.line_no && editingCell.field === 'value';
                            const isEditingCon =
                              editingCell?.lineNo === p.line_no && editingCell.field === 'constraint';
                            return (
                              <tr
                                key={`${p.line_no}-${p.code}`}
                                style={{ cursor: 'pointer' }}
                                onClick={() => jumpToLine(p.line_no)}
                              >
                                <td className="mono num">{p.line_no}</td>
                                <td className="mono" style={{ fontWeight: 700 }}>
                                  {p.code}
                                </td>
                                <td className="mono num" onClick={(e) => canUseParOps && e.stopPropagation()}>
                                  {isEditingVal ? (
                                    <span className="inline-op-cell">
                                      <input
                                        type="text"
                                        className="inline-op-input"
                                        autoFocus
                                        value={editingCell.value}
                                        onChange={(e) =>
                                          setEditingCell({ ...editingCell, value: e.target.value })
                                        }
                                        onKeyDown={(e) => {
                                          if (e.key === 'Enter') handleCommitInlineCell();
                                          if (e.key === 'Escape') setEditingCell(null);
                                        }}
                                      />
                                      <button
                                        type="button"
                                        className="btn btn-sm btn-primary"
                                        style={{ height: 22, padding: '0 6px' }}
                                        disabled={draftSaving}
                                        onClick={handleCommitInlineCell}
                                      >
                                        <Check size={11} />
                                      </button>
                                      <button
                                        type="button"
                                        className="btn btn-sm btn-ghost"
                                        style={{ height: 22, padding: '0 4px' }}
                                        onClick={() => setEditingCell(null)}
                                      >
                                        <X size={11} />
                                      </button>
                                    </span>
                                  ) : (
                                    <span className="inline-op-cell">
                                      <span>{p.value_raw}</span>
                                      {canUseParOps && (
                                        <button
                                          type="button"
                                          className="btn btn-sm btn-ghost"
                                          style={{ height: 20, padding: '0 4px' }}
                                          disabled={draftSaving || isDraftDirty}
                                          title={tr(lang, 'draft.col.value')}
                                          onClick={() =>
                                            setEditingCell({
                                              lineNo: p.line_no,
                                              field: 'value',
                                              value: p.value_raw,
                                            })
                                          }
                                        >
                                          <Pencil size={10} />
                                        </button>
                                      )}
                                    </span>
                                  )}
                                </td>
                                <td className="mono num" onClick={(e) => canUseParOps && e.stopPropagation()}>
                                  {isEditingCon ? (
                                    <span className="inline-op-cell">
                                      <input
                                        type="text"
                                        className="inline-op-input"
                                        autoFocus
                                        value={editingCell.value}
                                        onChange={(e) =>
                                          setEditingCell({ ...editingCell, value: e.target.value })
                                        }
                                        onKeyDown={(e) => {
                                          if (e.key === 'Enter') handleCommitInlineCell();
                                          if (e.key === 'Escape') setEditingCell(null);
                                        }}
                                      />
                                      <button
                                        type="button"
                                        className="btn btn-sm btn-primary"
                                        style={{ height: 22, padding: '0 6px' }}
                                        disabled={draftSaving}
                                        onClick={handleCommitInlineCell}
                                      >
                                        <Check size={11} />
                                      </button>
                                      <button
                                        type="button"
                                        className="btn btn-sm btn-ghost"
                                        style={{ height: 22, padding: '0 4px' }}
                                        onClick={() => setEditingCell(null)}
                                      >
                                        <X size={11} />
                                      </button>
                                    </span>
                                  ) : (
                                    <span className="inline-op-cell">
                                      <span>{p.constraint_raw}</span>
                                      {canUseParOps && (
                                        <button
                                          type="button"
                                          className="btn btn-sm btn-ghost"
                                          style={{ height: 20, padding: '0 4px' }}
                                          disabled={draftSaving || isDraftDirty}
                                          title={tr(lang, 'draft.col.constraint')}
                                          onClick={() =>
                                            setEditingCell({
                                              lineNo: p.line_no,
                                              field: 'constraint',
                                              value: p.constraint_raw,
                                            })
                                          }
                                        >
                                          <Pencil size={10} />
                                        </button>
                                      )}
                                    </span>
                                  )}
                                </td>
                                <td>
                                  <span
                                    className={`badge ${
                                      p.state === 'free'
                                        ? 'badge-accent'
                                        : p.state === 'linked'
                                          ? 'badge-warn'
                                          : 'badge-neutral'
                                    }`}
                                  >
                                    {tr(lang, `draft.state.${p.state}`)}
                                  </span>
                                </td>
                                <td style={{ color: 'var(--text-secondary)' }}>{p.comment || '—'}</td>
                                {(canWriteDraft || canUseParOps) && (
                                  <td onClick={(e) => e.stopPropagation()}>
                                    {p.state !== 'linked' && (
                                      <button
                                        type="button"
                                        className="btn btn-sm"
                                        style={{ height: 22, padding: '0 7px', fontSize: 11 }}
                                        disabled={!isDraftReady || draftSaving || (canUseParOps && isDraftDirty)}
                                        onClick={() => handleQuickToggleConstraint(p)}
                                      >
                                        {tr(lang, p.state === 'fixed' ? 'draft.toggleFree' : 'draft.toggleFix')}
                                      </button>
                                    )}
                                  </td>
                                )}
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  )}

                  {canUseParOps && addParamOpen && (
                    <div className="add-param-form">
                      <input
                        type="text"
                        className="text-input mono"
                        value={newParamCode}
                        onChange={(e) => setNewParamCode(e.target.value)}
                        placeholder={tr(lang, 'draft.addParamCodePlaceholder')}
                      />
                      <input
                        type="text"
                        className="text-input mono"
                        value={newParamValue}
                        onChange={(e) => setNewParamValue(e.target.value)}
                        placeholder={tr(lang, 'draft.addParamValuePlaceholder')}
                      />
                      <input
                        type="text"
                        className="text-input mono"
                        value={newParamConstraint}
                        onChange={(e) => setNewParamConstraint(e.target.value)}
                        placeholder={tr(lang, 'draft.addParamConstraintPlaceholder')}
                      />
                      <input
                        type="text"
                        className="text-input"
                        value={newParamComment}
                        onChange={(e) => setNewParamComment(e.target.value)}
                        placeholder={tr(lang, 'draft.addParamCommentPlaceholder')}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') handleAddParameter();
                        }}
                      />
                      <div style={{ display: 'flex', gap: 6 }}>
                        <button
                          type="button"
                          className="btn btn-sm btn-primary"
                          disabled={
                            draftSaving ||
                            isDraftDirty ||
                            !newParamCode.trim() ||
                            !newParamValue.trim() ||
                            !newParamConstraint.trim()
                          }
                          onClick={handleAddParameter}
                        >
                          {tr(lang, 'draft.addParamSubmit')}
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => setAddParamOpen(false)}
                        >
                          {tr(lang, 'draft.addParamCancel')}
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              )}

              {serverDraft?.kind === 'int' && (
                <div style={{ marginBottom: 12 }}>
                  {!serverDraft.structured_editable ? (
                    <div
                      style={{
                        padding: '8px 11px',
                        borderRadius: 'var(--radius-sm)',
                        background: 'var(--warn-soft)',
                        color: 'var(--warn)',
                        fontSize: 12,
                        display: 'flex',
                        alignItems: 'center',
                        gap: 7,
                      }}
                    >
                      <AlertTriangle size={14} />
                      <span>{tr(lang, 'draft.intAmbiguous')}</span>
                    </div>
                  ) : (
                    <>
                      {canUseIntOps && isDraftDirty && (
                        <div className="ops-dirty-banner">
                          <AlertTriangle size={14} />
                          <span>{tr(lang, 'draft.opsDirtyGuard')}</span>
                        </div>
                      )}
                      <div className="preflight-grid" style={{ marginTop: 0 }}>
                        <div className="preflight-tile">
                          <span className="kpi-label">{tr(lang, 'draft.intFqlim')}</span>
                          {canUseIntOps ? (
                            <input
                              type="text"
                              className="text-input mono"
                              value={intFields.fqlim}
                              disabled={draftSaving || isDraftDirty}
                              onChange={(e) => setIntFields((f) => ({ ...f, fqlim: e.target.value }))}
                              onKeyDown={(e) => {
                                if (e.key === 'Enter' && pendingIntOps.length > 0) {
                                  void handleApplyOps('int', pendingIntOps, {
                                    type: 'int_fields',
                                    ops: pendingIntOps,
                                  });
                                }
                              }}
                            />
                          ) : (
                            <span className="mono" style={{ fontSize: 15, fontWeight: 700 }}>
                              {serverDraft.parsed.fqlim !== null ? `${serverDraft.parsed.fqlim} GHz` : '—'}
                            </span>
                          )}
                        </div>
                        <div className="preflight-tile">
                          <span className="kpi-label">{tr(lang, 'draft.intFend')}</span>
                          {canUseIntOps ? (
                            <input
                              type="text"
                              className="text-input mono"
                              value={intFields.fend}
                              disabled={draftSaving || isDraftDirty}
                              onChange={(e) => setIntFields((f) => ({ ...f, fend: e.target.value }))}
                              onKeyDown={(e) => {
                                if (e.key === 'Enter' && pendingIntOps.length > 0) {
                                  void handleApplyOps('int', pendingIntOps, {
                                    type: 'int_fields',
                                    ops: pendingIntOps,
                                  });
                                }
                              }}
                            />
                          ) : (
                            <span className="mono" style={{ fontSize: 15, fontWeight: 700 }}>
                              {serverDraft.parsed.fend ?? '—'}
                            </span>
                          )}
                        </div>
                        <div className="preflight-tile">
                          <span className="kpi-label">{tr(lang, 'draft.intTemp')}</span>
                          {canUseIntOps ? (
                            <input
                              type="text"
                              className="text-input mono"
                              value={intFields.temp}
                              disabled={draftSaving || isDraftDirty}
                              onChange={(e) => setIntFields((f) => ({ ...f, temp: e.target.value }))}
                              onKeyDown={(e) => {
                                if (e.key === 'Enter' && pendingIntOps.length > 0) {
                                  void handleApplyOps('int', pendingIntOps, {
                                    type: 'int_fields',
                                    ops: pendingIntOps,
                                  });
                                }
                              }}
                            />
                          ) : (
                            <span className="mono" style={{ fontSize: 15, fontWeight: 700 }}>
                              {serverDraft.parsed.temp !== null ? `${serverDraft.parsed.temp} K` : '—'}
                            </span>
                          )}
                        </div>
                      </div>
                      {canUseIntOps && (
                        <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 8 }}>
                          <button
                            type="button"
                            className="btn btn-sm btn-primary"
                            disabled={draftSaving || isDraftDirty || pendingIntOps.length === 0}
                            onClick={() =>
                              void handleApplyOps('int', pendingIntOps, {
                                type: 'int_fields',
                                ops: pendingIntOps,
                              })
                            }
                          >
                            <Save size={12} />
                            {tr(lang, 'draft.intApply')}
                          </button>
                        </div>
                      )}
                    </>
                  )}
                </div>
              )}

              {serverDraft?.kind === 'lin' && (
                <div style={{ marginBottom: 10, fontSize: 12, color: 'var(--text-secondary)' }}>
                  {tr(lang, 'draft.linPreview', {
                    count: serverDraft.parsed.line_count,
                    shown: serverDraft.parsed.preview.length,
                  })}
                </div>
              )}

              {/* Monospace Code Editor with Synced Line-Number Gutter */}
              <div className="code-editor-shell">
                <div className="code-gutter" ref={gutterRef}>
                  {Array.from({ length: lineCount }, (_, i) => (
                    <div key={i + 1} className={`code-gutter-line ${activeLine === i + 1 ? 'active' : ''}`}>
                      {i + 1}
                    </div>
                  ))}
                </div>
                <textarea
                  ref={textareaRef}
                  className="code-textarea"
                  value={activeDraftRecord ? localText : ''}
                  spellCheck={false}
                  readOnly={!canWriteDraft || !isDraftReady}
                  onChange={(e) => {
                    setLocalText(e.target.value);
                    updateCursorLine();
                  }}
                  onClick={updateCursorLine}
                  onKeyUp={updateCursorLine}
                  onKeyDown={handleEditorKeyDown}
                  onScroll={(e) => {
                    if (gutterRef.current) gutterRef.current.scrollTop = e.currentTarget.scrollTop;
                  }}
                />
              </div>
            </>
          )}
        </div>
      </div>
    </>
  );
}
