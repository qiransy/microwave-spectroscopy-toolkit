import { useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeftRight,
  Copy,
  Download,
  GitCompareArrows,
  Info,
  RefreshCw,
} from 'lucide-react';
import type { CompareData, CompareParamRow, InputKind, Lang, ParParameter, RunSummary } from '../api/types';
import { tr } from '../i18n';

const INPUT_KINDS: InputKind[] = ['lin', 'par', 'int', 'var'];

interface CompareViewProps {
  runs: RunSummary[];
  runA: string | null;
  runB: string | null;
  onChangeRunA: (runId: string) => void;
  onChangeRunB: (runId: string) => void;
  onSwap: () => void;
  data: CompareData | null;
  loading: boolean;
  error: string | null;
  onRefresh: () => void;
  onCopyExport: (text: string) => void;
  onSaveExport: (suggestedName: string, text: string) => void;
  lang: Lang;
}

function formatRunOption(run: RunSummary): string {
  const seq = `#${String(run.seq).padStart(3, '0')}`;
  const label = run.note || run.folder_name;
  const rms = run.rms_khz !== null ? ` · ${run.rms_khz.toFixed(3)} kHz` : '';
  return `${seq} ${label}${rms}`;
}

function isParamChanged(row: CompareParamRow): boolean {
  if (!row.before || !row.after) return true;
  if (row.before.value_raw !== row.after.value_raw) return true;
  if (row.before.constraint_raw !== row.after.constraint_raw) return true;
  if (row.before.state !== row.after.state) return true;
  if (row.delta_value !== null && Math.abs(row.delta_value) > 0) return true;
  return false;
}

function renderParamCell(p: ParParameter | null, lang: Lang) {
  if (!p) {
    return <span style={{ color: 'var(--text-muted)' }}>—</span>;
  }
  return (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
      <span className="mono">{p.value_raw}</span>
      <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
        [{p.constraint_raw}]
      </span>
      <span
        className={`badge ${
          p.state === 'free' ? 'badge-accent' : p.state === 'linked' ? 'badge-warn' : 'badge-neutral'
        }`}
        style={{ padding: '1px 6px' }}
      >
        {tr(lang, `draft.state.${p.state}`)}
      </span>
    </span>
  );
}

function formatDeltaNum(val: number | null, digits: number, suffix = ''): string {
  if (val === null) return '—';
  const sign = val > 0 ? '+' : '';
  return `${sign}${val.toFixed(digits)}${suffix}`;
}

function statusBadgeClass(status: 'same' | 'changed' | 'added' | 'removed' | 'absent'): string {
  if (status === 'changed') return 'badge-warn';
  if (status === 'added') return 'badge-success';
  if (status === 'removed') return 'badge-danger';
  return 'badge-neutral';
}

