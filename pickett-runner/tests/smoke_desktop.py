"""Run the installed WebView2 shell against an isolated project, then close the hidden window."""

import json
from pathlib import Path
from collections import Counter
from functools import wraps
import sys
import threading
import time
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import desktop
import webview
from server import Handler


def main():
    make_window = webview.create_window
    done = threading.Event()
    result = {}
    requests = Counter()
    sessions = []
    original_reply = Handler.send_response
    original_session = desktop.Bridge.get_session
    def record_reply(handler, code, *args, **kwargs):
        route = handler.path.partition("?")[0]
        if route in ("/api/app/bootstrap", "/api/project/open", "/api/project/preflight", "/api/runs", "/api/events"):
            requests[(route, code)] += 1
        return original_reply(handler, code, *args, **kwargs)

    @wraps(original_session)
    def get_session(bridge):
        reply = original_session(bridge)
        sessions.append(reply.get("error", {}).get("code", "ready"))
        return reply
    with TemporaryDirectory(dir=ROOT / "tests") as folder:
        base = Path(folder)
        project = base / "phase1-desktop-sample"
        project.mkdir()
        app = desktop.Application(base / "prefs", native=True)
        app.open(app.grant_project(project))
        fixtures = json.loads((ROOT / "docs/v2-phase1.examples.json").read_text("utf-8"))
        paths = {"var": None}
        for kind in ("par", "int", "lin"):
            path = project / ("model." + kind)
            path.write_bytes(fixtures["responses"]["draft_" + kind]["data"]["text"].encode("utf-8"))
            paths[kind] = str(path)
        app.active.put_config(dict(fixtures["requests"]["project_config"], paths=paths))

        def create(*args, **kwargs):
            window = make_window(*args, **kwargs, hidden=True)

            def verify():
                try:
                    if not window.events.loaded.wait(25):
                        raise RuntimeError("renderer did not load")
                    for _ in range(40):
                        if window.evaluate_js("document.querySelector('.project-pill-name')?.textContent === 'phase1-desktop-sample'"):
                            break
                        time.sleep(0.1)
                    # Return only acceptance results to the test process.
                    window.run_js("""
                        void (async () => {
                          try {
                            const env = await window.pywebview.api.get_session();
                            if (env.error) { window.__pickettQA = {error: env.error.code}; return }
                            const headers = {'X-Pickett-Token':env.data.token};
                            const r = await fetch('/api/app/bootstrap', {headers});
                            const boot = (await r.json()).data;
                            const post = (value, method = 'POST', extra = {}) => ({
                              method,headers:{...headers,'Content-Type':'application/json',...extra},
                              body:JSON.stringify(value)
                            });
                            const ws = (await (await fetch('/api/project/open', post({path:boot.last_project}))).json()).data;
                            headers['X-Pickett-Workspace'] = ws.workspace_id;
                            const url = '/api/project/draft/par';
                            const draft = await fetch(url,{headers});
                            const etag = draft.headers.get('ETag');
                            const parsed = (await draft.json()).data;
                            const source = parsed.text;
                            const save = await fetch(url,post({text:source+' / QA'},'PUT',{'If-Match':etag}));
                            const stale = await fetch(url,post({text:source},'PUT',{'If-Match':etag}));
                            const reset = await fetch(url,{method:'DELETE',
                              headers:{...headers,'If-Match':save.headers.get('ETag')}});
                            const edit = await fetch(url,post({ops:[{op:'set_constraint',
                              line_no:parsed.parsed.parameters[0].line_no,value:'1D-37'}]},'PUT',
                              {'If-Match':reset.headers.get('ETag')}));
                            const fixed = (await edit.json()).data.parsed.parameters[0].state === 'fixed';
                            const discard = await fetch(url,{method:'DELETE',
                              headers:{...headers,'If-Match':edit.headers.get('ETag')}});
                            const pf = (await (await fetch('/api/project/preflight',post({}))).json()).data;
                            const controller = new AbortController();
                            const stream = await fetch('/api/events', {headers,signal:controller.signal});
                            const reader = stream.body.getReader();
                            const decoder = new TextDecoder();
                            let frames = decoder.decode((await reader.read()).value);
                            window.__pickettAwaitFile = true;
                            while (!frames.includes('event: file.changed')) {
                              const next = await reader.read();
                              if (next.done) break;
                              frames += decoder.decode(next.value, {stream:true});
                            }
                            controller.abort();
                            window.__pickettQA = {status:r.status, capabilities:[
                              'native.choose_project','draft.write_ops','jobs.run','jobs.cancel','runs.publish'
                            ].every(key => boot.capabilities.includes(key)),
                              sse:stream.headers.get('content-type')?.startsWith('text/event-stream') === true,
                              frame:frames.includes('event: file.changed'), fixed:fixed && discard.ok,
                              saved:save.status, stale:stale.status,
                              restored:(await reset.json()).data.text === source, duplicate:pf.requires_duplicate_confirmation};
                          } catch (e) { window.__pickettQA = {error:e.name}; }
                        })();
                    """)
                    for _ in range(100):
                        if window.evaluate_js("!!window.__pickettAwaitFile") and not (project / "current.cat").exists():
                            (project / "current.cat").write_bytes(b"smoke")
                        data = window.evaluate_js("window.__pickettQA || null")
                        if data and "error" in data:
                            raise RuntimeError("bridge/HTTP check: " + data["error"])
                        if data:
                            result.update(data)
                        if data and window.evaluate_js("document.body.textContent.includes('phase1-desktop-sample')"):
                            result["project_visible"] = True
                            break
                        time.sleep(0.15)
                    if not result.get("project_visible"):
                        result["renderer"] = window.evaluate_js("""({
                          bridge:typeof window.pywebview?.api?.get_session, shell:!!document.querySelector('.app-shell'),
                          mock:!!document.querySelector('.badge-warn svg.lucide-flask-conical'),
                          project:document.querySelector('.project-pill-name')?.textContent?.slice(0,80),
                          html:document.documentElement.tagName
                        })""")
                except Exception as e:
                    result["failure"] = type(e).__name__ + ": " + str(e)[:140]
                finally:
                    done.set()
                    window.destroy()
            threading.Thread(target=verify, name="desktop-smoke", daemon=True).start()
            return window

        with (patch.object(desktop, "Application", return_value=app), patch.object(webview, "create_window", create),
              patch.object(Handler, "send_response", record_reply), patch.object(desktop.Bridge, "get_session", get_session)):
            desktop.run()
        expected = {"status": 200, "capabilities": True, "sse": True, "frame": True, "project_visible": True,
                    "fixed": True, "saved": 200, "stale": 412, "restored": True, "duplicate": True}
        if not done.is_set() or any(result.get(k) != v for k,v in expected.items()):
            result["requests"] = {f"{path} {code}": count for (path, code), count in requests.items()}
            result["sessions"] = sessions
            raise SystemExit("WebView2 smoke failed: " + json.dumps(result))
        print("WebView2 bootstrap, native session, live SSE and rendered project passed.")


if __name__ == "__main__":
    main()
