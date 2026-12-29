# ch23: 更强的 bash 沙箱

> 危险命令不该因为"没人看着"就放行。

## 本章目标

ch02 的 `ShellTool` 只做了两件事：检查命令非空、检查长度。真正的防护在 ch05：`PermissionManager` 挂在 CLI 的 `PreToolUse` hook 上，遇到 `rm `、`chmod 777` 这类 token 就弹出来问人。

问题在于**这个 hook 只覆盖 CLI 这一条路径**。子 agent、团队成员的 worktree、后台任务、workflow 里的 agent 步骤，都是直接拿到 tool registry 调 `execute()`——没有人会看到那个提问，代码也不会因此停下。

后台任务还有一条更隐蔽的旁路：`BackgroundManager` 根本不经过 `ShellTool`，它自己用 `subprocess.run(..., shell=True)` 跑命令。所以策略还要接到它身上——否则「所有路径都过策略」这句话是假的。

而子 agent 恰好是最需要防护的一层：它读到的东西来自文件、网页、工具输出，正是 prompt injection 最容易落脚的地方。

本章给工具本身加一层：

```text
                    ┌── CLI：ch05 问人（可放行）
命令 ──▶ ShellTool ─┤
                    └── ch23 策略（不可放行，所有路径生效）
命令 ──▶ BackgroundManager ──▶ ch23 策略（它不走 ShellTool）
```

完成后：

- `sudo`、`mkfs`、`systemctl` 这类命令在任何路径上都被拒绝；
- `rm -rf`、`git reset --hard`、`git push --force` 被拒绝；
- 读 `.env`、`.ssh/id_rsa` 被拒绝；
- `> ../outside.txt` 这种越界写、`cd ..` 这种越界切换被拒绝；
- `FOO=bar sudo ls`、`timeout -s KILL 10 sudo ls` 这类带赋值/包装词的写法一样被拒绝；
- `echo hi | tee ../outside.txt`、`cp a.txt ../outside.txt` 这种写路径参数的写法被拒绝；
- `sh -c "..."`、`env -S "..."` 这种把命令藏进字符串的写法被拒绝；
- 后台任务也过策略：`BackgroundManager.submit` 拒绝被拦命令，`BackgroundSubmitTool` 返回错误字符串而不创建任务；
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
sudo rm -rf /             -> 首个词 sudo，拒绝
ls && rm -rf build        -> 按 && 切成两段，第二段命中 rm -rf
/sbin/mkfs.ext4 /dev/sdb  -> 去掉路径前缀与版本后缀，命中 mkfs
echo x > ../out.txt       -> 重定向目标解析后落在工作区外
FOO=bar env sudo ls       -> 跳过赋值与包装词，才看到真正的 sudo
```

命令不一定在第一个词上：`FOO=bar sudo ls`、`env sudo ls`、`timeout -s KILL 10 sudo ls` 都要先跳过赋值、包装词和带值的选项，才能拿到真正的命令名。引号里的文本则是数据：`grep "rm -rf" README.md` 不会被执行成 `rm`，所以匹配危险模式前要先剔除引号内文本和注释。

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
| 写路径参数 | `tee ../x`、`cp a.txt ../x`、`mv a.txt /etc/passwd` | `tee` 查所有位置参数；`cp`/`mv` 查最后一个或 `-t` 目标 |
| 切换目录 | `cd ..`、`cd -P /tmp`、`pushd ..` | 逐段取命令词（`cd`/`pushd`），跳过 `-` 选项后取第一个目录参数 |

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
| `background.py` | `BackgroundManager` 自己也起子进程，构造器接受 `policy`；`validate_command` 在 `submit` 前过策略，被拒时不创建任务 |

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

后台任务同理：`BackgroundManager` 自己起子进程，不走 `ShellTool`。它也有一个 `validate_command`，在 `submit` 前过策略；`BackgroundSubmitTool.execute` 先调它，被拒时直接返回错误字符串，不创建任务。

**5）接进权限层。** ch05 原来的 token 列表保持不动（行为兼容），查不到时再问策略；策略给出原因就把原因拼进提问文案。注意**权限层只是去问人**，拒绝由工具层负责。

**6）补上更容易被绕过的写法。** 基础版本实现之后，针对真实绕过又补了几类（每个都在测试里钉住）：

- 包装词与赋值：`FOO=bar`、`env`/`exec`/`nohup`/`nice`/`timeout`/`stdbuf`/`command` 先跳过，带值的选项（`timeout -s KILL`）连值一起跳；
- 写路径参数：`tee`/`cp`/`mv` 的目标不是重定向，要单独解析；
- 引号与注释：危险模式匹配前剔除引号内文本和 `#` 注释，避免 `grep "rm -rf"` 误报；
- 隐藏的命令串：`sh -c`、`bash -c`、`cmd /c`、`powershell -Command`、`env -S`/`--split-string` 一律拒绝；
- 秘密路径按词边界匹配：`.env` 不匹配 `my.env`，但 `cat .env` 仍拒绝；
- `cd -P /tmp`、`pushd ..` 也是越界：逐段解析命令词，跳过 `-` 选项再取目录参数。

