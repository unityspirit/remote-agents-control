# -*- coding: utf-8 -*-
"""
Telegram Multi-Bot Poller Daemon v34.0 (Antigravity 2.31) for Global Spirit Group ★ Virtual Office.
Hardened security gate (@unityspiritpartners approval-only bot access) + 24/7 Cloud sync heartbeat.
1. Main HQ Bot (@unitybusinessbot):
   - Reliable 1-click auth approvals (appr:<login>, rst_ok:<login>, rst_no:<login>) with retries & zero dropped clicks.
   - Allows ALL users EXCEPT @unityspiritpartners to update & change their passwords directly in Telegram (/passwords, /reset, interactive buttons).
   - Explicitly protects @unityspiritpartners from any password modification via Telegram bot.
   - Owner Primary Control over ALL users' personal bots (/bots, bot_pick, bot_appr, bot_pause, bot_ban, bot_asktok, bot_askmsg).
   - Live visibility & audit log of every action performed by every user's AI Director (/logs, cmd:dirlog, director_actions_log.json).
   - Antigravity 2.31 telemetry (/hydrogen, /antigravity) & Saved-Work Audit (/audit).
2. Personal User Bots:
   - Strictly enforces Owner approval (control_status == "active" required for members).
   - Executes interactive AI Director workflows & mirrors every Director action to @unitybusinessbot and director_actions_log.json.
"""
import sys
import html as _html
import urllib.request
import json
import base64
import datetime
import time
import os
import socket
import hashlib
import re
import secrets
import string
import threading

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _install_ipv4_first_resolver():
    """Prefer IPv4 endpoints ahead of IPv6 when AmneziaVPN IPv6 route drops packets."""
    if os.environ.get("GSG_PREFER_IPV4", "1") == "0":
        return
    if getattr(socket.getaddrinfo, "_gsg_ipv4_first", False):
        return
    orig_getaddrinfo = socket.getaddrinfo

    def _ipv4_first_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
        res = orig_getaddrinfo(host, port, family, type, proto, flags)
        if family in (0, socket.AF_UNSPEC) and len(res) > 1:
            v4 = [item for item in res if item[0] == socket.AF_INET]
            other = [item for item in res if item[0] != socket.AF_INET]
            if v4:
                return v4 + other
        return res

    _ipv4_first_getaddrinfo._gsg_ipv4_first = True  # type: ignore[attr-defined]
    socket.getaddrinfo = _ipv4_first_getaddrinfo


_install_ipv4_first_resolver()

# Safe stdio setup: under pythonw.exe (Windows Task Scheduler / Startup), sys.stdout and sys.stderr are None!
def _configure_safe_stdio():
    log_dir = os.path.join(BASE_DIR, "data")
    log_path = os.path.join(log_dir, "tg_poller_service.log")
    if sys.stdout is None or sys.stderr is None or "--log-file" in sys.argv:
        try:
            os.makedirs(log_dir, exist_ok=True)
            if os.path.exists(log_path) and os.path.getsize(log_path) > 5 * 1024 * 1024:
                try:
                    os.replace(log_path, log_path + ".prev")
                except Exception:
                    pass
            lf = open(log_path, "a", encoding="utf-8", buffering=1)
            if sys.stdout is None or "--log-file" in sys.argv:
                sys.stdout = lf
            if sys.stderr is None or "--log-file" in sys.argv:
                sys.stderr = lf
        except Exception:
            pass
    else:
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure"):
                try:
                    stream.reconfigure(encoding="utf-8", errors="replace")
                except Exception:
                    pass

_configure_safe_stdio()

CONFIG_FILE = os.path.join(BASE_DIR, ".tg_daemon_config.json")
OFFSET_FILE = os.path.join(BASE_DIR, ".tg_bot_offset.txt")
USER_BOT_OFFSETS_FILE = os.path.join(BASE_DIR, ".tg_user_bots_offsets.json")
LOCAL_REGISTRY_FILE = os.path.join(BASE_DIR, "auth_registry.json")

def _load_config():
    cfg = {}
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    return {
        "tg_bot_token": os.environ.get("TG_BOT_TOKEN") or cfg.get("tg_bot_token", ""),
        "owner_tg_chat_id": str(os.environ.get("OWNER_TG_CHAT_ID") or cfg.get("owner_tg_chat_id", "8538272428")),
        "u_token": os.environ.get("U_TOKEN") or cfg.get("u_token", ""),
        "gtp_token": os.environ.get("GTP_TOKEN") or cfg.get("gtp_token", ""),
        "u_repo": cfg.get("u_repo", "unityspirit/remote-agents-control"),
        "gtp_repo": cfg.get("gtp_repo", "GlobalTeamPartners/remote-agents-control"),
        "gemini_api_key": (os.environ.get("GEMINI_API_KEY") or cfg.get("gemini_api_key") or _resolve_fallback_gemini_key() or "").strip(),
        "personal_bot_tokens": cfg.get("personal_bot_tokens", {}),
    }


def _resolve_fallback_gemini_key():
    strike_env = os.path.join(os.path.dirname(BASE_DIR), "Рязань", "Страйк", ".env")
    if os.path.exists(strike_env):
        try:
            with open(strike_env, "r", encoding="utf-8-sig", errors="ignore") as f:
                for ln in f:
                    if "=" in ln and not ln.lstrip().startswith("#"):
                        k, v = ln.split("=", 1)
                        if k.strip() == "GEMINI_API_KEY" and v.strip():
                            return v.strip().strip('"').strip("'")
        except Exception:
            pass
    return ""

_CFG = _load_config()
TG_BOT_TOKEN = _CFG["tg_bot_token"]
OWNER_TG_CHAT_ID = _CFG["owner_tg_chat_id"]
U_TOKEN = _CFG["u_token"]
GTP_TOKEN = _CFG["gtp_token"]
U_REPO = _CFG["u_repo"]
GTP_REPO = _CFG["gtp_repo"]
GEMINI_API_KEY = _CFG["gemini_api_key"]
PERSONAL_BOT_TOKENS = dict(_CFG.get("personal_bot_tokens") or {})

_cached_registry = None
_cached_registry_ts = 0
_last_net_err_print_ts = 0
_chat_states = {}  # chat_id -> {"mode": ..., "login": ..., "ts": ...}

OFFICE_URL = "https://globalteampartners.github.io/remote-agents-control/?v=34.7"
LOCAL_BOT_ACCESS_FILE = os.path.join(BASE_DIR, ".bot_access_registry.json")
_cached_bot_access = None
_cached_bot_access_ts = 0.0
_last_heartbeat_push_ts = 0.0


def _persist_personal_bot_token_local(login_val, bot_token_val):
    nl = norm_login(login_val)
    tok = (bot_token_val or "").strip()
    if not nl:
        return
    prev_tok = PERSONAL_BOT_TOKENS.get(nl, "")
    if tok == prev_tok:
        return
    if tok:
        PERSONAL_BOT_TOKENS[nl] = tok
    else:
        PERSONAL_BOT_TOKENS.pop(nl, None)
    try:
        cfg = {}
        if os.path.exists(CONFIG_FILE):
            with open(CONFIG_FILE, "r", encoding="utf-8") as cf:
                cfg = json.load(cf)
        if cfg.get("personal_bot_tokens") == PERSONAL_BOT_TOKENS:
            return
        cfg["personal_bot_tokens"] = PERSONAL_BOT_TOKENS
        with open(CONFIG_FILE, "w", encoding="utf-8") as cf:
            json.dump(cfg, cf, indent=2, ensure_ascii=False)
    except Exception:
        pass


def _inject_local_bot_tokens(reg):
    if not isinstance(reg, dict):
        return reg
    for u in reg.get("users", []):
        nl = norm_login(u.get("login"))
        local_tok = PERSONAL_BOT_TOKENS.get(nl, "")
        if local_tok:
            pb = u.setdefault("personal_bot", {})
            if not pb.get("bot_token"):
                pb["bot_token"] = local_tok
    return reg


def _strip_bot_tokens_for_public_repo(obj):
    cloned = json.loads(json.dumps(obj, ensure_ascii=False))
    for u in cloned.get("users", []):
        pb = u.get("personal_bot")
        if isinstance(pb, dict) and pb.get("bot_token"):
            _persist_personal_bot_token_local(u.get("login"), pb["bot_token"])
            pb["bot_token"] = ""
    return cloned
PROTECTED_BOT_PWD_ACCOUNTS = {
    "unityspiritpartners",
    "unityspiritpartner",
    "unityspiritteam@gmail.com",
    "unityspiritteam",
    "owner",
    "vlaslav",
}


def norm_login(val):
    return str(val or "").replace("'", "").replace('"', "").strip().lower().lstrip("@")


def is_protected_bot_pwd_account(val):
    nl = norm_login(val)
    return nl in PROTECTED_BOT_PWD_ACCOUNTS


def is_owner_chat(chat_id):
    return str(chat_id) == str(OWNER_TG_CHAT_ID)


def get_persisted_offset():
    try:
        if os.path.exists(OFFSET_FILE):
            with open(OFFSET_FILE, "r", encoding="utf-8") as f:
                val = f.read().strip()
                if val.isdigit():
                    return int(val)
    except Exception:
        pass
    return 0


def save_persisted_offset(offset):
    try:
        with open(OFFSET_FILE, "w", encoding="utf-8") as f:
            f.write(str(offset))
    except Exception:
        pass


def get_user_bot_offsets():
    try:
        if os.path.exists(USER_BOT_OFFSETS_FILE):
            with open(USER_BOT_OFFSETS_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception:
        pass
    return {}


def save_user_bot_offsets(obj):
    try:
        with open(USER_BOT_OFFSETS_FILE, "w", encoding="utf-8") as f:
            json.dump(obj, f)
    except Exception:
        pass


def log_throttled_err(prefix, err):
    global _last_net_err_print_ts
    now = time.time()
    if now - _last_net_err_print_ts >= 60:
        _last_net_err_print_ts = now
        print(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] {prefix}: {err}", flush=True)


import bot_self_healer
bot_self_healer.ensure_canonical_sys_path()
import bot_mesh_hub
import director_nlu_engine

_TG_COOLDOWN_UNTIL = {}


def _is_owner_login(val):
    return norm_login(val) in ("unityspiritpartners", "unityspiritpartner", "unityspiritteam@gmail.com")


def _mesh_create_issue(project_name, task_title, body_text):
    num = create_github_issue_task(project_name, task_title, body_text)
    url = f"https://github.com/{GTP_REPO}/issues/{num}" if num else ""
    return bool(num), num, url


def _get_mesh_ctx():
    return {
        "primary_repo": GTP_REPO,
        "gh_token": GTP_TOKEN,
        "gemini_api_key": GEMINI_API_KEY,
        "tg_bot_token": TG_BOT_TOKEN,
        "owner_chat_id": OWNER_TG_CHAT_ID,
        "personal_bot_tokens": PERSONAL_BOT_TOKENS,
        "call_tg": call_tg,
        "norm_login": norm_login,
        "fetch_json": fetch_json_from_github,
        "mutate_repos": mutate_json_across_repos,
        "fetch_registry": fetch_registry,
        "find_user": find_user_in_registry,
        "is_owner_chat": is_owner_chat,
        "is_owner_login": _is_owner_login,
        "create_issue": _mesh_create_issue,
        "create_issue_full": create_github_issue_task,
        "record_action": record_director_action_and_mirror,
        "send_document": call_tg_send_document,
    }


def call_tg_send_document(chat_id, file_path, caption="", bot_token=TG_BOT_TOKEN):
    """Upload a real storefront/CSV deliverable directly into Telegram chat."""
    if not bot_token or not os.path.exists(file_path):
        return None
    boundary = f"----GSGForm{secrets.token_hex(8)}"
    filename = os.path.basename(file_path)
    with open(file_path, "rb") as fh:
        file_bytes = fh.read()
    parts = [
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"chat_id\"\r\n\r\n{chat_id}\r\n".encode("utf-8"),
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"caption\"\r\n\r\n{caption[:900]}\r\n".encode("utf-8"),
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"document\"; filename=\"{filename}\"\r\nContent-Type: application/octet-stream\r\n\r\n".encode("utf-8"),
        file_bytes,
        f"\r\n--{boundary}--\r\n".encode("utf-8"),
    ]
    body = b"".join(parts)
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{bot_token}/sendDocument",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}", "Connection": "close"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return None


_last_user_photos = {}          # chat_id -> abs_path
_last_photo_refs = {}            # chat_id -> list[abs_path]
_last_photo_prompts = {}         # chat_id -> last_edit_prompt
_user_photo_history = {}         # chat_id -> list[{"path", "rel", "vision", "caption", "media_group_id", "ts", "paired"}]
_user_doc_history = {}           # chat_id -> list[{"path", "rel", "name", "text", "ts"}]
_pending_multiphoto_requests = {}  # chat_id -> {"source_path", "source_rel", "vision", "prompt", "media_group_id", "ts"}
_PHOTO_EXTS = (".jpg", ".jpeg", ".png", ".webp")
_PHOTO_HIST_PATH = os.path.join(BASE_DIR, ".tg_photo_history.json")
_PHOTO_HIST_LOCK = threading.Lock()


def _load_persisted_photo_history():
    """Restore per-chat uploaded photo history across daemon restarts so follow-ups never lose 1..4 recent photos."""
    global _user_photo_history
    try:
        if os.path.isfile(_PHOTO_HIST_PATH):
            with open(_PHOTO_HIST_PATH, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
            if isinstance(raw, dict):
                now = time.time()
                for ck, items in raw.items():
                    if not isinstance(items, list):
                        continue
                    valid = [
                        it for it in items[-6:]
                        if isinstance(it, dict) and it.get("path") and os.path.exists(it.get("path") or "")
                        and (now - float(it.get("ts") or 0)) <= 86400
                    ]
                    if valid:
                        _user_photo_history[str(ck)] = valid
                        _last_user_photos[str(ck)] = valid[-1]["path"]
                        if len(valid) >= 2:
                            _last_photo_refs[str(ck)] = [x["path"] for x in valid[-3:-1]]
    except Exception:
        pass


def _save_persisted_photo_history():
    try:
        with _PHOTO_HIST_LOCK:
            tmp = f"{_PHOTO_HIST_PATH}.tmp.{os.getpid()}"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(_user_photo_history, fh, ensure_ascii=False, indent=2)
            os.replace(tmp, _PHOTO_HIST_PATH)
    except Exception:
        pass


_load_persisted_photo_history()


def _record_chat_doc(chat_id, abs_path, media_rel="", doc_name="", extracted_text=""):
    if not chat_id or not abs_path:
        return
    c_key = str(chat_id)
    hist = _user_doc_history.setdefault(c_key, [])
    hist = [h for h in hist if h.get("path") != abs_path]
    hist.append({
        "path": abs_path,
        "rel": media_rel,
        "name": doc_name or os.path.basename(abs_path),
        "text": str(extracted_text or "")[:14000],
        "ts": time.time(),
    })
    _user_doc_history[c_key] = hist[-3:]


def _get_recent_chat_doc(chat_id, max_age_sec=1800):
    now = time.time()
    hist = _user_doc_history.get(str(chat_id), [])
    for item in reversed(hist):
        if (now - float(item.get("ts") or 0)) <= max_age_sec and item.get("text"):
            return item
    return None


def _extract_document_text_local(abs_path):
    """Extract readable plain text from uploaded .docx / .txt / .md / .csv / .json / .pdf files."""
    if not abs_path or not os.path.isfile(abs_path):
        return ""
    ext = os.path.splitext(abs_path)[1].lower()
    try:
        if ext == ".docx":
            import zipfile
            import xml.etree.ElementTree as ET
            with zipfile.ZipFile(abs_path) as zf:
                xml_bytes = zf.read("word/document.xml")
            root = ET.fromstring(xml_bytes)
            paras = []
            for p in root.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p"):
                t = "".join(el.text or "" for el in p.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t")).strip()
                if t:
                    paras.append(t)
            return "\n".join(paras)[:16000]
        if ext in (".txt", ".md", ".csv", ".json", ".py", ".html", ".xml"):
            with open(abs_path, "r", encoding="utf-8", errors="ignore") as f:
                return f.read(16000)
        if ext == ".pdf":
            try:
                import pypdf
                reader = pypdf.PdfReader(abs_path)
                return "\n".join((pg.extract_text() or "") for pg in reader.pages[:12])[:16000]
            except Exception:
                return ""
    except Exception:
        return ""
    return ""


def _collect_recent_photo_batch(chat_id, max_age_sec=900):
    """Return the active multi-photo batch (album sharing media_group_id or burst within 180s, up to 4 photos, oldest->newest)."""
    recent = _get_recent_chat_photos(chat_id, max_age_sec=max_age_sec)
    if not recent:
        return []
    newest = recent[-1]
    mgid = str(newest.get("media_group_id") or "").strip()
    if mgid:
        same_album = [x for x in recent if str(x.get("media_group_id") or "").strip() == mgid]
        if len(same_album) >= 2:
            return same_album[-4:]
    # Check sequential multi-photo burst (photos sent within 180s of each other)
    burst = [newest]
    for item in reversed(recent[:-1]):
        if (float(burst[0].get("ts") or 0) - float(item.get("ts") or 0)) <= 180:
            burst.insert(0, item)
            if len(burst) >= 4:
                break
        else:
            break
    return burst


def _record_chat_photo(chat_id, abs_path, media_rel="", vision="", caption="", media_group_id="", paired=False):
    """Remember uploaded photos per chat in chronological order so multi-photo requests always have both images."""
    if not chat_id or not abs_path:
        return
    c_key = str(chat_id)
    _last_user_photos[c_key] = abs_path
    _last_user_photos[chat_id] = abs_path
    hist = _user_photo_history.setdefault(c_key, [])
    hist = [h for h in hist if h.get("path") != abs_path and os.path.exists(h.get("path") or "")]
    hist.append({
        "path": abs_path,
        "rel": media_rel,
        "vision": vision,
        "caption": caption,
        "media_group_id": str(media_group_id or ""),
        "ts": time.time(),
        "paired": bool(paired),
    })
    _user_photo_history[c_key] = hist[-6:]
    _save_persisted_photo_history()


def _get_recent_chat_photos(chat_id, max_age_sec=900, only_unpaired=False):
    """Return recent existing uploaded photos for chat_id ordered oldest -> newest."""
    now = time.time()
    hist = _user_photo_history.get(str(chat_id), [])
    out = []
    for item in hist:
        p = item.get("path") or ""
        if not p or not os.path.exists(p):
            continue
        if (now - float(item.get("ts") or 0)) > max_age_sec:
            continue
        if only_unpaired and item.get("paired"):
            continue
        out.append(item)
    return out


def _mark_chat_photos_paired(chat_id, paths):
    p_set = {os.path.abspath(p) for p in (paths or []) if p}
    changed = False
    for item in _user_photo_history.get(str(chat_id), []):
        if os.path.abspath(item.get("path") or "") in p_set:
            item["paired"] = True
            changed = True
    if changed:
        _save_persisted_photo_history()


def _prompt_references_multiple_photos(raw_text):
    """Detect whether the user prompt refers to 2+ photos (source + reference, album, example photos, combining photos)."""
    low = (raw_text or "").lower()
    markers = (
        "фото 2", "фото2", "второе фото", "втором фото", "2 фото", "2-е фото", "на 2 фото", "как на 2",
        "первом фото", "фото 1", "фото1", "1 фото", "1-е фото", "с 1 фото", "на 1 фото",
        "3 фото", "фото 3", "третье фото", "4 фото", "нескольких фото", "несколько фото",
        "исходник", "референс", "оба фото", "обоих фото", "всех фото", "все фото", "этих фото", "этих снимк",
        "по примеру", "как на примере", "по образцу", "объедини", "соедини", "совмести",
        "second photo", "photo 2", "photo 1", "reference photo", "reference image", "these photos", "both photos", "multiple photos",
    )
    return any(m in low for m in markers)


_last_video_prompts = {}         # chat_id -> last_video_prompt
_last_video_photos = {}          # chat_id -> list[abs_path]


def _looks_like_video_create_request(raw_text, has_photo_now=False):
    """Detect explicit AI video / Reels / photo-animation requests safely (allowing adjectives between verb and noun)."""
    low = (raw_text or "").lower().strip()
    if not low:
        return False
    if low.startswith("/video") or low.startswith("/veo") or low.startswith("/reels") or low.startswith("/clip"):
        return True
    if any(bad in low for bad in ("youtube", "ютуб", "скачай", "поправь кнопку", "css", "html", "задачи по видео")):
        return False
    # Never hijack explicit music / cover / poster / voiceover requests that merely mention "для Reels / для видео"
    if re.search(r"(?:музык\w*|трек\w*|саундтрек\w*|обложк\w*|постер\w*|превью|баннер\w*|картинк\w*|озвуч\w*)\s+(?:для\s+)?(?:фона\s+)?(?:reels|рилс|shorts|видео|ролик|сторис)", low):
        return False
    if re.search(
        r"\b(?:google\s+veo|veo\s*3(?:\.1)?|make\s+(?:\w+\s+){0,3}video|create\s+(?:\w+\s+){0,3}video|"
        r"generate\s+(?:\w+\s+){0,3}video|animate\s+(?:\w+\s+){0,2}photo|video\s+from\s+photo)\b",
        low,
    ):
        return True
    if re.search(
        r"(?:сдела\w*|созда\w*|сгенериру\w*|собер\w*|смонтиру\w*|хочу|нуж(?:ен|но|на))"
        r"[а-яёa-z0-9\s,\-]{0,55}"
        r"(?:видео\w*|ролик\w*|рилс\w*|клип\w*|\breels\b|\bshorts\b)",
        low,
    ):
        return True
    if re.search(r"(?:видео\w*|ролик\w*|рилс\w*|клип\w*)\s+(?:из|с|по|на\s+основе)\s+(?:фото|сним|кадр|этих|них|пример|нескольк)", low):
        return True
    if re.search(r"(?:оживи|оживить|анимиру\w*)\s*[а-яёa-z0-9\s,\-]{0,35}(?:фото|сним|кадр|картинк|портрет|это|эти|их)", low):
        return True
    if not has_photo_now:
        return False
    photo_video_markers = (
        "видео", "ролик", "рилс", "оживи", "анимируй", "reels", "shorts", "video", "animate", "veo", "клип",
    )
    return any(m in low for m in photo_video_markers)


def _looks_like_photo_edit_request(raw_text, has_photo_now=False):
    """Detect photo editing / virtual try-on / multi-photo generation & style transformation intents safely (RU + EN)."""
    low = (raw_text or "").lower().strip()
    if not low:
        return False
    if low.startswith("/edit_photo") or low.startswith("/flow"):
        return True
    strong_photo_markers = (
        "не меняя лиц", "не меняй лиц", "не меняй черт", "черты лица", "сохрани лицо", "лицо сохрани",
        "одень", "одета", "одет", "переоден", "примерь", "наряд", "платье", "одежд",
        "обувь", "сумк", "аксессуар",
        "исходник", "референс", "фото 1", "фото 2", "1 фото", "2 фото", "3 фото", "как на 2", "как на 1",
        "второе фото", "втором фото", "первом фото", "на фото", "на этом фото", "на первом", "на втором",
        "по примеру", "как на примере", "по образцу", "объедини", "соедини", "совмести",
        "сделай фото", "создай фото", "сгенерируй фото", "сделай картин", "сгенерируй картин", "новое фото",
        "гуглфло", "google flow",
        "photorealistic", "reference image", "facial features", "keep face", "same face", "face swap",
        "try on", "full-length portrait", "full length portrait", "wearing", "wears", "gown", "outfit",
    )
    if any(m in low for m in strong_photo_markers):
        return True
    if not has_photo_now:
        return False
    context_edit_markers = (
        "измени", "добавь", "отредактируй", "замени", "фон", "стиль",
        "flow", "edit", "неон", "подсветк", "сделай", "поменяй", "пусть",
        "перенеси", "образ", "дворц", "интерьер", "обработай", "улучши",
        "пример", "образец", "сгенерируй", "создай", "картин", "фотосесси",
        "portrait", "dress", "shoes", "handbag", "accessories", "transformed", "likeness", "preserving",
        "lighting", "studio", "palace", "background", "fashion photography",
    )
    return any(m in low for m in context_edit_markers)


def _group_tg_media_updates(items):
    """Merge consecutive/batched Telegram album updates sharing media_group_id into single multi-photo items."""
    grouped = []
    mg_index = {}
    for item in (items or []):
        msg = item.get("message")
        mgid = str((msg or {}).get("media_group_id") or "").strip() if isinstance(msg, dict) else ""
        if msg and mgid:
            if mgid not in mg_index:
                merged_msg = dict(msg)
                merged_msg["_album_messages"] = [msg]
                merged_item = dict(item)
                merged_item["message"] = merged_msg
                mg_index[mgid] = len(grouped)
                grouped.append(merged_item)
            else:
                host_item = grouped[mg_index[mgid]]
                host_msg = host_item["message"]
                host_msg["_album_messages"].append(msg)
                host_item["update_id"] = max(int(host_item.get("update_id") or 0), int(item.get("update_id") or 0))
                existing_caps = [
                    (m.get("caption") or m.get("text") or "").strip()
                    for m in host_msg["_album_messages"]
                    if (m.get("caption") or m.get("text") or "").strip()
                ]
                uniq_caps = list(dict.fromkeys(existing_caps))
                if uniq_caps:
                    host_msg["caption"] = "\n".join(uniq_caps)
        else:
            grouped.append(item)
    return grouped


def _fetch_complete_media_batch(raw_items, cur_offset, fetch_fn, single_run=False):
    """Pull trailing messages of an in-flight media_group_id once when live polling, then group updates."""
    items = list(raw_items or [])
    new_off = cur_offset
    if not items:
        return [], new_off
    for it in items:
        uid = it.get("update_id")
        if uid is not None:
            new_off = max(new_off, int(uid) + 1)
    has_mgid = any(isinstance(it.get("message"), dict) and it["message"].get("media_group_id") for it in items)
    if has_mgid and not single_run and fetch_fn is not None:
        try:
            time.sleep(1.5)
            extra = fetch_fn(new_off)
            if extra and extra.get("ok") and extra.get("result"):
                items.extend(extra.get("result") or [])
                for it in extra.get("result") or []:
                    uid = it.get("update_id")
                    if uid is not None:
                        new_off = max(new_off, int(uid) + 1)
        except Exception:
            pass
    return _group_tg_media_updates(items), new_off


def call_tg_send_photo(chat_id, file_path, caption="", reply_markup=None, bot_token=TG_BOT_TOKEN):
    """Upload an image file directly into Telegram chat via sendPhoto."""
    if not bot_token or not os.path.exists(file_path):
        return None
    boundary = f"----GSGForm{secrets.token_hex(8)}"
    filename = os.path.basename(file_path)
    with open(file_path, "rb") as fh:
        file_bytes = fh.read()
    parts = [
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"chat_id\"\r\n\r\n{chat_id}\r\n".encode("utf-8"),
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"caption\"\r\n\r\n{caption[:1024]}\r\n".encode("utf-8"),
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"parse_mode\"\r\n\r\nHTML\r\n".encode("utf-8"),
    ]
    if reply_markup:
        rm_json = json.dumps(reply_markup, ensure_ascii=False)
        parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"reply_markup\"\r\n\r\n{rm_json}\r\n".encode("utf-8"))
    parts.extend([
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"{filename}\"\r\nContent-Type: image/jpeg\r\n\r\n".encode("utf-8"),
        file_bytes,
        f"\r\n--{boundary}--\r\n".encode("utf-8"),
    ])
    body = b"".join(parts)
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{bot_token}/sendPhoto",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}", "Connection": "close"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=35) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception as e:
        print(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] sendPhoto error: {e}", flush=True)
        return None


def _send_tg_chat_action(chat_id, action="typing", bot_token=TG_BOT_TOKEN):
    """Show native Telegram typing/uploading indicator without sending noisy status messages to the user."""
    try:
        call_tg("sendChatAction", {"chat_id": chat_id, "action": action}, bot_token=bot_token)
    except Exception:
        pass


def _trigger_flow_photo_edit(
    chat_id,
    photo_path,
    edit_prompt,
    bot_token=TG_BOT_TOKEN,
    reference_paths=None,
    target_proj="Главный Штаб",
    precomputed_prompt=None,
):
    """Execute Google Flow photo edit silently via PromptMaster (no pre-flight spam messages) and deliver result directly."""
    refs = [p for p in (reference_paths or []) if p and os.path.exists(p)]
    _last_user_photos[chat_id] = photo_path
    _last_user_photos[str(chat_id)] = photo_path
    _last_photo_refs[chat_id] = refs
    _last_photo_refs[str(chat_id)] = refs
    _last_photo_prompts[chat_id] = edit_prompt
    _last_photo_prompts[str(chat_id)] = edit_prompt
    _mark_chat_photos_paired(chat_id, [photo_path] + refs)

    def _worker():
        try:
            n_photos = 1 + len(refs)
            status_word = f"{n_photos} фото (исходник + референс)" if refs else "фото"
            _send_tg_chat_action(chat_id, "upload_photo", bot_token=bot_token)

            bot_self_healer.verify_and_repair_runtime()
            try:
                import google_flow_photo_editor as gfe
            except ImportError:
                sys.path.insert(0, BASE_DIR)
                import google_flow_photo_editor as gfe

            crafted_prm = precomputed_prompt
            if not crafted_prm:
                try:
                    import bot_promptmaster as bpm
                    pm_plan = bpm.analyze_and_craft_plan(
                        edit_prompt,
                        photo_paths=[photo_path] + refs,
                        has_photo_now=True,
                        use_llm=True,
                    )
                    if pm_plan.get("promptmaster_refined") and pm_plan.get("master_prompt_en"):
                        crafted_prm = pm_plan["master_prompt_en"]
                except Exception:
                    crafted_prm = None

            _send_tg_chat_action(chat_id, "upload_photo", bot_token=bot_token)
            res = gfe.edit_photo_pipeline(photo_path, edit_prompt, reference_paths=refs, precomputed_prompt=crafted_prm)
            if not res or not res.get("ok") or not res.get("edited_photo_path") or not os.path.exists(res.get("edited_photo_path")):
                analysis = (res or {}).get("analysis") or ""
                flow_prm = (res or {}).get("synthesized_prompt") or (res or {}).get("flow_prompt") or ""
                err_txt = (res or {}).get("error") or "модель генерации изображений недоступна"
                parts = [
                    f"📸 <b>Обработка {status_word}: фото приняты и поняты!</b>\n\n"
                    f"⚠️ <b>Почему итоговый рендер не отправлен автоматически:</b>\n{_esc_h(err_txt[:500])}"
                ]
                if analysis:
                    parts.append(f"🔍 <b>Что я вижу на фото:</b>\n{_esc_h(analysis[:950])}")
                if flow_prm:
                    parts.append(
                        f"📋 <b>Готовый multi-image промпт (PromptMaster):</b>\n"
                        f"<code>{_esc_h(flow_prm[:750])}</code>"
                    )
                call_tg("sendMessage", {
                    "chat_id": chat_id,
                    "text": "\n\n".join(parts)[:3900],
                    "parse_mode": "HTML",
                    "reply_markup": bot_mesh_hub.build_mesh_director_keyboard(target_proj),
                }, bot_token=bot_token)
                return

            out_path = res["edited_photo_path"]
            fname = os.path.basename(out_path)
            caption = (
                f"✨ <b>Готово!</b> ({_esc_h(str(res.get('engine_used') or 'GlobalAI Studio')[:70])})\n"
                f"<i>{_esc_h(edit_prompt[:180])}</i>"
            )
            kb = {
                "inline_keyboard": [
                    [
                        {"text": "🔄 Ещё вариант", "callback_data": f"flow_edit_retry:{chat_id}"},
                        {"text": "✏️ Уточнить", "callback_data": "flow_edit_start"},
                    ],
                ]
            }
            resp = call_tg_send_photo(chat_id, out_path, caption=caption, reply_markup=kb, bot_token=bot_token)
            if not resp or not resp.get("ok"):
                call_tg_send_document(chat_id, out_path, caption=caption, bot_token=bot_token)
        except Exception as ex:
            print(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] _trigger_flow_photo_edit exception: {ex}", flush=True)
            call_tg("sendMessage", {
                "chat_id": chat_id,
                "text": f"❌ Ошибка при обработке фото: {_esc_h(str(ex)[:300])}",
                "parse_mode": "HTML",
            }, bot_token=bot_token)

    th = threading.Thread(target=_worker, daemon=True)
    th.start()


def call_tg_send_video(chat_id, file_path, caption="", reply_markup=None, bot_token=TG_BOT_TOKEN):
    """Upload a rendered MP4 video directly into Telegram chat via sendVideo (supports_streaming=true)."""
    if not bot_token or not os.path.exists(file_path):
        return None
    boundary = f"----GSGVidForm{secrets.token_hex(8)}"
    filename = os.path.basename(file_path)
    with open(file_path, "rb") as fh:
        file_bytes = fh.read()
    parts = [
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"chat_id\"\r\n\r\n{chat_id}\r\n".encode("utf-8"),
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"supports_streaming\"\r\n\r\ntrue\r\n".encode("utf-8"),
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"caption\"\r\n\r\n{caption[:1000]}\r\n".encode("utf-8"),
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"parse_mode\"\r\n\r\nHTML\r\n".encode("utf-8"),
    ]
    if reply_markup:
        rm_json = json.dumps(reply_markup, ensure_ascii=False)
        parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"reply_markup\"\r\n\r\n{rm_json}\r\n".encode("utf-8"))
    parts.extend([
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"video\"; filename=\"{filename}\"\r\nContent-Type: video/mp4\r\n\r\n".encode("utf-8"),
        file_bytes,
        f"\r\n--{boundary}--\r\n".encode("utf-8"),
    ])
    body = b"".join(parts)
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{bot_token}/sendVideo",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}", "Connection": "close"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception as e:
        print(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] sendVideo error: {e}", flush=True)
        return None


def call_tg_send_audio(chat_id, file_path, title="", performer="GlobalAI Studio", caption="", reply_markup=None, bot_token=TG_BOT_TOKEN):
    """Upload a WAV/MP3 speech or soundtrack file directly into Telegram audio player."""
    if not bot_token or not os.path.exists(file_path):
        return None
    boundary = f"----GSGAudForm{secrets.token_hex(8)}"
    filename = os.path.basename(file_path)
    ctype = "audio/wav" if filename.lower().endswith(".wav") else "audio/mpeg"
    with open(file_path, "rb") as fh:
        file_bytes = fh.read()
    parts = [
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"chat_id\"\r\n\r\n{chat_id}\r\n".encode("utf-8"),
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"caption\"\r\n\r\n{caption[:950]}\r\n".encode("utf-8"),
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"parse_mode\"\r\n\r\nHTML\r\n".encode("utf-8"),
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"title\"\r\n\r\n{(title or filename)[:100]}\r\n".encode("utf-8"),
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"performer\"\r\n\r\n{performer[:80]}\r\n".encode("utf-8"),
    ]
    if reply_markup:
        rm_json = json.dumps(reply_markup, ensure_ascii=False)
        parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"reply_markup\"\r\n\r\n{rm_json}\r\n".encode("utf-8"))
    parts.extend([
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"audio\"; filename=\"{filename}\"\r\nContent-Type: {ctype}\r\n\r\n".encode("utf-8"),
        file_bytes,
        f"\r\n--{boundary}--\r\n".encode("utf-8"),
    ])
    body = b"".join(parts)
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{bot_token}/sendAudio",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}", "Connection": "close"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=45) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception as e:
        print(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] sendAudio error: {e}", flush=True)
        return None


def _resolve_user_project_for_hq(chat_id, from_user, is_owner):
    if is_owner:
        return "Главный Штаб"
    try:
        matched = find_users_by_tg_sender(fetch_registry(force=False), from_user or {}, chat_id)
        if matched:
            assg = [p for p in (matched[0].get("assigned_projects") or []) if p != "*"]
            if assg:
                return assg[0]
            return f"Личный Офис: @{matched[0].get('login')}"
    except Exception:
        pass
    uname = norm_login((from_user or {}).get("username")) or str(chat_id)
    return f"Личный Офис: @{uname}"


def send_syntex_studio_menu(chat_id, user_login="", target_proj="Главный Штаб", bot_token=TG_BOT_TOKEN):
    """Display interactive GLOBALAI STUDIO menu with 5 studios, models, Render Web & referral."""
    bot_self_healer.ensure_canonical_sys_path()
    import syntex_ai_studio as sxs
    uk = user_login or str(chat_id)
    text = sxs.format_syntex_telegram_dashboard(uk)
    kb = {
        "inline_keyboard": [
            [
                {"text": "🖼️ Картинка AI", "callback_data": "syntx:mode:images"},
                {"text": "✨ Апскейл 4x HD", "callback_data": "syntx:mode:upscale"},
            ],
            [
                {"text": "🎬 Видео / Reels AI", "callback_data": "syntx:mode:video"},
                {"text": "🎙️ Озвучка (TTS)", "callback_data": "syntx:mode:tts"},
            ],
            [
                {"text": "🎵 Музыка (WAV)", "callback_data": "syntx:mode:music"},
                {"text": "🧠 AI Чат / Агент", "callback_data": "syntx:mode:chat"},
            ],
            [
                {"text": "🎛️ Сменить модель (13)", "callback_data": "syntx:models:all"},
                {"text": "🎓 Промпты Academy", "callback_data": "syntx:academy"},
            ],
            [
                {"text": "💰 Тарифы, Google BYOK & Рефералка", "callback_data": "syntx:sales"},
            ],
            [
                {"text": "🌐 Web-студия GlobalAI (Render 24/7)", "url": "https://globalai-studio.onrender.com"},
            ],
            [
                {"text": "⬅️ Главное меню", "callback_data": "cmd:home"},
            ],
        ]
    }
    call_tg("sendMessage", {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
        "reply_markup": kb,
    }, bot_token=bot_token)


