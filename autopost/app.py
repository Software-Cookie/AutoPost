"""AutoPost web app: compose once, publish to YouTube, Instagram and a Facebook Page."""
import secrets
import shutil
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import meta, store, worker, youtube

PORT = 8000
BASE_URL = f"http://localhost:{PORT}"
META_REDIRECT = f"{BASE_URL}/auth/meta/callback"
GOOGLE_REDIRECT = f"{BASE_URL}/auth/google/callback"
WEB = Path(__file__).parent / "web"

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif"}
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}
NAMES = {"youtube": "YouTube", "instagram": "Instagram", "facebook": "Facebook"}
ACCEPTS = {"youtube": {"video"}, "instagram": {"image", "video"}, "facebook": {"image", "video", "none"}}
PRIVACY = {"public", "unlisted", "private"}


@asynccontextmanager
async def lifespan(_app):
    store.init_db()
    worker.start()
    yield


app = FastAPI(title="AutoPost", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=WEB), name="static")
_oauth_states: set[str] = set()


@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


# ------------------------------------------------------------ connections

def connections() -> dict:
    m, g = store.section("meta"), store.section("google")
    return {
        "youtube": {"connected": bool(g.get("refresh_token")), "account": g.get("channel_title")},
        "instagram": {"connected": bool(m.get("ig_user_id")),
                      "account": f"@{m['ig_username']}" if m.get("ig_username") else None},
        "facebook": {"connected": bool(m.get("page_id")), "account": m.get("page_name")},
    }


@app.get("/api/status")
def status():
    m, g = store.section("meta"), store.section("google")
    return {
        "platforms": connections(),
        "meta": {
            "app_id": m.get("app_id", ""), "has_secret": bool(m.get("app_secret")),
            "config_id": m.get("config_id", ""), "page_id": m.get("page_id"),
            "pages": [{"id": p["id"], "name": p["name"], "ig_username": p.get("ig_username")}
                      for p in m.get("pages", [])],
            "redirect_uri": META_REDIRECT,
        },
        "google": {"client_id": g.get("client_id", ""), "has_secret": bool(g.get("client_secret")),
                   "redirect_uri": GOOGLE_REDIRECT},
    }


class MetaApp(BaseModel):
    app_id: str
    app_secret: str = ""
    config_id: str = ""


class GoogleApp(BaseModel):
    client_id: str
    client_secret: str = ""


class Token(BaseModel):
    token: str


class Page(BaseModel):
    page_id: str


@app.post("/api/settings/meta")
def save_meta(body: MetaApp):
    if not body.app_id.strip():
        raise HTTPException(400, "App ID is required.")
    if not body.app_secret.strip() and not store.section("meta").get("app_secret"):
        raise HTTPException(400, "App Secret is required.")
    store.update_settings("meta", app_id=body.app_id.strip(), config_id=body.config_id.strip() or None,
                          **({"app_secret": body.app_secret.strip()} if body.app_secret.strip() else {}))
    return {"ok": True}


@app.post("/api/settings/google")
def save_google(body: GoogleApp):
    if not body.client_id.strip():
        raise HTTPException(400, "Client ID is required.")
    if not body.client_secret.strip() and not store.section("google").get("client_secret"):
        raise HTTPException(400, "Client Secret is required.")
    store.update_settings("google", client_id=body.client_id.strip(),
                          **({"client_secret": body.client_secret.strip()} if body.client_secret.strip() else {}))
    return {"ok": True}


@app.post("/api/meta/token")
def meta_token(body: Token):
    _run(meta.connect_with_user_token, body.token)
    return {"ok": True}


@app.post("/api/meta/page")
def meta_page(body: Page):
    _run(meta.select_page, body.page_id)
    return {"ok": True}


@app.post("/api/meta/disconnect")
def meta_disconnect():
    store.clear_settings("meta", keep=("app_id", "app_secret", "config_id"))
    return {"ok": True}


@app.post("/api/google/disconnect")
def google_disconnect():
    store.clear_settings("google", keep=("client_id", "client_secret"))
    return {"ok": True}


def _run(fn, *args):
    try:
        return fn(*args)
    except meta.PublishError as e:
        raise HTTPException(400, str(e))


def _new_state() -> str:
    state = secrets.token_urlsafe(24)
    _oauth_states.add(state)
    return state


def _back(**query) -> RedirectResponse:
    return RedirectResponse(f"/?{urlencode(query)}#settings", status_code=303)


@app.get("/auth/meta/start")
def meta_start():
    try:
        return RedirectResponse(meta.login_url(META_REDIRECT, _new_state()))
    except meta.PublishError as e:
        return _back(error=str(e))


@app.get("/auth/meta/callback")
def meta_callback(code: str = "", state: str = "", error_description: str = ""):
    if state not in _oauth_states:
        return _back(error="Login session expired. Please try again.")
    _oauth_states.discard(state)
    if not code:
        return _back(error=error_description or "Facebook login was cancelled.")
    try:
        meta.connect_with_code(code, META_REDIRECT)
    except Exception as e:
        return _back(error=str(e))
    return _back(ok="Facebook & Instagram connected.")


