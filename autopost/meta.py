"""Facebook Page + Instagram publishing through the Meta Graph API."""
import math
import time
from pathlib import Path
from urllib.parse import urlencode

import requests
from PIL import Image, ImageOps
from requests_toolbelt import MultipartEncoder, MultipartEncoderMonitor

from . import store
from .util import Progress, ProgressFile, PublishError

GRAPH_VERSION = "v23.0"  # bump here when Meta retires this version
GRAPH = f"https://graph.facebook.com/{GRAPH_VERSION}"
GRAPH_VIDEO = f"https://graph-video.facebook.com/{GRAPH_VERSION}"
SCOPES = [
    "pages_show_list",
    "pages_read_engagement",
    "pages_manage_posts",
    "instagram_basic",
    "instagram_content_publish",
    "business_management",
]


# ------------------------------------------------------------------ HTTP

def _check(resp: requests.Response) -> dict:
    try:
        data = resp.json()
    except ValueError:
        raise PublishError(f"Meta returned HTTP {resp.status_code}: {resp.text[:300]}")
    if isinstance(data, dict) and "debug_info" in data:  # rupload.facebook.com error shape
        raise PublishError(f"Instagram upload failed: {data['debug_info'].get('message')}")
    if resp.status_code >= 400 or (isinstance(data, dict) and "error" in data):
        err = data.get("error", {}) if isinstance(data, dict) else {}
        msg = err.get("error_user_msg") or err.get("message") or resp.text[:300]
        raise PublishError(f"{msg} (Meta error {err.get('code', resp.status_code)})")
    return data


def _get(path: str, **params) -> dict:
    return _check(requests.get(f"{GRAPH}/{path}", params=params, timeout=60))


def _post(path: str, data: dict, files=None, base: str = GRAPH, timeout: int = 300) -> dict:
    return _check(requests.post(f"{base}/{path}", data=data, files=files, timeout=timeout))


# ------------------------------------------------------------- connecting

def login_url(redirect_uri: str, state: str) -> str:
    app_id, _ = _app_creds()
    cfg = store.section("meta")
    params = {"client_id": app_id, "redirect_uri": redirect_uri, "state": state, "response_type": "code"}
    if cfg.get("config_id"):  # "Facebook Login for Business" apps use a configuration ID
        params["config_id"] = cfg["config_id"]
    else:
        params["scope"] = ",".join(SCOPES)
    return f"https://www.facebook.com/{GRAPH_VERSION}/dialog/oauth?{urlencode(params)}"


def _app_creds() -> tuple[str, str]:
    cfg = store.section("meta")
    if not (cfg.get("app_id") and cfg.get("app_secret")):
        raise PublishError("Save your Meta App ID and App Secret first.")
    return cfg["app_id"], cfg["app_secret"]


def connect_with_code(code: str, redirect_uri: str) -> None:
    app_id, secret = _app_creds()
    token = _get("oauth/access_token", client_id=app_id, client_secret=secret,
                 redirect_uri=redirect_uri, code=code)["access_token"]
    connect_with_user_token(token)


def connect_with_user_token(token: str) -> None:
    """Swap a user token for a long-lived one and load the Pages it manages.

    Page tokens obtained from a long-lived user token do not expire, so this is a one-time setup.
    """
    app_id, secret = _app_creds()
    long_token = _get("oauth/access_token", grant_type="fb_exchange_token", client_id=app_id,
                      client_secret=secret, fb_exchange_token=token.strip())["access_token"]
    data = _get("me/accounts", access_token=long_token, limit=100,
                fields="id,name,access_token,instagram_business_account{id,username}")
    pages = []
    for p in data.get("data", []):
        ig = p.get("instagram_business_account") or {}
        pages.append({"id": p["id"], "name": p["name"], "token": p["access_token"],
                      "ig_id": ig.get("id"), "ig_username": ig.get("username")})
    if not pages:
        raise PublishError("No Facebook Pages found. When logging in, make sure you tick your Page "
                           "(and its Instagram account) and grant all requested permissions.")
    store.update_settings("meta", pages=pages)
    current = store.section("meta").get("page_id")
    # Prefer the current page, then any page with Instagram linked.
    choice = (next((p for p in pages if p["id"] == current), None)
              or next((p for p in pages if p["ig_id"]), pages[0]))
    select_page(choice["id"])


def select_page(page_id: str) -> None:
    page = next((p for p in store.section("meta").get("pages", []) if p["id"] == page_id), None)
    if page is None:
        raise PublishError("That Page is not in your connected account.")
    store.update_settings("meta", page_id=page["id"], page_name=page["name"], page_token=page["token"],
                          ig_user_id=page["ig_id"], ig_username=page["ig_username"])


def _page() -> dict:
    cfg = store.section("meta")
    if not cfg.get("page_token"):
        raise PublishError("Facebook is not connected. Open Connections to set it up.")
    return cfg


# --------------------------------------------------------------- Facebook

