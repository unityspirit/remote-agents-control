# -*- coding: utf-8 -*-
"""
Global Spirit Group ★ Personal Bot <-> Office Bidirectional Sync Engine
=======================================================================
Synchronizes each team member's Telegram bot interactions, media files,
AI deliverables, GitHub Issues, and local PC folder drop-ins strictly into
their own isolated folder inside `Входящие_Офис/Личный Офис @<login>/`
without ever mixing contexts across users.
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import json
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent
DOWNLOADS_DIR = BASE_DIR.parent
INBOX_ROOT = DOWNLOADS_DIR / "Входящие_Офис"
CONFIG_PATH = BASE_DIR / ".tg_daemon_config.json"

SYNC_SUBFOLDERS = (
    "01_Входящие_Запросы",
    "02_Проекты_и_Код",
    "03_Отчеты_и_Анализ",
)

_SYNC_LOCK = threading.Lock()

# Canonical per-user identity aliases — NEVER merge separate people!
_KNOWN_LOGINS_EXACT = {
    "swat9248": "swat9248",
    "mshlomon": "mshlomon",
    "bmwecker": "mshlomon",
    "shlomo": "mshlomon",
    "aliashirani": "aliashirani",
    "alberta_shirani": "aliashirani",
    "alberta": "aliashirani",
    "yvyatkin": "yvyatkin",
    "jv": "yvyatkin",
    "yura": "yvyatkin",
    "tatianaknyazeva777": "tatianaknyazeva777",
    "tatiana": "tatianaknyazeva777",
    "true1team": "true1team",
    "true1": "true1team",
    "maxprofitwork": "maxprofitwork",
    "vlaslove": "Vlaslove",
    "unityspiritpartners": "unityspiritpartners",
    "unityspiritpartner": "unityspiritpartners",
    "unityspiritteam@gmail.com": "unityspiritpartners",
}

_SECRET_SCRUB_PATS = (
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{12,}\b"), "[GITHUB_TOKEN_REDACTED]"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{16,}\b"), "[GITHUB_PAT_REDACTED]"),
    (re.compile(r"\brnd_[A-Za-z0-9_-]{12,}\b"), "[RENDER_KEY_REDACTED]"),
    (re.compile(r"\b\d{8,12}:AA[A-Za-z0-9_-]{20,}\b"), "[TG_TOKEN_REDACTED]"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"), "[GOOGLE_KEY_REDACTED]"),
)


def _scrub(text: Any) -> str:
    s = str(text or "")
    for pat, rep in _SECRET_SCRUB_PATS:
        s = pat.sub(rep, s)
    return s


def _utc_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")


def normalize_sync_login(raw_login: Any) -> str:
    raw = str(raw_login or "").strip()
    if ".." in raw or "/" in raw or "\\" in raw:
        raise ValueError(f"Unsafe path characters in login: {raw_login!r}")
    s = raw.lower().lstrip("@")
    s = re.sub(r"[^a-z0-9_.@-]+", "", s)
    if not s:
        return ""
    return _KNOWN_LOGINS_EXACT.get(s, s)


def get_personal_folder_title(login: Any) -> str:
    canon = normalize_sync_login(login) or "user"
    return f"Личный Офис: @{canon}"


def get_personal_sync_dir(login: Any, inbox_root: Optional[Path] = None) -> Path:
    canon = normalize_sync_login(login) or "user"
    if not re.match(r"^[A-Za-z0-9_][A-Za-z0-9_.@-]{0,47}$", canon):
        raise ValueError(f"Unsafe login for personal sync dir: {canon!r}")
    root = Path(inbox_root) if inbox_root else INBOX_ROOT
    resolved = (root / f"Личный Офис @{canon}").resolve()
    root_resolved = root.resolve()
    if root_resolved not in resolved.parents:
        raise ValueError(f"Path traversal blocked: {resolved}")
    return resolved


def ensure_personal_sync_folder(
    login: Any,
    full_name: str = "",
    role_desc: str = "Full-Access Партнёр (Бот + Офис)",
    inbox_root: Optional[Path] = None,
) -> Path:
    canon = normalize_sync_login(login)
    base = get_personal_sync_dir(canon, inbox_root=inbox_root)
    base.mkdir(parents=True, exist_ok=True)
    for sub in SYNC_SUBFOLDERS:
        (base / sub).mkdir(parents=True, exist_ok=True)

    readme = base / "README.md"
    if not readme.exists():
        display = full_name.strip() or f"@{canon}"
        proj_title = get_personal_folder_title(canon)
        readme.write_text(
            f"# {proj_title} — Персональный Офис и Папка Синхронизации\n\n"
            f"- **Пользователь:** {display} (`@{canon}`)\n"
            f"- **Роль в экосистеме:** {role_desc}\n"
            f"- **Статус изоляции контекста:** Новая отдельная папка и контур синхронизации (строго без смешивания с другими участниками).\n"
            f"- **Бот с полным доступом:** `@unitybusinessbot` (команды `/start`, `/tasks`, `/sync`, `/store`, `/seo`, `/doc`, `/globalai`, `/agency`, `/flow`, `/video`).\n\n"
            f"## Структура синхронизации (Бот ↔ ПК Офис ↔ Веб-Офис)\n"
            f"- `01_Входящие_Запросы/` — сюда попадают все сообщения, фото, документы, голосовые из `@unitybusinessbot`, а новые `.md`/`.txt` файлы, добавленные на ПК сюда, автоматически превращаются в задачи Офиса для `{proj_title}`.\n"
            f"- `02_Проекты_и_Код/` — созданные документы, магазины, медиа и проектные файлы `@{canon}`.\n"
            f"- `03_Отчеты_и_Анализ/` — готовые ответы AI-Директора, разборы ссылок и отчёты Офиса.\n"
            f"- `TASKS_SYNC.md` и `sync_manifest.json` — живой двусторонний реестр задач и синхронизированных файлов.\n",
            encoding="utf-8",
        )
    return base


def resolve_login_from_context(
    user_login: str = "",
    project_name: str = "",
    body_text: str = "",
) -> str:
    """Resolve explicit canonical user login ONLY when unambiguous."""
    lg = normalize_sync_login(user_login)
    if lg and lg in _KNOWN_LOGINS_EXACT.values() and lg != "unityspiritpartners":
        return lg
    m_actor = re.search(r"<!--\s*ACTOR:\s*([^>|]+)", str(body_text or ""), re.IGNORECASE)
    if m_actor:
        cand = normalize_sync_login(m_actor.group(1))
        if cand:
            return cand
    for chunk in (project_name, body_text):
        m_po = re.search(r"Личный Офис:?\s*@([A-Za-z0-9_.-]+)", str(chunk or ""), re.IGNORECASE)
        if m_po:
            cand = normalize_sync_login(m_po.group(1))
            if cand:
                return cand
    if lg and lg != "unityspiritpartners":
        return lg
    return ""


def mirror_media_to_personal_folder(
    user_login: str,
    project_name: str,
    src_file: str | Path,
    kind_ru: str = "Файл",
    caption: str = "",
    vision_text: str = "",
    subdir: str = "01_Входящие_Запросы",
    inbox_root: Optional[Path] = None,
) -> Optional[Path]:
    """Copy an incoming Telegram media/file into user's isolated subfolder."""
    target_login = resolve_login_from_context(user_login, project_name)
    if not target_login:
        return None
    src = Path(src_file)
    if not src.exists() or not src.is_file():
        return None
    safe_sub = subdir if subdir in SYNC_SUBFOLDERS else "01_Входящие_Запросы"
    with _SYNC_LOCK:
        pdir = ensure_personal_sync_folder(target_login, inbox_root=inbox_root)
        in_dir = pdir / safe_sub
        dest = in_dir / src.name
        if src.resolve() != dest.resolve():
            shutil.copy2(src, dest)
        log_md = in_dir / "INBOX_MEDIA_SYNC.md"
        stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        line = (
            f"- `{stamp}` | **{kind_ru}**: `{dest.name}` ({src.stat().st_size} B)"
            + (f" — {_scrub(caption[:160])}" if caption else "")
            + (f" | AI: {_scrub(vision_text[:200]).replace(chr(10), ' ')}" if vision_text else "")
            + "\n"
        )
        with open(log_md, "a", encoding="utf-8") as mf:
            mf.write(line)
        return dest


