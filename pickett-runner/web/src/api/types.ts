export type Lang = 'zh' | 'en';
export type ThemeMode = 'system' | 'light' | 'dark';
export type ModeId = 'fit_predict' | 'fit_only' | 'predict_only';
export type InputKind = 'lin' | 'par' | 'int' | 'var';
export type DraftKind = 'par' | 'int' | 'lin';
export type RunStatusId = 'running' | 'done' | 'failed' | 'cancelled' | 'unknown';
export type PublishState = 'matched' | 'unmatched' | 'none';
export type DiagnosticSeverity = 'info' | 'warning' | 'error';
export type JobState = 'queued' | 'running' | 'cancelling' | 'done' | 'failed' | 'cancelled';
export type JobStage = 'preparing' | 'spfit' | 'spcat' | 'publishing' | null;
export type ArtifactAction =
  | 'open_fit'
  | 'reveal_run_cat'
  | 'open_run_dir'
  | 'reveal_current_cat'
  | 'open_project_dir';

export type CapabilityKey =
  | 'app.prefs'
  | 'app.updates'
  | 'project.open'
  | 'project.config'
  | 'draft.read'
  | 'draft.write_text'
  | 'draft.write_ops'
  | 'draft.discard'
  | 'project.preflight'
  | 'runs.list'
  | 'runs.detail'
  | 'runs.export_text'
  | 'runs.compare'
  | 'runs.reuse'
  | 'runs.publish'
  | 'runs.meta'
  | 'jobs.run'
  | 'jobs.cancel'
  | 'events.stream'
  | 'native.choose_project'
  | 'native.choose_input'
  | 'native.save_text'
  | 'native.open_artifact';

export interface ApiErrorDetail {
  code: string;
  params: Record<string, unknown>;
}

export interface ApiSuccessEnvelope<T> {
  schema_version: number;
  data: T;
}

export interface ApiErrorEnvelope {
  schema_version: number;
  error: ApiErrorDetail;
}

export type ApiEnvelope<T> = ApiSuccessEnvelope<T> | ApiErrorEnvelope;

export class ApiClientError extends Error {
  readonly status: number;
  readonly code: string;
  readonly params: Record<string, unknown>;

  constructor(status: number, code: string, params: Record<string, unknown> = {}, message?: string) {
    super(message ?? code);
    this.name = 'ApiClientError';
    this.status = status;
    this.code = code;
    this.params = params;
  }
}

export interface SessionInfo {
  api_base: string;
  token: string;
}

export interface BuildInfo {
  source_sha256?: string;
  git_base?: string;
  review?: boolean;
}

export interface ExecutableStatus {
  available: boolean;
  path: string | null;
}

export interface BootstrapData {
  version: string;
  build_info: BuildInfo;
  lang: Lang;
  theme: ThemeMode;
  geometry: string | null;
  recent_projects: string[];
  last_project: string | null;
  executables: {
    spfit: ExecutableStatus;
    spcat: ExecutableStatus;
  };
  capabilities: string[];
}

export interface PrefsData {
  lang: Lang;
  theme: ThemeMode;
  geometry: string | null;
  recent_projects: string[];
}

export type PrefsPatch = Partial<PrefsData>;

export interface UpdatesData {
  state: 'checking' | 'available' | 'up_to_date' | 'no_release' | 'unknown' | 'offline' | 'error';
  has_update: boolean | null;
  repo: {
    url: string;
    description: string;
    stars: number;
    updated_at: string;
  } | null;
  release: {
    tag: string;
    name: string;
    url: string;
    date: string;
    notes: string;
  } | null;
  latest_commit: {
    sha: string;
    subject: string;
    date: string;
    url: string;
  } | null;
  error_info: ApiErrorDetail | null;
}

export interface UpdatesResponse {
  status: number;
  retryAfterSec: number | null;
  data: UpdatesData;
}

export interface ProjectPaths {
  lin: string | null;
  par: string | null;
  int: string | null;
  var: string | null;
}