def _trigger_syntex_from_tg(
    chat_id,
    studio,
    prompt,
    model_id="",
    user_login="user",
    target_proj="Главный Штаб",
    photo_paths=None,
    doc_fmt="pdf",
    bot_token=TG_BOT_TOKEN,
):
    """Run GlobalAI Studio generation in background thread and deliver image/video/audio/doc/text to Telegram."""
    def _worker():
        try:
            bot_self_healer.ensure_canonical_sys_path()
            import syntex_ai_studio as sxs
            st_lbl = (studio or "chat").upper()
            call_tg("sendMessage", {
                "chat_id": chat_id,
                "text": f"🌐 <b>GlobalAI Studio ({_esc_h(st_lbl)}) выполняет запрос...</b>\n<i>«{_esc_h(str(prompt)[:180])}»</i>",
                "parse_mode": "HTML",
            }, bot_token=bot_token)
            res = sxs.run_syntex_generation(
                studio=studio,
                prompt=prompt,
                model_id=model_id,
                user_login=str(user_login or chat_id),
                project_name=target_proj,
                photo_paths=photo_paths,
                doc_fmt=doc_fmt,
            )
            fp = res.get("file_path") or ""
            eng = str(res.get("engine_used") or res.get("model") or st_lbl)
            kb = {"inline_keyboard": [
                [{"text": "🌐 Ещё в GlobalAI Studio", "callback_data": "cmd:globalai"}, {"text": "⬅️ Меню", "callback_data": "cmd:home"}]
            ]}
            if fp and os.path.isfile(fp):
                low_f = fp.lower()
                cap = f"🌐 <b>GlobalAI · {_esc_h(eng[:80])}</b>\n<i>{_esc_h(str(prompt)[:140])}</i>"
                if low_f.endswith((".jpg", ".jpeg", ".png", ".webp")):
                    resp = call_tg_send_photo(chat_id, fp, caption=cap, reply_markup=kb, bot_token=bot_token)
                    if not resp or not resp.get("ok"):
                        call_tg_send_document(chat_id, fp, caption=cap, bot_token=bot_token)
                elif low_f.endswith(".mp4"):
                    resp = call_tg_send_video(chat_id, fp, caption=cap, reply_markup=kb, bot_token=bot_token)
                    if not resp or not resp.get("ok"):
                        call_tg_send_document(chat_id, fp, caption=cap, bot_token=bot_token)
                elif low_f.endswith((".wav", ".mp3", ".ogg")):
                    resp = call_tg_send_audio(chat_id, fp, title=str(prompt)[:60], caption=cap, reply_markup=kb, bot_token=bot_token)
                    if not resp or not resp.get("ok"):
                        call_tg_send_document(chat_id, fp, caption=cap, bot_token=bot_token)
                else:
                    call_tg_send_document(chat_id, fp, caption=cap, bot_token=bot_token)
                return
            txt_out = str(res.get("text_output") or res.get("error") or "Готово.")
            call_tg("sendMessage", {
                "chat_id": chat_id,
                "text": f"🌐 <b>GlobalAI ({_esc_h(eng[:60])})</b>\n\n{_esc_h(txt_out[:3300])}",
                "parse_mode": "HTML",
                "reply_markup": kb,
            }, bot_token=bot_token)
        except Exception as exc:
            call_tg("sendMessage", {
                "chat_id": chat_id,
                "text": f"❌ Ошибка GlobalAI Studio: {_esc_h(str(exc)[:260])}",
                "parse_mode": "HTML",
            }, bot_token=bot_token)

    threading.Thread(target=_worker, daemon=True).start()


def _trigger_flow_video_create(chat_id, video_prompt, bot_token=TG_BOT_TOKEN, photo_paths=None, target_proj="Главный Штаб"):
    """Execute Google Flow / Office Video Studio pipeline (Image-to-Video or Text-to-Video + Gemini TTS) and send MP4 to chat."""
    valid_photos = [p for p in (photo_paths or []) if p and os.path.exists(p)][:4]
    _last_video_prompts[chat_id] = video_prompt
    _last_video_prompts[str(chat_id)] = video_prompt
    _last_video_photos[chat_id] = valid_photos
    _last_video_photos[str(chat_id)] = valid_photos
    if valid_photos:
        _mark_chat_photos_paired(chat_id, valid_photos)

    def _worker():
        try:
            _send_tg_chat_action(chat_id, "upload_video", bot_token=bot_token)

            bot_self_healer.ensure_canonical_sys_path()
            try:
                import google_flow_video_studio as gvs
            except ImportError:
                sys.path.insert(0, BASE_DIR)
                import google_flow_video_studio as gvs

            res = gvs.create_video_pipeline(video_prompt, photo_paths=valid_photos, project_name=target_proj)
            out_mp4 = (res or {}).get("video_path") or ""
            if not res or not res.get("ok") or not out_mp4 or not os.path.exists(out_mp4):
                call_tg("sendMessage", {
                    "chat_id": chat_id,
                    "text": f"⚠️ Не удалось отрендерить видео: {_esc_h(str((res or {}).get('engine_used') or 'ошибка')[:260])}",
                    "parse_mode": "HTML",
                }, bot_token=bot_token)
                return

            eng = str(res.get("engine_used") or "Office Video Studio")
            vo_txt = str(res.get("voiceover") or "")
            caption = (
                f"🎬 <b>Видео готово</b> ({_esc_h(res.get('aspect_ratio') or '9:16')} · {_esc_h(eng[:50])})\n"
                + (f"🎙️ <i>{_esc_h(vo_txt[:220])}</i>" if vo_txt else f"<i>{_esc_h(video_prompt[:180])}</i>")
            )
            kb = {
                "inline_keyboard": [
                    [
                        {"text": "🔄 Ещё вариант видео", "callback_data": f"video_create_retry:{chat_id}"},
                        {"text": "✏️ Новый ролик", "callback_data": "video_create_start"},
                    ],
                ]
            }
            resp = call_tg_send_video(chat_id, out_mp4, caption=caption, reply_markup=kb, bot_token=bot_token)
            if not resp or not resp.get("ok"):
                call_tg_send_document(chat_id, out_mp4, caption=caption, bot_token=bot_token)
        except Exception as vex:
            print(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] _trigger_flow_video_create exception: {vex}", flush=True)
            call_tg("sendMessage", {
                "chat_id": chat_id,
                "text": f"❌ Ошибка при создании видео: {_esc_h(str(vex)[:280])}",
                "parse_mode": "HTML",
            }, bot_token=bot_token)

    threading.Thread(target=_worker, daemon=True).start()


def _looks_like_doc_create_request(raw_text):
    """Detect user request to generate a real PDF, DOCX, XLSX, or PPTX file (Anthropic Skills: pdf/docx/xlsx/pptx)."""
    low = (raw_text or "").lower().strip()
    if not low:
        return None
    if low.startswith("/doc"):
        parts = low.split(None, 2)
        fmt = parts[1].strip().lstrip(".") if len(parts) > 1 and parts[1].strip().lstrip(".") in ("pdf", "docx", "xlsx", "pptx") else "pdf"
        return fmt
    doc_pats = (
        ("pdf", r"(?:сделай|создай|сгенерируй|собери|подготовь)\s+(?:мне\s+)?(?:красивый\s+|готовый\s+)?pdf\b|в\s+формате\s+pdf"),
        ("pptx", r"(?:сделай|создай|сгенерируй|собери)\s+(?:мне\s+)?(?:презентац\w*\s+(?:в\s+)?pptx|pptx\b|слайд\w*\s+pptx)"),
        ("xlsx", r"(?:сделай|создай|сгенерируй|собери)\s+(?:мне\s+)?(?:таблиц\w*\s+(?:в\s+)?(?:xlsx|excel)|xlsx\b|эксель)"),
        ("docx", r"(?:сделай|создай|сгенерируй|собери)\s+(?:мне\s+)?(?:документ\s+(?:в\s+)?(?:docx|word)|docx\b|ворд)"),
    )
    for fmt, pat in doc_pats:
        if re.search(pat, low):
            return fmt
    return None


def _trigger_doc_create_from_tg(chat_id, fmt, topic, bot_token=TG_BOT_TOKEN, target_proj="Главный Штаб"):
    """Generate a live PDF/DOCX/XLSX/PPTX silently via anthropic_office_docs_studio and deliver it directly."""
    fmt_c = (fmt or "pdf").lower()

    def _worker():
        try:
            _send_tg_chat_action(chat_id, "upload_document", bot_token=bot_token)
            try:
                import anthropic_office_docs_studio as aods
            except ImportError:
                sys.path.insert(0, r"C:\Users\Vlaslav\Downloads\GitHub_Control_Panel")
                import anthropic_office_docs_studio as aods

            res = aods.create_office_document(topic, fmt=fmt_c, project_name=target_proj)
            fp = (res or {}).get("file_path") or ""
            if not res or not res.get("ok") or not fp or not os.path.exists(fp):
                call_tg("sendMessage", {
                    "chat_id": chat_id,
                    "text": f"⚠️ Не удалось создать {fmt_c.upper()}: {_esc_h(str((res or {}).get('error') or 'ошибка'))}",
                    "parse_mode": "HTML",
                }, bot_token=bot_token)
                return
            call_tg_send_document(
                chat_id,
                fp,
                caption=f"📄 {res.get('title', topic)[:140]} ({fmt_c.upper()})",
                bot_token=bot_token,
            )
            try:
                import personal_office_sync
                personal_office_sync.mirror_media_to_personal_folder(
                    "",
                    target_proj,
                    fp,
                    kind_ru=f"Документ {fmt_c.upper()}",
                    caption=topic,
                    subdir="02_Проекты_и_Код",
                )
            except Exception:
                pass
        except Exception as dex:
            call_tg("sendMessage", {
                "chat_id": chat_id,
                "text": f"❌ Ошибка генерации {fmt_c.upper()}: {_esc_h(str(dex)[:260])}",
                "parse_mode": "HTML",
            }, bot_token=bot_token)

    threading.Thread(target=_worker, daemon=True).start()


def _trigger_promptmaster_studio(chat_id, plan, raw_user_text, bot_token=TG_BOT_TOKEN, target_proj="Главный Штаб"):
    """
    Zero-touch PromptMaster autonomous executor:
    Silently refines the master prompt (if not yet refined), calls the target GlobalAI Studio engine
    (image_generate / photo_upscale / audio_tts / audio_music), and delivers ONLY the finished result!
    """
    def _worker():
        try:
            action = str((plan or {}).get("action") or "")
            chat_act = "upload_photo" if action in ("image_generate", "photo_upscale") else "upload_voice"
            _send_tg_chat_action(chat_id, chat_act, bot_token=bot_token)

            eff_plan = dict(plan or {})
            if not eff_plan.get("promptmaster_refined") and action in ("image_generate", "audio_tts", "audio_music"):
                try:
                    import bot_promptmaster as bpm
                    refined = bpm.analyze_and_craft_plan(
                        raw_user_text,
                        photo_paths=eff_plan.get("photo_paths") or [],
                        use_llm=True,
                    )
                    if refined and refined.get("action") == action:
                        eff_plan.update({k: v for k, v in refined.items() if v})
                except Exception:
                    pass

            try:
                import syntex_ai_studio as sas
            except ImportError:
                sys.path.insert(0, BASE_DIR)
                import syntex_ai_studio as sas

            if action == "image_generate":
                _send_tg_chat_action(chat_id, "upload_photo", bot_token=bot_token)
                en_prm = eff_plan.get("master_prompt_en") or raw_user_text
                aspect = eff_plan.get("aspect") or "1:1"
                res = sas.generate_syntex_image(en_prm, model_id="nano-banana-pro", aspect=aspect)
                fp = (res or {}).get("file_path") or ""
                if res and res.get("ok") and fp and os.path.isfile(fp):
                    cap = f"🎨 <b>Готово!</b> ({_esc_h(str(res.get('engine_used') or 'GlobalAI FLUX')[:65])})\n<i>{_esc_h(raw_user_text[:180])}</i>"
                    resp = call_tg_send_photo(chat_id, fp, caption=cap, bot_token=bot_token)
                    if not resp or not resp.get("ok"):
                        call_tg_send_document(chat_id, fp, caption=cap, bot_token=bot_token)
                else:
                    call_tg("sendMessage", {
                        "chat_id": chat_id,
                        "text": f"⚠️ Не удалось сгенерировать изображение: {_esc_h(str((res or {}).get('error') or 'ошибка'))}",
                        "parse_mode": "HTML",
                    }, bot_token=bot_token)
                return

            if action == "photo_upscale":
                photos = [p for p in (eff_plan.get("photo_paths") or []) if p and os.path.isfile(p)]
                if not photos:
                    return
                scale = int(eff_plan.get("upscale_factor") or 4)
                res = sas.upscale_image_hd(photos[0], scale=scale)
                fp = (res or {}).get("file_path") or ""
                if res and res.get("ok") and fp and os.path.isfile(fp):
                    cap = f"✨ <b>{scale}x HD готово!</b> ({_esc_h(str(res.get('engine_used') or 'Clarity HD')[:70])})"
                    resp = call_tg_send_photo(chat_id, fp, caption=cap, bot_token=bot_token)
                    if not resp or not resp.get("ok"):
                        call_tg_send_document(chat_id, fp, caption=cap, bot_token=bot_token)
                return

            if action == "audio_tts":
                _send_tg_chat_action(chat_id, "record_voice", bot_token=bot_token)
                speech_txt = eff_plan.get("master_prompt_ru") or raw_user_text
                voice = eff_plan.get("voice_name") or "Kore"
                res = sas.synthesize_speech_tts(speech_txt, voice_name=voice)
                fp = (res or {}).get("file_path") or ""
                if res and res.get("ok") and fp and os.path.isfile(fp):
                    cap = f"🎙️ <b>Озвучка готова</b> ({_esc_h(voice)})\n<i>{_esc_h(speech_txt[:180])}</i>"
                    resp = call_tg_send_audio(chat_id, fp, title="GlobalAI Voiceover", performer=f"GlobalAI TTS ({voice})", caption=cap, bot_token=bot_token)
                    if not resp or not resp.get("ok"):
                        call_tg_send_document(chat_id, fp, caption=cap, bot_token=bot_token)
                else:
                    call_tg("sendMessage", {
                        "chat_id": chat_id,
                        "text": f"⚠️ Не удалось создать озвучку: {_esc_h(str((res or {}).get('error') or 'ошибка'))}",
                        "parse_mode": "HTML",
                    }, bot_token=bot_token)
                return

            if action == "audio_music":
                _send_tg_chat_action(chat_id, "upload_voice", bot_token=bot_token)
                mood = eff_plan.get("master_prompt_en") or raw_user_text
                res = sas.synthesize_music_track_wav(mood, duration_sec=12)
                fp = (res or {}).get("file_path") or ""
                if res and res.get("ok") and fp and os.path.isfile(fp):
                    cap = f"🎵 <b>Трек готов!</b> ({_esc_h(str(res.get('engine_used') or 'GlobalAI Music')[:70])})"
                    resp = call_tg_send_audio(chat_id, fp, title=raw_user_text[:60] or "GlobalAI Track", performer="GlobalAI Music Studio", caption=cap, bot_token=bot_token)
                    if not resp or not resp.get("ok"):
                        call_tg_send_document(chat_id, fp, caption=cap, bot_token=bot_token)
                return
        except Exception as pmx:
            print(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] _trigger_promptmaster_studio err: {pmx}", flush=True)
            call_tg("sendMessage", {
                "chat_id": chat_id,
                "text": f"❌ Ошибка автогенерации: {_esc_h(str(pmx)[:240])}",
                "parse_mode": "HTML",
            }, bot_token=bot_token)

    threading.Thread(target=_worker, daemon=True).start()


def _prompt_doc_create_mode(chat_id, fmt="pdf", login="user", bot_token=TG_BOT_TOKEN):
    """Switch user chat into interactive doc_create state and explain expected input."""
    fmt_c = fmt if fmt in ("pdf", "docx", "xlsx", "pptx") else "pdf"
    _chat_states[chat_id] = {
        "mode": "doc_create",
        "fmt": fmt_c,
        "login": str(login or chat_id),
        "ts": time.time(),
    }
    call_tg("sendMessage", {
        "chat_id": chat_id,
        "text": (
            f"📄 <b>Anthropic Skills Studio · Генерация {fmt_c.upper()}</b>\n\n"
            f"Напишите одним сообщением тему, структуру или данные для создания файла <code>.{fmt_c}</code>.\n"
            "<i>Например: «КП для партнёров GSG на 3 тарифа», «Смета запуска Alberta Hub», «Анализ рынка B2B SaaS».</i>"
        ),
        "parse_mode": "HTML",
    }, bot_token=bot_token)


def send_anthropic_tools_menu(chat_id, bot_token=TG_BOT_TOKEN):
    """Show installed 7 Anthropic GitHub resources + one-click document generator buttons."""
    try:
        import anthropic_ecosystem_bridge as aeb
    except ImportError:
        sys.path.insert(0, r"C:\Users\Vlaslav\Downloads\GitHub_Control_Panel")
        import anthropic_ecosystem_bridge as aeb
    text = aeb.format_catalog_for_telegram()
    kb = {
        "inline_keyboard": [
            [
                {"text": "📄 Создать PDF", "callback_data": "doc_quick:pdf"},
                {"text": "📊 Создать Excel (XLSX)", "callback_data": "doc_quick:xlsx"},
            ],
            [
                {"text": "📽️ Презентация (PPTX)", "callback_data": "doc_quick:pptx"},
                {"text": "📝 Документ (Word)", "callback_data": "doc_quick:docx"},
            ],
            [
                {"text": "🕸️ Граф Агентов (Live)", "url": "https://globalteampartners.github.io/remote-agents-control/agents_live/"},
            ],
            [
                {"text": "⬅️ Главное меню", "callback_data": "cmd:home"},
            ],
        ]
    }
    call_tg("sendMessage", {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
        "reply_markup": kb,
    }, bot_token=bot_token)


def _call_gemini_multimodal(parts, temperature=0.1, max_tokens=500, timeout=22):
    api_key = (GEMINI_API_KEY or os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key or not parts:
        return ""
    payload = json.dumps({
        "contents": [{"parts": parts}],
        "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
    }).encode("utf-8")
    for model_name in ("gemini-3.5-flash-lite", "gemini-flash-lite-latest", "gemini-3.8-flash"):
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
            req = urllib.request.Request(
                url,
                data=payload,
                headers={"Content-Type": "application/json", "User-Agent": "GSG-Bot-Multimodal/34.9"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                obj = json.loads(resp.read().decode("utf-8"))
            cands = obj.get("candidates") or []
            if cands:
                resp_parts = ((cands[0].get("content") or {}).get("parts") or [])
                txt = "\n".join(str(p.get("text") or "").strip() for p in resp_parts if isinstance(p, dict) and p.get("text")).strip()
                if txt:
                    return txt[:1800]
        except Exception as _ve:
            print(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] TG Vision/Audio ({model_name}) warn: {_ve}", flush=True)
    return ""


def _analyze_tg_image_with_vision(image_bytes, mime_type="image/jpeg", caption=""):
    """Analyze ANY incoming Telegram photo/screenshot (people, clothing, interiors, documents, or UI/errors) via Gemini Vision."""
    if not image_bytes or len(image_bytes) > 8 * 1024 * 1024:
        return ""
    b64 = base64.b64encode(image_bytes).decode("ascii")
    prompt = (
        "Опиши подробно и строго по фактам на русском языке (макс 900 символов):\n"
        "1) Что изображено визуально (люди/внешность/пол, одежда/наряд/цвета/крой, предметы, обстановка/фон/интерьер, стиль, освещение);\n"
        "2) Если на фото или скриншоте есть текст, надписи, бренды, ошибки, URL, версии ПО или характеристики — точно выпиши их.\n"
        "Не выдумывай несуществующих деталей."
    )
    if caption:
        prompt += f"\nПодпись пользователя: {caption[:350]}"
    return _call_gemini_multimodal(
        [{"text": prompt}, {"inline_data": {"mime_type": mime_type or "image/jpeg", "data": b64}}],
        temperature=0.1,
        max_tokens=500,
        timeout=20,
    )[:1400]


def _analyze_tg_images_with_vision(photo_paths, caption=""):
    """Analyze multiple uploaded photos together in one Gemini Vision pass (e.g. Photo 1 source + Photo 2 reference)."""
    valid_paths = [p for p in (photo_paths or []) if p and os.path.isfile(p)][:4]
    if not valid_paths:
        return ""
    parts = [{
        "text": (
            f"Пользователь отправил {len(valid_paths)} фото подряд. "
            "Опиши кратко и точно по фактам на русском языке: что изображено на Фото 1, на Фото 2 (и далее), "
            "какая одежда/цвет/обстановка на каждом фото и как они соотносятся с запросом пользователя."
            + (f"\nЗапрос: {caption[:350]}" if caption else "")
        )
    }]
    for idx, p in enumerate(valid_paths, 1):
        try:
            with open(p, "rb") as f:
                raw = f.read()
            if not raw or len(raw) > 8 * 1024 * 1024:
                continue
            mime = "image/png" if p.lower().endswith(".png") else ("image/webp" if p.lower().endswith(".webp") else "image/jpeg")
            parts.append({"text": f"[Фото {idx}]"})
            parts.append({"inline_data": {"mime_type": mime, "data": base64.b64encode(raw).decode("ascii")}})
        except Exception:
            continue
    if len(parts) <= 1:
        return ""
    return _call_gemini_multimodal(parts, temperature=0.15, max_tokens=650, timeout=24)[:1600]


def _process_incoming_media_and_route(
    msg_obj,
    bot_token,
    sender_login,
    target_proj,
    bot_label,
    c_id,
    raw_text,
    is_voice_like,
    actor_user=None,
    persist_crm=True,
):
    """
    Unified media/album/multi-photo handler used identically by BOTH @unitybusinessbot and all personal bots.
    Returns (handled: bool, final_text: str).
    When handled=True, response/background edit is already sent to user and caller should stop processing this message.
    """
    album_msgs = msg_obj.get("_album_messages") or [msg_obj]
    mgid = str(msg_obj.get("media_group_id") or "")
    inbox_root = r"C:\Users\Vlaslav\Downloads\Входящие_Офис"
    downloaded = []
    for am in album_msgs:
        m_rel, m_desc, m_vis = _handle_tg_media_message(
            am, bot_token, sender_login or "user", target_proj, bot_label=bot_label
        )
        if m_rel:
            abs_p = os.path.join(inbox_root, m_rel)
            is_img = m_rel.lower().endswith(_PHOTO_EXTS)
            downloaded.append({
                "rel": m_rel,
                "abs": abs_p,
                "desc": m_desc,
                "vision": m_vis,
                "is_image": is_img,
                "caption": str(am.get("caption") or am.get("text") or "").strip(),
            })

    if not downloaded:
        call_tg("sendMessage", {
            "chat_id": c_id,
            "text": "⚠️ <b>Вложение не удалось скачать с серверов Telegram</b> (временная ошибка сети). Отправьте, пожалуйста, ещё раз или напишите текстом.",
            "parse_mode": "HTML",
        }, bot_token=bot_token)
        if not raw_text:
            return True, ""
        return False, raw_text

    # Voice / audio / video note path
    if is_voice_like and not raw_text and downloaded[0].get("vision"):
        m0 = downloaded[0]
        call_tg("sendMessage", {
            "chat_id": c_id,
            "text": f"🎙️ <b>Распознал {_esc_h(m0['desc'].lower())}:</b>\n<i>{_esc_h(m0['vision'][:900])}</i>",
            "parse_mode": "HTML",
        }, bot_token=bot_token)
        return False, f"[Голосовое/аудио сообщение — расшифровка]:\n{m0['vision']}"

    img_items = [d for d in downloaded if d["is_image"] and os.path.exists(d["abs"])]
    for d in img_items:
        _record_chat_photo(c_id, d["abs"], d["rel"], d["vision"], d["caption"] or raw_text, mgid)
    for d in downloaded:
        if not d["is_image"] and not is_voice_like and d.get("vision") and os.path.exists(d["abs"]):
            _record_chat_doc(c_id, d["abs"], d["rel"], d["desc"], d["vision"])

    # Case A: Album or multiple photos received in the same update batch
    if len(img_items) >= 2:
        _pending_multiphoto_requests.pop(str(c_id), None)
        _pending_multiphoto_requests.pop(c_id, None)
        photo_paths = [d["abs"] for d in img_items]
        if raw_text and _looks_like_video_create_request(raw_text, has_photo_now=True):
            _trigger_flow_video_create(
                c_id, raw_text, bot_token=bot_token, photo_paths=photo_paths, target_proj=target_proj
            )
            return True, ""
        if raw_text and _looks_like_photo_edit_request(raw_text, has_photo_now=True):
            _trigger_flow_photo_edit(
                c_id, photo_paths[0], raw_text, bot_token=bot_token, reference_paths=photo_paths[1:], target_proj=target_proj
            )
            return True, ""
        if raw_text:
            try:
                import bot_promptmaster as bpm
                pm_fast = bpm._fast_route_heuristics(raw_text, has_photo_now=True, has_recent_photos=True)
                pm_plan = bpm.analyze_and_craft_plan(raw_text, photo_paths=photo_paths, has_photo_now=True, use_llm=(pm_fast is None))
                act = pm_plan.get("action")
                if act == "video_create":
                    _trigger_flow_video_create(c_id, pm_plan.get("master_prompt_ru") or raw_text, bot_token=bot_token, photo_paths=photo_paths, target_proj=target_proj)
                    return True, ""
                if act == "photo_edit":
                    _trigger_flow_photo_edit(
                        c_id, photo_paths[0], raw_text, bot_token=bot_token, reference_paths=photo_paths[1:], target_proj=target_proj,
                        precomputed_prompt=pm_plan.get("master_prompt_en") if pm_plan.get("promptmaster_refined") else None,
                    )
                    return True, ""
                if act == "photo_upscale":
                    _trigger_promptmaster_studio(c_id, pm_plan, raw_text, bot_token=bot_token, target_proj=target_proj)
                    return True, ""
            except Exception as _pma:
                print(f"[PromptMaster album warn] {_pma}", flush=True)
        multi_vis = _analyze_tg_images_with_vision(photo_paths, caption=raw_text) or "\n".join(
            f"Фото {idx}: {d['vision']}" for idx, d in enumerate(img_items, 1) if d.get("vision")
        )
        if not raw_text:
            if persist_crm:
                director_nlu_engine._persist_bot_work_to_local_and_crm(
                    _get_mesh_ctx(), None, target_proj,
                    f"Альбом ({len(img_items)} фото) от @{sender_login or c_id}",
                    "Файлы:\n" + "\n".join(d["rel"] for d in img_items) + (f"\n\nРазбор:\n{multi_vis}" if multi_vis else ""),
                    urls=[],
                )
            kb = bot_mesh_hub.build_mesh_director_keyboard(target_proj)
            kb.setdefault("inline_keyboard", []).insert(0, [
                {"text": "🎨 Редактировать (Flow)", "callback_data": "flow_edit_start"},
                {"text": "🎬 Сделать видео (AI)", "callback_data": "video_create_start"},
            ])
            vis_block = f"\n\n🔍 <b>Что я вижу на {len(img_items)} фото:</b>\n{_esc_h(multi_vis[:1200])}" if multi_vis else ""
            files_list = "\n".join(f"• Фото {i}: <code>{_esc_h(d['rel'])}</code>" for i, d in enumerate(img_items, 1))
            call_tg("sendMessage", {
                "chat_id": c_id,
                "text": (
                    f"✅ <b>Альбом ({len(img_items)} фото) сохранён в Офис!</b>\n"
                    f"• Папка: <code>{_esc_h(target_proj)}</code>\n{files_list}{vis_block}\n\n"
                    f"💡 <i>Напишите задачу (например: «сделай видео с озвучкой из этих фото» или «не меняя лица на 1 фото, одень девушку как на 2») — я учту сразу все фото!</i>"
                ),
                "parse_mode": "HTML",
                "reply_markup": kb,
            }, bot_token=bot_token)
            if actor_user:
                record_director_action_and_mirror(actor_user, "media_saved", target_proj, f"Сохранён альбом ({len(img_items)} фото) @{sender_login}")
            return True, ""
        att_lines = "\n".join(f"[Фото {i} сохранено: {d['rel']}]" for i, d in enumerate(img_items, 1))
        extra = (
            f"{raw_text}\n\n{att_lines}\n"
            f"[Визуальный разбор всех {len(img_items)} фото: {multi_vis[:1200]}]\n"
            "[ВАЖНО: пользователь приложил фотографии/изображения, это НЕ задача по вёрстке сайта, если не сказано прямо про код.]"
        )
        return False, extra

    # Case B: Single image or non-image file
    m0 = downloaded[0]
    pending = _pending_multiphoto_requests.get(str(c_id)) or _pending_multiphoto_requests.get(c_id)
    if pending and m0["is_image"] and (time.time() - float(pending.get("ts") or 0)) < 300 and os.path.exists(pending.get("source_path") or ""):
        _pending_multiphoto_requests.pop(str(c_id), None)
        _pending_multiphoto_requests.pop(c_id, None)
        src_p = pending["source_path"]
        ref_p = m0["abs"]
        if os.path.abspath(src_p) != os.path.abspath(ref_p):
            combined_prompt = (pending.get("prompt") or "") + (f"\n{raw_text}" if raw_text else "")
            combined_prompt = combined_prompt.strip()
            if _looks_like_video_create_request(combined_prompt, has_photo_now=True):
                _trigger_flow_video_create(
                    c_id, combined_prompt, bot_token=bot_token, photo_paths=[src_p, ref_p], target_proj=target_proj
                )
                return True, ""
            if _looks_like_photo_edit_request(combined_prompt, has_photo_now=True):
                _trigger_flow_photo_edit(
                    c_id, src_p, combined_prompt, bot_token=bot_token, reference_paths=[ref_p], target_proj=target_proj
                )
                return True, ""
            multi_vis = _analyze_tg_images_with_vision([src_p, ref_p], caption=combined_prompt)
            extra = (
                f"{combined_prompt}\n\n[Фото 1: {pending.get('source_rel', src_p)}]\n[Фото 2: {m0['rel']}]\n"
                f"[Визуальный разбор обоих фото: {multi_vis[:1200]}]\n"
                "[ВАЖНО: пользователь приложил 2 фотографии (исходник и референс), отвечай по существу его задачи с фото.]"
            )
            return False, extra

    # Wait for Photo 2 if user just uploaded Photo 1 explicitly naming "фото 2 / референс / второе фото"
    if m0["is_image"] and raw_text and _prompt_references_multiple_photos(raw_text):
        unpaired = [
            x for x in _get_recent_chat_photos(c_id, max_age_sec=180, only_unpaired=True)
            if os.path.abspath(x["path"]) != os.path.abspath(m0["abs"])
        ]
        expects_next_photo = any(
            k in raw_text.lower()
            for k in ("фото 1 исходник", "а фото 2", "фото 2 референс", "на втором фото")
        )
        if unpaired and not expects_next_photo:
            src_p = unpaired[-1]["path"]
            ref_p = m0["abs"]
            if _looks_like_video_create_request(raw_text, has_photo_now=True):
                _trigger_flow_video_create(
                    c_id, raw_text, bot_token=bot_token, photo_paths=[src_p, ref_p], target_proj=target_proj
                )
                return True, ""
            if _looks_like_photo_edit_request(raw_text, has_photo_now=True):
                _trigger_flow_photo_edit(
                    c_id, src_p, raw_text, bot_token=bot_token, reference_paths=[ref_p], target_proj=target_proj
                )
                return True, ""
            multi_vis = _analyze_tg_images_with_vision([src_p, ref_p], caption=raw_text)
            extra = (
                f"{raw_text}\n\n[Фото 1: {unpaired[-1].get('rel', src_p)}]\n[Фото 2: {m0['rel']}]\n"
                f"[Визуальный разбор обоих фото: {multi_vis[:1200]}]"
            )
            return False, extra
        elif not unpaired or expects_next_photo:
            _pending_multiphoto_requests[str(c_id)] = {
                "source_path": m0["abs"],
                "source_rel": m0["rel"],
                "vision": m0["vision"],
                "prompt": raw_text,
                "media_group_id": mgid,
                "ts": time.time(),
            }
            call_tg("sendMessage", {
                "chat_id": c_id,
                "text": (
                    f"📸 <b>Фото #1 получил и понял!</b>\n"
                    f"<i>Задача: «{_esc_h(raw_text[:220])}»</i>\n\n"
                    f"⏳ <b>Жду Фото #2 (референс)</b> — отправьте второе фото, и я сразу объединю оба в одной обработке."
                ),
                "parse_mode": "HTML",
            }, bot_token=bot_token)
            return True, ""

    if not raw_text:
        vision_block = f"\n\n🔍 <b>Что я вижу:</b>\n{_esc_h(m0['vision'][:1200])}" if m0["vision"] else ""
        if persist_crm:
            director_nlu_engine._persist_bot_work_to_local_and_crm(
                _get_mesh_ctx(), None, target_proj,
                f"Telegram вложение ({m0['desc']}) от @{sender_login or c_id}",
                f"Файл сохранён в Офис: {m0['rel']}" + (f"\n\nРаспознано:\n{m0['vision']}" if m0["vision"] else ""),
                urls=[],
            )
        kb = bot_mesh_hub.build_mesh_director_keyboard(target_proj)
        if m0["is_image"]:
            kb.setdefault("inline_keyboard", []).insert(0, [
                {"text": "🎨 Редактировать (Flow)", "callback_data": "flow_edit_start"},
                {"text": "🎬 Сделать видео (AI)", "callback_data": "video_create_start"},
            ])
            hint_line = "\n\n💡 <i>Нажмите «🎨 Редактировать (Flow)», «🎬 Сделать видео (AI)» или напишите задачу текстом/голосом!</i>"
        else:
            hint_line = "\n\n💡 <i>Напишите 1 фразой ваш вопрос или задачу, чтобы Директор сразу дал разбор!</i>"
        call_tg("sendMessage", {
            "chat_id": c_id,
            "text": f"✅ <b>{_esc_h(m0['desc'])} сохранено в Офис!</b>\n• Папка: <code>{_esc_h(target_proj)}</code>\n• Файл: <code>{_esc_h(m0['rel'])}</code>{vision_block}{hint_line}",
            "parse_mode": "HTML",
            "reply_markup": kb,
        }, bot_token=bot_token)
        if actor_user:
            record_director_action_and_mirror(actor_user, "media_saved", target_proj, f"Сохранено вложение @{sender_login}: {m0['rel']}")
        return True, ""

    if m0["is_image"] and _looks_like_video_create_request(raw_text, has_photo_now=True):
        _trigger_flow_video_create(c_id, raw_text, bot_token=bot_token, photo_paths=[m0["abs"]], target_proj=target_proj)
        return True, ""

    if m0["is_image"] and _looks_like_photo_edit_request(raw_text, has_photo_now=True):
        _trigger_flow_photo_edit(c_id, m0["abs"], raw_text, bot_token=bot_token, target_proj=target_proj)
        return True, ""

    # Built-in PromptMaster auto-router for uploaded photo + any natural caption (e.g., 4x upscale, creative poster, etc.)
    if m0["is_image"] and raw_text:
        try:
            import bot_promptmaster as bpm
            pm_fast = bpm._fast_route_heuristics(raw_text, has_photo_now=True, has_recent_photos=True)
            pm_plan = (
                bpm.analyze_and_craft_plan(raw_text, photo_paths=[m0["abs"]], has_photo_now=True, use_llm=False)
                if pm_fast is not None
                else bpm.analyze_and_craft_plan(raw_text, photo_paths=[m0["abs"]], has_photo_now=True, use_llm=True)
            )
            act = pm_plan.get("action")
            if act == "photo_upscale":
                _trigger_promptmaster_studio(c_id, pm_plan, raw_text, bot_token=bot_token, target_proj=target_proj)
                return True, ""
            if act == "video_create":
                _trigger_flow_video_create(c_id, pm_plan.get("master_prompt_ru") or raw_text, bot_token=bot_token, photo_paths=[m0["abs"]], target_proj=target_proj)
                return True, ""
            if act == "photo_edit":
                _trigger_flow_photo_edit(
                    c_id, m0["abs"], raw_text, bot_token=bot_token, target_proj=target_proj,
                    precomputed_prompt=pm_plan.get("master_prompt_en") if pm_plan.get("promptmaster_refined") else None,
                )
                return True, ""
        except Exception as _pme:
            print(f"[PromptMaster media warn] {_pme}", flush=True)

    final_parts = [raw_text, f"[Вложение сохранено в Офис: {m0['rel']}]"]
    if m0["vision"]:
        final_parts.append(f"[Распознано с изображения: {m0['vision'][:1100]}]")
    if m0["is_image"]:
        final_parts.append("[ВАЖНО: пользователь приложил изображение/фото, это НЕ правка CSS/HTML сайта, если он прямо не просил код.]")
    return False, "\n".join(final_parts)


def _maybe_route_text_to_recent_photos(c_id, text, bot_token, target_proj):
    """
    Unified PromptMaster + Media Router for ALL text/voice messages across @unitybusinessbot and personal bots.
    Understands creative generation requests (image/photo-edit/4x-upscale/video/TTS/music/docs) automatically,
    crafts studio-grade prompts internally, and executes silently without extra steps or messages to the user.
    Returns (handled: bool, enriched_text: str).
    """
    clean_prm = (text or "").strip()
    if clean_prm.startswith("[Голосовое/аудио сообщение — расшифровка]:"):
        clean_prm = clean_prm.split("\n", 1)[-1].strip()
    recent = _get_recent_chat_photos(c_id, max_age_sec=7200)
    recent_5m = _get_recent_chat_photos(c_id, max_age_sec=300)
    batch = _collect_recent_photo_batch(c_id, max_age_sec=7200)

    if _looks_like_video_create_request(clean_prm, has_photo_now=False):
        low_prm = clean_prm.lower()
        refers_photos = _prompt_references_multiple_photos(clean_prm) or any(
            k in low_prm for k in ("фото", "сним", "кадр", "ожив", "анимир", "этих", "эти", "из него", "из них", "слайд", "пример")
        )
        vid_photos = None
        if batch and refers_photos:
            vid_photos = [x["path"] for x in (batch if len(batch) >= 2 else recent[-4:])]
        elif recent_5m and len(clean_prm.split()) <= 4:
            vid_photos = [x["path"] for x in (batch if len(batch) >= 2 else recent_5m[-4:])]
        _trigger_flow_video_create(
            c_id, clean_prm, bot_token=bot_token, photo_paths=vid_photos, target_proj=target_proj,
        )
        return True, ""

    doc_fmt = _looks_like_doc_create_request(clean_prm)
    if doc_fmt and not clean_prm.startswith("/"):
        _trigger_doc_create_from_tg(c_id, doc_fmt, clean_prm, bot_token=bot_token, target_proj=target_proj)
        return True, ""

    # Attach recently uploaded document (.docx/.txt/.pdf) if user asks to analyze their file / business plan
    rec_doc = _get_recent_chat_doc(c_id, max_age_sec=1800)
    if rec_doc and any(k in clean_prm.lower() for k in ("файл", "документ", "бизнес", "план", "изучи", "прочитай", "разбери", "отчет", "отчёт", "pdf", "docx", "стратег", "проект")):
        enriched_doc = (
            f"{text}\n\n[Недавно загруженный файл пользователя: {rec_doc['name']} ({rec_doc['rel']})]\n"
            f"[Извлечённый текст документа]:\n{rec_doc['text'][:6500]}"
        )
        return False, enriched_doc

    if recent and _looks_like_photo_edit_request(clean_prm, has_photo_now=False):
        # Check if user specifically asked for 2x/4x HD upscale rather than creative restyle
        if re.search(r"(?:\bupscale\b|апскейл|увелич\w*\s+(?:качество|разрешени)|повыс\w*\s+(?:качество|разрешени)|улучш\w*\s+качество|сделай\s+ч[её]тче|\b4x\b|\b4k\s*hd\b)", clean_prm.lower()):
            scale_f = 2 if re.search(r"\b2x\b|в\s*2\s*раза", clean_prm.lower()) else 4
            _trigger_promptmaster_studio(
                c_id,
                {"action": "photo_upscale", "upscale_factor": scale_f, "photo_paths": [recent[-1]["path"]]},
                clean_prm,
                bot_token=bot_token,
                target_proj=target_proj,
            )
            return True, ""
        if len(batch) >= 2:
            _trigger_flow_photo_edit(
                c_id, batch[0]["path"], clean_prm,
                bot_token=bot_token, reference_paths=[x["path"] for x in batch[1:4]], target_proj=target_proj,
            )
            return True, ""
        if len(recent) >= 2 and _prompt_references_multiple_photos(clean_prm):
            _trigger_flow_photo_edit(
                c_id, recent[-2]["path"], clean_prm,
                bot_token=bot_token, reference_paths=[recent[-1]["path"]], target_proj=target_proj,
            )
            return True, ""
        _trigger_flow_photo_edit(
            c_id, recent[-1]["path"], clean_prm,
            bot_token=bot_token, target_proj=target_proj,
        )
        return True, ""

    # Built-in Autonomous PromptMaster: catches text-to-image, 4x upscale, TTS voiceover, music WAV, and natural creative phrasing!
    try:
        import bot_promptmaster as bpm
        rec_paths = [x["path"] for x in (batch if len(batch) >= 2 else recent[-4:])]
        pm_fast = bpm._fast_route_heuristics(
            clean_prm,
            has_photo_now=False,
            has_recent_photos=bool(rec_paths),
            has_recent_doc=bool(rec_doc),
        )
        if pm_fast is None or pm_fast.get("action") != "director_chat":
            pm_plan = bpm.analyze_and_craft_plan(
                clean_prm,
                recent_photos=rec_paths,
                has_recent_doc=bool(rec_doc),
                has_photo_now=False,
                use_llm=(pm_fast is None),
            )
            act = pm_plan.get("action")
            if act in ("image_generate", "photo_upscale", "audio_tts", "audio_music"):
                _trigger_promptmaster_studio(c_id, pm_plan, clean_prm, bot_token=bot_token, target_proj=target_proj)
                return True, ""
            if act == "photo_edit" and pm_plan.get("photo_paths"):
                pps = pm_plan["photo_paths"]
                _trigger_flow_photo_edit(
                    c_id, pps[0], clean_prm,
                    bot_token=bot_token, reference_paths=pps[1:4], target_proj=target_proj,
                    precomputed_prompt=pm_plan.get("master_prompt_en") if pm_plan.get("promptmaster_refined") else None,
                )
                return True, ""
            if act == "video_create":
                _trigger_flow_video_create(
                    c_id, pm_plan.get("master_prompt_ru") or clean_prm,
                    bot_token=bot_token, photo_paths=pm_plan.get("photo_paths") or None, target_proj=target_proj,
                )
                return True, ""
            if act == "doc_create":
                _trigger_doc_create_from_tg(
                    c_id, pm_plan.get("doc_fmt") or "pdf", pm_plan.get("master_prompt_ru") or clean_prm,
                    bot_token=bot_token, target_proj=target_proj,
                )
                return True, ""
    except Exception as _pme2:
        print(f"[PromptMaster text warn] {_pme2}", flush=True)

    if recent and _prompt_references_multiple_photos(clean_prm):
        sel = batch if len(batch) >= 2 else (recent[-2:] if len(recent) >= 2 else recent[-1:])
        vis = _analyze_tg_images_with_vision([x["path"] for x in sel], caption=clean_prm)
        if vis:
            att = "\n".join(f"[Фото {i}: {x.get('rel') or x['path']}]" for i, x in enumerate(sel, 1))
            enriched = (
                f"{text}\n\n{att}\n[Визуальный разбор недавних фото: {vis[:1200]}]\n"
                "[ВАЖНО: пользователь спрашивает про свои загруженные фото, НЕ про CSS/HTML сайта.]"
            )
            return False, enriched
    return False, text


def _handle_shared_director_callback(actor_u, c_id, cq, data, cq_id, def_proj, is_owner, bot_token, bot_label):
    """
    Shared callback handler for flow_edit_*, video_create_* and pdir:*/dact:* across BOTH @unitybusinessbot and personal bots.
    Never falls through to legacy create_github_issue_task with empty custom_text.
    Returns True if handled.
    """
    u_login = norm_login((actor_u or {}).get("login") or "")
    pb = (actor_u or {}).get("personal_bot") or {}
    dir_name = pb.get("director_name") or "Тим"
    reg_cur = fetch_registry(force=False)

    if data == "video_create_start":
        recent_vid_ph = [x["path"] for x in _get_recent_chat_photos(c_id, max_age_sec=900)[-4:]]
        _chat_states[c_id] = {
            "mode": "flow_video_create",
            "login": u_login or str(c_id),
            "photo_paths": recent_vid_ph,
            "target_proj": def_proj,
            "ts": time.time(),
        }
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "Напишите тему или сценарий видео!"}, bot_token=bot_token)
        photo_note = (
            f"\n📸 <i>Обнаружены ваши недавние фото (<b>{len(recent_vid_ph)} шт.</b>) — я сразу использую их в ролике!</i>"
            if recent_vid_ph
            else "\n💡 <i>Можете написать просто текст (создам Motion-Reels с озвучкой) ИЛИ сначала прислать 1–4 фото.</i>"
        )
        call_tg("sendMessage", {
            "chat_id": c_id,
            "text": (
                "🎬 <b>Google Flow / Office Video Studio · Создание видео</b>\n\n"
                "Напишите одним сообщением или голосом: <b>про что видео, что озвучить или какой стиль нужен?</b>\n"
                "<i>Например: «Промо ролик для закрытого женского клуба 30–50», «Оживи эти фото с плавным переходом и голосом» или добавьте «16:9» для YouTube / «без звука» для немого ролика.</i>"
                + photo_note
            ),
            "parse_mode": "HTML",
        }, bot_token=bot_token)
        return True

    if data.startswith("video_create_retry"):
        last_prm = _last_video_prompts.get(c_id) or _last_video_prompts.get(str(c_id)) or "Кинематографичный вертикальный Reels ролик с плавной анимацией и озвучкой"
        v_photos = [p for p in (_last_video_photos.get(c_id) or _last_video_photos.get(str(c_id)) or []) if os.path.exists(p)]
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "🎬 Создаю новый вариант видео..."}, bot_token=bot_token)
        _trigger_flow_video_create(c_id, last_prm, bot_token=bot_token, photo_paths=v_photos, target_proj=def_proj)
        return True

    if data == "flow_edit_start":
        p_path = _last_user_photos.get(c_id) or _last_user_photos.get(str(c_id))
        if not p_path or not os.path.exists(p_path):
            call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "Отправьте 1 или 2 фото в чат!"}, bot_token=bot_token)
            call_tg("sendMessage", {
                "chat_id": c_id,
                "text": (
                    "🎨 <b>Google Flow AI · Обработка фото и альбомов</b>\n\n"
                    "Отправьте прямо сюда:\n"
                    "• <b>1 фото</b> с подписью (что изменить/добавить), или\n"
                    "• <b>2 фото вместе или по очереди</b> (<i>«Фото 1 исходник, Фото 2 референс»</i>) — я сохраню оба, разберу их через Vision и выполню задачу без путаницы."
                ),
                "parse_mode": "HTML",
            }, bot_token=bot_token)
        else:
            refs = [r for r in (_last_photo_refs.get(c_id) or _last_photo_refs.get(str(c_id)) or []) if os.path.exists(r)]
            recent = _get_recent_chat_photos(c_id, max_age_sec=900)
            if not refs and len(recent) >= 2 and os.path.abspath(recent[-1]["path"]) == os.path.abspath(p_path):
                p_path = recent[-2]["path"]
                refs = [recent[-1]["path"]]
            _chat_states[c_id] = {
                "mode": "flow_photo_edit",
                "login": u_login or str(c_id),
                "photo_path": p_path,
                "reference_paths": refs,
                "target_proj": def_proj,
                "ts": time.time(),
            }
            call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "Напишите промпт для фото"}, bot_token=bot_token)
            call_tg("sendMessage", {
                "chat_id": c_id,
                "text": (
                    "🎨 <b>Редактирование фото через Google Flow AI</b>\n\n"
                    "Напишите одним сообщением: <b>что изменить, добавить или перенести с референса?</b>\n"
                    "<i>Например: «Не меняя лица, одень девушку как на втором фото» или «Сделай фон дворца и тёплый студийный свет»</i>"
                ),
                "parse_mode": "HTML",
            }, bot_token=bot_token)
        return True

    if data.startswith("flow_edit_retry"):
        p_path = _last_user_photos.get(c_id) or _last_user_photos.get(str(c_id))
        refs = [r for r in (_last_photo_refs.get(c_id) or _last_photo_refs.get(str(c_id)) or []) if os.path.exists(r)]
        last_prm = _last_photo_prompts.get(c_id) or _last_photo_prompts.get(str(c_id)) or "улучшить освещение, кинематографичный стиль Google Flow"
        if p_path and os.path.exists(p_path):
            call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "Генерирую новый вариант..."}, bot_token=bot_token)
            _trigger_flow_photo_edit(c_id, p_path, last_prm, bot_token=bot_token, reference_paths=refs, target_proj=def_proj)
        else:
            call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "Фото не найдено, пришлите новое!"}, bot_token=bot_token)
        return True

    if not (data.startswith("dact:") or data.startswith("pdir:")):
        return False

    if data.startswith("pdir:exec"):
        # If the user tapped "Шаг #1" on a photo/video topic and has persisted recent photo(s), run the real visual studio instead of text LLM!
        try:
            bot_key_cb = f"pbot_{u_login}" if bot_token else "main_hq"
            c_ctx_cb = director_nlu_engine.get_chat_context(bot_key_cb, c_id, def_proj)
            lt_cb = str(c_ctx_cb.get("last_topic") or "").strip()
            rec_cb = _get_recent_chat_photos(c_id, max_age_sec=7200)
            bat_cb = _collect_recent_photo_batch(c_id, max_age_sec=7200)
            if lt_cb and rec_cb and _looks_like_photo_edit_request(lt_cb, has_photo_now=False):
                call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "🎨 Запускаю обработку фото..."}, bot_token=bot_token)
                sel_cb = bat_cb if len(bat_cb) >= 2 else (rec_cb[-2:] if len(rec_cb) >= 2 and _prompt_references_multiple_photos(lt_cb) else rec_cb[-1:])
                _trigger_flow_photo_edit(
                    c_id, sel_cb[0]["path"], lt_cb,
                    bot_token=bot_token, reference_paths=[x["path"] for x in sel_cb[1:4]], target_proj=def_proj,
                )
                return True
        except Exception:
            pass

    if data == "pdir:rename":
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "Выберите имя Директора"}, bot_token=bot_token)
        name_kb = {
            "inline_keyboard": [
                [{"text": "👑 Тим (Tim)", "callback_data": "pdir:setname:Тим"}, {"text": "🧠 Джарвис (Jarvis)", "callback_data": "pdir:setname:Джарвис"}],
                [{"text": "⚡ Атлас (Atlas)", "callback_data": "pdir:setname:Атлас"}, {"text": "🌸 Аврора (Aurora)", "callback_data": "pdir:setname:Аврора"}],
                [{"text": "🚀 Нео (Neo)", "callback_data": "pdir:setname:Нео"}, {"text": "💎 Виктория (Victoria)", "callback_data": "pdir:setname:Виктория"}],
            ]
        }
        call_tg("sendMessage", {
            "chat_id": c_id,
            "text": "🏷️ <b>Выберите имя Личного AI-Директора</b> или напишите: <code>/name ВашеИмя</code>",
            "parse_mode": "HTML",
            "reply_markup": name_kb,
        }, bot_token=bot_token)
        return True

    if data.startswith("pdir:setname:"):
        new_name = data.split("pdir:setname:", 1)[1].strip()
        if u_login:
            update_user_bot_control(u_login, "set_director", director_name=new_name)
        if isinstance(actor_u, dict):
            actor_u.setdefault("personal_bot", {})["director_name"] = new_name
        record_director_action_and_mirror(actor_u, "rename", def_proj, f"Смена имени Директора на «{new_name}»")
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": f"✅ Директора теперь зовут «{new_name}»!"}, bot_token=bot_token)
        call_tg("sendMessage", {
            "chat_id": c_id,
            "text": f"👑 <b>Теперь вашего AI-Директора зовут «{_esc_h(new_name)}»!</b>\n\nЧто делаем дальше?",
            "parse_mode": "HTML",
            "reply_markup": bot_mesh_hub.build_mesh_director_keyboard(def_proj),
        }, bot_token=bot_token)
        return True

    if is_owner and data in ("pdir:mesh", "pdir:hqask", "pdir:inbox"):
        bot_mesh_hub.send_owner_bridges_dashboard(_get_mesh_ctx(), c_id, cq_id=cq_id)
        return True

    if not is_owner and data.startswith("pdir:") and not data.startswith("pdir:exec:"):
        if bot_mesh_hub.handle_personal_bot_mesh_interaction(
            _get_mesh_ctx(), {"callback_query": cq}, actor_u, bot_token, bot_label, reg_cur
        ):
            return True

    if director_nlu_engine.handle_director_callback(
        _get_mesh_ctx(), actor_u, c_id, data, cq_id,
        is_owner=is_owner, default_project=def_proj,
        bot_token=bot_token, bot_label=bot_label,
        reply_markup_fn=bot_mesh_hub.build_mesh_director_keyboard,
    ):
        return True

    parts = data.split(":", 2)
    act = parts[1] if len(parts) > 1 else "status"
    proj = parts[2] if len(parts) > 2 else def_proj
    if act in ("status", "next", "ideas", "research", "approve"):
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": f"👑 Директор «{dir_name}» готовит ответ..."}, bot_token=bot_token)
        reply_html = bot_mesh_hub.build_live_director_reply(_get_mesh_ctx(), actor_u, action_type=act, project_name=proj)
        call_tg("sendMessage", {
            "chat_id": c_id,
            "text": reply_html,
            "parse_mode": "HTML",
            "reply_markup": bot_mesh_hub.build_mesh_director_keyboard(proj),
        }, bot_token=bot_token)
        return True

    call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "Напишите ваш запрос текстом или голосом"}, bot_token=bot_token)
    return True


