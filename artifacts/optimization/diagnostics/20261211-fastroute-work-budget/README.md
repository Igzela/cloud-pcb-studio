# Case 5 固定工作量 FastRoute 对照

取 [已保存的获胜微逃逸输入](../20261205-main-land-route-comparison/README.md) 中 SHA-256 为 `2e481ff64d748c83d8db5396b1b00b1f2e2f186dee8123161d92b225e30e40ce` 的 DSN。它是微逃逸输入。后续初始路由研究应使用 PR #41 新保存的首份 DSN。

只运行预先设定的两组对照。使用 FastRoute 0.1.14、串行、单起点、三次自动布线 pass、计数模式，禁用优化器和阶段墙钟限时，外部保留 100 秒上限。日志确认相同的计数因子 10。

| 实测 | 对照一 | 对照二 |
| --- | ---: | ---: |
| 退出状态 | 0 | 0 |
| 三次布线 pass 剩余连接 | 23 / 16 / 31 | 23 / 16 / 31 |
| 保留会话中未完成的路由器连接 | 16 | 16 |
| 运行时间（布线阶段） | 10.972 s | 11.0171 s |

两份 SES 的 46,305 个字节完全一致，SHA-256 为 `993e62642f31d5ee5b8a4356cc8b3bc78ae3cc358edab2bc29adc40e74d20bc4`。报告唯一差异为 `time_s`。比较范围是同一主机、工具和输入的一次对照，无独立电气验收，未改动生产参数或活动基线。

从仓库根目录重放。应先比较保存和当前工具的哈希。以下命令为复现该独立对照，不能用于挑选路由结果。

```bash
set -euo pipefail
source scripts/env.sh
a=artifacts/optimization/diagnostics/20261211-fastroute-work-budget
trial=$(mktemp -d)
cp "$a/micro-selected.dsn" "$trial/"
printf '%s  %s\n' \
  a4efebd6bfbb6614c9bac0535441dd65983d1a8e2cb3e00ebcf3ce90f2757d9f "$(command -v fastroute)" \
  2e481ff64d748c83d8db5396b1b00b1f2e2f186dee8123161d92b225e30e40ce "$trial/micro-selected.dsn" \
  > "$trial/inputs.sha256"
bash "$a/run.sh" "$trial"
test "$(cat "$trial/first/exit.txt")" = 0
test "$(cat "$trial/second/exit.txt")" = 0
cmp "$trial/first/board.ses" "$trial/second/board.ses"
diff -u <(jq -S 'del(.time_s)' "$trial/first/report.json") \
  <(jq -S 'del(.time_s)' "$trial/second/report.json")
```