export interface ProjectConfig {
  paths: ProjectPaths;
  mode_id: ModeId;
  check_qn: boolean;
  nq: number;
  publish: boolean;
  note: string;
}

export interface DraftStatusSummary {
  is_edited: boolean;
  revision: string | null;
}

export interface WorkspaceDraftsMap {
  par: DraftStatusSummary;
  int: DraftStatusSummary;
  lin: DraftStatusSummary;
}

export interface WorkspaceData {
  project_id: string;
  workspace_id: string;
  path: string;
  config: ProjectConfig;
  drafts: WorkspaceDraftsMap;
  parent_run_id: string | null;
  active_job_id: string | null;
}

export interface ParControlInfo {
  line_no: number;
  npar: number;
  nline: number;
}

export interface ParParameter {
  line_no: number;
  code: string;
  value: number | null;
  value_raw: string;
  constraint: number | null;
  constraint_raw: string;
  state: 'fixed' | 'free' | 'linked' | 'unknown';
  comment: string;
}

export interface DraftParData {
  kind: 'par';
  text: string;
  encoding: string;
  is_edited: boolean;
  structured_editable: boolean;
  parsed: {
    control: ParControlInfo | null;
    parameters: ParParameter[];
  };
}

export interface DraftIntData {
  kind: 'int';
  text: string;
  encoding: string;
  is_edited: boolean;
  structured_editable: boolean;
  parsed: {
    fqlim: number | null;
    fend: number | null;
    temp: number | null;
  };
}

export interface LinPreviewRow {
  line_no: number;
  raw: string;
  qn: (string | null)[];
  frequency: number | null;
  uncertainty: number | null;
}

export interface DraftLinData {
  kind: 'lin';
  text: string;
  encoding: string;
  is_edited: boolean;
  structured_editable: boolean;
  parsed: {
    line_count: number;
    preview: LinPreviewRow[];
  };
}

export type DraftData = DraftParData | DraftIntData | DraftLinData;

export interface DraftWithEtag<T extends DraftData = DraftData> {
  draft: T;
  etag: string;
}

export type ParDraftOp =
  | { op: 'set_value'; line_no: number; value: string }
  | { op: 'set_constraint'; line_no: number; value: string }
  | { op: 'add_parameter'; code: string; value: string; constraint: string; comment?: string };

export type IntDraftOp = {
  op: 'set_int_field';
  field: 'fqlim' | 'fend' | 'temp';
  value: string;
};

export type DraftOp = ParDraftOp | IntDraftOp;

export interface CapacityInfo {
  old: number;
  new: number;
  required: number;
}

export interface DiagnosticItem {
  severity: DiagnosticSeverity;
  code: string;
  params: Record<string, unknown>;
}

export interface PreflightDuplicateItem {
  key: string;
  count: number;
  line_nos: number[];
}

export interface PreflightDiffItem {
  key: string;
  count: number;
}

export interface PreflightLinData {
  line_count: number;
  baseline_run_id: string | null;
  previous_line_count: number | null;
  duplicate_count: number;
  duplicates: PreflightDuplicateItem[];
  blend_group_count: number;
  added: PreflightDiffItem[] | null;
  removed: PreflightDiffItem[] | null;
}

export interface PreflightParData {
  npar: number | null;
  parameter_count: number;
  capacity_info: CapacityInfo | null;
}

export interface PreflightIntData {
  fqlim: number | null;
  fend: number | null;
  temp: number | null;
}

export interface PreflightData {
  can_run: boolean;
  requires_duplicate_confirmation: boolean;
  missing_inputs: InputKind[];
  missing_programs: ('spfit' | 'spcat')[];
  lin: PreflightLinData | null;
  par: PreflightParData | null;
  int: PreflightIntData | null;
  drafts: WorkspaceDraftsMap;
  diagnostics: DiagnosticItem[];
}