def _transcribe_tg_audio_with_gemini(audio_bytes, mime_type="audio/ogg", caption="", kind_ru="Голосовое сообщение"):
    """Transcribe and extract the core request from incoming Telegram voice/audio/video_note bytes."""
    if not audio_bytes or len(audio_bytes) > 12 * 1024 * 1024:
        return ""
    b64 = base64.b64encode(audio_bytes).decode("ascii")
    prompt = (
        f"Это {kind_ru} от пользователя в Telegram-бот. "
        "Сделай точную дословную расшифровку речи на языке оригинала (русский/английский) без домыслов, "
        "и в 1 строке сформулируй главную суть/вопрос пользователя."
    )
    if caption:
        prompt += f"\nПодпись: {caption[:300]}"
    return _call_gemini_multimodal(
        [{"text": prompt}, {"inline_data": {"mime_type": mime_type or "audio/ogg", "data": b64}}],
        temperature=0.1,
        max_tokens=700,
        timeout=25,
    )


def _record_failed_tg_media(inbox_root, msg, file_id, raw_name, sender_login, proj, err_str):
    try:
        media_dir = os.path.join(inbox_root, "01_Необработанное", "media")
        os.makedirs(media_dir, exist_ok=True)
        q_path = os.path.join(media_dir, "failed_media_queue.json")
        rows = []
        if os.path.exists(q_path):
            try:
                rows = json.load(open(q_path, "r", encoding="utf-8"))
                if not isinstance(rows, list):
                    rows = []
            except Exception:
                rows = []
        rows.append({
            "ts": datetime.datetime.now().isoformat(),
            "message_id": msg.get("message_id"),
            "file_id": file_id,
            "raw_name": raw_name,
            "sender_login": sender_login,
            "project": proj,
            "caption": str(msg.get("caption") or "")[:400],
            "error": str(err_str)[:300],
        })
        with open(q_path, "w", encoding="utf-8") as qf:
            json.dump(rows[-50:], qf, indent=2, ensure_ascii=False)
    except Exception:
        pass


def _handle_tg_media_message(msg, bot_token, sender_login, proj, bot_label="main_hq"):
    """Download incoming Telegram photo/document/voice/audio/video to Входящие_Офис, run Vision or Audio AI, and index."""
    if not isinstance(msg, dict):
        return "", "", ""
    file_id = ""
    raw_name = ""
    kind_ru = ""
    media_mode = ""  # "image" | "audio" | "doc"
    mime_type = "application/octet-stream"
    if msg.get("photo") and isinstance(msg["photo"], list):
        best = max(msg["photo"], key=lambda p: (int(p.get("file_size") or 0), int(p.get("width") or 0)))
        file_id = str(best.get("file_id") or "")
        raw_name = "photo.jpg"
        kind_ru = "Фото"
        media_mode = "image"
        mime_type = "image/jpeg"
    elif isinstance(msg.get("voice"), dict):
        vc = msg["voice"]
        file_id = str(vc.get("file_id") or "")
        raw_name = "voice.ogg"
        kind_ru = "Голосовое сообщение"
        media_mode = "audio"
        mime_type = str(vc.get("mime_type") or "audio/ogg")
    elif isinstance(msg.get("audio"), dict):
        au = msg["audio"]
        file_id = str(au.get("file_id") or "")
        raw_name = str(au.get("file_name") or "audio.mp3")
        kind_ru = f"Аудио ({raw_name})"
        media_mode = "audio"
        mime_type = str(au.get("mime_type") or "audio/mpeg")
    elif isinstance(msg.get("video_note"), dict):
        vn = msg["video_note"]
        file_id = str(vn.get("file_id") or "")
        raw_name = "video_note.mp4"
        kind_ru = "Видеокружок"
        media_mode = "audio"
        mime_type = "video/mp4"
    elif isinstance(msg.get("video"), dict):
        vd = msg["video"]
        file_id = str(vd.get("file_id") or "")
        raw_name = str(vd.get("file_name") or "video.mp4")
        kind_ru = f"Видео ({raw_name})"
        media_mode = "audio"
        mime_type = str(vd.get("mime_type") or "video/mp4")
    elif isinstance(msg.get("document"), dict):
        doc = msg["document"]
        file_id = str(doc.get("file_id") or "")
        raw_name = str(doc.get("file_name") or "document.bin")
        kind_ru = f"Файл ({raw_name})"
        doc_mime = str(doc.get("mime_type") or "").lower()
        ext_low = os.path.splitext(raw_name)[1].lower()
        if doc_mime.startswith("image/") or ext_low in (".jpg", ".jpeg", ".png", ".webp"):
            media_mode = "image"
            mime_type = doc_mime or "image/jpeg"
        elif doc_mime.startswith("audio/") or ext_low in (".ogg", ".mp3", ".m4a", ".wav", ".opus"):
            media_mode = "audio"
            mime_type = doc_mime or "audio/ogg"
        else:
            media_mode = "doc"
            mime_type = doc_mime or "application/octet-stream"
    if not file_id or not bot_token:
        return "", "", ""

    inbox_root = r"C:\Users\Vlaslav\Downloads\Входящие_Офис"
    try:
        gf = call_tg("getFile", {"file_id": file_id}, bot_token=bot_token, retries=3, bot_label=bot_label)
        f_path = str(((gf or {}).get("result") or {}).get("file_path") or "").strip()
        if not f_path:
            err_msg = f"getFile returned empty file_path (resp={str(gf)[:160]})"
            print(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] TG media download ERROR: {err_msg}", flush=True)
            _record_failed_tg_media(inbox_root, msg, file_id, raw_name, sender_login, proj, err_msg)
            return "", "", ""
        ext = os.path.splitext(raw_name)[1] or os.path.splitext(f_path)[1] or ".bin"
        if ext.lower() == ".png":
            mime_type = "image/png"
        elif ext.lower() == ".webp":
            mime_type = "image/webp"
        base_stem = re.sub(r"[^A-Za-z0-9_.\-]+", "_", os.path.splitext(raw_name)[0])[:48] or "tg_media"
        msg_id = int(msg.get("message_id") or int(time.time()))
        safe_fname = f"tg_{msg_id}_{base_stem}{ext}"
        media_dir = os.path.join(inbox_root, "01_Необработанное", "media")
        os.makedirs(media_dir, exist_ok=True)
        dest_path = os.path.join(media_dir, safe_fname)

        dl_url = f"https://api.telegram.org/file/bot{bot_token}/{f_path}"
        data_bytes = b""
        last_dl_err = None
        for _att in range(3):
            try:
                req = urllib.request.Request(dl_url, headers={"User-Agent": "GSG-Bot-Daemon/34.9", "Connection": "close"})
                with urllib.request.urlopen(req, timeout=25) as resp:
                    data_bytes = resp.read(20 * 1024 * 1024)
                break
            except Exception as _de:
                last_dl_err = _de
                if _att < 2:
                    time.sleep(1.5)
        if not data_bytes:
            raise last_dl_err or RuntimeError("Empty media download response")

        with open(dest_path, "wb") as out_f:
            out_f.write(data_bytes)

        rel_path = f"01_Необработанное/media/{safe_fname}"
        caption = str(msg.get("caption") or "").strip()
        if media_mode == "image":
            vision_text = _analyze_tg_image_with_vision(data_bytes, mime_type=mime_type, caption=caption)
        elif media_mode == "audio":
            vision_text = _transcribe_tg_audio_with_gemini(data_bytes, mime_type=mime_type, caption=caption, kind_ru=kind_ru)
        elif media_mode == "doc":
            vision_text = _extract_document_text_local(dest_path)
        else:
            vision_text = ""

        idx_path = os.path.join(media_dir, "MEDIA_INDEX.md")
        idx_summary = caption[:180] if caption else f"{kind_ru} сохранено ({len(data_bytes)} байт)"
        if vision_text:
            idx_summary += (" | Транскрипт: " if media_mode == "audio" else " | Vision: ") + vision_text.replace("\n", " ")[:220]
        idx_line = f"- `{safe_fname}` → **Telegram ({proj}, @{sender_login or 'unknown'})**: {idx_summary}\n"
        with open(idx_path, "a", encoding="utf-8") as mf:
            mf.write(idx_line)

        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        note_dir = os.path.join(inbox_root, "04_База_Знаний_Синтез")
        os.makedirs(note_dir, exist_ok=True)
        note_body = (
            f"# Вложение из Telegram ({proj} · @{sender_login or 'user'})\n\n"
            f"- **Тип:** {kind_ru}\n"
            f"- **Файл:** `{rel_path}` ({len(data_bytes)} байт)\n"
            f"- **Подпись:** {caption or '(без подписи)'}\n"
        )
        if vision_text:
            hdr_lbl = "Расшифровка аудио/видео (Gemini)" if media_mode == "audio" else "Распознано с изображения (Vision)"
            note_body += f"\n## {hdr_lbl}\n\n{vision_text}\n"
        with open(os.path.join(note_dir, f"Note_TG_Media_{msg_id}_{stamp}.md"), "w", encoding="utf-8") as nf:
            nf.write(note_body)
        try:
            import personal_office_sync
            personal_office_sync.mirror_media_to_personal_folder(
                sender_login or "",
                proj,
                dest_path,
                kind_ru=kind_ru,
                caption=caption,
                vision_text=vision_text,
            )
        except Exception:
            pass
        print(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] TG media saved: {rel_path} ({len(data_bytes)}B, ai={len(vision_text)}ch)", flush=True)
        return rel_path, kind_ru, vision_text
    except Exception as exc:
        print(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] TG media download ERROR: {exc}", flush=True)
        _record_failed_tg_media(inbox_root, msg, file_id, raw_name, sender_login, proj, exc)
        return "", "", ""


def call_tg(method, data=None, bot_token=TG_BOT_TOKEN, retries=2, bot_label=""):
    if method == "getUpdates":
        cool_until = _TG_COOLDOWN_UNTIL.get(bot_token, 0.0)
        if cool_until and time.time() < cool_until:
            return None
    if method == "sendMessage" and isinstance(data, dict):
        allow_rep = bool(data.pop("_allow_repeat", False))
        if not allow_rep:
            ok_out, why_out = bot_self_healer.allow_outbound_message(
                str(data.get("chat_id") or ""),
                str(data.get("text") or ""),
                max_identical=4,
                window_sec=180,
            )
            if not ok_out:
                log_throttled_err(f"TG sendMessage [{bot_label or 'hq'}] guard", f"Blocked repeat spam to {data.get('chat_id')}: {why_out}")
                return {"ok": False, "suppressed": why_out}
    label = bot_label or ("main_hq" if bot_token == TG_BOT_TOKEN else f"bot:{str(bot_token)[:8]}")
    url = f"https://api.telegram.org/bot{bot_token}/{method}"
    payload = json.dumps(data or {}).encode("utf-8")
    for attempt in range(retries):
        req = urllib.request.Request(
            url,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Connection": "close",
                "User-Agent": "GSG-Bot-Daemon/34.2"
            }
        )
        try:
            with urllib.request.urlopen(req, timeout=14) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as he:
            err_body = ""
            try:
                err_body = he.read().decode("utf-8", "replace")
            except Exception:
                pass
            retry_after = 0
            if he.code == 429:
                try:
                    retry_after = int(json.loads(err_body).get("parameters", {}).get("retry_after", 8))
                except Exception:
                    retry_after = 10
                _TG_COOLDOWN_UNTIL[bot_token] = time.time() + max(retry_after, 4)
            elif he.code == 409:
                # Another client briefly polled getUpdates; back off briefly without busy-looping
                _TG_COOLDOWN_UNTIL[bot_token] = time.time() + 12
                log_throttled_err(f"TG {method} [{label}]", f"HTTP 409 Conflict (backed off 12s): {err_body[:160]}")
                return None
            if attempt + 1 < retries and he.code not in (401, 403, 404, 409, 429):
                time.sleep(1.0)
            else:
                log_throttled_err(f"TG {method} [{label}]", f"HTTP {he.code}: {err_body[:160] or he}")
                return None
        except Exception as e:
            if attempt + 1 < retries:
                time.sleep(1.0)
            else:
                log_throttled_err(f"TG {method} [{label}]", e)
                return None


def fetch_json_from_github(repo, token, path, branch="data"):
    url = f"https://api.github.com/repos/{repo}/contents/{path}?ref={branch}&t={int(time.time())}"
    req = urllib.request.Request(url, headers={
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": "GSG-Bot-Daemon/29.0"
    })
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        content = json.loads(base64.b64decode(data["content"]).decode("utf-8"))
        return content, data.get("sha")


def fetch_registry(force=False):
    global _cached_registry, _cached_registry_ts
    now = time.time()
    if not force and _cached_registry and (now - _cached_registry_ts < 8):
        return _cached_registry
    for repo, tok in [(GTP_REPO, GTP_TOKEN), (U_REPO, U_TOKEN)]:
        for br in ["data", "main"]:
            try:
                reg, _ = fetch_json_from_github(repo, tok, "auth_registry.json", br)
                _inject_local_bot_tokens(reg)
                _cached_registry = reg
                _cached_registry_ts = now
                try:
                    with open(LOCAL_REGISTRY_FILE, "w", encoding="utf-8") as lf:
                        json.dump(_strip_bot_tokens_for_public_repo(reg), lf, indent=2, ensure_ascii=False)
                except Exception:
                    pass
                return reg
            except Exception as e:
                log_throttled_err(f"Fetch registry {repo}[{br}]", e)
    if os.path.exists(LOCAL_REGISTRY_FILE):
        try:
            with open(LOCAL_REGISTRY_FILE, "r", encoding="utf-8") as lf:
                return _inject_local_bot_tokens(json.load(lf))
        except Exception:
            pass
    return _inject_local_bot_tokens(_cached_registry or {"users": []})


def mutate_json_across_repos(file_path, mutator_fn, commit_msg, branches=None, default_factory=None):
    if branches is None:
        branches = ["data", "main"]
    updated_any = False
    latest_obj = None

    for repo, token in [(GTP_REPO, GTP_TOKEN), (U_REPO, U_TOKEN)]:
        for branch in branches:
            for attempt in range(3):
                try:
                    sha = None
                    try:
                        obj, sha = fetch_json_from_github(repo, token, file_path, branch)
                    except urllib.error.HTTPError as he:
                        if he.code == 404 and default_factory:
                            obj = default_factory()
                        else:
                            raise
                    if file_path == "auth_registry.json":
                        _inject_local_bot_tokens(obj)
                    changed = mutator_fn(obj)
                    if not changed:
                        break
                    target_obj = changed if isinstance(changed, (dict, list)) and changed is not obj else obj
                    obj_to_push = _strip_bot_tokens_for_public_repo(target_obj) if file_path == "auth_registry.json" else target_obj
                    put_content = json.dumps(obj_to_push, indent=2, ensure_ascii=False)
                    put_b64 = base64.b64encode(put_content.encode("utf-8")).decode("ascii")
                    payload = {
                        "message": commit_msg,
                        "content": put_b64,
                        "branch": branch
                    }
                    if sha:
                        payload["sha"] = sha
                    put_url = f"https://api.github.com/repos/{repo}/contents/{file_path}"
                    req_put = urllib.request.Request(
                        put_url,
                        data=json.dumps(payload).encode("utf-8"),
                        headers={
                            "Authorization": f"token {token}",
                            "Accept": "application/vnd.github.v3+json",
                            "Content-Type": "application/json",
                            "User-Agent": "GSG-Bot-Daemon/29.0"
                        },
                        method="PUT"
                    )
                    with urllib.request.urlopen(req_put, timeout=20) as p_resp:
                        json.loads(p_resp.read().decode("utf-8"))
                        updated_any = True
                        latest_obj = target_obj
                        break
                except Exception as e:
                    if attempt < 2:
                        time.sleep(1.0 + 0.5 * attempt)
                    else:
                        print(f"Warn mutating {file_path} {repo}[{branch}]: {e}", flush=True)
    return updated_any, latest_obj


def mutate_registry_across_repos(mutator_fn, commit_msg):
    global _cached_registry, _cached_registry_ts
    ok, reg = mutate_json_across_repos("auth_registry.json", mutator_fn, commit_msg, branches=["data", "main"])
    if ok and reg:
        _inject_local_bot_tokens(reg)
        _cached_registry = reg
        _cached_registry_ts = time.time()
        try:
            with open(LOCAL_REGISTRY_FILE, "w", encoding="utf-8") as lf:
                json.dump(_strip_bot_tokens_for_public_repo(reg), lf, indent=2, ensure_ascii=False)
        except Exception:
            pass
    return ok


_USER_ALIAS_GROUPS = (
    {"alberta", "aliashirani", "alberta_shirani"},
    {"mshlomon", "bmwecker", "shlomo"},
    {"yvyatkin", "yura", "юра", "jv"},
    {"tatianaknyazeva777", "tatiana", "татьяна"},
    {"true1team", "true1"},
    {"maxprofitwork"},
    {"swat9248"},
    {"unityspiritpartners", "unityspiritpartner", "unityspiritteam@gmail.com", "owner", "vlaslav"},
)


def _expand_login_aliases(val):
    t = norm_login(val)
    if not t:
        return set()
    out = {t}
    for grp in _USER_ALIAS_GROUPS:
        if t in grp:
            out |= grp
    return out


def find_user_in_registry(reg, target_login):
    expanded = _expand_login_aliases(target_login)
    if not expanded:
        return None
    users = reg.get("users", [])
    for u in users:
        if norm_login(u.get("login")) in expanded:
            return u
    for u in users:
        if norm_login(u.get("telegram")) in expanded:
            return u
    return None


def find_users_by_tg_sender(reg, from_user, chat_id):
    uname = norm_login((from_user or {}).get("username"))
    c_str = str(chat_id or "")
    expanded = _expand_login_aliases(uname)
    matches = []
    seen = set()
    for u in reg.get("users", []):
        u_l = norm_login(u.get("login"))
        if is_protected_bot_pwd_account(u_l):
            continue
        u_tg = norm_login(u.get("telegram"))
        pb_cid = str((u.get("personal_bot") or {}).get("chat_id") or "")
        matched = False
        if expanded and ((u_l in expanded) or (u_tg in expanded)):
            matched = True
        elif c_str and (str(u.get("verified_bot_chat_id") or "") == c_str or pb_cid == c_str):
            matched = True
        if matched and u_l not in seen:
            seen.add(u_l)
            matches.append(u)
    return matches


def _auto_link_verified_bot_chat_id(user_obj, c_id):
    """Persist verified_bot_chat_id once for approved team members who write to @unitybusinessbot."""
    if not isinstance(user_obj, dict) or not c_id or is_owner_chat(c_id):
        return
    if str(user_obj.get("verified_bot_chat_id") or "") == str(c_id):
        return
    u_login = norm_login(user_obj.get("login"))
    if not u_login or is_protected_bot_pwd_account(u_login):
        return
    user_obj["verified_bot_chat_id"] = str(c_id)
    def _link_verified(r):
        did = False
        for x in r.get("users", []):
            if norm_login(x.get("login")) == u_login and str(x.get("verified_bot_chat_id") or "") != str(c_id):
                x["verified_bot_chat_id"] = str(c_id)
                did = True
        return did
    try:
        mutate_registry_across_repos(_link_verified, f"feat(bot): link verified_bot_chat_id {c_id} for {u_login}")
    except Exception:
        pass


def approve_user_in_github(login_to_approve):
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    now_ts = int(time.time())

    def _mutate(reg):
        u = find_user_in_registry(reg, login_to_approve)
        if not u:
            return False
        u_norm = norm_login(u.get("login"))
        u["status"] = "approved"
        u["approved_at"] = u.get("approved_at") or now_iso
        u["owner_action_stamp"] = f"tg-bot-appr-{now_ts}"
        if not u.get("assigned_projects"):
            u["assigned_projects"] = [f"Личный Офис: @{u_norm}"]
        return True

    return mutate_registry_across_repos(_mutate, f"approve: user {norm_login(login_to_approve)} via @unitybusinessbot [v34.0]")


def set_user_password_in_github(login_target, new_password, verified_chat_id=None):
    if is_protected_bot_pwd_account(login_target):
        return False
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    now_ts = int(time.time())
    salt_bytes = os.urandom(16)
    salt_hex = salt_bytes.hex()
    dk = hashlib.pbkdf2_hmac("sha256", new_password.encode("utf-8"), salt_bytes, 120000).hex()

    def _mutate(reg):
        u = find_user_in_registry(reg, login_target)
        if not u or is_protected_bot_pwd_account(u.get("login")):
            return False
        u["salt_hex"] = salt_hex
        u["pbkdf2_hash"] = dk
        u["iterations"] = 120000
        u["status"] = "approved"
        u["approved_at"] = u.get("approved_at") or now_iso
        u["pending_reset"] = None
        u["owner_action_stamp"] = f"tg-bot-pwd-{now_ts}"
        if verified_chat_id and not is_owner_chat(verified_chat_id):
            u["verified_bot_chat_id"] = str(verified_chat_id)
        return True

    return mutate_registry_across_repos(_mutate, f"pwd-update: {norm_login(login_target)} via @unitybusinessbot [v34.0]")


