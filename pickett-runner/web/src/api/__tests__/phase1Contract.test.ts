import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { HttpPickettBackend } from '../httpBackend';
import { MockPickettBackend } from '../mockBackend';
import { createSseParser, startFetchSse } from '../sse';
import { ApiClientError, type PickettEvent, type PyWebViewApi } from '../types';

const EXAMPLES_PATH = resolve(__dirname, '../../../../docs/v2-phase1.examples.json');
const EXAMPLES = JSON.parse(readFileSync(EXAMPLES_PATH, 'utf-8'));

function jsonResponse(body: unknown, status = 200, headers: Record<string, string> = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  });
}

describe('Phase 1 HTTP & Bridge Contract (v2-phase1.examples.json)', () => {
  it('sends X-Pickett-Token, serializes project open, and forwards X-Pickett-Workspace', async () => {
    const calls: Array<{ url: string; method: string; headers: Record<string, string>; body?: string }> = [];
    let releaseFirstOpen!: () => void;
    const firstOpenStarted = new Promise<void>((resolveStart) => {
      releaseFirstOpen = resolveStart;
    });
    let allowFirstFinish!: () => void;
    const gateFirst = new Promise<void>((r) => {
      allowFirstFinish = r;
    });
    let openCount = 0;

    const fakeFetch: typeof fetch = vi.fn(async (input, init) => {
      const url = String(input);
      const method = init?.method ?? 'GET';
      const headers = (init?.headers ?? {}) as Record<string, string>;
      calls.push({ url, method, headers, body: typeof init?.body === 'string' ? init.body : undefined });

      if (url === '/api/app/bootstrap') {
        return jsonResponse(EXAMPLES.responses.bootstrap);
      }
      if (url === '/api/project/open') {
        openCount += 1;
        if (openCount === 1) {
          releaseFirstOpen();
          await gateFirst;
          return jsonResponse({
            ...EXAMPLES.responses.workspace,
            data: { ...EXAMPLES.responses.workspace.data, workspace_id: 'w_first' },
          });
        }
        return jsonResponse({
          ...EXAMPLES.responses.workspace,
          data: { ...EXAMPLES.responses.workspace.data, workspace_id: 'w_second' },
        });
      }
      if (url === '/api/runs') {
        return jsonResponse(EXAMPLES.responses.runs);
      }
      if (url.startsWith('/api/runs/r_demo1/export-text')) {
        return new Response('■ 001_first\nRMS: 1.000 kHz', {
          status: 200,
          headers: { 'Content-Type': 'text/plain; charset=utf-8' },
        });
      }
      return jsonResponse(EXAMPLES.errors.workspace_stale, 409);
    });

    const backend = new HttpPickettBackend({ api_base: '/api', token: 'tok_secret_123' }, null, fakeFetch);
    const boot = await backend.getBootstrap();
    expect(boot.capabilities.includes('project.open')).toBe(true);
    expect(calls[0].headers['X-Pickett-Token']).toBe('tok_secret_123');
    expect(calls[0].headers['X-Pickett-Workspace']).toBeUndefined();

    // Fire two rapid openProject calls — second must wait for first (serial!) and win workspace_id
    const p1 = backend.openProject('C:\\Spectra\\A');
    const p2 = backend.openProject('C:\\Spectra\\B');
    await firstOpenStarted;
    expect(openCount).toBe(1);
    allowFirstFinish();
    await Promise.all([p1, p2]);
    expect(openCount).toBe(2);
    expect(backend.getCurrentWorkspaceId()).toBe('w_second');

    const runs = await backend.listRuns();
    expect(runs.current_published_run_id).toBe('r_demo1');
    const runsCall = calls.find((c) => c.url === '/api/runs')!;
    expect(runsCall.headers['X-Pickett-Token']).toBe('tok_secret_123');
    expect(runsCall.headers['X-Pickett-Workspace']).toBe('w_second');

    const txt = await backend.exportRunText('r_demo1', 'zh');
    expect(txt).toContain('001_first');
  });

  it('preserves verbatim ETag quotes into If-Match and propagates 412 draft.changed', async () => {
    const seenIfMatch: string[] = [];
    const fakeFetch: typeof fetch = vi.fn(async (input, init) => {
      const url = String(input);
      const method = init?.method ?? 'GET';
      const headers = (init?.headers ?? {}) as Record<string, string>;

      if (url === '/api/project/open') {
        return jsonResponse(EXAMPLES.responses.workspace);
      }
      if (url === '/api/project/draft/par' && method === 'GET') {
        return jsonResponse(EXAMPLES.responses.draft_par, 200, { ETag: '"par-demo-1"' });
      }
      if (url === '/api/project/draft/par' && method === 'PUT') {
        seenIfMatch.push(headers['If-Match']);
        if (headers['If-Match'] === '"par-stale"') {
          return jsonResponse(EXAMPLES.errors.draft_changed, 412);
        }
        return jsonResponse(EXAMPLES.responses.draft_par, 200, { ETag: '"par-demo-2"' });
      }
      if (url === '/api/project/draft/par' && method === 'DELETE') {
        seenIfMatch.push(headers['If-Match']);
        return jsonResponse(EXAMPLES.responses.draft_par, 200, { ETag: '"par-demo-3"' });
      }
      return jsonResponse({}, 404);
    });

    const backend = new HttpPickettBackend({ api_base: '/api', token: 'tok' }, null, fakeFetch);
    await backend.openProject('C:\\Spectra\\Demo');
    const fetched = await backend.getDraft('par');
    expect(fetched.etag).toBe('"par-demo-1"');

    const saved = await backend.putDraftText('par', 'updated\n', fetched.etag);
    expect(saved.etag).toBe('"par-demo-2"');
    expect(seenIfMatch[0]).toBe('"par-demo-1"');

    await expect(backend.putDraftText('par', 'conflict\n', '"par-stale"')).rejects.toMatchObject({
      status: 412,
      code: 'draft.changed',
    });

    const discarded = await backend.discardDraft('par', saved.etag);
    expect(discarded.etag).toBe('"par-demo-3"');
    expect(seenIfMatch[2]).toBe('"par-demo-2"');
  });

  it('handles 202 Retry-After updates polling and native bridge cancel returning null', async () => {
    let step = 0;
    const fakeFetch: typeof fetch = vi.fn(async () => {
      step += 1;
      if (step === 1) {
        return jsonResponse(EXAMPLES.responses.updates_checking, 202, { 'Retry-After': '1' });
      }
      return jsonResponse(EXAMPLES.responses.updates_available, 200);
    });
    const bridge: PyWebViewApi = {
      get_session: vi.fn(async () => EXAMPLES.bridge.get_session),
      choose_project: vi.fn(async () => EXAMPLES.bridge.dialog_cancelled),
      choose_input: vi.fn(async () => EXAMPLES.bridge.choose_input),
      save_text: vi.fn(async () => EXAMPLES.bridge.dialog_cancelled),
      open_artifact: vi.fn(async () => EXAMPLES.bridge.open_artifact),
    };

    const backend = new HttpPickettBackend({ api_base: '/api', token: 'tok' }, bridge, fakeFetch);
    const r1 = await backend.getUpdates();
    expect(r1.status).toBe(202);
    expect(r1.retryAfterSec).toBe(1);
    const r2 = await backend.getUpdates();
    expect(r2.status).toBe(200);
    expect(r2.data.has_update).toBe(true);

    expect(await backend.chooseProject()).toBeNull();
    expect(await backend.saveText('run.txt', 'hello')).toBe(false);
  });

  it('binds fetchImpl to globalThis so browser/WebView2 native fetch never throws Illegal invocation', async () => {
    const strictFetch = function (this: unknown) {
      if (this !== globalThis) {
        throw new TypeError('Illegal invocation');
      }
      return Promise.resolve(jsonResponse(EXAMPLES.responses.bootstrap));
    } as typeof fetch;

    const backend = new HttpPickettBackend({ api_base: '/api', token: 'tok' }, null, strictFetch);
    const boot = await backend.getBootstrap();
    expect(boot.version).toBe(EXAMPLES.responses.bootstrap.data.version);
  });
});

