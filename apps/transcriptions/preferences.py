"""Resolve account instructions without changing shared application defaults."""

from . import defaults
from .models import UserTranscriptionPreferences

MAX_SAVED_PROMPT_LENGTH = 20000


def user_prompt_override(user):
    return (
        UserTranscriptionPreferences.objects.filter(user=user)
        .values_list("custom_prompt", flat=True)
        .first()
    ) or ""


def effective_user_prompt(user):
    return user_prompt_override(user) or defaults.API_DEFAULT_PROMPT


def preference_payload(user):
    custom = user_prompt_override(user)
    return {
        "prompt": custom or defaults.API_DEFAULT_PROMPT,
        "default_prompt": defaults.API_DEFAULT_PROMPT,
        "is_custom": bool(custom),
        "max_prompt_length": MAX_SAVED_PROMPT_LENGTH,
    }
