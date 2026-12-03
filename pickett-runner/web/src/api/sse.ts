import type { PickettEvent, SseSubscriptionHandlers } from './types';

export interface ParsedSseFrame {
  id: string | null;
  event: string | null;
  data: string;
}

/**
 * Incremental SSE frame parser handling \n\n and \r\n\r\n delimiters.
 */
export function createSseParser(onFrame: (frame: ParsedSseFrame) => void) {
  let buffer = '';

  function push(chunk: string) {
    buffer += chunk.replace(/\r\n/g, '\n');
    let boundary = buffer.indexOf('\n\n');
    while (boundary !== -1) {
      const rawBlock = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      if (rawBlock.trim().length > 0) {
        let id: string | null = null;
        let event: string | null = null;
        const dataLines: string[] = [];
        for (const line of rawBlock.split('\n')) {
          if (line.startsWith(':')) continue;
          const colon = line.indexOf(':');
          const field = colon === -1 ? line : line.slice(0, colon);
          let value = colon === -1 ? '' : line.slice(colon + 1);
          if (value.startsWith(' ')) value = value.slice(1);
          if (field === 'id') {
            id = value;
          } else if (field === 'event') {
            event = value;
          } else if (field === 'data') {
            dataLines.push(value);
          }
        }
        if (dataLines.length > 0) {
          onFrame({ id, event, data: dataLines.join('\n') });
        }
      }
      boundary = buffer.indexOf('\n\n');
    }
  }

  return { push };
}

export interface FetchSseOptions {
  url: string;
  token: string;
  handlers: SseSubscriptionHandlers;
  fetchImpl?: typeof fetch;
  initialBackoffMs?: number;
  maxBackoffMs?: number;
}

/**
 * Authenticated SSE client using fetch() + ReadableStream with Last-Event-ID
 * reconnect, seq deduplication, and 409 events.cursor_expired recovery.
 */
export function startFetchSse(options: FetchSseOptions): () => void {
  const {
    url,
    token,
    handlers,
    fetchImpl = fetch,
    initialBackoffMs = 400,
    maxBackoffMs = 8000,
  } = options;

  let closed = false;
  let lastEventId: string | null = null;
  let backoffMs = initialBackoffMs;
  let abortController: AbortController | null = null;
  let retryTimer: ReturnType<typeof setTimeout> | null = null;
  const seenSeqs = new Set<number>();

  function rememberSeq(seq: number): boolean {
    if (seenSeqs.has(seq)) return false;
    seenSeqs.add(seq);
    if (seenSeqs.size > 512) {
      const oldest = seenSeqs.values().next().value;
      if (oldest !== undefined) seenSeqs.delete(oldest);
    }
    return true;
  }

  function scheduleReconnect() {
    if (closed) return;
    handlers.onStatusChange?.('reconnecting');
    const delay = backoffMs;
    backoffMs = Math.min(maxBackoffMs, Math.round(backoffMs * 1.8));
    retryTimer = setTimeout(() => {
      retryTimer = null;
      void connect(false);
    }, delay);
  }

  async function connect(isCursorRecovery: boolean) {
    if (closed) return;
    abortController = new AbortController();
    handlers.onStatusChange?.(lastEventId && !isCursorRecovery ? 'reconnecting' : 'connecting');

    const headers: Record<string, string> = {
      Accept: 'text/event-stream',
      'X-Pickett-Token': token,
    };
    if (lastEventId !== null) {
      headers['Last-Event-ID'] = lastEventId;
    }

    try {
      const response = await fetchImpl(url, {
        method: 'GET',
        headers,
        cache: 'no-store',
        signal: abortController.signal,
      });

      if (response.status === 409) {
        let oldestSeq: number | null = null;
        let errorCode = '';
        try {
          const payload = (await response.json()) as {
            error?: { code?: string; params?: { oldest_seq?: number } };
          };
          errorCode = payload.error?.code ?? '';
          oldestSeq = typeof payload.error?.params?.oldest_seq === 'number'
            ? payload.error.params.oldest_seq
            : null;
        } catch {
          // ignore parse error
        }
        if (errorCode === 'events.cursor_expired') {
          // Per v2-phase1.md: reset cursor, subscribe fresh stream first, then refetch snapshots.
          lastEventId = null;
          backoffMs = initialBackoffMs;
          const recovery = connect(true);
          if (handlers.onCursorExpired) {
            void Promise.resolve(handlers.onCursorExpired(oldestSeq));
          }
          await recovery;
          return;
        }
      }

      if (response.status === 401 || response.status === 403) {
        handlers.onStatusChange?.('closed');
        return;
      }

      if (!response.ok || !response.body) {
        scheduleReconnect();
        return;
      }

      backoffMs = initialBackoffMs;
      handlers.onStatusChange?.('open');

      // Buffer events received while cursor recovery snapshot is in flight?
      // Because handlers deduplicate by seq and snapshot refreshes state cleanly,
      // forwarding parsed events immediately with seq dedupe preserves order and prevents drops.
      const parser = createSseParser((frame) => {
        if (closed) return;
        try {
          const parsed = JSON.parse(frame.data) as PickettEvent;
          if (typeof parsed.seq === 'number') {
            lastEventId = String(parsed.seq);
            if (!rememberSeq(parsed.seq)) return;
          } else if (frame.id && /^\d+$/.test(frame.id)) {
            lastEventId = frame.id;
          }
          handlers.onEvent(parsed);
        } catch {
          // ignore malformed frame payload
        }
      });

      const reader = response.body.getReader();
      const decoder = new TextDecoder('utf-8');
      while (!closed) {
        const { done, value } = await reader.read();
        if (done) break;
        if (value) {
          parser.push(decoder.decode(value, { stream: true }));
        }
      }
      parser.push(decoder.decode());
      if (!closed) {
        scheduleReconnect();
      }
    } catch {
      if (!closed) {
        scheduleReconnect();
      }
    }
  }

  void connect(false);

  return () => {
    closed = true;
    if (retryTimer !== null) {
      clearTimeout(retryTimer);
      retryTimer = null;
    }
    abortController?.abort();
    abortController = null;
    handlers.onStatusChange?.('closed');
  };
}
