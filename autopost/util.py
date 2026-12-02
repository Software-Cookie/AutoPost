from pathlib import Path


class PublishError(Exception):
    """An error whose message is shown to the user as-is."""


class Progress:
    """Turns byte counts into throttled 'Uploading 42%' messages."""

    def __init__(self, report, label: str, total: int):
        self.report, self.label, self.total, self.last = report, label, max(total, 1), -5

    def __call__(self, done: int) -> None:
        pct = min(100, done * 100 // self.total)
        if pct >= self.last + 5:
            self.last = pct
            self.report(f"{self.label} {pct}%")


class ProgressFile:
    """File wrapper for streaming uploads with `requests` that reports progress."""

    def __init__(self, path: Path, on_bytes):
        self._f = open(path, "rb")
        self._done = 0
        self._on_bytes = on_bytes
        self.size = path.stat().st_size

    def __len__(self) -> int:
        return self.size

    def read(self, n: int = -1) -> bytes:
        chunk = self._f.read(n)
        self._done += len(chunk)
        self._on_bytes(self._done)
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._f.close()
