import {
  ApiClientError,
  type ArtifactAction,
  type BootstrapData,
  type CompareData,
  type DraftData,
  type DraftIntData,
  type DraftKind,
  type DraftLinData,
  type DraftOp,
  type DraftParData,
  type DraftWithEtag,
  type InputKind,
  type JobData,
  type JobStage,
  type Lang,
  type ParParameter,
  type PickettBackend,
  type PickettEvent,
  type PreflightData,
  type PrefsData,
  type PrefsPatch,
  type ProjectConfig,
  type PublishResultData,
  type ResidualRow,
  type ReuseRequest,
  type RunDetailData,
  type RunJobRequest,
  type RunMetaPatch,
  type RunsListData,
  type RunSummary,
  type SseSubscriptionHandlers,
  type UpdatesResponse,
  type WorkspaceData,
} from './types';

function parsePar(text: string): DraftParData['parsed'] {
  const lines = text.split(/\r?\n/);
  let control: DraftParData['parsed']['control'] = null;
  if (lines.length >= 2) {
    const parts = lines[1].trim().split(/[\s,]+/);
    const npar = Number.parseInt(parts[0] ?? '', 10);
    const nline = Number.parseInt(parts[1] ?? '', 10);
    if (Number.isFinite(npar) && Number.isFinite(nline)) {
      control = { line_no: 2, npar, nline };
    }
  }
  const parameters: ParParameter[] = [];
  for (let i = 3; i < lines.length; i++) {
    const raw = lines[i];
    if (!raw.trim()) continue;
    const slash = raw.indexOf('/');
    const head = (slash === -1 ? raw : raw.slice(0, slash)).trim();
    const comment = slash === -1 ? '' : raw.slice(slash + 1).trim();
    const tokens = head.split(/[\s,]+/).filter(Boolean);
    if (tokens.length < 3 || !/^[+-]?\d+$/.test(tokens[0])) continue;
    const code = tokens[0];
    const valueRaw = tokens[1];
    const constraintRaw = tokens[2];
    const val = Number(valueRaw.replace(/[Dd]/g, 'E'));
    const cons = Number(constraintRaw.replace(/[Dd]/g, 'E'));
    let state: ParParameter['state'] = 'unknown';
    if (code.startsWith('-')) {
      state = 'linked';
    } else if (Number.isFinite(cons)) {
      state = Math.abs(cons) < 1e-30 ? 'fixed' : 'free';
    }
    parameters.push({
      line_no: i + 1,
      code,
      value: Number.isFinite(val) ? val : null,
      value_raw: valueRaw,
      constraint: Number.isFinite(cons) ? cons : null,
      constraint_raw: constraintRaw,
      state,
      comment,
    });
  }
  return { control, parameters };
}

function parseIntFile(text: string): { structured_editable: boolean; parsed: DraftIntData['parsed'] } {
  const lines = text.split(/\r?\n/);
  const line2 = lines[1] ?? '';
  if (line2.includes(',')) {
    return { structured_editable: false, parsed: { fqlim: null, fend: null, temp: null } };
  }
  const tokens = line2.split('/')[0].trim().split(/\s+/).filter(Boolean);
  if (tokens.length !== 9) {
    return { structured_editable: false, parsed: { fqlim: null, fend: null, temp: null } };
  }
  const fend = Number(tokens[4]);
  const fqlim = Number(tokens[7]);
  const temp = Number(tokens[8]);
  return {
    structured_editable: true,
    parsed: {
      fqlim: Number.isFinite(fqlim) ? fqlim : null,
      fend: Number.isFinite(fend) ? fend : null,
      temp: Number.isFinite(temp) ? temp : null,
    },
  };
}

function parseLinFile(text: string): DraftLinData['parsed'] {
  const rawLines = text.split(/\r?\n/).filter((l) => l.trim().length > 0);
  const preview = rawLines.slice(0, 60).map((raw, idx) => {
    const qBlock = raw.slice(0, 36).padEnd(36, ' ');
    const qn: (string | null)[] = [];
    for (let i = 0; i < 36; i += 3) {
      const cell = qBlock.slice(i, i + 3).trim();
      qn.push(cell ? cell : null);
    }
    const tail = raw.slice(36).trim().split(/\s+/);
    const freq = tail[0] ? Number(tail[0]) : Number.NaN;
    const unc = tail[1] ? Number(tail[1]) : Number.NaN;
    return {
      line_no: idx + 1,
      raw,
      qn,
      frequency: Number.isFinite(freq) ? freq : null,
      uncertainty: Number.isFinite(unc) ? unc : null,
    };
  });
  return { line_count: rawLines.length, preview };
}

const DEMO_PAR_BASE = [
  'Homo-3 two-state tunneling demo',
  '  12   153   10   0   0.0000E+00   1.0000E+06   1.0000E+00 1.0000000000',
  'a   3  1  0  50  0  1  1  1  1  -1  0',
  '  10000   2418.736420   1.0E+10 / A (0+)',
  '  20000   1105.482190   1.0E+10 / B (0+)',
  '  30000    842.194310   1.0E+10 / C (0+)',
  '  10011   2418.712040   1.0E+10 / A (0-)',
  '  20011   1105.479610   1.0E+10 / B (0-)',
  '  30011    842.188950   1.0E+10 / C (0-)',
  '     99     14.826350   1.0E+10 / DeltaE (0- - 0+)',
  '   -200     -0.000248   1.0E+04 / -Delta_J',
  '  -1100     -0.001184   1.0E+04 / -Delta_JK',
  '  -2000     -0.003420   1D-37 / -Delta_K (fixed)',
  ' -40100     -0.000062   1.0E+04 / -delta_J',
  ' -41000     -0.000415   1D-37 / -delta_K (fixed)',
  '',
].join('\r\n');

const DEMO_INT_BASE = [
  'Homo-3 2-18 GHz jet prediction',
  '0  91  2480.0  0  20  -10.0  -10.0  18.0  1.5',
  ' 001  1.420',
  ' 002  0.680',
  ' 003  0.290',
  '',
].join('\r\n');