def mirror_deliverable_to_personal_folder(
    user_login: str,
    project_name: str,
    issue_num: Optional[int],
    goal_text: str,
    answer_text: str,
    urls: Optional[List[str]] = None,
    subdir: str = "03_Отчеты_и_Анализ",
    inbox_root: Optional[Path] = None,
) -> Optional[Path]:
    """Write every bot Director reply/deliverable into the user's personal folder."""
    target_login = resolve_login_from_context(user_login, project_name)
    if not target_login:
        return None
    safe_sub = subdir if subdir in SYNC_SUBFOLDERS else "03_Отчеты_и_Анализ"
    with _SYNC_LOCK:
        pdir = ensure_personal_sync_folder(target_login, inbox_root=inbox_root)
        target_dir = pdir / safe_sub
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        fname = f"Task_{issue_num or 'chat'}_{stamp}.md"
        out_path = target_dir / fname
        safe_goal = _scrub(goal_text)
        safe_ans = _scrub(answer_text)
        links = [u for u in (urls or []) if u]
        content = (
            f"# Синхронизированный результат Офиса (`@{target_login}`)\n\n"
            f"- **Папка Офиса:** `{project_name or get_personal_folder_title(target_login)}`\n"
            f"- **Задача:** `{f'#{issue_num}' if issue_num else 'Прямой диалог с Директором'}`\n"
            f"- **Обновлено:** `{datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}`\n"
            + (f"- **Ссылки:** {', '.join(links[:5])}\n" if links else "")
            + f"\n## Запрос\n{safe_goal}\n\n## Результат / Решение Офиса\n\n{safe_ans[:8000]}\n"
        )
        out_path.write_text(content, encoding="utf-8")
        return out_path


