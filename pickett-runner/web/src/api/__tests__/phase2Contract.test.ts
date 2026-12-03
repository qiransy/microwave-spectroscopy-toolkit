import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { HttpPickettBackend } from '../httpBackend';
import { MockPickettBackend } from '../mockBackend';
import { startFetchSse } from '../sse';
import { ApiClientError, type PickettEvent } from '../types';

const P1_EXAMPLES = JSON.parse(
  readFileSync(resolve(__dirname, '../../../../docs/v2-phase1.examples.json'), 'utf-8'),
);
const P2_EXAMPLES = JSON.parse(
  readFileSync(resolve(__dirname, '../../../../docs/v2-phase2.examples.json'), 'utf-8'),
);

function jsonResponse(body: unknown, status = 200, headers: Record<string, string> = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  });
}

describe('Phase 2 HTTP Contract (v2-phase2.examples.json)', () => {
  it('handles startJob duplicate 409 -> verbatim confirmation_id retry -> getJob -> cancelJob', async () => {
    const sent: Array<{ url: string; method: string; headers: Record<string, string>; body?: unknown }> = [];
    const fakeFetch: typeof fetch = vi.fn(async (input, init) => {
      const url = String(input);
      const method = init?.method ?? 'GET';
      const headers = (init?.headers ?? {}) as Record<string, string>;
      const body = typeof init?.body === 'string' ? JSON.parse(init.body) : undefined;
      sent.push({ url, method, headers, body });

      if (url === '/api/project/open') return jsonResponse(P1_EXAMPLES.responses.workspace);
      if (url === '/api/jobs/run' && method === 'POST') {
        if (!body?.allow_duplicates) {
          return jsonResponse(P2_EXAMPLES.errors.duplicates, 409);
        }
        return jsonResponse(P2_EXAMPLES.responses.job, 202);
      }
      if (url === '/api/jobs/j_demo' && method === 'GET') {
        return jsonResponse({
          schema_version: 1,
          data: { ...P2_EXAMPLES.responses.job.data, state: 'running', stage: 'spfit' },
        });
      }
      if (url === '/api/jobs/j_demo/cancel' && method === 'POST') {
        return jsonResponse(
          {
            schema_version: 1,
            data: { ...P2_EXAMPLES.responses.job.data, state: 'cancelling', stage: 'spfit' },
          },
          202,
        );
      }
      return jsonResponse({}, 404);
    });

    const backend = new HttpPickettBackend({ api_base: '/api', token: 'tok_p2' }, null, fakeFetch);
    await backend.openProject('C:\\Spectra\\Demo');

    let caught: ApiClientError | null = null;
    try {
      await backend.startJob({});
    } catch (err) {
      caught = err as ApiClientError;
    }
    expect(caught).toBeInstanceOf(ApiClientError);
    expect(caught?.status).toBe(409);
    expect(caught?.code).toBe('job.duplicates_confirmation_required');
    expect(caught?.params.confirmation_id).toBe('c_demo');

    // Retry with exact confirmation_id verbatim
    const started = await backend.startJob({
      allow_duplicates: true,
      confirmation_id: String(caught?.params.confirmation_id),
    });
    expect(started.job_id).toBe('j_demo');
    expect(started.state).toBe('queued');

    const polled = await backend.getJob('j_demo');
    expect(polled.stage).toBe('spfit');

    const cancelled = await backend.cancelJob('j_demo');
    expect(cancelled.state).toBe('cancelling');

    const runCalls = sent.filter((c) => c.url === '/api/jobs/run');
    expect(runCalls[0].body).toEqual(P2_EXAMPLES.requests.run);
    expect(runCalls[1].body).toEqual(P2_EXAMPLES.requests.confirmed_run);
    expect(runCalls[1].headers['X-Pickett-Token']).toBe('tok_p2');
    expect(runCalls[1].headers['X-Pickett-Workspace']).toBe(P1_EXAMPLES.responses.workspace.data.workspace_id);

    const cancelCall = sent.find((c) => c.url === '/api/jobs/j_demo/cancel')!;
    expect(cancelCall.body).toEqual(P2_EXAMPLES.requests.cancel);
    expect(cancelCall.headers['X-Pickett-Workspace']).toBe(P1_EXAMPLES.responses.workspace.data.workspace_id);
  });

  it('sends structured draft.write_ops for PAR and INT with quoted If-Match ETag', async () => {
    const calls: Array<{ url: string; ifMatch?: string; body?: unknown }> = [];
    const fakeFetch: typeof fetch = vi.fn(async (input, init) => {
      const url = String(input);
      const headers = (init?.headers ?? {}) as Record<string, string>;
      const body = typeof init?.body === 'string' ? JSON.parse(init.body) : undefined;
      calls.push({ url, ifMatch: headers['If-Match'], body });

      if (url === '/api/project/open') return jsonResponse(P1_EXAMPLES.responses.workspace);
      if (url === '/api/project/draft/par') {
        return jsonResponse(P1_EXAMPLES.responses.draft_par, 200, { ETag: '"par-ops-2"' });
      }
      if (url === '/api/project/draft/int') {
        return jsonResponse(P1_EXAMPLES.responses.draft_int, 200, { ETag: '"int-ops-2"' });
      }
      return jsonResponse({}, 404);
    });

    const backend = new HttpPickettBackend({ api_base: '/api', token: 'tok_ops' }, null, fakeFetch);
    await backend.openProject('C:\\Spectra\\Demo');

    const parRes = await backend.putDraftOps('par', P2_EXAMPLES.requests.par_ops.ops, '"par-ops-1"');
    expect(parRes.etag).toBe('"par-ops-2"');

    const intRes = await backend.putDraftOps('int', P2_EXAMPLES.requests.int_ops.ops, '"int-ops-1"');
    expect(intRes.etag).toBe('"int-ops-2"');

    expect(calls[1]).toEqual({
      url: '/api/project/draft/par',
      ifMatch: '"par-ops-1"',
      body: P2_EXAMPLES.requests.par_ops,
    });
    expect(calls[2]).toEqual({
      url: '/api/project/draft/int',
      ifMatch: '"int-ops-1"',
      body: P2_EXAMPLES.requests.int_ops,
    });
  });

  it('covers compareRuns, reuseRun (updating workspace_id), publishRun, and patchRunMeta', async () => {
    const sent: Array<{ url: string; method: string; headers: Record<string, string>; body?: unknown }> = [];
    const fakeFetch: typeof fetch = vi.fn(async (input, init) => {
      const url = String(input);
      const method = init?.method ?? 'GET';
      const headers = (init?.headers ?? {}) as Record<string, string>;
      const body = typeof init?.body === 'string' ? JSON.parse(init.body) : undefined;
      sent.push({ url, method, headers, body });

      if (url === '/api/project/open') return jsonResponse(P1_EXAMPLES.responses.workspace);
      if (url === '/api/runs/compare' && method === 'POST') return jsonResponse(P2_EXAMPLES.responses.compare);
      if (url === '/api/runs/r_a/reuse' && method === 'POST') {
        return jsonResponse({
          schema_version: 1,
          data: {
            ...P1_EXAMPLES.responses.workspace.data,
            workspace_id: 'w_reused_2',
            parent_run_id: 'r_a',
          },
        });
      }
      if (url === '/api/runs/r_a/publish' && method === 'POST') return jsonResponse(P2_EXAMPLES.responses.publish);
      if (url === '/api/runs/r_a/meta' && method === 'PATCH') {
        return jsonResponse({
          schema_version: 1,
          data: {
            ...P1_EXAMPLES.responses.runs.data.items[0],
            run_id: 'r_a',
            pinned: true,
            note: '复核完成',
            tags: ['HCO'],
          },
        });
      }
      return jsonResponse({}, 404);
    });

    const backend = new HttpPickettBackend({ api_base: '/api', token: 'tok_hist' }, null, fakeFetch);
    await backend.openProject('C:\\Spectra\\Demo');

    const cmp = await backend.compareRuns('r_a', 'r_b', 'en');
    expect(cmp.delta.lines).toBe(1);
    expect(cmp.inputs.int.byte_only).toBe(true);
    expect(cmp.parameter_source).toBe('input');
    expect(sent[1].body).toEqual(P2_EXAMPLES.requests.compare);

    const wsFitted = await backend.reuseRun('r_a', P2_EXAMPLES.requests.reuse_fitted);
    expect(wsFitted.parent_run_id).toBe('r_a');
    expect(backend.getCurrentWorkspaceId()).toBe('w_reused_2');

    await backend.reuseRun('r_a', P2_EXAMPLES.requests.reuse_inputs);
    const reuseInputsCall = sent[3];
    expect(reuseInputsCall.body).toEqual(P2_EXAMPLES.requests.reuse_inputs);
    expect(reuseInputsCall.headers['X-Pickett-Workspace']).toBe('w_reused_2');

    const pub = await backend.publishRun('r_a');
    expect(pub.current_published_run_id).toBe('r_a');
    expect(pub.publish_state).toBe('matched');

    const meta = await backend.patchRunMeta('r_a', P2_EXAMPLES.requests.meta);
    expect(meta.pinned).toBe(true);
    expect(meta.tags).toEqual(['HCO']);
    expect(sent[5].body).toEqual(P2_EXAMPLES.requests.meta);
  });

  it('parses SSE job.stage and job.finished (outcome: cancelled) frames cleanly', async () => {
    const encoder = new TextEncoder();
    const fakeFetch: typeof fetch = vi.fn(async () => {
      const stream = new ReadableStream({
        start(controller) {
          controller.enqueue(
            encoder.encode(
              `id: 41\nevent: job.stage\ndata: ${JSON.stringify(P2_EXAMPLES.events.stage)}\n\n` +
                `id: 42\nevent: job.finished\ndata: ${JSON.stringify(P2_EXAMPLES.events.finished)}\n\n`,
            ),
          );
        },
      });
      return new Response(stream, {
        status: 200,
        headers: { 'Content-Type': 'text/event-stream' },
      });
    });

    const events: PickettEvent[] = [];
    const stop = startFetchSse({
      url: '/api/events',
      token: 'tok_sse_p2',
      fetchImpl: fakeFetch,
      handlers: { onEvent: (evt) => events.push(evt) },
    });

    await vi.waitFor(() => {
      expect(events).toHaveLength(2);
    });
    stop();

    expect(events[0].type).toBe('job.stage');
    expect(events[1].type).toBe('job.finished');
    if (events[1].type === 'job.finished') {
      expect(events[1].data.outcome).toBe('cancelled');
      expect(events[1].data.state).toBe('cancelled');
    }
  });
});

