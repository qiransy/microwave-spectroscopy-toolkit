import { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  ExternalLink,
  History,
  Play,
  RefreshCw,
  Search,
  X,
  XCircle,
} from 'lucide-react';
import type {
  BootstrapData,
  DuplicateConfirmationPrompt,
  Lang,
  RunSummary,
  UpdatesData,
} from '../api/types';
import { tr } from '../i18n';

export interface CommandItem {
  id: string;
  label: string;
  hint?: string;
  keywords?: string;
  run: () => void;
}

interface CommandPaletteProps {
  open: boolean;
  onClose: () => void;
  commands: CommandItem[];
  lang: Lang;
}

export function CommandPaletteModal({ open, onClose, commands, lang }: CommandPaletteProps) {
  const [query, setQuery] = useState('');
  const [idx, setIdx] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (open) {
      setQuery('');
      setIdx(0);
      setTimeout(() => inputRef.current?.focus(), 10);
    }
  }, [open]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return commands;
    return commands.filter(
      (c) =>
        c.label.toLowerCase().includes(q) ||
        (c.hint ?? '').toLowerCase().includes(q) ||
        (c.keywords ?? '').toLowerCase().includes(q),
    );
  }, [commands, query]);

  useEffect(() => {
    setIdx(0);
  }, [query]);

  if (!open) return null;

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card cmd-card" onClick={(e) => e.stopPropagation()}>
        <div className="cmd-input-row">
          <Search size={16} style={{ color: 'var(--text-muted)' }} />
          <input
            ref={inputRef}
            className="cmd-input"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={tr(lang, 'app.commandPlaceholder')}
            onKeyDown={(e) => {
              if (e.key === 'Escape') {
                onClose();
              } else if (e.key === 'ArrowDown') {
                e.preventDefault();
                setIdx((v) => Math.min(filtered.length - 1, v + 1));
              } else if (e.key === 'ArrowUp') {
                e.preventDefault();
                setIdx((v) => Math.max(0, v - 1));
              } else if (e.key === 'Enter' && filtered[idx]) {
                e.preventDefault();
                filtered[idx].run();
                onClose();
              }
            }}
          />
          <span className="kbd">ESC</span>
        </div>
        <div className="cmd-list">
          {filtered.length === 0 ? (
            <div className="empty-state" style={{ padding: '24px 12px' }}>
              {tr(lang, 'app.noCommands')}
            </div>
          ) : (
            filtered.map((cmd, i) => (
              <button
                key={cmd.id}
                type="button"
                className={`cmd-item ${i === idx ? 'selected' : ''}`}
                onMouseEnter={() => setIdx(i)}
                onClick={() => {
                  cmd.run();
                  onClose();
                }}
              >
                <span>{cmd.label}</span>
                {cmd.hint && (
                  <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                    {cmd.hint}
                  </span>
                )}
              </button>
            ))
          )}
        </div>
      </div>
    </div>
  );
}

interface AboutModalProps {
  open: boolean;
  onClose: () => void;
  bootstrap: BootstrapData | null;
  updates: UpdatesData | null;
  checking: boolean;
  canCheckUpdates: boolean;
  onCheckUpdates: () => void;
  lang: Lang;
}

