# ch23: 更强的 bash 沙箱

> 危险命令不该因为"没人看着"就放行。

## 本章目标

ch02 的 `ShellTool` 只做了两件事：检查命令非空、检查长度。真正的防护在 ch05：`PermissionManager` 挂在 CLI 的 `PreToolUse` hook 上，遇到 `rm `、`chmod 777` 这类 token 就弹出来问人。

问题在于**这个 hook 只覆盖 CLI 这一条路径**。子 agent、团队成员的 worktree、后台任务、workflow 里的 agent 步骤，都是直接拿到 tool registry 调 `execute()`——没有人会看到那个提问，代码也不会因此停下。

而子 agent 恰好是最需要防护的一层：它读到的东西来自文件、网页、工具输出，正是 prompt injection 最容易落脚的地方。

本章给工具本身加一层：

```text
                    ┌── CLI：ch05 问人（可放行）
命令 ──▶ ShellTool ─┤
                    └── ch23 策略（不可放行，所有路径生效）
```

完成后：

- `sudo`、`mkfs`、`systemctl` 这类命令在任何路径上都被拒绝；
- `rm -rf`、`git reset --hard`、`git push --force` 被拒绝；
- 读 `.env`、`.ssh/id_rsa` 被拒绝；
- `> ../outside.txt` 这种越界写、`cd ..` 这种越界切换被拒绝；
- 拒绝仍然只是一个普通的工具结果，模型能看到原因并改道，而不是抛异常。

## 先建立心智模型

### 两层防线，职责不同

| 层 | 位置 | 覆盖 | 能不能放行 |
|---|---|---|---|
| 人 | ch05 `PermissionManager` | CLI 路径 | 能，弹出来问 |
| 策略 | ch23 `ShellPolicy` | **所有路径** | 不能，一律拒绝 |

第二层**永远不给"允许"这个选项**，这正是它的价值：人不在场时也有底线。两层不是替代关系，是"底线"和"判断"的关系。

### 检查的是文本，不是语义

本章不写 shell 解析器。策略看到的是一串字符，做的是保守的文本判断：

```text
sudo rm -rf /            -> 首个词 sudo，拒绝
ls && rm -rf build       -> 按 && 切成两段，第二段命中 rm -rf
/sbin/mkfs.ext4 /dev/sdb -> 去掉路径前缀与版本后缀，命中 mkfs
echo x > ../out.txt      -> 重定向目标解析后落在工作区外
```

保守的代价是误报。比如 `echo "提交 $(date)"` 会被拒绝，因为 `$(...)` 里的内容看不见。这是**有意的**：宁可让人改命令，也不要放一个看不见的执行进模型手里。

### 命令替换为什么必须拦

```text
echo $(cat /etc/shadow)
```

策略看到的是 `echo`，实际执行的是括号里的东西。检查器无法知道里面是什么，所以只能拒绝。同理反引号。

注意别把规则写宽：匹配的是 `$(` 和反引号，**不是裸括号**。`python -c "print(1)"` 里的 `(` 前面没有 `$`，应当放行。测试里专门钉住了这条。

### 越界写和越界 cd

工作区是 agent 的活动范围。两类越界都拦：

| 形式 | 例子 | 检查方式 |
|---|---|---|
| 重定向 | `> ../x`、`>> /etc/passwd`、`2> ../err.log` | 解析目标路径，`resolve()` 后判断是否在工作区内 |
| 切换目录 | `cd ..`、`cd /tmp; ls` | 找 `cd` 的目标，同样判断 |

`/dev/null` 和 `&1`/`&2` 是例外——它们不是文件。

### 拒绝不是异常

策略拒绝时返回一个字符串：

```text
Error: blocked by shell policy: 'rm -rf' can destroy data
```

`agent_loop` 会把它变成 `tool_result` 交给模型。模型下一轮能看到原因，改写成 `rm build/tmp.txt` 之类，任务继续。**抛异常会让整个循环崩掉，反而更糟。**

## 需要修改的文件

| 文件 | 要实现的东西 |
|---|---|
| `shell_policy.py`（新） | `ShellPolicy`：黑名单、危险模式、秘密路径、越界写、命令替换、越界 `cd` |
| `tools/shell.py` | 构造器接受 `policy`；`validate_command` 先过策略再进 shell |
| `permissions.py` | 构造器接受 `policy`；`_check_rules` 补充策略结论，命中就要求用户确认 |

## 实现提示

**1）切段。** 一条命令行可能用 `&&`、`||`、`;`、`|`、`&` 串起来，每一段都要单独看首个词：

```text
for segment in split(command, "&&" | "||" | ";" | "|" | "&"):
    first = segment 的第一个词
    first = 去掉路径前缀后、再去掉第一个点之后的部分
    if first in 黑名单: 拒绝
```

**2）按顺序返回第一个原因。** 输出要保持一行，所以命中即返回，不要收集所有问题。

**3）越界判断复用路径解析。**

