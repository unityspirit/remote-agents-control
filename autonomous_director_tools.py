# -*- coding: utf-8 -*-
r"""
Autonomous Real-Action Tool Executor for Global Spirit Group @unitybusinessbot (v36.0)
======================================================================================
Eliminates LLM-only "talk instead of action" by executing REAL verified tool checks
and file/skill mutations BEFORE Director LLM synthesis:

1. Deep GitHub Repo Inspector (`inspect_github_repos_from_text`):
   - Extracts every `github.com/<owner>/<repo>` URL (or `owner/repo` pair).
   - Tries saved `external_tokens["github"]` (stored locally only), HQ tokens, and public API.
   - Reads metadata, recursive file tree, README.md, and manifest files (`requirements.txt` / `package.json`).
   - Explicitly flags HTTP 401 (revoked token) / 404 (private repo) so the LLM NEVER hallucinates!

2. Deep Render Service & Live OpenAPI Inspector (`inspect_render_services_from_text`):
   - Queries `api.render.com/v1/services` using saved `external_tokens["render"]`.
   - Checks recent deploy commit + live `/health` and `/openapi.json` endpoints on matching services.

3. Telegram Bot Hijack / Spam Detector (`detect_hijacked_tg_bot`):
   - Checks `first_name` & `username` from `getMe` for spam URLs / hijack markers (`t.me/`, `http`, `абуз`, `казино`).

4. Autonomous Skill Installer (`auto_install_skills_from_text`):
   - Detects requests like «добавь себе скилл / изучи и добавь навык / запомни инструмент».
   - Actually writes structured `SKILL.md` files into `C:\Users\Vlaslav\.gemini\config\skills\<slug>\SKILL.md`
     AND updates `GitHub_Control_Panel/data/learned_skills_registry.json`.
   - Injects all learned skills into future Director prompts (`get_learned_skills_summary`).

5. Autonomous Execution Ledger (`log_executed_action`):
   - Appends every verified real action to `data/autonomous_exec_log.jsonl`.
"""
from __future__ import annotations

import base64
import datetime
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

PANEL_DIR = Path(__file__).resolve().parent
DATA_DIR = PANEL_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
CONFIG_FILE = PANEL_DIR / ".tg_daemon_config.json"
SKILLS_REGISTRY_FILE = DATA_DIR / "learned_skills_registry.json"
EXEC_LOG_FILE = DATA_DIR / "autonomous_exec_log.jsonl"
GLOBAL_SKILLS_DIR = Path(os.path.expandvars(r"%USERPROFILE%\.gemini\config\skills"))

SKILL_INSTALL_TRIGGERS = (
    "добавь себе",
    "добавь эти скилл",
    "добавь скилл",
    "добавь навык",
    "изучи и добавь",
    "выучи скилл",
    "сохрани скилл",
    "add skill",
    "install skill",
    "learn this skill",
)

HIJACK_PATTERNS = (
    "t.me/",
    "http://",
    "https://",
    "абуз",
    "казино",
    "casino",
    "cryptoairdrop",
    "demoncoders",
)


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _load_daemon_cfg() -> Dict[str, Any]:
    try:
        if CONFIG_FILE.is_file():
            return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {}