export interface RunSummary {
  run_id: string;
  seq: number;
  folder_name: string;
  note: string;
  mode_id: ModeId;
  status_id: RunStatusId;
  time: string;
  lines: number | null;
  rms_mhz: number | null;
  rms_khz: number | null;
  norm_rms: number | null;
  cat_lines: number | null;
  published: boolean;
  is_current_published: boolean;
  fit_ok: boolean;
  parent_run_id: string | null;
  pinned: boolean;
  tags?: string[];
  error_info: ApiErrorDetail | null;
}

export interface RunsListData {
  items: RunSummary[];
  publish_state: PublishState;
  current_published_run_id: string | null;
  current_cat_exists: boolean;
}

export interface ResidualRow {
  record_no: number;
  qn: string;
  observed: number;
  calculated: number;
  difference: number;
  uncertainty: number;
  unit: string | null;
  raw: [string, string, string, string, string, string];
}

export interface RunDetailData {
  summary: RunSummary;
  residuals: ResidualRow[];
  parameters_raw: string;
  parameters: ParParameter[];
  alerts: DiagnosticItem[];
  sources: ProjectPaths;
  capacity_info: CapacityInfo | null;
  artifacts: {
    fit: boolean;
    cat: boolean;
  };
}

export interface JobData {
  job_id: string;
  project_id: string;
  run_id: string;
  parent_run_id: string | null;
  state: JobState;
  stage: JobStage;
  error_info: ApiErrorDetail | null;
}

export interface JobFinishedEventPayload extends JobData {
  outcome: 'done' | 'failed' | 'cancelled';
}

export type RunJobRequest =
  | Record<string, never>
  | {
      allow_duplicates: true;
      confirmation_id: string;
    };

export interface DuplicateConfirmationPrompt {
  workspace_id: string;
  confirmation_id: string;
  duplicate_count: number;
  duplicates: PreflightDuplicateItem[];
}

export interface CompareInputDiff {
  status: 'same' | 'changed' | 'added' | 'removed' | 'absent';
  unified_diff: string;
  byte_only: boolean;
}

export interface CompareParamRow {
  code: string;
  occurrence: number;
  before: ParParameter | null;
  after: ParParameter | null;
  delta_value: number | null;
}

export interface CompareData {
  run_a: string;
  run_b: string;
  delta: {
    rms_mhz: number | null;
    rms_khz: number | null;
    lines: number | null;
  };
  inputs: Record<InputKind, CompareInputDiff>;
  parameter_source: 'fit' | 'input' | null;
  parameters: CompareParamRow[];
  export_text: string;
}

export type ReuseRequest =
  | { kind: 'fitted_par' }
  | { kind: 'inputs'; include_lin?: boolean };

export interface PublishResultData {
  run_id: string;
  publish_state: PublishState;
  current_published_run_id: string | null;
  current_cat_exists: boolean;
}

export interface RunMetaPatch {
  note?: string;
  pinned?: boolean;
  tags?: string[];
}

export interface FileChangedEventPayload {
  workspace_id: string;
  kind: 'lin' | 'current_cat';
  change: 'created' | 'modified' | 'replaced' | 'deleted';
}

export interface UpdateAvailableEventPayload {
  release_tag: string;
  release_url: string;
}

export type PickettEvent =
  | {
      schema_version: number;
      seq: number;
      project_id: string;
      type: 'file.changed';
      data: FileChangedEventPayload;
    }
  | {
      schema_version: number;
      seq: number;
      project_id: null;
      type: 'update.available';
      data: UpdateAvailableEventPayload;
    }
  | {
      schema_version: number;
      seq: number;
      project_id: string;
      type: 'job.stage';
      data: JobData;
    }
  | {
      schema_version: number;
      seq: number;
      project_id: string;
      type: 'job.finished';
      data: JobFinishedEventPayload;
    }
  | {
      schema_version: number;
      seq: number;
      project_id: string | null;
      type: string;
      data: Record<string, unknown>;
    };