const DEMO_LIN_BASE = [
  '  3  0  3  0  2  0  2  0            5812.44120  0.00500  1.00000',
  '  3  1  3  0  2  1  2  0            5490.82350  0.00500  1.00000',
  '  3  1  2  0  2  1  1  0            6214.19830  0.00500  1.00000',
  '  4  0  4  0  3  0  3  0            7691.03280  0.00500  1.00000',
  '  4  1  4  0  3  1  3  0            7308.61940  0.00500  1.00000',
  '  4  1  3  0  3  1  2  0            8270.44510  0.00500  1.00000',
  '  5  0  5  1  4  0  4  1            9530.12860  0.00500  1.00000',
  '  5  1  5  1  4  1  4  1            9118.90240  0.00500  1.00000',
  '  5  1  4  1  4  1  3  1           10309.77410  0.00500  1.00000',
  '  6  0  6  0  5  0  5  0           11334.61890  0.00500  1.00000',
  '  6  1  6  0  5  1  5  0           10919.34220  0.00500  1.00000',
  '  6  1  6  0  5  1  5  0           10919.34220  0.00500  1.00000',
  '',
].join('\r\n');

interface MockProjectSeed {
  projectId: string;
  path: string;
  runs: RunSummary[];
  currentPublishedRunId: string | null;
  publishState: RunsListData['publish_state'];
  parBase: string;
  intBase: string;
  linBase: string;
}

function buildDemoRuns(): RunSummary[] {
  const specs: Array<[number, string, number, number | null, number | null, number | null, 'done' | 'failed', boolean]> = [
    [1, '初始刚体 A/B/C 试拟合', 24, 218.4, 43.68, 420, 'done', false],
    [2, '加入 a-type R 支高强度线', 42, 94.2, 18.84, 610, 'done', false],
    [3, '放开四阶离心畸变 Delta_J', 58, 41.8, 8.36, 780, 'done', true],
    [4, '补充 0- 隧穿态初步归属', 76, 28.5, 5.7, 1020, 'done', true],
    [5, '尝试放开 Delta_K 发散失败', 88, null, null, null, 'failed', false],
    [6, '固定 Delta_K 并放开 DeltaE', 96, 14.32, 2.86, 1280, 'done', true],
    [7, '剔除两条疑似错归属 b-type 线', 112, 8.94, 1.79, 1420, 'done', true],
    [8, '扩充 Ka=2 跃迁组', 129, 6.41, 1.28, 1510, 'done', true],
    [9, '加入 Ka=3 与高 J Q 支', 146, 4.89, 0.98, 1608, 'done', true],
    [10, '微调约束 · 最终 153 条归属', 153, 4.251, 0.85, 1651, 'done', true],
  ];
  return specs
    .map(([seq, note, lines, rmsKhz, normRms, catLines, statusId, published]) => {
      const runId = `r_homo3_${String(seq).padStart(3, '0')}`;
      return {
        run_id: runId,
        seq,
        folder_name: `${String(seq).padStart(3, '0')}_${note}`,
        note,
        mode_id: 'fit_predict' as const,
        status_id: statusId,
        time: `2026-11-${String(14 + seq).padStart(2, '0')}T${String(9 + (seq % 10)).padStart(2, '0')}:25:00`,
        lines,
        rms_mhz: rmsKhz !== null ? Number((rmsKhz / 1000).toFixed(6)) : null,
        rms_khz: rmsKhz,
        norm_rms: normRms,
        cat_lines: catLines,
        published,
        is_current_published: seq === 10,
        fit_ok: statusId === 'done',
        parent_run_id: seq > 1 ? `r_homo3_${String(seq === 6 ? 4 : seq - 1).padStart(3, '0')}` : null,
        pinned: seq === 10 || seq === 6,
        tags: seq === 10 ? ['baseline', 'tunneling'] : seq === 6 ? ['DeltaE'] : [],
        error_info:
          statusId === 'failed'
            ? { code: 'err.spfit_incomplete', params: {} }
            : null,
      };
    })
    .reverse();
}

function buildResidualsForRun(summary: RunSummary): ResidualRow[] {
  if (!summary.fit_ok || !summary.lines) return [];
  const scale = (summary.rms_khz ?? 5) / 4.251;
  const rows: ResidualRow[] = [];
  const count = Math.min(summary.lines, 42);
  for (let i = 0; i < count; i++) {
    const j = (i % 12) + 2;
    const ka = i % 4;
    const kc = Math.max(0, j - ka - (i % 2));
    const v = i % 2;
    const obs = Number((3200 + i * 214.37125).toFixed(5));
    // Deterministic realistic distribution with 2 strong outliers and 4 moderate warnings
    let ratio = ((i * 37) % 19 - 9) * 0.14;
    if (i === 0) ratio = 3.42;
    else if (i === 1) ratio = -3.14;
    else if (i === 2) ratio = 2.68;
    else if (i === 3) ratio = -2.35;
    else if (i === 4) ratio = 2.11;
    const unc = 0.005;
    const diff = Number((ratio * unc * Math.min(scale, 2.2)).toFixed(6));
    const calc = Number((obs - diff).toFixed(5));
    const qn = `${String(j).padStart(2, ' ')} ${ka} ${String(kc).padStart(2, ' ')} ${v}  ${String(j - 1).padStart(2, ' ')} ${ka} ${String(Math.max(0, kc - 1)).padStart(2, ' ')} ${v}`;
    rows.push({
      record_no: i + 1,
      qn,
      observed: obs,
      calculated: calc,
      difference: diff,
      uncertainty: unc,
      unit: 'MHz',
      raw: [
        String(i + 1),
        qn,
        obs.toFixed(5),
        calc.toFixed(5),
        diff.toFixed(6),
        unc.toFixed(5),
      ],
    });
  }
  return rows.sort((a, b) => Math.abs(b.difference / b.uncertainty) - Math.abs(a.difference / a.uncertainty));
}

function buildAltProjectRuns(): RunSummary[] {
  return [
    {
      run_id: 'r_water_002',
      seq: 2,
      folder_name: '002_加四极超精细',
      note: '加四极超精细',
      mode_id: 'fit_predict',
      status_id: 'done',
      time: '2026-11-29T16:40:00',
      lines: 64,
      rms_mhz: 0.00612,
      rms_khz: 6.12,
      norm_rms: 1.224,
      cat_lines: 920,
      published: true,
      is_current_published: true,
      fit_ok: true,
      parent_run_id: 'r_water_001',
      pinned: true,
      error_info: null,
    },
    {
      run_id: 'r_water_001',
      seq: 1,
      folder_name: '001_初猜拟合',
      note: '初猜拟合',
      mode_id: 'fit_only',
      status_id: 'done',
      time: '2026-11-28T11:10:00',
      lines: 28,
      rms_mhz: 0.0324,
      rms_khz: 32.4,
      norm_rms: 6.48,
      cat_lines: null,
      published: false,
      is_current_published: false,
      fit_ok: true,
      parent_run_id: null,
      pinned: false,
      error_info: null,
    },
  ];
}