export function CompareView({
  runs,
  runA,
  runB,
  onChangeRunA,
  onChangeRunB,
  onSwap,
  data,
  loading,
  error,
  onRefresh,
  onCopyExport,
  onSaveExport,
  lang,
}: CompareViewProps) {
  const [changedOnly, setChangedOnly] = useState(false);
  const [activeInputTab, setActiveInputTab] = useState<InputKind>('lin');

  useEffect(() => {
    if (!data) return;
    const firstInteresting = INPUT_KINDS.find(
      (k) => data.inputs[k]?.status !== 'same' && data.inputs[k]?.status !== 'absent',
    );
    if (firstInteresting) {
      setActiveInputTab(firstInteresting);
    }
  }, [data?.run_a, data?.run_b]);

  const filteredParams = useMemo(() => {
    const rows = data?.parameters ?? [];
    return changedOnly ? rows.filter(isParamChanged) : rows;
  }, [data, changedOnly]);

  const dataMatchesSelection = Boolean(data && data.run_a === runA && data.run_b === runB && !loading);
  const displayedRunASummary = data ? runs.find((r) => r.run_id === data.run_a) ?? null : null;
  const displayedRunBSummary = data ? runs.find((r) => r.run_id === data.run_b) ?? null : null;

  if (runs.length < 2) {
    return (
      <div className="panel-card">
        <div className="empty-state" style={{ padding: '48px 24px' }}>
          <GitCompareArrows size={26} style={{ color: 'var(--accent)' }} />
          <span>{tr(lang, 'compare.needTwoRuns')}</span>
        </div>
      </div>
    );
  }

  const activeDiff = data?.inputs[activeInputTab] ?? null;
  const diffLines = activeDiff?.unified_diff ? activeDiff.unified_diff.split(/\r?\n/) : [];
  // Always derive filename strictly from data.run_a / data.run_b so filename & export_text never disagree
  const exportName =
    displayedRunASummary && displayedRunBSummary
      ? `compare_${String(displayedRunASummary.seq).padStart(3, '0')}_vs_${String(displayedRunBSummary.seq).padStart(3, '0')}.txt`
      : 'compare.txt';

  return (
    <>
      {/* Selector & Export Bar */}
      <div className="panel-card">
        <div className="panel-body">
          <div className="compare-selector-bar">
            <div className="compare-select-group">
              <label className="compare-select-field">
                <span className="kpi-label">{tr(lang, 'compare.runA')}</span>
                <select
                  className="select-input"
                  value={runA ?? ''}
                  onChange={(e) => onChangeRunA(e.target.value)}
                >
                  {runs.map((r) => (
                    <option key={r.run_id} value={r.run_id}>
                      {formatRunOption(r)}
                    </option>
                  ))}
                </select>
              </label>

              <button
                type="button"
                className="btn"
                title={tr(lang, 'compare.swap')}
                disabled={!runA || !runB || loading}
                onClick={onSwap}
              >
                <ArrowLeftRight size={14} />
                {tr(lang, 'compare.swap')}
              </button>

              <label className="compare-select-field">
                <span className="kpi-label">{tr(lang, 'compare.runB')}</span>
                <select
                  className="select-input"
                  value={runB ?? ''}
                  onChange={(e) => onChangeRunB(e.target.value)}
                >
                  {runs.map((r) => (
                    <option key={r.run_id} value={r.run_id}>
                      {formatRunOption(r)}
                    </option>
                  ))}
                </select>
              </label>
            </div>

            <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
              <button type="button" className="btn btn-sm" disabled={loading} onClick={onRefresh}>
                <RefreshCw size={12} />
                {tr(lang, 'compare.refresh')}
              </button>
              {data?.export_text && (
                <>
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={!dataMatchesSelection}
                    onClick={() => onCopyExport(data.export_text)}
                  >
                    <Copy size={12} />
                    {tr(lang, 'compare.copy')}
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm btn-primary"
                    disabled={!dataMatchesSelection}
                    onClick={() => onSaveExport(exportName, data.export_text)}
                  >
                    <Download size={12} />
                    {tr(lang, 'compare.export')}
                  </button>
                </>
              )}
            </div>
          </div>
        </div>
      </div>

      {error && (
        <div className="conflict-banner" style={{ marginBottom: 0 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 7, fontWeight: 600, color: 'var(--danger)' }}>
            <AlertTriangle size={15} />
            <span>{error}</span>
          </div>
        </div>
      )}

      {loading && !data ? (
        <div className="panel-card">
          <div className="empty-state">{tr(lang, 'app.reconnecting')}</div>
        </div>
      ) : data ? (
        <>
          {/* Delta KPI Strip (strictly B - A) */}
          <div className="kpi-grid-4">
            <div className="kpi-card">
              <span className="kpi-label">{tr(lang, 'compare.deltaRmsKhz')}</span>
              <span
                className="kpi-value mono"
                style={{
                  color:
                    data.delta.rms_khz === null
                      ? 'var(--text-muted)'
                      : data.delta.rms_khz < 0
                        ? 'var(--success)'
                        : data.delta.rms_khz > 0
                          ? 'var(--danger)'
                          : 'var(--text)',
                }}
              >
                {formatDeltaNum(data.delta.rms_khz, 3, ' kHz')}
              </span>
              <span className="kpi-sub mono">
                {displayedRunASummary?.rms_khz !== null && displayedRunASummary?.rms_khz !== undefined
                  ? `${displayedRunASummary.rms_khz.toFixed(3)}`
                  : '—'}{' '}
                →{' '}
                {displayedRunBSummary?.rms_khz !== null && displayedRunBSummary?.rms_khz !== undefined
                  ? `${displayedRunBSummary.rms_khz.toFixed(3)} kHz`
                  : '—'}
              </span>
            </div>

            <div className="kpi-card">
              <span className="kpi-label">{tr(lang, 'compare.deltaRmsMhz')}</span>
              <span className="kpi-value mono">{formatDeltaNum(data.delta.rms_mhz, 6, ' MHz')}</span>
              <span className="kpi-sub mono">
                #{String(displayedRunASummary?.seq ?? 0).padStart(3, '0')} → #{String(displayedRunBSummary?.seq ?? 0).padStart(3, '0')}
              </span>
            </div>

            <div className="kpi-card">
              <span className="kpi-label">{tr(lang, 'compare.deltaLines')}</span>
              <span className="kpi-value mono">
                {data.delta.lines === null ? '—' : `${data.delta.lines > 0 ? '+' : ''}${data.delta.lines}`}
              </span>
              <span className="kpi-sub mono">
                {displayedRunASummary?.lines ?? '—'} → {displayedRunBSummary?.lines ?? '—'}
              </span>
            </div>

            <div className="kpi-card">
              <span className="kpi-label">{tr(lang, 'compare.paramSource')}</span>
              <span className="kpi-value" style={{ fontSize: 15 }}>
                {tr(lang, `compare.source.${data.parameter_source ?? 'none'}`)}
              </span>
              <span className="kpi-sub mono">
                {tr(lang, 'ws.paramsSub', { count: data.parameters.length })}
              </span>
            </div>
          </div>

          {/* Parameter Before / After Table */}
          <div className="panel-card">
            <div className="panel-head">
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <span className="panel-title">{tr(lang, 'compare.paramsTitle')}</span>
                <span className="badge badge-neutral mono">
                  {filteredParams.length} / {data.parameters.length}
                </span>
              </div>
              <label className="checkbox-label" style={{ fontSize: 12 }}>
                <input
                  type="checkbox"
                  checked={changedOnly}
                  onChange={(e) => setChangedOnly(e.target.checked)}
                />
                {tr(lang, 'compare.changedOnly')}
              </label>
            </div>
            <div className="data-table-wrap" style={{ maxHeight: 310 }}>
              {filteredParams.length === 0 ? (
                <div className="empty-state" style={{ padding: '24px 12px' }}>
                  {tr(lang, 'compare.noParamDiffs')}
                </div>
              ) : (
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>{tr(lang, 'draft.col.code')}</th>
                      <th>{tr(lang, 'compare.colBefore')}</th>
                      <th>{tr(lang, 'compare.colAfter')}</th>
                      <th className="num">{tr(lang, 'compare.colDelta')}</th>
                      <th>{tr(lang, 'draft.col.comment')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredParams.map((row) => {
                      const changed = isParamChanged(row);
                      const comment = row.after?.comment || row.before?.comment || '—';
                      return (
                        <tr
                          key={`${row.code}#${row.occurrence}`}
                          className={!row.before ? 'row-flash' : !row.after ? 'row-err' : changed ? 'row-warn' : ''}
                        >
                          <td className="mono" style={{ fontWeight: 700 }}>
                            {row.code}
                            <span style={{ fontSize: 10.5, color: 'var(--text-muted)', marginLeft: 4 }}>
                              #{row.occurrence}
                            </span>
                          </td>
                          <td>{renderParamCell(row.before, lang)}</td>
                          <td>{renderParamCell(row.after, lang)}</td>
                          <td className="mono num" style={{ fontWeight: changed ? 700 : 400 }}>
                            {row.delta_value === null
                              ? '—'
                              : `${row.delta_value > 0 ? '+' : ''}${row.delta_value.toPrecision(6)}`}
                          </td>
                          <td style={{ color: 'var(--text-secondary)' }}>{comment}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </div>
          </div>

          {/* 4-File Input Diff Viewer */}
          <div className="panel-card">
            <div className="panel-head">
              <span className="panel-title">{tr(lang, 'compare.inputsTitle')}</span>
              <div className="segmented">
                {INPUT_KINDS.map((k) => {
                  const st = data.inputs[k]?.status ?? 'absent';
                  return (
                    <button
                      key={k}
                      type="button"
                      className={`segmented-btn ${activeInputTab === k ? 'active' : ''}`}
                      onClick={() => setActiveInputTab(k)}
                    >
                      <span className="mono">{k.toUpperCase()}</span>
                      <span className={`badge ${statusBadgeClass(st)}`} style={{ padding: '0px 5px', fontSize: 10 }}>
                        {tr(lang, `compare.status.${st}`)}
                      </span>
                    </button>
                  );
                })}
              </div>
            </div>
            <div className="panel-body">
              {activeDiff?.byte_only && (
                <div
                  style={{
                    padding: '9px 12px',
                    borderRadius: 'var(--radius-sm)',
                    background: 'var(--accent-soft)',
                    border: '1px solid var(--border-accent)',
                    color: 'var(--accent)',
                    display: 'flex',
                    alignItems: 'center',
                    gap: 8,
                    fontSize: 12.5,
                    marginBottom: diffLines.length > 0 ? 10 : 0,
                  }}
                >
                  <Info size={14} />
                  <span>{tr(lang, 'compare.byteOnlyNotice')}</span>
                </div>
              )}

              {diffLines.length > 0 ? (
                <div className="diff-viewer">
                  {diffLines.map((line, i) => {
                    const cls =
                      line.startsWith('+++') || line.startsWith('---')
                        ? 'meta'
                        : line.startsWith('@@')
                          ? 'hunk'
                          : line.startsWith('+')
                            ? 'add'
                            : line.startsWith('-')
                              ? 'del'
                              : '';
                    return (
                      <div key={i} className={`diff-line ${cls}`}>
                        {line || ' '}
                      </div>
                    );
                  })}
                </div>
              ) : !activeDiff?.byte_only ? (
                <div className="empty-state" style={{ padding: '22px 12px' }}>
                  {activeDiff?.status === 'absent'
                    ? tr(lang, 'compare.noDiffAbsent')
                    : tr(lang, 'compare.noDiffSame')}
                </div>
              ) : null}
            </div>
          </div>
        </>
      ) : null}
    </>
  );
}
