import { startFetchSse } from './sse';
import {
  ApiClientError,
  type ApiEnvelope,
  type ArtifactAction,
  type BootstrapData,
  type CompareData,
  type DraftData,
  type DraftKind,
  type DraftOp,
  type DraftWithEtag,
  type InputKind,
  type JobData,
  type Lang,
  type PickettBackend,
  type PreflightData,
  type PrefsData,
  type PrefsPatch,
  type ProjectConfig,
  type PublishResultData,
  type PyWebViewApi,
  type ReuseRequest,
  type RunDetailData,
  type RunJobRequest,
  type RunMetaPatch,
  type RunsListData,
  type RunSummary,
  type SessionInfo,
  type SseSubscriptionHandlers,
  type UpdatesData,
  type UpdatesResponse,
  type WorkspaceData,
} from './types';

function unwrapEnvelope<T>(envelope: ApiEnvelope<T>, status = 200): T {
  if ('error' in envelope && envelope.error) {
    throw new ApiClientError(status, envelope.error.code, envelope.error.params ?? {});
  }
  return (envelope as { data: T }).data;
}

export class HttpPickettBackend implements PickettBackend {
  readonly isMock = false;
  private readonly apiBase: string;
  private readonly token: string;
  private readonly bridge: PyWebViewApi | null;
  private readonly fetchImpl: typeof fetch;
  private workspaceId: string | null = null;
  private openChain: Promise<unknown> = Promise.resolve();
  private openSeq = 0;

  constructor(
    session: SessionInfo,
    bridge: PyWebViewApi | null,
    fetchImpl: typeof fetch = fetch,
  ) {
    this.apiBase = session.api_base.replace(/\/+$/, '');
    this.token = session.token;
    this.bridge = bridge;
    this.fetchImpl = fetchImpl.bind(globalThis);
  }

  getCurrentWorkspaceId(): string | null {
    return this.workspaceId;
  }

  private resolveWorkspaceId(workspaceId?: string): string {
    const resolved = workspaceId ?? this.workspaceId;
    if (!resolved) {
      throw new ApiClientError(409, 'workspace.stale', {});
    }
    return resolved;
  }

  private buildHeaders(opts: {
    json?: boolean;
    workspace?: boolean;
    workspaceId?: string;
    ifMatch?: string;
    extra?: Record<string, string>;
  }): Record<string, string> {
    const headers: Record<string, string> = {
      'X-Pickett-Token': this.token,
      ...(opts.extra ?? {}),
    };
    if (opts.json) {
      headers['Content-Type'] = 'application/json';
    }
    if (opts.workspace) {
      headers['X-Pickett-Workspace'] = this.resolveWorkspaceId(opts.workspaceId);
    }
    if (opts.ifMatch !== undefined) {
      headers['If-Match'] = opts.ifMatch;
    }
    return headers;
  }

  private async requestJson<T>(
    path: string,
    init: {
      method: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
      body?: unknown;
      workspace?: boolean;
      workspaceId?: string;
      ifMatch?: string;
    },
  ): Promise<{ data: T; response: Response }> {
    const hasBody = init.body !== undefined;
    const response = await this.fetchImpl(`${this.apiBase}${path}`, {
      method: init.method,
      headers: this.buildHeaders({
        json: hasBody,
        workspace: init.workspace,
        workspaceId: init.workspaceId,
        ifMatch: init.ifMatch,
      }),
      body: hasBody ? JSON.stringify(init.body) : undefined,
      cache: 'no-store',
    });

    let parsed: ApiEnvelope<T>;
    try {
      parsed = (await response.json()) as ApiEnvelope<T>;
    } catch {
      throw new ApiClientError(response.status, 'http.invalid_json', { status: response.status });
    }

    if (!response.ok) {
      if ('error' in parsed && parsed.error) {
        throw new ApiClientError(response.status, parsed.error.code, parsed.error.params ?? {});
      }
      throw new ApiClientError(response.status, 'http.error', { status: response.status });
    }

    return { data: unwrapEnvelope(parsed, response.status), response };
  }

  async getBootstrap(): Promise<BootstrapData> {
    const { data } = await this.requestJson<BootstrapData>('/app/bootstrap', { method: 'GET' });
    return data;
  }

  async patchPrefs(patch: PrefsPatch): Promise<PrefsData> {
    const { data } = await this.requestJson<PrefsData>('/app/prefs', {
      method: 'PATCH',
      body: patch,
    });
    return data;
  }