export class MockPickettBackend implements PickettBackend {
  readonly isMock = true;
  private prefs: PrefsData = {
    lang: 'zh',
    theme: 'system',
    geometry: '1280x820+40+30',
    recent_projects: ['C:\\Spectra\\Homo-3-Tunneling', 'C:\\Spectra\\Pyrazine-H2O'],
  };
  private readonly seeds: Map<string, MockProjectSeed>;
  private activePath = 'C:\\Spectra\\Homo-3-Tunneling';
  private workspaceSeq = 0;
  private activeWorkspaceId: string | null = null;
  private configs = new Map<string, ProjectConfig>();
  private draftTexts = new Map<string, Record<DraftKind, string>>();
  private draftEdited = new Map<string, Record<DraftKind, boolean>>();
  private draftRevs = new Map<string, Record<DraftKind, number>>();
  private eventSeq = 40;
  private listeners = new Set<SseSubscriptionHandlers>();
  private updatePolls = 0;
  private parentRunIds = new Map<string, string | null>();
  private jobs = new Map<string, JobData>();
  private jobTimers = new Map<string, ReturnType<typeof setTimeout>[]>();
  private activeJobsByProject = new Map<string, string>();
  private jobSeq = 0;
  private pendingConfirmations = new Map<string, { path: string; linText: string }>();
  private confirmSeq = 0;

  constructor() {
    const p1: MockProjectSeed = {
      projectId: 'p_homo3',
      path: 'C:\\Spectra\\Homo-3-Tunneling',
      runs: buildDemoRuns(),
      currentPublishedRunId: 'r_homo3_010',
      publishState: 'matched',
      parBase: DEMO_PAR_BASE,
      intBase: DEMO_INT_BASE,
      linBase: DEMO_LIN_BASE,
    };
    const p2: MockProjectSeed = {
      projectId: 'p_pyrazine',
      path: 'C:\\Spectra\\Pyrazine-H2O',
      runs: buildAltProjectRuns(),
      currentPublishedRunId: 'r_water_002',
      publishState: 'matched',
      parBase: DEMO_PAR_BASE.replace('Homo-3 two-state tunneling demo', 'Pyrazine-H2O cluster'),
      intBase: 'Pyrazine-H2O ambiguous comma INT\r\n0,91,1800.0,,18,-10.0,-10.0,18.0,2.0\r\n 001  1.100\r\n',
      linBase: DEMO_LIN_BASE.split(/\r?\n/).slice(0, 8).join('\r\n') + '\r\n',
    };
    this.seeds = new Map([
      [p1.path, p1],
      [p2.path, p2],
    ]);
    for (const seed of this.seeds.values()) {
      this.configs.set(seed.path, {
        paths: {
          lin: `${seed.path}\\assigned.lin`,
          par: `${seed.path}\\model.par`,
          int: `${seed.path}\\predict.int`,
          var: `${seed.path}\\model.var`,
        },
        mode_id: 'fit_predict',
        check_qn: true,
        nq: 4,
        publish: true,
        note: seed.projectId === 'p_homo3' ? '复核 Ka=1 重复归属' : '',
      });
      this.draftTexts.set(seed.path, {
        par: seed.parBase,
        int: seed.intBase,
        lin: seed.linBase,
      });
      this.draftEdited.set(seed.path, {
        par: seed.projectId === 'p_homo3',
        int: false,
        lin: false,
      });
      this.draftRevs.set(seed.path, { par: 1, int: 1, lin: 1 });
    }
  }

  getCurrentWorkspaceId(): string | null {
    return this.activeWorkspaceId;
  }

  private getSeed(path = this.activePath): MockProjectSeed {
    return this.seeds.get(path) ?? this.seeds.values().next().value!;
  }

  private assertWorkspace(workspaceId?: string): void {
    if (workspaceId && this.activeWorkspaceId && workspaceId !== this.activeWorkspaceId) {
      throw new ApiClientError(409, 'workspace.stale', {});
    }
  }

  private draftEtag(path: string, kind: DraftKind): string {
    const rev = this.draftRevs.get(path)?.[kind] ?? 1;
    const seed = this.getSeed(path);
    return `"${kind}-${seed.projectId}-${rev}"`;
  }

  private draftRevision(path: string, kind: DraftKind): string {
    const rev = this.draftRevs.get(path)?.[kind] ?? 1;
    const seed = this.getSeed(path);
    return `${kind}-${seed.projectId}-${rev}`;
  }

  private buildWorkspace(path: string): WorkspaceData {
    const seed = this.getSeed(path);
    const config = this.configs.get(seed.path)!;
    const edited = this.draftEdited.get(seed.path)!;
    return {
      project_id: seed.projectId,
      workspace_id: this.activeWorkspaceId ?? 'w_mock_1',
      path: seed.path,
      config: { ...config, paths: { ...config.paths } },
      drafts: {
        par: { is_edited: edited.par, revision: this.draftRevision(seed.path, 'par') },
        int: { is_edited: edited.int, revision: this.draftRevision(seed.path, 'int') },
        lin: { is_edited: edited.lin, revision: this.draftRevision(seed.path, 'lin') },
      },
      parent_run_id: this.parentRunIds.get(seed.path) ?? null,
      active_job_id: this.activeJobsByProject.get(seed.projectId) ?? null,
    };
  }

  async getBootstrap(): Promise<BootstrapData> {
    return {
      version: '2.0.0',
      build_info: {},
      lang: this.prefs.lang,
      theme: this.prefs.theme,
      geometry: this.prefs.geometry,
      recent_projects: [...this.prefs.recent_projects],
      last_project: this.activePath,
      executables: {
        spfit: { available: true, path: 'C:\\Pickett\\spfit.exe' },
        spcat: { available: true, path: 'C:\\Pickett\\spcat.exe' },
      },
      capabilities: [
        'app.prefs',
        'app.updates',
        'project.open',
        'project.config',
        'draft.read',
        'draft.write_text',
        'draft.write_ops',
        'draft.discard',
        'project.preflight',
        'runs.list',
        'runs.detail',
        'runs.export_text',
        'runs.compare',
        'runs.reuse',
        'runs.publish',
        'runs.meta',
        'jobs.run',
        'jobs.cancel',
        'events.stream',
      ],
    };
  }

  async patchPrefs(patch: PrefsPatch): Promise<PrefsData> {
    this.prefs = { ...this.prefs, ...patch };
    return { ...this.prefs, recent_projects: [...this.prefs.recent_projects] };
  }

