from collections import deque
import threading

from .storage import Problem


class Events:
    def __init__(self, capacity=256):
        self.frames = deque(maxlen=capacity)
        self.seq = 0
        self.closed = False
        self.condition = threading.Condition()

    def send(self, kind, project_id, data):
        with self.condition:
            if self.closed:
                return
            self.seq += 1
            self.frames.append(dict(schema_version=1, seq=self.seq, type=kind, project_id=project_id, data=data))
            self.condition.notify_all()

    def cursor(self, raw):
        with self.condition:
            if raw is None:
                return self.seq
            if not raw.isascii() or not raw.isdecimal() or len(raw) > 20:
                raise Problem(400, "events.invalid_cursor")
            seq = int(raw)
            self._check(seq)
            return seq

    def _check(self, seq):
        oldest = self.frames[0]["seq"] if self.frames else self.seq + 1
        if seq < oldest - 1 or seq > self.seq:
            raise Problem(409, "events.cursor_expired", oldest_seq=oldest)

    def after(self, seq, timeout=10):
        with self.condition:
            self.condition.wait_for(lambda: self.closed or self.seq > seq, timeout)
            self._check(seq)
            return [f for f in self.frames if f["seq"] > seq]

    def close(self):
        with self.condition:
            self.closed = True
            self.condition.notify_all()