def _load_runtime_cfg() -> Dict[str, Any]:
    if CONFIG_PATH.exists():
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
        except Exception:
            pass
    return {}


def _gh_request(url: str, token: str, method: str = "GET", payload: Any = None, timeout: int = 18) -> Any:
    headers = {
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": "GSG-PersonalSync/1.0",
    }
    if token:
        headers["Authorization"] = f"token {token}"
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _issue_belongs_to_user(iss: Dict[str, Any], target_login: str) -> bool:
    if not isinstance(iss, dict) or "pull_request" in iss:
        return False
    canon = normalize_sync_login(target_login)
    if not canon:
        return False
    title = str(iss.get("title") or "")
    body = str(iss.get("body") or "")
    if "[AUTH_SYNC]" in title:
        return False
    low = f"{title}\n{body}".lower()
    if re.search(rf"<!--\s*ACTOR:\s*@?{re.escape(canon)}\b", low):
        return True
    if f"личный офис: @{canon}" in low or f"личный офис @{canon}" in low:
        return True
    if re.search(rf"<!--\s*SYNC_USER:\s*@?{re.escape(canon)}\b", low):
        return True
    return False


def _card_belongs_to_user(card: Dict[str, Any], target_login: str) -> bool:
    if not isinstance(card, dict):
        return False
    canon = normalize_sync_login(target_login)
    if not canon:
        return False
    blob = f"{card.get('project', '')} {card.get('owner', '')} {card.get('title', '')}".lower()
    if f"личный офис: @{canon}" in blob or f"личный офис @{canon}" in blob:
        return True
    if normalize_sync_login(card.get("owner") or "") == canon:
        return True
    return False


