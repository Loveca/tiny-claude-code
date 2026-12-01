"""ch21: session files stay readable when blocks are dataclasses.

The adapter (ch20) and the stream accumulator (ch21) both hand back dataclass
blocks instead of plain dicts. This pins the conversion itself, so a regression
shows up here rather than as a crash at the end of a conversation.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tiny_claude_code.llm import ChatResponse, TextBlock, ToolUseBlock
from tiny_claude_code.session import _json_default


def test_text_block_becomes_a_dict() -> None:
    assert _json_default(TextBlock(text="hi")) == {"type": "text", "text": "hi"}


def test_tool_use_block_becomes_a_dict() -> None:
    assert _json_default(ToolUseBlock(id="t1", name="bash", input={"command": "ls"})) == {
        "type": "tool_use",
        "id": "t1",
        "name": "bash",
        "input": {"command": "ls"},
    }


def test_nested_blocks_inside_a_list_serialise() -> None:
    blocks = ChatResponse(
        content=[TextBlock(text="working"), ToolUseBlock(id="t1", name="bash", input={})],
        stop_reason="tool_use",
    ).content

    dumped = json.dumps(blocks, default=_json_default)

    assert json.loads(dumped) == [
        {"type": "text", "text": "working"},
        {"type": "tool_use", "id": "t1", "name": "bash", "input": {}},
    ]


def test_unknown_objects_still_raise() -> None:
    class Opaque:
        pass

    with pytest.raises(TypeError, match="Opaque"):
        _json_default(Opaque())


def test_dataclass_classes_are_not_treated_as_values() -> None:
    # ``is_dataclass`` is true for the class too; only instances may be stored.
    with pytest.raises(TypeError, match="type"):
        _json_default(TextBlock)


def test_saved_and_loaded_messages_are_plain_json(tmp_path: Path) -> None:
    from tiny_claude_code.session import SessionManager

    sessions = SessionManager(tmp_path)
    messages = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": [TextBlock(text="hello")]},
    ]

    path = sessions.save("s1", messages)
    raw = json.loads(path.read_text(encoding="utf-8"))

    assert raw["messages"][1]["content"] == [{"type": "text", "text": "hello"}]
    assert sessions.load("s1")[1]["content"][0]["text"] == "hello"
