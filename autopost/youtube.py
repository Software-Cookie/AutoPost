"""YouTube uploads through the YouTube Data API v3 (OAuth 2.0 + resumable upload)."""
import mimetypes
import time
from pathlib import Path
from urllib.parse import urlencode

import requests

from . import store
from .util import Progress, ProgressFile, PublishError

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/youtube/v3"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]

FRIENDLY = {
    "invalid_grant": "YouTube access expired or was revoked. Reconnect YouTube in Connections. "
                     "(If your Google app is still in 'Testing', publish it so access stops expiring every 7 days.)",
    "quotaExceeded": "Today's YouTube API quota is used up. Retry tomorrow.",
    "uploadLimitExceeded": "Your YouTube channel has hit its daily upload limit. Retry later.",
}


def _check(resp: requests.Response) -> dict:
    try:
        data = resp.json()
    except ValueError:
        data = {}
    if resp.status_code < 400:
        return data
    err = data.get("error")
    if isinstance(err, dict):  # Data API error
        reason = (err.get("errors") or [{}])[0].get("reason")
        msg = FRIENDLY.get(reason) or err.get("message")
    else:  # OAuth token endpoint error
        msg = FRIENDLY.get(err) or data.get("error_description") or err
    raise PublishError(msg or f"YouTube returned HTTP {resp.status_code}: {resp.text[:300]}")


def _creds() -> dict:
    cfg = store.section("google")
    if not (cfg.get("client_id") and cfg.get("client_secret")):
        raise PublishError("Save your Google Client ID and Client Secret first.")
    return cfg


# ------------------------------------------------------------- connecting

def login_url(redirect_uri: str, state: str) -> str:
    cfg = _creds()
    return AUTH_URL + "?" + urlencode({
        "client_id": cfg["client_id"],
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "access_type": "offline",
        "prompt": "consent",  # always return a refresh token
        "state": state,
    })


def connect_with_code(code: str, redirect_uri: str) -> None:
    cfg = _creds()
    tok = _check(requests.post(TOKEN_URL, timeout=30, data={
        "code": code, "client_id": cfg["client_id"], "client_secret": cfg["client_secret"],
        "redirect_uri": redirect_uri, "grant_type": "authorization_code",
    }))
    if not tok.get("refresh_token"):
        raise PublishError("Google did not return a refresh token. Remove the app's access at "
                           "myaccount.google.com/permissions and connect again.")
    _save_token(tok, refresh_token=tok["refresh_token"])
    items = _check(requests.get(f"{API}/channels", params={"part": "snippet", "mine": "true"},
                                headers=_auth(), timeout=30)).get("items") or []
    if not items:
        raise PublishError("This Google account has no YouTube channel. Create one on youtube.com first.")
    store.update_settings("google", channel_id=items[0]["id"], channel_title=items[0]["snippet"]["title"])


def _save_token(tok: dict, **extra) -> None:
    store.update_settings("google", access_token=tok["access_token"],
                          expires_at=time.time() + int(tok.get("expires_in", 3600)) - 60, **extra)


def _auth() -> dict:
    cfg = store.section("google")
    if not (cfg.get("access_token") and cfg.get("expires_at", 0) > time.time()):
        if not cfg.get("refresh_token"):
            raise PublishError("YouTube is not connected. Open Connections to set it up.")
        tok = _check(requests.post(TOKEN_URL, timeout=30, data={
            "client_id": cfg["client_id"], "client_secret": cfg["client_secret"],
            "refresh_token": cfg["refresh_token"], "grant_type": "refresh_token",
        }))
        _save_token(tok)
        cfg = store.section("google")
    return {"Authorization": f"Bearer {cfg['access_token']}"}


# ------------------------------------------------------------- publishing

def _clean(text: str, max_bytes: int) -> str:
    """YouTube rejects < and > in titles/descriptions and limits length in bytes."""
    text = text.replace("<", "").replace(">", "").strip()
    return text.encode("utf-8")[:max_bytes].decode("utf-8", "ignore")


def publish(post: dict, progress) -> dict:
    if post["media_type"] != "video":
        raise PublishError("YouTube only accepts videos.")
    path = Path(post["media_path"])
    first_line = (post["caption"].strip().splitlines() or [""])[0]
    title = _clean(post["title"] or first_line or Path(post["media_name"] or path.name).stem, 100)
    tags = [t.strip().lstrip("#") for t in post["tags"].split(",") if t.strip()]
    while tags and len(",".join(tags)) > 450:
        tags.pop()
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    size = path.stat().st_size

    progress("Starting upload")
    r = requests.post(
        UPLOAD_URL, params={"uploadType": "resumable", "part": "snippet,status"}, timeout=60,
        headers={**_auth(), "X-Upload-Content-Length": str(size), "X-Upload-Content-Type": mime},
        json={
            "snippet": {"title": title or "Untitled", "description": _clean(post["caption"], 5000),
                        "tags": tags, "categoryId": "22"},
            "status": {"privacyStatus": post["privacy"], "selfDeclaredMadeForKids": False},
        },
    )
    _check(r)
    session_url = r.headers.get("Location")
    if not session_url:
        raise PublishError("YouTube did not start an upload session.")

    with ProgressFile(path, Progress(progress, "Uploading video", size)) as body:
        video = _check(requests.put(session_url, data=body, timeout=3600,
                                    headers={**_auth(), "Content-Type": mime}))
    return {"url": f"https://youtu.be/{video['id']}"}
