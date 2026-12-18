"""
Proves a stranger cannot trigger any Telegram command, and the configured
owner can - for both the shared decorator in isolation, and the real
bot's handlers.

Run with:
    venv/bin/python3 -m unittest -v tests.test_telegram_auth
"""

import asyncio
import unittest
from datetime import datetime
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock, patch

from telegram import Update

from config import settings
from telegram_bot.auth import (
    authorized_only,
    is_authorized,
    require_valid_chat_id_or_raise,
)

OWNER_ID = 111222333
STRANGER_ID = 999888777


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


class IsAuthorizedTests(unittest.TestCase):

    @patch.object(settings, 'TELEGRAM_CHAT_ID', OWNER_ID)
    def test_owner_is_authorized(self):
        self.assertTrue(is_authorized(FakeUpdate(user_id=OWNER_ID, chat_id=OWNER_ID)))

    @patch.object(settings, 'TELEGRAM_CHAT_ID', OWNER_ID)
    def test_stranger_is_rejected(self):
        self.assertFalse(is_authorized(FakeUpdate(user_id=STRANGER_ID, chat_id=STRANGER_ID)))

    @patch.object(settings, 'TELEGRAM_CHAT_ID', OWNER_ID)
    def test_mismatched_user_and_chat_is_rejected(self):
        # e.g. bot added to a group: one id is the owner's, the other isn't
        self.assertFalse(is_authorized(FakeUpdate(user_id=OWNER_ID, chat_id=STRANGER_ID)))
        self.assertFalse(is_authorized(FakeUpdate(user_id=STRANGER_ID, chat_id=OWNER_ID)))

    @patch.object(settings, 'TELEGRAM_CHAT_ID', OWNER_ID)
    def test_missing_user_or_chat_is_rejected(self):
        self.assertFalse(is_authorized(FakeUpdate(user_id=None, chat_id=OWNER_ID)))
        self.assertFalse(is_authorized(FakeUpdate(user_id=OWNER_ID, chat_id=None)))

    @patch.object(settings, 'TELEGRAM_CHAT_ID', None)
    def test_everyone_rejected_when_misconfigured(self):
        self.assertFalse(is_authorized(FakeUpdate(user_id=OWNER_ID, chat_id=OWNER_ID)))


class AuthorizedOnlyDecoratorTests(unittest.TestCase):
    # Defaults live here (not __init__) because unittest.TestCase subclasses
    # are conventionally initialized in setUp(), not __init__.
    calls: list[tuple[Any, Any]] = []
    handler: Any = None

    def setUp(self):
        self.calls = []

        async def inner_handler(update, context):
            self.calls.append((update, context))
            return "handled"

        self.handler = authorized_only(inner_handler)

    @patch.object(settings, 'TELEGRAM_CHAT_ID', OWNER_ID)
    def test_stranger_command_does_not_run(self):
        update = FakeUpdate(user_id=STRANGER_ID, chat_id=STRANGER_ID)
        result = run(self.handler(update, context=MagicMock()))
        self.assertEqual(self.calls, [])
        self.assertIsNone(result)

    @patch.object(settings, 'TELEGRAM_CHAT_ID', OWNER_ID)
    def test_owner_command_runs(self):
        update = FakeUpdate(user_id=OWNER_ID, chat_id=OWNER_ID)
        result = run(self.handler(update, context=MagicMock()))
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(result, "handled")

    @patch.object(settings, 'TELEGRAM_CHAT_ID', OWNER_ID)
    def test_decorator_works_on_bound_methods(self):
        # Mirrors real usage in EmailCleanupBot, where self is arg 0.
        class Dummy:
            def __init__(self):
                self.ran = False

            @authorized_only
            async def handle(self, update, context):
                self.ran = True

        stranger = Dummy()
        run(stranger.handle(FakeUpdate(STRANGER_ID, STRANGER_ID), context=MagicMock()))
        self.assertFalse(stranger.ran)

        owner = Dummy()
        run(owner.handle(FakeUpdate(OWNER_ID, OWNER_ID), context=MagicMock()))
        self.assertTrue(owner.ran)