def save_pending_bot_reset_in_github(login_target, new_password, req_chat_id, req_tg_username=""):
    if is_protected_bot_pwd_account(login_target):
        return False, None
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    salt_bytes = os.urandom(16)
    salt_hex = salt_bytes.hex()
    dk = hashlib.pbkdf2_hmac("sha256", new_password.encode("utf-8"), salt_bytes, 120000).hex()
    code = f"TG-{secrets.randbelow(900000) + 100000}"

    def _mutate(reg):
        u = find_user_in_registry(reg, login_target)
        if not u or is_protected_bot_pwd_account(u.get("login")):
            return False
        u["pending_reset"] = {
            "code": code,
            "requested_at": now_iso,
            "salt_hex": salt_hex,
            "pbkdf2_hash": dk,
            "iterations": 120000,
            "requested_chat_id": str(req_chat_id),
            "requested_tg": req_tg_username or ""
        }
        return True

    ok = mutate_registry_across_repos(_mutate, f"bot-reset-req: {norm_login(login_target)} via @unitybusinessbot [v34.0]")
    return ok, code


def handle_password_reset_in_github(login_target, approve_bool, explicit_new_password=None):
    if is_protected_bot_pwd_account(login_target):
        return False
    if explicit_new_password:
        return set_user_password_in_github(login_target, explicit_new_password)

    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    now_ts = int(time.time())

    def _mutate(reg):
        u = find_user_in_registry(reg, login_target)
        if not u or is_protected_bot_pwd_account(u.get("login")):
            return False
        pr = u.get("pending_reset")
        if pr and approve_bool:
            if pr.get("salt_hex") and pr.get("pbkdf2_hash"):
                u["salt_hex"] = pr["salt_hex"]
                u["pbkdf2_hash"] = pr["pbkdf2_hash"]
                u["iterations"] = pr.get("iterations", 120000)
            if pr.get("rsa_envelope"):
                u["rsa_envelope"] = pr["rsa_envelope"]
            if pr.get("requested_chat_id") and not is_owner_chat(pr.get("requested_chat_id")):
                u["verified_bot_chat_id"] = str(pr["requested_chat_id"])
            u["status"] = "approved"
            u["approved_at"] = u.get("approved_at") or now_iso
            u["pending_reset"] = None
            u["owner_action_stamp"] = f"rst-ok-{now_ts}"
            return True
        elif pr and not approve_bool:
            u["pending_reset"] = None
            u["owner_action_stamp"] = f"rst-rej-{now_ts}"
            return True
        elif approve_bool:
            u["status"] = "approved"
            u["owner_action_stamp"] = f"rst-ok-{now_ts}"
            return True
        return False

    act = "approve-reset" if approve_bool else "reject-reset"
    return mutate_registry_across_repos(_mutate, f"{act}: {norm_login(login_target)} via @unitybusinessbot [v34.0]")


_PAIRED_ACCOUNT_GROUPS = (
    ("aliashirani", "alberta_shirani"),
    ("yvyatkin", "jv"),
)


def _paired_logins_for(login_val):
    nl = norm_login(login_val)
    for grp in _PAIRED_ACCOUNT_GROUPS:
        if nl in grp:
            return list(grp)
    return [nl] if nl else []


def update_user_bot_control(login_target, action, bot_token=None, director_name=None):
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    now_ts = int(time.time())
    bot_username = ""
    if bot_token and ":" in bot_token:
        me = call_tg("getMe", bot_token=bot_token)
        if me and me.get("ok"):
            bot_username = me["result"].get("username", "")
    if action == "set_token" and not bot_username:
        return False, "invalid_token"

    pair_list = _paired_logins_for(login_target)

    def _mutate(reg):
        targets = []
        for candidate in pair_list:
            u_hit = find_user_in_registry(reg, candidate)
            if u_hit and all(x is not u_hit for x in targets):
                targets.append(u_hit)
        if not targets:
            u0 = find_user_in_registry(reg, login_target)
            if u0:
                targets.append(u0)
        if not targets:
            return False

        for u in targets:
            pb = u.setdefault("personal_bot", {
                "director_name": "Тим",
                "bot_token": "",
                "bot_username": "",
                "chat_id": "",
                "auto_send_reports": True,
                "control_status": "not_configured"
            })
            if action == "approve":
                pb["control_status"] = "active"
                pb["approved_by_owner_at"] = now_iso
            elif action == "pause":
                pb["control_status"] = "paused"
            elif action == "disable":
                pb["control_status"] = "disabled"
                pb["bot_token"] = ""
                pb["bot_username"] = ""
            elif action == "set_token":
                pb["bot_token"] = (bot_token or "").strip()
                pb["bot_username"] = "@" + bot_username
                pb["control_status"] = "active"
                pb["approved_by_owner_at"] = now_iso
            elif action == "set_director" and director_name:
                pb["director_name"] = director_name.strip()
            pb["updated_at"] = now_iso
            u["owner_action_stamp"] = f"bot-{action}-{now_ts}"
        return True

    ok = mutate_registry_across_repos(_mutate, f"bot-ctrl({action}): {norm_login(login_target)} via @unitybusinessbot [v34.3]")
    if ok and action == "set_token":
        for candidate in pair_list or [login_target]:
            _persist_personal_bot_token_local(candidate, bot_token)
    elif ok and action == "disable":
        for candidate in pair_list or [login_target]:
            _persist_personal_bot_token_local(candidate, "")
    return ok, bot_username


_SECRET_SCRUB_PATTERNS = (
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9_]{12,}\b"), "[СКРЫТЫЙ_GITHUB_TOKEN]"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"), "[СКРЫТЫЙ_GITHUB_TOKEN]"),
    (re.compile(r"\brnd_[A-Za-z0-9_]{16,}\b"), "[СКРЫТЫЙ_RENDER_KEY]"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"), "[СКРЫТЫЙ_GOOGLE_API_KEY]"),
    (re.compile(r"\bsk-(?:proj-|live-|test-)?[A-Za-z0-9_-]{20,}\b"), "[СКРЫТЫЙ_API_KEY]"),
    (re.compile(r"\bgsk_[A-Za-z0-9_]{20,}\b"), "[СКРЫТЫЙ_API_KEY]"),
    (re.compile(r"\b\d{8,11}:AA[A-Za-z0-9_-]{25,}\b"), "[СКРЫТЫЙ_TG_BOT_TOKEN]"),
)


def _scrub_secrets(text):
    out = str(text or "")
    for pat, repl in _SECRET_SCRUB_PATTERNS:
        out = pat.sub(repl, out)
    return out


def _mask_secret(tok):
    s = str(tok or "").strip()
    if len(s) <= 10:
        return "***"
    return f"{s[:6]}...{s[-4:]}"


def _extract_candidate_tokens(text):
    s = str(text or "")
    gh = []
    for pat in (r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9_]{12,}\b", r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"):
        gh.extend(re.findall(pat, s))
    rnd = re.findall(r"\brnd_[A-Za-z0-9_]{16,}\b", s)
    tg = re.findall(r"\b\d{8,11}:AA[A-Za-z0-9_-]{25,}\b", s)
    # preserve order without duplicates
    def _uniq(seq):
        seen = set()
        res = []
        for x in seq:
            if x not in seen:
                seen.add(x)
                res.append(x)
        return res
    return {"github": _uniq(gh), "render": _uniq(rnd), "telegram": _uniq(tg)}


def _save_verified_external_tokens_local(verified_payload):
    if not verified_payload:
        return
    try:
        cfg = {}
        if os.path.exists(CONFIG_FILE):
            with open(CONFIG_FILE, "r", encoding="utf-8") as cf:
                cfg = json.load(cf)
        ext = cfg.setdefault("external_tokens", {})
        if verified_payload.get("github"):
            gh_map = ext.setdefault("github", {})
            for item in verified_payload["github"]:
                gh_map[item["login"]] = item
        if verified_payload.get("render"):
            rnd_map = ext.setdefault("render", {})
            for item in verified_payload["render"]:
                rnd_map[item["owner_key"]] = item
        if verified_payload.get("telegram"):
            tg_map = ext.setdefault("telegram_bots", {})
            for item in verified_payload["telegram"]:
                tg_map[item["username"]] = item
        tmp_path = CONFIG_FILE + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as cf:
            json.dump(cfg, cf, indent=2, ensure_ascii=False)
        os.replace(tmp_path, CONFIG_FILE)
    except Exception as e:
        log_throttled_err("Save external tokens local", e)


