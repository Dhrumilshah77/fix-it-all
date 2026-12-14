"""Offline checks for planner routing. Run from backend/: python -m unittest test_planner"""
import os
import unittest
from unittest import mock

import planner


class SplitSteps(unittest.TestCase):
    def test_splits(self):
        cases = {
            "take the trap off, clean it, put it back": 3,
            "take the trap off, clean it, then put it back": 3,
            "pick the chain up, hook it on the back gear, then onto the front ring, turn the pedal": 4,
            "unscrew it then pull it out": 2,
            "1. open 2. clean 3. close": 3,
            "open it; clean it": 2,
            "line one\nline two\nline three": 3,
            "the lid is stuck": 1,
            "it sparked, fix it": 1,
        }
        for text, n in cases.items():
            with self.subTest(text=text):
                self.assertEqual(len(planner._split_steps(text)), n, planner._split_steps(text))

    def test_caps_at_five(self):
        self.assertEqual(len(planner._split_steps("\n".join(f"step {i}" for i in range(9)))), 5)


class MakePlan(unittest.TestCase):
    def test_typed_steps_skip_the_llm(self):
        with mock.patch.object(planner, "plan") as llm:
            p = planner.make_plan("photo.png", "take the trap off, clean it, put it back")
        llm.assert_not_called()
        self.assertEqual(p["mode"], "user_steps")
        self.assertEqual([s["title"] for s in p["steps"]], ["Take the trap off", "Clean it", "Put it back"])
        self.assertEqual(p["mistake"]["step"], 3)

    def test_no_key_gives_quick_mode(self):
        with mock.patch.dict(os.environ, {"XAI_API_KEY": "", "GEMINI_API_KEY": "", "ANTHROPIC_API_KEY": ""}):
            p = planner.make_plan("photo.png", "the lid is stuck")
        self.assertEqual(p["mode"], "quick")
        self.assertEqual(len(p["steps"]), 1)
        self.assertIn("the lid is stuck", p["mistake"]["video_prompt"])

    def test_unsafe_typed_steps_are_refused(self):
        p = planner.make_plan("photo.png", "open the breaker panel, swap the wire, reset it")
        self.assertFalse(p["safe"])
        self.assertNotIn("mistake", p)

    def test_grok_first_then_gemini(self):
        keys = {"XAI_API_KEY": "x", "GEMINI_API_KEY": "g", "ANTHROPIC_API_KEY": "", "LLM_ORDER": ""}
        good = '{"safe": true, "steps": [{"title": "a", "instruction": "a", "video_prompt": "a"}]}'
        with mock.patch.dict(os.environ, keys), \
             mock.patch.dict(planner.PROVIDERS, {"grok": ("XAI_API_KEY", mock.Mock(side_effect=RuntimeError("bad key"))),
                                                 "gemini": ("GEMINI_API_KEY", mock.Mock(return_value=good))}):
            os.environ.pop("LLM_ORDER")
            p = planner.plan("photo.png", "the lid is stuck")
        self.assertEqual(p["planner"], "gemini")

    def test_grok_used_when_it_works(self):
        good = '{"safe": true, "steps": []}'
        gemini = mock.Mock()
        with mock.patch.dict(os.environ, {"XAI_API_KEY": "x", "GEMINI_API_KEY": "g"}), \
             mock.patch.dict(planner.PROVIDERS, {"grok": ("XAI_API_KEY", mock.Mock(return_value=good)),
                                                 "gemini": ("GEMINI_API_KEY", gemini)}):
            self.assertEqual(planner.plan("photo.png", "x")["planner"], "grok")
        gemini.assert_not_called()

    def test_savings_adds_store_links_and_amount_saved(self):
        reply = ('{"diy_ok": true, "pro": "plumber", "pro_cost": [150, 300], "diy_cost": [6, 20],'
                 ' "items": [{"name": "Toilet flapper", "price": 6, "query": "universal toilet flapper"}]}')
        plan = {"safe": True, "object": "toilet", "steps": [{"instruction": "Swap the flapper."}]}
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "g", "LLM_ORDER": "gemini"}), \
             mock.patch.dict(planner.PROVIDERS, {"gemini": ("GEMINI_API_KEY", mock.Mock(return_value=reply))}):
            s = planner.savings("photo.png", plan)
        self.assertEqual(s["saved"], 130)
        urls = [l["url"] for l in s["items"][0]["links"]]
        self.assertIn("https://www.homedepot.com/s/universal+toilet+flapper", urls)
        self.assertEqual(len(urls), len(planner.STORES))

    def test_no_savings_for_a_refused_or_pro_only_job(self):
        self.assertIsNone(planner.savings("photo.png", {"safe": False, "steps": []}))
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "g", "LLM_ORDER": "gemini"}), \
             mock.patch.dict(planner.PROVIDERS, {"gemini": ("GEMINI_API_KEY", mock.Mock(return_value='{"diy_ok": false}'))}):
            self.assertIsNone(planner.savings("photo.png", {"safe": True, "steps": [{"title": "a"}]}))

    def test_camera_rule_follows_the_step(self):
        move = planner.video_prompt({"video_prompt": "Move in to the crank.", "camera": "move_in"})
        still = planner.video_prompt({"video_prompt": "Hands lift the chain."})
        self.assertIn(planner.CAMERA["move_in"], move)
        self.assertIn(planner.CAMERA["still"], still)
        self.assertTrue(still.startswith("Hands lift the chain.") and planner.SCENE_LOCK in still)
        follow = planner.video_prompt({"video_prompt": "He tamps the coffee.", "camera": "follow"})
        self.assertIn(planner.CAMERA["follow"], follow)
        self.assertNotIn(planner.CAMERA["still"], follow)

    def test_mistake_never_starts_from_the_camera_move(self):
        steps = [{"instruction": "Look closer.", "camera": "move_in"}, {"instruction": "Lift the chain."}]
        p = planner.add_mistake({"safe": True, "steps": steps, "mistake": {"step": 1}})
        self.assertEqual(p["mistake"]["step"], 2)

    def test_mistake_step_is_clamped(self):
        p = planner.add_mistake({"safe": True, "steps": [{"instruction": "Do a."}], "mistake": {"step": 9}})
        self.assertEqual(p["mistake"]["step"], 1)


if __name__ == "__main__":
    unittest.main()
