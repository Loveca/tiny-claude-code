# ch21 设计说明：流式输出

> 目标：把"等整段生成完再显示"改成"边生成边显示"，同时让 harness 的其余部分零改动。

## 1. 为什么这样切

ch01 把模型调用收成 `LLMClient.chat()`，ch20 又在旁边加了一个兼容层。这两章的收益都来自同一点：**循环只认识 Anthropic 形状的 `Message`（`content` 块 + `stop_reason`）**。

流式看起来是大事，实际上只改了"这份 `Message` 什么时候就绪"：

```text
非流式：请求 ──────────────▶ 完整 Message ──▶ 循环
流式  ：请求 ─▶ 增量 ─▶ 增量 ─▶ 增量 ─▶ 拼回 Message ──▶ 循环
```

只要拼回来的对象和非流式一致，循环、hooks、上下文预算、压缩、会话、记忆、子 agent 都不用动。这是本章唯一的硬约束。

## 2. 三层职责

| 层 | 位置 | 职责 |
|---|---|---|
| 翻译 | `LLMClient.chat_stream` / `OpenAICompatibleClient.chat_stream` | 各家原生事件 → 4 种 harness 事件 |
| 累加 | `StreamAccumulator` | 4 种事件 → `ChatResponse` |
| 消费 | `agent_loop(on_text=...)` + CLI | 文本到达即输出，结束时决定还要不要打印 |

翻译层是唯一知道 provider 细节的地方。累加层是唯一知道"碎片怎么拼"的地方。消费层完全不知道 provider 存在。

## 3. 事件词汇（4 种，不再扩展）

| 事件 | 字段 | 何时发出 |
|---|---|---|
| `TextDelta` | `text` | 每收到一段文本 |
| `ToolUseStart` | `id`、`name` | 一次工具调用开始 |
| `ToolUseArgsDelta` | `partial_json` | 参数 JSON 的一块碎片 |
| `MessageStop` | `stop_reason` | 本轮结束，**每轮恰好一次，且必须是最后一个事件** |

`MessageStop` 的唯一性是协议的一部分，不是建议：循环靠它判断"执行工具还是收工"。流被截断时由翻译层补发；累加层还在 `response()` 里兜底推断 `tool_use`。

## 4. 两家 provider 的映射差异

| 概念 | Anthropic | chat completions |
|---|---|---|
| 文本 | `content_block_delta` 且 `delta.type == "text_delta"` | `choices[0].delta.content` |
| 工具开局 | `content_block_start` 且块类型 `tool_use` | `delta.tool_calls[i]` 首次带 `id` 或 `name` |
| 参数碎片 | `input_json_delta.partial_json` | `function.arguments` |
| 结束原因 | `message_delta.delta.stop_reason` | `finish_reason`（需 `_stream_stop_reason` 映射） |
| 流终止 | `message_stop` 事件 | `data: [DONE]` 行 |

两个关键差别：

1. **Anthropic 有显式的"块开始"事件，chat completions 只有带 `index` 的碎片**。所以 OpenAI 侧要自己维护 `{index: 已开局}`，第一个带 id/name 的碎片负责开局，缺 id 时合成 `call_{index}`。
2. **Anthropic 的 `stop_reason` 在 `message_delta` 里，不在 `message_stop` 里**。实现里必须把最后见到的 `stop_reason` 带到 `MessageStop` 事件上。

## 5. 累加规则

- 连续的 `TextDelta` 合并进**同一个** `TextBlock`；文本块之后再来工具调用就开新块。
- `ToolUseArgsDelta` 只往"当前工具块"的缓冲里追加，**不在到达时解析**（碎片单独看一定是非法 JSON）。
- 工具块在下一次 `ToolUseStart` 或 `MessageStop` 时关闭，此时才 `json.loads`：
  - 空文本 → `{}`（无参数的调用）
  - 解析失败 → `None`（沿用 ch20 的降级：交给循环的 malformed-tool_use 分支）
- 同一个 `id` 重复 `ToolUseStart` 视为补充 `name`（OpenAI 的 name 可能分片到达）。
- 结束时如果 `stop_reason` 仍是 `end_turn` 却存在工具块，推断为 `tool_use`。

## 6. 回调契约

```python
agent_loop(..., on_text: Callable[[str], None] | None = None)
```

- `on_text is None` → 走原来的 `_chat`，行为与 ch20 逐字节一致（包括 ErrorHandler 重试）。
- `on_text` 给出 → 走 `_chat_stream`：
  - `TextDelta` 非空就立即回调；
  - **本轮产生过文本**才在结尾补一个 `"\n"`，只调工具的轮次不回调任何东西；
  - 返回 `accumulator.response()`，与 `_chat` 返回同一种对象。
- client 没有 `chat_stream` → 退回 `chat()`，整段文本一次性回调。契约对所有 client 成立，调用方不需要判断能力。

## 7. 明确不做的

- **流式不接 `ErrorHandler`。** 已经打印了一半再重试会让文字重复。因此 `--stream` 是显式开关，默认路径继续享受 ch07 的退避重试。ch22 把这条补成可选能力（`--stream-retry`），本章的默认行为不变。
- **不做多模态 / 思考块流式。** `thinking_delta` 等事件当前被忽略（累加器只认 4 种），要支持得先扩事件词汇。
- **不做增量工具执行。** 工具仍然等 `MessageStop` 之后按完整块执行。

## 8. 已知边界

- 会话保存：累加器产出的块是 dataclass，`SessionManager.save` 的 `json.dumps` 不认识，已在 ch21 顺带修掉（`default=_json_default`；这个 bug 在 ch20 的 `LLM_PROVIDER=openai` 路径上就已经存在）。
- 交错到达：累加器假设同一工具调用的碎片连续到达。服务端若交错发送两个 `index` 的参数碎片，后到的会写进前一个块——教材的思考题 2 就是问这个。
- CLI 重复打印：靠 `StreamPrinter.shown_finally()` 判断最终回答是否已经在屏幕上，避免流式答案出现两次。

## 9. 测试契约

6 个文件 42 个用例，全部离线：

| 文件 | 覆盖 |
|---|---|
| `test_ch21_stream_accumulator.py` | 拼接、降级、推断、忽略未知事件 |
| `test_ch21_stream_clients.py` | 两种原生事件 → 4 种事件；请求带 `stream: True`；截断补 `MessageStop` |
| `test_ch21_stream_session.py` | 流式块落盘、读回、被 ch20 转换函数消费 |
| `test_ch21_stream_loop.py` | 回调时序、工具轮、回落路径、不经过 ErrorHandler |
| `test_ch21_stream_printer.py` | 立即写出、换行、已显示判定 |
| `test_ch21_stream_cli.py` | 真跑 `main(["--stream", ...])`、不重复打印、会话保存 |

`tests/` 与 `tests_all/` 各一份（`dev.py test --ch 21` 从 `tests_all/` 拷到 `tests/` 再跑）。