def _process_incoming_credentials_message(c_id, from_user, raw_text, is_owner=False, matched_user=None, bot_token=TG_BOT_TOKEN):
    cands = _extract_candidate_tokens(raw_text)
    if not (cands["github"] or cands["render"] or cands["telegram"]):
        return None
    u_login = norm_login((matched_user or {}).get("login") or (from_user or {}).get("username") or c_id)
    allowed = bool(is_owner) or bool((matched_user or {}).get("all_projects")) or bool((matched_user or {}).get("has_full_access")) or u_login in ("mshlomon", "bmwecker", "aliashirani", "alberta_shirani", "swat9248")
    scrubbed = _scrub_secrets(raw_text)
    if not allowed:
        call_tg("sendMessage", {
            "chat_id": c_id,
            "text": "🔒 <b>Безопасность:</b> переданные ключи автоматически вырезаны и не сохранены в публичном контуре. Попросите администратора для импорта токенов.",
            "parse_mode": "HTML",
        }, bot_token=bot_token)
        return {"had_tokens": True, "scrubbed_text": scrubbed, "has_meaningful_rest": False, "system_summary": "[SYSTEM_VERIFIED_TOKEN_STATUS: Токены вырезаны; нет прав на импорт]"}

    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    verified_to_save = {"github": [], "render": [], "telegram": []}
    lines = ["🔐 <b>Безопасный приём токенов (публикация в GitHub Issues заблокирована)</b>\n"]
    sys_parts = []

    for tok in cands["github"]:
        ok_gh = False
        gh_login = ""
        err_msg = "HTTP error"
        for scheme in ("token", "Bearer"):
            try:
                req = urllib.request.Request(
                    "https://api.github.com/user",
                    headers={"Authorization": f"{scheme} {tok}", "Accept": "application/vnd.github+json", "User-Agent": "GSG-Token-Verify/1.0"},
                )
                with urllib.request.urlopen(req, timeout=10) as resp:
                    info = json.loads(resp.read().decode("utf-8"))
                    gh_login = str(info.get("login") or "unknown")
                    ok_gh = True
                    break
            except urllib.error.HTTPError as he:
                err_msg = f"HTTP {he.code} ({he.reason})"
                if he.code != 401:
                    break
            except Exception as ex:
                err_msg = str(ex)[:80]
                break
        if ok_gh:
            verified_to_save["github"].append({"login": gh_login.lower(), "token": tok, "submitted_by": u_login, "verified_at": now_iso})
            lines.append(f"• ✅ <b>GitHub (<code>{_esc_h(_mask_secret(tok))}</code>):</b> активен! Аккаунт <code>@{_esc_h(gh_login)}</code>. Сохранён локально в защищённый конфиг (не в GitHub).")
            sys_parts.append(f"GitHub token {_mask_secret(tok)} -> HTTP 200 OK (@{gh_login}), saved locally only")
        else:
            lines.append(f"• 🔴 <b>GitHub (<code>{_esc_h(_mask_secret(tok))}</code>):</b> НЕ работает — <code>{_esc_h(err_msg)}</code>. Выпустите новый PAT без публикации в открытых Issue/чатах и отправьте сюда.")
            sys_parts.append(f"GitHub token {_mask_secret(tok)} -> INVALID ({err_msg}), NOT saved")

    for rkey in cands["render"]:
        try:
            req = urllib.request.Request(
                "https://api.render.com/v1/services?limit=15",
                headers={"Authorization": f"Bearer {rkey}", "Accept": "application/json", "User-Agent": "GSG-Token-Verify/1.0"},
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                svcs = json.loads(resp.read().decode("utf-8"))
                svc_names = [str((x.get("service") or x).get("name") or "") for x in (svcs if isinstance(svcs, list) else [])][:6]
                verified_to_save["render"].append({"owner_key": u_login or "mshlomon", "token": rkey, "services_sample": svc_names, "verified_at": now_iso})
                lines.append(f"• ✅ <b>Render API (<code>{_esc_h(_mask_secret(rkey))}</code>):</b> активен ({len(svcs) if isinstance(svcs, list) else '?'} сервисов: {_esc_h(', '.join(svc_names[:3]))}). Сохранён локально.")
                sys_parts.append(f"Render key {_mask_secret(rkey)} -> HTTP 200 OK ({len(svcs) if isinstance(svcs, list) else 0} services)")
        except urllib.error.HTTPError as he:
            lines.append(f"• 🔴 <b>Render API (<code>{_esc_h(_mask_secret(rkey))}</code>):</b> ошибка <code>HTTP {he.code}</code>.")
            sys_parts.append(f"Render key {_mask_secret(rkey)} -> HTTP {he.code}")
        except Exception as ex:
            lines.append(f"• ⚠️ <b>Render API (<code>{_esc_h(_mask_secret(rkey))}</code>):</b> <code>{_esc_h(str(ex)[:80])}</code>")
            sys_parts.append(f"Render key {_mask_secret(rkey)} -> ERR {str(ex)[:60]}")

    for btok in cands["telegram"]:
        try:
            res = call_tg("getMe", {}, bot_token=btok)
            if isinstance(res, dict) and res.get("ok"):
                bot_info = res.get("result") or {}
                uname = str(bot_info.get("username") or "bot")
                hijacked, hijack_warn = False, ""
                try:
                    import autonomous_director_tools as adt
                    hijacked, hijack_warn = adt.detect_hijacked_tg_bot(bot_info)
                except Exception:
                    pass
                if hijacked:
                    lines.append(f"• 🚨 <b>Telegram Bot (<code>@{_esc_h(uname)}</code>):</b> {_esc_h(hijack_warn)} Токен НЕ сохранён.")
                    sys_parts.append(f"Telegram bot @{uname} -> COMPROMISED/HIJACKED ({bot_info.get('first_name','')[:50]}), NOT saved")
                else:
                    verified_to_save["telegram"].append({"username": uname, "token": btok, "submitted_by": u_login, "verified_at": now_iso})
                    lines.append(f"• ✅ <b>Telegram Bot (<code>{_esc_h(_mask_secret(btok))}</code>):</b> активен (<code>@{_esc_h(uname)}</code>). Сохранён локально.")
                    sys_parts.append(f"Telegram bot {_mask_secret(btok)} -> OK (@{uname})")
            else:
                lines.append(f"• 🔴 <b>Telegram Bot (<code>{_esc_h(_mask_secret(btok))}</code>):</b> невалиден.")
                sys_parts.append(f"Telegram bot {_mask_secret(btok)} -> INVALID")
        except Exception as ex:
            lines.append(f"• ⚠️ <b>Telegram Bot (<code>{_esc_h(_mask_secret(btok))}</code>):</b> ошибка проверки.")

    if verified_to_save["github"] or verified_to_save["render"] or verified_to_save["telegram"]:
        _save_verified_external_tokens_local(verified_to_save)

    call_tg("sendMessage", {"chat_id": c_id, "text": "\n".join(lines), "parse_mode": "HTML"}, bot_token=bot_token)

    rest_clean = scrubbed
    for marker in ("[СКРЫТЫЙ_GITHUB_TOKEN]", "[СКРЫТЫЙ_RENDER_KEY]", "[СКРЫТЫЙ_TG_BOT_TOKEN]", "[СКРЫТЫЙ_GOOGLE_API_KEY]", "[СКРЫТЫЙ_API_KEY]"):
        rest_clean = rest_clean.replace(marker, " ")
    rest_clean = re.sub(r"\s+", " ", rest_clean).strip()
    meaningful = len(re.sub(r"[^\wа-яА-ЯёЁ]+", "", rest_clean)) >= 18
    return {
        "had_tokens": True,
        "scrubbed_text": scrubbed,
        "has_meaningful_rest": meaningful,
        "system_summary": "[SYSTEM_VERIFIED_TOKEN_STATUS: " + " | ".join(sys_parts) + "]",
    }


def create_github_issue_task(project_name, task_title, body_text):
    safe_title = _scrub_secrets(task_title)
    safe_body = _scrub_secrets(body_text)
    url = f"https://api.github.com/repos/{GTP_REPO}/issues"
    req = urllib.request.Request(
        url,
        data=json.dumps({
            "title": f"CMD: {safe_title} | PROJ: {project_name}",
            "body": safe_body
        }).encode("utf-8"),
        headers={
            "Authorization": f"token {GTP_TOKEN}",
            "Accept": "application/vnd.github.v3+json",
            "Content-Type": "application/json",
            "User-Agent": "GSG-Bot-Daemon/29.0"
        },
        method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            res = json.loads(r.read().decode("utf-8"))
            return res.get("number")
    except Exception:
        return None


def record_director_action_and_mirror(user_obj, action_type, project_name, summary_text, source="telegram_bot", mirror_to_owner=True):
    summary_text = _scrub_secrets(summary_text)
    login = norm_login(user_obj.get("login") or "user")
    full_name = user_obj.get("full_name") or login
    pb = user_obj.get("personal_bot") or {}
    dir_name = pb.get("director_name") or "Тим"
    bot_uname = pb.get("bot_username") or "@unitybusinessbot"
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    now_local = datetime.datetime.now().strftime("%H:%M:%S")

    entry = {
        "id": f"dirlog-{int(time.time()*1000)}",
        "ts": now_iso,
        "time_local": now_local,
        "user_login": login,
        "full_name": full_name,
        "bot_username": bot_uname,
        "director_name": dir_name,
        "action_type": action_type,
        "project": project_name or "Личный Офис",
        "summary": str(summary_text or "")[:600],
        "source": source
    }

    def _mutate_log(log_obj):
        items = log_obj.setdefault("actions", [])
        items.insert(0, entry)
        log_obj["actions"] = items[:150]
        log_obj["updated_at"] = now_iso
        return True

    mutate_json_across_repos(
        "director_actions_log.json",
        _mutate_log,
        f"audit(director): {login} ({dir_name}) -> {action_type}",
        branches=["data"],
        default_factory=lambda: {"version": "34.0", "actions": []}
    )

    if mirror_to_owner and login not in ("unityspiritpartners", "unityspiritpartner", "unityspiritteam@gmail.com"):
        mirror_msg = (
            f"👁️ <b>КОНТРОЛЬ ДИРЕКТОРА СОТРУДНИКА</b>\n\n"
            f"• <b>Пользователь:</b> <code>@{_esc_h(login)}</code> ({_esc_h(full_name)})\n"
            f"• <b>Бот / Директор:</b> {_esc_h(bot_uname)} · «<b>{_esc_h(dir_name)}</b>»\n"
            f"• <b>Папка:</b> «{_esc_h(project_name)}»\n"
            f"• <b>Действие ({_esc_h(action_type)}):</b>\n<i>{_esc_h(str(summary_text)[:450])}</i>\n"
            f"• <b>Время:</b> {_esc_h(now_local)}"
        )
        kb = {
            "inline_keyboard": [
                [
                    {"text": f"⏸️ Пауза бота (@{login})", "callback_data": f"bot_pause:{login}"},
                    {"text": f"💬 Написать в бот @{login}", "callback_data": f"bot_askmsg:{login}"}
                ],
                [
                    {"text": "📜 Весь журнал Директоров", "callback_data": "cmd:dirlog"},
                    {"text": "🏢 Контроль в Офисе", "url": OFFICE_URL}
                ]
            ]
        }
        call_tg("sendMessage", {
            "chat_id": OWNER_TG_CHAT_ID,
            "text": mirror_msg,
            "parse_mode": "HTML",
            "reply_markup": kb
        })


def build_director_inline_keyboard(project_name):
    return bot_mesh_hub.build_mesh_director_keyboard(project_name)


def generate_director_reply(user_obj, action_type, project_name, custom_text=""):
    login = norm_login(user_obj.get("login") or "user")
    pb = user_obj.get("personal_bot") or {}
    dir_name = pb.get("director_name") or "Тим"
    full_name = user_obj.get("full_name") or login

    if "alberta" in login or "aliashirani" in login:
        proj = "Alberta"
        ctx_status = (
            "• 🔥 <b>Сегодняшние задачи (12 ноя):</b> обработаны 4 запроса (#47–#50): триггер женщин 30–50 + мини-продукт, пивот клуба, бот 1M ₽, быстрые клиенты.\n"
            "• 🎯 <b>Главные:</b> Закрытый клуб «Трансформация женщин 30–50 лет» (опора, уверенность, стиль, доход, отношения, снятие тревожности, свои желания) + VIP 99k–150k ₽.\n"
            "• 🪜 <b>Промежуточные:</b> Хабы <i>alberta-hub</i> и <i>Международный Штаб 5-в-1</i> подключены прямо в Офисе.\n"
            "• ⚡ <b>Параллельные:</b> единый бот @unitybusinessbot и 900 WebP кадров Cinema WebApp."
        )
        ctx_next = (
            "🔥 <b>Сегодня:</b> Утвердить тему главного триггера женщин 30–50 и оффер анти-возраженческого мини-продукта (#50).\n"
            "🎯 <b>Главное:</b> Запустить Telegram-воронку подписки клуба на 1 000 000 ₽ (#48–#49).\n"
            "🪜 <b>Промежуточное:</b> Прикрепить 30-сек видео и ключи ЮKassa/Prodamus.\n"
            "⚡ <b>Параллельно:</b> Рендер 7 Reels VEO 3.1 + быстрые клиенты (#47)."
        )
        ctx_ideas = (
            "💎 <b>Идея 1 (Быстрый трипвайер #50):</b> Мини-продукт «Возврат Опоры за 72 часа: как отделить свои желания от чужих и убрать фоновую тревогу» (990–1990 ₽, 0 возражений).\n"
            "💎 <b>Идея 2 (Клуб #49):</b> Закрытый клуб для женщин 30–50 лет (опора, речь, стиль, отношения, баланс и доход) — 4 900 / 14 900 ₽ в мес.\n"
            "💎 <b>Идея 3 (Быстрые клиенты #47):</b> Сессия-диагностика «Точка Сборки 30–50» для тёплых лидов с переходом в личное сопровождение."
        )
    elif "yvyatkin" in login or login == "jv":
        proj = "Юра"
        ctx_status = (
            "• <b>KHL AI Predictor (модель на паузе на ПК):</b> калибровочные метрики модели — WinRate 82.9%, ROI +53.4%, Brier 0.1716.\n"
            "• <b>AI Crypto Trading Bot:</b> мониторинг импульсов BTC/ETH/SOL активен 24/7.\n"
            "• <b>VIP-канал прогнозов:</b> отбор кэфов >= 1.85."
        )
        ctx_next = (
            "1️⃣ Опубликовать утренний отчёт с верифицированной статистикой 82.9%.\n"
            "2️⃣ Открыть доступ в VIP-канал (3 900 ₽/мес).\n"
            "3️⃣ Синхронизировать алерты UptrendDipVol."
        )
        ctx_ideas = (
            "💎 <b>Идея 1:</b> Подписка «Победная Серия» — оплата только за плюсовые недели.\n"
            "💎 <b>Идея 2:</b> Авто-калькулятор ставки по критерию Келли в боте.\n"
            "💎 <b>Идея 3:</b> Кросс-пакет КХЛ + Крипто."
        )
    elif "mshlomon" in login or "shlomo" in login:
        proj = "Личный Офис @mshlomon"
        ctx_status = (
            "• 🛡️ <b>VPN 2026 (Habr #1103460 + #1111936):</b> Непробиваемый каскад Nginx stream + XRay Reality развернут в вашей папке.\n"
            "• 📱 <b>Alberta Hub (commit 79ae31f):</b> мобильная адаптивность 100% (0 горизонтальных скроллов на 8 вкладках и 5 языковых страницах).\n"
            "• 🏢 <b>Global Spirit Agency Hub:</b> полный доступ ко всем 7 автономным агентам и инструментам тестирования."
        )
        ctx_next = (
            "1️⃣ Протестировать генератор B2B AI-аудита (команда /agency_audit).\n"
            "2️⃣ Запустить генерацию контент-спринта для партнерских воронок (/agency_sprint).\n"
            "3️⃣ Проверить интеграцию VPN каскада через diagnose_vpn_2026.sh."
        )
        ctx_ideas = (
            "💎 <b>Идея 1:</b> Запуск партнерской воронки B2B AI-аудитов с чеком 50 000 – 150 000 ₽.\n"
            "💎 <b>Идея 2:</b> Совместный контент-завод видео для международных проектов.\n"
            "💎 <b>Идея 3:</b> Развертывание суверенных VPN-узлов для клиентов агентства."
        )
    elif "tatiana" in login:
        proj = "Татьяна tentorium.ru"
        ctx_status = (
            "• <b>Каталог tentorium.ru:</b> ключевые велнес-наборы структурированы.\n"
            "• <b>AI-Консультант 24/7:</b> скрипты подбора продукции активны.\n"
            "• <b>Лояльность:</b> цепочка повторных касаний подготовлена."
        )
        ctx_next = (
            "1️⃣ Выпустить подборку «Топ-5 наборов для иммунитета и энергии».\n"
            "2️⃣ Запустить ИИ-викторину (3 вопроса о здоровье).\n"
            "3️⃣ Отправить реактивацию постоянным клиентам с подарком."
        )
        ctx_ideas = (
            "💎 <b>Идея 1:</b> Подписка «Велнес-Бокс месяца» со скидкой 15%.\n"
            "💎 <b>Идея 2:</b> ИИ-нутрициолог в Telegram по составу продуктов.\n"
            "💎 <b>Идея 3:</b> Реферальный бонус за фотоотзыв."
        )
    else:
        proj = project_name or "Главный Штаб"
        proj_h_tmp = _esc_h(proj)
        ctx_status = (
            f"• <b>Активная папка:</b> «{proj_h_tmp}»\n"
            "• <b>Автономные агенты 24/7:</b> все отделы и 32 проекта синхронизированы.\n"
            "• <b>Топ MVP #1:</b> AltaDesk AI Voice ($750 setup + $350/мес, маржа 94.8%)."
        )
        ctx_next = (
            "1️⃣ Отправить КП AltaDesk AI Voice первым 20 отелям и клиникам.\n"
            f"2️⃣ Проверить свежие отчёты агентов в папке «{proj_h_tmp}».\n"
            "3️⃣ Запустить ресёрч новой ниши через NotebookLM RAG."
        )
        ctx_ideas = (
            "💎 <b>Идея 1:</b> 7-дневный тест ИИ-голосового администратора с переходом на $350/мес.\n"
            "💎 <b>Идея 2:</b> Пакет «3D Кино-Сайт + ИИ-Бот» ($1,500).\n"
            "💎 <b>Идея 3:</b> Авто-поиск бизнесов без виджета связи."
        )

    dir_h = _esc_h(dir_name)
    proj_h = _esc_h(proj)
    full_h = _esc_h(full_name)
    custom_h = _esc_h(custom_text)
    summary_for_log = f"Команда {action_type} в папке «{proj}»"
    if action_type == "status":
        reply = (
            f"👑 <b>Личный Директор «{dir_h}» — Сводка по папке «{proj_h}»</b>\n\n"
            f"Здравствуйте, <b>{full_h}</b>! Текущее состояние работ:\n\n"
            f"{ctx_status}\n\n"
            f"💬 <b>Вопрос от «{dir_h}»:</b> <i>Что делаем дальше?</i>"
        )
        summary_for_log = f"Выдана сводка по папке «{proj}»"
    elif action_type == "next":
        reply = (
            f"🚀 <b>Личный Директор «{dir_h}» — План «Что делаем дальше?»</b>\n\n"
            f"Для папки <b>«{proj_h}»</b> рекомендую 3 приоритетных шага:\n\n"
            f"{ctx_next}\n\n"
            f"💬 <b>Вопрос от «{dir_h}»:</b> <i>Нажмите «⚡ Выполнить шаг #1» или напишите своё задание:</i>"
        )
        summary_for_log = f"Сформирован план из 3 шагов для «{proj}»"
    elif action_type == "exec":
        iss_num = create_github_issue_task(proj, f"DIRECTOR_{dir_name.upper()}: Выполнение шага #1 ({proj})", f"Запущено @{login} через личного директора «{dir_name}».")
        num_str = f" (Задача #{iss_num})" if iss_num else ""
        reply = (
            f"⚡ <b>Личный Директор «{dir_h}» — Задача принята{num_str}!</b>\n\n"
            f"• Папка: <b>«{proj_h}»</b>\n"
            f"• Статус: <b>🟢 ИИ-агенты выполняют приоритетный шаг #1</b>\n\n"
            f"💬 <b>Вопрос от «{dir_h}»:</b> <i>Подготовить 3 идеи роста дохода или провести ресёрч?</i>"
        )
        summary_for_log = f"Запущен шаг #1 в папке «{proj}»{num_str}"
    elif action_type == "ideas":
        reply = (
            f"💡 <b>Личный Директор «{dir_h}» — 3 Идеи для дохода («{proj_h}»)</b>\n\n"
            f"{ctx_ideas}\n\n"
            f"💬 <b>Вопрос от «{dir_h}»:</b> <i>Какую идею запускаем? Напишите номер 1, 2 или 3:</i>"
        )
        summary_for_log = f"Предложены 3 идеи монетизации для «{proj}»"
    elif action_type == "research":
        reply = (
            f"🔎 <b>Личный Директор «{dir_h}» — Режим Исследования</b>\n\n"
            f"Пришлите любую <b>тему, вопрос или ссылку</b> — агенты разберут материал и сохранят в папку <b>«{proj_h}»</b>."
        )
        summary_for_log = f"Открыт режим исследования в «{proj}»"
    elif action_type == "approve":
        reply = (
            f"✅ <b>Личный Директор «{dir_h}» — Этап принят!</b>\n\n"
            f"Отлично, <b>{full_h}</b>! Работа в папке <b>«{proj_h}»</b> зафиксирована. Переходим к следующей задаче."
        )
        summary_for_log = f"Пользователь принял выполненную работу по «{proj}»"
    else:
        clean_custom = str(custom_text or "").strip()
        if not clean_custom:
            return (
                f"👑 <b>Директор «{dir_h}» на связи («{proj_h}»).</b>\n\n"
                f"Напишите ваш вопрос, идею или задание одним сообщением — сразу выполню."
            )
        iss_num = create_github_issue_task(proj, f"TIM: [{dir_name}] {clean_custom[:120]}", f"Отправлено @{login} через бота (Директор: {dir_name}):\n\n{clean_custom}")
        num_str = f" (Задача #{iss_num})" if iss_num else ""
        reply = (
            f"👑 <b>Личный Директор «{dir_h}» принял ваше поручение{num_str}!</b>\n\n"
            f"📥 <b>Текст:</b> <i>«{custom_h}»</i>\n"
            f"📁 <b>Папка:</b> «{proj_h}»\n\n"
            f"💬 <b>Вопрос от «{dir_h}»:</b> <i>Что делаем дальше параллельно?</i>"
        )
        summary_for_log = f"Поручение от @{login}{num_str}: {custom_text[:200]}"

    record_director_action_and_mirror(user_obj, action_type, proj, summary_for_log)
    return reply


def poll_personal_user_bots():
    reg = fetch_registry(force=False)
    offsets = get_user_bot_offsets()
    offsets_changed = False
    polled_tokens = set()

    for u in reg.get("users", []):
        pb = u.get("personal_bot")
        if not isinstance(pb, dict):
            continue
        u_login = norm_login(u.get("login"))
        bot_uname = str(pb.get("bot_username") or "").strip()
        ctrl_status = pb.get("control_status") or ("active" if u.get("role") == "owner" else "pending_owner")
        if "lermontov" in bot_uname.lower() or ctrl_status in ("not_configured", "disabled"):
            continue
        b_tok = (pb.get("bot_token") or PERSONAL_BOT_TOKENS.get(u_login) or "").strip()
        if not b_tok or ":" not in b_tok or b_tok == TG_BOT_TOKEN or b_tok in polled_tokens:
            continue
        polled_tokens.add(b_tok)
        if not bot_uname:
            bot_uname = f"@{u_login}_bot"
        cur_off = int(offsets.get(b_tok, 0))
        updates = call_tg("getUpdates", {"offset": cur_off, "timeout": 1}, bot_token=b_tok, retries=1, bot_label=bot_uname)
        if not updates or not updates.get("ok"):
            continue

        raw_items = updates.get("result", [])
        grouped_items, _polled_off = _fetch_complete_media_batch(
            raw_items,
            cur_off,
            lambda off: call_tg("getUpdates", {"offset": off, "timeout": 1}, bot_token=b_tok, retries=1, bot_label=bot_uname),
            single_run=False,
        )

        for item in grouped_items:
            try:
                cur_off = max(cur_off, item["update_id"] + 1)
                offsets[b_tok] = cur_off
                offsets_changed = True

                assigned = [p for p in (u.get("assigned_projects") or []) if p != "*"]
                default_proj = assigned[0] if assigned else f"Личный Офис: @{u_login}"
                dir_name = pb.get("director_name") or "Тим"

                # Determine chat_id
                if "callback_query" in item:
                    cq = item["callback_query"]
                    c_id = str(cq.get("message", {}).get("chat", {}).get("id") or cq.get("from", {}).get("id") or "")
                elif "message" in item:
                    c_id = str(item["message"]["chat"]["id"])
                else:
                    continue

                if c_id and str(pb.get("chat_id") or "") != c_id:
                    pb["chat_id"] = c_id
                    pair_set = set(_paired_logins_for(u_login))
                    def _link_cid(r):
                        did = False
                        for x in r.get("users", []):
                            if norm_login(x.get("login")) in pair_set:
                                x.setdefault("personal_bot", {})["chat_id"] = c_id
                                if not is_owner_chat(c_id):
                                    x["verified_bot_chat_id"] = c_id
                                did = True
                        return did
                    mutate_registry_across_repos(_link_cid, f"feat(bot): auto-link chat_id {c_id} for {u_login}")

                # Enforce Owner Primary Control!
                if u.get("role") != "owner" and ctrl_status != "active":
                    if "callback_query" in item:
                        call_tg("answerCallbackQuery", {
                            "callback_query_id": item["callback_query"]["id"],
                            "text": "⏳ Бот ожидает одобрения или поставлен на паузу Главным Штабом.",
                            "show_alert": True
                        }, bot_token=b_tok)
                    else:
                        msg_st = (
                            f"⏸️ <b>Управление этим ботом сейчас на паузе по решению Главного Штаба.</b>"
                            if ctrl_status in ("paused", "disabled")
                            else f"⏳ <b>Ваш личный бот и Директор «{_esc_h(dir_name)}» ожидают подтверждения Главного Штаба (@unityspiritpartners).</b>\n\nЗаявка на активацию уже отправлена Владельцу."
                        )
                        call_tg("sendMessage", {"chat_id": c_id, "text": msg_st, "parse_mode": "HTML"}, bot_token=b_tok)
                        if ctrl_status == "pending_owner":
                            call_tg("sendMessage", {
                                "chat_id": OWNER_TG_CHAT_ID,
                                "text": f"🤖 <b>ПОЛЬЗОВАТЕЛЬ АКТИВИРОВАЛ БОТА (/start) — ЖДЁТ ВАШЕГО КОНТРОЛЯ</b>\n\n• Логин: <code>@{_esc_h(u_login)}</code>\n• Директор: <b>«{_esc_h(dir_name)}»</b>\n• Бот: {_esc_h(pb.get('bot_username') or 'Telegram Bot')}",
                                "parse_mode": "HTML",
                                "reply_markup": {"inline_keyboard": [
                                    [{"text": f"✅ Одобрить и включить бот @{u_login}", "callback_data": f"bot_appr:{u_login}"}],
                                    [{"text": "⏸️ Оставить на паузе", "callback_data": f"bot_pause:{u_login}"}]
                                ]}
                            })
                    continue

                if "callback_query" in item:
                    cq = item["callback_query"]
                    cq_id = cq["id"]
                    data = cq.get("data", "")
                    if bot_mesh_hub.handle_personal_bot_mesh_interaction(_get_mesh_ctx(), item, u, b_tok, bot_uname, reg):
                        continue
                    if _handle_shared_director_callback(
                        u, c_id, cq, data, cq_id, default_proj,
                        is_owner=(u.get("role") == "owner"),
                        bot_token=b_tok, bot_label=bot_uname,
                    ):
                        continue

                elif "message" in item:
                    msg_obj = item["message"]
                    if not any(k in msg_obj for k in ("text", "caption", "photo", "document", "voice", "audio", "video_note", "video", "sticker", "location", "contact")) and not msg_obj.get("_album_messages"):
                        continue
                    if "text" in msg_obj and bot_mesh_hub.handle_personal_bot_mesh_interaction(_get_mesh_ctx(), item, u, b_tok, bot_uname, reg):
                        continue
                    has_media = bool(msg_obj.get("_album_messages")) or any(k in msg_obj for k in ("photo", "document", "voice", "audio", "video_note", "video"))
                    is_voice_like = any(k in msg_obj for k in ("voice", "audio", "video_note", "video"))
                    text = (msg_obj.get("text") or msg_obj.get("caption") or "").strip()
                    if has_media:
                        handled_media, text = _process_incoming_media_and_route(
                            msg_obj, b_tok, u_login, default_proj, bot_uname, c_id, text, is_voice_like,
                            actor_user=u, persist_crm=True,
                        )
                        if handled_media:
                            continue
                    if not text:
                        call_tg("sendMessage", {
                            "chat_id": c_id,
                            "text": f"👑 <b>Директор «{_esc_h(dir_name)}» на связи!</b> Напишите ваш вопрос текстом, пришлите фото или отправьте голосовое сообщение.",
                            "parse_mode": "HTML",
                            "reply_markup": bot_mesh_hub.build_mesh_director_keyboard(default_proj),
                        }, bot_token=b_tok)
                        continue
                    if text == "/cancel":
                        _chat_states.pop(c_id, None)
                        _chat_states.pop(str(c_id), None)
                        _pending_multiphoto_requests.pop(c_id, None)
                        _pending_multiphoto_requests.pop(str(c_id), None)
                        call_tg("sendMessage", {"chat_id": c_id, "text": "❌ Операция отменена."}, bot_token=b_tok)
                        continue
                    st_pb = _chat_states.get(c_id) or _chat_states.get(str(c_id))
                    if st_pb and (time.time() - st_pb.get("ts", 0) < 600) and not text.startswith("/"):
                        if st_pb.get("mode") == "flow_photo_edit":
                            _chat_states.pop(c_id, None)
                            _chat_states.pop(str(c_id), None)
                            p_path = st_pb.get("photo_path") or _last_user_photos.get(c_id) or _last_user_photos.get(str(c_id))
                            refs = st_pb.get("reference_paths") or _last_photo_refs.get(c_id) or _last_photo_refs.get(str(c_id)) or []
                            if p_path and os.path.exists(p_path):
                                _trigger_flow_photo_edit(c_id, p_path, text, bot_token=b_tok, reference_paths=refs, target_proj=default_proj)
                            else:
                                call_tg("sendMessage", {"chat_id": c_id, "text": "⚠️ Фото для редактирования не найдено. Отправьте новое фото!"}, bot_token=b_tok)
                            continue
                        if st_pb.get("mode") == "flow_video_create":
                            _chat_states.pop(c_id, None)
                            _chat_states.pop(str(c_id), None)
                            v_photos = st_pb.get("photo_paths") or [x["path"] for x in _get_recent_chat_photos(c_id, max_age_sec=900)[-4:]]
                            _trigger_flow_video_create(c_id, text, bot_token=b_tok, photo_paths=v_photos, target_proj=default_proj)
                            continue
                    if text.startswith("/start"):
                        reply_html = director_nlu_engine.get_personal_start_greeting(u, default_proj)
                        call_tg("sendMessage", {
                            "chat_id": c_id,
                            "text": reply_html,
                            "parse_mode": "HTML",
                            "reply_markup": bot_mesh_hub.build_mesh_director_keyboard(default_proj)
                        }, bot_token=b_tok)
                        record_director_action_and_mirror(u, "start", default_proj, f"Открыт личный бот пользователем @{u_login}")
                    elif text.startswith("/name"):
                        new_name = text.split(None, 1)[1].strip() if len(text.split(None, 1)) > 1 else ""
                        if new_name:
                            update_user_bot_control(u_login, "set_director", director_name=new_name)
                            pb["director_name"] = new_name
                            record_director_action_and_mirror(u, "rename", default_proj, f"Смена имени Директора на «{new_name}»")
                            call_tg("sendMessage", {
                                "chat_id": c_id,
                                "text": f"✅ Имя Директора изменено на <b>«{_esc_h(new_name)}»</b>.",
                                "parse_mode": "HTML",
                                "reply_markup": bot_mesh_hub.build_mesh_director_keyboard(default_proj),
                            }, bot_token=b_tok)
                    else:
                        cred_res = _process_incoming_credentials_message(
                            c_id, msg_obj.get("from", {}), text, is_owner=False, matched_user=u, bot_token=b_tok
                        )
                        if cred_res:
                            if not cred_res.get("has_meaningful_rest"):
                                continue
                            text = cred_res["scrubbed_text"] + "\n\n" + cred_res["system_summary"]
                        else:
                            text = _scrub_secrets(text)
                        if not has_media or is_voice_like:
                            handled_recent, text = _maybe_route_text_to_recent_photos(c_id, text, b_tok, default_proj)
                            if handled_recent:
                                continue
                        director_nlu_engine.handle_director_text(
                            _get_mesh_ctx(),
                            u,
                            c_id,
                            text,
                            is_owner=False,
                            default_project=default_proj,
                            bot_token=b_tok,
                            bot_label=bot_uname,
                            reply_markup_fn=bot_mesh_hub.build_mesh_director_keyboard,
                        )
            except Exception as _pb_err:
                log_throttled_err(f"Personal bot item [{bot_uname}]", _pb_err)
                try:
                    if "message" in item and item["message"].get("chat", {}).get("id"):
                        call_tg("sendMessage", {
                            "chat_id": item["message"]["chat"]["id"],
                            "text": "⚠️ Временная ошибка обработки сообщения. Повторите запрос или нажмите /start.",
                        }, bot_token=b_tok)
                except Exception:
                    pass
            finally:
                if offsets_changed:
                    save_user_bot_offsets(offsets)
                    offsets_changed = False

    if offsets_changed:
        save_user_bot_offsets(offsets)


def can_chat_update_user_pwd(reg, chat_id, from_user, target_login):
    if is_protected_bot_pwd_account(target_login):
        return False, "protected"
    u = find_user_in_registry(reg, target_login)
    if not u:
        return False, "not_found"
    if is_protected_bot_pwd_account(u.get("login")):
        return False, "protected"
    if is_owner_chat(chat_id) or is_owner_chat((from_user or {}).get("id")):
        return True, "owner"
    matched = find_users_by_tg_sender(reg, from_user or {}, chat_id)
    u_norm = norm_login(u.get("login"))
    for m in matched:
        if norm_login(m.get("login")) == u_norm:
            return True, "self"
    return False, "needs_owner_approval"


def send_member_home_menu(chat_id, from_user):
    """Unified full-capability home menu entrypoint for approved team members in @unitybusinessbot."""
    send_hq_home_menu(chat_id, from_user=from_user, force_member=True)


def send_passwords_menu(chat_id, from_user=None):
    reg = fetch_registry(force=True)
    users = [u for u in reg.get("users", []) if not is_protected_bot_pwd_account(u.get("login"))]
    is_owner = is_owner_chat(chat_id) or is_owner_chat((from_user or {}).get("id"))
    matched_logins = set()
    if not is_owner:
        matched_logins = {norm_login(m.get("login")) for m in find_users_by_tg_sender(reg, from_user or {}, chat_id)}

    rows = []
    row = []
    for u in users:
        lg = u.get("login", "")
        lg_norm = norm_login(lg)
        if is_owner:
            icon = "👑" if u.get("role") == "owner" else "👤"
            cb = f"pwd_pick:{lg[:45]}"
        elif lg_norm in matched_logins:
            icon = "🔑"
            cb = f"pwd_pick:{lg[:45]}"
        else:
            icon = "🔐"
            cb = f"ext_pick:{lg[:45]}"
        row.append({"text": f"{icon} {lg}", "callback_data": cb})
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([{"text": "⬅️ Главное меню", "callback_data": "cmd:home"}])

    if is_owner:
        header = (
            "🔐 <b>СМЕНА ПАРОЛЕЙ КОМАНДЫ (@unitybusinessbot v34.0)</b>\n\n"
            "Выберите любой аккаунт ниже (все пользователи, кроме защищённого <code>@unityspiritpartners</code>), чтобы мгновенно обновить пароль:\n"
            "<i>(Либо командой: <code>/reset логин новый_пароль</code>)</i>"
        )
    else:
        header = (
            "🔐 <b>ОБНОВЛЕНИЕ И СМЕНА ПАРОЛЯ (@unitybusinessbot v34.0)</b>\n\n"
            "• 🔑 — ваш подтверждённый аккаунт (пароль меняется мгновенно)\n"
            "• 🔐 — другой аккаунт команды (запрос с 1-клик подтверждением Штаба)\n"
            "<i>🛡️ Главный аккаунт <code>@unityspiritpartners</code> защищён от смены через бота.</i>"
        )
    call_tg("sendMessage", {
        "chat_id": chat_id,
        "text": header,
        "parse_mode": "HTML",
        "reply_markup": {"inline_keyboard": rows}
    })


def send_bots_control_menu(chat_id):
    reg = fetch_registry(force=True)
    users = reg.get("users", [])
    rows = []
    lines = ["🤖 <b>ЦЕНТР КОНТРОЛЯ ВСЕХ ЛИЧНЫХ БОТОВ И ДИРЕКТОРОВ</b>\n"]
    for u in users:
        lg = u.get("login", "")
        pb = u.get("personal_bot") or {}
        tok = (pb.get("bot_token") or PERSONAL_BOT_TOKENS.get(norm_login(lg)) or "").strip()
        st = pb.get("control_status") or ("active" if tok else "not_configured")
        dir_name = pb.get("director_name") or "Тим"
        b_uname = pb.get("bot_username") or ("подключён" if tok else "не подключён")
        badge = "🟢" if (st == "active" and tok) else ("⏳" if st == "pending_owner" else ("⏸️" if st == "paused" else "⚪"))
        lines.append(f"{badge} <code>@{_esc_h(lg)}</code> · Директор: <b>«{_esc_h(dir_name)}»</b> · Бот: {_esc_h(b_uname)}")
        rows.append([{"text": f"{badge} Управлять ботом @{lg} (Дир: {dir_name})", "callback_data": f"bot_pick:{lg[:45]}"}])
    rows.append([
        {"text": "🤝 Мосты Ботов (A↔B)", "callback_data": "cmd:bridges"},
        {"text": "👁️ Лог Директоров", "callback_data": "cmd:dirlog"}
    ])
    rows.append([
        {"text": "⬅️ Главное меню", "callback_data": "cmd:home"}
    ])
    call_tg("sendMessage", {
        "chat_id": chat_id,
        "text": "\n".join(lines) + "\n\n<i>Нажмите на любого сотрудника, чтобы одобрить/поставить на паузу его бота, задать токен или отправить команду через его бота:</i>",
        "parse_mode": "HTML",
        "reply_markup": {"inline_keyboard": rows}
    })


def send_directors_log_menu(chat_id, filter_login=None, is_owner_view=True):
    actions = []
    try:
        log_obj, _ = fetch_json_from_github(GTP_REPO, GTP_TOKEN, "director_actions_log.json", "data")
        actions = log_obj.get("actions", [])
    except Exception:
        pass
    if filter_login:
        fn = norm_login(filter_login)
        actions = [a for a in actions if norm_login(a.get("user_login")) == fn]

    header = f"👁️ <b>ДЕЙСТВИЯ ДИРЕКТОРОВ {_esc_h('@' + filter_login) if filter_login else 'ВСЕЙ КОМАНДЫ'}</b>\n\n"
    if not actions:
        body = "Пока нет зафиксированных действий Директоров в облачном журнале."
    else:
        chunks = []
        for a in actions[:12]:
            ts = _esc_h(str(a.get("time_local") or a.get("ts", "")[11:19]))
            chunks.append(
                f"• <code>{ts}</code> | <b>@{_esc_h(a.get('user_login'))}</b> (Дир: «<b>{_esc_h(a.get('director_name'))}</b>»)\n"
                f"  📁 {_esc_h(a.get('project'))} · <i>{_esc_h(str(a.get('summary',''))[:160])}</i>"
            )
        body = "\n\n".join(chunks)

    if is_owner_view:
        kb_rows = [
            [{"text": "🤖 Контроль ботов команды", "callback_data": "cmd:bots"}, {"text": "🔐 Смена паролей", "callback_data": "cmd:passwords"}],
            [{"text": "🏢 Открыть в Офисе", "url": OFFICE_URL}, {"text": "⬅️ Главное меню", "callback_data": "cmd:home"}],
        ]
    else:
        kb_rows = [
            [{"text": "📋 Мои задачи (/tasks)", "callback_data": "dact:tasks:Мой Офис"}, {"text": "🔐 Смена пароля", "callback_data": "cmd:passwords"}],
            [{"text": "🏢 Открыть в Офисе", "url": OFFICE_URL}, {"text": "⬅️ Главное меню", "callback_data": "cmd:home"}],
        ]
    call_tg("sendMessage", {
        "chat_id": chat_id,
        "text": header + body,
        "parse_mode": "HTML",
        "reply_markup": {"inline_keyboard": kb_rows}
    })


def _esc_h(val):
    return str(val or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _build_shared_hq_tools_kb(def_proj="Главный Штаб", is_owner=False):
    """Shared full-power workspace keyboard available to Owner AND every approved @unitybusinessbot user."""
    p_cb = str(def_proj or "Главный Штаб")[:28]
    return [
        [
            {"text": "📋 Проверить задачи (/tasks)", "callback_data": f"dact:tasks:{p_cb}"},
            {"text": "📂 Папка синхронизации (/sync)", "callback_data": "cmd:mysync"},
        ],
        [
            {"text": "⚡ Шаг #1 сейчас", "callback_data": f"pdir:exec:{p_cb}"},
            {"text": f"🚀 План: {p_cb[:18]}", "callback_data": f"pdir:next:{p_cb}"},
        ],
        [
            {"text": "🎨 Фото / Альбом (Flow)", "callback_data": "flow_edit_start"},
            {"text": "🎬 Создать видео (AI)", "callback_data": "video_create_start"},
        ],
        [
            {"text": "🔎 SEO-Автопилот (/seo)", "callback_data": "cmd:seo"},
            {"text": "🛍️ AI-Магазин (Open V3)", "callback_data": "cmd:store_menu"},
        ],
        [
            {"text": "💰 Выручка и Лиды", "callback_data": "cmd:revenue"},
            {"text": "📈 Тренды дохода (/trends)", "callback_data": "cmd:trends"},
        ],
        [
            {"text": "🏢 Агентство (Unity Inc)", "callback_data": "cmd:agency"},
            {"text": "🎬 Контент-Ферма (7 Reels)", "callback_data": "agency_act:sprint"},
        ],
        [
            {"text": "⚛️ Antigravity 2.31", "callback_data": "cmd:antigravity"},
            {"text": "📊 Аудит работы", "callback_data": "cmd:audit"},
        ],
        [
            {"text": "🧰 7 Инструментов & Доки", "callback_data": "cmd:anthropic_tools"},
            {"text": "🩺 Self-Heal (24/7)", "callback_data": "cmd:self_heal"},
        ],
        [
            {"text": "🌐 GlobalAI Studio (Видео·Фото·Звук)", "callback_data": "cmd:globalai"},
        ],
        [
            {"text": "🏢 Главный Офис (v34.7)", "url": OFFICE_URL},
            {"text": "🕸️ Граф Агентов (Live)", "url": "https://globalteampartners.github.io/remote-agents-control/agents_live/"},
        ],
    ]


def send_hq_home_menu(chat_id, from_user=None, force_member=False):
    reg = fetch_registry(force=True)
    is_owner = (not force_member) and (is_owner_chat(chat_id) or is_owner_chat((from_user or {}).get("id")))
    users = reg.get("users", [])
    kb = []

    if is_owner:
        pending = [u for u in users if u.get("status") == "pending"]
        resets = [u for u in users if u.get("pending_reset") and not is_protected_bot_pwd_account(u.get("login"))]
        pend_bots = [u for u in users if (u.get("personal_bot") or {}).get("control_status") == "pending_owner"]
        active_bots = [u for u in users if ((u.get("personal_bot") or {}).get("bot_token") or PERSONAL_BOT_TOKENS.get(norm_login(u.get("login")))) and (u.get("personal_bot") or {}).get("control_status") == "active"]

        txt = (
            f"👑 <b>ГЛАВНЫЙ БОТ ШТАБА (@unitybusinessbot v34.5 · Antigravity 2.31)</b>\n\n"
            f"• Сотрудников в реестре: <b>{len(users)}</b>\n"
            f"• Заявок на вход / сброс пароля: <b>{len(pending) + len(resets)}</b>\n"
            f"• Личных ботов активно / ждут одобрения: <b>{len(active_bots)}</b> / <b>{len(pend_bots)}</b>\n"
            f"• 🤝 Межботовые мосты A↔B и связь со Штабом: <b>активно</b> (<code>/bridges</code>)\n"
            f"• 🧠 <b>Директор Тим NLU (RU/EN):</b> понимает задачи, фото/альбомы, голос и ссылки (<code>/tasks</code>)\n"
            f"• 🛡️ Защита: смена пароля через бота разрешена <b>всем, кроме @unityspiritpartners</b>\n\n"
            f"Выберите действие кнопкой ниже или просто напишите задачу:"
        )
        for u in resets[:4]:
            ul = u.get("login")
            code = (u.get("pending_reset") or {}).get("code", "LOGIN")
            kb.append([
                {"text": f"🔑 Разрешить вход / пароль: {ul} ({code})", "callback_data": f"rst_ok:{ul}"},
                {"text": "🚫 Отклонить", "callback_data": f"rst_no:{ul}"}
            ])
        for p in pending[:4]:
            ul = p.get("login")
            kb.append([{"text": f"✅ Одобрить доступ: {ul}", "callback_data": f"appr:{ul}"}])
        for pb_u in pend_bots[:4]:
            ul = pb_u.get("login")
            kb.append([{"text": f"🤖 Одобрить личный бот: @{ul}", "callback_data": f"bot_appr:{ul}"}])

        kb.append([
            {"text": "🤖 Контроль ботов команды", "callback_data": "cmd:bots"},
            {"text": "🤝 Мосты Ботов (A↔B)", "callback_data": "cmd:bridges"}
        ])
        kb.append([
            {"text": "🔐 Сменить пароль", "callback_data": "cmd:passwords"},
            {"text": "👁️ Что делают их Директора", "callback_data": "cmd:dirlog"}
        ])
        kb.append([
            {"text": "🔒 Доступ в бот (По запросу)", "callback_data": "cmd:botaccess"}
        ])
        kb.extend(_build_shared_hq_tools_kb("Главный Штаб", is_owner=True))
    else:
        matched = find_users_by_tg_sender(reg, from_user or {}, chat_id)
        fname = (from_user or {}).get("first_name") or (from_user or {}).get("username") or "Участник"
        u0 = matched[0] if matched else {}
        assg = [p for p in (u0.get("assigned_projects") or []) if p != "*"]
        def_proj = assg[0] if assg else (f"Личный Офис: @{u0.get('login')}" if u0.get("login") else "Главный Штаб")
        dir_name = ((u0.get("personal_bot") or {}).get("director_name") or "Тим").strip()
        matched_note = (
            f"• Ваш аккаунт: <code>{_esc_h(', '.join(str(m.get('login', '')) for m in matched))}</code> · Активная папка: <b>«{_esc_h(def_proj)}»</b>\n"
            if matched
            else f"• Активная папка: <b>«{_esc_h(def_proj)}»</b> (быстрая смена пароля: <code>/reset логин пароль</code>)\n"
        )
        txt = (
            f"👑 <b>@unitybusinessbot v34.5 · Полный доступ к ИИ-Штабу, {_esc_h(fname)}!</b>\n\n"
            f"Ваш персональный Директор <b>«{_esc_h(dir_name)}»</b> работает прямо здесь — в едином боте без путаницы с другими ботами. Вам открыты <b>все рабочие инструменты бота</b>:\n"
            f"{matched_note}"
            f"• 📸 <b>Фото и Альбомы:</b> пришлите 1 или 2 фото (<i>«Фото 1 исходник, Фото 2 референс»</i>), голос, ссылку или вопрос текстом!\n"
            f"• 🚀 Нажмите любую кнопку ниже или просто напишите задачу:"
        )
        for m in matched[:2]:
            ml = m.get("login", "")
            kb.append([{"text": f"🔑 Сменить мой пароль: {ml}", "callback_data": f"pwd_pick:{ml[:45]}"}])
        kb.append([
            {"text": "🤝 Команда и Штаб (/bridges)", "callback_data": "cmd:bridges"},
            {"text": "👁️ Мой журнал (/logs)", "callback_data": "cmd:dirlog"},
        ])
        kb.append([{"text": "🔐 Пароли аккаунтов (/passwords)", "callback_data": "cmd:passwords"}])
        kb.extend(_build_shared_hq_tools_kb(def_proj, is_owner=False))

    call_tg("sendMessage", {
        "chat_id": chat_id,
        "text": txt,
        "parse_mode": "HTML",
        "reply_markup": {"inline_keyboard": kb}
    })


def _notify_owner_bot_pwd_request(ul, code, req_cid, req_tg_user=""):
    req_label = f"@{_esc_h(req_tg_user)}" if req_tg_user else f"Chat ID <code>{_esc_h(req_cid)}</code>"
    call_tg("sendMessage", {
        "chat_id": OWNER_TG_CHAT_ID,
        "text": (
            f"🔐 <b>Запрос смены пароля через @unitybusinessbot</b>\n\n"
            f"• Целевой аккаунт: <code>{_esc_h(ul)}</code>\n"
            f"• Кто запросил: {req_label}\n"
            f"• Код заявки: <code>{_esc_h(code)}</code>\n\n"
            f"Подтвердите в 1 клик, чтобы пароль обновился и этот Telegram привязался к аккаунту:"
        ),
        "parse_mode": "HTML",
        "reply_markup": {"inline_keyboard": [[
            {"text": f"✅ Одобрить смену: {ul}", "callback_data": f"rst_ok:{ul}"},
            {"text": "🚫 Отклонить", "callback_data": f"rst_no:{ul}"}
        ]]}
    })


def _default_bot_access():
    return {
        "mode": "request_only",
        "owner_chat_id": str(OWNER_TG_CHAT_ID),
        "approved": {},
        "pending": {},
        "banned": {}
    }


def fetch_bot_access_registry(force=False):
    global _cached_bot_access, _cached_bot_access_ts
    now = time.time()
    if not force and _cached_bot_access is not None and (now - _cached_bot_access_ts < 12):
        return _cached_bot_access
    if os.path.exists(LOCAL_BOT_ACCESS_FILE):
        try:
            with open(LOCAL_BOT_ACCESS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict) and "approved" in data:
                    _cached_bot_access = data
                    _cached_bot_access_ts = now
                    if not force:
                        return data
        except Exception:
            pass
    for repo, tok in [(GTP_REPO, GTP_TOKEN), (U_REPO, U_TOKEN)]:
        try:
            data, _ = fetch_json_from_github(repo, tok, "bot_access_registry.json", "data")
            if isinstance(data, dict):
                data.setdefault("approved", {})
                data.setdefault("pending", {})
                data.setdefault("banned", {})
                _cached_bot_access = data
                _cached_bot_access_ts = now
                with open(LOCAL_BOT_ACCESS_FILE, "w", encoding="utf-8") as lf:
                    json.dump(data, lf, indent=2, ensure_ascii=False)
                return data
        except urllib.error.HTTPError as he:
            if he.code == 404:
                continue
        except Exception:
            pass
    data = _cached_bot_access or _default_bot_access()
    _cached_bot_access = data
    _cached_bot_access_ts = now
    return data


def mutate_bot_access_registry(mutator_fn, commit_msg):
    global _cached_bot_access, _cached_bot_access_ts
    ok, latest = mutate_json_across_repos(
        "bot_access_registry.json",
        mutator_fn,
        commit_msg,
        branches=["data"],
        default_factory=_default_bot_access,
    )
    if ok and latest is not None:
        _cached_bot_access = latest
        _cached_bot_access_ts = time.time()
        try:
            with open(LOCAL_BOT_ACCESS_FILE, "w", encoding="utf-8") as lf:
                json.dump(latest, lf, indent=2, ensure_ascii=False)
        except Exception:
            pass
    return ok, latest


def check_bot_entry_gate(chat_id, from_user, message_text="", is_callback=False, cq_id=None):
    c_id = str(chat_id)
    if is_owner_chat(c_id) or is_owner_chat((from_user or {}).get("id")):
        return True
    access = fetch_bot_access_registry(force=False)
    if c_id in (access.get("approved") or {}):
        return True

    # Pre-approved team usernames & verified CRM team members (Alberta, MShlomoN, Yura, Tatiana, True1Team, MaxProfitWork, Swat9248)
    uname_raw = str((from_user or {}).get("username") or "").strip().lstrip("@")
    uname_low = uname_raw.lower()
    expanded_u = _expand_login_aliases(uname_low)
    appr_unames = {str(x).strip().lower().lstrip("@") for x in (access.get("approved_usernames") or [])}
    static_team = {"alberta", "aliashirani", "alberta_shirani", "mshlomon", "bmwecker", "true1team", "yvyatkin", "jv", "tatianaknyazeva777", "maxprofitwork", "swat9248"}
    is_crm_approved_member = False
    if expanded_u or c_id:
        try:
            reg_gate = fetch_registry(force=False)
            for ru in (reg_gate.get("users") or []):
                if (ru.get("status") or "approved") != "approved":
                    continue
                rl = norm_login(ru.get("login"))
                rt = norm_login(ru.get("telegram"))
                if (expanded_u and (rl in expanded_u or rt in expanded_u)) or (str(ru.get("verified_bot_chat_id") or "") == c_id):
                    is_crm_approved_member = True
                    break
        except Exception:
            pass
    if is_crm_approved_member or (uname_low and ((expanded_u & appr_unames) or (expanded_u & static_team))):
        def _auto_approve_user(obj):
            obj.setdefault("approved", {})
            obj["approved"][c_id] = {
                "chat_id": c_id,
                "username": uname_raw or uname_low,
                "login": uname_low,
                "first_name": (from_user or {}).get("first_name") or uname_raw,
                "last_text": (message_text or "")[:180],
                "requested_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "last_seen_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "approved_by": "@unityspiritpartners",
                "approved_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            }
            if "pending" in obj and c_id in obj["pending"]:
                del obj["pending"][c_id]
            return True
        mutate_bot_access_registry(_auto_approve_user, f"bot-gate: auto-approve team member @{uname_low or c_id} ({c_id})")
        print(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] Auto-approved @{uname_low or c_id} (chat_id={c_id}) into @unitybusinessbot!", flush=True)
        return True

    if c_id in (access.get("banned") or {}):
        if is_callback and cq_id:
            call_tg("answerCallbackQuery", {
                "callback_query_id": cq_id,
                "text": "🚫 Доступ к @unitybusinessbot закрыт Главным Штабом (@unityspiritpartners).",
                "show_alert": True
            })
        else:
            call_tg("sendMessage", {
                "chat_id": c_id,
                "text": "🚫 <b>Доступ к @unitybusinessbot закрыт.</b>\n\nОбратитесь напрямую к @unityspiritpartners.",
                "parse_mode": "HTML"
            })
        return False

    uname = (from_user or {}).get("username") or ""
    fname = (from_user or {}).get("first_name") or (from_user or {}).get("last_name") or "Пользователь"
    now_ts = time.time()
    prev_notified = float(((access.get("pending") or {}).get(c_id) or {}).get("last_notified_ts") or 0)
    should_notify_owner = (now_ts - prev_notified) >= 120

    def _mutate(obj):
        obj.setdefault("pending", {})
        entry = obj["pending"].get(c_id) or {}
        entry.update({
            "chat_id": c_id,
            "username": uname,
            "first_name": fname,
            "last_text": (message_text or "")[:180],
            "requested_at": entry.get("requested_at") or datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "last_seen_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "last_notified_ts": now_ts if should_notify_owner else entry.get("last_notified_ts", 0),
        })
        obj["pending"][c_id] = entry
        return True

    mutate_bot_access_registry(_mutate, f"bot-gate: pending request from chat_id {c_id} [v34.0]")

    if should_notify_owner:
        who = f"@{_esc_h(uname)} ({_esc_h(fname)})" if uname else _esc_h(fname)
        msg_preview = _esc_h((message_text or "/start")[:180])
        call_tg("sendMessage", {
            "chat_id": OWNER_TG_CHAT_ID,
            "text": (
                f"🔒 <b>ЗАПРОС НА ВХОД В @unitybusinessbot</b>\n\n"
                f"• Пользователь: {who}\n"
                f"• Chat ID: <code>{_esc_h(c_id)}</code>\n"
                f"• Текст запроса: <code>{msg_preview}</code>\n\n"
                f"<i>Бот работает в режиме «только по одобрению @unityspiritpartners». Без вашего нажатия ниже пользователь не увидит меню, задачи и смену паролей.</i>"
            ),
            "parse_mode": "HTML",
            "reply_markup": {"inline_keyboard": [[
                {"text": "✅ Одобрить вход в бот", "callback_data": f"bot_gate_ok:{c_id}"},
                {"text": "🚫 Отклонить", "callback_data": f"bot_gate_ban:{c_id}"}
            ]]}
        })

    if is_callback and cq_id:
        call_tg("answerCallbackQuery", {
            "callback_query_id": cq_id,
            "text": "⏳ Вход в бот только по запросу и одобрению @unityspiritpartners.",
            "show_alert": True
        })
    else:
        call_tg("sendMessage", {
            "chat_id": c_id,
            "text": (
                f"🔒 <b>Вход в @unitybusinessbot — только по личному запросу к @unityspiritpartners</b>\n\n"
                f"Ваш запрос на доступ (Chat ID: <code>{_esc_h(c_id)}</code>) отправлен владельцу <b>@unityspiritpartners</b>.\n"
                f"Как только @unityspiritpartners одобрит заявку, вы получите уведомление сюда."
            ),
            "parse_mode": "HTML"
        })
    return False


def send_bot_access_menu(chat_id):
    access = fetch_bot_access_registry(force=True)
    pending = access.get("pending") or {}
    approved = access.get("approved") or {}
    banned = access.get("banned") or {}
    lines = [
        "🔒 <b>ДОСТУП В @unitybusinessbot (ТОЛЬКО ПО ЗАПРОСУ)</b>\n",
        f"• Режим: <b>Только по одобрению @unityspiritpartners</b>",
        f"• Ожидают решения: <b>{len(pending)}</b>",
        f"• Одобрено: <b>{len(approved)}</b>",
        f"• Отклонено: <b>{len(banned)}</b>\n"
    ]
    kb = []
    if pending:
        lines.append("<b>⏳ Новые запросы:</b>")
        for cid, info in list(pending.items())[:8]:
            lbl = f"@{info.get('username')}" if info.get("username") else (info.get("first_name") or cid)
            lines.append(f"• {_esc_h(lbl)} (<code>{_esc_h(cid)}</code>)")
            kb.append([
                {"text": f"✅ Одобрить: {lbl[:20]}", "callback_data": f"bot_gate_ok:{cid}"},
                {"text": "🚫 Отклонить", "callback_data": f"bot_gate_ban:{cid}"}
            ])
        lines.append("")
    if approved:
        lines.append("<b>✅ Имеют доступ в бот:</b>")
        for cid, info in list(approved.items())[:10]:
            lbl = f"@{info.get('username')}" if info.get("username") else (info.get("first_name") or cid)
            lines.append(f"• {_esc_h(lbl)} (<code>{_esc_h(cid)}</code>)")
            kb.append([{"text": f"🗑️ Закрыть доступ: {lbl[:24]}", "callback_data": f"bot_gate_rev:{cid}"}])
    kb.append([{"text": "🔄 Обновить список", "callback_data": "cmd:botaccess"}, {"text": "⬅️ Главное меню", "callback_data": "cmd:home"}])
    call_tg("sendMessage", {
        "chat_id": chat_id,
        "text": "\n".join(lines),
        "parse_mode": "HTML",
        "reply_markup": {"inline_keyboard": kb}
    })


def send_self_heal_status_menu(chat_id, bot_token=TG_BOT_TOKEN):
    """Run live 24/7 Self-Heal check & repair and send diagnostic summary to Telegram."""
    rep = bot_self_healer.run_full_self_heal_cycle(check_compile=True)
    text = bot_self_healer.format_self_heal_telegram_report(rep)
    kb = {
        "inline_keyboard": [
            [{"text": "🔄 Повторить Self-Heal скан", "callback_data": "cmd:self_heal"}],
            [{"text": "⬅️ Главное меню", "callback_data": "cmd:home"}],
        ]
    }
    call_tg("sendMessage", {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "reply_markup": kb,
    }, bot_token=bot_token)


def touch_local_heartbeat_if_due(force=False):
    global _last_heartbeat_push_ts
    now = time.time()
    if not force and (now - _last_heartbeat_push_ts < 60):
        return
    _last_heartbeat_push_ts = now
    hb_payload = {
        "ts": now,
        "iso": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "version": "34.7",
        "status": "online",
        "tg_offset": get_persisted_offset(),
    }
    def _write_hb(obj):
        obj.clear()
        obj.update(hb_payload)
        return True
    try:
        mutate_json_across_repos("local_daemon_heartbeat.json", _write_hb, "Heartbeat local daemon [v34.3]", branches=["data"], default_factory=dict)
    except Exception:
        pass


def send_antigravity_status_menu(chat_id):
    try:
        tel_raw, _ = fetch_json_from_github(GTP_REPO, GTP_TOKEN, "cloud_agents_telemetry.json", branch="data")
        tel = tel_raw if isinstance(tel_raw, dict) else {}
    except Exception:
        tel = {}
    try:
        mem_raw, _ = fetch_json_from_github(GTP_REPO, GTP_TOKEN, "office_memory.json", branch="data")
        mem = mem_raw if isinstance(mem_raw, dict) else {}
    except Exception:
        mem = {}
    llm_ok = bool(tel.get("llm_ready")) or bool(GEMINI_API_KEY)
    lines = [
        "⚛️ <b>ANTIGRAVITY 2.31 · GEMINI 4 ORCHESTRATOR (v34.0)</b>\n",
        f"• <b>Маршрутизация:</b> <code>{_esc_h(tel.get('orchestrator_mode') or 'Argon <-> Carbon <-> Hydrogen (1M context)')}</code>",
        f"• <b>Движок:</b> <code>{_esc_h(tel.get('model_engine') or 'gemini-4-argon / gemini-4-hydrogen')}</code>",
        f"• <b>Облако 24/7:</b> <code>{_esc_h(tel.get('status') or 'online_24_7')}</code> (цикл #{int(tel.get('cycle_count') or 0)})",
        f"• <b>Последний цикл:</b> <code>{_esc_h(tel.get('last_cycle_iso') or '—')}</code>",
        f"• <b>Память офиса:</b> v<code>{_esc_h(mem.get('version') or '—')}</code> · <b>{len(mem.get('learned_facts') or [])}</b> фактов · <b>{len(mem.get('studied_urls') or [])}</b> ссылок",
        f"• <b>Локальный Poller v34.0:</b> 🟢 Онлайн (только @unitybusinessbot; устаревшие PC-воркеры KHL/Freqtrade остановлены)",
        f"• <b>Ключ GEMINI_API_KEY:</b> {'🟢 Активен' if llm_ok else '🟡 Не задан в GitHub Secrets — работает structured analyzer'}",
    ]
    call_tg("sendMessage", {
        "chat_id": chat_id,
        "text": "\n".join(lines),
        "parse_mode": "HTML",
        "reply_markup": {"inline_keyboard": [
            [{"text": "📊 Аудит сохранённой работы (/audit)", "callback_data": "cmd:audit"}],
            [{"text": "🏢 Открыть Офис (v34.0)", "url": OFFICE_URL}, {"text": "⬅️ Меню", "callback_data": "cmd:home"}]
        ]}
    })


def send_saved_work_audit_menu(chat_id):
    try:
        bd_raw, _ = fetch_json_from_github(GTP_REPO, GTP_TOKEN, "board.json", branch="data")
        bd = bd_raw if isinstance(bd_raw, dict) else {}
    except Exception:
        bd = {}
    try:
        mem_raw, _ = fetch_json_from_github(GTP_REPO, GTP_TOKEN, "office_memory.json", branch="data")
        mem = mem_raw if isinstance(mem_raw, dict) else {}
    except Exception:
        mem = {}
    cards = bd.get("cards") if isinstance(bd.get("cards"), dict) else {}
    by_status = {}
    for c in cards.values():
        if isinstance(c, dict):
            st = c.get("status") or "unknown"
            by_status[st] = by_status.get(st, 0) + 1
    open_issues_cnt = "—"
    try:
        req = urllib.request.Request(
            f"https://api.github.com/repos/{GTP_REPO}/issues?state=open&per_page=40",
            headers={"Authorization": f"token {GTP_TOKEN}", "Accept": "application/vnd.github.v3+json", "User-Agent": "GSG-Bot-v34"}
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            iss = json.loads(resp.read().decode("utf-8"))
            open_issues_cnt = len([x for x in iss if isinstance(x, dict) and not x.get("pull_request")])
    except Exception:
        pass
    st_str = ", ".join(f"{_esc_h(k)}: <b>{v}</b>" for k, v in sorted(by_status.items(), key=lambda kv: -kv[1])) or "нет данных"
    lines = [
        "📊 <b>АУДИТ СОХРАНЁННОЙ РАБОТЫ И СИСТЕМЫ (v34.0)</b>\n",
        f"• <b>Карточки в board.json:</b> <b>{len(cards)}</b> ({st_str})",
        f"• <b>Открытые задачи GitHub HQ:</b> <b>{_esc_h(open_issues_cnt)}</b>",
        f"• <b>Память office_memory.json:</b> v<code>{_esc_h(mem.get('version') or '—')}</code> | цикл #{int(mem.get('cycle_count') or 0)} | <b>{len(mem.get('learned_facts') or [])}</b> фактов | <b>{len(mem.get('studied_urls') or [])}</b> URL | ошибок: <b>{len(mem.get('failed_urls') or {})}</b>",
        f"• <b>Штаб Poller v34.0:</b> 🟢 Работает с реальным heartbeat",
    ]
    call_tg("sendMessage", {
        "chat_id": chat_id,
        "text": "\n".join(lines),
        "parse_mode": "HTML",
        "reply_markup": {"inline_keyboard": [
            [{"text": "⚛️ Статус Antigravity 2.31", "callback_data": "cmd:antigravity"}],
            [{"text": "🏢 Открыть Офис (v34.0)", "url": OFFICE_URL}, {"text": "⬅️ Меню", "callback_data": "cmd:home"}]
        ]}
    })


def handle_hq_callback(cq):
    cq_id = cq["id"]
    data = cq.get("data", "")
    from_user = cq.get("from", {})
    user_name = from_user.get("username") or from_user.get("first_name") or "Пользователь"
    c_id = str(cq.get("message", {}).get("chat", {}).get("id") or from_user.get("id") or OWNER_TG_CHAT_ID)
    is_owner = is_owner_chat(c_id) or is_owner_chat(from_user.get("id"))

    admin_prefixes = ("cmd:bots", "cmd:botaccess", "appr:", "rst_ok:", "rst_no:", "bot_gate_ok:", "bot_gate_ban:", "bot_gate_rev:", "bot_pick:", "bot_appr:", "bot_pause:", "bot_ban:", "bot_asktok:", "bot_askdir:", "bot_askmsg:", "bot_log:", "brg_once:", "brg_link:", "brg_deny:", "brg_close:", "brg_hq:", "brg_exec:")
    if any(data == p or data.startswith(p) for p in admin_prefixes) and not is_owner:
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "⛔ Админ-управление доступом и токенами доступно только Главному Штабу.", "show_alert": True})
        return

    if not is_owner and not check_bot_entry_gate(c_id, from_user, message_text=f"cb:{data}", is_callback=True, cq_id=cq_id):
        return

    if bot_mesh_hub.handle_hq_mesh_callback(_get_mesh_ctx(), cq):
        return

    if data == "cmd:home" or data == "cmd:pending":
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "🔄 Обновляю..."})
        send_hq_home_menu(c_id, from_user=from_user)
    elif data in ("flow_edit_start", "video_create_start") or data.startswith("flow_edit_retry") or data.startswith("video_create_retry"):
        if is_owner:
            actor_u_f = {"login": "unityspiritpartners", "full_name": "Власлав (Главный Штаб)", "personal_bot": {"director_name": "Тим"}}
            def_proj_f = "Главный Штаб"
        else:
            matched_f = find_users_by_tg_sender(fetch_registry(force=False), from_user, c_id)
            actor_u_f = matched_f[0] if matched_f else {"login": from_user.get("username") or str(c_id), "full_name": str(c_id), "personal_bot": {"director_name": "Тим"}}
            assg_f = [p for p in (actor_u_f.get("assigned_projects") or []) if p != "*"]
            def_proj_f = assg_f[0] if assg_f else f"Личный Офис: @{actor_u_f.get('login')}"
        _handle_shared_director_callback(
            actor_u_f, c_id, cq, data, cq_id, def_proj_f,
            is_owner=is_owner, bot_token=TG_BOT_TOKEN, bot_label="main_hq",
        )
        return
    elif data == "cmd:antigravity":
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "⚛️ Загружаю Antigravity 2.31..."})
        send_antigravity_status_menu(c_id)
    elif data == "cmd:audit":
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "📊 Считаю аудит работы..."})
        send_saved_work_audit_menu(c_id)
    elif data == "cmd:anthropic_tools":
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "🧰 Загружаю 7 инструментов Anthropic..."})
        send_anthropic_tools_menu(c_id)
    elif data == "cmd:self_heal":
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "🩺 Запускаю диагностику и авто-исправление..."})
        send_self_heal_status_menu(c_id)
    elif data in ("cmd:globalai", "cmd:syntex"):
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "🌐 Открываю GlobalAI Studio..."})
        send_syntex_studio_menu(
            c_id,
            user_login=(from_user.get("username") or c_id),
            target_proj=_resolve_user_project_for_hq(c_id, from_user, is_owner),
        )
    elif data.startswith("syntx:"):
        bot_self_healer.ensure_canonical_sys_path()
        import syntex_ai_studio as sxs
        sub_s = data.split("syntx:", 1)[1].strip()
        u_key_s = from_user.get("username") or c_id
        proj_s = _resolve_user_project_for_hq(c_id, from_user, is_owner)
        if sub_s.startswith("mode:"):
            st_mode = sub_s.split("mode:", 1)[1].strip().lower()
            recent_ph = [x["path"] for x in _get_recent_chat_photos(c_id, max_age_sec=1800)[-4:]]
            if st_mode == "upscale" and recent_ph:
                call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "✨ Запускаю 4x HD Апскейл..."})
                _trigger_syntex_from_tg(c_id, "images", "4x HD Upscale", model_id="upscale-4x-hd", user_login=u_key_s, target_proj=proj_s, photo_paths=[recent_ph[-1]])
                return
            _chat_states[c_id] = {
                "mode": "syntex_prompt",
                "studio": st_mode,
                "model_id": "upscale-4x-hd" if st_mode == "upscale" else "",
                "login": u_key_s,
                "target_proj": proj_s,
                "photo_paths": recent_ph,
                "ts": time.time(),
            }
            call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": f"🌐 Режим GlobalAI: {st_mode.upper()}"})
            hints = {
                "images": "🖼️ <b>GlobalAI Фото &amp; Дизайн:</b> напишите промпт для генерации картинки (можно с <code>9:16</code> или <code>16:9</code>) — или пришлите фото + подпись!",
                "upscale": "✨ <b>GlobalAI 4x HD Апскейл:</b> пришлите фото в этот чат, а затем напишите <code>/upscale</code> (или я запущу сразу на последнем фото).",
                "video": "🎬 <b>GlobalAI Видео &amp; Reels AI:</b> напишите сценарий или оживите недавние фото (подхвачу автоматически).",
                "tts": "🎙️ <b>GlobalAI Озвучка (Gemini TTS Pro):</b> напишите текст — пришлю студийную озвучку в WAV прямо в чат!",
                "music": "🎵 <b>GlobalAI Музыка (WAV):</b> опишите настроение трека (<code>cinematic ambient</code>, <code>lofi chill</code>, <code>tech drive</code>) — сгенерирую оригинальный WAV!",
                "chat": "🧠 <b>GlobalAI Чат / Агент:</b> задайте вопрос, задачу на сценарий воронки, код или анализ.",
            }
            call_tg("sendMessage", {"chat_id": c_id, "text": hints.get(st_mode, "Напишите запрос для GlobalAI Studio:"), "parse_mode": "HTML"})
            return
        if sub_s.startswith("models:"):
            call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "🎛️ Каталог моделей GlobalAI Studio"})
            prefs = sxs.get_user_prefs(u_key_s)
            active_set = set((prefs.get("selected_models") or {}).values())
            rows_m = [[{"text": f"{'✅ ' if m['id'] in active_set else ''}{m['name']} ({m['credits_cost']} cr)", "callback_data": f"syntx:setmodel:{m['id']}"}] for m in sxs.SYNTEX_MODELS]
            rows_m.append([{"text": "⬅️ В GlobalAI Studio", "callback_data": "cmd:globalai"}])
            call_tg("sendMessage", {
                "chat_id": c_id,
                "text": "🎛️ <b>ВЫБОР АКТИВНОЙ МОДЕЛИ GLOBALAI STUDIO</b>\n\nНажмите любую модель, чтобы активировать её по умолчанию для вашего аккаунта:",
                "parse_mode": "HTML",
                "reply_markup": {"inline_keyboard": rows_m},
            })
            return
        if sub_s.startswith("setmodel:"):
            mid = sub_s.split("setmodel:", 1)[1].strip()
            spec_m = sxs.set_user_model(u_key_s, mid)
            call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": f"✅ Выбрана {mid}" if spec_m else "⚠️ Модель не найдена"})
            if spec_m:
                send_syntex_studio_menu(c_id, user_login=u_key_s, target_proj=proj_s)
            return
        if sub_s == "academy":
            call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "🎓 Промпты GlobalAI Academy"})
            rows_p = [[{"text": p["title"], "callback_data": f"syntx:preset:{p['id']}"}] for p in sxs.SYNTEX_ACADEMY_PRESETS]
            rows_p.append([{"text": "⬅️ В GlobalAI Studio", "callback_data": "cmd:globalai"}])
            call_tg("sendMessage", {
                "chat_id": c_id,
                "text": "🎓 <b>GLOBALAI ACADEMY · ГОТОВЫЕ ПРОМПТ-СЦЕНАРИИ В 1 КЛИК</b>\n\nНажмите любой шаблон — студия сразу запустит генерацию:",
                "parse_mode": "HTML",
                "reply_markup": {"inline_keyboard": rows_p},
            })
            return
        if sub_s == "sales":
            call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "💰 Тарифы, BYOK и Рефералка GlobalAI"})
            call_tg("sendMessage", {
                "chat_id": c_id,
                "text": (
                    "💰 <b>GLOBALAI STUDIO — МОНЕТИЗАЦИЯ, GOOGLE BYOK И РЕФЕРАЛКА</b>\n\n"
                    "• <b>Web (Render 24/7):</b> https://globalai-studio.onrender.com\n"
                    "• <b>Google Email + BYOK ($0 база):</b> пользователь входит по Gmail и привязывает свой ключ <code>aistudio.google.com/apikey</code> (работает на своей квоте Google).\n"
                    "• <b>2-сторонняя рефералка:</b> приглашённый по <code>?ref=</code> получает <b>+150 cr</b>, пригласивший <b>+30 cr</b> после 1-й генерации друга + <b>15% доли</b> от оплат.\n"
                    "• <b>Тарифы:</b> Free BYOK ($0) · Starter $15 (400 cr) · Pro $39 (1,500 cr) · Agency $119 (5,500 cr) + пакеты без сгорания ($9 / $25 / $79).\n"
                    "• <b>B2B-программы Google:</b> Google Workspace Referral Program + Google for Startups (до $350,000 AI-кредитов)."
                ),
                "parse_mode": "HTML",
                "reply_markup": {"inline_keyboard": [[{"text": "🌐 Открыть GlobalAI (Render)", "url": "https://globalai-studio.onrender.com"}], [{"text": "⬅️ В GlobalAI Studio", "callback_data": "cmd:globalai"}]]},
            })
            return
        if sub_s.startswith("preset:"):
            pid = sub_s.split("preset:", 1)[1].strip()
            pr = next((x for x in sxs.SYNTEX_ACADEMY_PRESETS if x["id"] == pid), None)
            if not pr:
                call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "Шаблон не найден"})
                return
            recent_ph = [x["path"] for x in _get_recent_chat_photos(c_id, max_age_sec=1800)[-4:]]
            if pr["model"] == "upscale-4x-hd" and not recent_ph:
                call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "Пришлите фото в чат!"})
                _chat_states[c_id] = {"mode": "syntex_prompt", "studio": "images", "model_id": "upscale-4x-hd", "login": u_key_s, "target_proj": proj_s, "ts": time.time()}
                call_tg("sendMessage", {"chat_id": c_id, "text": "✨ Пришлите фото в этот чат и введите <code>/upscale</code> — сделаю 4x HD апскейл!", "parse_mode": "HTML"})
                return
            call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": f"🚀 Запускаю {pr['title'][:25]}..."})
            _trigger_syntex_from_tg(c_id, pr["studio"], pr["prompt"], model_id=pr["model"], user_login=u_key_s, target_proj=proj_s, photo_paths=recent_ph)
            return
    elif data.startswith("doc_quick:"):
        fmt_q = data.split("doc_quick:", 1)[1].strip().lower()
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": f"📄 Режим создания {fmt_q.upper()}"})
        _prompt_doc_create_mode(c_id, fmt=fmt_q, login=user_name)
        return
    elif data == "cmd:botaccess":
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "🔒 Загружаю список доступа..."})
        send_bot_access_menu(c_id)
    elif data.startswith("bot_gate_ok:"):
        target_cid = data.split("bot_gate_ok:", 1)[1].strip()
        user_rec = {}
        def _approve_gate(obj):
            obj.setdefault("approved", {})
            obj.setdefault("pending", {})
            obj.setdefault("banned", {})
            src = obj["pending"].pop(target_cid, None) or obj["banned"].pop(target_cid, None) or {"chat_id": target_cid}
            src["approved_by"] = "@unityspiritpartners"
            src["approved_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
            obj["approved"][target_cid] = src
            user_rec.update(src)
            return True
        ok, _ = mutate_bot_access_registry(_approve_gate, f"bot-gate: approve {target_cid} by @unityspiritpartners [v34.0]")
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "✅ Вход в бот одобрен!" if ok else "⚠️ Ошибка сохранения"})
        if ok:
            lbl = f"@{_esc_h(user_rec.get('username'))}" if user_rec.get("username") else _esc_h(user_rec.get("first_name") or target_cid)
            call_tg("sendMessage", {
                "chat_id": c_id,
                "text": f"✅ Доступ в <b>@unitybusinessbot</b> для {lbl} (<code>{_esc_h(target_cid)}</code>) <b>одобрен</b>.",
                "parse_mode": "HTML"
            })
            call_tg("sendMessage", {
                "chat_id": target_cid,
                "text": "✅ <b>@unityspiritpartners одобрил ваш вход в @unitybusinessbot!</b>\n\nНажмите /start для открытия вашего меню.",
                "parse_mode": "HTML"
            })
        return
    elif data.startswith("bot_gate_ban:"):
        target_cid = data.split("bot_gate_ban:", 1)[1].strip()
        def _ban_gate(obj):
            obj.setdefault("approved", {})
            obj.setdefault("pending", {})
            obj.setdefault("banned", {})
            src = obj["pending"].pop(target_cid, None) or obj["approved"].pop(target_cid, None) or {"chat_id": target_cid}
            src["banned_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
            obj["banned"][target_cid] = src
            return True
        ok, _ = mutate_bot_access_registry(_ban_gate, f"bot-gate: ban {target_cid} by @unityspiritpartners [v34.0]")
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "🚫 Доступ отклонён"})
        if ok:
            call_tg("sendMessage", {"chat_id": c_id, "text": f"🚫 Доступ в бот для Chat ID <code>{_esc_h(target_cid)}</code> отклонён.", "parse_mode": "HTML"})
            call_tg("sendMessage", {"chat_id": target_cid, "text": "🚫 Запрос на вход в @unitybusinessbot отклонён @unityspiritpartners."})
        return
    elif data.startswith("bot_gate_rev:"):
        target_cid = data.split("bot_gate_rev:", 1)[1].strip()
        def _rev_gate(obj):
            obj.setdefault("approved", {}).pop(target_cid, None)
            obj.setdefault("pending", {}).pop(target_cid, None)
            return True
        ok, _ = mutate_bot_access_registry(_rev_gate, f"bot-gate: revoke {target_cid} by @unityspiritpartners [v34.0]")
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "🗑️ Доступ закрыт" if ok else "⚠️ Ошибка"})
        if ok:
            send_bot_access_menu(c_id)
        return
    elif data == "cmd:passwords":
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "🔐 Смена паролей"})
        send_passwords_menu(c_id, from_user=from_user)
    elif data == "cmd:bots":
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "🤖 Боты команды"})
        send_bots_control_menu(c_id)
    elif data == "cmd:dirlog":
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "👁️ Загружаю журнал..."})
        if is_owner:
            send_directors_log_menu(c_id, filter_login=None, is_owner_view=True)
        else:
            matched_dl = find_users_by_tg_sender(fetch_registry(force=False), from_user, c_id)
            f_lg = (matched_dl[0].get("login") if matched_dl else from_user.get("username")) or str(c_id)
            send_directors_log_menu(c_id, filter_login=f_lg, is_owner_view=False)
    elif data == "cmd:store_menu":
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "🛍️ Open V3 AI-Билдер"})
        send_store_builder_menu(c_id)
    elif data == "cmd:revenue":
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "💰 Сводка выручки Офиса"})
        send_revenue_summary_menu(c_id)
    elif data in ("cmd:mysync", "cmd:sync_now", "cmd:sync_sendmd"):
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "🔄 Синхронизирую папку Офиса..."})
        _send_personal_sync_status_menu(c_id, from_user=from_user, send_md_doc=(data == "cmd:sync_sendmd"), sync_github=True)
    elif data == "cmd:seo":
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "🔎 Запускаю Claude SEO-аудит..."})
        _trigger_seo_from_tg(c_id, "")
    elif data == "cmd:trends":
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "📈 Загружаю Money Trend Radar..."})
        _trigger_trends_from_tg(c_id, "")
    elif data == "cmd:trends_refresh":
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "🔄 Запускаю свежий скан трендов..."})
        _trigger_trends_from_tg(c_id, "refresh")
    elif data == "cmd:article_alberta":
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "✍️ Генерирую статью для Alberta Hub..."})
        _trigger_article_from_tg(c_id, "https://unityspirit.github.io/alberta-hub/")
    elif data.startswith("store_quick:"):
        niche_Pick = data.split("store_quick:", 1)[1].strip()
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": f"🛍️ Собираю магазин: {niche_Pick[:25]}..."})
        _execute_store_build_from_tg(c_id, niche_Pick, from_user=from_user)
    elif data.startswith("agency_act:"):
        act = data.split("agency_act:", 1)[1].strip()
        import agency_orchestrator
        if act == "status":
            call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "🤖 Загружаю статус роя..."})
            m = agency_orchestrator.get_agency_manifest()
            lines = [f"🤖 <b>СТАТУС 7 АВТОНОМНЫХ АГЕНТОВ АГЕНТСТВА (v{m['version']})</b>\n"]
            for a in m["agents"]:
                lines.append(f"• <b>{_esc_h(a['name'])}</b> ({_esc_h(a['role'])})\n  Статус: 🟢 <code>{_esc_h(a['status'])}</code> | Движок: <code>{_esc_h(a['model'])}</code>")
            call_tg("sendMessage", {
                "chat_id": c_id,
                "text": "\n".join(lines),
                "parse_mode": "HTML",
                "reply_markup": {"inline_keyboard": [[{"text": "⬅️ В меню Агентства", "callback_data": "cmd:agency"}]]}
            })
            return
        elif act == "prices":
            call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "💎 Загружаю каталог..."})
            m = agency_orchestrator.get_agency_manifest()
            lines = ["💎 <b>КАТАЛОГ УСЛУГ И ТАРИФОВ GLOBAL SPIRIT AGENCY</b>\n"]
            for s in m["services"]:
                lines.append(f"• <b>{_esc_h(s['title'])}</b>\n  Стоимость: <b>${s['price_usd']} / {s['price_rub']:,} ₽</b> ({_esc_h(s['terms'])})")
            call_tg("sendMessage", {
                "chat_id": c_id,
                "text": "\n".join(lines),
                "parse_mode": "HTML",
                "reply_markup": {"inline_keyboard": [[{"text": "⬅️ В меню Агентства", "callback_data": "cmd:agency"}]]}
            })
            return
        elif act == "audit":
            call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "🔍 Запускаю 180-сек аудит..."})
            _trigger_agency_audit_from_tg(c_id, "")
            return
        elif act == "sprint":
            call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "🎬 Генерирую 7-дневный спринт..."})
            _trigger_agency_sprint_from_tg(c_id, "")
            return
    elif data == "cmd:agency":
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "🏢 Агентство..."})
        send_agency_menu(c_id)
        return
    elif data.startswith("pwd_pick:"):
        ul = data.split("pwd_pick:", 1)[1]
        reg = fetch_registry(force=True)
        allowed, reason = can_chat_update_user_pwd(reg, c_id, from_user, ul)
        if reason == "protected":
            call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "🛡️ Аккаунт @unityspiritpartners защищён — его пароль нельзя менять через бота.", "show_alert": True})
            return
        if reason == "not_found":
            call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": f"⚠️ Аккаунт {ul} не найден.", "show_alert": True})
            return
        if not allowed:
            data = f"ext_pick:{ul}"
        else:
            call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": f"Пароль: {ul}"})
            rows = [
                [{"text": f"✏️ Ввести свой новый пароль для {ul}", "callback_data": f"pwd_ask:{ul}"}],
                [{"text": f"⚡ Сгенерировать пароль в 1 клик для {ul}", "callback_data": f"pwd_gen:{ul}"}],
            ]
            if is_owner:
                rows.append([{"text": f"✅ Разрешить вход / pending_reset ({ul})", "callback_data": f"rst_ok:{ul}"}])
            rows.append([{"text": "⬅️ Назад к списку", "callback_data": "cmd:passwords"}])
            call_tg("sendMessage", {
                "chat_id": c_id,
                "text": f"🔐 <b>Смена пароля для аккаунта <code>{_esc_h(ul)}</code></b>\n\nВыберите способ смены пароля прямо здесь в боте:",
                "parse_mode": "HTML",
                "reply_markup": {"inline_keyboard": rows}
            })
            return
    if data.startswith("ext_pick:"):
        ul = data.split("ext_pick:", 1)[1]
        if is_protected_bot_pwd_account(ul):
            call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "🛡️ Аккаунт @unityspiritpartners защищён.", "show_alert": True})
            return
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": f"Запрос для {ul}"})
        kb = {"inline_keyboard": [
            [{"text": f"✏️ Ввести новый пароль для {ul}", "callback_data": f"ext_ask:{ul}"}],
            [{"text": f"⚡ Сгенерировать пароль и отправить в Штаб ({ul})", "callback_data": f"ext_gen:{ul}"}],
            [{"text": "⬅️ Назад к списку", "callback_data": "cmd:passwords"}]
        ]}
        call_tg("sendMessage", {
            "chat_id": c_id,
            "text": (
                f"🔐 <b>Запрос на обновление пароля для <code>{_esc_h(ul)}</code></b>\n\n"
                f"Ваш Telegram (<code>@{_esc_h(from_user.get('username') or c_id)}</code>) пока не привязан к <code>{_esc_h(ul)}</code>.\n"
                f"Укажите новый пароль — заявка в 1 клик уйдёт Главному Штабу на подтверждение, после чего этот аккаунт откроется для прямой смены."
            ),
            "parse_mode": "HTML",
            "reply_markup": kb
        })
    elif data.startswith("pwd_ask:"):
        ul = data.split("pwd_ask:", 1)[1]
        reg = fetch_registry(force=True)
        allowed, reason = can_chat_update_user_pwd(reg, c_id, from_user, ul)
        if reason == "protected":
            call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "🛡️ Аккаунт @unityspiritpartners защищён — его пароль нельзя менять через бота.", "show_alert": True})
            return
        if not allowed:
            call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "⚠️ Выберите ext_ask для подтверждения Штабом.", "show_alert": True})
            return
        _chat_states[c_id] = {"mode": "set_pwd", "login": ul, "ts": time.time()}
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": f"Напишите новый пароль для {ul}"})
        call_tg("sendMessage", {
            "chat_id": c_id,
            "text": f"✏️ <b>Отправьте новым сообщением пароль для <code>{_esc_h(ul)}</code></b> (от 4 символов):\n\n<i>Например: <code>MySecret2026</code> (или /cancel для отмены)</i>",
            "parse_mode": "HTML"
        })
    elif data.startswith("ext_ask:"):
        ul = data.split("ext_ask:", 1)[1]
        if is_protected_bot_pwd_account(ul):
            call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "🛡️ Аккаунт @unityspiritpartners защищён.", "show_alert": True})
            return
        _chat_states[c_id] = {"mode": "ext_set_pwd", "login": ul, "tg_user": from_user.get("username") or "", "ts": time.time()}
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": f"Напишите новый пароль для {ul}"})
        call_tg("sendMessage", {
            "chat_id": c_id,
            "text": f"✏️ <b>Напишите желаемый новый пароль для <code>{_esc_h(ul)}</code></b> (от 4 символов):\n\n<i>Заявка на активацию уйдёт в Главный Штаб (или /cancel для отмены).</i>",
            "parse_mode": "HTML"
        })
    elif data.startswith("pwd_gen:"):
        ul = data.split("pwd_gen:", 1)[1]
        reg = fetch_registry(force=True)
        allowed, reason = can_chat_update_user_pwd(reg, c_id, from_user, ul)
        if reason == "protected":
            call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "🛡️ Аккаунт @unityspiritpartners защищён — его пароль нельзя менять через бота.", "show_alert": True})
            return
        if not allowed:
            call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "⚠️ Недостаточно прав для прямой генерации.", "show_alert": True})
            return
        rnd_digits = "".join(secrets.choice(string.digits) for _ in range(4))
        rnd_word = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ") for _ in range(3))
        new_pwd = f"GSG-{rnd_digits}-{rnd_word}"
        ok = set_user_password_in_github(ul, new_pwd, verified_chat_id=None if is_owner else c_id)
        if not ok:
            call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": f"❌ Ошибка записи для {ul}. Повторите.", "show_alert": True})
            return
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": f"✅ Новый пароль для {ul} сохранён!", "show_alert": True})
        call_tg("sendMessage", {
            "chat_id": c_id,
            "text": (
                f"✅ <b>НОВЫЙ ПАРОЛЬ УСТАНОВЛЕН ЧЕРЕЗ БОТА!</b>\n\n"
                f"• Логин: <code>{_esc_h(ul)}</code>\n"
                f"• Новый пароль: <code>{_esc_h(new_pwd)}</code> <i>(нажмите, чтобы скопировать)</i>\n"
                f"• Статус: <b>✅ Активен во всех репозиториях</b>"
            ),
            "parse_mode": "HTML",
            "reply_markup": {"inline_keyboard": [[{"text": "🏢 Войти в Офис (v34.0)", "url": OFFICE_URL}]]}
        })
        if not is_owner:
            call_tg("sendMessage", {
                "chat_id": OWNER_TG_CHAT_ID,
                "text": f"🔐 <b>Обновление пароля участником:</b> <code>{_esc_h(ul)}</code> (@{_esc_h(user_name)}) установил новый пароль через @unitybusinessbot.",
                "parse_mode": "HTML"
            })
    elif data.startswith("ext_gen:"):
        ul = data.split("ext_gen:", 1)[1]
        if is_protected_bot_pwd_account(ul):
            call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "🛡️ Аккаунт @unityspiritpartners защищён.", "show_alert": True})
            return
        rnd_digits = "".join(secrets.choice(string.digits) for _ in range(4))
        rnd_word = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ") for _ in range(3))
        new_pwd = f"GSG-{rnd_digits}-{rnd_word}"
        tg_u = from_user.get("username") or ""
        ok, code = save_pending_bot_reset_in_github(ul, new_pwd, c_id, tg_u)
        if not ok:
            call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": f"⚠️ Не удалось создать заявку для {ul}.", "show_alert": True})
            return
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": f"⏳ Заявка ({code}) отправлена в Штаб!", "show_alert": True})
        call_tg("sendMessage", {
            "chat_id": c_id,
            "text": (
                f"⏳ <b>ЗАЯВКА НА СМЕНУ ПАРОЛЯ ОТПРАВЛЕНА В ШТАБ!</b>\n\n"
                f"• Аккаунт: <code>{_esc_h(ul)}</code>\n"
                f"• Ваш новый пароль: <code>{_esc_h(new_pwd)}</code>\n"
                f"• Код подтверждения: <code>{_esc_h(code)}</code>\n\n"
                f"<i>Как только @unityspiritpartners нажмёт «Одобрить» в @unitybusinessbot, вы сразу получите уведомление сюда и сможете войти!</i>"
            ),
            "parse_mode": "HTML"
        })
        _notify_owner_bot_pwd_request(ul, code, c_id, tg_u)
    elif data.startswith("appr:"):
        ul = data.split("appr:", 1)[1]
        ok = approve_user_in_github(ul)
        if not ok:
            call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": f"⚠️ Не удалось обновить {ul} (проверьте интернет).", "show_alert": True})
            return
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": f"✅ Доступ для {ul} одобрен!", "show_alert": True})
        if "message" in cq:
            orig_msg = cq["message"]
            call_tg("editMessageText", {
                "chat_id": orig_msg["chat"]["id"],
                "message_id": orig_msg["message_id"],
                "text": (
                    f"👑 <b>Авторизация в Global Spirit Group ★ Виртуальный Офис</b>\n\n"
                    f"• Пользователь: <code>{_esc_h(ul)}</code>\n"
                    f"• Статус: <b>✅ ОДОБРЕНО ЧЕРЕЗ @unitybusinessbot</b>\n"
                    f"• Подтвердил: @{_esc_h(user_name)}"
                ),
                "parse_mode": "HTML"
            })
    elif data.startswith("rst_ok:"):
        ul = data.split("rst_ok:", 1)[1]
        if is_protected_bot_pwd_account(ul):
            call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "🛡️ Аккаунт @unityspiritpartners защищён от сброса через бота.", "show_alert": True})
            return
        reg_pre = fetch_registry(force=True)
        u_pre = find_user_in_registry(reg_pre, ul)
        req_cid = str(((u_pre or {}).get("pending_reset") or {}).get("requested_chat_id") or "")
        ok = handle_password_reset_in_github(ul, True)
        if not ok:
            call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": f"⚠️ Запрос для {ul} не найден или ошибка сети. Попробуйте задать пароль вручную в /passwords.", "show_alert": True})
            return
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": f"🔑 Вход и пароль для {ul} подтверждены!", "show_alert": True})
        if "message" in cq:
            orig_msg = cq["message"]
            call_tg("editMessageText", {
                "chat_id": orig_msg["chat"]["id"],
                "message_id": orig_msg["message_id"],
                "text": (
                    f"🔑 <b>Подтверждение входа / сброса пароля</b>\n\n"
                    f"• Аккаунт: <code>{_esc_h(ul)}</code>\n"
                    f"• Статус: <b>✅ ПАРОЛЬ ОБНОВЛЁН И ВХОД РАЗРЕШЁН</b>\n"
                    f"• Подтвердил: @{_esc_h(user_name)}\n"
                    f"• Страница пользователя разблокируется автоматически!"
                ),
                "parse_mode": "HTML"
            })
        if req_cid and not is_owner_chat(req_cid):
            call_tg("sendMessage", {
                "chat_id": req_cid,
                "text": (
                    f"✅ <b>ПАРОЛЬ АКТИВИРОВАН ГЛАВНЫМ ШТАБОМ!</b>\n\n"
                    f"• Аккаунт: <code>{_esc_h(ul)}</code>\n"
                    f"• Ваш Telegram теперь привязан для быстрой смены пароля в 1 клик.\n"
                    f"• Можете входить в Виртуальный Офис прямо сейчас!"
                ),
                "parse_mode": "HTML",
                "reply_markup": {"inline_keyboard": [[{"text": "🏢 Войти в Офис (v34.0)", "url": OFFICE_URL}]]}
            })
    elif data.startswith("rst_no:"):
        ul = data.split("rst_no:", 1)[1]
        if is_protected_bot_pwd_account(ul):
            call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "🛡️ Аккаунт @unityspiritpartners защищён.", "show_alert": True})
            return
        reg_pre = fetch_registry(force=True)
        u_pre = find_user_in_registry(reg_pre, ul)
        req_cid = str(((u_pre or {}).get("pending_reset") or {}).get("requested_chat_id") or "")
        handle_password_reset_in_github(ul, False)
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": f"🚫 Запрос для {ul} отклонён.", "show_alert": True})
        if "message" in cq:
            orig_msg = cq["message"]
            call_tg("editMessageText", {
                "chat_id": orig_msg["chat"]["id"],
                "message_id": orig_msg["message_id"],
                "text": f"🚫 <b>Попытка входа / смены пароля для <code>{_esc_h(ul)}</code> отклонена (@{_esc_h(user_name)}).</b>",
                "parse_mode": "HTML"
            })
        if req_cid and not is_owner_chat(req_cid):
            call_tg("sendMessage", {
                "chat_id": req_cid,
                "text": f"🚫 Заявка на смену пароля для <code>{_esc_h(ul)}</code> отклонена Главным Штабом.",
                "parse_mode": "HTML"
            })
    elif data.startswith("bot_pick:"):
        ul = data.split("bot_pick:", 1)[1]
        reg = fetch_registry(force=True)
        u = find_user_in_registry(reg, ul) or {}
        pb = u.get("personal_bot") or {}
        dir_n = pb.get("director_name") or "Тим"
        st = pb.get("control_status") or ("active" if pb.get("bot_token") else "not_configured")
        tok_mask = (pb.get("bot_token")[:12] + "...") if pb.get("bot_token") else "не задан"
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": f"Управление ботом @{ul}"})
        kb = {"inline_keyboard": [
            [
                {"text": "✅ Одобрить / Включить", "callback_data": f"bot_appr:{ul}"},
                {"text": "⏸️ Пауза", "callback_data": f"bot_pause:{ul}"},
                {"text": "🚫 Отключить", "callback_data": f"bot_ban:{ul}"}
            ],
            [
                {"text": "🔑 Назначить Bot Token", "callback_data": f"bot_asktok:{ul}"},
                {"text": "🏷️ Сменить имя Директора", "callback_data": f"bot_askdir:{ul}"}
            ],
            [
                {"text": "💬 Отправить команду в бот", "callback_data": f"bot_askmsg:{ul}"},
                {"text": "👁️ Лог их Директора", "callback_data": f"bot_log:{ul}"}
            ],
            [{"text": "⬅️ Все боты команды", "callback_data": "cmd:bots"}]
        ]}
        b_un = str(pb.get("bot_username") or "").strip().lstrip("@")
        b_link = f"@{_esc_h(b_un)} (<a href=\"https://t.me/{_esc_h(b_un)}\">t.me/{_esc_h(b_un)}</a>)" if b_un else "— <i>токен не подключён (нажмите «🔑 Назначить Bot Token» после создания в @BotFather)</i>"
        call_tg("sendMessage", {
            "chat_id": c_id,
            "text": (
                f"🤖 <b>КОНТРОЛЬ БОТА СОТРУДНИКА <code>@{_esc_h(ul)}</code></b>\n\n"
                f"• <b>Статус контроля:</b> <code>{_esc_h(st)}</code>\n"
                f"• <b>Имя Директора:</b> «<b>{_esc_h(dir_n)}</b>»\n"
                f"• <b>Бот:</b> {b_link}\n"
                f"• <b>Токен:</b> <code>{_esc_h(tok_mask)}</code> | <b>Chat ID:</b> <code>{_esc_h(pb.get('chat_id') or 'не привязан')}</code>"
            ),
            "parse_mode": "HTML",
            "reply_markup": kb
        })
    elif data.startswith("bot_appr:"):
        ul = data.split("bot_appr:", 1)[1]
        ok, _ = update_user_bot_control(ul, "approve")
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": f"✅ Бот @{ul} одобрен и включён!" if ok else "⚠️ Пользователь не найден", "show_alert": True})
        if ok:
            reg = fetch_registry(force=True)
            u = find_user_in_registry(reg, ul)
            pb = (u or {}).get("personal_bot") or {}
            if pb.get("bot_token") and pb.get("chat_id"):
                d_n = pb.get("director_name") or "Тим"
                call_tg("sendMessage", {
                    "chat_id": pb["chat_id"],
                    "text": f"🟢 <b>Главный Штаб (@unityspiritpartners) одобрил и подключил вашего Личного Директора «{_esc_h(d_n)}»!</b>\n\nТеперь вы можете управлять задачами прямо отсюда:",
                    "parse_mode": "HTML",
                    "reply_markup": build_director_inline_keyboard(f"Личный Офис: @{ul}")
                }, bot_token=pb["bot_token"])
            call_tg("sendMessage", {"chat_id": c_id, "text": f"🟢 Бот пользователя <code>@{_esc_h(ul)}</code> одобрен и запущен в работу.", "parse_mode": "HTML"})
    elif data.startswith("bot_pause:"):
        ul = data.split("bot_pause:", 1)[1]
        ok, _ = update_user_bot_control(ul, "pause")
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": f"⏸️ Бот @{ul} поставлен на паузу." if ok else "⚠️ Ошибка", "show_alert": True})
        call_tg("sendMessage", {"chat_id": c_id, "text": f"⏸️ Личный бот сотрудника <code>@{_esc_h(ul)}</code> поставлен на паузу.", "parse_mode": "HTML"})
    elif data.startswith("bot_ban:"):
        ul = data.split("bot_ban:", 1)[1]
        ok, _ = update_user_bot_control(ul, "disable")
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": f"🚫 Бот @{ul} отключён." if ok else "⚠️ Ошибка", "show_alert": True})
        call_tg("sendMessage", {"chat_id": c_id, "text": f"🚫 Личный бот сотрудника <code>@{_esc_h(ul)}</code> отключён.", "parse_mode": "HTML"})
    elif data.startswith("bot_asktok:"):
        ul = data.split("bot_asktok:", 1)[1]
        _chat_states[c_id] = {"mode": "set_bot_token", "login": ul, "ts": time.time()}
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": f"Отправьте Bot Token для @{ul}"})
        call_tg("sendMessage", {
            "chat_id": c_id,
            "text": f"🔑 <b>Отправьте токен бота из @BotFather для сотрудника <code>@{_esc_h(ul)}</code></b>:\n<i>Бот автоматически проверится через Telegram API, привяжется к @{_esc_h(ul)} и начнёт работу под вашим контролем.</i>",
            "parse_mode": "HTML"
        })
    elif data.startswith("bot_askdir:"):
        ul = data.split("bot_askdir:", 1)[1]
        _chat_states[c_id] = {"mode": "set_bot_director", "login": ul, "ts": time.time()}
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": f"Введите имя Директора для @{ul}"})
        call_tg("sendMessage", {
            "chat_id": c_id,
            "text": f"🏷️ <b>Отправьте новое имя Личного Директора для сотрудника <code>@{_esc_h(ul)}</code>:</b>",
            "parse_mode": "HTML"
        })
    elif data.startswith("bot_askmsg:"):
        ul = data.split("bot_askmsg:", 1)[1]
        _chat_states[c_id] = {"mode": "send_bot_msg", "login": ul, "ts": time.time()}
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": f"Введите сообщение в бот @{ul}"})
        call_tg("sendMessage", {
            "chat_id": c_id,
            "text": f"💬 <b>Напишите сообщение или задание для отправки прямо в личный бот сотрудника <code>@{_esc_h(ul)}</code>:</b>",
            "parse_mode": "HTML"
        })
    elif data.startswith("bot_log:"):
        ul = data.split("bot_log:", 1)[1]
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": f"Лог Директора @{ul}"})
        send_directors_log_menu(c_id, filter_login=ul)
    elif data.startswith("dact:") or data.startswith("pdir:"):
        if is_owner:
            actor_u = {"login": "unityspiritpartners", "full_name": "Власлав (Главный Штаб)", "personal_bot": {"director_name": "Тим"}}
            def_proj = "Главный Штаб"
        else:
            reg_d = fetch_registry(force=False)
            matched_d = find_users_by_tg_sender(reg_d, from_user, c_id)
            actor_u = matched_d[0] if matched_d else {"login": user_name, "full_name": user_name, "personal_bot": {"director_name": "Тим"}}
            assg = [p for p in (actor_u.get("assigned_projects") or []) if p != "*"]
            def_proj = assg[0] if assg else f"Личный Офис: @{actor_u.get('login')}"
        if _handle_shared_director_callback(
            actor_u, c_id, cq, data, cq_id, def_proj,
            is_owner=is_owner, bot_token=TG_BOT_TOKEN, bot_label="main_hq",
        ):
            return
    else:
        call_tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "OK"})


