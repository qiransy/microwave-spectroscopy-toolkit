import threading
import time
import urllib.error

from . import compat


class Updates:
    def __init__(self, events, fetch=None):
        self.events = events
        self.fetch = fetch or compat.fetch_github_info
        self.lock = threading.Lock()
        self.result = None
        self.until = 0
        self.busy = False
        self.announced = None

    def get(self):
        with self.lock:
            if self.result and time.monotonic() < self.until:
                return 200, self.result
            if not self.busy:
                self.busy = True
                threading.Thread(target=self._check, daemon=True, name="release-check").start()
            return 202, dict(state="checking", has_update=None, repo=None, release=None,
                             latest_commit=None, error_info=None)

    def _check(self):
        result = dict(repo=None, release=None, latest_commit=None, has_update=None, error_info=None)
        try:
            info = self.fetch()
            result["repo"] = dict(url=info["repo_url"], description=info["description"],
                                  stars=info["stars"], updated_at=info["updated_at"])
            tag = info.get("release_tag")
            url = compat.validate_release_url(info.get("release_url"))
            if tag:
                result["release"] = dict(tag=tag, name=info["release_name"], url=url,
                                         date=info["release_date"], notes=info["release_notes"])
                state = "available" if info["has_update"] else "up_to_date"
                if not compat.version_tuple(tag):
                    state = "unknown"
                result.update(state=state, has_update=None if state == "unknown" else info["has_update"])
            else:
                result.update(state="no_release", has_update=False)
                if info.get("commit_sha"):
                    result["latest_commit"] = dict(sha=info["commit_sha"], subject=info["commit_msg"],
                                                   date=info["commit_date"], url=url)
        except (OSError, urllib.error.URLError, ValueError, TypeError, KeyError, IndexError, AttributeError) as err:
            offline = isinstance(err, OSError) and not isinstance(err, urllib.error.HTTPError)
            state = "offline" if offline else "error"
            result.update(state=state, error_info={"code": "updates." + state, "params": {}})
        finally:
            with self.lock:
                self.busy = False
                self.result = result
                self.until = time.monotonic() + (15 if result.get("error_info") else 300)
        if result.get("state") == "available" and url and self.announced != tag:
            self.announced = tag
            self.events.send("update.available", None, {"release_tag": tag, "release_url": url})