  async getUpdates(): Promise<UpdatesResponse> {
    this.updatePolls += 1;
    if (this.updatePolls === 1) {
      return {
        status: 202,
        retryAfterSec: 1,
        data: {
          state: 'checking',
          has_update: null,
          repo: null,
          release: null,
          latest_commit: null,
          error_info: null,
        },
      };
    }
    return {
      status: 200,
      retryAfterSec: null,
      data: {
        state: 'up_to_date',
        has_update: false,
        repo: {
          url: 'https://github.com/qiransy/microwave-spectroscopy-toolkit',
          description: 'Pickett Runner | Microwave rotational spectroscopy toolkit',
          stars: 18,
          updated_at: '2026-12-02',
        },
        release: {
          tag: 'v2.0.0',
          name: 'Pickett Runner v2.0.0',
          url: 'https://github.com/qiransy/microwave-spectroscopy-toolkit/releases',
          date: '2026-12-02',
          notes: 'WebView2 workbench with structured drafts, job cancellation and run comparison.',
        },
        latest_commit: null,
        error_info: null,
      },
    };
  }

  async openProject(path: string): Promise<WorkspaceData> {
    const seed = this.getSeed(path);
    this.activePath = seed.path;
    this.workspaceSeq += 1;
    this.activeWorkspaceId = `w_${seed.projectId}_${this.workspaceSeq}`;
    if (!this.prefs.recent_projects.includes(seed.path)) {
      this.prefs.recent_projects = [seed.path, ...this.prefs.recent_projects].slice(0, 8);
    }
    return this.buildWorkspace(seed.path);
  }

  async saveConfig(config: ProjectConfig, workspaceId?: string): Promise<WorkspaceData> {
    this.assertWorkspace(workspaceId);
    const seed = this.getSeed();
    this.configs.set(seed.path, { ...config, paths: { ...config.paths } });
    return this.buildWorkspace(seed.path);
  }

  private buildDraft<K extends DraftKind>(path: string, kind: K): DraftWithEtag<Extract<DraftData, { kind: K }>> {
    const text = this.draftTexts.get(path)![kind];
    const isEdited = this.draftEdited.get(path)![kind];
    const etag = this.draftEtag(path, kind);
    if (kind === 'par') {
      const draft: DraftParData = {
        kind: 'par',
        text,
        encoding: 'utf-8-sig',
        is_edited: isEdited,
        structured_editable: true,
        parsed: parsePar(text),
      };
      return { draft: draft as Extract<DraftData, { kind: K }>, etag };
    }
    if (kind === 'int') {
      const parsed = parseIntFile(text);
      const draft: DraftIntData = {
        kind: 'int',
        text,
        encoding: 'utf-8-sig',
        is_edited: isEdited,
        structured_editable: parsed.structured_editable,
        parsed: parsed.parsed,
      };
      return { draft: draft as Extract<DraftData, { kind: K }>, etag };
    }
    const draft: DraftLinData = {
      kind: 'lin',
      text,
      encoding: 'utf-8-sig',
      is_edited: isEdited,
      structured_editable: false,
      parsed: parseLinFile(text),
    };
    return { draft: draft as Extract<DraftData, { kind: K }>, etag };
  }

  async getDraft<K extends DraftKind>(
    kind: K,
    workspaceId?: string,
  ): Promise<DraftWithEtag<Extract<DraftData, { kind: K }>>> {
    this.assertWorkspace(workspaceId);
    const seed = this.getSeed();
    return this.buildDraft(seed.path, kind);
  }

  async putDraftText<K extends DraftKind>(
    kind: K,
    text: string,
    etag: string,
    workspaceId?: string,
  ): Promise<DraftWithEtag<Extract<DraftData, { kind: K }>>> {
    this.assertWorkspace(workspaceId);
    const seed = this.getSeed();
    if (!etag) {
      throw new ApiClientError(428, 'draft.precondition_required', { kind });
    }
    const currentEtag = this.draftEtag(seed.path, kind);
    if (etag !== currentEtag) {
      throw new ApiClientError(412, 'draft.changed', { kind });
    }
    this.draftTexts.get(seed.path)![kind] = text;
    this.draftEdited.get(seed.path)![kind] = true;
    this.draftRevs.get(seed.path)![kind] += 1;
    return this.buildDraft(seed.path, kind);
  }

  async putDraftOps<K extends 'par' | 'int'>(
    kind: K,
    ops: DraftOp[],
    etag: string,
    workspaceId?: string,
  ): Promise<DraftWithEtag<Extract<DraftData, { kind: K }>>> {
    this.assertWorkspace(workspaceId);
    const seed = this.getSeed();
    if (!etag) {
      throw new ApiClientError(428, 'draft.precondition_required', { kind });
    }
    const currentEtag = this.draftEtag(seed.path, kind);
    if (etag !== currentEtag) {
      throw new ApiClientError(412, 'draft.changed', { kind });
    }
    let text = this.draftTexts.get(seed.path)![kind];
    const eol = text.includes('\r\n') ? '\r\n' : '\n';
    const lines = text.split(/\r?\n/);

    if (kind === 'int') {
      const parsed = parseIntFile(text);
      if (!parsed.structured_editable) {
        throw new ApiClientError(422, 'draft.text_only', { kind });
      }
      const line2 = lines[1] ?? '';
      const slash = line2.indexOf('/');
      const head = slash === -1 ? line2 : line2.slice(0, slash);
      const comment = slash === -1 ? '' : line2.slice(slash);
      const tokens = head.trim().split(/\s+/);
      const colMap = { fend: 4, fqlim: 7, temp: 8 } as const;
      for (const op of ops) {
        if (op.op !== 'set_int_field') throw new ApiClientError(422, 'draft.text_only', { kind });
        tokens[colMap[op.field]] = String(op.value).trim();
      }
      lines[1] = tokens.join('  ') + comment;
      text = lines.join(eol);
    } else {
      for (const op of ops) {
        if (op.op === 'set_value' || op.op === 'set_constraint') {
          const idx = op.line_no - 1;
          if (idx < 3 || idx >= lines.length) throw new ApiClientError(422, 'draft.text_only', { kind });
          const rawLine = lines[idx];
          const slash = rawLine.indexOf('/');
          const head = slash === -1 ? rawLine : rawLine.slice(0, slash);
          const matches = [...head.matchAll(/[^\s,]+/g)];
          const tokenIdx = op.op === 'set_value' ? 1 : 2;
          const m = matches[tokenIdx];
          if (!m || m.index === undefined) throw new ApiClientError(422, 'draft.text_only', { kind });
          lines[idx] = rawLine.slice(0, m.index) + op.value + rawLine.slice(m.index + m[0].length);
        } else if (op.op === 'add_parameter') {
          const line2 = lines[1] ?? '';
          lines[1] = line2.replace(/^(\s*)(\+?\d+)/, (_full, sp: string, n: string) => `${sp}${Number(n) + 1}`);
          const suffix = op.comment ? ` / ${op.comment}` : '';
          const newLine = `${op.code.padStart(7, ' ')}   ${op.value.padStart(11, ' ')}   ${op.constraint}${suffix}`;
          let insertIdx = lines.length;
          while (insertIdx > 0 && lines[insertIdx - 1].trim() === '') insertIdx -= 1;
          lines.splice(insertIdx, 0, newLine);
        }
      }
      text = lines.join(eol);
    }

    this.draftTexts.get(seed.path)![kind] = text;
    this.draftEdited.get(seed.path)![kind] = true;
    this.draftRevs.get(seed.path)![kind] += 1;
    return this.buildDraft(seed.path, kind);
  }

