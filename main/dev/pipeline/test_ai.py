"""Проверки переключения моделей без обращения к внешнему API."""
from unittest import TestCase
from unittest.mock import patch

import httpx

from pipeline import ai


@patch.multiple(ai, LLM_API_KEY="test", LLM_MODEL="primary", LLM_FALLBACK_MODEL="backup")
class ModelTest(TestCase):
    def test_temporary_failure_uses_backup(self):
        success = httpx.Response(200, json={
            "choices": [{"message": {"content": '{"outages":[]}'}}],
        })
        for failure in [httpx.Response(429), httpx.Response(503), httpx.ReadTimeout("test")]:
            with self.subTest(failure=failure), patch.object(ai, "_post", side_effect=[failure, success]) as post:
                self.assertEqual(ai.parse_announcement("Тест").outages, [])
                self.assertEqual([call.args[0]["model"] for call in post.call_args_list], ["primary", "backup"])

    def test_invalid_key_does_not_retry(self):
        with patch.object(ai, "_post", return_value=httpx.Response(401)) as post:
            with self.assertRaisesRegex(ai.AIError, "401"):
                ai.parse_announcement("Тест")
            post.assert_called_once()

    def test_bad_interval_is_rejected(self):
        invalid = '{"outages":[{"utility":"gas","starts_at":"2026-12-17","ends_at":"2026-12-15"}]}'
        response = httpx.Response(200, json={"choices": [{"message": {"content": invalid}}]})
        with patch.object(ai, "_post", return_value=response):
            with self.assertRaisesRegex(ai.AIError, "раньше даты начала"):
                ai.parse_announcement("Тест")