@app.get("/auth/google/start")
def google_start():
    try:
        return RedirectResponse(youtube.login_url(GOOGLE_REDIRECT, _new_state()))
    except youtube.PublishError as e:
        return _back(error=str(e))


@app.get("/auth/google/callback")
def google_callback(code: str = "", state: str = "", error: str = ""):
    if state not in _oauth_states:
        return _back(error="Login session expired. Please try again.")
    _oauth_states.discard(state)
    if not code:
        return _back(error=f"Google login was cancelled ({error})." if error else "Google login was cancelled.")
    try:
        youtube.connect_with_code(code, GOOGLE_REDIRECT)
    except Exception as e:
        return _back(error=str(e))
    return _back(ok="YouTube connected.")


# ------------------------------------------------------------------ posts

def _media_type(file: UploadFile) -> str:
    ext = Path(file.filename).suffix.lower()
    if ext in IMAGE_EXT:
        return "image"
    if ext in VIDEO_EXT:
        return "video"
    raise HTTPException(400, f"Unsupported file type '{ext}'. Use JPG/PNG/WEBP for photos or MP4/MOV for videos.")


def _when(value: str) -> str:
    if not value:
        return store.now_iso()
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        raise HTTPException(400, "Invalid schedule time.")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


@app.post("/api/posts")
def create_post(
    platforms: str = Form(...),
    caption: str = Form(""),
    title: str = Form(""),
    tags: str = Form(""),
    privacy: str = Form("public"),
    scheduled_at: str = Form(""),
    file: UploadFile | None = File(None),
):
    chosen = [p for p in dict.fromkeys(x.strip() for x in platforms.split(",")) if p]
    if not chosen:
        raise HTTPException(400, "Choose at least one platform.")
    conns = connections()
    for p in chosen:
        if p not in ACCEPTS:
            raise HTTPException(400, f"Unknown platform '{p}'.")
        if not conns[p]["connected"]:
            raise HTTPException(400, f"{NAMES[p]} is not connected yet. Set it up in Connections.")

    has_file = bool(file and file.filename)
    media_type = _media_type(file) if has_file else "none"
    caption = caption.strip()
    if media_type == "none" and not caption:
        raise HTTPException(400, "Add a photo, a video or some text.")
    for p in chosen:
        if media_type not in ACCEPTS[p]:
            need = "a video" if p == "youtube" else "a photo or video"
            raise HTTPException(400, f"{NAMES[p]} needs {need}. Untick it or attach one.")
    if "instagram" in chosen and len(caption) > 2200:
        raise HTTPException(400, "Instagram captions can be at most 2,200 characters.")
    if privacy not in PRIVACY:
        raise HTTPException(400, "Invalid YouTube privacy setting.")
    when = _when(scheduled_at)

    media_path = None
    if has_file:
        dest = store.MEDIA_DIR / f"{uuid.uuid4().hex}{Path(file.filename).suffix.lower()}"
        with dest.open("wb") as out:
            shutil.copyfileobj(file.file, out, 1024 * 1024)
        media_path = str(dest)

    pid = store.create_post(
        chosen, scheduled_at=when, caption=caption, title=title.strip(), tags=tags.strip(),
        privacy=privacy, media_path=media_path, media_name=file.filename if has_file else None,
        media_type=media_type,
    )
    worker.wake()
    return store.get_post(pid)


@app.get("/api/posts")
def list_posts():
    return store.list_posts()


def _post_or_404(pid: int) -> dict:
    post = store.get_post(pid)
    if post is None:
        raise HTTPException(404, "Post not found.")
    return post


@app.get("/api/posts/{pid}")
def get_post(pid: int):
    return _post_or_404(pid)


@app.post("/api/posts/{pid}/retry")
def retry_post(pid: int):
    if _post_or_404(pid)["status"] == "publishing":
        raise HTTPException(409, "This post is publishing right now.")
    store.requeue(pid)
    worker.wake()
    return store.get_post(pid)


@app.post("/api/posts/{pid}/now")
def publish_now(pid: int):
    if _post_or_404(pid)["status"] != "queued":
        raise HTTPException(409, "This post is not waiting to be published.")
    store.requeue(pid)
    worker.wake()
    return store.get_post(pid)


@app.delete("/api/posts/{pid}")
def delete_post(pid: int):
    post = _post_or_404(pid)
    if post["status"] == "publishing":
        raise HTTPException(409, "Wait until publishing finishes before deleting.")
    store.delete_post(pid)
    if post["media_path"]:
        Path(post["media_path"]).unlink(missing_ok=True)
    return {"ok": True}


@app.get("/media/{pid}")
def media(pid: int):
    post = _post_or_404(pid)
    if not post["media_path"] or not Path(post["media_path"]).exists():
        raise HTTPException(404, "No media.")
    return FileResponse(post["media_path"])
