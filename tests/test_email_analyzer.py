"""
Proves EmailAnalyzer.analyze_and_propose() reports "nothing to delete" and
"nothing fetched" as plain informational messages, not as failures - these
are expected outcomes, not errors, so they must never go through
send_error() (which frames everything as "<context> failed").

Run with:
    venv/bin/python3 -m unittest -v tests.test_email_analyzer
"""

import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock

from telegram_bot.email_analyzer import EmailAnalyzer


def run(coro):
    return asyncio.run(coro)


class AnalyzeAndProposeNoDeletionsTests(unittest.TestCase):

    def _build_analyzer(self, fetched_emails=None, delete_emails=None):
        analyzer = EmailAnalyzer.__new__(EmailAnalyzer)

        analyzer.outlook = MagicMock()
        analyzer.outlook.get_emails.return_value = (
            fetched_emails if fetched_emails is not None else [{'subject': 'x'}]
        )

        analyzer.orchestrator = MagicMock()
        analyzer.orchestrator.batch_analyze.return_value = {
            'delete': delete_emails or [],
            'preserve': [],
            'review': [],
        }

        analyzer.telegram_bot = MagicMock()
        analyzer.telegram_bot.send_info = AsyncMock()
        analyzer.telegram_bot.send_error = AsyncMock()
        analyzer.telegram_bot.send_proposal = AsyncMock(return_value=True)

        return analyzer

    def test_no_emails_fetched_sends_info_not_error(self):
        analyzer = self._build_analyzer(fetched_emails=[])

        run(analyzer.analyze_and_propose())

        analyzer.telegram_bot.send_info.assert_called_once()
        analyzer.telegram_bot.send_error.assert_not_called()

    def test_nothing_safe_to_delete_sends_info_not_error(self):
        analyzer = self._build_analyzer(delete_emails=[])

        run(analyzer.analyze_and_propose())

        analyzer.telegram_bot.send_info.assert_called_once()
        analyzer.telegram_bot.send_error.assert_not_called()

        sent_text = analyzer.telegram_bot.send_info.call_args.args[0]
        self.assertNotIn('failed', sent_text.lower())
        self.assertIn('safe to delete', sent_text.lower())


if __name__ == '__main__':
    unittest.main()
