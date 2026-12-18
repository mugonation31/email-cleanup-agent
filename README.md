# Email Cleanup Agent

A personal tool that scans your Outlook/Hotmail "Other" inbox, uses a set of
rule-based filters plus OpenAI-backed agents to find email that's safe to
delete (old newsletters, promotions, expired social notifications, etc.),
and proposes a batch deletion to you over Telegram. You approve, reject, or
hand-pick what gets deleted; nothing is deleted without your say-so.

This is a single-user tool. It is restricted to one Telegram account (yours)
and one Microsoft mailbox (yours) by configuration, not by any kind of
multi-tenant design.

## How emails get analyzed

Every email is checked by a rule-based filter first
(`utils/rule_based_filter.py`) - plain keyword and age checks that make an
instant delete decision for the obvious cases (mortgage spam, ancient
social-media notifications, long-expired promotions, and so on), with no
AI call at all.

Anything the rule-based filter can't decide goes through a LangGraph
workflow (`core/multi_agent_orchestrator.py`). Four agents run in a fixed
order, each adding its own analysis to a shared state, followed by a
decision step that combines all four into the final call:

```
Document Preservation Agent → Classifier Agent → Spam Detector Agent → Unwanted Agent → Decision step
```

The order is hard-coded as a sequence of graph edges - there's no planning
or routing logic that decides what runs or in what order.

## Results

Used on my own Outlook inbox in October and November 2025. It went from
69,858 emails to 27,610 (about 60% fewer), with every batch approved by
me in Telegram.

Per-run deletion counts weren't logged at the time, so this figure comes
from comparing inbox counts before and after, not from summing individual
batch results. Per-run logging (`deletion_runs.log`) has since been
added - see below.

## What it actually does (and doesn't)

- **Deletion is soft-delete only.** The only delete call in the codebase is
  a standard Microsoft Graph `DELETE /me/messages/{id}`, which moves a
  message to Deleted Items - it does not purge anything. There is no
  permanent-delete or purge code path.
- **Messages already in Deleted Items are skipped**, not deleted again -
  Graph's own behavior is to permanently purge a message that's deleted a
  second time while already in Deleted Items, so this tool checks and
  refuses to touch anything already there.
- **A local JSON backup of each deleted batch is written before every
  deletion**: message ID, subject, sender, received date, and a short
  preview of the body text - not metadata alone. This is a record, for
  your own reference and for debugging, not a restore mechanism - there
  is no code that recreates messages from a backup. Actual recovery is
  via Outlook's Deleted Items folder, for as long as your mailbox
  retains it.
- **Only you can use the bot.** Every command is restricted to the Telegram
  chat ID set in `TELEGRAM_CHAT_ID`; messages from anyone else are silently
  ignored. The bot refuses to start at all if that ID is missing or invalid.
- **Deletion runs are logged as counts only** (`deletion_runs.log`, gitignored):
  timestamp, proposal id, total/success/failed counts. No email content,
  IDs, or subjects are ever written to it.

## Tech stack