describe('MockPickettBackend Phase 2 capabilities', () => {
  it('publishes all 7 Phase 2 capabilities and supports ops, compare, reuse, publish, meta', async () => {
    const mock = new MockPickettBackend();
    const boot = await mock.getBootstrap();
    for (const cap of P2_EXAMPLES.added_capabilities as string[]) {
      expect(boot.capabilities.includes(cap)).toBe(true);
    }

    await mock.openProject('C:\\Spectra\\Homo-3-Tunneling');
    const par = await mock.getDraft('par');
    const firstLine = par.draft.parsed.parameters[0].line_no;
    const updatedPar = await mock.putDraftOps(
      'par',
      [{ op: 'set_constraint', line_no: firstLine, value: '1D-37' }],
      par.etag,
    );
    expect(updatedPar.draft.parsed.parameters[0].state).toBe('fixed');

    const runs = await mock.listRuns();
    const cmp = await mock.compareRuns(runs.items[1].run_id, runs.items[0].run_id, 'zh');
    expect(cmp.parameters.length).toBeGreaterThan(0);

    const meta = await mock.patchRunMeta(runs.items[0].run_id, {
      pinned: true,
      note: 'mock-note',
      tags: ['HCO', 'HCO'],
    });
    expect(meta.pinned).toBe(true);
    expect(meta.tags).toEqual(['HCO']);

    const reused = await mock.reuseRun(runs.items[0].run_id, { kind: 'fitted_par' });
    expect(reused.parent_run_id).toBe(runs.items[0].run_id);

    const published = await mock.publishRun(runs.items[0].run_id);
    expect(published.current_published_run_id).toBe(runs.items[0].run_id);
  });

  it('prevents a late reuseRun reply from workspace A from overwriting workspace B', async () => {
    let releaseReuse!: () => void;
    const reuseStarted = new Promise<void>((r) => {
      releaseReuse = r;
    });
    let allowReuseFinish!: () => void;
    const gateReuse = new Promise<void>((r) => {
      allowReuseFinish = r;
    });
    let openCalls = 0;
    const seenWorkspaceHeaders: Array<{ url: string; ws: string | undefined }> = [];

    const fakeFetch: typeof fetch = vi.fn(async (input, init) => {
      const url = String(input);
      const headers = (init?.headers ?? {}) as Record<string, string>;
      seenWorkspaceHeaders.push({ url, ws: headers['X-Pickett-Workspace'] });

      if (url === '/api/project/open') {
        openCalls += 1;
        return jsonResponse({
          schema_version: 1,
          data: {
            ...P1_EXAMPLES.responses.workspace.data,
            workspace_id: openCalls === 1 ? 'w_proj_A' : 'w_proj_B',
          },
        });
      }
      if (url === '/api/runs/r_a/reuse') {
        releaseReuse();
        await gateReuse;
        return jsonResponse({
          schema_version: 1,
          data: {
            ...P1_EXAMPLES.responses.workspace.data,
            workspace_id: 'w_proj_A_reused',
            parent_run_id: 'r_a',
          },
        });
      }
      if (url === '/api/runs') {
        return jsonResponse(P1_EXAMPLES.responses.runs);
      }
      return jsonResponse({}, 404);
    });

    const backend = new HttpPickettBackend({ api_base: '/api', token: 'tok' }, null, fakeFetch);
    const wsA = await backend.openProject('C:\\Spectra\\A');
    expect(backend.getCurrentWorkspaceId()).toBe('w_proj_A');

    // Start reuse on A, switch to B before reuse finishes
    const reusePromise = backend.reuseRun('r_a', { kind: 'fitted_par' }, wsA.workspace_id);
    await reuseStarted;
    await backend.openProject('C:\\Spectra\\B');
    expect(backend.getCurrentWorkspaceId()).toBe('w_proj_B');

    allowReuseFinish();
    await reusePromise;
    // Late reuse reply from A must NOT overwrite B's active workspace_id!
    expect(backend.getCurrentWorkspaceId()).toBe('w_proj_B');

    await backend.listRuns();
    expect(seenWorkspaceHeaders.find((c) => c.url === '/api/runs')?.ws).toBe('w_proj_B');
  });
});
