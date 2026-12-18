"""
Proves EmailCleanupBot.send_error() is safe to call on any failure:
- the Telegram message is generic, never raw exception text, email
  content, or tokens
- a failure to even send that notification doesn't crash the bot
- a failed deletion (handle_yes_command hitting an exception) calls
  send_error and returns normally instead of propagating - the bot
  keeps running.

Run with:
    venv/bin/python3 -m unittest -v tests.test_send_error
"""

import asyncio
import unittest
from datetime import datetime
from typing import cast
from unittest.mock import AsyncMock, MagicMock, patch

from telegram import Bot, Update

from config import settings
from core.deletion_manager import DeletionManager

OWNER_ID = 111222333


def run(coro):
    return asyncio.run(coro)


class FakeUser:
    def __init__(self, id):
        self.id = id


class FakeChat:
    def __init__(self, id):
        self.id = id


class FakeUpdate:
    """Duck-types just the Update attributes auth.py reads."""

    def __init__(self, user_id, chat_id):
        self.effective_user = FakeUser(user_id) if user_id is not None else None
        self.effective_chat = FakeChat(chat_id) if chat_id is not None else None
        self.message = MagicMock()


class SendErrorTests(unittest.TestCase):

    def _build_bot(self):
        from telegram_bot.email_cleanup_bot import EmailCleanupBot

        with patch.object(settings, 'TELEGRAM_BOT_TOKEN', '123:dummy-token'), \
             patch.object(settings, 'TELEGRAM_CHAT_ID', OWNER_ID):
            bot = EmailCleanupBot()

        send_message_mock = AsyncMock()
        bot_client_mock = MagicMock()
        bot_client_mock.send_message = send_message_mock
        bot.bot = cast(Bot, bot_client_mock)
        return bot, send_message_mock

    def test_message_sent_is_generic_not_raw_exception_text(self):
        bot, send_message_mock = self._build_bot()
        secret_exc = Exception("token=sk-FAKESECRET subject=\"Bank statement 1234\"")

        run(bot.send_error(secret_exc))

        send_message_mock.assert_called_once()
        sent_text = send_message_mock.call_args.kwargs['text']
        self.assertNotIn('sk-FAKESECRET', sent_text)
        self.assertNotIn('Bank statement', sent_text)
        self.assertNotIn(str(secret_exc), sent_text)

    def test_does_not_raise_if_sending_the_notification_fails(self):
        bot, send_message_mock = self._build_bot()
        send_message_mock.side_effect = RuntimeError("network down")

        run(bot.send_error(Exception("boom")))  # must not raise

    @patch.object(settings, 'TELEGRAM_CHAT_ID', OWNER_ID)
    def test_failed_deletion_calls_send_error_and_bot_keeps_running(self):
        bot, send_message_mock = self._build_bot()
        bot.current_proposal = {
            'emails': [{'id': 'x', 'subject': 'test'}],
            'categories': {},
            'timestamp': datetime.now(),
        }

        deletion_manager_mock = MagicMock()
        deletion_manager_mock.delete_emails.side_effect = RuntimeError(
            "graph api exploded: subject='super secret real email subject'"
        )
        bot.deletion_manager = cast(DeletionManager, deletion_manager_mock)

        update = FakeUpdate(user_id=OWNER_ID, chat_id=OWNER_ID)

        # The handler must complete normally - not propagate the exception -
        # proving the bot survives a failed deletion and keeps running.
        run(bot.handle_yes_command(cast(Update, cast(object, update)), context=MagicMock()))

        deletion_manager_mock.delete_emails.assert_called_once()
        self.assertTrue(send_message_mock.await_count >= 1)

        all_sent_text = " ".join(
            c.kwargs.get('text', '') for c in send_message_mock.await_args_list
        )
        self.assertNotIn('super secret real email subject', all_sent_text)
        self.assertNotIn('graph api exploded', all_sent_text)


if __name__ == '__main__':
    unittest.main()
