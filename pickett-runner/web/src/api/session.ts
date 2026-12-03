import { HttpPickettBackend } from './httpBackend';
import { MockPickettBackend } from './mockBackend';
import type { ApiEnvelope, PickettBackend, PyWebViewApi, SessionInfo } from './types';

function isLikelyWebView2(): boolean {
  if (typeof window === 'undefined') return false;
  const w = window as Window & { chrome?: { webview?: unknown } };
  return Boolean(window.pywebview || w.chrome?.webview);
}

function waitForPyWebViewApi(): Promise<PyWebViewApi | null> {
  if (typeof window === 'undefined') {
    return Promise.resolve(null);
  }
  if (window.pywebview?.api?.get_session) {
    return Promise.resolve(window.pywebview.api);
  }
  const timeoutMs = isLikelyWebView2() ? 5000 : 120;
  return new Promise((resolve) => {
    let settled = false;
    const finish = (api: PyWebViewApi | null) => {
      if (settled) return;
      settled = true;
      window.removeEventListener('pywebviewready', onReady);
      clearTimeout(timer);
      resolve(api);
    };
    const onReady = () => {
      finish(window.pywebview?.api?.get_session ? window.pywebview.api : null);
    };
    window.addEventListener('pywebviewready', onReady, { once: true });
    const timer = setTimeout(() => {
      finish(window.pywebview?.api?.get_session ? window.pywebview.api : null);
    }, timeoutMs);
  });
}

function unwrapSession(env: ApiEnvelope<SessionInfo>): SessionInfo {
  if ('error' in env && env.error) {
    throw new Error(env.error.code);
  }
  return (env as { data: SessionInfo }).data;
}

export async function createBackend(): Promise<PickettBackend> {
  const bridge = await waitForPyWebViewApi();
  if (bridge?.get_session) {
    const session = unwrapSession(await bridge.get_session());
    return new HttpPickettBackend(session, bridge);
  }
  return new MockPickettBackend();
}
