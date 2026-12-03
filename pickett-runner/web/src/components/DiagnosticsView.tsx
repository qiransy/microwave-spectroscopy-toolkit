import { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowUpDown,
  Copy,
  Download,
  FileText,
  FolderOpen,
  GitBranch,
  GitCompareArrows,
  History,
  Info,
  Pin,
  PinOff,
  RotateCcw,
  Save,
  Search,
  Sparkles,
  Star,
  Tag,
  X,
} from 'lucide-react';
import type {
  ArtifactAction,
  Lang,
  ResidualRow,
  RunDetailData,
  RunMetaPatch,
  RunsListData,
  RunSummary,
} from '../api/types';
import { formatApiError, formatDiagnostic, statusLabel, tr } from '../i18n';
import { ConvergenceTrajectoryChart, ResidualOutlierRadar } from './Charts';

type ResidualFilter = 'all' | 'err' | 'warn' | 'ir';
type SortKey = 'ratio' | 'record_no' | 'observed' | 'difference';

interface DiagnosticsViewProps {
  runsData: RunsListData | null;
  selectedRunId: string | null;
  detail: RunDetailData | null;
  loading: boolean;
  lang: Lang;
  canExportText: boolean;
  canOpenArtifact: boolean;
  canPublish: boolean;
  canReuse: boolean;
  canCompare: boolean;
  canEditMeta: boolean;
  jobBusy: boolean;
  publishing: boolean;
  reusing: boolean;
  onSelectRun: (runId: string) => void;
  onCopySummary: () => void;
  onExportSummary: () => void;
  onOpenArtifact: (action: ArtifactAction, runId: string) => void;
  onPublishRun: (runId: string) => void;
  onReuseFittedPar: (runId: string) => void;
  onRequestReuseInputs: (run: RunSummary) => void;
  onCompareRun: (runId: string) => void;
  onPatchRunMeta: (runId: string, patch: RunMetaPatch) => Promise<boolean>;
}