  async discardDraft<K extends DraftKind>(
    kind: K,
    etag: string,
    workspaceId?: string,
  ): Promise<DraftWithEtag<Extract<DraftData, { kind: K }>>> {
    this.assertWorkspace(workspaceId);
    const seed = this.getSeed();
    if (!etag) {
      throw new ApiClientError(428, 'draft.precondition_required', { kind });
    }
    const currentEtag = this.draftEtag(seed.path, kind);
    if (etag !== currentEtag) {
      throw new ApiClientError(412, 'draft.changed', { kind });
    }
    const baseText = kind === 'par' ? seed.parBase : kind === 'int' ? seed.intBase : seed.linBase;
    this.draftTexts.get(seed.path)![kind] = baseText;
    this.draftEdited.get(seed.path)![kind] = false;
    this.draftRevs.get(seed.path)![kind] += 1;
    return this.buildDraft(seed.path, kind);
  }

  async runPreflight(workspaceId?: string): Promise<PreflightData> {
    this.assertWorkspace(workspaceId);
    const seed = this.getSeed();
    const cfg = this.configs.get(seed.path)!;
    const texts = this.draftTexts.get(seed.path)!;
    const edited = this.draftEdited.get(seed.path)!;
    const mode = cfg.mode_id;

    const linParsed = parseLinFile(texts.lin);
    const parParsed = parsePar(texts.par);
    const intParsed = parseIntFile(texts.int);

    const keyCounts = new Map<string, number[]>();
    linParsed.preview.forEach((row) => {
      const norm = row.raw.trim().replace(/\s+/g, ' ');
      const list = keyCounts.get(norm) ?? [];
      list.push(row.line_no);
      keyCounts.set(norm, list);
    });
    const duplicates = [...keyCounts.entries()]
      .filter(([, lineNos]) => lineNos.length > 1)
      .map(([key, line_nos]) => ({ key, count: line_nos.length, line_nos }));
    const dupExtra = duplicates.reduce((acc, item) => acc + (item.count - 1), 0);

    const baseline = seed.runs.find((r) => r.fit_ok) ?? null;
    const diagnostics: PreflightData['diagnostics'] = [];
    if (mode !== 'predict_only' && dupExtra > 0) {
      diagnostics.push({
        severity: 'warning',
        code: 'lin.duplicate_records',
        params: { extra_count: dupExtra },
      });
    }
    const capacityInfo =
      parParsed.control && parParsed.control.nline > 0 && parParsed.control.nline < linParsed.line_count
        ? { old: parParsed.control.nline, new: linParsed.line_count, required: linParsed.line_count }
        : null;
    if (mode !== 'predict_only' && capacityInfo) {
      diagnostics.push({
        severity: 'warning',
        code: 'par.nline_will_expand',
        params: { ...capacityInfo },
      });
    }
    if (mode !== 'fit_only' && !intParsed.structured_editable) {
      diagnostics.push({
        severity: 'info',
        code: 'int.unstructured_format',
        params: {},
      });
    }

    return {
      can_run: true,
      requires_duplicate_confirmation: mode !== 'predict_only' && dupExtra > 0,
      missing_inputs: [],
      missing_programs: [],
      lin:
        mode !== 'predict_only'
          ? {
              line_count: linParsed.line_count,
              baseline_run_id: baseline?.run_id ?? null,
              previous_line_count: baseline ? Math.max(1, linParsed.line_count - 2) : null,
              duplicate_count: dupExtra,
              duplicates,
              blend_group_count: 1,
              added: baseline
                ? [{ key: '6 1 6 0 5 1 5 0 10919.34220 0.00500 1.00000', count: 2 }]
                : null,
              removed: baseline ? [] : null,
            }
          : null,
      par:
        mode !== 'predict_only'
          ? {
              npar: parParsed.control?.npar ?? parParsed.parameters.length,
              parameter_count: parParsed.parameters.length,
              capacity_info: capacityInfo,
            }
          : null,
      int: mode !== 'fit_only' ? intParsed.parsed : null,
      drafts: {
        par: { is_edited: edited.par, revision: this.draftRevision(seed.path, 'par') },
        int: { is_edited: edited.int, revision: this.draftRevision(seed.path, 'int') },
        lin: { is_edited: edited.lin, revision: this.draftRevision(seed.path, 'lin') },
      },
      diagnostics,
    };
  }

  async listRuns(workspaceId?: string): Promise<RunsListData> {
    this.assertWorkspace(workspaceId);
    const seed = this.getSeed();
    return {
      items: seed.runs.map((r) => ({
        ...r,
        is_current_published: r.run_id === seed.currentPublishedRunId,
      })),
      publish_state: seed.publishState,
      current_published_run_id: seed.currentPublishedRunId,
      current_cat_exists: seed.currentPublishedRunId !== null || seed.publishState === 'unmatched',
    };
  }

  async getRunDetail(runId: string, workspaceId?: string): Promise<RunDetailData> {
    this.assertWorkspace(workspaceId);
    const seed = this.getSeed();
    const summary = seed.runs.find((r) => r.run_id === runId);
    if (!summary) {
      throw new ApiClientError(404, 'runs.not_found', { run_id: runId });
    }
    const parParsed = parsePar(this.draftTexts.get(seed.path)!.par);
    const residuals = buildResidualsForRun(summary);
    const cfg = this.configs.get(seed.path)!;
    return {
      summary: {
        ...summary,
        is_current_published: summary.run_id === seed.currentPublishedRunId,
      },
      residuals,
      parameters_raw: parParsed.parameters
        .map(
          (p, idx) =>
            `${String(idx + 1).padStart(3, ' ')}  ${p.code.padStart(8, ' ')}  ${p.value_raw.padStart(14, ' ')}  (0.000018)  1.4E-06  / ${p.comment}`,
        )
        .join('\n'),
      parameters: parParsed.parameters,
      alerts:
        summary.status_id === 'failed'
          ? [{ severity: 'error', code: 'fit.raw_alert', params: { raw: 'SINGULAR MATRIX AT PARAMETER 10 (-Delta_K)' } }]
          : summary.seq === 9
            ? [{ severity: 'warning', code: 'fit.raw_alert', params: { raw: 'WARNING: 2 transitions exceed 3.0 sigma threshold' } }]
            : [],
      sources: { ...cfg.paths },
      capacity_info: summary.seq === 4 ? { old: 60, new: 76, required: 76 } : null,
      artifacts: {
        fit: summary.fit_ok || summary.status_id === 'failed',
        cat: summary.cat_lines !== null,
      },
    };
  }