- **Language**: Python 3.12+
- **Agent orchestration**: [LangGraph](https://github.com/langchain-ai/langgraph)
  runs the four-agent analysis workflow as a fixed-order state graph;
  [LangChain core](https://github.com/langchain-ai/langchain) supplies the
  message types used to build each agent's prompts.
- **AI model**: OpenAI `gpt-4o-mini`, called through LangChain's
  `ChatOpenAI` client, for the emails the rule-based filter and each
  agent's own keyword checks can't resolve on their own.
- **Email API and sign-in**: Microsoft Graph API (`Mail.ReadWrite`,
  `User.Read`) for reading and soft-deleting mail, authenticated via MSAL's
  device-code flow against Azure AD.
- **Bot interface**: [python-telegram-bot](https://github.com/python-telegram-bot/python-telegram-bot)
  for the Telegram commands and proposal/approval messages.
- **Testing**: Python's built-in `unittest` (with `unittest.mock` for
  faking Telegram/Graph calls).

## Privacy

What reaches OpenAI, and only for emails that make it past the rule-based
filter and an agent's own keyword checks (most don't - see "How emails get
analyzed" above):

- **Subject line** - sent in full, not truncated.
- **Sender name and email address.**
- **Whether the email has attachments** (`hasAttachments`) - sent to the
  Classifier and Document Preservation agents only.
- **A preview of the body text** - truncated to **300 characters** for the
  Classifier, Spam Detector, and Unwanted agents, and to **200 characters**
  for the Document Preservation agent.

The preview itself is Microsoft Graph's own `bodyPreview` field - the tool
never fetches the full email body from Outlook, from any agent, so nothing
beyond that preview (and no attachments) can reach OpenAI either way.

## Setup

1. **Python**: 3.12+ recommended.
   ```
   python -m venv venv
   source venv/bin/activate   # Windows: venv\Scripts\activate
   pip install -r requirements.txt
   ```

2. **Azure AD app registration** (for Microsoft Graph access):
   - Go to https://portal.azure.com -> App registrations -> New registration.
   - Supported account type: personal Microsoft accounts (Hotmail/Outlook.com),
     or "both" if you also want a work/school account.
   - Add a client secret under Certificates & secrets.
   - Add delegated API permissions: `Mail.ReadWrite`, `User.Read`.
   - Note the Application (client) ID, client secret, and Directory (tenant) ID.

3. **OpenAI API key**: https://platform.openai.com/api-keys

4. **Telegram bot**: message [@BotFather](https://t.me/BotFather) on Telegram,
   `/newbot`, and copy the token it gives you.

5. **Copy `.env.example` to `.env`** and fill in the values above, leaving
   `TELEGRAM_CHAT_ID` blank for now.

6. **Find your Telegram chat ID**: message your new bot anything once, then run:
   ```
   python utils/get_chat_id.py
   ```
   Put the number it prints into `TELEGRAM_CHAT_ID` in `.env`. This is the
   only identity the bot will ever respond to.

## Running it

```
python -m telegram_bot.bot_runner
```

On startup it authenticates to Outlook (first run opens a device-code login
flow), initializes the agents, and starts listening for Telegram commands.

In Telegram:
- `/analyze` - fetch and analyze your "Other" inbox, propose a deletion batch
- `/yes` - approve the full proposal
- `/delete_only 5,10,15` / `/delete_only 1-5,10` - delete only those items
- `/except 1,3,5` - delete everything except those items
- `/details` - see the full list behind the current proposal
- `/no` - reject the current proposal

`main.py` is a separate, standalone CLI script for manually testing the
agents against your real inbox from the command line. It only reads and
analyzes - it never deletes anything. Run with no arguments to test the
document preservation agent, or `python main.py classify` / `all` /
`unwanted` / `multi` to test the classifier, all three agents combined,
the unwanted-email agent, or the full multi-agent orchestrator.

## Tests

```
python -m unittest discover -s tests -v
```

18 tests across three files:
- `tests/test_telegram_auth.py` - the Telegram access-control rules
  (`telegram_bot/auth.py`): a stranger's Telegram ID cannot trigger any
  command, including on the real bot's handlers, and the configured
  owner's ID can.
- `tests/test_send_error.py` - a failed deletion notifies the owner with
  a safe, generic message (never raw exception text, email content, or
  tokens), and the bot keeps running afterward instead of crashing.
- `tests/test_email_analyzer.py` - "nothing fetched" and "nothing safe to
  delete" are reported as plain informational messages, not as failures.

## Project layout

```
agents/           Classification/spam/preservation agents (OpenAI-backed)
core/              Orchestrator, Outlook connector, deletion + backup managers
telegram_bot/      Bot runner, command handlers, shared auth.py
utils/             One-off helpers (get_chat_id, rate-limit monitor, rule filter)
tests/             Automated tests
```

## Known limitations

- Single mailbox, single Telegram user - not designed for multi-user use.
- No automated restore of deleted mail; recovery relies on Outlook's own
  Deleted Items retention window.
- Agent classification quality depends on the OpenAI model used and is not
  guaranteed to be perfect - review proposals before approving them,
  especially the first few times.

## License

MIT - see [LICENSE](LICENSE).
