const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

const PLATFORMS = {
  youtube: { name: "YouTube", accepts: ["video"] },
  instagram: { name: "Instagram", accepts: ["image", "video"] },
  facebook: { name: "Facebook", accepts: ["image", "video", "none"] },
};
const ICONS = {
  youtube: '<svg viewBox="0 0 24 24"><path fill="currentColor" d="M9.6 15.6V8.4l6.2 3.6-6.2 3.6Z"/></svg>',
  instagram: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><rect x="3.5" y="3.5" width="17" height="17" rx="5"/><circle cx="12" cy="12" r="3.8"/><circle cx="17.3" cy="6.7" r="1.1" fill="currentColor" stroke="none"/></svg>',
  facebook: '<svg viewBox="0 0 24 24"><path fill="currentColor" d="M13.6 21v-7.7h2.6l.4-3h-3V8.4c0-.9.3-1.5 1.5-1.5h1.6V4.2c-.3 0-1.2-.1-2.3-.1-2.3 0-3.9 1.4-3.9 4v2.2H7.9v3h2.6V21h3.1Z"/></svg>',
};
const STATUS_LABEL = {
  pending: "Waiting", running: "Working", ok: "Posted", error: "Failed",
  queued: "Queued", scheduled: "Scheduled", publishing: "Publishing", done: "Published", partial: "Partly posted", failed: "Failed",
};
const VIDEO_RE = /\.(mp4|mov|m4v|webm|mkv|avi)$/i;

let status = null;            // connection info from /api/status
let mediaFile = null;         // file chosen in the composer
const switchedOff = new Set(); // platforms the user unticked
let historyTimer = null;

// ------------------------------------------------------------------ helpers

function errorText(data, code) {
  if (Array.isArray(data?.detail)) return data.detail.map((d) => d.msg).join("; ");
  return data?.detail || `Request failed (${code})`;
}

async function api(path, options = {}) {
  const res = await fetch(path, options);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(errorText(data, res.status));
  return data;
}

const postJSON = (path, body = {}) =>
  api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

function toast(msg, kind = "ok") {
  const t = $("#toast");
  t.textContent = msg;
  t.className = `toast show ${kind}`;
  clearTimeout(t._timer);
  t._timer = setTimeout(() => (t.className = "toast"), kind === "error" ? 7000 : 3500);
}

function paintIcons(root = document) {
  $$("[data-icon]", root).forEach((el) => (el.innerHTML = ICONS[el.dataset.icon]));
}

function fmtSize(bytes) {
  const units = ["B", "KB", "MB", "GB"];
  let i = 0;
  while (bytes >= 1024 && i < units.length - 1) { bytes /= 1024; i++; }
  return `${bytes.toFixed(i ? 1 : 0)} ${units[i]}`;
}

// --------------------------------------------------------------------- tabs

function showTab() {
  const wanted = location.hash.slice(1);
  const name = ["compose", "history", "settings"].includes(wanted) ? wanted : "compose";
  $$(".tab").forEach((s) => s.classList.toggle("hidden", s.id !== `tab-${name}`));
  $$(".tabs a").forEach((a) => a.classList.toggle("active", a.dataset.tab === name));
  clearTimeout(historyTimer);
  if (name === "history") loadPosts();
}

async function loadStatus() {
  status = await api("/api/status");
  renderPlatforms();
  renderSettings();
}

// ------------------------------------------------------------------ compose

function mediaType() {
  if (!mediaFile) return "none";
  return mediaFile.type.startsWith("video/") || VIDEO_RE.test(mediaFile.name) ? "video" : "image";
}

function renderPlatforms() {
  const type = mediaType();
  $("#platforms").innerHTML = Object.entries(PLATFORMS).map(([id, p]) => {
    const info = status?.platforms?.[id] || {};
    let reason = "";
    if (!info.connected) reason = "Not connected";
    else if (!p.accepts.includes(type)) reason = id === "youtube" ? "Videos only" : "Needs photo or video";
    const usable = !reason;
    return `<label class="platform ${usable ? "" : "disabled"}" title="${esc(reason)}">
      <input type="checkbox" value="${id}" ${usable && !switchedOff.has(id) ? "checked" : ""} ${usable ? "" : "disabled"}>
      <span class="icon ${id}">${ICONS[id]}</span>
      <span class="meta"><strong>${p.name}</strong><small>${esc(reason || info.account || "Connected")}</small></span>
    </label>`;
  }).join("");
  $$("#platforms input").forEach((cb) => cb.addEventListener("change", () => {
    cb.checked ? switchedOff.delete(cb.value) : switchedOff.add(cb.value);
    updateComposer();
  }));
  const anyConnected = Object.values(status?.platforms || {}).some((p) => p.connected);
  $("#setup-hint").classList.toggle("hidden", anyConnected);
  updateComposer();
}

