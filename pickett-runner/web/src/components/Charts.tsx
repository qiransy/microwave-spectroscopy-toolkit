import { useMemo, useState } from 'react';
import type { Lang, ResidualRow, RunSummary } from '../api/types';
import { tr } from '../i18n';

interface SparklineProps {
  runs: RunSummary[];
  selectedRunId: string | null;
  onSelectRun: (runId: string) => void;
  lang: Lang;
}

export function ConvergenceSparkline({ runs, selectedRunId, onSelectRun, lang }: SparklineProps) {
  const [hoveredId, setHoveredId] = useState<string | null>(null);

  const points = useMemo(() => {
    const valid = [...runs]
      .filter((r) => r.fit_ok && r.rms_khz !== null && Number.isFinite(r.rms_khz))
      .sort((a, b) => a.seq - b.seq);
    if (valid.length === 0) return [];
    const values = valid.map((r) => Math.max(0.001, r.rms_khz!));
    const logVals = values.map((v) => Math.log10(v));
    const minL = Math.min(...logVals);
    const maxL = Math.max(...logVals);
    const span = maxL - minL || 1;
    const w = 252;
    const h = 42;
    const padX = 6;
    const padY = 6;
    return valid.map((run, idx) => {
      const x = valid.length === 1 ? w / 2 : padX + (idx / (valid.length - 1)) * (w - padX * 2);
      const y = h - padY - ((logVals[idx] - minL) / span) * (h - padY * 2);
      return { run, x, y };
    });
  }, [runs]);

  const activePoint =
    points.find((p) => p.run.run_id === hoveredId) ??
    points.find((p) => p.run.run_id === selectedRunId) ??
    points[points.length - 1];

  if (points.length === 0) {
    return null;
  }

  const linePath = points.map((p, i) => `${i === 0 ? 'M' : 'L'} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(' ');
  const areaPath = `${linePath} L ${points[points.length - 1].x.toFixed(1)} 40 L ${points[0].x.toFixed(1)} 40 Z`;

  return (
    <div className="sparkline-card">
      <div className="sparkline-head">
        <span>{tr(lang, 'timeline.sparklineTitle')}</span>
        {activePoint && (
          <span className="mono" style={{ color: 'var(--accent)', fontWeight: 600 }}>
            #{activePoint.run.seq} · {activePoint.run.rms_khz?.toFixed(2)} kHz
          </span>
        )}
      </div>
      <svg viewBox="0 0 252 44" height="44" className="svg-chart">
        <defs>
          <linearGradient id="sparkArea" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="var(--accent)" stopOpacity="0.28" />
            <stop offset="100%" stopColor="var(--accent)" stopOpacity="0.01" />
          </linearGradient>
        </defs>
        <path d={areaPath} fill="url(#sparkArea)" />
        <path d={linePath} fill="none" stroke="var(--accent)" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
        {points.map((pt) => {
          const isSelected = pt.run.run_id === selectedRunId;
          const isHovered = pt.run.run_id === hoveredId;
          return (
            <g
              key={pt.run.run_id}
              style={{ cursor: 'pointer' }}
              onMouseEnter={() => setHoveredId(pt.run.run_id)}
              onMouseLeave={() => setHoveredId(null)}
              onClick={() => onSelectRun(pt.run.run_id)}
            >
              <circle cx={pt.x} cy={pt.y} r="9" fill="transparent" />
              <circle
                cx={pt.x}
                cy={pt.y}
                r={isSelected || isHovered ? 4 : 2.3}
                fill={isSelected ? 'var(--accent)' : 'var(--bg-panel)'}
                stroke="var(--accent)"
                strokeWidth="1.8"
              />
            </g>
          );
        })}
      </svg>
    </div>
  );
}

type TrajectoryMetric = 'rms' | 'norm' | 'lines';

interface TrajectoryProps {
  runs: RunSummary[];
  selectedRunId: string | null;
  onSelectRun: (runId: string) => void;
  lang: Lang;
}

export function ConvergenceTrajectoryChart({ runs, selectedRunId, onSelectRun, lang }: TrajectoryProps) {
  const [metric, setMetric] = useState<TrajectoryMetric>('rms');
  const [hoveredId, setHoveredId] = useState<string | null>(null);

  const chart = useMemo(() => {
    const ordered = [...runs]
      .filter((r) => {
        if (!r.fit_ok) return false;
        if (metric === 'rms') return r.rms_khz !== null;
        if (metric === 'norm') return r.norm_rms !== null;
        return r.lines !== null;
      })
      .sort((a, b) => a.seq - b.seq);

    if (ordered.length === 0) return null;

    const rawValues = ordered.map((r) =>
      metric === 'rms' ? r.rms_khz! : metric === 'norm' ? r.norm_rms! : r.lines!,
    );
    const minVal = Math.min(...rawValues);
    const maxVal = Math.max(...rawValues);
    const span = maxVal - minVal || Math.max(1, maxVal * 0.2);

    const W = 460;
    const H = 152;
    const padL = 48;
    const padR = 14;
    const padT = 14;
    const padB = 26;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;

    const pts = ordered.map((run, idx) => {
      const x = ordered.length === 1 ? padL + plotW / 2 : padL + (idx / (ordered.length - 1)) * plotW;
      const val = rawValues[idx];
      const y = padT + plotH - ((val - minVal) / span) * plotH;
      return { run, val, x, y };
    });

    const ticks = [0, 0.5, 1].map((t) => ({
      y: padT + plotH - t * plotH,
      label: (minVal + t * span).toFixed(metric === 'lines' ? 0 : metric === 'rms' ? 1 : 2),
    }));

    return { W, H, padL, padR, padT, padB, plotH, pts, ticks };
  }, [runs, metric]);

  const active =
    chart?.pts.find((p) => p.run.run_id === hoveredId) ??
    chart?.pts.find((p) => p.run.run_id === selectedRunId) ??
    null;

  return (
    <div className="panel-card">
      <div className="panel-head">
        <span className="panel-title">{tr(lang, 'chart.convergence')}</span>
        <div className="segmented">
          {(['rms', 'norm', 'lines'] as TrajectoryMetric[]).map((m) => (
            <button
              key={m}
              type="button"
              className={`segmented-btn ${metric === m ? 'active' : ''}`}
              onClick={() => setMetric(m)}
            >
              {tr(lang, `chart.metric.${m}`)}
            </button>
          ))}
        </div>
      </div>
      <div className="panel-body" style={{ padding: '10px 14px 12px' }}>
        {!chart ? (
          <div className="empty-state" style={{ padding: '24px 12px' }}>
            {tr(lang, 'chart.noFitData')}
          </div>
        ) : (
          <>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11.5, marginBottom: 4, minHeight: 18 }}>
              <span style={{ color: 'var(--text-muted)' }}>
                {active ? `#${String(active.run.seq).padStart(3, '0')} · ${active.run.note}` : ''}
              </span>
              {active && (
                <span className="mono" style={{ color: 'var(--accent)', fontWeight: 700 }}>
                  {metric === 'rms'
                    ? `${active.val.toFixed(3)} kHz`
                    : metric === 'norm'
                      ? active.val.toFixed(3)
                      : tr(lang, 'timeline.lines', { count: active.val })}
                </span>
              )}
            </div>
            <svg viewBox={`0 0 ${chart.W} ${chart.H}`} height="152" className="svg-chart">
              <defs>
                <linearGradient id="trajGrad" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="var(--accent)" stopOpacity="0.22" />
                  <stop offset="100%" stopColor="var(--accent)" stopOpacity="0.01" />
                </linearGradient>
              </defs>
              {chart.ticks.map((tk, idx) => (
                <g key={idx}>
                  <line
                    x1={chart.padL}
                    x2={chart.W - chart.padR}
                    y1={tk.y}
                    y2={tk.y}
                    stroke="var(--chart-grid)"
                    strokeDasharray="3 3"
                  />
                  <text
                    x={chart.padL - 8}
                    y={tk.y + 3.5}
                    textAnchor="end"
                    fontSize="10"
                    fill="var(--text-muted)"
                    className="mono"
                  >
                    {tk.label}
                  </text>
                </g>
              ))}
              <path
                d={`${chart.pts.map((p, i) => `${i === 0 ? 'M' : 'L'} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(' ')} L ${chart.pts[chart.pts.length - 1].x.toFixed(1)} ${chart.padT + chart.plotH} L ${chart.pts[0].x.toFixed(1)} ${chart.padT + chart.plotH} Z`}
                fill="url(#trajGrad)"
              />
              <path
                d={chart.pts.map((p, i) => `${i === 0 ? 'M' : 'L'} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(' ')}
                fill="none"
                stroke="var(--accent)"
                strokeWidth="2.2"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
              {chart.pts.map((pt, i) => {
                const isSelected = pt.run.run_id === selectedRunId;
                const isHovered = pt.run.run_id === hoveredId;
                const showXLabel =
                  chart.pts.length <= 10 || i === 0 || i === chart.pts.length - 1 || i % Math.ceil(chart.pts.length / 6) === 0;
                return (
                  <g
                    key={pt.run.run_id}
                    style={{ cursor: 'pointer' }}
                    onMouseEnter={() => setHoveredId(pt.run.run_id)}
                    onMouseLeave={() => setHoveredId(null)}
                    onClick={() => onSelectRun(pt.run.run_id)}
                  >
                    {isSelected && (
                      <line
                        x1={pt.x}
                        x2={pt.x}
                        y1={chart.padT}
                        y2={chart.padT + chart.plotH}
                        stroke="var(--accent)"
                        strokeOpacity="0.35"
                        strokeDasharray="2 2"
                      />
                    )}
                    <circle cx={pt.x} cy={pt.y} r="11" fill="transparent" />
                    <circle
                      cx={pt.x}
                      cy={pt.y}
                      r={isSelected ? 5 : isHovered ? 4.2 : 3}
                      fill={isSelected ? 'var(--accent)' : 'var(--bg-panel)'}
                      stroke="var(--accent)"
                      strokeWidth="2"
                    />
                    {showXLabel && (
                      <text
                        x={pt.x}
                        y={chart.H - 6}
                        textAnchor="middle"
                        fontSize="10"
                        fill={isSelected ? 'var(--accent)' : 'var(--text-muted)'}
                        fontWeight={isSelected ? '700' : '400'}
                        className="mono"
                      >
                        #{pt.run.seq}
                      </text>
                    )}
                  </g>
                );
              })}
            </svg>
          </>
        )}
      </div>
    </div>
  );
}