describe('SSE fetch stream parser & cursor recovery', () => {
  it('parses split frames and CRLF delimiters', () => {
    const frames: Array<{ id: string | null; event: string | null; data: string }> = [];
    const parser = createSseParser((f) => frames.push(f));
    parser.push('id: 41\r\nevent: file.changed\r\ndata: {"seq":41');
    parser.push('}\r\n\r\nid: 42\nevent: update.available\ndata: {"seq":42}\n\n');
    expect(frames).toHaveLength(2);
    expect(frames[0].id).toBe('41');
    expect(frames[1].event).toBe('update.available');
  });

  it('sends Last-Event-ID on reconnect, deduplicates seq, and recovers from 409 cursor_expired', async () => {
    const encoder = new TextEncoder();
    const requestHeaders: Array<Record<string, string>> = [];
    let attempt = 0;

    const fakeFetch: typeof fetch = vi.fn(async (_url, init) => {
      attempt += 1;
      requestHeaders.push((init?.headers ?? {}) as Record<string, string>);
      if (attempt === 1) {
        const stream = new ReadableStream({
          start(controller) {
            controller.enqueue(
              encoder.encode(
                `id: 41\nevent: file.changed\ndata: ${JSON.stringify(EXAMPLES.events.file_changed)}\n\n`,
              ),
            );
            controller.close();
          },
        });
        return new Response(stream, {
          status: 200,
          headers: { 'Content-Type': 'text/event-stream' },
        });
      }
      if (attempt === 2) {
        return jsonResponse(EXAMPLES.errors.cursor_expired, 409);
      }
      const stream = new ReadableStream({
        start(controller) {
          // Send duplicate seq 41 and new seq 42
          controller.enqueue(
            encoder.encode(
              `id: 41\nevent: file.changed\ndata: ${JSON.stringify(EXAMPLES.events.file_changed)}\n\n` +
                `id: 42\nevent: update.available\ndata: ${JSON.stringify(EXAMPLES.events.update_available)}\n\n`,
            ),
          );
        },
      });
      return new Response(stream, {
        status: 200,
        headers: { 'Content-Type': 'text/event-stream' },
      });
    });

    const received: PickettEvent[] = [];
    let cursorExpiredSeq: number | null | undefined;
    const stop = startFetchSse({
      url: '/api/events',
      token: 'tok_sse',
      fetchImpl: fakeFetch,
      initialBackoffMs: 10,
      handlers: {
        onEvent: (e) => received.push(e),
        onCursorExpired: (oldest) => {
          cursorExpiredSeq = oldest;
        },
      },
    });

    await vi.waitFor(() => {
      expect(received).toHaveLength(2);
    });
    stop();

    expect(requestHeaders[0]['X-Pickett-Token']).toBe('tok_sse');
    expect(requestHeaders[0]['Last-Event-ID']).toBeUndefined();
    expect(requestHeaders[1]['Last-Event-ID']).toBe('41');
    expect(requestHeaders[2]['Last-Event-ID']).toBeUndefined();
    expect(cursorExpiredSeq).toBe(24);
    expect(received.map((e) => e.seq)).toEqual([41, 42]);
  });
});

describe('MockPickettBackend ETag & 412 simulation', () => {
  it('enforces ETag and throws 412 draft.changed after simulated external change', async () => {
    const mock = new MockPickettBackend();
    await mock.openProject('C:\\Spectra\\Homo-3-Tunneling');
    const first = await mock.getDraft('par');
    mock.simulateExternalDraftChange('par');
    await expect(mock.putDraftText('par', 'local edits\n', first.etag)).rejects.toBeInstanceOf(ApiClientError);
    await expect(mock.putDraftText('par', 'local edits\n', first.etag)).rejects.toMatchObject({
      status: 412,
      code: 'draft.changed',
    });
  });
});
