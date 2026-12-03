import { useMemo, useState } from 'react';
import { AlertTriangle, FolderOpen, Pin, Search, Star } from 'lucide-react';
import type { Lang, RunsListData, RunSummary } from '../api/types';
import { statusLabel, tr } from '../i18n';
import { ConvergenceSparkline } from './Charts';

type TimelineFilter = 'all' | 'published' | 'failed' | 'cancelled';

interface TimelineRailProps {
  runsData: RunsListData | null;
  selectedRunId: string | null;
  onSelectRun: (runId: string) => void;
  canOpenArtifact: boolean;
  onRevealCurrentCat: () => void;
  onOpenProjectDir: () => void;
  lang: Lang;
  loading: boolean;
}

export function TimelineRail({
  runsData,
  selectedRunId,
  onSelectRun,
  canOpenArtifact,
  onRevealCurrentCat,
  onOpenProjectDir,
  lang,
  loading,
}: TimelineRailProps) {
  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState<TimelineFilter>('all');

  const items = runsData?.items ?? [];
  const currentPublishedRunId = runsData?.current_published_run_id ?? null;

  // Map run_id -> previous successful fit rms_khz (by seq order) for ΔRMS badges
  const prevRmsMap = useMemo(() => {
    const asc = [...items].sort((a, b) => a.seq - b.seq);
    const map = new Map<string, number>();
    let lastGood: number | null = null;
    for (const run of asc) {
      if (lastGood !== null && run.rms_khz !== null) {
        map.set(run.run_id, run.rms_khz - lastGood);
      }
      if (run.fit_ok && run.rms_khz !== null) {
        lastGood = run.rms_khz;
      }
    }
    return map;
  }, [items]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return items.filter((r) => {
      if (filter === 'published' && !r.published && r.run_id !== currentPublishedRunId) return false;
      if (filter === 'failed' && r.status_id !== 'failed') return false;
      if (filter === 'cancelled' && r.status_id !== 'cancelled') return false;
      if (!q) return true;
      return (
        r.folder_name.toLowerCase().includes(q) ||
        r.note.toLowerCase().includes(q) ||
        String(r.seq).includes(q) ||
        (r.tags ?? []).some((tag) => tag.toLowerCase().includes(q))
      );
    });
  }, [items, filter, query, currentPublishedRunId]);

  const renderDelta = (run: RunSummary) => {
    const delta = prevRmsMap.get(run.run_id);
    if (delta === undefined || Math.abs(delta) < 0.0005) return null;
    const improved = delta < 0;
    return (
      <span className={`mono ${improved ? 'delta-good' : 'delta-bad'}`}>
        {improved ? '▼' : '▲'} {Math.abs(delta).toFixed(2)}
      </span>
    );
  };

  return (
    <aside className="timeline-rail">
      <div className="rail-header">
        <div className="rail-title-row">
          <span className="rail-title">{tr(lang, 'timeline.title')}</span>
          <span className="badge badge-neutral mono">
            {tr(lang, 'timeline.count', { count: items.length })}
          </span>
        </div>

        <ConvergenceSparkline
          runs={items}
          selectedRunId={selectedRunId}
          onSelectRun={onSelectRun}
          lang={lang}
        />

        <div className="search-input-wrap">
          <Search size={13} />
          <input
            type="text"
            className="text-input with-icon"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={tr(lang, 'timeline.search')}
          />
        </div>

        <div className="filter-pills">
          {(['all', 'published', 'failed', 'cancelled'] as TimelineFilter[]).map((f) => (
            <button
              key={f}
              type="button"
              className={`filter-pill ${filter === f ? 'active' : ''}`}
              onClick={() => setFilter(f)}
            >
              {tr(lang, `timeline.filter.${f}`)}
            </button>
          ))}
        </div>
      </div>

      {runsData?.publish_state === 'unmatched' && (
        <div className="unmatched-banner">
          <div style={{ display: 'flex', alignItems: 'flex-start', gap: 6 }}>
            <AlertTriangle size={14} style={{ flexShrink: 0, marginTop: 1 }} />
            <span>{tr(lang, 'timeline.catUnmatched')}</span>
          </div>
          {canOpenArtifact && runsData.current_cat_exists && (
            <button type="button" className="btn btn-sm btn-warn" onClick={onRevealCurrentCat}>
              {tr(lang, 'timeline.revealCurrentCat')}
            </button>
          )}
        </div>
      )}

      <div className="timeline-list">
        {loading && items.length === 0 ? (
          <div className="empty-state">{tr(lang, 'app.reconnecting')}</div>
        ) : filtered.length === 0 ? (
          <div className="empty-state">{tr(lang, 'timeline.empty')}</div>
        ) : (
          filtered.map((run) => {
            const isSelected = run.run_id === selectedRunId;
            // Strictly key current published badge on current_published_run_id per C-A contract
            const isCurrentPublished =
              currentPublishedRunId !== null && run.run_id === currentPublishedRunId;
            const tags = run.tags ?? [];
            const cardStatusCls =
              run.status_id === 'failed' ? 'failed' : run.status_id === 'cancelled' ? 'cancelled' : '';
            return (
              <button
                key={run.run_id}
                type="button"
                className={`run-card ${isSelected ? 'selected' : ''} ${cardStatusCls}`}
                onClick={() => onSelectRun(run.run_id)}
              >
                <div className="run-card-top">
                  <div className="run-card-title-group">
                    <span className="run-seq">#{String(run.seq).padStart(3, '0')}</span>
                    {run.pinned && (
                      <Pin
                        size={11}
                        style={{ color: 'var(--accent)', flexShrink: 0 }}
                        fill="currentColor"
                      />
                    )}
                    <span className="run-note" title={run.folder_name}>
                      {run.note || run.folder_name}
                    </span>
                  </div>
                  {isCurrentPublished ? (
                    <span className="badge badge-accent" style={{ padding: '1px 6px' }}>
                      <Star size={10} fill="currentColor" />
                      {tr(lang, 'timeline.currentCat')}
                    </span>
                  ) : run.published ? (
                    <span className="badge badge-neutral" style={{ padding: '1px 6px' }}>
                      {tr(lang, 'timeline.published')}
                    </span>
                  ) : null}
                </div>

                <div className="run-card-metrics">
                  <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
                    {run.rms_khz !== null && run.status_id !== 'cancelled' ? (
                      <span className="mono" style={{ fontWeight: 600, color: 'var(--text)' }}>
                        {run.rms_khz.toFixed(3)} kHz
                      </span>
                    ) : (
                      <span
                        className={`badge ${
                          run.status_id === 'failed'
                            ? 'badge-danger'
                            : run.status_id === 'cancelled'
                              ? 'badge-warn'
                              : 'badge-neutral'
                        }`}
                        style={{ padding: '1px 6px' }}
                      >
                        {statusLabel(lang, run.status_id)}
                      </span>
                    )}
                    {renderDelta(run)}
                  </div>
                  <span className="mono" style={{ color: 'var(--text-muted)' }}>
                    {run.lines !== null ? tr(lang, 'timeline.lines', { count: run.lines }) : '—'}
                  </span>
                </div>

                {tags.length > 0 && (
                  <div className="run-tags-row">
                    {tags.slice(0, 3).map((tag) => (
                      <span key={tag} className="tag-chip">
                        {tag}
                      </span>
                    ))}
                    {tags.length > 3 && <span className="tag-chip">+{tags.length - 3}</span>}
                  </div>
                )}
              </button>
            );
          })
        )}
      </div>

      <div className="rail-footer">
        <span className="mono" style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
          {currentPublishedRunId
            ? `★ ${items.find((r) => r.run_id === currentPublishedRunId)?.folder_name ?? ''}`
            : runsData?.publish_state === 'unmatched'
              ? 'current.cat ≠ archive'
              : '—'}
        </span>
        {canOpenArtifact && (
          <button
            type="button"
            className="btn btn-sm btn-ghost"
            title={tr(lang, 'timeline.openProjectDir')}
            onClick={onOpenProjectDir}
          >
            <FolderOpen size={13} />
          </button>
        )}
      </div>
    </aside>
  );
}
