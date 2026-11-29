import re


def has_word(word: str, text: str) -> bool:
    """Whole-word match that also works for terms like c++ and asp.net, so
    "go" isn't found in "django" or "java" in "javascript"."""
    return re.search(rf"(?<![a-z0-9]){re.escape(word)}(?![a-z0-9])", text) is not None


def str_list(value: object) -> list[str]:
    """LLM output can be any shape; keep only a sane list of strings."""
    if not isinstance(value, list):
        return []
    return [v.strip()[:100] for v in value if isinstance(v, str) and v.strip()][:100]