def _scan_dropin_task_files(
    target_login: str,
    pdir: Path,
    repo: str,
    gh_token: str,
    existing_hashes: set[str],
) -> List[Dict[str, Any]]:
    """Convert any new user-dropped .txt/.md task files inside `01_Входящие_Запросы/` into tracked Office tasks."""
    canon = normalize_sync_login(target_login)
    proj_title = get_personal_folder_title(canon)
    in_dir = pdir / "01_Входящие_Запросы"
    created: List[Dict[str, Any]] = []
    skip_names = {"INBOX_MEDIA_SYNC.md", "README.md", "TASKS_SYNC.md"}

    for fp in sorted(in_dir.glob("*")):
        if not fp.is_file() or fp.name in skip_names or fp.suffix.lower() not in (".md", ".txt"):
            continue
        if fp.name.startswith("sync_done_"):
            continue
        try:
            raw_txt = fp.read_text(encoding="utf-8", errors="replace").strip()
        except Exception:
            continue
        if not raw_txt:
            continue
        digest = hashlib.sha256(f"{fp.name}:{raw_txt}".encode("utf-8")).hexdigest()[:16]
        if digest in existing_hashes:
            continue

        title_line = next((ln.strip().lstrip("#").strip() for ln in raw_txt.splitlines() if ln.strip()), fp.stem)
        safe_title = _scrub(title_line)[:110]
        safe_body = _scrub(raw_txt)[:3500]
        issue_num = None
        issue_url = ""
        if repo and gh_token:
            try:
                res = _gh_request(
                    f"https://api.github.com/repos/{repo}/issues",
                    gh_token,
                    method="POST",
                    payload={
                        "title": f"CMD: [@{canon}] {safe_title} | PROJ: {proj_title}",
                        "body": (
                            f"Авто-синхронизация из папки Офиса `Входящие_Офис/Личный Офис @{canon}/01_Входящие_Запросы/{fp.name}`:\n\n"
                            f"{safe_body}\n\n"
                            f"<!-- ACTOR: {canon} -->\n"
                            f"<!-- SYNC_USER: {canon} -->\n"
                            f"<!-- SYNC_SHA: {digest} -->"
                        ),
                    },
                )
                issue_num = res.get("number")
                issue_url = str(res.get("html_url") or "")
            except Exception:
                pass
        existing_hashes.add(digest)
        created.append({
            "file": fp.name,
            "sha": digest,
            "title": safe_title,
            "issue_number": issue_num,
            "issue_url": issue_url,
            "synced_at": _utc_iso(),
        })
    return created


def _push_user_sync_manifest_to_github(repo: str, gh_token: str, canon: str, manifest: Dict[str, Any]) -> str:
    if not repo or not gh_token:
        return "skipped_no_token"
    rel = f"user_sync/{canon}.json"
    url = f"https://api.github.com/repos/{repo}/contents/{rel}"
    headers = {
        "Authorization": f"token {gh_token}",
        "Accept": "application/vnd.github.v3+json",
        "Content-Type": "application/json",
        "User-Agent": "GSG-PersonalSync/1.0",
    }
    sha = None
    content_bytes = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
    b64 = base64.b64encode(content_bytes).decode("ascii")
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{url}?ref=data", headers=headers), timeout=15) as r:
            meta = json.loads(r.read().decode("utf-8"))
            sha = meta.get("sha")
            remote_raw = meta.get("content", "").replace("\n", "")
            if remote_raw == b64:
                return "unchanged"
    except urllib.error.HTTPError as he:
        if he.code != 404:
            return f"err:{he.code}"
    except Exception as exc:
        return f"err:{exc}"

    body = {
        "message": f"sync(user): update {rel} snapshot",
        "content": b64,
        "branch": "data",
    }
    if sha:
        body["sha"] = sha
    try:
        req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="PUT")
        with urllib.request.urlopen(req, timeout=20) as pr:
            res = json.loads(pr.read().decode("utf-8"))
            return str((res.get("commit") or {}).get("sha") or "")[:7] or "ok"
    except Exception as exc:
        return f"err:{exc}"


