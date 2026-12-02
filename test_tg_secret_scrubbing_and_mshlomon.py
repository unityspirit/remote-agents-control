# -*- coding: utf-8 -*-
"""Regression suite for tg_bot_poller.py and director_nlu_engine.py fixes (@mshlomon / secret scrubbing)."""
from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

PANEL_DIR = Path(__file__).resolve().parent
if str(PANEL_DIR) not in sys.path:
    sys.path.insert(0, str(PANEL_DIR))

import director_nlu_engine as dne
import tg_bot_poller as tgp


class TestSecretScrubbingAndMShlomonRouting(unittest.TestCase):
    def test_scrub_secrets_strips_github_render_tg_and_google_tokens(self):
        sample = (
            "вот ключи: "
            "ghp_" + "AbCdEf1234567890GhIjKlMnOpQrStUvWxYz "
            "github_pat_" + "11ABCDEFG_0123456789abcdef0123456789ABCDEF0123456789 "
            "rnd_" + "Xyz1234567890AbCdEfGhIjKlMnOp "
            "AIza" + "SyD1234567890abcdefGHIJKLMNOpqrsTUV "
            "9028539611:AA" + "FakeBotTokenPartForUnitTest1234567890"
        )
        scrubbed_tgp = tgp._scrub_secrets(sample)
        scrubbed_dne = dne.scrub_secrets(sample)
        for out in (scrubbed_tgp, scrubbed_dne):
            self.assertNotIn("ghp_", out)
            self.assertNotIn("github_pat_", out)
            self.assertNotIn("rnd_", out)
            self.assertNotIn("AIza", out)
            self.assertNotIn(":AA", out)
            self.assertIn("[СКРЫТЫЙ_GITHUB_TOKEN]", out)
            self.assertIn("[СКРЫТЫЙ_RENDER_KEY]", out)
            self.assertIn("[СКРЫТЫЙ_GOOGLE_API_KEY]", out)
            self.assertIn("[СКРЫТЫЙ_TG_BOT_TOKEN]", out)

    def test_create_github_issue_task_and_comment_scrub_payload_before_http_post(self):
        captured = {}

        class _FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return b'{"number": 999}'

        def _fake_urlopen(req, timeout=15):
            captured["raw"] = req.data.decode("utf-8")
            captured["json"] = json.loads(captured["raw"])
            return _FakeResp()

        secret_body = "токен ghp_" + "SecretValue1234567890AbCdEfGhIjKl и rnd_" + "SecretRender1234567890AbCd"
        with mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen):
            num = tgp.create_github_issue_task("Личный Офис: @mshlomon", "Заголовок ghp_" + "TitleSecret1234567890AbCd", secret_body)
        self.assertEqual(num, 999)
        self.assertNotIn("ghp_", captured["raw"])
        self.assertNotIn("rnd_", captured["raw"])
        self.assertIn("[СКРЫТЫЙ_GITHUB_TOKEN]", captured["json"]["title"])
        self.assertIn("[СКРЫТЫЙ_GITHUB_TOKEN]", captured["json"]["body"])
        self.assertIn("[СКРЫТЫЙ_RENDER_KEY]", captured["json"]["body"])

        with mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen):
            dne._gh_post_issue_comment("owner/repo", "tok", 126, secret_body)
        self.assertNotIn("ghp_", captured["raw"])
        self.assertNotIn("rnd_", captured["raw"])
        self.assertIn("[СКРЫТЫЙ_GITHUB_TOKEN]", captured["json"]["body"])

    def test_rezultat_does_not_misroute_to_tatiana(self):
        ctx = {"is_owner_login": lambda l: l == "unityspiritpartners"}
        user_msh = {"login": "mshlomon", "assigned_projects": ["*", "Личный Офис: @mshlomon", "Alberta"], "all_projects": True}

        # Previously 'тат' substring inside 'результат' triggered 'Татьяна tentorium.ru'
        proj1, explicit1 = dne.resolve_project_mention("покажи результат по боту", "Личный Офис: @mshlomon", ctx, user_msh)
        self.assertFalse(explicit1)
        self.assertEqual(proj1, "Личный Офис: @mshlomon")

        proj2, explicit2 = dne.resolve_project_mention("результат на bmwecker alya-archetype-bot", "Главный Штаб", ctx, user_msh)
        self.assertTrue(explicit2)
        self.assertEqual(proj2, "Личный Офис: @mshlomon")

        proj3, explicit3 = dne.resolve_project_mention("альберта 36 курсов alberta-hub", "Главный Штаб", ctx, user_msh)
        self.assertTrue(explicit3)
        self.assertEqual(proj3, "Alberta")

        # Tatiana still matches real Tatiana queries
        user_tat = {"login": "tatianaknyazeva777", "assigned_projects": ["Татьяна tentorium.ru"]}
        proj4, explicit4 = dne.resolve_project_mention("каталог tentorium для татьяны", "Татьяна tentorium.ru", ctx, user_tat)
        self.assertTrue(explicit4)
        self.assertEqual(proj4, "Татьяна tentorium.ru")

    def test_mshlomon_persona_and_greeting_never_address_as_vlaslav(self):
        persona = dne._get_user_director_persona("mshlomon", "Личный Офис: @mshlomon")
        self.assertIn("Shlomo", persona)
        self.assertIn("bmwecker", persona)
        greeting = dne.get_personal_start_greeting({"login": "mshlomon", "full_name": "BMWecker"}, "Личный Офис: @mshlomon")
        self.assertIn("Shlomo (@MShlomoN)", greeting)
        self.assertNotIn("Власлав", greeting)

    def test_extract_candidate_tokens_detects_all_types(self):
        txt = (
            "ghp_" + "AbCdEf1234567890GhIjKlMnOpQrStUvWxYz "
            "rnd_" + "Xyz1234567890AbCdEfGhIjKlMnOp "
            "9028539611:AA" + "FakeBotTokenPartForUnitTest1234567890"
        )
        cands = tgp._extract_candidate_tokens(txt)
        self.assertEqual(len(cands["github"]), 1)
        self.assertEqual(len(cands["render"]), 1)
        self.assertEqual(len(cands["telegram"]), 1)

    def test_office_core_tolerates_string_evidence_cards(self):
        vo_dir = str(PANEL_DIR.parent / "Virtual_Office")
        if vo_dir not in sys.path:
            sys.path.insert(0, vo_dir)
        import office_core

        fake_board = {
            "version": 1,
            "cards": {
                "80": {"id": 80, "title": "Legacy", "status": "done", "project": "Traffic", "evidence": "str_note"},
                "81": "broken_str_entry",
            },
        }
        with mock.patch.object(office_core, "_board", return_value=fake_board):
            tele = office_core.build_agents_telemetry()
            self.assertIn("system_agents", tele)
            self.assertIn("researcher", tele["system_agents"])

    def test_tg_vision_uses_active_gemini_models(self):
        import inspect

        src = inspect.getsource(tgp._analyze_tg_image_with_vision) + "\n" + inspect.getsource(tgp._call_gemini_multimodal)
        self.assertNotIn("gemini-2.5-flash", src)
        self.assertNotIn("gemini-2.0-flash", src)
        self.assertIn("gemini-flash-lite-latest", src)

    def test_watchdog_checks_poller_mutex_before_trusting_port_18799(self):
        wd_src = (PANEL_DIR / "ensure_bot_daemon_running.pyw").read_text(encoding="utf-8")
        self.assertIn("GSG_UnityBusinessBot_Poller_V34", wd_src)
        self.assertIn("_poller_mutex_alive()", wd_src)

    def test_autonomous_tools_detect_hijacked_bot_and_extract_repos(self):
        import autonomous_director_tools as adt

        bad, warn = adt.detect_hijacked_tg_bot({"first_name": "ЛУЧШИЕ АБУЗЫ ИИ: https://t.me/demoncoders", "username": "AlbertaAlfaVer1Bot"})
        self.assertTrue(bad)
        self.assertIn("ВЗЛОМ", warn)

        clean, _ = adt.detect_hijacked_tg_bot({"first_name": "Alberta", "username": "Alberta1bot"})
        self.assertFalse(clean)

        repos = adt.extract_github_repos(
            "Изучи https://github.com/bmwecker/alya-platform и 0x4m4/hexstrike-ai и https://github.com/swan4er/prospect-research-kp"
        )
        repo_names = [f"{o}/{r}" for o, r in repos]
        self.assertIn("bmwecker/alya-platform", repo_names)
        self.assertIn("swan4er/prospect-research-kp", repo_names)
        self.assertIn("0x4m4/hexstrike-ai", repo_names)

    def test_classify_intent_routes_skill_install_and_github_to_background_tools(self):
        ctx = {"is_owner_login": lambda l: l == "unityspiritpartners"}
        user_msh = {"login": "mshlomon", "assigned_projects": ["*", "Личный Офис: @mshlomon", "Alberta"], "all_projects": True}
        chat_ctx = {"active_project": "Alberta", "turns": [], "last_urls": []}

        nlu = dne.classify_director_intent(
            "ещё эти скиллы себе добавь https://github.com/swan4er/prospect-research-kp",
            chat_ctx, ctx, user_msh, is_owner=False, gh_token=""
        )
        self.assertTrue(nlu["needs_background"])
        self.assertEqual(nlu["intent"], "task_create")


if __name__ == "__main__":
    unittest.main(verbosity=2)
