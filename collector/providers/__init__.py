from .antigravity import AntigravityProvider
from .base import Provider
from .chatgpt import ChatGPTProvider
from .claude import ClaudeProvider


def all_providers() -> list[Provider]:
    return [ClaudeProvider(), ChatGPTProvider(), AntigravityProvider()]