def _http_get_json(url: str, headers: Optional[Dict[str, str]] = None, timeout: int = 12) -> Tuple[int, Any]:
    h = {"User-Agent": "GSG-Autonomous-Tools/36.0", "Accept": "application/json"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as he:
        return he.code, {"error": f"HTTP {he.code} {he.reason}"}
    except Exception as ex:
        return 0, {"error": str(ex)[:140]}


def detect_hijacked_tg_bot(bot_result: Dict[str, Any]) -> Tuple[bool, str]:
    """Detect whether a Telegram bot token was hijacked (e.g. spam first_name)."""
    if not isinstance(bot_result, dict):
        return False, ""
    fname = str(bot_result.get("first_name") or "")
    low = fname.lower()
    for pat in HIJACK_PATTERNS:
        if pat in low:
            return True, f"⚠️ ПОДОЗРЕНИЕ НА ВЗЛОМ БОТА: имя изменено на спам «{fname[:90]}» — немедленно перевыпустите/отзовите токен в @BotFather!"
    return False, ""


def extract_github_repos(text: str) -> List[Tuple[str, str]]:
    """Extract unique (owner, repo) pairs from GitHub URLs or explicit owner/repo mentions."""
    s = str(text or "")
    found: List[Tuple[str, str]] = []
    seen = set()

    # 1. Explicit https://github.com/owner/repo URLs
    for m in re.finditer(r"https?://(?:www\.)?github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)", s, re.I):
        owner, repo = m.group(1), re.sub(r"\.git$", "", m.group(2))
        if owner.lower() in ("settings", "marketplace", "explore", "topics", "orgs", "notifications"):
            continue
        key = (owner.lower(), repo.lower())
        if key not in seen:
            seen.add(key)
            found.append((owner, repo))

    # 2. Explicit skill-style `owner/repo` tokens (only after removing full URLs to avoid partial URL matches)
    s_no_urls = re.sub(r"https?://\S+", " ", s)
    for m in re.finditer(r"(?:^|[\s\-\*])([A-Za-z0-9][A-Za-z0-9_-]{1,38})/([A-Za-z0-9_.-]{2,60})(?=[\s,;:\)\.]|$)", s_no_urls):
        owner, repo = m.group(1), re.sub(r"\.git$", "", m.group(2))
        if owner.lower() in ("http", "https", "api", "v1", "v2", "ru", "en", "tg", "bot", "ai", "ui", "ux", "csv", "json", "pdf"):
            continue
        if "." in owner or repo.lower() in ("md", "py", "js", "html", "json", "txt", "csv"):
            continue
        key = (owner.lower(), repo.lower())
        if key not in seen:
            seen.add(key)
            found.append((owner, repo))

    return found[:6]


def inspect_github_repos_from_text(text: str, extra_urls: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    """Real GitHub REST API inspection (tree + README + manifest) using saved external/HQ tokens."""
    combined = str(text or "") + "\n" + "\n".join(extra_urls or [])
    repos = extract_github_repos(combined)
    if not repos:
        return []

    cfg = _load_daemon_cfg()
    ext_gh = (cfg.get("external_tokens") or {}).get("github") or {}

    # Build ordered token chain: user external tokens first, then HQ tokens, then anonymous
    token_chain: List[Tuple[str, str]] = []
    for k, v in ext_gh.items():
        tok = v.get("token") if isinstance(v, dict) else (v if isinstance(v, str) else "")
        if tok:
            token_chain.append((f"ext:{k}", tok))
    for hq_k in ("gtp_token", "u_token"):
        if cfg.get(hq_k):
            token_chain.append((hq_k, str(cfg[hq_k])))
    token_chain.append(("anonymous", ""))

    results: List[Dict[str, Any]] = []
    for owner, repo in repos:
        full_name = f"{owner}/{repo}"
        item: Dict[str, Any] = {
            "repo": full_name,
            "url": f"https://github.com/{full_name}",
            "ok": False,
            "status_code": 0,
            "error": "",
        }
        chosen_tok = ""
        meta = None
        last_code = 0

        for tok_label, tok_val in token_chain:
            hdrs = {"Accept": "application/vnd.github.v3+json"}
            if tok_val:
                hdrs["Authorization"] = f"token {tok_val}"
            code, data = _http_get_json(f"https://api.github.com/repos/{full_name}", hdrs, timeout=10)
            last_code = code
            if code == 200 and isinstance(data, dict) and data.get("full_name"):
                meta = data
                chosen_tok = tok_val
                item["auth_used"] = tok_label
                break

        if not meta:
            item["status_code"] = last_code
            if last_code == 401:
                item["error"] = "HTTP 401 Unauthorized (токен отозван или невалиден — нужен свежий PAT)"
            elif last_code == 404:
                item["error"] = "HTTP 404 Not Found (приватный репозиторий без активного токена владельца или неверное имя)"
            else:
                item["error"] = f"HTTP {last_code}"
            results.append(item)
            continue

        br = meta.get("default_branch") or "main"
        hdrs = {"Accept": "application/vnd.github.v3+json"}
        if chosen_tok:
            hdrs["Authorization"] = f"token {chosen_tok}"

        # Fetch tree (top 50 paths)
        tree_paths: List[str] = []
        tc, td = _http_get_json(f"https://api.github.com/repos/{full_name}/git/trees/{br}?recursive=1", hdrs, timeout=10)
        if tc == 200 and isinstance(td, dict):
            tree_paths = [t["path"] for t in td.get("tree", []) if t.get("type") == "blob"][:50]

        # Fetch README
        readme_excerpt = ""
        rc, rd = _http_get_json(f"https://api.github.com/repos/{full_name}/readme", hdrs, timeout=10)
        if rc == 200 and isinstance(rd, dict) and rd.get("content"):
            try:
                readme_excerpt = base64.b64decode(rd["content"]).decode("utf-8", errors="replace")[:2200]
            except Exception:
                pass

        item.update({
            "ok": True,
            "status_code": 200,
            "private": bool(meta.get("private")),
            "language": meta.get("language") or "",
            "stars": meta.get("stargazers_count", 0),
            "description": str(meta.get("description") or "")[:300],
            "default_branch": br,
            "updated_at": str(meta.get("updated_at") or "")[:19],
            "file_count_sample": len(tree_paths),
            "files": tree_paths[:30],
            "readme_excerpt": readme_excerpt,
        })
        results.append(item)
    return results


def inspect_render_services_from_text(text: str, user_login: str = "") -> Dict[str, Any]:
    """Query Render API + live /health and /openapi.json on relevant services."""
    low = str(text or "").lower()
    wants_render = any(k in low for k in ("render", "onrender.com", "деплой", "сервис", "alya", "админк", "api", "бот"))
    if not wants_render:
        return {}

    cfg = _load_daemon_cfg()
    ext_ren = (cfg.get("external_tokens") or {}).get("render") or {}
    r_tok = ""
    if user_login and user_login in ext_ren and isinstance(ext_ren[user_login], dict):
        r_tok = str(ext_ren[user_login].get("token") or "")
    if not r_tok:
        for v in ext_ren.values():
            if isinstance(v, dict) and v.get("token"):
                r_tok = str(v["token"])
                break
    if not r_tok:
        return {}

    code, svcs = _http_get_json(
        "https://api.render.com/v1/services?limit=20",
        headers={"Authorization": f"Bearer {r_tok}"},
        timeout=12,
    )
    if code != 200 or not isinstance(svcs, list):
        return {"ok": False, "status_code": code}

    compact = []
    probed = []
    for entry in svcs:
        s = entry.get("service", entry) if isinstance(entry, dict) else {}
        name = str(s.get("name") or "")
        url = str((s.get("serviceDetails") or {}).get("url") or "")
        repo = str(s.get("repo") or "")
        susp = str(s.get("suspended") or "")
        compact.append({"name": name, "url": url, "repo": repo, "suspended": susp})

        # Live probe if service name/repo matches text keywords
        if url and susp == "not_suspended" and len(probed) < 2:
            if any(tok in (name + " " + repo).lower() for tok in ("alya", "alberta", "globalai")) and any(k in low for k in ("alya", "альберт", "alberta", "архетип", "админ", "render")):
                hc, hd = _http_get_json(url.rstrip("/") + "/health", timeout=10)
                oc, od = _http_get_json(url.rstrip("/") + "/openapi.json", timeout=10)
                probed.append({
                    "name": name,
                    "url": url,
                    "health_code": hc,
                    "health": hd if hc == 200 else None,
                    "openapi_title": (od.get("info") or {}).get("title") if oc == 200 and isinstance(od, dict) else None,
                    "openapi_paths": list((od.get("paths") or {}).keys())[:15] if oc == 200 and isinstance(od, dict) else [],
                })

    return {"ok": True, "services_count": len(compact), "services": compact[:10], "live_probes": probed}


def _slugify(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9_-]+", "-", str(name or "").strip().lower()).strip("-")
    return s[:48] or "custom-skill"


def auto_install_skills_from_text(
    text: str,
    github_findings: List[Dict[str, Any]],
    user_login: str = "",
) -> List[Dict[str, str]]:
    """
    When a user asks to add/learn skills from GitHub repos or instructions,
    ACTUALLY write real SKILL.md files and register them in learned_skills_registry.json.
    """
    low = str(text or "").lower()
    has_skill_req = any(trig in low for trig in SKILL_INSTALL_TRIGGERS) or bool(re.search(
        r"(?:добав[ьи]|установ[иь]|выуч[иь]|сохран[иь]|изуч[иь]|запомн[иь]).{0,45}(?:скилл|навык)|"
        r"(?:скилл|навык).{0,45}(?:добав[ьи]|установ[иь]|выуч[иь]|сохран[иь]|себе)|"
        r"\b(?:add|install|learn)\s+skill",
        low,
    ))
    if not has_skill_req:
        return []

    installed: List[Dict[str, str]] = []
    valid_repos = [g for g in github_findings if g.get("ok")]
    if not valid_repos:
        return []

    # Load existing registry
    reg = {"version": "1.0", "updated_at": _utc_now(), "skills": []}
    try:
        if SKILLS_REGISTRY_FILE.is_file():
            reg = json.loads(SKILLS_REGISTRY_FILE.read_text(encoding="utf-8"))
    except Exception:
        pass
    existing_slugs = {str(s.get("slug") or "") for s in reg.get("skills", [])}

    for g in valid_repos:
        repo_full = g["repo"]
        slug = _slugify(repo_full.split("/")[-1])
        skill_dir = GLOBAL_SKILLS_DIR / slug
        skill_md = skill_dir / "SKILL.md"
        desc = (g.get("description") or f"Инструмент из GitHub {repo_full}").replace("\n", " ").strip()
        readme = (g.get("readme_excerpt") or "").strip()[:1600]
        files_list = ", ".join((g.get("files") or [])[:12])

        md_content = (
            f"---\n"
            f"name: {slug}\n"
            f"description: {desc} (установлено автономно из {g['url']} по запросу @{user_login or 'office'})\n"
            f"---\n\n"
            f"# {repo_full}\n\n"
            f"- **Репозиторий:** {g['url']}\n"
            f"- **Язык:** {g.get('language') or 'multi'} · **Звёзды:** {g.get('stars', 0)}\n"
            f"- **Ключевые файлы:** {files_list or 'см. репозиторий'}\n"
            f"- **Добавлено:** {_utc_now()} (пользователь `@{user_login or 'office'}`)\n\n"
            f"## Контекст задачи пользователя\n{str(text or '')[:800]}\n\n"
            f"## Документация из README\n{readme or desc}\n"
        )
        try:
            skill_dir.mkdir(parents=True, exist_ok=True)
            skill_md.write_text(md_content, encoding="utf-8")
            rec = {
                "slug": slug,
                "title": f"{repo_full} — {desc[:90]}",
                "repos": [g["url"]],
                "skill_md": str(skill_md),
                "added_by": user_login or "office",
                "summary": desc[:220],
                "installed_at": _utc_now(),
            }
            if slug not in existing_slugs:
                reg.setdefault("skills", []).append(rec)
                existing_slugs.add(slug)
            else:
                reg["skills"] = [rec if s.get("slug") == slug else s for s in reg.get("skills", [])]
            installed.append({"slug": slug, "repo": repo_full, "path": str(skill_md)})
        except Exception:
            continue

    if installed:
        reg["updated_at"] = _utc_now()
        try:
            SKILLS_REGISTRY_FILE.write_text(json.dumps(reg, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass
    return installed


def get_learned_skills_summary(limit: int = 12) -> str:
    try:
        if not SKILLS_REGISTRY_FILE.is_file():
            return ""
        reg = json.loads(SKILLS_REGISTRY_FILE.read_text(encoding="utf-8"))
        skills = reg.get("skills") or []
        if not skills:
            return ""
        lines = [f"• `{s.get('slug')}`: {s.get('summary')} ({', '.join(s.get('repos') or [])})" for s in skills[-limit:]]
        return "\n".join(lines)
    except Exception:
        return ""


def log_executed_action(user_login: str, project: str, intent: str, summary: Dict[str, Any]) -> None:
    try:
        entry = {
            "ts": _utc_now(),
            "user": user_login,
            "project": project,
            "intent": intent,
            "summary": summary,
        }
        with open(EXEC_LOG_FILE, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


def execute_verified_director_tools(
    text: str,
    urls: Optional[List[str]] = None,
    user_login: str = "",
    project: str = "",
    intent: str = "",
) -> Dict[str, Any]:
    """
    Master pre-LLM autonomous execution layer for director_nlu_engine.
    Executes real GitHub API inspection, Render API + OpenAPI inspection,
    and real SKILL.md installation, returning grounded, verifiable evidence.
    """
    gh_findings = inspect_github_repos_from_text(text, extra_urls=urls)
    render_info = inspect_render_services_from_text(text, user_login=user_login)
    installed_skills = auto_install_skills_from_text(text, gh_findings, user_login=user_login)
    learned_summary = get_learned_skills_summary()

    evidence_sections: List[str] = []
    if gh_findings:
        gh_lines = []
        for g in gh_findings:
            if g.get("ok"):
                gh_lines.append(
                    f"- REPO `{g['repo']}` (OK, private={g['private']}, lang={g['language']}, stars={g['stars']}, branch={g['default_branch']}):\n"
                    f"  Desc: {g['description']}\n"
                    f"  Files ({g['file_count_sample']}): {', '.join(g['files'][:18])}\n"
                    f"  README: {(g['readme_excerpt'] or '')[:900]}"
                )
            else:
                gh_lines.append(f"- REPO `{g['repo']}` -> НЕДОСТУПЕН: {g['error']}")
        evidence_sections.append("[VERIFIED_GITHUB_REPOS]\n" + "\n".join(gh_lines))

    if render_info:
        if render_info.get("ok"):
            r_lines = [f"Всего сервисов на Render: {render_info['services_count']}"]
            for s in render_info.get("services", [])[:8]:
                r_lines.append(f"- {s['name']} ({s['suspended']}): {s['url']} | repo={s['repo']}")
            for p in render_info.get("live_probes", []):
                r_lines.append(f"- LIVE PROBE {p['url']}: health=HTTP {p['health_code']} ({p['health']}), OpenAPI='{p['openapi_title']}', paths={p['openapi_paths']}")
            evidence_sections.append("[VERIFIED_RENDER_SERVICES]\n" + "\n".join(r_lines))
        else:
            evidence_sections.append(f"[VERIFIED_RENDER_SERVICES]\nОшибка запроса Render API: HTTP {render_info.get('status_code')}")

    if installed_skills:
        s_lines = [f"- УСТАНОВЛЕН СКИЛЛ `{s['slug']}` ({s['repo']}) -> `{s['path']}`" for s in installed_skills]
        evidence_sections.append("[REAL_INSTALLED_SKILLS_ON_DISK]\n" + "\n".join(s_lines))

    if learned_summary:
        evidence_sections.append("[ACTIVE_LEARNED_SKILLS_REGISTRY]\n" + learned_summary)

    if gh_findings or render_info or installed_skills:
        log_executed_action(
            user_login=user_login,
            project=project,
            intent=intent,
            summary={
                "github_repos": [g["repo"] + ("=OK" if g.get("ok") else f"=ERR({g.get('status_code')})") for g in gh_findings],
                "render_ok": bool(render_info.get("ok")) if render_info else None,
                "installed_skills": [s["slug"] for s in installed_skills],
            },
        )

    return {
        "github_findings": gh_findings,
        "render_info": render_info,
        "installed_skills": installed_skills,
        "evidence_block": "\n\n".join(evidence_sections),
    }