def publish_facebook(post: dict, progress) -> dict:
    cfg = _page()
    page, token, caption = cfg["page_id"], cfg["page_token"], post["caption"]

    if post["media_type"] == "none":
        progress("Posting")
        r = _post(f"{page}/feed", {"message": caption, "access_token": token})
        return {"url": f"https://www.facebook.com/{r['id']}"}

    path = Path(post["media_path"])
    if post["media_type"] == "image":
        progress("Uploading photo")
        with path.open("rb") as f:
            r = _post(f"{page}/photos", {"message": caption, "access_token": token},
                      files={"source": (path.name, f)})
        return {"url": f"https://www.facebook.com/{r.get('post_id') or r['id']}"}

    # Video: stream the multipart body so large files are not loaded into memory.
    with path.open("rb") as f:
        enc = MultipartEncoder(fields={
            "description": caption,
            "title": post["title"],
            "access_token": token,
            "source": (path.name, f, "application/octet-stream"),
        })
        tick = Progress(progress, "Uploading video", enc.len)
        body = MultipartEncoderMonitor(enc, lambda m: tick(m.bytes_read))
        r = _check(requests.post(f"{GRAPH_VIDEO}/{page}/videos", data=body,
                                 headers={"Content-Type": body.content_type}, timeout=3600))
    return {"url": f"https://www.facebook.com/{page}/videos/{r['id']}"}


# -------------------------------------------------------------- Instagram

def publish_instagram(post: dict, progress) -> dict:
    cfg = _page()
    ig, token = cfg.get("ig_user_id"), cfg["page_token"]
    if not ig:
        raise PublishError("No Instagram Professional account is linked to the selected Facebook Page.")

    if post["media_type"] == "image":
        progress("Preparing image")
        image_url = _hosted_image_url(Path(post["media_path"]), cfg)
        progress("Creating Instagram post")
        container = _post(f"{ig}/media", {"image_url": image_url, "caption": post["caption"],
                                          "access_token": token})["id"]
    elif post["media_type"] == "video":
        progress("Creating Instagram reel")
        c = _post(f"{ig}/media", {"media_type": "REELS", "upload_type": "resumable", "share_to_feed": "true",
                                  "caption": post["caption"], "access_token": token})
        container = c["id"]
        path = Path(post["media_path"])
        upload_url = c.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{GRAPH_VERSION}/{container}"
        size = path.stat().st_size
        with ProgressFile(path, Progress(progress, "Uploading video", size)) as body:
            _check(requests.post(upload_url, data=body, timeout=3600, headers={
                "Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size)}))
    else:
        raise PublishError("Instagram needs a photo or a video.")

    _wait_until_ready(container, token, progress)
    progress("Publishing")
    media_id = _post(f"{ig}/media_publish", {"creation_id": container, "access_token": token})["id"]
    try:
        link = _get(media_id, fields="permalink", access_token=token).get("permalink")
    except PublishError:
        link = None
    return {"url": link or f"https://www.instagram.com/{cfg.get('ig_username') or ''}"}


def _wait_until_ready(container: str, token: str, progress, timeout: int = 900) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        s = _get(container, fields="status_code,status", access_token=token)
        code = s.get("status_code")
        if code in ("FINISHED", "PUBLISHED"):
            return
        if code in ("ERROR", "EXPIRED"):
            raise PublishError(f"Instagram could not process the media: {s.get('status') or code}")
        progress("Instagram is processing the media")
        time.sleep(5)
    raise PublishError("Timed out waiting for Instagram to process the media.")


def _hosted_image_url(path: Path, cfg: dict) -> str:
    """Instagram fetches images from a public URL. Upload the photo to the Page as an
    *unpublished* (invisible) photo and hand Instagram its CDN link — no web server needed."""
    jpg = _instagram_jpeg(path)
    try:
        with jpg.open("rb") as f:
            photo = _post(f"{cfg['page_id']}/photos", {"published": "false", "access_token": cfg["page_token"]},
                          files={"source": (jpg.name, f, "image/jpeg")})
    finally:
        jpg.unlink(missing_ok=True)
    images = _get(photo["id"], fields="images", access_token=cfg["page_token"]).get("images") or []
    if not images:
        raise PublishError("Could not get a hosted link for the image.")
    return max(images, key=lambda i: i.get("width", 0))["source"]


def _instagram_jpeg(path: Path) -> Path:
    """JPEG copy whose aspect ratio fits Instagram's 4:5 … 1.91:1 window (pads with white if needed)."""
    out = path.with_name(f"{path.stem}_ig.jpg")
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        w, h = im.size
        if w / h < 0.8:
            size = (math.ceil(h * 0.8), h)
        elif w / h > 1.91:
            size = (w, math.ceil(w / 1.91))
        else:
            size = None
        if size:
            canvas = Image.new("RGB", size, "white")
            canvas.paste(im, ((size[0] - w) // 2, (size[1] - h) // 2))
            im = canvas
        im.save(out, "JPEG", quality=92)
    return out
