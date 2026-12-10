# ch24: 真实 tokenizer

> "字符数除以四"在英文散文里几乎准确，在中文和代码里错得离谱。

## 本章目标

ch08 给上下文预算配了一个估算：四个字符算一个 token。当时够用——它只是用来决定"要不要压缩"，差一点不会出事。

但 agent 的真实输入不是英文散文。它是中文对话、Python 代码、JSON 工具输出。用同一个粗估去量这几类东西，误差方向还不一样：

| 内容 | 字符数 / 4 | 真实分词 | 误差 |
|---|---|---|---|
| `The quick brown fox jumps over the lazy dog.` | 11 | 10 | 几乎准确 |
| `这是一个中文句子，用来测试分词效果。` | 4 | 18 | **低估 4.5 倍** |
| `def f(x):\n    return x + 1\n` | 6 | 11 | 低估 1.8 倍 |
| `{"command": "ls -la", "timeout": 30}` | 9 | 14 | 低估 1.6 倍 |

低估的后果很具体：你以为还有 20000 token 余量，实际上已经快满了。**压缩该触发的时候没触发**，下一次调用直接超窗。

本章把计数器变成可插拔的：

```text
ContextManager.estimate_tokens()
        └── counter.count_messages(texts)
                ├── HeuristicCounter   chars/4（默认，与 ch08 完全一致）
                └── TiktokenCounter    真实 BPE（可选依赖）
```

完成后：默认行为一个字节不变；装了 `tiktoken` 的人可以用一个环境变量切换成真实计数。

## 先建立心智模型

### 为什么默认不换成真实分词

换成 `tiktoken` 意味着所有旧会话的"剩余预算"读数都会变——同一个对话昨天说用了 3000 token，今天说用了 5100。这种漂移对教材是干扰。

更重要的是依赖：`tiktoken` 会拉进一个带原生扩展的包。项目一直在控制依赖数量（ch20 为了不引 `openai` 包，手写了 HTTP 传输）。所以策略是：**抽象先就位，真货按需装上**。

### 计数器要抽象的不是"分词"，是"估算单位"

想一想 `ContextManager` 到底需要什么：

```text
给定一批消息文本，返回一个数字
```

它不关心这个数字是怎么来的。所以接口只需要两个方法：

| 方法 | 用途 |
|---|---|
| `count(text)` | 单个文本的 token 数 |
| `count_messages(texts)` | 一批消息的总数（`ContextManager` 用这个） |

`count_messages` 单独存在是有原因的，见下一条。

### 那个"至少一个 token"的坑

ch08 的估算是：

```python
chars = sum(len(t) for t in texts)
return max(1, chars // 4) if chars else 0
```

注意 `max(1, ...)` 作用在**总和**上，不是每条消息上。如果改成"每条消息至少一个 token 再相加"，十条各三个字符的消息会算成 10 个 token，而正确答案是 7。

所以抽象里必须有批量方法，让每个计数器自己决定这个下限放在哪里。`HeuristicCounter` 把它放在总和上（复现 ch08），`TiktokenCounter` 直接加真实计数。

### 补齐是分布问题，不是平均值问题

真实 tokenizer 的好处不是"更准一点"，而是**不同内容的误差方向不再一致**：

```text
英文散文   chars/4 偏大 8%（11 vs 10）
中文       chars/4 偏小 350%
代码       chars/4 偏小 83%
```

用一个固定的比例去套所有内容，等于假设"所有模型对所有语言的压缩率一样"。真实分词不这么假设——它按实际的 BPE 表切。

对 agent 尤其要命的是**工具输出**：JSON、日志、路径、ID 全是高 token 密度的内容，`chars/4` 系统性地低估它们，而这些恰恰是上下文增长最快的部分。

## 需要修改的文件

| 文件 | 要实现的东西 |
|---|---|
| `tokenizer.py`（新） | `TokenCounter` 基类、`HeuristicCounter`、`TiktokenCounter`、`create_token_counter()` |
| `context.py` | `ContextManager` 接受 `counter`；`estimate_tokens` 交给计数器，不再自己算字符 |

## 实现提示

**1）基类给批量默认实现。**

```text
class TokenCounter:
    name = "base"
    def count(text): 子类实现
    def count_messages(texts):
        total = sum(count(t) for t in texts)
        return max(1, total) if 有任何文本 else 0
```

`HeuristicCounter` 覆写 `count_messages`，把 `// 4` 应用在字符总和上；`TiktokenCounter` 沿用默认实现即可。

**2）可选依赖在构造函数里导入。**

```text
class TiktokenCounter:
    def __init__(encoding_name="cl100k_base"):
        try: import tiktoken
        except ModuleNotFoundError: raise TokenizerUnavailable("...pip install tiktoken...")
        self._encoding = tiktoken.get_encoding(encoding_name)
```

放模块顶层 `import tiktoken` 会让整个包在没有它时都 import 不了——这正是"可选"要避免的。

**3）工厂读环境变量，但显式参数优先。**

```text
create_token_counter(kind=None):
    chosen = kind or env("TINY_CLAUDE_CODE_TOKENIZER") or "heuristic"
    "heuristic" | "chars" | "chars/4" -> HeuristicCounter()
    "tiktoken" | "real" | "bpe"      -> TiktokenCounter()
    其他                              -> ValueError
```

拼错名字必须报错，不能静默回落——否则用户以为在用真实分词，实际还在粗估。

**4）接进 `ContextManager`。**