  async getUpdates(): Promise<UpdatesResponse> {
    const { data, response } = await this.requestJson<UpdatesData>('/app/updates', { method: 'GET' });
    const retryRaw = response.headers.get('Retry-After');
    const retryAfterSec = retryRaw !== null && /^\d+$/.test(retryRaw.trim()) ? Number(retryRaw.trim()) : null;
    return { status: response.status, retryAfterSec, data };
  }

  /**
   * Serializes POST /api/project/open calls so rapid project switching never races,
   * and commits workspace_id only for the most recent open request.
   */
  openProject(path: string): Promise<WorkspaceData> {
    const ticket = ++this.openSeq;
    const next = this.openChain.then(async () => {
      const { data } = await this.requestJson<WorkspaceData>('/project/open', {
        method: 'POST',
        body: { path },
      });
      if (ticket === this.openSeq) {
        this.workspaceId = data.workspace_id;
      }
      return data;
    });
    this.openChain = next.catch(() => undefined);
    return next;
  }

  async saveConfig(config: ProjectConfig, workspaceId?: string): Promise<WorkspaceData> {
    const sentWorkspaceId = this.resolveWorkspaceId(workspaceId);
    const { data } = await this.requestJson<WorkspaceData>('/project/config', {
      method: 'PUT',
      body: config,
      workspace: true,
      workspaceId: sentWorkspaceId,
    });
    if (this.workspaceId === sentWorkspaceId) {
      this.workspaceId = data.workspace_id;
    }
    return data;
  }

  async getDraft<K extends DraftKind>(
    kind: K,
    workspaceId?: string,
  ): Promise<DraftWithEtag<Extract<DraftData, { kind: K }>>> {
    const { data, response } = await this.requestJson<Extract<DraftData, { kind: K }>>(
      `/project/draft/${kind}`,
      { method: 'GET', workspace: true, workspaceId },
    );
    const etag = response.headers.get('ETag') ?? '';
    return { draft: data, etag };
  }

  async putDraftText<K extends DraftKind>(
    kind: K,
    text: string,
    etag: string,
    workspaceId?: string,
  ): Promise<DraftWithEtag<Extract<DraftData, { kind: K }>>> {
    const { data, response } = await this.requestJson<Extract<DraftData, { kind: K }>>(
      `/project/draft/${kind}`,
      {
        method: 'PUT',
        body: { text },
        workspace: true,
        workspaceId,
        ifMatch: etag,
      },
    );
    const nextEtag = response.headers.get('ETag') ?? etag;
    return { draft: data, etag: nextEtag };
  }

  async putDraftOps<K extends 'par' | 'int'>(
    kind: K,
    ops: DraftOp[],
    etag: string,
    workspaceId?: string,
  ): Promise<DraftWithEtag<Extract<DraftData, { kind: K }>>> {
    const { data, response } = await this.requestJson<Extract<DraftData, { kind: K }>>(
      `/project/draft/${kind}`,
      {
        method: 'PUT',
        body: { ops },
        workspace: true,
        workspaceId,
        ifMatch: etag,
      },
    );
    const nextEtag = response.headers.get('ETag') ?? etag;
    return { draft: data, etag: nextEtag };
  }

  async discardDraft<K extends DraftKind>(
    kind: K,
    etag: string,
    workspaceId?: string,
  ): Promise<DraftWithEtag<Extract<DraftData, { kind: K }>>> {
    const { data, response } = await this.requestJson<Extract<DraftData, { kind: K }>>(
      `/project/draft/${kind}`,
      {
        method: 'DELETE',
        workspace: true,
        workspaceId,
        ifMatch: etag,
      },
    );
    const nextEtag = response.headers.get('ETag') ?? etag;
    return { draft: data, etag: nextEtag };
  }

  async runPreflight(workspaceId?: string): Promise<PreflightData> {
    const { data } = await this.requestJson<PreflightData>('/project/preflight', {
      method: 'POST',
      body: {},
      workspace: true,
      workspaceId,
    });
    return data;
  }

  async listRuns(workspaceId?: string): Promise<RunsListData> {
    const { data } = await this.requestJson<RunsListData>('/runs', {
      method: 'GET',
      workspace: true,
      workspaceId,
    });
    return data;
  }

  async getRunDetail(runId: string, workspaceId?: string): Promise<RunDetailData> {
    const { data } = await this.requestJson<RunDetailData>(`/runs/${encodeURIComponent(runId)}`, {
      method: 'GET',
      workspace: true,
      workspaceId,
    });
    return data;
  }