const selected = () => $$("#platforms input:checked").map((c) => c.value);

function updateComposer() {
  const sel = selected();
  $("#yt-options").classList.toggle("hidden", !sel.includes("youtube"));

  const len = $("#caption").value.length;
  const count = $("#caption-count");
  const limited = sel.includes("instagram");
  count.textContent = limited ? `${len} / 2200` : `${len}`;
  count.parentElement.classList.toggle("over", limited && len > 2200);

  const later = $("#when-later").checked;
  $("#when-at").classList.toggle("hidden", !later);
  const btn = $("#submit");
  if (!btn.dataset.busy) {
    btn.disabled = sel.length === 0;
    btn.textContent = sel.length === 0 ? "Choose where to post" : `${later ? "Schedule" : "Publish"} to ${sel.length} platform${sel.length > 1 ? "s" : ""}`;
  }
}

function setFile(file) {
  const preview = $(".drop-preview");
  if (preview._url) URL.revokeObjectURL(preview._url);
  mediaFile = file || null;
  preview.innerHTML = "";
  if (mediaFile) {
    const url = (preview._url = URL.createObjectURL(mediaFile));
    preview.innerHTML = mediaType() === "video"
      ? `<video src="${url}" controls muted playsinline></video>`
      : `<img src="${url}" alt="Selected photo">`;
    $("#file-name").textContent = `${mediaFile.name} · ${fmtSize(mediaFile.size)}`;
  }
  $("#file").value = "";
  $("#drop").classList.toggle("has-file", !!mediaFile);
  $(".drop-empty").classList.toggle("hidden", !!mediaFile);
  preview.classList.toggle("hidden", !mediaFile);
  $("#file-row").classList.toggle("hidden", !mediaFile);
  renderPlatforms();
}

function upload(url, formData, onPercent) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", url);
    xhr.upload.onprogress = (e) => e.lengthComputable && onPercent(Math.round((e.loaded * 100) / e.total));
    xhr.onload = () => {
      let data = {};
      try { data = JSON.parse(xhr.responseText); } catch { /* not JSON */ }
      xhr.status < 300 ? resolve(data) : reject(new Error(errorText(data, xhr.status)));
    };
    xhr.onerror = () => reject(new Error("Could not reach AutoPost. Is it still running?"));
    xhr.send(formData);
  });
}

async function submitPost(e) {
  e.preventDefault();
  const errorEl = $("#form-error");
  errorEl.textContent = "";
  const caption = $("#caption").value.trim();
  if (!mediaFile && !caption) return (errorEl.textContent = "Add a photo, a video or some text.");

  const fd = new FormData();
  if (mediaFile) fd.append("file", mediaFile);
  fd.append("platforms", selected().join(","));
  fd.append("caption", caption);
  fd.append("title", $("#yt-title").value.trim());
  fd.append("tags", $("#yt-tags").value.trim());
  fd.append("privacy", $("#yt-privacy").value);

  const later = $("#when-later").checked;
  if (later) {
    const value = $("#when-at").value;
    if (!value) return (errorEl.textContent = "Pick a date and time to schedule.");
    const when = new Date(value);
    if (when <= new Date()) return (errorEl.textContent = "The scheduled time is in the past.");
    fd.append("scheduled_at", when.toISOString());
  }

  const btn = $("#submit");
  btn.dataset.busy = "1";
  btn.disabled = true;
  btn.textContent = "Uploading…";
  try {
    await upload("/api/posts", fd, (pct) => (btn.textContent = pct < 100 ? `Uploading ${pct}%` : "Starting…"));
    resetComposer();
    toast(later ? "Scheduled. It will post automatically while AutoPost is running." : "Publishing started.");
    location.hash = "#history";
  } catch (err) {
    errorEl.textContent = err.message;
  } finally {
    delete btn.dataset.busy;
    updateComposer();
  }
}

function resetComposer() {
  $("#caption").value = "";
  $("#yt-title").value = "";
  $("#yt-tags").value = "";
  $("#when-at").value = "";
  $("input[name=when][value=now]").checked = true;
  setFile(null);
}

// -------------------------------------------------------------------- posts