```text
def __init__(..., counter=None):
    self.counter = counter or create_token_counter()

def estimate_tokens(messages):
    texts = [展开每条消息的 content 为文本]
    return self.counter.count_messages(texts)
```

压缩逻辑（trim、snip、投给 compact manager）一行都不用改：它们只读 `estimate_tokens` 的返回值。

## 测试讲解

运行：

```bash
python scripts/dev.py test --ch 24
```

两个文件，24 个用例。**依赖 `tiktoken` 的用例用 `pytest.importorskip` 守卫**——CI 里没装这个可选依赖，它们会跳过而不是失败：

- **计数器**（16）
  - heuristic 的取整与批量下限（十条三字符消息 = 7 而不是 10）
  - 中文是否真的被低估（`heuristic * 3 < real`，把"低估值"变成可执行的断言）
  - 工厂：默认值、三种 heuristic 别名、三种 tiktoken 别名、环境变量、显式参数优先、未知名报错
  - `tiktoken`：空串为 0、`"hello world"` 是 2 个 token、批量等于逐条相加
  - 缺少 `tiktoken` 时的报错文案（用假的 `__import__` 注入 `ModuleNotFoundError`，不依赖机器状态）
- **上下文**（8）
  - 默认计数器仍是 heuristic，且结果与 ch08 一致
  - 注入的计数器真的被调用，并且拿到了每条消息的文本
  - 空历史恒为 0
  - 同一段历史配不同计数器，触发压缩的时机不同
  - 真实分词器下 `compact()` 仍然能裁掉超长工具输出
  - 环境变量能选中 tiktoken

## 验收任务

先看误差本身，不需要联网：

```bash
python -c "from tiny_claude_code.tokenizer import HeuristicCounter, TiktokenCounter as T; c='这是一个中文句子，用来测试分词效果。'; print(HeuristicCounter().count(c), T().count(c))"
```

再切换真实分词器跑一次长对话：

```bash
pip install tiktoken
TINY_CLAUDE_CODE_TOKENIZER=tiktoken python scripts/dev.py run --ref
```

观察点：同一条对话在 `/compact` 前后的读数变化，是否比默认计数器更接近你对自己输入量的直觉。最后确认默认路径没变——不设环境变量时，读数应当与 ch08 完全一致。

## 常见错误

### 在模块顶层 `import tiktoken`

没装这个可选依赖的人连 `import tiny_claude_code.context` 都会失败，整个项目用不了。

### 把 `max(1, ...)` 放进 `count()`

每条消息至少一个 token 会让十条短消息变成 10 个 token，与 ch08 的估算产生系统性偏差，压缩时机全乱。

### 名字拼错时静默回落

`TINY_CLAUDE_CODE_TOKENIZER=tiktoken2` 悄悄回落到 heuristic，用户以为自己在用真实分词。必须抛错。

### 用 `count()` 逐条累加替代批量方法

看起来等价，实际把"至少一个 token"的下限重复了 N 次。`ContextManager` 必须调 `count_messages`。

### 以为换了计数器就不需要压缩策略

计数器只影响"什么时候开始压缩"。`max_tool_chars` 这类阈值仍然是字符数——真实分词并不会自动把 9000 字符的工具输出切成合适的块。

### 在 CI 里硬依赖 tiktoken

可选依赖的测试要能跳过。`pytest.importorskip("tiktoken")` 比"CI 里也装一份"更诚实，也更快。

### 期待换分词器能提高上限

它只让估算更准，不会让模型窗口变大。省下来的余量来自"不再低估"，而不是"多出空间"。

## 思考题

1. `chars/4` 对中文的误差是"低估"，对某些语言（比如德语长复合词）可能反过来。如果只用一种语言写代码，你会怎么给这个比例调参？这样做和用真实分词器的差别在哪？
2. 真实分词器按模型不同而不同（Claude、GPT 各一套 BPE）。如果 harness 同时支持多家 provider（ch20 已经做到了），计数器应该跟着 provider 走还是全局一份？代价是什么？
3. `count_messages` 现在是"逐条相加"。真实 API 在消息之间还有分隔符开销，这部分没被计入。这会低估还是高估？要不要在批量方法里加一个常量？
4. 压缩之后 token 数会变少，但会话内容也变了。如果用户接着问"你刚才说的一半"，压缩本身会不会制造出新的问题？这和本章的计数器有关系吗？

## Bonus Tasks

- 给 `TiktokenCounter` 增加按模型名选择编码的映射（`gpt-4o` → `o200k_base` 之类），不认识的名字回落到 `cl100k_base` 并提示。
- 加一个 `--count-tokens` 小工具：读一段文件，打印两种计数器的差值，方便给自己的项目估算。
- 让 `ContextManager` 在压缩前后各打一行日志（stderr），显示"估算 41234 → 24980"，方便观察真实效果。
- 把 `max_tool_chars` 也改成按 token 计量，让所有阈值统一到同一个单位。

## 本章小结

真实分词器就三件事：

```text
抽象   -> 计数器只回答"这批文本多少 token"，不关心怎么分
默认   -> 保持 heuristic，行为与 ch08 逐字节一致
可选   -> 装了 tiktoken 就一个环境变量切过去；没装则明确报错，不静默降级
```

上下文预算的质量，取决于你对"预算单位"的估计有多可信。ch08 用四个字符赌了一把，本章把赌注换成了真实的度量——但**压缩策略本身**还是原来那套，这正说明 ch08 把边界划对了。