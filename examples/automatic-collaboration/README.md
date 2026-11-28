# 案例：定位、修复和复核

这个案例演示一个有意放入错误的矩形面积函数。Codex 定位失败原因，Claude Code 接手修改，Codex 运行测试验收。每一步用平常的任务描述即可。

## 准备

在本仓库按[安装说明](../../README.md)配置 Claude Code 和自动握手，并完成 Codex 的首次钩子审核。从仓库根目录创建一个临时工作目录。

```bash
example_dir=$(mktemp -d)
cp examples/automatic-collaboration/{rectangle.py,test_rectangle.py} "$example_dir/"
git init -q "$example_dir"
printf '%s\n' "$example_dir"
```

在两个终端中进入打印的**同一个目录**。先启动 Claude Code 并保持会话打开，再启动 Codex。

```bash
# 终端一
cd /path/printed/above
~/.local/bin/claude-openai

# 终端二
cd /path/printed/above
codex
```

## 运行

1. **在 Codex 中定位**

   > 运行当前项目的测试，定位失败原因并给出修复建议。这个阶段只做定位，请保留示例源码。

   Codex 的首轮任务触发配对，目录里会出现 `HANDOFF.md`。定位后应有一条 Codex 记录，说明 `rectangle.py` 把边长相加，测试期望相乘。

2. **在 Claude Code 中实现**

   > 接着修复当前项目的测试失败。保留现有测试，修复后给出简短说明。

   Claude Code 的发问钩子会发现 Codex 的新记录并提示读取。Claude Code 修改 `rectangle.py`，然后追加自己的改动和待验证事项。

3. **回到 Codex 验收**

   > 验收刚才的改动，运行测试并总结结果。

   Codex 读取 Claude Code 的记录，检查改动并执行 `python3 -m unittest -v`。两项测试应该通过，验收结果会追加到同一个交接文件。

## 验证协同成功

在案例目录运行验收脚本，把下列安装路径替换为仓库克隆路径。

```bash
python3 /path/to/openai-claude-codex-handoff/examples/automatic-collaboration/verify.py .
```

脚本检查两边已配对、钩子已检测到对方的里程碑、记录顺序符合 Codex → Claude Code → Codex，并运行两项测试。全部通过后会输出 `自动协同验证成功。`。它在本机运行，不调用模型。

交接详情可在 `HANDOFF.md` 查看。每个助手在收到正常任务后工作，钩子负责在新一轮开始前接上进度。