export function DiagnosticsView({
  runsData,
  selectedRunId,
  detail,
  loading,
  lang,
  canExportText,
  canOpenArtifact,
  canPublish,
  canReuse,
  canCompare,
  canEditMeta,
  jobBusy,
  publishing,
  reusing,
  onSelectRun,
  onCopySummary,
  onExportSummary,
  onOpenArtifact,
  onPublishRun,
  onReuseFittedPar,
  onRequestReuseInputs,
  onCompareRun,
  onPatchRunMeta,
}: DiagnosticsViewProps) {
  const [resFilter, setResFilter] = useState<ResidualFilter>('all');
  const [resQuery, setResQuery] = useState('');
  const [sortKey, setSortKey] = useState<SortKey>('ratio');
  const [sortDesc, setSortDesc] = useState(true);
  const [paramsMode, setParamsMode] = useState<'table' | 'raw'>('table');
  const [flashRecordNo, setFlashRecordNo] = useState<number | null>(null);
  const [metaOpen, setMetaOpen] = useState(false);
  const [metaSaving, setMetaSaving] = useState(false);
  const [noteDraft, setNoteDraft] = useState('');
  const [tagsDraft, setTagsDraft] = useState<string[]>([]);
  const [tagInput, setTagInput] = useState('');
  const rowRefs = useRef<Map<number, HTMLTableRowElement>>(new Map());

  const summary = detail?.summary ?? null;
  // Disable all run-scoped mutations until loaded detail.summary.run_id matches selectedRunId
  const isDetailStale = !summary || !selectedRunId || summary.run_id !== selectedRunId;
  const isCurrentPublished = Boolean(
    summary && runsData?.current_published_run_id && summary.run_id === runsData.current_published_run_id,
  );
  const parentRun = useMemo(() => {
    if (!summary?.parent_run_id) return null;
    return runsData?.items.find((r) => r.run_id === summary.parent_run_id) ?? null;
  }, [runsData, summary?.parent_run_id]);

  useEffect(() => {
    if (summary && selectedRunId && summary.run_id === selectedRunId) {
      setNoteDraft(summary.note ?? '');
      setTagsDraft(summary.tags ?? []);
      setTagInput('');
    }
    setMetaOpen(false);
  }, [selectedRunId, summary?.run_id]);

  const commitTagInput = (raw: string, base: string[]): string[] => {
    const pieces = raw
      .split(/[,，]/)
      .map((s) => s.trim())
      .filter(Boolean);
    if (pieces.length === 0) return base;
    const next = [...base];
    for (const p of pieces) {
      if (!next.includes(p)) next.push(p);
    }
    return next;
  };

  const handleSaveMeta = async () => {
    if (!summary || !canEditMeta || isDetailStale) return;
    const finalTags = commitTagInput(tagInput, tagsDraft);
    setTagsDraft(finalTags);
    setTagInput('');
    setMetaSaving(true);
    try {
      const ok = await onPatchRunMeta(summary.run_id, {
        note: noteDraft,
        tags: finalTags,
      });
      if (ok) {
        setMetaOpen(false);
      }
    } finally {
      setMetaSaving(false);
    }
  };

  const handleTogglePin = async () => {
    if (!summary || !canEditMeta || isDetailStale) return;
    setMetaSaving(true);
    try {
      await onPatchRunMeta(summary.run_id, { pinned: !summary.pinned });
    } finally {
      setMetaSaving(false);
    }
  };

  const filteredResiduals = useMemo(() => {
    const rows = detail?.residuals ?? [];
    const q = resQuery.trim().toLowerCase();
    const list = rows.filter((r) => {
      const ratio = r.uncertainty > 0 ? Math.abs(r.difference / r.uncertainty) : 0;
      if (resFilter === 'err' && !(r.uncertainty > 0 && ratio >= 3)) return false;
      if (resFilter === 'warn' && !(r.uncertainty > 0 && ratio >= 2)) return false;
      if (resFilter === 'ir' && r.uncertainty > 0) return false;
      if (!q) return true;
      return (
        r.qn.toLowerCase().includes(q) ||
        String(r.record_no).includes(q) ||
        String(r.observed).includes(q)
      );
    });
    const sorted = [...list].sort((a, b) => {
      const valOf = (row: ResidualRow) => {
        if (sortKey === 'record_no') return row.record_no;
        if (sortKey === 'observed') return row.observed;
        if (sortKey === 'difference') return Math.abs(row.difference);
        return row.uncertainty > 0 ? Math.abs(row.difference / row.uncertainty) : -1;
      };
      return sortDesc ? valOf(b) - valOf(a) : valOf(a) - valOf(b);
    });
    return sorted;
  }, [detail, resFilter, resQuery, sortKey, sortDesc]);

  const toggleSort = (key: SortKey) => {
    if (sortKey === key) {
      setSortDesc((d) => !d);
    } else {
      setSortKey(key);
      setSortDesc(true);
    }
  };

  const handleJumpRecord = (recordNo: number) => {
    setResFilter('all');
    setResQuery('');
    setFlashRecordNo(recordNo);
    setTimeout(() => {
      const el = rowRefs.current.get(recordNo);
      el?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }, 30);
    setTimeout(() => {
      setFlashRecordNo((prev) => (prev === recordNo ? null : prev));
    }, 1800);
  };

  if (loading && !detail) {
    return (
      <div className="panel-card">
        <div className="empty-state">{tr(lang, 'app.reconnecting')}</div>
      </div>
    );
  }

  if (!detail || !summary) {
    return (
      <div className="panel-card">
        <div className="empty-state">
          <Sparkles size={22} />
          <span>{tr(lang, 'diag.selectPrompt')}</span>
        </div>
      </div>
    );
  }

  return (
    <>
      {/* Run Action Strip */}
      <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, flexWrap: 'wrap' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0, flexWrap: 'wrap' }}>
            <span className="badge badge-accent mono">#{String(summary.seq).padStart(3, '0')}</span>
            {summary.pinned && (
              <span className="badge badge-accent" style={{ padding: '2px 6px' }}>
                <Pin size={10} fill="currentColor" />
              </span>
            )}
            <h2
              style={{
                margin: 0,
                fontSize: 15,
                fontWeight: 700,
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
              }}
            >
              {summary.note || summary.folder_name}
            </h2>
            {summary.note && summary.note !== summary.folder_name && (
              <span className="mono" style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>
                {summary.folder_name}
              </span>
            )}
            <span className="mono" style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>
              {summary.time}
            </span>
            {summary.parent_run_id && (
              <button
                type="button"
                className="badge badge-neutral mono"
                style={{ cursor: parentRun ? 'pointer' : 'default' }}
                disabled={!parentRun}
                onClick={() => parentRun && onSelectRun(parentRun.run_id)}
              >
                <GitBranch size={10} />
                {tr(lang, 'diag.parentBadge', {
                  id: parentRun ? `#${String(parentRun.seq).padStart(3, '0')}` : summary.parent_run_id,
                })}
              </button>
            )}
            {(summary.tags ?? []).map((tag) => (
              <span key={tag} className="tag-chip">
                {tag}
              </span>
            ))}
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
            {canPublish && detail.artifacts.cat && !isCurrentPublished && (
              <button
                type="button"
                className="btn btn-sm btn-primary"
                disabled={isDetailStale || jobBusy || publishing}
                onClick={() => onPublishRun(summary.run_id)}
              >
                <Star size={12} />
                {publishing ? tr(lang, 'diag.btn.publishing') : tr(lang, 'diag.btn.publish')}
              </button>
            )}
            {canReuse && summary.fit_ok && (
              <button
                type="button"
                className="btn btn-sm"
                disabled={isDetailStale || jobBusy || reusing}
                onClick={() => onReuseFittedPar(summary.run_id)}
              >
                <RotateCcw size={12} />
                {tr(lang, 'diag.btn.reusePar')}
              </button>
            )}
            {canReuse && (
              <button
                type="button"
                className="btn btn-sm"
                disabled={isDetailStale || jobBusy || reusing}
                onClick={() => onRequestReuseInputs(summary)}
              >
                <History size={12} />
                {tr(lang, 'diag.btn.reuseInputs')}
              </button>
            )}
            {canCompare && (runsData?.items.length ?? 0) >= 2 && (
              <button
                type="button"
                className="btn btn-sm"
                disabled={isDetailStale}
                onClick={() => onCompareRun(summary.run_id)}
              >
                <GitCompareArrows size={12} />
                {tr(lang, 'diag.btn.compare')}
              </button>
            )}
            {canEditMeta && (
              <>
                <button
                  type="button"
                  className={`btn btn-sm ${summary.pinned ? 'btn-warn' : ''}`}
                  disabled={isDetailStale || metaSaving}
                  onClick={() => void handleTogglePin()}
                  title={tr(lang, summary.pinned ? 'diag.btn.unpin' : 'diag.btn.pin')}
                >
                  {summary.pinned ? <PinOff size={12} /> : <Pin size={12} />}
                  {tr(lang, summary.pinned ? 'diag.btn.unpin' : 'diag.btn.pin')}
                </button>
                <button
                  type="button"
                  className={`btn btn-sm ${metaOpen ? 'btn-warn' : ''}`}
                  disabled={isDetailStale}
                  onClick={() => {
                    if (!metaOpen) {
                      setNoteDraft(summary.note ?? '');
                      setTagsDraft(summary.tags ?? []);
                      setTagInput('');
                    }
                    setMetaOpen((v) => !v);
                  }}
                >
                  <Tag size={12} />
                  {tr(lang, 'diag.btn.editMeta')}
                </button>
              </>
            )}
            {canOpenArtifact && detail.artifacts.fit && (
              <button
                type="button"
                className="btn btn-sm"
                disabled={isDetailStale}
                onClick={() => onOpenArtifact('open_fit', summary.run_id)}
              >
                <FileText size={13} />
                {tr(lang, 'diag.btn.openFit')}
              </button>
            )}
            {canOpenArtifact && detail.artifacts.cat && (
              <button
                type="button"
                className="btn btn-sm"
                disabled={isDetailStale}
                onClick={() => onOpenArtifact('reveal_run_cat', summary.run_id)}
              >
                {tr(lang, 'diag.btn.revealCat')}
              </button>
            )}
            {canOpenArtifact && (
              <button
                type="button"
                className="btn btn-sm"
                disabled={isDetailStale}
                onClick={() => onOpenArtifact('open_run_dir', summary.run_id)}
              >
                <FolderOpen size={13} />
                {tr(lang, 'diag.btn.openDir')}
              </button>
            )}
            {canExportText && (
              <>
                <button type="button" className="btn btn-sm" disabled={isDetailStale} onClick={onCopySummary}>
                  <Copy size={13} />
                  {tr(lang, 'diag.btn.copy')}
                </button>
                <button type="button" className="btn btn-sm" disabled={isDetailStale} onClick={onExportSummary}>
                  <Download size={13} />
                  {tr(lang, 'diag.btn.export')}
                </button>
              </>
            )}
          </div>
        </div>

        {/* Inline runs.meta Editor */}
        {metaOpen && canEditMeta && (
          <div className="meta-editor-card">
            <div className="input-row" style={{ gridTemplateColumns: '100px minmax(0, 1fr)', padding: 0 }}>
              <span style={{ fontWeight: 600, fontSize: 12 }}>{tr(lang, 'diag.metaNoteLabel')}</span>
              <input
                type="text"
                className="text-input"
                value={noteDraft}
                onChange={(e) => setNoteDraft(e.target.value)}
                placeholder={tr(lang, 'diag.metaNotePlaceholder')}
              />
            </div>

            <div className="input-row" style={{ gridTemplateColumns: '100px minmax(0, 1fr)', padding: 0 }}>
              <span style={{ fontWeight: 600, fontSize: 12 }}>{tr(lang, 'diag.metaTagsLabel')}</span>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                  {tagsDraft.map((tag) => (
                    <span key={tag} className="tag-chip" style={{ maxWidth: 'none' }}>
                      {tag}
                      <button
                        type="button"
                        className="tag-chip-remove"
                        onClick={() => setTagsDraft((prev) => prev.filter((t) => t !== tag))}
                      >
                        <X size={10} />
                      </button>
                    </span>
                  ))}
                  <input
                    type="text"
                    className="text-input"
                    style={{ width: 220, height: 26, fontSize: 12 }}
                    value={tagInput}
                    placeholder={tr(lang, 'diag.metaTagsPlaceholder')}
                    onChange={(e) => setTagInput(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ',') {
                        e.preventDefault();
                        const next = commitTagInput(tagInput, tagsDraft);
                        setTagsDraft(next);
                        setTagInput('');
                      }
                    }}
                  />
                </div>
              </div>
            </div>

            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 6 }}>
              <button type="button" className="btn btn-sm" onClick={() => setMetaOpen(false)}>
                {tr(lang, 'diag.metaCancel')}
              </button>
              <button
                type="button"
                className="btn btn-sm btn-primary"
                disabled={metaSaving}
                onClick={() => void handleSaveMeta()}
              >
                <Save size={12} />
                {tr(lang, 'diag.metaSave')}
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Capacity or Error Banner */}
      {summary.error_info && (
        <div
          className={summary.status_id === 'cancelled' ? 'ops-dirty-banner' : 'conflict-banner'}
          style={{ marginBottom: 0 }}
        >
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 7,
              fontWeight: 600,
              color: summary.status_id === 'cancelled' ? 'var(--warn)' : 'var(--danger)',
            }}
          >
            <AlertTriangle size={15} />
            <span>{formatApiError(lang, summary.error_info.code, summary.error_info.params)}</span>
          </div>
        </div>
      )}

      {detail.capacity_info && (
        <div
          style={{
            padding: '9px 12px',
            borderRadius: 'var(--radius-sm)',
            background: 'var(--warn-soft)',
            border: '1px solid rgba(217,119,6,0.3)',
            color: 'var(--warn)',
            display: 'flex',
            alignItems: 'center',
            gap: 8,
            fontSize: 12.5,
          }}
        >
          <Info size={14} />
          <span>{tr(lang, 'diag.capacityBanner', detail.capacity_info as unknown as Record<string, unknown>)}</span>
        </div>
      )}

      {/* 5-Card KPI Bento Strip */}
      <div className="kpi-grid">
        <div className="kpi-card">
          <span className="kpi-label">{tr(lang, 'kpi.rms')}</span>
          <span className="kpi-value mono" style={{ color: 'var(--accent)' }}>
            {summary.rms_khz !== null ? `${summary.rms_khz.toFixed(3)} kHz` : '—'}
          </span>
          <span className="kpi-sub mono">
            {summary.rms_mhz !== null ? `${summary.rms_mhz.toFixed(6)} MHz` : '—'}
          </span>
        </div>

        <div className="kpi-card">
          <span className="kpi-label">{tr(lang, 'kpi.normRms')}</span>
          <span className="kpi-value mono">
            {summary.norm_rms !== null ? summary.norm_rms.toFixed(4) : '—'}
          </span>
          <span className="kpi-sub">{summary.fit_ok ? 'SPFIT OK' : '—'}</span>
        </div>

        <div className="kpi-card">
          <span className="kpi-label">{tr(lang, 'kpi.lines')}</span>
          <span className="kpi-value mono">
            {summary.lines !== null ? tr(lang, 'kpi.linesVal', { count: summary.lines }) : '—'}
          </span>
          <span className="kpi-sub mono">
            {detail.residuals.length > 0 ? tr(lang, 'kpi.rowsSub', { count: detail.residuals.length }) : '—'}
          </span>
        </div>

        <div className="kpi-card">
          <span className="kpi-label">{tr(lang, 'kpi.cat')}</span>
          <span className="kpi-value mono">
            {summary.cat_lines !== null ? tr(lang, 'kpi.catVal', { count: summary.cat_lines }) : '—'}
          </span>
          <span className="kpi-sub">
            {isCurrentPublished
              ? `★ ${tr(lang, 'kpi.publishedTag')}`
              : summary.published
                ? tr(lang, 'timeline.published')
                : summary.cat_lines !== null
                  ? tr(lang, 'kpi.archivedTag')
                  : '—'}
          </span>
        </div>

        <div className="kpi-card">
          <span className="kpi-label">{tr(lang, 'kpi.status')}</span>
          <span
            className="kpi-value"
            style={{
              color:
                summary.status_id === 'done'
                  ? 'var(--success)'
                  : summary.status_id === 'failed'
                    ? 'var(--danger)'
                    : summary.status_id === 'cancelled'
                      ? 'var(--warn)'
                      : 'var(--text)',
            }}
          >
            {statusLabel(lang, summary.status_id)}
          </span>
          <span className="kpi-sub">{tr(lang, `mode.${summary.mode_id}`)}</span>
        </div>
      </div>

      {/* Dual Visual Analytics Row */}
      <div className="charts-grid">
        <ConvergenceTrajectoryChart
          runs={runsData?.items ?? []}
          selectedRunId={summary.run_id}
          onSelectRun={onSelectRun}
          lang={lang}
        />
        <ResidualOutlierRadar
          residuals={detail.residuals}
          onSelectRecord={handleJumpRecord}
          lang={lang}
        />
      </div>

      {/* Interactive Residuals Table */}
      <div className="panel-card">
        <div className="panel-head">
          <div className="table-toolbar" style={{ width: '100%' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <span className="panel-title">{tr(lang, 'diag.residualsTitle')}</span>
              <span className="badge badge-neutral mono">
                {tr(lang, 'diag.residualsCount', {
                  shown: filteredResiduals.length,
                  total: detail.residuals.length,
                })}
              </span>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <div className="segmented">
                {(['all', 'err', 'warn', 'ir'] as ResidualFilter[]).map((f) => (
                  <button
                    key={f}
                    type="button"
                    className={`segmented-btn ${resFilter === f ? 'active' : ''}`}
                    onClick={() => setResFilter(f)}
                  >
                    {tr(lang, `diag.filter.${f}`)}
                  </button>
                ))}
              </div>
              <div className="search-input-wrap" style={{ width: 205 }}>
                <Search size={13} />
                <input
                  type="text"
                  className="text-input with-icon"
                  value={resQuery}
                  onChange={(e) => setResQuery(e.target.value)}
                  placeholder={tr(lang, 'diag.searchResiduals')}
                />
              </div>
            </div>
          </div>
        </div>

        <div className="data-table-wrap">
          {filteredResiduals.length === 0 ? (
            <div className="empty-state" style={{ padding: '24px 12px' }}>
              {tr(lang, 'diag.noResiduals')}
            </div>
          ) : (
            <table className="data-table">
              <thead>
                <tr>
                  <th className="sortable num" onClick={() => toggleSort('record_no')}>
                    {tr(lang, 'diag.col.no')} <ArrowUpDown size={11} style={{ verticalAlign: 'middle' }} />
                  </th>
                  <th>{tr(lang, 'diag.col.qn')}</th>
                  <th className="sortable num" onClick={() => toggleSort('observed')}>
                    {tr(lang, 'diag.col.obs')} {detail.residuals[0]?.unit ? `(${detail.residuals[0].unit})` : ''}
                  </th>
                  <th className="num">{tr(lang, 'diag.col.calc')}</th>
                  <th className="sortable num" onClick={() => toggleSort('difference')}>
                    {tr(lang, 'diag.col.diff')}
                  </th>
                  <th className="num">{tr(lang, 'diag.col.unc')}</th>
                  <th className="sortable num" onClick={() => toggleSort('ratio')}>
                    {tr(lang, 'diag.col.ratio')} <ArrowUpDown size={11} style={{ verticalAlign: 'middle' }} />
                  </th>
                </tr>
              </thead>
              <tbody>
                {filteredResiduals.map((row) => {
                  const ratio = row.uncertainty > 0 ? row.difference / row.uncertainty : null;
                  const absRatio = ratio !== null ? Math.abs(ratio) : 0;
                  const rowCls =
                    flashRecordNo === row.record_no
                      ? 'row-flash'
                      : absRatio >= 3
                        ? 'row-err'
                        : absRatio >= 2
                          ? 'row-warn'
                          : '';
                  const fillPct = Math.min(100, (absRatio / 4) * 100);
                  return (
                    <tr
                      key={`${row.record_no}-${row.qn}`}
                      className={rowCls}
                      ref={(el) => {
                        if (el) rowRefs.current.set(row.record_no, el);
                        else rowRefs.current.delete(row.record_no);
                      }}
                    >
                      <td className="mono num">{row.record_no}</td>
                      <td className="mono" style={{ fontWeight: 500 }}>{row.qn}</td>
                      <td className="mono num">{row.raw[2] || row.observed.toFixed(5)}</td>
                      <td className="mono num">{row.raw[3] || row.calculated.toFixed(5)}</td>
                      <td className="mono num">{(row.difference * 1000).toFixed(2)}</td>
                      <td className="mono num">{(row.uncertainty * 1000).toFixed(2)}</td>
                      <td className="mono num">
                        {ratio !== null ? (
                          <span className="ratio-cell">
                            <span className="ratio-bar-track">
                              <span
                                className={`ratio-bar-fill ${absRatio >= 3 ? 'err' : absRatio >= 2 ? 'warn' : ''}`}
                                style={{ width: `${fillPct}%` }}
                              />
                            </span>
                            <span
                              style={{
                                fontWeight: absRatio >= 2 ? 700 : 500,
                                color:
                                  absRatio >= 3 ? 'var(--danger)' : absRatio >= 2 ? 'var(--warn)' : 'var(--text)',
                              }}
                            >
                              {ratio.toFixed(2)}
                            </span>
                          </span>
                        ) : (
                          <span className="badge badge-neutral">IR</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      </div>

      {/* Parameters + Alerts + Sources */}
      <div className="panel-card">
        <div className="panel-head">
          <span className="panel-title">{tr(lang, 'diag.paramsTitle')}</span>
          <div className="segmented">
            <button
              type="button"
              className={`segmented-btn ${paramsMode === 'table' ? 'active' : ''}`}
              onClick={() => setParamsMode('table')}
            >
              {tr(lang, 'diag.paramsTable')}
            </button>
            <button
              type="button"
              className={`segmented-btn ${paramsMode === 'raw' ? 'active' : ''}`}
              onClick={() => setParamsMode('raw')}
            >
              {tr(lang, 'diag.paramsRaw')}
            </button>
          </div>
        </div>
        <div className="panel-body" style={{ padding: paramsMode === 'table' ? 0 : 12 }}>
          {paramsMode === 'raw' ? (
            <pre className="raw-pre">{detail.parameters_raw || '—'}</pre>
          ) : detail.parameters.length === 0 ? (
            <div className="empty-state" style={{ padding: '20px 12px' }}>
              {tr(lang, 'diag.noParams')}
            </div>
          ) : (
            <div className="data-table-wrap" style={{ maxHeight: 260 }}>
              <table className="data-table">
                <thead>
                  <tr>
                    <th className="num">{tr(lang, 'draft.col.line')}</th>
                    <th>{tr(lang, 'draft.col.code')}</th>
                    <th className="num">{tr(lang, 'draft.col.value')}</th>
                    <th className="num">{tr(lang, 'draft.col.constraint')}</th>
                    <th>{tr(lang, 'draft.col.state')}</th>
                    <th>{tr(lang, 'draft.col.comment')}</th>
                  </tr>
                </thead>
                <tbody>
                  {detail.parameters.map((p) => (
                    <tr key={`${p.line_no}-${p.code}`}>
                      <td className="mono num">{p.line_no}</td>
                      <td className="mono" style={{ fontWeight: 600 }}>{p.code}</td>
                      <td className="mono num">{p.value_raw}</td>
                      <td className="mono num">{p.constraint_raw}</td>
                      <td>
                        <span
                          className={`badge ${
                            p.state === 'free'
                              ? 'badge-accent'
                              : p.state === 'fixed'
                                ? 'badge-neutral'
                                : p.state === 'linked'
                                  ? 'badge-warn'
                                  : 'badge-neutral'
                          }`}
                        >
                          {tr(lang, `draft.state.${p.state}`)}
                        </span>
                      </td>
                      <td style={{ color: 'var(--text-secondary)' }}>{p.comment || '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>

      {detail.alerts.length > 0 && (
        <div className="panel-card">
          <div className="panel-head">
            <span className="panel-title">
              <AlertTriangle size={14} style={{ color: 'var(--warn)' }} />
              {tr(lang, 'diag.alertsTitle')}
            </span>
          </div>
          <div className="panel-body" style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            {detail.alerts.map((al, i) => (
              <div
                key={i}
                className="mono"
                style={{
                  padding: '7px 10px',
                  borderRadius: 'var(--radius-xs)',
                  fontSize: 12,
                  background: al.severity === 'error' ? 'var(--danger-soft)' : 'var(--warn-soft)',
                  color: al.severity === 'error' ? 'var(--danger)' : 'var(--warn)',
                }}
              >
                {formatDiagnostic(lang, al)}
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="panel-card">
        <div className="panel-head">
          <span className="panel-title">{tr(lang, 'diag.sourcesTitle')}</span>
        </div>
        <div className="panel-body" style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          {(['lin', 'par', 'int', 'var'] as const).map((k) =>
            detail.sources[k] ? (
              <div key={k} style={{ display: 'flex', alignItems: 'center', gap: 10, fontSize: 12 }}>
                <span className="badge badge-neutral mono" style={{ width: 44, justifyContent: 'center' }}>
                  {k.toUpperCase()}
                </span>
                <span className="mono" style={{ color: 'var(--text-secondary)', wordBreak: 'break-all' }}>
                  {detail.sources[k]}
                </span>
              </div>
            ) : null,
          )}
        </div>
      </div>
    </>
  );
}