async function loadPosts() {
  clearTimeout(historyTimer);
  let posts;
  try {
    posts = await api("/api/posts");
  } catch (err) {
    $("#posts").innerHTML = `<div class="empty-state">${esc(err.message)}</div>`;
    return;
  }
  $("#posts").innerHTML = posts.length
    ? posts.map(postCard).join("")
    : `<div class="empty-state card">Nothing posted yet. <a href="#compose">Create your first post</a>.</div>`;

  if (location.hash !== "#history") return;
  const busy = posts.some((p) => p.status === "publishing" || (p.status === "queued" && !p.scheduled));
  const waiting = posts.some((p) => p.scheduled);
  if (busy || waiting) historyTimer = setTimeout(loadPosts, busy ? 2000 : 15000);
}

function postCard(p) {
  const state = p.scheduled ? "scheduled" : p.status;
  const thumb = p.media_type === "image" ? `<img src="/media/${p.id}" alt="" loading="lazy">`
    : p.media_type === "video" ? `<video src="/media/${p.id}#t=0.5" preload="metadata" muted></video>`
    : "Aa";
  const when = new Date(p.scheduled ? p.scheduled_at : p.created_at).toLocaleString();
  const rows = Object.entries(p.results).map(([id, r]) => {
    const detail = r.error || (r.status === "ok" ? "" : r.detail) || "";
    return `<li class="result">
      <span class="icon sm ${id}">${ICONS[id]}</span>
      <span class="pname">${PLATFORMS[id]?.name || id}</span>
      <span class="pill ${r.status}">${STATUS_LABEL[r.status] || r.status}</span>
      <span class="detail ${r.error ? "err" : ""}">${esc(detail)}</span>
      ${r.url ? `<a href="${esc(r.url)}" target="_blank" rel="noopener">View ↗</a>` : "<span></span>"}
    </li>`;
  }).join("");

  const actions = [];
  if (p.scheduled) actions.push(`<button data-act="now" data-id="${p.id}">Publish now</button>`);
  if (["failed", "partial"].includes(p.status)) actions.push(`<button data-act="retry" data-id="${p.id}">Retry failed</button>`);
  if (p.status !== "publishing") actions.push(`<button class="danger" data-act="delete" data-id="${p.id}">Delete</button>`);

  return `<article class="card post">
    <div class="thumb">${thumb}</div>
    <div>
      <div class="post-head">
        <span class="pill ${state}">${STATUS_LABEL[state] || state}</span>
        <span class="post-time">${p.scheduled ? "Scheduled for " : ""}${esc(when)}</span>
      </div>
      <p class="post-caption ${p.caption ? "" : "empty"}">${esc(p.caption || p.title || p.media_name || "No caption")}</p>
      <ul class="results">${rows}</ul>
      ${actions.length ? `<div class="post-actions">${actions.join("")}</div>` : ""}
    </div>
  </article>`;
}

async function postAction(e) {
  const btn = e.target.closest("button[data-act]");
  if (!btn) return;
  const { act, id } = btn.dataset;
  if (act === "delete" && !confirm("Delete this post from AutoPost? (It stays on the platforms it was posted to.)")) return;
  btn.disabled = true;
  try {
    if (act === "delete") await api(`/api/posts/${id}`, { method: "DELETE" });
    else await postJSON(`/api/posts/${id}/${act}`);
  } catch (err) {
    toast(err.message, "error");
  }
  loadPosts();
}

// -------------------------------------------------------------- connections

function renderSettings() {
  const { meta, google, platforms } = status;
  $("#meta-app-id").value = meta.app_id;
  $("#meta-config-id").value = meta.config_id;
  $("#meta-app-secret").placeholder = meta.has_secret ? "Saved — leave blank to keep" : "";
  $("#meta-redirect").textContent = meta.redirect_uri;
  $("#google-client-id").value = google.client_id;
  $("#google-client-secret").placeholder = google.has_secret ? "Saved — leave blank to keep" : "";
  $("#google-redirect").textContent = google.redirect_uri;

  // Meta
  const fb = platforms.facebook, ig = platforms.instagram;
  const metaOn = fb.connected;
  setPill("#meta-pill", metaOn);
  const metaInfo = $("#meta-connected");
  metaInfo.classList.toggle("hidden", !metaOn);
  metaInfo.classList.toggle("warn", metaOn && !ig.connected);
  metaInfo.innerHTML = metaOn
    ? `Posting to Page <strong>${esc(fb.account)}</strong>` + (ig.connected
      ? ` and Instagram <strong>${esc(ig.account)}</strong>.`
      : `. <br>No Instagram account is linked to this Page — link an Instagram Professional account to the Page, then connect again.`)
    : "";
  $("#meta-connect").disabled = !(meta.app_id && meta.has_secret);
  $("#meta-token-connect").disabled = !(meta.app_id && meta.has_secret);
  $("#meta-disconnect").classList.toggle("hidden", !metaOn);
  $("#meta-page-step").classList.toggle("hidden", meta.pages.length < 2);
  $("#meta-page").innerHTML = meta.pages.map((p) =>
    `<option value="${esc(p.id)}" ${p.id === meta.page_id ? "selected" : ""}>${esc(p.name)}${p.ig_username ? ` (Instagram @${esc(p.ig_username)})` : " (no Instagram)"}</option>`
  ).join("");

  // Google
  const yt = platforms.youtube;
  setPill("#google-pill", yt.connected);
  const gInfo = $("#google-connected");
  gInfo.classList.toggle("hidden", !yt.connected);
  gInfo.innerHTML = yt.connected ? `Uploading to channel <strong>${esc(yt.account)}</strong>.` : "";
  $("#google-connect").disabled = !(google.client_id && google.has_secret);
  $("#google-disconnect").classList.toggle("hidden", !yt.connected);
}

