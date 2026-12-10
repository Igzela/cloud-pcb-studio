# 首次 FastRoute 输入的实际复核

从常规盲求解入口对一个开放的合成双端差分板运行真实 FastRoute 和 Freerouting。两进程均返回 0，求解器生成可读保存板，现有硬门禁均通过。初次 FastRoute 仍读取 `board.dsn`，进程记录指向另一份归档字节。该板初次求解布通，因此最终 DSN 的 SHA-256 与初次输入相同。[进程及板级结果](native-smoke.json) · [初次 DSN](board_fastroute_initial.dsn) · [原生 FastRoute 日志](fastroute_primary.txt)

94 项定向测试通过，用时 29.28 秒。新测试使独立调长超时，再模拟胜出候选更换 `board.dsn`。两个初级进程仍指向相同、可重读的初始字节及 SHA-256。其他门禁、候选比较、运行时限和路由命令均沿用既有流程。

真实板验证在代码提交前完成。记录含基础提交、落地代码提交和当时运行的两个源码文件摘要。从项目根运行可重放合成输入。

~~~bash
source scripts/env.sh
PYTHONPATH="$PWD" python artifacts/optimization/diagnostics/20261210-initial-fastroute-input/native-smoke.py "$(mktemp -d)"
~~~