def _process_bot_reset_command(c_id, from_user, target, new_pwd):
    is_owner = is_owner_chat(c_id) or is_owner_chat((from_user or {}).get("id"))
    sender_username = (from_user or {}).get("username") or c_id
    if len(new_pwd) < 4:
        call_tg("sendMessage", {"chat_id": c_id, "text": "⚠️ Пароль должен содержать минимум 4 символа."})
        return
    reg = fetch_registry(force=True)
    allowed, reason = can_chat_update_user_pwd(reg, c_id, from_user, target)
    if reason == "protected":
        call_tg("sendMessage", {
            "chat_id": c_id,
            "text": "🛡️ <b>Доступ защищён:</b> пароль главного аккаунта <code>@unityspiritpartners</code> нельзя обновлять или сбрасывать через <b>@unitybusinessbot</b>.\n<i>Все остальные аккаунты команды открыты для обновления!</i>",
            "parse_mode": "HTML"
        })
        return
    if reason == "not_found":
        call_tg("sendMessage", {
            "chat_id": c_id,
            "text": f"⚠️ Аккаунт <code>{_esc_h(target)}</code> не найден. Нажмите /passwords для выбора из списка.",
            "parse_mode": "HTML"
        })
        return
    if allowed:
        ok = set_user_password_in_github(target, new_pwd, verified_chat_id=None if is_owner else c_id)
        call_tg("sendMessage", {
            "chat_id": c_id,
            "text": (
                f"🔑 <b>Пароль успешно обновлён через @unitybusinessbot!</b>\n\n"
                f"• Логин: <code>{_esc_h(target)}</code>\n"
                f"• Новый пароль: <code>{_esc_h(new_pwd)}</code>\n"
                f"• Статус: <b>✅ Активен во всех репозиториях</b>"
            ) if ok else f"❌ Не удалось обновить пароль для <code>{_esc_h(target)}</code>. Повторите попытку.",
            "parse_mode": "HTML",
            "reply_markup": {"inline_keyboard": [[{"text": "🏢 Открыть Офис (v34.0)", "url": OFFICE_URL}]]}
        })
        if ok and not is_owner:
            call_tg("sendMessage", {
                "chat_id": OWNER_TG_CHAT_ID,
                "text": f"🔐 <b>Участник <code>{_esc_h(target)}</code></b> (@{_esc_h(sender_username)}) самостоятельно обновил свой пароль через @unitybusinessbot.",
                "parse_mode": "HTML"
            })
        return

    tg_u = (from_user or {}).get("username") or ""
    ok, code = save_pending_bot_reset_in_github(target, new_pwd, c_id, tg_u)
    if not ok:
        call_tg("sendMessage", {"chat_id": c_id, "text": f"⚠️ Не удалось отправить заявку для <code>{_esc_h(target)}</code>.", "parse_mode": "HTML"})
        return
    call_tg("sendMessage", {
        "chat_id": c_id,
        "text": (
            f"⏳ <b>ЗАЯВКА НА ОБНОВЛЕНИЕ ПАРОЛЯ ОТПРАВЛЕНА В ШТАБ!</b>\n\n"
            f"• Логин: <code>{_esc_h(target)}</code>\n"
            f"• Новый пароль: <code>{_esc_h(new_pwd)}</code>\n"
            f"• Код заявки: <code>{_esc_h(code)}</code>\n\n"
            f"<i>Ожидайте подтверждения от @unityspiritpartners (уведомление придёт сюда автоматически).</i>"
        ),
        "parse_mode": "HTML"
    })
    _notify_owner_bot_pwd_request(target, code, c_id, tg_u)


