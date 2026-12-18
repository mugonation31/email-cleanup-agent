"""
Shared access control for the Telegram bot.

This is the ONE place that decides whether an incoming update is allowed
to do anything. Every command handler, and any message or button handler
added later, must be wrapped with @authorized_only - do not reimplement
this check elsewhere.
"""

from functools import wraps

from config import settings


def is_authorized(update) -> bool:
    """
    True only if BOTH the sending user's id and the chat's id match the
    configured TELEGRAM_CHAT_ID.

    Checking both (not just one) means a stranger can't trigger anything
    even if they message the bot directly, and the owner's commands are
    not honoured from a group chat the bot might get added to.
    """
    authorized_id = settings.TELEGRAM_CHAT_ID
    if authorized_id is None:
        return False

    user = getattr(update, 'effective_user', None)
    chat = getattr(update, 'effective_chat', None)
    user_id = getattr(user, 'id', None)
    chat_id = getattr(chat, 'id', None)

    return user_id == authorized_id and chat_id == authorized_id


def authorized_only(handler):
    """
    Decorator for any python-telegram-bot handler callback (CommandHandler,
    MessageHandler, CallbackQueryHandler - anything called with an Update).

    Unauthorized updates are dropped silently: no reply, no error message.
    This avoids confirming to a stranger that the bot does anything at all.
    """
    @wraps(handler)
    async def wrapper(*args, **kwargs):
        update = next(
            (a for a in args if hasattr(a, 'effective_user') and hasattr(a, 'effective_chat')),
            None
        )
        if update is None or not is_authorized(update):
            return None
        return await handler(*args, **kwargs)
    return wrapper


def require_valid_chat_id_or_raise():
    """
    Call once at startup, before the bot begins polling. Refuses to start
    if TELEGRAM_CHAT_ID is missing or not a valid integer Telegram id -
    there is no safe owner to restrict access to otherwise.
    """
    if settings.TELEGRAM_CHAT_ID is None:
        raise ValueError(
            "TELEGRAM_CHAT_ID is missing or not a valid integer in .env - "
            "refusing to start. Run utils/get_chat_id.py to find your chat id."
        )