function setPill(sel, on) {
  const pill = $(sel);
  pill.className = `pill ${on ? "ok" : ""}`;
  pill.textContent = on ? "Connected" : "Not connected";
}

async function act(button, fn, successMsg) {
  button.disabled = true;
  try {
    await fn();
    if (successMsg) toast(successMsg);
  } catch (err) {
    toast(err.message, "error");
  } finally {
    button.disabled = false;
    await loadStatus().catch(() => {});
  }
}

function wireSettings() {
  $("#meta-save").onclick = (e) => act(e.target, async () => {
    await postJSON("/api/settings/meta", {
      app_id: $("#meta-app-id").value, app_secret: $("#meta-app-secret").value, config_id: $("#meta-config-id").value,
    });
    $("#meta-app-secret").value = "";
  }, "Meta app details saved.");

  $("#google-save").onclick = (e) => act(e.target, async () => {
    await postJSON("/api/settings/google", {
      client_id: $("#google-client-id").value, client_secret: $("#google-client-secret").value,
    });
    $("#google-client-secret").value = "";
  }, "Google client details saved.");

  $("#meta-connect").onclick = () => (location.href = "/auth/meta/start");
  $("#google-connect").onclick = () => (location.href = "/auth/google/start");

  $("#meta-token-connect").onclick = (e) => act(e.target, async () => {
    const token = $("#meta-token").value.trim();
    if (!token) throw new Error("Paste an access token first.");
    await postJSON("/api/meta/token", { token });
    $("#meta-token").value = "";
  }, "Facebook connected.");

  $("#meta-page").onchange = (e) => act(e.target, () => postJSON("/api/meta/page", { page_id: e.target.value }), "Page switched.");

  $("#meta-disconnect").onclick = (e) => confirm("Disconnect Facebook & Instagram?") &&
    act(e.target, () => postJSON("/api/meta/disconnect"), "Disconnected.");
  $("#google-disconnect").onclick = (e) => confirm("Disconnect YouTube?") &&
    act(e.target, () => postJSON("/api/google/disconnect"), "Disconnected.");

  $$("[data-copy]").forEach((b) => (b.onclick = async () => {
    await navigator.clipboard.writeText($(`#${b.dataset.copy}`).textContent);
    toast("Copied.");
  }));
}

// --------------------------------------------------------------------- init

function wireComposer() {
  const drop = $("#drop");
  const input = $("#file");
  drop.addEventListener("click", () => !mediaFile && input.click());
  drop.addEventListener("keydown", (e) => (e.key === "Enter" || e.key === " ") && !mediaFile && (e.preventDefault(), input.click()));
  input.addEventListener("change", () => input.files[0] && setFile(input.files[0]));
  ["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, () => drop.classList.remove("over")));
  drop.addEventListener("drop", (e) => {
    e.preventDefault();
    const file = e.dataTransfer.files[0];
    if (file && (file.type.startsWith("image/") || file.type.startsWith("video/") || VIDEO_RE.test(file.name))) setFile(file);
    else toast("Drop a photo or video file.", "error");
  });
  $("#clear-file").addEventListener("click", () => setFile(null));
  $("#caption").addEventListener("input", updateComposer);
  $$("input[name=when]").forEach((r) => r.addEventListener("change", updateComposer));
  $("#compose").addEventListener("submit", submitPost);
  $("#posts").addEventListener("click", postAction);
}

function showRedirectMessage() {
  const q = new URLSearchParams(location.search);
  if (q.get("ok")) toast(q.get("ok"));
  if (q.get("error")) toast(q.get("error"), "error");
  if (q.toString()) history.replaceState(null, "", location.pathname + location.hash);
}

paintIcons();
wireComposer();
wireSettings();
window.addEventListener("hashchange", showTab);
showTab();
showRedirectMessage();
loadStatus().catch((err) => toast(err.message, "error"));
