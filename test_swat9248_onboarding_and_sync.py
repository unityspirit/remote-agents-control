# -*- coding: utf-8 -*-
"""
Verification suite for new user @swat9248:
  1. Isolated Office & Bot registration without mixing with existing users
  2. Full @unitybusinessbot menu & command access + owner-admin protections
  3. Bidirectional sync engine (personal_office_sync.py) + path traversal guard
  4. Non-confusion across NLU, Aggregator, and Web Office JS/secret hygiene
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

PANEL_DIR = Path(__file__).resolve().parent
if str(PANEL_DIR) not in sys.path:
    sys.path.insert(0, str(PANEL_DIR))

import agents_live_aggregator
import bot_mesh_hub
import director_nlu_engine
import personal_office_sync
import tg_bot_poller as poller


def _reg_with_swat():
    return {
        "users": [
            {"id": "owner-unityspiritpartners", "login": "unityspiritpartners", "role": "owner", "status": "approved", "telegram": "@unityspiritpartners", "assigned_projects": ["*"]},
            {"id": "REQ-029596", "login": "mshlomon", "role": "member", "status": "approved", "telegram": "@MShlomoN", "verified_bot_chat_id": "386965305", "assigned_projects": ["*", "Личный Офис: @mshlomon"], "all_projects": True, "has_full_access": True, "personal_bot": {"director_name": "Аршак", "control_status": "active"}},
            {"id": "REQ-388120", "login": "aliashirani", "role": "member", "status": "approved", "telegram": "@Alberta", "verified_bot_chat_id": "362482968", "assigned_projects": ["Alberta", "Личный Офис: @aliashirani"], "all_projects": False, "has_full_access": False, "personal_bot": {"director_name": "Директор Альберты"}},
            {"id": "USR-SWAT9248-01", "login": "swat9248", "role": "member", "status": "approved", "telegram": "@swat9248", "assigned_projects": ["Личный Офис: @swat9248", "*"], "all_projects": True, "has_full_access": True, "personal_bot": {"director_name": "Тим", "control_status": "active"}},
        ]
    }


class TestSwat9248OnboardingAndSync(unittest.TestCase):
    def test_01_registry_and_alias_strict_isolation(self):
        reg_path = PANEL_DIR / "auth_registry.json"
        reg = json.loads(reg_path.read_text(encoding="utf-8-sig"))
        swat = poller.find_user_in_registry(reg, "swat9248")
        self.assertIsNotNone(swat, "swat9248 missing from auth_registry.json")
        self.assertEqual(swat["login"], "swat9248")
        self.assertEqual(swat["status"], "approved")
        self.assertTrue(swat.get("all_projects"))
        self.assertTrue(swat.get("has_full_access"))
        self.assertEqual(swat["assigned_projects"][0], "Личный Офис: @swat9248")

        # Must never collide with other users
        for other in ("mshlomon", "bmwecker", "aliashirani", "true1team", "yvyatkin", "tatianaknyazeva777"):
            u_other = poller.find_user_in_registry(reg, other)
            self.assertNotEqual(u_other["login"], "swat9248")
        self.assertEqual(poller._expand_login_aliases("swat9248"), {"swat9248"})
        self.assertNotIn("swat9248", poller._expand_login_aliases("mshlomon"))

    def test_02_auto_approve_gate_and_full_bot_menu(self):
        reg = _reg_with_swat()
        empty_acc = {"approved": {}, "pending": {}, "banned": {}}
        from_swat = {"id": 9248001, "username": "swat9248", "first_name": "Swat"}

        with patch.object(poller, "fetch_bot_access_registry", return_value=empty_acc), \
             patch.object(poller, "fetch_registry", return_value=reg), \
             patch.object(poller, "mutate_bot_access_registry", return_value=(True, empty_acc)) as mock_mut, \
             patch.object(poller, "call_tg", return_value={"ok": True}):
            ok = poller.check_bot_entry_gate("9248001", from_swat, "/start")
            self.assertTrue(ok)
            self.assertEqual(mock_mut.call_count, 1)

        sent = []
        with patch.object(poller, "fetch_registry", return_value=reg), \
             patch.object(poller, "call_tg", side_effect=lambda m, p=None, **kw: sent.append((m, p)) or {"ok": True}):
            poller.send_hq_home_menu("9248001", from_user=from_swat)
        self.assertEqual(len(sent), 1)
        payload = sent[0][1]
        self.assertIn("Личный Офис: @swat9248", payload["text"])
        all_cbs = [btn.get("callback_data") for row in payload["reply_markup"]["inline_keyboard"] for btn in row if btn.get("callback_data")]
        for req_cb in (
            "dact:tasks:Личный Офис: @swat9248",
            "cmd:mysync",
            "pdir:exec:Личный Офис: @swat9248",
            "pdir:next:Личный Офис: @swat9248",
            "flow_edit_start",
            "video_create_start",
            "cmd:seo",
            "cmd:store_menu",
            "cmd:revenue",
            "cmd:trends",
            "cmd:agency",
            "agency_act:sprint",
            "cmd:antigravity",
            "cmd:audit",
            "cmd:anthropic_tools",
            "cmd:self_heal",
            "cmd:globalai",
            "cmd:bridges",
            "cmd:dirlog",
            "cmd:passwords",
            "pwd_pick:swat9248",
        ):
            self.assertIn(req_cb, all_cbs, f"Missing capability button {req_cb}")

    def test_03_nlu_persona_greeting_and_aggregator_isolation(self):
        reg = _reg_with_swat()
        swat_u = poller.find_user_in_registry(reg, "swat9248")

        persona = director_nlu_engine._get_user_director_persona("swat9248", "Личный Офис: @swat9248")
        self.assertIn("@swat9248", persona)
        self.assertIn("Личный Офис: @swat9248", persona)
        self.assertIn("НИКОГДА не путай", persona)

        greet = director_nlu_engine.get_personal_start_greeting(swat_u, "Личный Офис: @swat9248")
        self.assertIn("@swat9248", greet)
        self.assertNotIn("Власлав", greet)
        self.assertNotIn("Shlomo", greet)

        owner_key, owner_lbl = agents_live_aggregator.infer_user_owner_for_task(
            "CMD: Подготовь план | PROJ: Личный Офис: @swat9248",
            "<!-- ACTOR: swat9248 -->",
            "Личный Офис: @swat9248",
        )
        self.assertEqual(owner_key, "swat9248")
        self.assertIn("@swat9248", owner_lbl)

    def test_04_bidirectional_sync_folder_and_traversal_guard(self):
        real_dir = personal_office_sync.get_personal_sync_dir("swat9248")
        self.assertTrue(real_dir.exists(), f"Missing sync folder {real_dir}")
        for sub in ("01_Входящие_Запросы", "02_Проекты_и_Код", "03_Отчеты_и_Анализ"):
            self.assertTrue((real_dir / sub).is_dir(), f"Missing subfolder {sub}")
        self.assertTrue((real_dir / "README.md").is_file())
        self.assertTrue((real_dir / "TASKS_SYNC.md").is_file())
        self.assertTrue((real_dir / "sync_manifest.json").is_file())

        with self.assertRaises(ValueError):
            personal_office_sync.get_personal_sync_dir("../outside")

        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            pdir = personal_office_sync.ensure_personal_sync_folder("swat9248", inbox_root=troot)
            sample_media = troot / "spec.png"
            sample_media.write_bytes(b"PNGDATA")
            mirrored = personal_office_sync.mirror_media_to_personal_folder(
                "swat9248", "Личный Офис: @swat9248", sample_media, kind_ru="Фото", inbox_root=troot
            )
            self.assertTrue(mirrored.exists())
            self.assertEqual(mirrored.parent.name, "01_Входящие_Запросы")

            out_doc = personal_office_sync.mirror_deliverable_to_personal_folder(
                "swat9248", "Личный Офис: @swat9248", 555, "Тест-запрос", "Готовый ответ", inbox_root=troot
            )
            self.assertTrue(out_doc.exists())
            self.assertEqual(out_doc.parent.name, "03_Отчеты_и_Анализ")

            # Add local drop-in task file and verify isolation from foreign issues
            (pdir / "01_Входящие_Запросы" / "task_local.md").write_text("# Новая локальная задача Swat\nПроверить воронку.", encoding="utf-8")
            fake_issues = [
                {"number": 701, "state": "open", "title": "CMD: Запрос Swat | PROJ: Личный Офис: @swat9248", "body": "<!-- ACTOR: swat9248 -->", "html_url": "https://example.com/701", "updated_at": "2026-11-29T10:00:00Z"},
                {"number": 702, "state": "open", "title": "CMD: Запрос Альберты | PROJ: Alberta", "body": "<!-- ACTOR: aliashirani -->", "html_url": "https://example.com/702", "updated_at": "2026-11-29T10:00:00Z"},
                {"number": 703, "state": "open", "title": "CMD: Запрос Шломо | PROJ: Личный Офис: @mshlomon", "body": "<!-- ACTOR: mshlomon -->", "html_url": "https://example.com/703", "updated_at": "2026-11-29T10:00:00Z"},
            ]
            with patch.object(personal_office_sync, "_gh_request", return_value={"number": 704, "html_url": "https://example.com/704"}):
                res = personal_office_sync.run_user_bidirectional_sync(
                    "swat9248",
                    ingest_local_dropins=True,
                    sync_github_manifest=False,
                    inbox_root=troot,
                    gh_repo="GlobalTeamPartners/remote-agents-control",
                    gh_token="dummy",
                    issues_list=fake_issues,
                )
            self.assertTrue(res["ok"])
            self.assertEqual(res["open_issues"], 1)
            self.assertEqual(len(res["newly_ingested"]), 1)
            self.assertEqual(res["newly_ingested"][0]["issue_number"], 704)
            md_txt = Path(res["tasks_sync_md"]).read_text(encoding="utf-8")
            self.assertIn("#701", md_txt)
            self.assertNotIn("#702", md_txt)
            self.assertNotIn("#703", md_txt)

    def test_05_web_html_js_syntax_and_secret_hygiene(self):
        secret_pats = (
            re.compile(r"\bghp_[A-Za-z0-9]{16,}\b"),
            re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
            re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
            re.compile(r"\b\d{8,11}:AA[A-Za-z0-9_-]{25,}\b"),
        )
        for rel in (
            "index.html",
            "index_en.html",
            "auth_registry.json",
            "personal_office_sync.py",
            "director_nlu_engine.py",
            "tg_bot_poller.py",
            "bot_mesh_hub.py",
            "agents_live_aggregator.py",
            ".github/scripts/cloud_agent_worker.py",
        ):
            txt = (PANEL_DIR / rel).read_text(encoding="utf-8-sig")
            for pat in secret_pats:
                m = pat.search(txt)
                self.assertIsNone(m, f"Secret pattern matched in public file {rel}")

        for html_name in ("index.html", "index_en.html"):
            txt = (PANEL_DIR / html_name).read_text(encoding="utf-8")
            self.assertIn("Личный Офис: @swat9248", txt)
            self.assertIn("has_full_access: Boolean(userObj.has_full_access", txt)
            scripts = re.findall(r"<script\b([^>]*)>([\s\S]*?)</script>", txt, flags=re.IGNORECASE)
            with tempfile.TemporaryDirectory() as tmp:
                for idx, (attrs, sc) in enumerate(scripts):
                    if not sc.strip():
                        continue
                    if "ld+json" in attrs.lower():
                        json.loads(sc)
                        continue
                    jf = Path(tmp) / f"{html_name}_{idx}.js"
                    jf.write_text(sc, encoding="utf-8")
                    proc = subprocess.run(["node", "--check", str(jf)], capture_output=True, text=True)
                    self.assertEqual(proc.returncode, 0, f"{html_name} script #{idx} JS error: {proc.stderr}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
