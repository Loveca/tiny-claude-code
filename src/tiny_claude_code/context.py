"""Context budget management for conversation history."""
from __future__ import annotations
from copy import deepcopy
from typing import Any
from tiny_claude_code.tokenizer import TokenCounter, create_token_counter

class ContextManager:
    """Estimate and shrink messages before they overflow the model window."""

    def __init__(self, max_tokens: int=32000, target_tokens: int | None=None, max_tool_chars: int=4000, keep_head: int=2, keep_tail: int=8, counter: TokenCounter | None=None) -> None:
        """ch24: ``counter`` defaults to the heuristic one, so ch08 behaviour is unchanged."""
        raise NotImplementedError('TODO: implement __init__')

    def estimate_tokens(self, messages: list[dict[str, Any]]) -> int:
        """Approximate the token count of a conversation.

        ch24: delegate to ``self.counter.count_messages`` with the flattened
        text of every message; do not sum per-message counts by hand, that
        would repeat the "at least one token" floor once per message.
        """
        raise NotImplementedError('TODO: implement estimate_tokens')

    def trim_tool_output(self, messages: list[dict[str, Any]], max_chars: int | None=None) -> list[dict[str, Any]]:
        """Truncate long tool_result content head and tail, reusing untouched messages."""
        raise NotImplementedError('TODO: implement trim_tool_output')

    def snip_old_messages(self, messages: list[dict[str, Any]], keep_head: int | None=None, keep_tail: int | None=None) -> list[dict[str, Any]]:
        """Keep head and tail of the history without splitting tool_use/tool_result pairs."""
        raise NotImplementedError('TODO: implement snip_old_messages')

    def compact(self, messages: list[dict[str, Any]], client: Any | None=None, compact_manager: Any | None=None) -> list[dict[str, Any]]:
        """Shrink messages in place toward target_tokens and return them."""
        raise NotImplementedError('TODO: implement compact')

    def _content_to_text(self, content: Any) -> str:
        raise NotImplementedError('TODO: implement _content_to_text')