def run_user_bidirectional_sync(
    login: str,
    full_name: str = "",
    ingest_local_dropins: bool = True,
    sync_github_manifest: bool = True,
    inbox_root: Optional[Path] = None,
    gh_repo: str = "",
    gh_token: str = "",
    issues_list: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Execute full bidirectional Bot <-> PC Office Folder <-> GitHub Data sync for one user.
    Never mixes tasks/files belonging to other users.
    """
    canon = normalize_sync_login(login)
    if not canon:
        raise ValueError("Empty user login for sync")
    proj_title = get_personal_folder_title(canon)

    cfg = _load_runtime_cfg()
    repo = gh_repo or cfg.get("gtp_repo") or "GlobalTeamPartners/remote-agents-control"
    tok = gh_token or cfg.get("gtp_token") or os.environ.get("GITHUB_TOKEN", "")
    root = Path(inbox_root) if inbox_root else INBOX_ROOT

    with _SYNC_LOCK:
        pdir = ensure_personal_sync_folder(canon, full_name=full_name, inbox_root=root)
        manifest_path = pdir / "sync_manifest.json"
        prev_manifest = {}
        if manifest_path.exists():
            try:
                prev_manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
            except Exception:
                prev_manifest = {}

        processed_hashes = set(prev_manifest.get("ingested_dropin_shas") or [])
        newly_ingested: List[Dict[str, Any]] = []
        if ingest_local_dropins:
            newly_ingested = _scan_dropin_task_files(canon, pdir, repo, tok, processed_hashes)

        # Fetch issues scoped strictly to this user
        user_issues: List[Dict[str, Any]] = []
        raw_issues = issues_list
        if raw_issues is None and repo and tok:
            try:
                fetched = _gh_request(f"https://api.github.com/repos/{repo}/issues?state=all&per_page=80", tok)
                if isinstance(fetched, list):
                    raw_issues = fetched
            except Exception:
                raw_issues = []
        for iss in (raw_issues or []):
            if _issue_belongs_to_user(iss, canon):
                user_issues.append({
                    "number": iss.get("number"),
                    "state": iss.get("state"),
                    "title": _scrub(iss.get("title") or "")[:160],
                    "url": str(iss.get("html_url") or ""),
                    "updated_at": iss.get("updated_at") or "",
                })

        # Scan local board.json for cards owned by/routed to this user
        user_cards: List[Dict[str, Any]] = []
        board_path = root / "_system" / "board.json"
        if board_path.exists():
            try:
                bd = json.loads(board_path.read_text(encoding="utf-8-sig"))
                cards_obj = bd.get("cards")
                cards_iter = cards_obj.values() if isinstance(cards_obj, dict) else (cards_obj if isinstance(cards_obj, list) else [])
                for c in cards_iter:
                    if _card_belongs_to_user(c, canon):
                        user_cards.append({
                            "id": c.get("id") or c.get("card"),
                            "status": c.get("status"),
                            "project": c.get("project"),
                            "title": _scrub(c.get("title") or "")[:140],
                            "updated": c.get("updated") or "",
                        })
            except Exception:
                pass

        # Inventory files in each subfolder
        files_by_sub: Dict[str, List[Dict[str, Any]]] = {}
        total_files = 0
        for sub in SYNC_SUBFOLDERS:
            sdir = pdir / sub
            entries = []
            for f in sorted(sdir.rglob("*")):
                if f.is_file() and f.name != "sync_manifest.json":
                    rel_f = str(f.relative_to(pdir)).replace("\\", "/")
                    entries.append({"name": f.name, "rel_path": rel_f, "size": f.stat().st_size})
                    total_files += 1
            files_by_sub[sub] = entries

        synced_at = _utc_iso()
        manifest = {
            "version": "1.0",
            "login": canon,
            "project_title": proj_title,
            "local_folder": str(pdir),
            "synced_at": synced_at,
            "total_files": total_files,
            "open_issues": sum(1 for x in user_issues if x.get("state") == "open"),
            "closed_issues": sum(1 for x in user_issues if x.get("state") != "open"),
            "board_cards_count": len(user_cards),
            "issues": user_issues[:30],
            "board_cards": user_cards[:30],
            "files": files_by_sub,
            "ingested_dropin_shas": sorted(processed_hashes)[-200:],
            "recent_ingested": (prev_manifest.get("recent_ingested") or [])[-15:] + newly_ingested,
        }
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

        md_lines = [
            f"# 🔄 Синхронизация Офиса и Бота · `{proj_title}`",
            "",
            f"- **Пользователь:** `@{canon}`",
            f"- **Папка на ПК:** `{pdir}`",
            f"- **Последняя синхронизация:** `{synced_at}`",
            f"- **Задач в Офисе (GitHub Issues):** открыто `{manifest['open_issues']}`, закрыто `{manifest['closed_issues']}`",
            f"- **Карточек на доске:** `{len(user_cards)}` | **Файлов в папке:** `{total_files}`",
            "",
            "## Активные и недавние задачи пользователя",
        ]
        if user_issues:
            for it in user_issues[:20]:
                ico = "✅" if it["state"] != "open" else "⏳"
                md_lines.append(f"- {ico} `#{it['number']}` {it['title']} ({it['url']})")
        else:
            md_lines.append("- Пока нет открытых задач — напишите задачу в `@unitybusinessbot` или положите `.md`/`.txt` файл в `01_Входящие_Запросы/`.")
        md_lines.extend(["", "## Файлы в папке синхронизации"])
        for sub in SYNC_SUBFOLDERS:
            items = files_by_sub.get(sub) or []
            md_lines.append(f"### `{sub}/` ({len(items)})")
            for f in items[:15]:
                md_lines.append(f"- `{f['rel_path']}` ({f['size']} B)")
        (pdir / "TASKS_SYNC.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    gh_sync_status = "disabled"
    if sync_github_manifest:
        gh_sync_status = _push_user_sync_manifest_to_github(repo, tok, canon, manifest)
        # Also mirror to second repo if configured
        u_repo = cfg.get("u_repo") or ""
        u_tok = cfg.get("u_token") or ""
        if u_repo and u_tok and u_repo != repo:
            _push_user_sync_manifest_to_github(u_repo, u_tok, canon, manifest)

    return {
        "ok": True,
        "login": canon,
        "project_title": proj_title,
        "local_dir": str(pdir),
        "synced_at": synced_at,
        "total_files": total_files,
        "open_issues": manifest["open_issues"],
        "closed_issues": manifest["closed_issues"],
        "newly_ingested": newly_ingested,
        "github_sync": gh_sync_status,
        "tasks_sync_md": str(pdir / "TASKS_SYNC.md"),
    }


def format_sync_status_telegram(sync_res: Dict[str, Any]) -> str:
    canon = sync_res.get("login") or "user"
    proj = sync_res.get("project_title") or get_personal_folder_title(canon)
    pdir = sync_res.get("local_dir") or ""
    new_cnt = len(sync_res.get("newly_ingested") or [])
    return (
        f"📂 <b>ПАПКА СИНХРОНИЗАЦИИ «{proj}»</b>\n\n"
        f"• <b>Пользователь:</b> <code>@{canon}</code> (отдельный изолированный контур, Full Access)\n"
        f"• <b>Папка в Офисе (ПК):</b> <code>{pdir}</code>\n"
        f"• <b>Подпапки:</b> <code>01_Входящие_Запросы/</code> · <code>02_Проекты_и_Код/</code> · <code>03_Отчеты_и_Анализ/</code>\n"
        f"• <b>Синхронизация задач (Офис ↔ Бот):</b> открытых <b>{sync_res.get('open_issues', 0)}</b>, завершённых <b>{sync_res.get('closed_issues', 0)}</b>\n"
        f"• <b>Файлов в папке:</b> <b>{sync_res.get('total_files', 0)}</b> | <b>Облако CRM:</b> <code>{sync_res.get('github_sync', 'ok')}</code>\n"
        + (f"• 📥 <b>Импортировано новых задач с ПК:</b> {new_cnt}\n" if new_cnt else "")
        + f"\n<i>Любое сообщение, фото, документ, задача (`/tasks`, `/store`, `/doc`, `/seo`) и файл в `01_Входящие_Запросы/` автоматически синхронизируются только с вашей папкой @{canon}.</i>"
    )
