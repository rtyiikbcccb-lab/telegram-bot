import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from telegram import Update
from telegram.error import TelegramError

import bot


class OpenRouterFailureTests(unittest.TestCase):
    @patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-key"})
    @patch("bot.request.urlopen", side_effect=TimeoutError)
    def test_chat_timeout_returns_a_user_facing_message(self, _urlopen):
        answer = bot.ask_openrouter("Samsung va iPhone farqi")

        self.assertIn("yuboring", answer)

    @patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-key"})
    @patch("bot.request.urlopen")
    def test_empty_model_content_is_reported_instead_of_generic_repeat(self, urlopen):
        response = urlopen.return_value.__enter__.return_value
        response.read.return_value = json.dumps(
            {
                "model": "openai/gpt-6-luna",
                "choices": [
                    {
                        "finish_reason": "length",
                        "message": {"content": None},
                    }
                ],
            }
        ).encode()

        answer = bot.ask_openrouter("Telefonlar haqida")

        self.assertIn("Model javob matnini qaytarmadi", answer)

    @patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-key"})
    @patch("bot.httpx.post")
    def test_voice_payment_error_explains_what_to_check(self, post):
        request = httpx.Request(
            "POST", "https://openrouter.ai/api/v1/audio/transcriptions"
        )
        post.return_value = httpx.Response(402, request=request)

        with self.assertRaises(bot.VoiceTranscriptionError) as error:
            bot.transcribe_voice(b"audio")

        self.assertIn("balansi", str(error.exception))
        self.assertIn("matn qilib yuboring", str(error.exception))


class TelegramReplyTests(unittest.IsolatedAsyncioTestCase):
    @patch("bot.asyncio.sleep", new_callable=AsyncMock)
    async def test_reply_retries_connection_errors(self, _sleep):
        connection_error = TelegramError("connection failed")
        connection_error.__cause__ = httpx.ConnectError("connection failed")
        sent_message = object()
        message = SimpleNamespace(
            reply_text=AsyncMock(side_effect=[connection_error, sent_message])
        )

        result = await bot.reply_text_with_retry(message, "Yozmoqda...")

        self.assertIs(result, sent_message)
        self.assertEqual(message.reply_text.await_count, 2)


class ErrorHandlerTests(unittest.IsolatedAsyncioTestCase):
    @patch("bot.reply_text_with_retry", new_callable=AsyncMock)
    async def test_unexpected_error_is_reported_to_the_user(self, reply):
        message = AsyncMock()
        update = Update(update_id=1, message=message)
        context = SimpleNamespace(error=RuntimeError("unexpected"))

        await bot.log_error(update, context)

        reply.assert_awaited_once()
        self.assertIn("qayta urinib", reply.await_args.args[1])


if __name__ == "__main__":
    unittest.main()