  async exportRunText(runId: string, lang: Lang, workspaceId?: string): Promise<string> {
    const detail = await this.getRunDetail(runId, workspaceId);
    const s = detail.summary;
    const title = lang === 'zh'
      ? `■ ${s.folder_name}\n运行方式：${s.mode_id}   状态：${s.status_id}   时间：${s.time}`
      : `■ ${s.folder_name}\nMode: ${s.mode_id}   Status: ${s.status_id}   Time: ${s.time}`;
    const overview = s.fit_ok
      ? lang === 'zh'
        ? `输入谱线：${s.lines ?? '—'} 条   微波 RMS：${s.rms_mhz ?? '—'} MHz（${s.rms_khz ?? '—'} kHz）   归一化 RMS：${s.norm_rms ?? '—'}`
        : `Input lines: ${s.lines ?? '—'}   Microwave RMS: ${s.rms_mhz ?? '—'} MHz (${s.rms_khz ?? '—'} kHz)   Normalized RMS: ${s.norm_rms ?? '—'}`
      : '';
    const rows = detail.residuals
      .slice(0, 20)
      .map(
        (r) =>
          `${String(r.record_no).padStart(4, ' ')}  ${r.qn.padEnd(24, ' ')}  ${r.observed.toFixed(5).padStart(12, ' ')}  ${r.calculated.toFixed(5).padStart(12, ' ')}  ${(r.difference * 1000).toFixed(2).padStart(9, ' ')}  ${(r.uncertainty * 1000).toFixed(2).padStart(8, ' ')}  ${(r.difference / r.uncertainty).toFixed(2).padStart(8, ' ')}`,
      )
      .join('\n');
    return [title, overview, '', rows, '', detail.parameters_raw].filter(Boolean).join('\n');
  }

  private emit(evt: PickettEvent): void {
    this.listeners.forEach((h) => h.onEvent(evt));
  }

  async startJob(req: RunJobRequest = {}, workspaceId?: string): Promise<JobData> {
    this.assertWorkspace(workspaceId);
    const seed = this.getSeed();
    const busyJobId = this.activeJobsByProject.get(seed.projectId);
    if (busyJobId) {
      throw new ApiClientError(409, 'job.busy', { job_id: busyJobId });
    }
    const pf = await this.runPreflight();
    if (!pf.can_run) {
      throw new ApiClientError(422, 'job.preflight_failed', { preflight: pf });
    }
    const linText = this.draftTexts.get(seed.path)!.lin;
    const isConfirmed = 'allow_duplicates' in req && req.allow_duplicates === true;
    if (pf.requires_duplicate_confirmation && pf.lin) {
      if (!isConfirmed) {
        const confirmationId = `c_mock_${++this.confirmSeq}`;
        this.pendingConfirmations.set(confirmationId, { path: seed.path, linText });
        throw new ApiClientError(409, 'job.duplicates_confirmation_required', {
          confirmation_id: confirmationId,
          duplicate_count: pf.lin.duplicate_count,
          duplicates: pf.lin.duplicates,
        });
      }
      const saved = this.pendingConfirmations.get(req.confirmation_id);
      if (!saved || saved.path !== seed.path || saved.linText !== linText) {
        const confirmationId = `c_mock_${++this.confirmSeq}`;
        this.pendingConfirmations.set(confirmationId, { path: seed.path, linText });
        throw new ApiClientError(409, 'job.duplicates_confirmation_required', {
          confirmation_id: confirmationId,
          duplicate_count: pf.lin.duplicate_count,
          duplicates: pf.lin.duplicates,
        });
      }
      this.pendingConfirmations.delete(req.confirmation_id);
    } else if (isConfirmed) {
      throw new ApiClientError(409, 'job.confirmation_stale', {});
    }

    const cfg = this.configs.get(seed.path)!;
    const nextSeq = Math.max(0, ...seed.runs.map((r) => r.seq)) + 1;
    const runId = `r_${seed.projectId}_${String(nextSeq).padStart(3, '0')}`;
    const jobId = `j_mock_${++this.jobSeq}`;
    const job: JobData = {
      job_id: jobId,
      project_id: seed.projectId,
      run_id: runId,
      parent_run_id: this.parentRunIds.get(seed.path) ?? null,
      state: 'queued',
      stage: null,
      error_info: null,
    };
    this.jobs.set(jobId, { ...job });
    this.activeJobsByProject.set(seed.projectId, jobId);

    const stages: JobStage[] =
      cfg.mode_id === 'fit_only'
        ? ['preparing', 'spfit']
        : cfg.mode_id === 'predict_only'
          ? ['preparing', 'spcat', 'publishing']
          : ['preparing', 'spfit', 'spcat', 'publishing'];

    const timers: ReturnType<typeof setTimeout>[] = [];
    stages.forEach((stage, idx) => {
      timers.push(
        setTimeout(() => {
          const cur = this.jobs.get(jobId);
          if (!cur || cur.state === 'cancelling' || cur.state === 'cancelled') return;
          const updated: JobData = { ...cur, state: 'running', stage };
          this.jobs.set(jobId, updated);
          this.eventSeq += 1;
          this.emit({
            schema_version: 1,
            seq: this.eventSeq,
            project_id: seed.projectId,
            type: 'job.stage',
            data: updated,
          });
        }, 280 * (idx + 1)),
      );
    });

    timers.push(
      setTimeout(() => {
        const cur = this.jobs.get(jobId);
        if (!cur || cur.state === 'cancelled') return;
        const wasCancelling = cur.state === 'cancelling';
        const outcome: 'done' | 'cancelled' = wasCancelling ? 'cancelled' : 'done';
        const prevGood = seed.runs.find((r) => r.fit_ok && r.rms_khz !== null);
        const nextRmsKhz = prevGood?.rms_khz ? Number(Math.max(1.8, prevGood.rms_khz * 0.94).toFixed(3)) : 4.1;
        const note = cfg.note.trim() || cfg.mode_id;
        const newRun: RunSummary = {
          run_id: runId,
          seq: nextSeq,
          folder_name: `${String(nextSeq).padStart(3, '0')}_${note}`,
          note,
          mode_id: cfg.mode_id,
          status_id: outcome,
          time: new Date().toISOString().slice(0, 19),
          lines: cfg.mode_id === 'predict_only' ? null : (pf.lin?.line_count ?? 12),
          rms_mhz: outcome === 'done' && cfg.mode_id !== 'predict_only' ? Number((nextRmsKhz / 1000).toFixed(6)) : null,
          rms_khz: outcome === 'done' && cfg.mode_id !== 'predict_only' ? nextRmsKhz : null,
          norm_rms: outcome === 'done' && cfg.mode_id !== 'predict_only' ? 0.82 : null,
          cat_lines: outcome === 'done' && cfg.mode_id !== 'fit_only' ? 1680 : null,
          published: outcome === 'done' && cfg.mode_id !== 'fit_only' && cfg.publish,
          is_current_published: outcome === 'done' && cfg.mode_id !== 'fit_only' && cfg.publish,
          fit_ok: outcome === 'done' && cfg.mode_id !== 'predict_only',
          parent_run_id: cur.parent_run_id,
          pinned: false,
          tags: [],
          error_info: wasCancelling ? { code: 'job.cancelled', params: {} } : null,
        };
        seed.runs = [newRun, ...seed.runs];
        if (newRun.published) {
          seed.currentPublishedRunId = newRun.run_id;
          seed.publishState = 'matched';
        }
        this.activeJobsByProject.delete(seed.projectId);
        this.jobTimers.delete(jobId);
        const finalJob: JobData = {
          ...cur,
          state: outcome,
          error_info: wasCancelling ? { code: 'job.cancelled', params: {} } : null,
        };
        this.jobs.set(jobId, finalJob);
        this.eventSeq += 1;
        this.emit({
          schema_version: 1,
          seq: this.eventSeq,
          project_id: seed.projectId,
          type: 'job.finished',
          data: { ...finalJob, outcome },
        });
      }, 280 * (stages.length + 1) + 220),
    );
    this.jobTimers.set(jobId, timers);
    return { ...job };
  }