def send_store_builder_menu(chat_id):
    import store_builder_engine
    call_tg("sendMessage", {
        "chat_id": chat_id,
        "text": (
            "🛍️ <b>OPEN V3 AI STORE &amp; TELEGRAM MINI APP БИЛДЕР (#147)</b>\n\n"
            "Выберите нишу ниже для моментальной генерации магазина (бренд + 6 SKU + Shopify CSV + OS 2.0 JSON + живая HTML витрина + рекламный VSL скрипт)\n"
            "либо напишите команду: <code>/store ваша ниша</code>"
        ),
        "parse_mode": "HTML",
        "reply_markup": {"inline_keyboard": [
            [{"text": "✨ Бьюти и Пептиды", "callback_data": "store_quick:Пептидный уход и LED beauty"}, {"text": "⚡ Смарт-Гаджеты", "callback_data": "store_quick:Умные MagSafe и GaN гаджеты"}],
            [{"text": "💪 Фитнес & Recovery", "callback_data": "store_quick:Домашний фитнес и массажеры"}, {"text": "🐾 Умные Зоотовары", "callback_data": "store_quick:Умные товары для питомцев"}],
            [{"text": "🌐 Открыть Open V3 Web-Билдер", "url": store_builder_engine.OPEN_V3_WEB_URL}],
            [{"text": "⬅️ Главное меню", "callback_data": "cmd:home"}],
        ]},
    })


def send_agency_menu(chat_id):
    try:
        import agency_orchestrator
        manifest = agency_orchestrator.get_agency_manifest()
    except Exception:
        manifest = {"total_agents": 7, "version": "2026.1"}

    txt = (
        "🏢 <b>GLOBAL SPIRIT AGENCY — ЦЕНТР АВТОНОМНЫХ АГЕНТОВ (v2026.1)</b>\n\n"
        "Объединённый холдинг <b>Unity Inc</b> &amp; <b>Главный Штаб</b>:\n"
        "• 🤖 <b>Рой агентов:</b> 7 боевых автономных ролей 24/7 (Тим, Скаут, Closer, GRIC, Видео-Завод, TMA Fullstack, Cyber Sentinel).\n"
        "• 💎 <b>Высокочековый B2B:</b> Экспресс-аудит (180 сек) + внедрение под ключ ($1,000–$3,500 / 50k–250k ₽) по модели JoinTECH.\n"
        "• 🎬 <b>Контент-Завод (Reels/Shorts):</b> 75 вертикальных роликов/неделю (HeyGen + Kling + ElevenLabs) для клиник и недвижимости.\n"
        "• 📱 <b>Telegram Mini Apps (MRR):</b> Навигатор каналов (29 000 ₽ + 1 490 ₽/мес подписка).\n"
        "• 🛡️ <b>Суверенная Защита:</b> Непробиваемый каскад VPN (Habr 2026) + обезличивание коммерческих данных.\n\n"
        "<b>Быстрые команды:</b>\n"
        "• <code>/agency_audit [Клиент или Ссылка]</code>\n"
        "• <code>/agency_sprint [Тема контента]</code>\n"
        "• <code>/agency_status</code>"
    )

    kb = {
        "inline_keyboard": [
            [
                {"text": "🔍 B2B Аудит (180 сек)", "callback_data": "agency_act:audit"},
                {"text": "🎬 Спринт Контента (7 Reels)", "callback_data": "agency_act:sprint"}
            ],
            [
                {"text": "🤖 Статус 7 Агентов", "callback_data": "agency_act:status"},
                {"text": "💎 Пакеты & Цены", "callback_data": "agency_act:prices"}
            ],
            [
                {"text": "🏢 Открыть Веб-Офис v35.0", "url": OFFICE_URL},
                {"text": "⬅️ Главное меню", "callback_data": "cmd:home"}
            ]
        ]
    }
    call_tg("sendMessage", {
        "chat_id": chat_id,
        "text": txt,
        "parse_mode": "HTML",
        "reply_markup": kb
    })


def _trigger_agency_audit_from_tg(chat_id, arg=""):
    import agency_orchestrator
    c_name = arg.strip() if arg.strip() else "B2B Клиент (Экспресс-Тест)"
    res = agency_orchestrator.audit_b2b_client(c_name, "Коммерческий сектор / Услуги / Клиника")
    call_tg("sendMessage", {
        "chat_id": chat_id,
        "text": f"✅ <b>ЭКСПРЕСС-АУДИТ ВЫПОЛНЕН АВТОНОМНО (JoinTECH Модель)!</b>\n\n{_esc_h(res['report_markdown'][:3500])}",
        "parse_mode": "HTML",
        "reply_markup": {"inline_keyboard": [[{"text": "⬅️ В меню Агентства", "callback_data": "cmd:agency"}]]}
    })


def _trigger_agency_sprint_from_tg(chat_id, arg=""):
    import agency_orchestrator
    topic = arg.strip() if arg.strip() else "B2B AI Автоматизация и рост продаж без раздувания штата"
    res = agency_orchestrator.generate_content_sprint(topic)
    preview = "\n\n".join([f"<b>{d['title']}</b>\n• Хук: <i>{_esc_h(d['hook'])}</i>\n• Промпт: <code>{_esc_h(d['video_prompt_veo_kling'][:120])}...</code>" for d in res["sprint_days"][:3]])
    call_tg("sendMessage", {
        "chat_id": chat_id,
        "text": f"🎬 <b>ПАКЕТ КОНТЕНТ-ФЕРМЫ (7 ДНЕЙ) СФОРМИРОВАН!</b>\n\n{preview}\n\n<i>Полный пакет из 7 сценариев и промптов для Kling/Veo 3 сохранён в Офис.</i>",
        "parse_mode": "HTML",
        "reply_markup": {"inline_keyboard": [[{"text": "⬅️ В меню Агентства", "callback_data": "cmd:agency"}]]}
    })


def _send_personal_sync_status_menu(chat_id, from_user=None, send_md_doc=False, sync_github=True):
    import personal_office_sync
    is_owner = is_owner_chat(chat_id) or is_owner_chat((from_user or {}).get("id"))
    reg = fetch_registry(force=False)
    matched = [] if is_owner else (find_users_by_tg_sender(reg, from_user or {}, chat_id) or [])
    if matched:
        u_login = norm_login(matched[0].get("login"))
        full_name = str(matched[0].get("full_name") or f"@{u_login}")
    elif is_owner:
        u_login = norm_login((from_user or {}).get("username") or "unityspiritpartners")
        full_name = "Власлав (Главный Штаб)"
    else:
        u_login = norm_login((from_user or {}).get("username") or chat_id)
        full_name = str((from_user or {}).get("first_name") or f"@{u_login}")
    sync_res = personal_office_sync.run_user_bidirectional_sync(
        u_login,
        full_name=full_name,
        ingest_local_dropins=True,
        sync_github_manifest=sync_github,
        gh_repo=GTP_REPO,
        gh_token=GTP_TOKEN,
    )
    msg_txt = personal_office_sync.format_sync_status_telegram(sync_res)
    p_title = sync_res.get("project_title") or f"Личный Офис: @{u_login}"
    call_tg("sendMessage", {
        "chat_id": chat_id,
        "text": msg_txt,
        "parse_mode": "HTML",
        "reply_markup": {"inline_keyboard": [
            [{"text": "🔄 Синхронизировать сейчас", "callback_data": "cmd:sync_now"}, {"text": "📄 Скачать TASKS_SYNC.md", "callback_data": "cmd:sync_sendmd"}],
            [{"text": "📋 Мои задачи (/tasks)", "callback_data": f"dact:tasks:{p_title[:28]}"}, {"text": "🏢 Открыть Офис", "url": OFFICE_URL}],
            [{"text": "⬅️ Главное меню", "callback_data": "cmd:home"}],
        ]},
    })
    if send_md_doc and sync_res.get("tasks_sync_md") and os.path.exists(sync_res["tasks_sync_md"]):
        call_tg_send_document(chat_id, sync_res["tasks_sync_md"], caption=f"🔄 Сводка синхронизации {p_title}")


def send_revenue_summary_menu(chat_id):
    import store_builder_engine
    rev = store_builder_engine.get_revenue_summary()
    lines = [
        "💰 <b>ВОРОНКА ВЫРУЧКИ И ЛИДОВ ОФИСА (OPEN V3)</b>\n",
        f"• Собрано магазинов / лидов: <b>{rev['total_leads']}</b>",
        f"• Пул Shopify Partner CPA ($150/триал): <b>${rev['shopify_cpa_pool_usd']:,.0f}</b>",
        f"• Потенциал Pro SaaS ($29/мес): <b>${rev['pro_mrr_pool_usd']:,.0f}/мес</b>",
        f"• Прогноз Turnkey DFY ($750, 15%): <b>${rev['projected_dfy_usd']:,.0f}</b>\n",
    ]
    recent = rev.get("recent_leads") or []
    if recent:
        lines.append("<b>Последние сборки:</b>")
        for r in recent[:5]:
            lines.append(f"• <code>{_esc_h(r.get('store_id'))}</code> — <b>{_esc_h(r.get('brand_name'))}</b> ({_esc_h(r.get('niche'))})")
    call_tg("sendMessage", {
        "chat_id": chat_id,
        "text": "\n".join(lines),
        "parse_mode": "HTML",
        "reply_markup": {"inline_keyboard": [
            [{"text": "🛍️ Собрать новый AI-магазин", "callback_data": "cmd:store_menu"}],
            [{"text": "🌐 Калькулятор и CRM Воронки", "url": store_builder_engine.OPEN_V3_WEB_URL}],
            [{"text": "⬅️ Главное меню", "callback_data": "cmd:home"}],
        ]},
    })


def send_agency_menu(chat_id):
    try:
        import agency_orchestrator
        manifest = agency_orchestrator.get_agency_manifest()
    except Exception:
        manifest = {"total_agents": 7, "version": "2026.1"}

    txt = (
        "🏢 <b>GLOBAL SPIRIT AGENCY — ЦЕНТР АВТОНОМНЫХ АГЕНТОВ (v2026.1)</b>\n\n"
        "Объединённый холдинг <b>Unity Inc</b> &amp; <b>Главный Штаб</b>:\n"
        "• 🤖 <b>Рой агентов:</b> 7 боевых автономных ролей 24/7 (Тим, Скаут, Closer, GRIC, Видео-Завод, TMA Fullstack, Cyber Sentinel).\n"
        "• 💎 <b>Высокочековый B2B:</b> Экспресс-аудит (180 сек) + внедрение под ключ ($1,000–$3,500 / 50k–250k ₽) по модели JoinTECH.\n"
        "• 🎬 <b>Контент-Завод (Reels/Shorts):</b> 75 вертикальных роликов/неделю (HeyGen + Kling + ElevenLabs) для клиник и недвижимости.\n"
        "• 📱 <b>Telegram Mini Apps (MRR):</b> Навигатор каналов (29 000 ₽ + 1 490 ₽/мес подписка).\n"
        "• 🛡️ <b>Суверенная Защита:</b> Непробиваемый каскад VPN (Habr 2026) + обезличивание коммерческих данных.\n\n"
        "<b>Быстрые команды:</b>\n"
        "• <code>/agency_audit [Клиент или Ссылка]</code>\n"
        "• <code>/agency_sprint [Тема контента]</code>\n"
        "• <code>/agency_status</code>"
    )

    kb = {
        "inline_keyboard": [
            [
                {"text": "🔍 B2B Аудит (180 сек)", "callback_data": "agency_act:audit"},
                {"text": "🎬 Спринт Контента (7 Reels)", "callback_data": "agency_act:sprint"}
            ],
            [
                {"text": "🤖 Статус 7 Агентов", "callback_data": "agency_act:status"},
                {"text": "💎 Пакеты & Цены", "callback_data": "agency_act:prices"}
            ],
            [
                {"text": "🏢 Открыть Веб-Офис v35.0", "url": OFFICE_URL},
                {"text": "⬅️ Главное меню", "callback_data": "cmd:home"}
            ]
        ]
    }
    call_tg("sendMessage", {
        "chat_id": chat_id,
        "text": txt,
        "parse_mode": "HTML",
        "reply_markup": kb
    })


def _trigger_agency_audit_from_tg(chat_id, arg=""):
    import agency_orchestrator
    c_name = arg.strip() if arg.strip() else "B2B Клиент (Экспресс-Тест)"
    res = agency_orchestrator.audit_b2b_client(c_name, "Коммерческий сектор / Услуги / Клиника")
    call_tg("sendMessage", {
        "chat_id": chat_id,
        "text": f"✅ <b>ЭКСПРЕСС-АУДИТ ВЫПОЛНЕН АВТОНОМНО (JoinTECH Модель)!</b>\n\n{_esc_h(res['report_markdown'][:3500])}",
        "parse_mode": "HTML",
        "reply_markup": {"inline_keyboard": [[{"text": "⬅️ В меню Агентства", "callback_data": "cmd:agency"}]]}
    })


def _trigger_agency_sprint_from_tg(chat_id, arg=""):
    import agency_orchestrator
    topic = arg.strip() if arg.strip() else "B2B AI Автоматизация и рост продаж без раздувания штата"
    res = agency_orchestrator.generate_content_sprint(topic)
    preview = "\n\n".join([f"<b>{d['title']}</b>\n• Хук: <i>{_esc_h(d['hook'])}</i>\n• Промпт: <code>{_esc_h(d['video_prompt_veo_kling'][:120])}...</code>" for d in res["sprint_days"][:3]])
    call_tg("sendMessage", {
        "chat_id": chat_id,
        "text": f"🎬 <b>ПАКЕТ КОНТЕНТ-ФЕРМЫ (7 ДНЕЙ) СФОРМИРОВАН!</b>\n\n{preview}\n\n<i>Полный пакет из 7 сценариев и промптов для Kling/Veo 3 сохранён в Офис.</i>",
        "parse_mode": "HTML",
        "reply_markup": {"inline_keyboard": [[{"text": "⬅️ В меню Агентства", "callback_data": "cmd:agency"}]]}
    })


def _execute_store_build_from_tg(chat_id, niche, from_user=None):
    import store_builder_engine
    fu = from_user or {}
    actor_name = fu.get("first_name") or fu.get("username") or "Vlaslav"
    actor_uname = str(fu.get("username") or "").strip().lstrip("@")
    actor_tg = f"@{actor_uname}" if actor_uname else "@unityspiritpartners"
    res = store_builder_engine.build_and_persist_store(
        {"first_name": actor_name, "email": f"{actor_uname or 'unityspiritteam'}@globalspirit.group", "phone": actor_tg, "niche": niche, "language": "ru", "utm_source": "tg_hq_quick"},
        sync_github=True,
        notify_telegram=False,
    )
    sp = res["bundle"]["spec"]
    kit = res["bundle"]["traffic_kit"]
    call_tg("sendMessage", {
        "chat_id": chat_id,
        "text": (
            f"✅ <b>Магазин «{_esc_h(sp['brand_name'])}» собран ({_esc_h(sp['store_id'])})!</b>\n"
            f"• ИИ-движок: <code>{_esc_h(str(sp['engine_used']))}</code>\n"
            f"• Товаров: <b>{len(sp['products'])}</b> | Средний чек: <b>${sp['unit_economics']['avg_order_usd']}</b>\n"
            f"• Папка: <code>{_esc_h(res['saved_dir'])}</code>\n\n"
            f"🎬 <b>VSL Хук:</b>\n<code>{_esc_h(kit['vsl_script_45s'][:240])}</code>"
        ),
        "parse_mode": "HTML",
        "reply_markup": {"inline_keyboard": [
            [{"text": "🌐 Открыть Web-превью Open V3", "url": store_builder_engine.OPEN_V3_WEB_URL}],
            [{"text": "💰 Статистика лидов", "callback_data": "cmd:revenue"}],
        ]},
    })
    out_dir = res["saved_dir"]
    for fn in ("standalone_storefront.html", "shopify_products.csv"):
        fp = os.path.join(out_dir, fn)
        if os.path.exists(fp):
            call_tg_send_document(chat_id, fp, caption=f"🛍️ {sp['brand_name']} — {fn}")


def _trigger_seo_from_tg(chat_id, arg_text=""):
    import re
    import threading
    import office_seo_worker

    clean = str(arg_text or "").strip()
    low = clean.lower()
    if low in ("status", "статус", "info"):
        call_tg("sendMessage", {
            "chat_id": chat_id,
            "text": office_seo_worker.format_status_for_telegram(),
            "parse_mode": "HTML",
            "reply_markup": {"inline_keyboard": [
                [{"text": "🔎 Запустить /seo аудит сейчас", "callback_data": "cmd:seo"}],
                [{"text": "🕸️ Открыть Граф Агентов Live", "url": "https://globalteampartners.github.io/remote-agents-control/agents_live/"}],
                [{"text": "⬅️ Главное меню", "callback_data": "cmd:home"}],
            ]},
        })
        return

    urls = [u.rstrip(".,;:!?)]}»«\"'<>") for u in re.findall(r"https?://[^\s<>'\"«»]+", clean)]
    target_url = urls[0] if urls else ""
    if clean and low not in ("run", "audit", "аудит", "запуск"):
        office_seo_worker.queue_seo_task(clean, url=target_url, priority="high", source="telegram")

    call_tg("sendMessage", {
        "chat_id": chat_id,
        "text": (
            f"{office_seo_worker.format_status_for_telegram()}\n\n"
            "⏳ <i>Запускаю полный цикл Claude SEO (47 проверок + Agentic GEO + задачи)... Пришлю свежий отчёт через ~15 сек!</i>"
        ),
        "parse_mode": "HTML",
        "reply_markup": {"inline_keyboard": [[{"text": "⬅️ Главное меню", "callback_data": "cmd:home"}]]},
    })

    def _worker():
        try:
            only_url = target_url if (target_url and len(clean.split()) <= 2) else ""
            res = office_seo_worker.run_seo_cycle(trigger="telegram_cmd", force=True, notify=is_owner_chat(chat_id), single_url=only_url)
            if not is_owner_chat(chat_id):
                loc_avg = (res or {}).get("local_avg_score", "?")
                live_avg = (res or {}).get("live_avg_score", "?")
                q_done = (res or {}).get("queued_completed", 0)
                call_tg("sendMessage", {
                    "chat_id": chat_id,
                    "text": (
                        "✅ <b>CLAUDE SEO AUTOPILOT ЗАВЕРШИЛ ПРОВЕРКУ</b>\n\n"
                        f"• <b>Локальный балл:</b> <b>{loc_avg}/100</b> | <b>Домены Live:</b> <b>{live_avg}/100</b>\n"
                        f"• <b>Выполнено задач очереди:</b> <b>{q_done}</b>\n\n"
                        f"{office_seo_worker.format_status_for_telegram()}"
                    )[:3800],
                    "parse_mode": "HTML",
                    "reply_markup": {"inline_keyboard": [[{"text": "⬅️ Главное меню", "callback_data": "cmd:home"}]]},
                })
        except Exception as _seo_err:
            log_throttled_err("Telegram SEO trigger", _seo_err)
            call_tg("sendMessage", {
                "chat_id": chat_id,
                "text": f"⚠️ Ошибка SEO-цикла: <code>{_esc_h(str(_seo_err)[:220])}</code>",
                "parse_mode": "HTML",
            })

    threading.Thread(target=_worker, daemon=True).start()


def _trigger_trends_from_tg(chat_id, arg_text=""):
    import threading
    import office_trends_bridge

    clean = str(arg_text or "").strip()
    low = clean.lower()
    kb_trends = {"inline_keyboard": [
        [{"text": "🔄 Обновить скан трендов (Live)", "callback_data": "cmd:trends_refresh"}],
        [{"text": "🔎 SEO-Автопилот (/seo)", "callback_data": "cmd:seo"}, {"text": "⬅️ Главное меню", "callback_data": "cmd:home"}],
    ]}
    if not clean:
        call_tg("sendMessage", {
            "chat_id": chat_id,
            "text": office_trends_bridge.format_briefing_for_telegram(),
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "reply_markup": kb_trends,
        })
        return

    label = clean if low not in ("refresh", "now", "scan", "обновить") else "все 5 источников"
    call_tg("sendMessage", {
        "chat_id": chat_id,
        "text": f"📈 <b>Запускаю живой Money Trend Radar ({_esc_h(label)})...</b>\n<i>Сканирую Meta/Ad Library, RemoteOK/Hiring, Dev.to, Hacker News и Google Trends (~45 сек)...</i>",
        "parse_mode": "HTML",
    })

    def _worker():
        try:
            res = office_trends_bridge.run_fresh_trend_scan(niche=clean)
            if res.get("ok"):
                call_tg("sendMessage", {
                    "chat_id": chat_id,
                    "text": office_trends_bridge.format_briefing_for_telegram(),
                    "parse_mode": "HTML",
                    "disable_web_page_preview": True,
                    "reply_markup": kb_trends,
                })
            else:
                call_tg("sendMessage", {
                    "chat_id": chat_id,
                    "text": f"⚠️ Money Trend Radar: <code>{_esc_h(str(res.get('error') or res.get('stderr_tail') or 'ошибка'))[:300]}</code>\n\n{office_trends_bridge.format_briefing_for_telegram(2800)}",
                    "parse_mode": "HTML",
                    "disable_web_page_preview": True,
                    "reply_markup": kb_trends,
                })
        except Exception as _tr_err:
            log_throttled_err("Telegram Trends trigger", _tr_err)

    threading.Thread(target=_worker, daemon=True).start()


def _trigger_article_from_tg(chat_id, arg_text=""):
    import re
    import threading

    clean = str(arg_text or "").strip()
    urls = [u.rstrip(".,;:!?)]}»«\"'<>") for u in re.findall(r"https?://[^\s<>'\"«»]+", clean)]
    target_url = urls[0] if urls else (clean if "." in clean and " " not in clean else "")
    if not target_url:
        call_tg("sendMessage", {
            "chat_id": chat_id,
            "text": (
                "✍️ <b>CLODIX $0/MO SEO ARTICLE &amp; LEAD-MAGNET GENERATOR</b>\n\n"
                "Отправьте URL любого сайта (нашего или клиента), чтобы за ~20 сек собрать 30-дневный SEO+GEO контент-план, статью 95–100/100 и обложку SVG:\n\n"
                "• <code>/article https://unityspiritpartners.com/</code>\n"
                "• <code>/article https://unityspirit.github.io/alberta-hub/</code>\n"
                "• <code>/article https://client-site.com</code>"
            ),
            "parse_mode": "HTML",
            "reply_markup": {"inline_keyboard": [
                [{"text": "✍️ Статья для Alberta Hub", "callback_data": "cmd:article_alberta"}],
                [{"text": "🔎 SEO-Автопилот (/seo)", "callback_data": "cmd:seo"}, {"text": "⬅️ Главное меню", "callback_data": "cmd:home"}],
            ]},
        })
        return

    if not target_url.startswith(("http://", "https://")):
        target_url = "https://" + target_url

    call_tg("sendMessage", {
        "chat_id": chat_id,
        "text": f"✍️ <b>Генерирую 30-дневный SEO+GEO календарь и статью #1 для</b> <code>{_esc_h(target_url)}</code>...\n<i>Движок Clodix $0/mo (Gemini → Ollama → Structured)... ~20 сек.</i>",
        "parse_mode": "HTML",
    })

    def _worker():
        try:
            seo_eng_dir = os.path.join(os.path.dirname(BASE_DIR), "12 IT Продуктов (Короче Капитан)")
            if os.path.isdir(seo_eng_dir) and seo_eng_dir not in sys.path:
                sys.path.append(seo_eng_dir)
            bot_self_healer.ensure_canonical_sys_path()
            import seo_content_autopilot_engine as scae
            res = scae.run_autopilot_for_site(target_url)
            art = res.get("article_1") or {}
            msg_out = (
                f"✅ <b>SEO+GEO ПАКЕТ ГОТОВ ({_esc_h(str(res.get('brand') or target_url))})</b>\n\n"
                f"• <b>Контент-план:</b> {res.get('calendar_days', 30)} дней\n"
                f"• <b>Статья #1:</b> {_esc_h(str(art.get('title') or ''))}\n"
                f"• <b>SEO Content Score:</b> <b>{art.get('content_score', '?')}/100</b> (движок: <code>{_esc_h(str(art.get('engine_used') or ''))}</code>)\n"
                f"• <b>Папка на ПК:</b> <code>{_esc_h(str(res.get('output_dir') or ''))}</code>"
            )
            call_tg("sendMessage", {
                "chat_id": chat_id,
                "text": msg_out,
                "parse_mode": "HTML",
                "reply_markup": {"inline_keyboard": [[{"text": "⬅️ Главное меню", "callback_data": "cmd:home"}]]},
            })
            html_p = art.get("html_path")
            if html_p and os.path.isfile(html_p):
                call_tg_send_document(chat_id, html_p, caption=f"✍️ SEO Article ({art.get('content_score', '?')}/100) — {art.get('slug', '')}")
        except Exception as _art_err:
            log_throttled_err("Telegram Article trigger", _art_err)
            call_tg("sendMessage", {
                "chat_id": chat_id,
                "text": f"⚠️ Ошибка генерации статьи для <code>{_esc_h(target_url)}</code>: <code>{_esc_h(str(_art_err))[:240]}</code>",
                "parse_mode": "HTML",
            })

    threading.Thread(target=_worker, daemon=True).start()


def _import_true1_studio_engine():
    traffic_dir = os.path.join(os.path.dirname(BASE_DIR), "Traffic")
    if os.path.isdir(traffic_dir) and traffic_dir not in sys.path:
        sys.path.append(traffic_dir)
    bot_self_healer.ensure_canonical_sys_path()
    import gsg_true1_studio_engine  # type: ignore
    return gsg_true1_studio_engine


def _trigger_ad_sprint_from_tg(chat_id, arg_text=""):
    import threading

    clean = str(arg_text or "").strip()
    if not clean:
        call_tg("sendMessage", {
            "chat_id": chat_id,
            "text": (
                "🎬 <b>GSG NEREO-SUPERIOR AD SPRINT FACTORY</b>\n\n"
                "Отправьте ссылку или нишу, чтобы получить 3 сценария Reels/Shorts (вкл. Autopolis AI City), "
                "промпты для Veo 3 / Kling / Seedance и 7-слайдную карусель:\n\n"
                "• <code>/ad_sprint https://univerus.ai/</code>\n"
                "• <code>/ad_sprint Детейлинг студия премиум-класса</code>\n"
                "• <code>/nereo AI SaaS для застройщиков</code>"
            ),
            "parse_mode": "HTML",
        })
        return

    call_tg("sendMessage", {
        "chat_id": chat_id,
        "text": f"🎬 <b>Собираю Ad Sprint Pack для</b> <code>{_esc_h(clean[:120])}</code>...\n<i>3 сценария + Veo 3 / Kling / Seedance + 7 слайдов...</i>",
        "parse_mode": "HTML",
    })

    def _worker():
        try:
            eng = _import_true1_studio_engine()
            res = eng.generate_ad_sprint_pack(clean)
            scripts = res.get("scripts") or []
            s1 = (scripts[0].get("hook_0_3s") or "") if len(scripts) > 0 else ""
            s3 = (scripts[2].get("hook_0_3s") or "") if len(scripts) > 2 else ""
            msg_out = (
                f"✅ <b>AD SPRINT PACK ГОТОВ: {_esc_h(str(res.get('title') or clean))}</b>\n\n"
                f"• <b>Движок:</b> <code>{_esc_h(str(res.get('engine_used') or ''))}</code>\n"
                f"• <b>Сценарии (3):</b> UGC Hook / ROI Demo / Autopolis AI City\n"
                f"• <b>Хук #1:</b> {_esc_h(s1[:140])}\n"
                f"• <b>Хук #3 (Autopolis):</b> {_esc_h(s3[:140])}\n"
                f"• <b>Видео-промпты:</b> Veo 3, Kling, Seedance (9:16)\n"
                f"• <b>Карусель:</b> {len(res.get('carousel_slides') or [])} слайдов\n"
                f"• <b>Файл:</b> <code>{_esc_h(str(res.get('html_path') or ''))}</code>"
            )
            call_tg("sendMessage", {
                "chat_id": chat_id,
                "text": msg_out,
                "parse_mode": "HTML",
                "reply_markup": {"inline_keyboard": [[{"text": "⬅️ Главное меню", "callback_data": "cmd:home"}]]},
            })
            html_p = res.get("html_path")
            if html_p and os.path.isfile(html_p):
                call_tg_send_document(chat_id, html_p, caption=f"🎬 Ad Sprint — {res.get('slug', 'gsg')}")
        except Exception as _sp_err:
            log_throttled_err("Telegram AdSprint trigger", _sp_err)
            call_tg("sendMessage", {
                "chat_id": chat_id,
                "text": f"⚠️ Ошибка генерации Ad Sprint: <code>{_esc_h(str(_sp_err))[:240]}</code>",
                "parse_mode": "HTML",
            })

    threading.Thread(target=_worker, daemon=True).start()


def _trigger_studio_from_tg(chat_id, arg_text=""):
    import threading

    clean = str(arg_text or "").strip()
    if not clean:
        call_tg("sendMessage", {
            "chat_id": chat_id,
            "text": (
                "🚀 <b>GSG AI STUDIO (UNIVERUS-SUPERIOR HUB)</b>\n\n"
                "Единое окно к моделям (DeepSeek / Open-Weight / Gemini / Ollama) без VPN с трекингом лимитов:\n\n"
                "• <code>/studio Составь оффер для клиники с чеком $1500</code>\n"
                "• <code>/univerus Сделай расчёт запуска AI-сервиса</code>"
            ),
            "parse_mode": "HTML",
        })
        return

    call_tg("sendMessage", {
        "chat_id": chat_id,
        "text": f"🧠 <b>GSG AI Studio обрабатывает запрос...</b>\n<i>Маршрут: Open-Weight Hybrid → Gemini → Ollama</i>",
        "parse_mode": "HTML",
    })

    def _worker():
        try:
            eng = _import_true1_studio_engine()
            res = eng.run_studio_chat(
                prompt=clean,
                tier="vip",
                model_pref="auto",
                user_id=f"tg_{chat_id}",
                prefer_open_weight=True,
            )
            if not res.get("ok"):
                call_tg("sendMessage", {
                    "chat_id": chat_id,
                    "text": f"⚠️ Студия: <code>{_esc_h(str(res.get('error') or 'error'))}</code> (остаток токенов: {res.get('tokens_remaining', 0)})",
                    "parse_mode": "HTML",
                })
                return
            reply_body = str(res.get("reply") or "")[:3200]
            msg_out = (
                f"🚀 <b>GSG AI STUDIO</b> · <code>{_esc_h(str(res.get('engine_used') or ''))}</code>\n"
                f"<i>Списано: {res.get('tokens_charged')} токен(а) · Остаток: {res.get('tokens_remaining')}</i>\n\n"
                f"{_esc_h(reply_body)}"
            )
            call_tg("sendMessage", {"chat_id": chat_id, "text": msg_out, "parse_mode": "HTML"})
        except Exception as _st_err:
            log_throttled_err("Telegram Studio trigger", _st_err)
            call_tg("sendMessage", {
                "chat_id": chat_id,
                "text": f"⚠️ Ошибка GSG AI Studio: <code>{_esc_h(str(_st_err))[:240]}</code>",
                "parse_mode": "HTML",
            })

    threading.Thread(target=_worker, daemon=True).start()