## 测试讲解

运行：

```bash
python scripts/dev.py test --ch 23
```

三个文件，83 个用例（68 + 6 + 9），全部离线，**不会真的执行危险命令**（被拒绝的用例断言输出里没有 `exit_code`）：

- **工具层**（68）：黑名单（含 `mkfs.ext4`）、危险模式、秘密路径、越界重定向（含紧贴 `>` 的写法）、越界写（`tee`/`cp`/`mv`）、工作区内放行、`/dev/null` 例外、命令替换、内嵌 shell 与 `env -S`、越界 `cd`/`pushd` 与 `cd` 选项、包装词与带值选项、引号与注释不误报、秘密路径词边界、普通命令与 `python -c` 不误伤、策略可注入、拒绝是普通结果
- **权限层**（6）：策略结论变成提问理由、越界写与秘密读取也会提问、普通命令不提问、用户拒绝后阻断、策略可注入
- **后台任务**（9）：`submit` 拒绝被拦命令、`BackgroundSubmitTool` 返回错误字符串且不建任务、越界写/内嵌 shell/越界 `cd` 也被拒、普通命令照常接受、空命令被拒、策略可注入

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

### 不跳过包装词和带值选项

`FOO=bar sudo ls` 的第一个词是 `FOO=bar`，`timeout -s KILL 10 sudo ls` 的第三个词是 `KILL`——都不该被当成命令名。逐段取首个词时先跳过赋值、包装词和带值的选项。

### 只查重定向，忘了写路径参数的命令

`echo hi | tee ../outside.txt` 没有重定向符，`cp`/`mv` 的目标也是参数而不是重定向。这些写操作要单独解析。

### 引号里的文字当成命令来匹配

`grep "rm -rf" README.md` 里的 `rm -rf` 是数据，不是命令。危险模式匹配前先剔除引号内文本和注释，否则正常命令会被拒。

### 秘密路径用子串匹配

把 `.env` 当子串找，`my.env`、`my.environment.md` 都会误报；反过来 `prod.env` 这种真实环境文件按词边界又可能漏掉。要么接受误报，要么做得更精确——本章选择词边界，误报少了，但读者要知道代价。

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

### 以为后台任务会经过 ShellTool

`BackgroundManager` 自己起子进程，不走 `ShellTool`。只给 `ShellTool` 接策略的话，`BackgroundSubmit` 这条路径仍然裸奔——它也要接同一个 `ShellPolicy`。

## 思考题

1. `sh -c "..."` 和 `env -S "..."` 现在一律拒绝。这样做会误伤哪些正常用法（比如 `bash -c "pytest -q"`）？如果要放行，需要做到哪一步的解析？
2. 允许人放行（ch05）和"一律拒绝"（ch23）是两套语义。如果一个命令被策略拒绝、但用户说"我知道，放行"，现在的设计会怎样？这个行为合理吗？
3. 秘密路径现在按词边界匹配（`.env` 不误伤 `my.env`），但 `prod.env` 这种真实环境文件会被漏掉。要判断得更准，你会怎么做？
4. 如果把策略从"文本检查"换成"只允许白名单命令"，教学价值会升还是降？为什么本章选择黑名单？

## Bonus Tasks

- 支持 `.tiny-claude-code/shell-policy.toml` 覆盖默认表，让使用者为自己的项目加规则。
- 给策略加一个 `--explain` 模式：打印一条命令会被哪条规则命中，方便调试误报。
- 把越界 `cd` 与越界重定向合并成"路径守门"函数，供 ch03 的文件工具复用（现在文件工具只靠权限层的路径检查）。
- 记录每次拒绝到 `.tiny-claude-code/shell-blocks.log`，让使用者事后看到模型尝试过什么。

## 本章小结

更强的 bash 沙箱就三件事：

```text
切段   -> 每条管道/串联段都看首个词，跳过赋值、包装词与带值选项
守界   -> 重定向、写路径参数与 cd/pushd 的目标都要 resolve 后判断
兜底   -> 拒绝返回字符串而不是异常，模型能改道，循环不中断
```

这一层不替代 ch05 的问人，也不假装是容器隔离——它只是保证**在没有人看着的那些路径上，底线仍然存在**。