interface RadarProps {
  residuals: ResidualRow[];
  onSelectRecord: (recordNo: number) => void;
  lang: Lang;
}

export function ResidualOutlierRadar({ residuals, onSelectRecord, lang }: RadarProps) {
  const [hovered, setHovered] = useState<ResidualRow | null>(null);

  const bars = useMemo(() => {
    const valid = residuals.filter((r) => r.uncertainty > 0).slice(0, 48);
    if (valid.length === 0) return null;
    const ratios = valid.map((r) => Math.abs(r.difference / r.uncertainty));
    const maxR = Math.max(3.5, ...ratios);
    const W = 400;
    const H = 152;
    const padL = 34;
    const padR = 10;
    const padT = 14;
    const padB = 24;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;
    const slotW = plotW / valid.length;
    const barW = Math.max(3, Math.min(11, slotW * 0.68));
    const yFor = (val: number) => padT + plotH - (val / maxR) * plotH;

    return {
      W,
      H,
      padL,
      padR,
      padT,
      plotH,
      y2: yFor(2),
      y3: yFor(3),
      items: valid.map((row, idx) => {
        const ratio = ratios[idx];
        const x = padL + idx * slotW + (slotW - barW) / 2;
        const y = yFor(ratio);
        const h = Math.max(2, padT + plotH - y);
        const level = ratio >= 3 ? 'err' : ratio >= 2 ? 'warn' : 'ok';
        return { row, ratio, x, y, w: barW, h, level };
      }),
    };
  }, [residuals]);

  const active = hovered ?? bars?.items[0]?.row ?? null;
  const activeRatio = active && active.uncertainty > 0 ? active.difference / active.uncertainty : null;

  return (
    <div className="panel-card">
      <div className="panel-head">
        <span className="panel-title">{tr(lang, 'chart.radar')}</span>
        <span style={{ fontSize: 11, color: 'var(--text-muted)' }}>{tr(lang, 'chart.radarHint')}</span>
      </div>
      <div className="panel-body" style={{ padding: '10px 14px 12px' }}>
        {!bars ? (
          <div className="empty-state" style={{ padding: '24px 12px' }}>
            {tr(lang, 'chart.noFitData')}
          </div>
        ) : (
          <>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11.5, marginBottom: 4, minHeight: 18 }}>
              <span className="mono" style={{ color: 'var(--text-muted)' }}>
                {active ? `#${active.record_no} · ${active.qn}` : ''}
              </span>
              {active && activeRatio !== null && (
                <span
                  className="mono"
                  style={{
                    fontWeight: 700,
                    color:
                      Math.abs(activeRatio) >= 3
                        ? 'var(--danger)'
                        : Math.abs(activeRatio) >= 2
                          ? 'var(--warn)'
                          : 'var(--accent)',
                  }}
                >
                  {(active.difference * 1000).toFixed(2)} kHz ({activeRatio >= 0 ? '+' : ''}
                  {activeRatio.toFixed(2)}σ)
                </span>
              )}
            </div>
            <svg viewBox={`0 0 ${bars.W} ${bars.H}`} height="152" className="svg-chart">
              <line x1={bars.padL} x2={bars.W - bars.padR} y1={bars.y3} y2={bars.y3} stroke="var(--danger)" strokeOpacity="0.45" strokeDasharray="3 3" />
              <text x={bars.padL - 6} y={bars.y3 + 3.5} textAnchor="end" fontSize="9.5" fill="var(--danger)" className="mono">
                3σ
              </text>
              <line x1={bars.padL} x2={bars.W - bars.padR} y1={bars.y2} y2={bars.y2} stroke="var(--warn)" strokeOpacity="0.5" strokeDasharray="3 3" />
              <text x={bars.padL - 6} y={bars.y2 + 3.5} textAnchor="end" fontSize="9.5" fill="var(--warn)" className="mono">
                2σ
              </text>
              <line
                x1={bars.padL}
                x2={bars.W - bars.padR}
                y1={bars.padT + bars.plotH}
                y2={bars.padT + bars.plotH}
                stroke="var(--border-strong)"
              />
              {bars.items.map((b) => {
                const fill =
                  b.level === 'err' ? 'var(--danger)' : b.level === 'warn' ? 'var(--warn)' : 'var(--accent)';
                const isHover = hovered?.record_no === b.row.record_no;
                return (
                  <g
                    key={b.row.record_no}
                    style={{ cursor: 'pointer' }}
                    onMouseEnter={() => setHovered(b.row)}
                    onMouseLeave={() => setHovered(null)}
                    onClick={() => onSelectRecord(b.row.record_no)}
                  >
                    <rect x={b.x - 1} y={bars.padT} width={b.w + 2} height={bars.plotH} fill="transparent" />
                    <rect
                      x={b.x}
                      y={b.y}
                      width={b.w}
                      height={b.h}
                      rx="2"
                      fill={fill}
                      fillOpacity={isHover ? 1 : 0.78}
                    />
                  </g>
                );
              })}
            </svg>
          </>
        )}
      </div>
    </div>
  );
}
