# AutoPost

Post once, publish everywhere. You open AutoPost, drop in a video or photo, write a caption and click **Publish**. It posts to your **YouTube channel**, **Instagram account** and **Facebook Page** at the same time, using each platform's official API.

```
 You ──► AutoPost (runs on your PC, http://localhost:8000)
              ├──► YouTube      (video upload)
              ├──► Instagram    (photo post or Reel)
              └──► Facebook Page (photo, video or text post)
```

| You post…        | YouTube | Instagram | Facebook |
|------------------|:-------:|:---------:|:--------:|
| Video            | ✅ video | ✅ Reel    | ✅ video  |
| Photo            | –       | ✅ post    | ✅ photo  |
| Text only        | –       | –         | ✅ post   |

AutoPost only ticks the platforms that can take what you attached. You can untick any of them for a single post.

---

## 1. Start it

Double-click **`start.bat`**.

The first time, it installs what it needs (about a minute). Then it opens **http://localhost:8000** in your browser. Keep the black window open while you use the app. **Scheduled posts only go out while it is running.**

Requires Python 3.10 or newer (`python --version`).

---

## 2. One-time setup: connect your accounts

You set up two "developer apps", one with Meta and one with Google. This is how every auto-posting tool gets permission to post for you. It's free and you only do it once.

### A. Facebook Page + Instagram (Meta)

**Before you start:**
- You need a **Facebook Page** (not just a personal profile).
- Your Instagram account must be a **Professional account** (Business or Creator). Instagram app → Settings → Account type and tools → Switch to professional account.
- The Instagram account must be **linked to your Facebook Page**. Facebook Page → Settings → Linked accounts → Instagram → Connect.

**Create the Meta app:**
1. Go to <https://developers.facebook.com/apps> and click **Create app**.
2. Choose the use case **Other**, then app type **Business**. Give it any name, e.g. "My AutoPost".
3. Add the permissions AutoPost uses. In the app dashboard, add the use cases or products for **Facebook Login** and **Instagram (API setup with Facebook Login)**, plus the Pages permissions. The permissions needed are:
   `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `instagram_basic`, `instagram_content_publish`, `business_management`.
   > Keep the app in **Development mode**. That is enough for posting to *your own* Page and Instagram because you are the app's admin, so **no App Review is needed**.
4. If you added **Facebook Login**, go to its settings and add this to **Valid OAuth Redirect URIs**:
   `http://localhost:8000/auth/meta/callback`
5. Go to **App settings → Basic** and copy the **App ID** and **App Secret**.

**Connect in AutoPost** (Connections tab):
1. Paste the App ID and App Secret, then click **Save**.
2. Click **Continue with Facebook**, log in, and **tick your Page and your Instagram account** when asked. Grant every permission.
   - If your app uses *Facebook Login for Business*, create a login configuration with the permissions above. Paste its **Configuration ID** into AutoPost before connecting.
   - **Easiest fallback:** open <https://developers.facebook.com/tools/explorer>, pick your app, add the permissions above, and click **Generate Access Token**. Then paste the token under "Or paste an access token" and click **Connect with token**.
3. AutoPost shows: *Posting to Page **X** and Instagram **@y***. If you manage several Pages, pick one from the dropdown.

AutoPost exchanges your login for a **Page token that does not expire**, so you won't need to log in again. You would only reconnect if you change your Facebook password or remove the app's access.

### B. YouTube (Google)

1. Go to <https://console.cloud.google.com/> and create a project, e.g. "My AutoPost".
2. Go to **APIs & Services → Library**, search **YouTube Data API v3**, and click **Enable**.
3. Go to **APIs & Services → OAuth consent screen** (also called "Google Auth Platform"):
   - User type **External**. Fill in the app name and your email.
   - Add yourself as a **test user**.
   - Then click **Publish app** so it is "In production". Unverified is fine for personal use. You'll see a "Google hasn't verified this app" warning when you connect: click *Advanced → Go to …*.
   > ⚠️ If you leave it in **Testing**, Google expires your login every **7 days** and YouTube uploads will start failing.
4. Go to **APIs & Services → Credentials → Create credentials → OAuth client ID**:
   - Application type: **Web application**
   - Authorized redirect URI: `http://localhost:8000/auth/google/callback`
   - Copy the **Client ID** and **Client Secret**.
5. In AutoPost (Connections tab), paste them, click **Save**, then click **Continue with Google** and pick your channel's account.

> ⚠️ **Important YouTube rule:** Google makes videos uploaded through a *new, unaudited* API project **private** until the project passes a free "API compliance audit". Until then, your uploads arrive as private and you can make them public by hand in YouTube Studio. To lift this, submit the audit form: <https://support.google.com/youtube/contact/yt_api_form>. Personal-use projects usually get approved.

---

## 3. Every day: post

1. **Create post** tab → drop a video or photo (or just write text).
2. Write the caption. Hashtags work everywhere.
3. Check which platforms are ticked. For YouTube you can set a title, tags and visibility. The title defaults to the caption's first line.
4. **Now** or **Schedule** → click **Publish**.
5. The **Posts** tab shows live progress for each platform, with a **View ↗** link when a post is live. If one platform fails, the others still post; click **Retry failed** to resend only to the ones that failed.

---

## Good to know

- **Instagram Reels**: MP4/MOV, 3 seconds to 15 minutes, vertical 9:16 works best.
- **Instagram photos** must be between 4:5 (portrait) and 1.91:1 (landscape). AutoPost automatically pads other shapes with white so they're accepted.
- **Instagram captions**: 2,200 characters max, up to 30 hashtags.
- **YouTube** uses a daily API quota (10,000 units by default, and a single upload uses a big share of it), so expect only a handful of uploads per day. Check usage under *APIs & Services → Quotas* in Google Cloud.
- **Privacy**: everything stays on your PC. Tokens and secrets are in `data/settings.json` and post history is in `data/posts.db`. The app only listens on your own computer (`127.0.0.1`). Don't share the `data` folder.
- **Graph API version**: Meta retires API versions after about 2 years. If Facebook/Instagram posting ever fails with a version error, change `GRAPH_VERSION` in `autopost/meta.py` to the current one.

## Troubleshooting

| Problem | Fix |
|---|---|
| "No Instagram account is linked to this Page" | Switch Instagram to a Professional account, link it to the Page, then connect again. |
| "No Facebook Pages found" | Connect again and make sure you **tick your Page** in the Facebook dialog. |
| Facebook login says "URL blocked" / redirect error | Add `http://localhost:8000/auth/meta/callback` to Valid OAuth Redirect URIs, or use the paste-token method. |
| YouTube: "access expired or was revoked" | Publish the Google consent screen (step B3), then click **Continue with Google** again. |
| YouTube videos are private | That's the unaudited-project rule above. Submit the audit form. |
| "quota" error on YouTube | Daily limit reached. Click **Retry failed** tomorrow. |

## Project layout

```
AutoPost/
├─ start.bat            double-click to run
├─ run.py               starts the server and opens the browser
├─ autopost/
│  ├─ app.py            web server + API routes
│  ├─ worker.py         background publisher (parallel, scheduled, retries)
│  ├─ meta.py           Facebook Page + Instagram (Graph API)
│  ├─ youtube.py        YouTube Data API v3 (OAuth + resumable upload)
│  ├─ store.py          settings.json + SQLite post history
│  └─ web/              the interface (HTML/CSS/JS)
└─ data/                created on first run: your tokens, posts and media
```