export function AboutUpdatesModal({
  open,
  onClose,
  bootstrap,
  updates,
  checking,
  canCheckUpdates,
  onCheckUpdates,
  lang,
}: AboutModalProps) {
  if (!open) return null;

  const spfit = bootstrap?.executables.spfit;
  const spcat = bootstrap?.executables.spcat;

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card" onClick={(e) => e.stopPropagation()}>
        <div className="panel-head">
          <span className="panel-title">{tr(lang, 'about.title')}</span>
          <button type="button" className="btn btn-sm btn-ghost btn-icon" onClick={onClose}>
            <X size={15} />
          </button>
        </div>

        <div className="panel-body" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div>
              <div style={{ fontWeight: 700, fontSize: 15 }}>Pickett Runner</div>
              <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>{tr(lang, 'app.subtitle')}</div>
            </div>
            <span className="badge badge-accent mono">{bootstrap?.version ?? '—'}</span>
          </div>

          <div
            style={{
              padding: '10px 12px',
              borderRadius: 'var(--radius-sm)',
              background: 'var(--bg-subtle)',
              border: '1px solid var(--border)',
              display: 'flex',
              flexDirection: 'column',
              gap: 6,
            }}
          >
            <div style={{ fontSize: 11.5, fontWeight: 600, color: 'var(--text-muted)' }}>
              {tr(lang, 'about.engine')}
            </div>
            {[
              { name: 'spfit.exe', info: spfit },
              { name: 'spcat.exe', info: spcat },
            ].map((item) => (
              <div key={item.name} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', fontSize: 12 }}>
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }} className="mono">
                  {item.info?.available ? (
                    <CheckCircle2 size={14} style={{ color: 'var(--success)' }} />
                  ) : (
                    <XCircle size={14} style={{ color: 'var(--danger)' }} />
                  )}
                  {item.name}
                </span>
                <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                  {item.info?.path ?? 'Not found'}
                </span>
              </div>
            ))}
          </div>

          <div
            style={{
              padding: '12px',
              borderRadius: 'var(--radius-sm)',
              background: 'var(--bg-subtle)',
              border: '1px solid var(--border)',
              display: 'flex',
              flexDirection: 'column',
              gap: 6,
              fontSize: 12.5,
            }}
          >
            {checking || updates?.state === 'checking' ? (
              <span>{tr(lang, 'about.checking')}</span>
            ) : updates?.state === 'available' && updates.release ? (
              <>
                <span style={{ fontWeight: 700, color: 'var(--warn)' }}>
                  {tr(lang, 'about.available', { tag: updates.release.tag })}
                </span>
                <span style={{ color: 'var(--text-secondary)', fontSize: 12 }}>
                  {updates.release.name} · {updates.release.date}
                </span>
                {updates.release.notes && (
                  <pre className="raw-pre" style={{ maxHeight: 110, fontSize: 11.5 }}>
                    {updates.release.notes}
                  </pre>
                )}
              </>
            ) : updates?.state === 'up_to_date' ? (
              <span style={{ color: 'var(--success)', fontWeight: 600 }}>{tr(lang, 'about.upToDate')}</span>
            ) : updates?.state === 'no_release' && updates.latest_commit ? (
              <span>{tr(lang, 'about.noRelease', { sha: updates.latest_commit.sha })}</span>
            ) : updates?.state === 'offline' || updates?.state === 'error' ? (
              <span style={{ color: 'var(--text-muted)' }}>{tr(lang, 'about.offline')}</span>
            ) : (
              <span style={{ color: 'var(--text-muted)' }}>{tr(lang, 'about.checkNow')}</span>
            )}
          </div>

          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
            <div style={{ display: 'flex', gap: 8 }}>
              {canCheckUpdates && (
                <button type="button" className="btn btn-primary" disabled={checking} onClick={onCheckUpdates}>
                  <RefreshCw size={13} />
                  {tr(lang, 'about.checkNow')}
                </button>
              )}
              {(updates?.release?.url || updates?.repo?.url) && (
                <a
                  href={updates.release?.url || updates.repo?.url}
                  target="_blank"
                  rel="noreferrer"
                  className="btn"
                  style={{ textDecoration: 'none' }}
                >
                  <ExternalLink size={13} />
                  {tr(lang, 'about.openLink')}
                </a>
              )}
            </div>
            <button type="button" className="btn" onClick={onClose}>
              {tr(lang, 'about.close')}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

interface DuplicateConfirmModalProps {
  prompt: DuplicateConfirmationPrompt | null;
  refreshedNotice: boolean;
  submitting: boolean;
  onConfirm: (confirmationId: string, workspaceId: string) => void;
  onCancel: () => void;
  lang: Lang;
}