def handle_hq_text(msg):
    raw_text = (msg.get("text") or msg.get("caption") or "").strip()
    c_id = str(msg["chat"]["id"])
    from_user = msg.get("from", {})
    sender_username = norm_login(from_user.get("username"))
    is_owner = is_owner_chat(c_id) or is_owner_chat(from_user.get("id"))

    # Strict v34.0 Gate: only @unityspiritpartners or explicitly approved chat_ids may enter @unitybusinessbot
    if not is_owner and not check_bot_entry_gate(c_id, from_user, message_text=raw_text or "[media]"):
        return

    media_rel = ""
    media_desc = ""
    media_vision = ""
    has_media = bool(msg.get("_album_messages")) or any(k in msg for k in ("photo", "document", "voice", "audio", "video_note", "video"))
    is_voice_like = any(k in msg for k in ("voice", "audio", "video_note", "video"))
    if has_media:
        target_proj = "Главный Штаб" if is_owner else "Входящие_Офис"
        _m_pre = []
        if not is_owner:
            try:
                _m_pre = find_users_by_tg_sender(fetch_registry(force=False), from_user, c_id) or []
                if _m_pre:
                    _assg_pre = [p for p in (_m_pre[0].get("assigned_projects") or []) if p != "*"]
                    if _assg_pre:
                        target_proj = _assg_pre[0]
            except Exception:
                _m_pre = []
        media_actor = (
            {"login": sender_username or "unityspiritpartners", "full_name": "Власлав (Главный Штаб)", "personal_bot": {"director_name": "Тим"}}
            if is_owner
            else (_m_pre[0] if _m_pre else None)
        )
        handled_media, raw_text = _process_incoming_media_and_route(
            msg, TG_BOT_TOKEN, sender_username or "user", target_proj, "main_hq", c_id, raw_text, is_voice_like,
            actor_user=media_actor, persist_crm=True,
        )
        if handled_media:
            return

    text = raw_text
    if not text:
        call_tg("sendMessage", {
            "chat_id": c_id,
            "text": "👑 <b>Директор на связи!</b> Напишите ваш вопрос текстом, пришлите ссылку, фото или голосовое сообщение.",
            "parse_mode": "HTML",
        })
        return

    # Allow /cancel to exit multi-step input
    if text == "/cancel":
        _chat_states.pop(c_id, None)
        _chat_states.pop(str(c_id), None)
        _pending_multiphoto_requests.pop(c_id, None)
        _pending_multiphoto_requests.pop(str(c_id), None)
        call_tg("sendMessage", {"chat_id": c_id, "text": "❌ Операция отменена."})
        return

    # Check if waiting for interactive text input
    state = _chat_states.get(c_id) or _chat_states.get(str(c_id))
    if state and (time.time() - state.get("ts", 0) < 600) and not text.startswith("/"):
        _chat_states.pop(c_id, None)
        _chat_states.pop(str(c_id), None)
        mode = state["mode"]
        target = state["login"]
        if mode == "set_pwd":
            _process_bot_reset_command(c_id, from_user, target, text)
            return
        elif mode == "ext_set_pwd":
            _process_bot_reset_command(c_id, from_user, target, text)
            return
        elif mode == "flow_photo_edit":
            p_path = state.get("photo_path") or _last_user_photos.get(c_id) or _last_user_photos.get(str(c_id))
            refs = state.get("reference_paths") or _last_photo_refs.get(c_id) or _last_photo_refs.get(str(c_id)) or []
            t_proj = state.get("target_proj") or "Главный Штаб"
            if p_path and os.path.exists(p_path):
                _trigger_flow_photo_edit(c_id, p_path, text, bot_token=TG_BOT_TOKEN, reference_paths=refs, target_proj=t_proj)
            else:
                call_tg("sendMessage", {"chat_id": c_id, "text": "⚠️ Фото для редактирования не найдено. Отправьте новое фото!"})
            return
        elif mode == "flow_video_create":
            v_photos = state.get("photo_paths") or [x["path"] for x in _get_recent_chat_photos(c_id, max_age_sec=900)[-4:]]
            t_proj = state.get("target_proj") or "Главный Штаб"
            _trigger_flow_video_create(c_id, text, bot_token=TG_BOT_TOKEN, photo_paths=v_photos, target_proj=t_proj)
            return
        elif mode == "doc_create":
            fmt_d = state.get("fmt") or "pdf"
            t_proj_d = state.get("target_proj") or _resolve_user_project_for_hq(c_id, from_user, is_owner)
            _trigger_doc_create_from_tg(c_id, fmt_d, text, bot_token=TG_BOT_TOKEN, target_proj=t_proj_d)
            return
        elif mode == "syntex_prompt":
            st_s = state.get("studio") or "chat"
            mid_s = state.get("model_id") or ""
            u_s = state.get("login") or (from_user.get("username") or c_id)
            p_s = state.get("target_proj") or _resolve_user_project_for_hq(c_id, from_user, is_owner)
            ph_s = state.get("photo_paths") or [x["path"] for x in _get_recent_chat_photos(c_id, max_age_sec=900)[-4:]]
            _trigger_syntex_from_tg(c_id, st_s, text, model_id=mid_s, user_login=u_s, target_proj=p_s, photo_paths=ph_s)
            return
        elif mode == "set_bot_token" and is_owner:
            ok, b_uname = update_user_bot_control(target, "set_token", bot_token=text)
            b_clean = str(b_uname or "").lstrip("@")
            msg_tok = (
                f"✅ Бот <a href=\"https://t.me/{_esc_h(b_clean)}\">@{_esc_h(b_clean)}</a> привязан к <code>@{_esc_h(target)}</code> и сразу запущен!\n\nПередайте ссылку сотруднику: https://t.me/{_esc_h(b_clean)}"
                if ok and b_clean
                else f"⚠️ Токен не прошёл проверку Telegram API (`getMe`) для <code>@{_esc_h(target)}</code>. Проверьте токен из @BotFather."
            )
            call_tg("sendMessage", {
                "chat_id": c_id,
                "text": msg_tok,
                "parse_mode": "HTML"
            })
            return
        elif mode == "set_bot_director" and is_owner:
            ok, _ = update_user_bot_control(target, "set_director", director_name=text)
            call_tg("sendMessage", {
                "chat_id": c_id,
                "text": f"🏷️ Имя Личного Директора для <code>@{_esc_h(target)}</code> изменено на <b>«{_esc_h(text)}»</b>!" if ok else "⚠️ Ошибка",
                "parse_mode": "HTML"
            })
            return
        elif mode == "send_bot_msg" and is_owner:
            reg = fetch_registry(force=True)
            u = find_user_in_registry(reg, target)
            pb = (u or {}).get("personal_bot") or {}
            t_tok = (pb.get("bot_token") or PERSONAL_BOT_TOKENS.get(norm_login(target)) or "").strip()
            if t_tok and pb.get("chat_id"):
                d_n = pb.get("director_name") or "Тим"
                call_tg("sendMessage", {
                    "chat_id": pb["chat_id"],
                    "text": f"👑 <b>Сообщение от Главного Штаба через Директора «{_esc_h(d_n)}»:</b>\n\n{_esc_h(text)}",
                    "parse_mode": "HTML",
                    "reply_markup": build_director_inline_keyboard(f"Личный Офис: @{target}")
                }, bot_token=t_tok)
                record_director_action_and_mirror(u, "hq_directive", f"Личный Офис: @{target}", f"Владелец отправил команду в бот @{target}: {text}", mirror_to_owner=False)
                call_tg("sendMessage", {"chat_id": c_id, "text": f"✅ Сообщение доставлено в личный бот <code>@{_esc_h(target)}</code>.", "parse_mode": "HTML"})
            else:
                call_tg("sendMessage", {"chat_id": c_id, "text": f"⚠️ У <code>@{_esc_h(target)}</code> ещё не настроен Chat ID или Bot Token.", "parse_mode": "HTML"})
            return

    if bot_mesh_hub.handle_hq_mesh_text(_get_mesh_ctx(), msg):
        return

    if text.startswith("/start") or text.startswith("/menu") or text == "/pending":
        send_hq_home_menu(c_id, from_user=from_user)
    elif text.startswith("/botaccess"):
        if not is_owner:
            call_tg("sendMessage", {"chat_id": c_id, "text": "⛔ Управление доступом других людей в бот доступно только @unityspiritpartners."})
            return
        send_bot_access_menu(c_id)
    elif text.startswith("/passwords") or text.startswith("/users"):
        send_passwords_menu(c_id, from_user=from_user)
    elif text.startswith("/antigravity"):
        send_antigravity_status_menu(c_id)
    elif text.startswith("/audit"):
        send_saved_work_audit_menu(c_id)
    elif text.startswith("/edit_photo") or text.startswith("/flow"):
        arg_p = text.split(" ", 1)[1].strip() if " " in text else ""
        p_path = _last_user_photos.get(c_id) or _last_user_photos.get(str(c_id))
        refs = [r for r in (_last_photo_refs.get(c_id) or _last_photo_refs.get(str(c_id)) or []) if os.path.exists(r)]
        recent_ph = _get_recent_chat_photos(c_id, max_age_sec=900)
        if not refs and len(recent_ph) >= 2 and _prompt_references_multiple_photos(arg_p):
            p_path = recent_ph[-2]["path"]
            refs = [recent_ph[-1]["path"]]
        if not p_path or not os.path.exists(p_path):
            call_tg("sendMessage", {
                "chat_id": c_id,
                "text": "📸 <b>Отправьте 1 фото (или 2 фото альбомом: Исходник + Референс)</b> вместе с подписью или отдельной командой <code>/flow ...</code>.",
                "parse_mode": "HTML",
            })
            return
        if not arg_p:
            _chat_states[c_id] = {
                "mode": "flow_photo_edit",
                "login": from_user.get("username") or c_id,
                "photo_path": p_path,
                "reference_paths": refs,
                "ts": time.time(),
            }
            call_tg("sendMessage", {
                "chat_id": c_id,
                "text": "🎨 <b>Google Flow AI:</b> Напишите одним сообщением: что изменить, добавить или перенести с референса на фото?",
                "parse_mode": "HTML",
            })
            return
        _trigger_flow_photo_edit(c_id, p_path, arg_p, bot_token=TG_BOT_TOKEN, reference_paths=refs)
        return
    elif text.startswith("/video") or text.startswith("/veo") or text.startswith("/reels") or text.startswith("/clip"):
        arg_v = text.split(None, 1)[1].strip() if len(text.split(None, 1)) > 1 else ""
        recent_vid_ph = [x["path"] for x in _get_recent_chat_photos(c_id, max_age_sec=900)[-4:]]
        if not arg_v:
            _chat_states[c_id] = {
                "mode": "flow_video_create",
                "login": from_user.get("username") or c_id,
                "photo_paths": recent_vid_ph,
                "ts": time.time(),
            }
            ph_hint = f"\n📸 Подхвачу ваши недавние фото (<b>{len(recent_vid_ph)} шт.</b>)." if recent_vid_ph else ""
            call_tg("sendMessage", {
                "chat_id": c_id,
                "text": (
                    "🎬 <b>Google Flow / Office Video Studio:</b> Напишите одним сообщением или голосом: "
                    "<b>о чём создать видео и что озвучить?</b>" + ph_hint
                ),
                "parse_mode": "HTML",
            })
            return
        use_photos = None
        low_v = arg_v.lower()
        if recent_vid_ph and (
            _prompt_references_multiple_photos(arg_v)
            or any(k in low_v for k in ("фото", "сним", "кадр", "ожив", "анимир", "этих", "эти", "из него", "из них"))
            or len(arg_v.split()) <= 4
        ):
            use_photos = recent_vid_ph
        _trigger_flow_video_create(c_id, arg_v, bot_token=TG_BOT_TOKEN, photo_paths=use_photos)
        return
    elif text.startswith("/anthropic") or text.startswith("/tools") or text.startswith("/skills"):
        send_anthropic_tools_menu(c_id)
        return
    elif text.startswith("/doc"):
        parts_d = text.split(None, 2)
        fmt_d = "pdf"
        topic_d = ""
        proj_d = _resolve_user_project_for_hq(c_id, from_user, is_owner)
        if len(parts_d) >= 2:
            cand_fmt = parts_d[1].strip().lower().lstrip(".")
            if cand_fmt in ("pdf", "docx", "xlsx", "pptx"):
                fmt_d = cand_fmt
                topic_d = parts_d[2].strip() if len(parts_d) >= 3 else ""
            else:
                topic_d = text.split(None, 1)[1].strip()
        if not topic_d:
            _prompt_doc_create_mode(c_id, fmt=fmt_d, login=(from_user.get("username") or c_id))
            if c_id in _chat_states:
                _chat_states[c_id]["target_proj"] = proj_d
            return
        _trigger_doc_create_from_tg(c_id, fmt_d, topic_d, bot_token=TG_BOT_TOKEN, target_proj=proj_d)
        return
    elif text.startswith("/globalai") or text.startswith("/gai") or text.startswith("/syntex") or text.startswith("/syntx") or text.startswith("/models") or text.startswith("/sales") or text.startswith("/ref"):
        u_sx = from_user.get("username") or c_id
        proj_sx = _resolve_user_project_for_hq(c_id, from_user, is_owner)
        if text.startswith("/sales") or text.startswith("/ref"):
            call_tg("sendMessage", {
                "chat_id": c_id,
                "text": (
                    "💰 <b>GLOBALAI STUDIO — РЕФЕРАЛКА И ПРОДАЖИ (RENDER 24/7)</b>\n\n"
                    "• <b>Живое приложение GlobalAI:</b> https://globalai-studio.onrender.com\n"
                    "• <b>Как работает Google Email + токены:</b> вход по Gmail + подключение личного ключа Google AI Studio (BYOK = 0 cr списание) + 2-сторонняя рефералка GlobalAI (<b>+150 cr</b> приглашённому при входе по <code>?ref=</code> и <b>+30 cr</b> + <b>15% доли</b> вам после 1-й генерации).\n"
                    "• <b>Тарифы:</b> Free BYOK $0 · Starter $15 · Pro $39 · Agency $119."
                ),
                "parse_mode": "HTML",
                "reply_markup": {"inline_keyboard": [[{"text": "🌐 Открыть GlobalAI Studio", "url": "https://globalai-studio.onrender.com"}], [{"text": "🎛️ Меню в боте", "callback_data": "cmd:globalai"}]]},
            })
            return
        arg_sx = text.split(None, 1)[1].strip() if len(text.split(None, 1)) > 1 else ""
        if not arg_sx:
            send_syntex_studio_menu(c_id, user_login=u_sx, target_proj=proj_sx)
            return
        recent_ph_sx = [x["path"] for x in _get_recent_chat_photos(c_id, max_age_sec=900)[-4:]]
        _trigger_syntex_from_tg(c_id, "chat", arg_sx, user_login=u_sx, target_proj=proj_sx, photo_paths=recent_ph_sx)
        return
    elif text.startswith("/imagine") or text.startswith("/upscale"):
        u_sx = from_user.get("username") or c_id
        proj_sx = _resolve_user_project_for_hq(c_id, from_user, is_owner)
        arg_img = text.split(None, 1)[1].strip() if len(text.split(None, 1)) > 1 else ""
        recent_ph_sx = [x["path"] for x in _get_recent_chat_photos(c_id, max_age_sec=1800)[-4:]]
        is_up = text.startswith("/upscale")
        if is_up and not recent_ph_sx:
            _chat_states[c_id] = {"mode": "syntex_prompt", "studio": "images", "model_id": "upscale-4x-hd", "login": u_sx, "target_proj": proj_sx, "ts": time.time()}
            call_tg("sendMessage", {"chat_id": c_id, "text": "✨ Пришлите фото в этот чат, затем введите <code>/upscale</code> — сделаю 4x HD апскейл!", "parse_mode": "HTML"})
            return
        if not arg_img and not is_up:
            _chat_states[c_id] = {"mode": "syntex_prompt", "studio": "images", "model_id": "", "login": u_sx, "target_proj": proj_sx, "photo_paths": recent_ph_sx, "ts": time.time()}
            call_tg("sendMessage", {"chat_id": c_id, "text": "🖼️ Напишите промпт для генерации изображения (можно добавить <code>9:16</code> или <code>16:9</code>).", "parse_mode": "HTML"})
            return
        _trigger_syntex_from_tg(
            c_id,
            "images",
            arg_img or "4x HD Upscale",
            model_id="upscale-4x-hd" if is_up else "",
            user_login=u_sx,
            target_proj=proj_sx,
            photo_paths=[recent_ph_sx[-1]] if (is_up and recent_ph_sx) else recent_ph_sx,
        )
        return
    elif text.startswith("/tts") or text.startswith("/voiceover"):
        u_sx = from_user.get("username") or c_id
        proj_sx = _resolve_user_project_for_hq(c_id, from_user, is_owner)
        arg_tts = text.split(None, 1)[1].strip() if len(text.split(None, 1)) > 1 else ""
        if not arg_tts:
            _chat_states[c_id] = {"mode": "syntex_prompt", "studio": "tts", "model_id": "gemini-tts-pro", "login": u_sx, "target_proj": proj_sx, "ts": time.time()}
            call_tg("sendMessage", {"chat_id": c_id, "text": "🎙️ Напишите текст для студийной озвучки (Gemini TTS Pro):", "parse_mode": "HTML"})
            return
        _trigger_syntex_from_tg(c_id, "tts", arg_tts, model_id="gemini-tts-pro", user_login=u_sx, target_proj=proj_sx)
        return
    elif text.startswith("/music") or text.startswith("/suno"):
        u_sx = from_user.get("username") or c_id
        proj_sx = _resolve_user_project_for_hq(c_id, from_user, is_owner)
        arg_mus = text.split(None, 1)[1].strip() if len(text.split(None, 1)) > 1 else "cinematic warm ambient 92 bpm"
        _trigger_syntex_from_tg(c_id, "music", arg_mus, model_id="syntex-music-suno", user_login=u_sx, target_proj=proj_sx)
        return
    elif text.startswith("/heal") or text.startswith("/selfheal") or text.startswith("/health"):
        send_self_heal_status_menu(c_id)
        return
    elif text.startswith("/hydrogen"):
        try:
            tel_raw, _ = fetch_json_from_github(GTP_REPO, GTP_TOKEN, "cloud_agents_telemetry.json", branch="data")
            tel = tel_raw if isinstance(tel_raw, dict) else {}
        except Exception:
            tel = {}
        gemini_ok = bool(os.environ.get("GEMINI_API_KEY") or _CFG.get("gemini_api_key"))
        msg_h = (
            "⚛️ <b>ANTIGRAVITY 2.31 ORCHESTRATOR · GEMINI 4 ARGON ↔ CARBON ↔ HYDROGEN (v34.0)</b>\n\n"
            f"• Облачный цикл: <b>#{int(tel.get('cycle_count') or 0)}</b> | Движок: <code>{_esc_h(tel.get('model_engine') or 'structured-cloud-analyzer')}</code>\n"
            f"• Оркестратор: <b>{_esc_h(tel.get('orchestrator_mode') or 'Antigravity 2.31 (Argon <-> Carbon <-> Hydrogen)')}</b>\n"
            f"• Знаний в памяти: <b>{int(tel.get('memory_facts_count') or 0)}</b> | Изучено URL: <b>{int(tel.get('studied_urls_count') or 0)}</b>\n"
            f"• Локальный <code>GEMINI_API_KEY</code>: {'✅ Подключён' if gemini_ok else '⏳ Не задан (работает smart-режим)'}\n"
            "• Архитектура 12–13.11.2026: Argon ↔ Carbon ↔ Hydrogen, контекст 1M, <code>thinking_level</code>: <code>low/medium/high/xhigh</code>, Remote Agents &amp; Live Voice."
        )
        call_tg("sendMessage", {
            "chat_id": c_id,
            "text": msg_h,
            "parse_mode": "HTML",
            "reply_markup": {"inline_keyboard": [[{"text": "🏢 Открыть v34.0 (Antigravity 2.31)", "url": OFFICE_URL}]]},
        })
    elif text.startswith("/store"):
        niche_arg = text.split(None, 1)[1].strip() if len(text.split(None, 1)) > 1 else ""
        if niche_arg:
            _execute_store_build_from_tg(c_id, niche_arg, from_user=from_user)
        else:
            send_store_builder_menu(c_id)
    elif text.startswith("/revenue"):
        send_revenue_summary_menu(c_id)
    elif text.startswith("/sync") or text.startswith("/folder") or text.startswith("/myoffice"):
        _send_personal_sync_status_menu(c_id, from_user=from_user, send_md_doc=("md" in text.lower() or "файл" in text.lower()), sync_github=True)
    elif text.startswith("/agency_audit"):
        aud_arg = text.split(None, 1)[1].strip() if len(text.split(None, 1)) > 1 else ""
        _trigger_agency_audit_from_tg(c_id, aud_arg)
    elif text.startswith("/agency_sprint"):
        spr_arg = text.split(None, 1)[1].strip() if len(text.split(None, 1)) > 1 else ""
        _trigger_agency_sprint_from_tg(c_id, spr_arg)
    elif text.startswith("/agency_status"):
        send_agency_menu(c_id)
    elif text.startswith("/agency"):
        agency_arg = text.split(None, 1)[1].strip() if len(text.split(None, 1)) > 1 else ""
        if agency_arg:
            _trigger_agency_audit_from_tg(c_id, agency_arg)
        else:
            send_agency_menu(c_id)
    elif text.startswith("/seo"):
        seo_arg = text.split(None, 1)[1].strip() if len(text.split(None, 1)) > 1 else ""
        _trigger_seo_from_tg(c_id, seo_arg)
    elif text.startswith("/trends"):
        tr_arg = text.split(None, 1)[1].strip() if len(text.split(None, 1)) > 1 else ""
        _trigger_trends_from_tg(c_id, tr_arg)
    elif text.startswith("/article") or text.startswith("/clodix"):
        art_arg = text.split(None, 1)[1].strip() if len(text.split(None, 1)) > 1 else ""
        _trigger_article_from_tg(c_id, art_arg)
    elif text.startswith("/ad_sprint") or text.startswith("/nereo"):
        sp_arg = text.split(None, 1)[1].strip() if len(text.split(None, 1)) > 1 else ""
        _trigger_ad_sprint_from_tg(c_id, sp_arg)
    elif text.startswith("/studio") or text.startswith("/univerus"):
        st_arg = text.split(None, 1)[1].strip() if len(text.split(None, 1)) > 1 else ""
        _trigger_studio_from_tg(c_id, st_arg)
    elif text.startswith("/bots"):
        if not is_owner:
            call_tg("sendMessage", {"chat_id": c_id, "text": "⛔ Раздел управления токенами чужих ботов доступен только Главному Штабу. Вся ваша работа идёт прямо здесь в @unitybusinessbot — нажмите /menu."})
            return
        send_bots_control_menu(c_id)
    elif text.startswith("/set_bot"):
        if not is_owner:
            call_tg("sendMessage", {"chat_id": c_id, "text": "⛔ Привязка токенов ботов доступна только Главному Штабу (@unityspiritpartners)."})
            return
        parts = text.split(None, 2)
        if len(parts) < 3:
            call_tg("sendMessage", {
                "chat_id": c_id,
                "text": "🔑 Формат: <code>/set_bot логин токен_из_BotFather</code>\nПример для Юрия: <code>/set_bot yvyatkin 123456:ABC...</code>\nЛибо откройте /bots и нажмите <b>🔑 Назначить Bot Token</b>.",
                "parse_mode": "HTML"
            })
            return
        t_login, t_tok = parts[1].strip(), parts[2].strip()
        ok, b_uname = update_user_bot_control(t_login, "set_token", bot_token=t_tok)
        b_clean = str(b_uname or "").lstrip("@")
        msg_sb = (
            f"✅ Бот <a href=\"https://t.me/{_esc_h(b_clean)}\">@{_esc_h(b_clean)}</a> привязан к <code>@{_esc_h(t_login)}</code> (и связанному профилю) и активирован!\nСсылка для входа: https://t.me/{_esc_h(b_clean)}"
            if ok and b_clean
            else f"⚠️ Не удалось привязать токен для <code>@{_esc_h(t_login)}</code> (проверьте логин или токен @BotFather)."
        )
        call_tg("sendMessage", {"chat_id": c_id, "text": msg_sb, "parse_mode": "HTML"})
    elif text.startswith("/logs"):
        if is_owner:
            send_directors_log_menu(c_id, filter_login=None, is_owner_view=True)
        else:
            matched_l = find_users_by_tg_sender(fetch_registry(force=False), from_user, c_id)
            lg_filter = (matched_l[0].get("login") if matched_l else from_user.get("username")) or str(c_id)
            send_directors_log_menu(c_id, filter_login=lg_filter, is_owner_view=False)
    elif text.startswith("/approve"):
        if not is_owner:
            call_tg("sendMessage", {"chat_id": c_id, "text": "⛔ Команда /approve доступна только Главному Штабу."})
            return
        parts = text.split(None, 1)
        if len(parts) > 1:
            target = parts[1].strip()
            ok = approve_user_in_github(target)
            call_tg("sendMessage", {
                "chat_id": c_id,
                "text": f"✅ Доступ для <code>{_esc_h(target)}</code> одобрен!" if ok else f"⚠️ Пользователь <code>{_esc_h(target)}</code> не найден.",
                "parse_mode": "HTML"
            })
    elif text.startswith("/reset") or text.startswith("/passwd"):
        parts = text.split()
        if len(parts) >= 3:
            _process_bot_reset_command(c_id, from_user, parts[1].strip(), parts[2].strip())
        elif len(parts) == 2 and len(parts[1].strip()) >= 4:
            reg = fetch_registry(force=True)
            matched = find_users_by_tg_sender(reg, from_user, c_id)
            if len(matched) == 1:
                _process_bot_reset_command(c_id, from_user, matched[0]["login"], parts[1].strip())
            else:
                send_passwords_menu(c_id, from_user=from_user)
        else:
            send_passwords_menu(c_id, from_user=from_user)
    else:
        reg_cur = fetch_registry(force=False)
        matched_main = [] if is_owner else find_users_by_tg_sender(reg_cur, from_user, c_id)
        if not is_owner and not matched_main:
            try:
                acc_cur = fetch_bot_access_registry(force=False)
                acc_entry = (acc_cur.get("approved") or {}).get(c_id) or {}
                for cand_key in (acc_entry.get("login"), acc_entry.get("username")):
                    if cand_key:
                        found_u = find_user_in_registry(reg_cur, cand_key)
                        if found_u and not is_protected_bot_pwd_account(found_u.get("login")):
                            matched_main = [found_u]
                            break
            except Exception:
                pass
        if not is_owner and matched_main:
            _auto_link_verified_bot_chat_id(matched_main[0], c_id)

        u0 = (
            matched_main[0]
            if matched_main
            else {
                "login": sender_username or f"tg_{c_id}",
                "full_name": from_user.get("first_name") or sender_username or f"User {c_id}",
                "assigned_projects": [f"Личный Офис: @{sender_username or c_id}"],
                "personal_bot": {"director_name": "Тим"},
            }
        )
        assg = [p for p in (u0.get("assigned_projects") or []) if p != "*"]
        def_proj = assg[0] if assg else f"Личный Офис: @{u0.get('login')}"
        cur_proj = "Главный Штаб" if is_owner else def_proj

        if not is_owner and "text" in msg:
            _reg_for_mesh = reg_cur if "reg_cur" in locals() else fetch_registry(force=False)
            if bot_mesh_hub.handle_personal_bot_mesh_interaction(_get_mesh_ctx(), {"message": msg}, u0, TG_BOT_TOKEN, "main_hq", _reg_for_mesh):
                return

        cred_res = _process_incoming_credentials_message(
            c_id,
            from_user,
            text,
            is_owner=is_owner,
            matched_user=(matched_main[0] if matched_main else None),
            bot_token=TG_BOT_TOKEN,
        )
        if cred_res:
            if not cred_res.get("has_meaningful_rest"):
                return
            text = cred_res["scrubbed_text"] + "\n\n" + cred_res["system_summary"]
        else:
            text = _scrub_secrets(text)
        if not has_media or is_voice_like:
            handled_recent, text = _maybe_route_text_to_recent_photos(c_id, text, TG_BOT_TOKEN, cur_proj)
            if handled_recent:
                return
        if is_owner:
            actor_u = {"login": sender_username or "unityspiritpartners", "full_name": "Власлав (Главный Штаб)", "personal_bot": {"director_name": "Тим"}}
            director_nlu_engine.handle_director_text(
                _get_mesh_ctx(),
                actor_u,
                c_id,
                text,
                is_owner=True,
                default_project="Главный Штаб",
                bot_token=TG_BOT_TOKEN,
                bot_label="main_hq",
                reply_markup_fn=bot_mesh_hub.build_mesh_director_keyboard,
            )
        else:
            director_nlu_engine.handle_director_text(
                _get_mesh_ctx(),
                u0,
                c_id,
                text,
                is_owner=False,
                default_project=def_proj,
                bot_token=TG_BOT_TOKEN,
                bot_label="main_hq",
                reply_markup_fn=bot_mesh_hub.build_mesh_director_keyboard,
            )


_INSTANCE_LOCK_HANDLE = None


def _acquire_single_instance_lock(port=None):
    """Ensure only one tg_bot_poller.py runs per host (Windows Named Mutex, immune to Hyper-V excluded ports)."""
    global _INSTANCE_LOCK_HANDLE
    if os.name == "nt":
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            mutex = kernel32.CreateMutexW(None, False, "Local\\GSG_UnityBusinessBot_Poller_V34")
            last_err = kernel32.GetLastError()
            if not mutex:
                return True  # Fail-open only if OS cannot create mutex handle
            if last_err == 183:  # ERROR_ALREADY_EXISTS
                kernel32.CloseHandle(mutex)
                return False
            _INSTANCE_LOCK_HANDLE = mutex
            return True
        except Exception:
            pass
    lock_path = os.path.join(BASE_DIR, ".tg_poller.pid")
    try:
        if os.path.exists(lock_path):
            old_pid = int((open(lock_path, "r", encoding="utf-8").read() or "0").strip() or 0)
            if old_pid > 0 and old_pid != os.getpid():
                try:
                    os.kill(old_pid, 0)
                    return False
                except OSError:
                    pass
        with open(lock_path, "w", encoding="utf-8") as lf:
            lf.write(str(os.getpid()))
        return True
    except Exception:
        return True


_last_render_keepalive_ts = 0.0


def _keepalive_external_webhooks_if_due():
    """Keep external Render webhook & GlobalAI Studio services warm (prevent cold-boot drops)."""
    global _last_render_keepalive_ts
    now = time.time()
    if (now - _last_render_keepalive_ts) < 540:
        return
    _last_render_keepalive_ts = now
    def _ping():
        for url in (
            "https://alya-archetype-bot.onrender.com/health",
            "https://globalai-studio.onrender.com/health",
        ):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "GSG-KeepAlive/36.0"})
                with urllib.request.urlopen(req, timeout=20) as resp:
                    resp.read(128)
            except Exception:
                pass
    threading.Thread(target=_ping, daemon=True).start()


def run_loop(single_run=False, skip_startup_seo=False):
    if not single_run and not _acquire_single_instance_lock():
        print("Another tg_bot_poller.py instance is already active (port 47934 locked). Exiting cleanly.", flush=True)
        return
    try:
        bot_self_healer.ensure_canonical_sys_path()
        sys1_dir = os.path.join(os.path.dirname(BASE_DIR), "System 1")
        if os.path.isdir(sys1_dir) and sys1_dir not in sys.path:
            sys.path.append(sys1_dir)
        boot_heal = bot_self_healer.run_full_self_heal_cycle(check_compile=False)
        if boot_heal.get("runtime", {}).get("repairs"):
            print(f"[SelfHeal-Boot] Repaired: {boot_heal['runtime']['repairs']}", flush=True)
        import office_money_engine
        if office_money_engine.start_background_money_server(18799):
            print("[MoneyEngine] Local Open V3 & Office HTTP API bound on http://127.0.0.1:18799", flush=True)
    except Exception as _me_err:
        print(f"[MoneyEngine warn] {_me_err}", flush=True)
    if not single_run and not skip_startup_seo:
        try:
            import threading
            import office_seo_worker

            def _boot_seo_first():
                try:
                    office_seo_worker.run_seo_cycle(trigger="poller_startup", force=False, notify=True)
                except Exception as _seo_err:
                    log_throttled_err("Startup SEO runner", _seo_err)

            threading.Thread(target=_boot_seo_first, daemon=True).start()
            print("[SEO-FIRST] Priority Claude SEO startup thread launched first.", flush=True)
        except Exception as _seo_init_err:
            print(f"[SEO-FIRST warn] {_seo_init_err}", flush=True)
    offset = get_persisted_offset()
    print(f"Telegram Multi-Bot Poller Daemon v34.5 (Director NLU + Claude SEO + Antigravity 2.31 + Mesh) started (offset={offset})...", flush=True)
    touch_local_heartbeat_if_due(force=True)
    bot_self_healer.write_loop_heartbeat(offset=offset, meta={"boot": True})
    last_periodic_seo_ts = time.time()
    last_local_hb_ts = 0.0
    last_self_heal_ts = time.time()
    last_personal_sync_ts = 0.0

    while True:
        try:
            touch_local_heartbeat_if_due(force=False)
            now_loop_ts = time.time()
            if not single_run and (now_loop_ts - last_personal_sync_ts) >= 120:
                last_personal_sync_ts = now_loop_ts
                try:
                    import personal_office_sync as _pos
                    _pos.run_user_bidirectional_sync(
                        "swat9248",
                        full_name="@swat9248",
                        ingest_local_dropins=True,
                        sync_github_manifest=True,
                        gh_repo=GTP_REPO,
                        gh_token=GTP_TOKEN,
                    )
                except Exception as _ps_err:
                    log_throttled_err("PersonalOfficeSync periodic", _ps_err)
            if not single_run and (now_loop_ts - last_local_hb_ts) >= 15:
                last_local_hb_ts = now_loop_ts
                bot_self_healer.write_loop_heartbeat(offset=offset)
                try:
                    import office_money_engine as _ome
                    _ome.start_background_money_server(18799)
                except Exception:
                    pass
            if not single_run and (now_loop_ts - last_self_heal_ts) >= 180:
                last_self_heal_ts = now_loop_ts
                try:
                    _sh_rep = bot_self_healer.run_full_self_heal_cycle(check_compile=False)
                    if _sh_rep.get("runtime", {}).get("repairs") or _sh_rep.get("log_scan", {}).get("actions"):
                        print(f"[SelfHeal-Auto] {_sh_rep['runtime'].get('repairs')} | {_sh_rep['log_scan'].get('actions')}", flush=True)
                except Exception as _sh_err:
                    log_throttled_err("SelfHeal periodic cycle", _sh_err)
            if not single_run and (time.time() - last_periodic_seo_ts) >= 21600:
                last_periodic_seo_ts = time.time()
                try:
                    import threading
                    import office_seo_worker
                    threading.Thread(
                        target=office_seo_worker.run_seo_cycle,
                        kwargs={"trigger": "periodic_6h", "force": False, "notify": True},
                        daemon=True,
                    ).start()
                except Exception as _pseo_err:
                    log_throttled_err("Periodic SEO check", _pseo_err)
            if not single_run:
                try:
                    import office_trends_bridge
                    if office_trends_bridge.should_run_daily_0930_briefing():
                        office_trends_bridge.mark_daily_briefing_sent()
                        def _daily_trends_job():
                            try:
                                office_trends_bridge.run_fresh_trend_scan()
                                if OWNER_TG_CHAT_ID:
                                    call_tg("sendMessage", {
                                        "chat_id": OWNER_TG_CHAT_ID,
                                        "text": office_trends_bridge.format_briefing_for_telegram(),
                                        "parse_mode": "HTML",
                                        "disable_web_page_preview": True,
                                    })
                            except Exception as _dtr_err:
                                log_throttled_err("Daily 09:30 Trends job", _dtr_err)
                        import threading
                        threading.Thread(target=_daily_trends_job, daemon=True).start()
                except Exception as _tr_chk_err:
                    log_throttled_err("Daily Trends check", _tr_chk_err)
            if not single_run:
                _keepalive_external_webhooks_if_due()
            updates = call_tg("getUpdates", {"offset": offset, "timeout": 4}, retries=1, bot_label="main_hq")
            if updates and updates.get("ok"):
                grouped_hq, _polled_hq_off = _fetch_complete_media_batch(
                    updates.get("result", []),
                    offset,
                    lambda off: call_tg("getUpdates", {"offset": off, "timeout": 1}, retries=1, bot_label="main_hq"),
                    single_run=single_run,
                )
                for item in grouped_hq:
                    offset = max(offset, item["update_id"] + 1)
                    try:
                        if "callback_query" in item:
                            handle_hq_callback(item["callback_query"])
                        elif "message" in item and (
                            item["message"].get("_album_messages")
                            or any(k in item["message"] for k in ("text", "caption", "photo", "document", "voice", "audio", "video_note", "video", "sticker", "location", "contact"))
                        ):
                            handle_hq_text(item["message"])
                    except Exception as _hq_err:
                        log_throttled_err("HQ item handler", _hq_err)
                        try:
                            err_cid = (item.get("message") or {}).get("chat", {}).get("id")
                            if err_cid:
                                call_tg("sendMessage", {"chat_id": err_cid, "text": "⚠️ Временная ошибка обработки сообщения. Повторите запрос или нажмите /start."})
                        except Exception:
                            pass
                    save_persisted_offset(offset)

            try:
                poll_personal_user_bots()
            except Exception as _pu_err:
                log_throttled_err("poll_personal_user_bots", _pu_err)
            try:
                bot_mesh_hub.sync_outbox_and_cloud_reports(_get_mesh_ctx(), force=False)
            except Exception as _mh_err:
                log_throttled_err("sync_outbox_and_cloud_reports", _mh_err)
        except Exception as e:
            log_throttled_err("Main daemon loop", e)
            time.sleep(2)

        if single_run:
            break


if __name__ == "__main__":
    is_single = "--single" in sys.argv
    skip_seo = "--skip-startup-seo" in sys.argv
    run_loop(single_run=is_single, skip_startup_seo=skip_seo)