  async getJob(jobId: string, workspaceId?: string): Promise<JobData> {
    this.assertWorkspace(workspaceId);
    const job = this.jobs.get(jobId);
    if (!job) throw new ApiClientError(404, 'job.not_found', { job_id: jobId });
    return { ...job };
  }

  async cancelJob(jobId: string, workspaceId?: string): Promise<JobData> {
    this.assertWorkspace(workspaceId);
    const job = this.jobs.get(jobId);
    if (!job) throw new ApiClientError(404, 'job.not_found', { job_id: jobId });
    if (job.state === 'cancelled') return { ...job };
    if (job.state === 'done' || job.state === 'failed') {
      throw new ApiClientError(409, 'job.too_late_to_cancel', { job_id: jobId });
    }
    const timers = this.jobTimers.get(jobId) ?? [];
    timers.forEach(clearTimeout);
    this.jobTimers.delete(jobId);
    const cancelling: JobData = { ...job, state: 'cancelling' };
    this.jobs.set(jobId, cancelling);
    const seed = [...this.seeds.values()].find((s) => s.projectId === job.project_id) ?? this.getSeed();
    setTimeout(() => {
      const nextSeq = Math.max(0, ...seed.runs.map((r) => r.seq)) + 1;
      const cfg = this.configs.get(seed.path)!;
      const cancelledRun: RunSummary = {
        run_id: job.run_id,
        seq: nextSeq,
        folder_name: `${String(nextSeq).padStart(3, '0')}_${cfg.note.trim() || 'cancelled'}`,
        note: cfg.note.trim() || 'cancelled',
        mode_id: cfg.mode_id,
        status_id: 'cancelled',
        time: new Date().toISOString().slice(0, 19),
        lines: null,
        rms_mhz: null,
        rms_khz: null,
        norm_rms: null,
        cat_lines: null,
        published: false,
        is_current_published: false,
        fit_ok: false,
        parent_run_id: job.parent_run_id,
        pinned: false,
        tags: [],
        error_info: { code: 'job.cancelled', params: {} },
      };
      seed.runs = [cancelledRun, ...seed.runs];
      this.activeJobsByProject.delete(seed.projectId);
      const finalJob: JobData = {
        ...cancelling,
        state: 'cancelled',
        error_info: { code: 'job.cancelled', params: {} },
      };
      this.jobs.set(jobId, finalJob);
      this.eventSeq += 1;
      this.emit({
        schema_version: 1,
        seq: this.eventSeq,
        project_id: seed.projectId,
        type: 'job.finished',
        data: { ...finalJob, outcome: 'cancelled' },
      });
    }, 220);
    return { ...cancelling };
  }

  async compareRuns(runA: string, runB: string, lang: Lang, workspaceId?: string): Promise<CompareData> {
    this.assertWorkspace(workspaceId);
    const seed = this.getSeed();
    const a = seed.runs.find((r) => r.run_id === runA);
    const b = seed.runs.find((r) => r.run_id === runB);
    if (!a || !b) throw new ApiClientError(404, 'runs.not_found', {});
    const deltaKhz = a.rms_khz !== null && b.rms_khz !== null ? Number((b.rms_khz - a.rms_khz).toFixed(3)) : null;
    const deltaMhz = a.rms_mhz !== null && b.rms_mhz !== null ? Number((b.rms_mhz - a.rms_mhz).toFixed(6)) : null;
    const deltaLines = a.lines !== null && b.lines !== null ? b.lines - a.lines : null;
    const parParsed = parsePar(this.draftTexts.get(seed.path)!.par);
    const params = parParsed.parameters.slice(0, 8).map((p, idx) => {
      const shift = idx % 2 === 0 ? 0.00012 * (b.seq - a.seq) : 0;
      const beforeVal = p.value !== null ? Number((p.value - shift).toFixed(6)) : null;
      return {
        code: p.code,
        occurrence: 1,
        before: {
          ...p,
          value: beforeVal,
          value_raw: beforeVal !== null ? beforeVal.toFixed(6) : p.value_raw,
        },
        after: p,
        delta_value: p.value !== null && beforeVal !== null ? Number((p.value - beforeVal).toFixed(6)) : null,
      };
    });
    const linDiff = [
      `--- ${a.folder_name}/model.lin`,
      `+++ ${b.folder_name}/model.lin`,
      `@@ -10,1 +10,3 @@`,
      `   6  0  6  0  5  0  5  0           11334.61890  0.00500  1.00000`,
      `+  6  1  6  0  5  1  5  0           10919.34220  0.00500  1.00000`,
      `+  7  0  7  0  6  0  6  0           13148.92010  0.00500  1.00000`,
    ].join('\n');
    const heading = lang === 'zh' ? '指标变化 (B − A)' : 'Metric differences (B − A)';
    const exportText = [
      `${a.folder_name} → ${b.folder_name}`,
      heading,
      `rms_khz: ${deltaKhz ?? '—'}`,
      `lines: ${deltaLines ?? '—'}`,
      '',
      'LIN  changed',
      linDiff,
    ].join('\n');
    return {
      run_a: runA,
      run_b: runB,
      delta: { rms_mhz: deltaMhz, rms_khz: deltaKhz, lines: deltaLines },
      inputs: {
        lin: { status: 'changed', unified_diff: linDiff, byte_only: false },
        par: { status: 'same', unified_diff: '', byte_only: false },
        int: { status: 'same', unified_diff: '', byte_only: false },
        var: { status: 'absent', unified_diff: '', byte_only: false },
      },
      parameter_source: a.fit_ok && b.fit_ok ? 'fit' : 'input',
      parameters: params,
      export_text: exportText,
    };
  }