export function DuplicateConfirmModal({
  prompt,
  refreshedNotice,
  submitting,
  onConfirm,
  onCancel,
  lang,
}: DuplicateConfirmModalProps) {
  if (!prompt) return null;

  return (
    <div className="modal-backdrop" onClick={() => !submitting && onCancel()}>
      <div className="modal-card" style={{ width: 'min(640px, 100%)' }} onClick={(e) => e.stopPropagation()}>
        <div className="panel-head">
          <span className="panel-title" style={{ color: 'var(--warn)' }}>
            <AlertTriangle size={16} />
            {tr(lang, 'job.dupTitle')}
          </span>
          <button
            type="button"
            className="btn btn-sm btn-ghost btn-icon"
            disabled={submitting}
            onClick={onCancel}
          >
            <X size={15} />
          </button>
        </div>

        <div className="panel-body" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div style={{ fontSize: 12.5, color: 'var(--text-secondary)' }}>
            {tr(lang, 'job.dupBody', { count: prompt.duplicate_count })}
          </div>

          {refreshedNotice && (
            <div className="ops-dirty-banner" style={{ marginBottom: 0 }}>
              <AlertTriangle size={14} />
              <span>{tr(lang, 'job.dupRefreshed')}</span>
            </div>
          )}

          <div
            className="data-table-wrap"
            style={{ maxHeight: 240, border: '1px solid var(--border)', borderRadius: 'var(--radius-sm)' }}
          >
            <table className="data-table">
              <thead>
                <tr>
                  <th>{tr(lang, 'job.dupColKey')}</th>
                  <th className="num">{tr(lang, 'job.dupColCount')}</th>
                  <th>{tr(lang, 'job.dupColLines')}</th>
                </tr>
              </thead>
              <tbody>
                {prompt.duplicates.map((item, idx) => (
                  <tr key={`${item.key}-${idx}`}>
                    <td className="mono" style={{ whiteSpace: 'pre-wrap', wordBreak: 'break-all' }}>
                      {item.key}
                    </td>
                    <td className="mono num" style={{ fontWeight: 700, color: 'var(--warn)' }}>
                      ×{item.count}
                    </td>
                    <td className="mono">{item.line_nos.join(', ')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
            <button type="button" className="btn" disabled={submitting} onClick={onCancel}>
              {tr(lang, 'job.dupCancel')}
            </button>
            <button
              type="button"
              className="btn btn-primary"
              disabled={submitting}
              onClick={() => onConfirm(prompt.confirmation_id, prompt.workspace_id)}
            >
              <Play size={13} fill="currentColor" />
              {tr(lang, 'job.dupConfirm')}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

interface ReuseInputsModalProps {
  run: RunSummary | null;
  submitting: boolean;
  onSelect: (includeLin: boolean) => void;
  onCancel: () => void;
  lang: Lang;
}

export function ReuseInputsModal({
  run,
  submitting,
  onSelect,
  onCancel,
  lang,
}: ReuseInputsModalProps) {
  if (!run) return null;

  return (
    <div className="modal-backdrop" onClick={() => !submitting && onCancel()}>
      <div className="modal-card" style={{ width: 'min(520px, 100%)' }} onClick={(e) => e.stopPropagation()}>
        <div className="panel-head">
          <span className="panel-title">
            <History size={15} style={{ color: 'var(--accent)' }} />
            {tr(lang, 'reuse.title')}
          </span>
          <button
            type="button"
            className="btn btn-sm btn-ghost btn-icon"
            disabled={submitting}
            onClick={onCancel}
          >
            <X size={15} />
          </button>
        </div>

        <div className="panel-body" style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          <div style={{ fontSize: 12.5, color: 'var(--text-secondary)' }}>
            {tr(lang, 'reuse.body', {
              seq: String(run.seq).padStart(3, '0'),
              name: run.note || run.folder_name,
            })}
          </div>

          <button
            type="button"
            className="choice-card"
            disabled={submitting}
            onClick={() => onSelect(false)}
          >
            <span style={{ fontWeight: 700, fontSize: 13 }}>{tr(lang, 'reuse.keepLin')}</span>
            <span style={{ fontSize: 12, color: 'var(--text-secondary)' }}>{tr(lang, 'reuse.keepLinDesc')}</span>
          </button>

          <button
            type="button"
            className="choice-card"
            disabled={submitting}
            onClick={() => onSelect(true)}
          >
            <span style={{ fontWeight: 700, fontSize: 13 }}>{tr(lang, 'reuse.archiveLin')}</span>
            <span style={{ fontSize: 12, color: 'var(--text-secondary)' }}>{tr(lang, 'reuse.archiveLinDesc')}</span>
          </button>

          <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 4 }}>
            <button type="button" className="btn" disabled={submitting} onClick={onCancel}>
              {tr(lang, 'reuse.cancel')}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