export interface PyWebViewApi {
  get_session: () => Promise<ApiEnvelope<SessionInfo>>;
  choose_project?: () => Promise<ApiEnvelope<{ path: string } | null>>;
  choose_input?: (args: { workspace_id: string; kind: InputKind }) => Promise<ApiEnvelope<{ path: string } | null>>;
  save_text?: (args: { suggested_name: string; text: string }) => Promise<ApiEnvelope<{ saved: boolean } | null>>;
  open_artifact?: (args: {
    workspace_id: string;
    action: ArtifactAction;
    run_id: string | null;
  }) => Promise<ApiEnvelope<{ opened: boolean }>>;
}

declare global {
  interface Window {
    pywebview?: {
      api?: PyWebViewApi;
    };
  }
}

export interface SseSubscriptionHandlers {
  onEvent: (event: PickettEvent) => void;
  onStatusChange?: (status: 'connecting' | 'open' | 'reconnecting' | 'closed') => void;
  onCursorExpired?: (oldestSeq: number | null) => Promise<void> | void;
}

export interface PickettBackend {
  readonly isMock: boolean;
  getBootstrap(): Promise<BootstrapData>;
  patchPrefs(patch: PrefsPatch): Promise<PrefsData>;
  getUpdates(): Promise<UpdatesResponse>;
  openProject(path: string): Promise<WorkspaceData>;
  getCurrentWorkspaceId(): string | null;
  saveConfig(config: ProjectConfig, workspaceId?: string): Promise<WorkspaceData>;
  getDraft<K extends DraftKind>(
    kind: K,
    workspaceId?: string,
  ): Promise<DraftWithEtag<Extract<DraftData, { kind: K }>>>;
  putDraftText<K extends DraftKind>(
    kind: K,
    text: string,
    etag: string,
    workspaceId?: string,
  ): Promise<DraftWithEtag<Extract<DraftData, { kind: K }>>>;
  putDraftOps<K extends 'par' | 'int'>(
    kind: K,
    ops: DraftOp[],
    etag: string,
    workspaceId?: string,
  ): Promise<DraftWithEtag<Extract<DraftData, { kind: K }>>>;
  discardDraft<K extends DraftKind>(
    kind: K,
    etag: string,
    workspaceId?: string,
  ): Promise<DraftWithEtag<Extract<DraftData, { kind: K }>>>;
  runPreflight(workspaceId?: string): Promise<PreflightData>;
  listRuns(workspaceId?: string): Promise<RunsListData>;
  getRunDetail(runId: string, workspaceId?: string): Promise<RunDetailData>;
  exportRunText(runId: string, lang: Lang, workspaceId?: string): Promise<string>;
  // Phase 2 domain APIs
  startJob(req?: RunJobRequest, workspaceId?: string): Promise<JobData>;
  getJob(jobId: string, workspaceId?: string): Promise<JobData>;
  cancelJob(jobId: string, workspaceId?: string): Promise<JobData>;
  compareRuns(runA: string, runB: string, lang: Lang, workspaceId?: string): Promise<CompareData>;
  reuseRun(runId: string, req: ReuseRequest, workspaceId?: string): Promise<WorkspaceData>;
  publishRun(runId: string, workspaceId?: string): Promise<PublishResultData>;
  patchRunMeta(runId: string, patch: RunMetaPatch, workspaceId?: string): Promise<RunSummary>;
  subscribeEvents(handlers: SseSubscriptionHandlers): () => void;
  // Native bridge wrappers (return null on cancel)
  chooseProject(): Promise<string | null>;
  chooseInput(kind: InputKind, workspaceId?: string): Promise<string | null>;
  saveText(suggestedName: string, text: string): Promise<boolean>;
  openArtifact(action: ArtifactAction, runId: string | null, workspaceId?: string): Promise<boolean>;
  // Mock-only developer helpers (optional)
  simulateExternalDraftChange?: (kind: DraftKind) => void;
  simulateExternalFileEvent?: (kind: 'lin' | 'current_cat') => void;
}