  async exportRunText(runId: string, lang: Lang, workspaceId?: string): Promise<string> {
    const response = await this.fetchImpl(
      `${this.apiBase}/runs/${encodeURIComponent(runId)}/export-text?lang=${encodeURIComponent(lang)}`,
      {
        method: 'GET',
        headers: this.buildHeaders({ workspace: true, workspaceId }),
        cache: 'no-store',
      },
    );
    if (!response.ok) {
      try {
        const errEnv = (await response.json()) as ApiEnvelope<unknown>;
        if ('error' in errEnv && errEnv.error) {
          throw new ApiClientError(response.status, errEnv.error.code, errEnv.error.params ?? {});
        }
      } catch (err) {
        if (err instanceof ApiClientError) throw err;
      }
      throw new ApiClientError(response.status, 'http.error', { status: response.status });
    }
    return response.text();
  }

  async startJob(req: RunJobRequest = {}, workspaceId?: string): Promise<JobData> {
    const { data } = await this.requestJson<JobData>('/jobs/run', {
      method: 'POST',
      body: req,
      workspace: true,
      workspaceId,
    });
    return data;
  }

  async getJob(jobId: string, workspaceId?: string): Promise<JobData> {
    const { data } = await this.requestJson<JobData>(`/jobs/${encodeURIComponent(jobId)}`, {
      method: 'GET',
      workspace: true,
      workspaceId,
    });
    return data;
  }

  async cancelJob(jobId: string, workspaceId?: string): Promise<JobData> {
    const { data } = await this.requestJson<JobData>(`/jobs/${encodeURIComponent(jobId)}/cancel`, {
      method: 'POST',
      body: {},
      workspace: true,
      workspaceId,
    });
    return data;
  }

  async compareRuns(runA: string, runB: string, lang: Lang, workspaceId?: string): Promise<CompareData> {
    const { data } = await this.requestJson<CompareData>('/runs/compare', {
      method: 'POST',
      body: { run_a: runA, run_b: runB, lang },
      workspace: true,
      workspaceId,
    });
    return data;
  }

  async reuseRun(runId: string, req: ReuseRequest, workspaceId?: string): Promise<WorkspaceData> {
    const sentWorkspaceId = this.resolveWorkspaceId(workspaceId);
    const { data } = await this.requestJson<WorkspaceData>(`/runs/${encodeURIComponent(runId)}/reuse`, {
      method: 'POST',
      body: req,
      workspace: true,
      workspaceId: sentWorkspaceId,
    });
    if (this.workspaceId === sentWorkspaceId) {
      this.workspaceId = data.workspace_id;
    }
    return data;
  }

  async publishRun(runId: string, workspaceId?: string): Promise<PublishResultData> {
    const { data } = await this.requestJson<PublishResultData>(`/runs/${encodeURIComponent(runId)}/publish`, {
      method: 'POST',
      body: {},
      workspace: true,
      workspaceId,
    });
    return data;
  }

  async patchRunMeta(runId: string, patch: RunMetaPatch, workspaceId?: string): Promise<RunSummary> {
    const { data } = await this.requestJson<RunSummary>(`/runs/${encodeURIComponent(runId)}/meta`, {
      method: 'PATCH',
      body: patch,
      workspace: true,
      workspaceId,
    });
    return data;
  }

  subscribeEvents(handlers: SseSubscriptionHandlers): () => void {
    return startFetchSse({
      url: `${this.apiBase}/events`,
      token: this.token,
      handlers,
      fetchImpl: this.fetchImpl,
    });
  }

  async chooseProject(): Promise<string | null> {
    if (!this.bridge?.choose_project) return null;
    const res = unwrapEnvelope(await this.bridge.choose_project());
    return res ? res.path : null;
  }

  async chooseInput(kind: InputKind, workspaceId?: string): Promise<string | null> {
    const wsId = workspaceId ?? this.workspaceId;
    if (!this.bridge?.choose_input || !wsId) return null;
    const res = unwrapEnvelope(await this.bridge.choose_input({ workspace_id: wsId, kind }));
    return res ? res.path : null;
  }

  async saveText(suggestedName: string, text: string): Promise<boolean> {
    if (!this.bridge?.save_text) return false;
    const res = unwrapEnvelope(await this.bridge.save_text({ suggested_name: suggestedName, text }));
    return Boolean(res?.saved);
  }

  async openArtifact(action: ArtifactAction, runId: string | null, workspaceId?: string): Promise<boolean> {
    const wsId = workspaceId ?? this.workspaceId;
    if (!this.bridge?.open_artifact || !wsId) return false;
    const res = unwrapEnvelope(
      await this.bridge.open_artifact({
        workspace_id: wsId,
        action,
        run_id: runId,
      }),
    );
    return Boolean(res?.opened);
  }
}