  async reuseRun(runId: string, req: ReuseRequest, workspaceId?: string): Promise<WorkspaceData> {
    this.assertWorkspace(workspaceId);
    const seed = this.getSeed();
    const target = seed.runs.find((r) => r.run_id === runId);
    if (!target) throw new ApiClientError(404, 'runs.not_found', { run_id: runId });
    if (req.kind === 'fitted_par' && !target.fit_ok) {
      throw new ApiClientError(422, 'reuse.unavailable', { run_id: runId });
    }
    const cfg = this.configs.get(seed.path)!;
    if (req.kind === 'fitted_par') {
      cfg.paths.par = `${seed.path}\\运行记录\\${target.folder_name}\\拟合\\model.par`;
      cfg.paths.var = `${seed.path}\\运行记录\\${target.folder_name}\\拟合\\model.var`;
      this.draftEdited.get(seed.path)!.par = false;
    } else {
      cfg.mode_id = target.mode_id;
      cfg.paths.par = `${seed.path}\\运行记录\\${target.folder_name}\\输入\\model.par`;
      if (req.include_lin) {
        cfg.paths.lin = `${seed.path}\\运行记录\\${target.folder_name}\\输入\\model.lin`;
      }
    }
    this.parentRunIds.set(seed.path, runId);
    return this.buildWorkspace(seed.path);
  }

  async publishRun(runId: string, workspaceId?: string): Promise<PublishResultData> {
    this.assertWorkspace(workspaceId);
    const seed = this.getSeed();
    if (this.activeJobsByProject.has(seed.projectId)) {
      throw new ApiClientError(409, 'job.busy', { job_id: this.activeJobsByProject.get(seed.projectId) });
    }
    const target = seed.runs.find((r) => r.run_id === runId);
    if (!target || target.cat_lines === null) {
      throw new ApiClientError(422, 'publish.unavailable', { run_id: runId });
    }
    seed.runs = seed.runs.map((r) => ({
      ...r,
      published: r.run_id === runId ? true : r.published,
      is_current_published: r.run_id === runId,
    }));
    seed.currentPublishedRunId = runId;
    seed.publishState = 'matched';
    return {
      run_id: runId,
      publish_state: 'matched',
      current_published_run_id: runId,
      current_cat_exists: true,
    };
  }

  async patchRunMeta(runId: string, patch: RunMetaPatch, workspaceId?: string): Promise<RunSummary> {
    this.assertWorkspace(workspaceId);
    const seed = this.getSeed();
    const idx = seed.runs.findIndex((r) => r.run_id === runId);
    if (idx === -1) throw new ApiClientError(404, 'runs.not_found', { run_id: runId });
    const prev = seed.runs[idx];
    const nextTags = patch.tags
      ? [...new Set(patch.tags.map((t) => t.trim()).filter(Boolean))]
      : prev.tags ?? [];
    const updated: RunSummary = {
      ...prev,
      note: patch.note !== undefined ? patch.note : prev.note,
      pinned: patch.pinned !== undefined ? patch.pinned : prev.pinned,
      tags: nextTags,
    };
    seed.runs[idx] = updated;
    return { ...updated };
  }

  subscribeEvents(handlers: SseSubscriptionHandlers): () => void {
    this.listeners.add(handlers);
    handlers.onStatusChange?.('open');
    return () => {
      this.listeners.delete(handlers);
      handlers.onStatusChange?.('closed');
    };
  }

  simulateExternalDraftChange(kind: DraftKind): void {
    const seed = this.getSeed();
    this.draftRevs.get(seed.path)![kind] += 1;
    const stamp = `# external edit rev ${this.draftRevs.get(seed.path)![kind]}`;
    this.draftTexts.get(seed.path)![kind] = this.draftTexts.get(seed.path)![kind].trimEnd() + `\r\n/ ${stamp}\r\n`;
    this.draftEdited.get(seed.path)![kind] = true;
  }

  simulateExternalFileEvent(kind: 'lin' | 'current_cat'): void {
    const seed = this.getSeed();
    if (kind === 'current_cat') {
      seed.publishState = seed.publishState === 'matched' ? 'unmatched' : 'matched';
      seed.currentPublishedRunId = seed.publishState === 'matched' ? seed.runs[0]?.run_id ?? null : null;
    }
    this.eventSeq += 1;
    const evt: PickettEvent = {
      schema_version: 1,
      seq: this.eventSeq,
      project_id: seed.projectId,
      type: 'file.changed',
      data: {
        workspace_id: this.activeWorkspaceId ?? 'w_mock_1',
        kind,
        change: kind === 'current_cat' ? 'replaced' : 'modified',
      },
    };
    this.listeners.forEach((h) => h.onEvent(evt));
  }

  async chooseProject(): Promise<string | null> {
    const paths = [...this.seeds.keys()];
    const next = paths.find((p) => p !== this.activePath) ?? paths[0];
    return next ?? null;
  }

  async chooseInput(_kind: InputKind): Promise<string | null> {
    return null;
  }

  async saveText(suggestedName: string, text: string): Promise<boolean> {
    const blob = new Blob([text], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = suggestedName;
    a.click();
    URL.revokeObjectURL(url);
    return true;
  }

  async openArtifact(_action: ArtifactAction, _runId: string | null): Promise<boolean> {
    return false;
  }
}
