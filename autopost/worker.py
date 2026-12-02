"""Background publisher: picks up due posts and sends them to every selected platform in parallel."""
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor

from . import meta, store, youtube
from .util import PublishError

PUBLISHERS = {
    "youtube": youtube.publish,
    "instagram": meta.publish_instagram,
    "facebook": meta.publish_facebook,
}
_wake = threading.Event()


def wake() -> None:
    """Check for due posts right away instead of waiting for the next tick."""
    _wake.set()


def start() -> None:
    threading.Thread(target=_loop, name="publisher", daemon=True).start()


def _loop() -> None:
    while True:
        try:
            for pid in store.due_post_ids():
                if store.claim(pid):
                    _publish(pid)
        except Exception:
            traceback.print_exc()
        _wake.wait(15)  # scheduled posts are checked every 15 seconds
        _wake.clear()


def _publish(pid: int) -> None:
    post = store.get_post(pid)
    if post is None:
        return
    todo = [p for p, r in post["results"].items() if r.get("status") != "ok"]

    def run(platform: str) -> None:
        def progress(detail: str) -> None:
            store.set_result(pid, platform, {"status": "running", "detail": detail})

        progress("Starting")
        try:
            out = PUBLISHERS[platform](post, progress)
            store.set_result(pid, platform, {"status": "ok", "detail": "Published", "url": out.get("url")})
        except Exception as e:  # keep going with the other platforms
            if not isinstance(e, PublishError):
                traceback.print_exc()
            store.set_result(pid, platform, {"status": "error", "error": str(e) or e.__class__.__name__})

    with ThreadPoolExecutor(max_workers=len(todo) or 1) as pool:
        list(pool.map(run, todo))

    results = store.get_post(pid)["results"].values()
    ok = sum(r.get("status") == "ok" for r in results)
    store.set_status(pid, "done" if ok == len(results) else "failed" if ok == 0 else "partial")