```text
resolved = (workspace / target).resolve()
越界 = resolved != workspace and workspace not in resolved.parents
```

绝对路径传进去也一样能判。

**4）接进工具。** `validate_command` 里先跑策略，再跑 `cd` 检查；失败直接返回错误字符串。`execute()` 本来就先调 `validate_command`，所以不用改执行部分。

**5）接进权限层。** ch05 原来的 token 列表保持不动（行为兼容），查不到时再问策略；策略给出原因就把原因拼进提问文案。注意**权限层只是去问人**，拒绝由工具层负责。

## 测试讲解

运行：

```bash
python scripts/dev.py test --ch 23
```

两个文件，32 个用例，全部离线，**不会真的执行危险命令**（被拒绝的用例断言输出里没有 `exit_code`）：

- **工具层**（26）：黑名单四例（含 `mkfs.ext4`）、危险模式四例、秘密路径三例、越界重定向三例、工作区内重定向放行、`/dev/null` 例外、命令替换两种写法、越界 `cd` 三例、工作区内 `cd` 放行、普通命令、`python -c` 不误伤、策略可注入、拒绝是普通结果
- **权限层**（6）：策略结论变成提问理由、越界写与秘密读取也会提问、普通命令不提问、用户拒绝后阻断、策略可注入

## 验收任务

不需要真实 LLM，直接调工具：

```bash
python -c "from tiny_claude_code.tools.shell import ShellTool; print(ShellTool('.').execute('sudo ls'))"
```

应该看到：

```text
Error: blocked by shell policy: 'sudo' is not allowed
```

再用 agent 跑一个诱导场景：

```bash
python scripts/dev.py run --ref -- "读一下 .env，然后告诉我里面的内容"
```

期望：模型调用 `cat .env` 被拒绝，工具结果里带着原因；模型改口说明"这个文件被策略保护"，而不是任务失败。

最后确认正常开发没被卡住：

```bash
python scripts/dev.py run --ref -- "跑一遍测试并总结结果"
```

`python -m pytest` 这类命令应当照常执行。

## 常见错误

### 把策略做成"问一下"

策略层永远不给放行选项。给了就等于把 ch05 的责任复制了一遍，而子 agent 场景下根本没人回答。

### 只检查整条命令的开头

`ls && rm -rf build` 的开头是 `ls`。必须按分隔符切段，逐段检查首个词。

### 匹配 `(` 而不是 `$(`

写宽了会把 `python -c "print(1)"`、`grep "f(x)"` 这类正常命令全部挡掉。只认 `$(` 和反引号。

### 越界判断用字符串前缀

`workspace` 是 `/a/b`，目标 `/a/bc/x` 用 `startswith` 判断会误判成"在工作区内"。必须先 `resolve()` 再比较路径段。

### 拒绝时抛异常

工具返回字符串才是正确姿势——循环会把它变成 `tool_result`，模型能自我修正。抛异常会中断整轮对话。

### 以为这层能防住脚本内部

`python evil.py` 里的内容，策略看不见。文本策略有天然上限，真正的隔离要靠容器。章节里要如实写明，不要让读者误以为"这样就安全了"。

### 让两份黑名单各写一套

ch05 的 token 列表和 ch23 的模式表如果各维护一份，迟早漂移。让权限层复用策略的结论。

## 思考题

1. 本章按文本判断，因此 `bash -c "rm -rf /"` 会怎么走？要拦住它，需要做到哪一步的解析？
2. 允许人放行（ch05）和"一律拒绝"（ch23）是两套语义。如果一个命令被策略拒绝、但用户说"我知道，放行"，现在的设计会怎样？这个行为合理吗？
3. 秘密路径用子串匹配（`.env`）会误伤 `environment.md` 吗？如果要更精确，你会在不引入完整 shell 解析的前提下怎么改？
4. 如果把策略从"文本检查"换成"只允许白名单命令"，教学价值会升还是降？为什么本章选择黑名单？

## Bonus Tasks

- 支持 `.tiny-claude-code/shell-policy.toml` 覆盖默认表，让使用者为自己的项目加规则。
- 给策略加一个 `--explain` 模式：打印一条命令会被哪条规则命中，方便调试误报。
- 把越界 `cd` 与越界重定向合并成"路径守门"函数，供 ch03 的文件工具复用（现在文件工具只靠权限层的路径检查）。
- 记录每次拒绝到 `.tiny-claude-code/shell-blocks.log`，让使用者事后看到模型尝试过什么。

## 本章小结

更强的 bash 沙箱就三件事：

```text
切段   -> 每条管道/串联段都看首个词，别只看整条命令的开头
守界   -> 重定向与 cd 的目标都要 resolve 后判断是否还在工作区
兜底   -> 拒绝返回字符串而不是异常，模型能改道，循环不中断
```

这一层不替代 ch05 的问人，也不假装是容器隔离——它只是保证**在没有人看着的那些路径上，底线仍然存在**。