class RequireValidChatIdTests(unittest.TestCase):

    @patch.object(settings, 'TELEGRAM_CHAT_ID', OWNER_ID)
    def test_passes_with_valid_id(self):
        require_valid_chat_id_or_raise()  # must not raise

    @patch.object(settings, 'TELEGRAM_CHAT_ID', None)
    def test_raises_when_missing_or_invalid(self):
        with self.assertRaises(ValueError):
            require_valid_chat_id_or_raise()


class RealBotHandlerAuthorizationTests(unittest.TestCase):
    """
    Confirms the fix is wired into the actual bot, not just the decorator
    in isolation: a stranger calling the real EmailCleanupBot handlers
    never reaches deletion, and the owner's call does.
    """

    def _build_bot(self):
        """
        Returns (bot, deletion_manager_mock, send_message_mock). The mocks
        are handed back directly, rather than read back through bot.X,
        so assertions check the actual Mock object instead of going
        through EmailCleanupBot's real (non-Mock) declared attribute types.
        """
        from telegram import Bot

        from core.deletion_manager import DeletionManager
        from telegram_bot.email_cleanup_bot import EmailCleanupBot

        with patch.object(settings, 'TELEGRAM_BOT_TOKEN', '123:dummy-token'), \
             patch.object(settings, 'TELEGRAM_CHAT_ID', OWNER_ID):
            bot = EmailCleanupBot()

        bot.current_proposal = {
            'emails': [{'id': 'x', 'subject': 'test'}],
            'categories': {},
            'timestamp': datetime.now(),
        }

        deletion_manager_mock = MagicMock()
        bot.deletion_manager = cast(DeletionManager, deletion_manager_mock)

        send_message_mock = AsyncMock()
        bot_client_mock = MagicMock()
        bot_client_mock.send_message = send_message_mock
        bot.bot = cast(Bot, bot_client_mock)

        return bot, deletion_manager_mock, send_message_mock

    @patch.object(settings, 'TELEGRAM_CHAT_ID', OWNER_ID)
    def test_stranger_cannot_trigger_deletion(self):
        bot, deletion_manager_mock, send_message_mock = self._build_bot()
        update = FakeUpdate(user_id=STRANGER_ID, chat_id=STRANGER_ID)

        run(bot.handle_yes_command(cast(Update, cast(object, update)), context=MagicMock()))

        deletion_manager_mock.delete_emails.assert_not_called()
        update.message.reply_text.assert_not_called()
        send_message_mock.assert_not_called()

    @patch.object(settings, 'TELEGRAM_CHAT_ID', OWNER_ID)
    def test_owner_can_trigger_deletion(self):
        bot, deletion_manager_mock, _send_message_mock = self._build_bot()
        deletion_manager_mock.delete_emails.return_value = {
            'success': 1, 'failed': 0, 'errors': [], 'proposal_id': 'p1', 'total': 1
        }
        update = FakeUpdate(user_id=OWNER_ID, chat_id=OWNER_ID)

        run(bot.handle_yes_command(cast(Update, cast(object, update)), context=MagicMock()))

        deletion_manager_mock.delete_emails.assert_called_once()

    @patch.object(settings, 'TELEGRAM_CHAT_ID', OWNER_ID)
    def test_stranger_cannot_even_see_details(self):
        """Non-destructive commands must be blocked too, not just /yes."""
        bot, _deletion_manager_mock, send_message_mock = self._build_bot()
        update = FakeUpdate(user_id=STRANGER_ID, chat_id=STRANGER_ID)

        run(bot.handle_details_command(cast(Update, cast(object, update)), context=MagicMock()))

        send_message_mock.assert_not_called()


if __name__ == '__main__':
    unittest.main()
