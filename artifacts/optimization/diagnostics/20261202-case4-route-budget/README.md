# Case 4 固定输入路由预算对照

本实验使用活动基线公开 Case 4 的 DSN 和差分对描述。原始主路由 SES 与活动基线逐字节一致。候选仍须完整运行回写、修复、制造导出和板级验证。两个已知的固定焊盘间距问题及原始主路由中的一处未连接均保留在路由报告。

从仓库根目录复跑：

```bash
source scripts/env.sh
base=artifacts/optimization/runs/20261122T134458373666Z-exact-geometry-and-micro-escape/case4
probe=$(mktemp -d .run/case4-budget.XXXXXX)
cp "$base/board.dsn" "$base/diff_pairs.txt" "$probe/"
timeout 150s bin/fastroute -de "$probe/board.dsn" -do "$probe/board_fastroute.ses" \
  "--report=$probe/fastroute_report.json" --max-time=130 --router.optimizer.timeout=00:01:25 \
  --multi-start=2 --router.autorouter.max_threads=2 --router.neck_width_um=160 \
  --router.min_trace_width_um=125 --layer-heights=0.035,0.245,1.328,1.591 \
  --router.copper_to_edge_clearance_um=500 --no-neckdown-classes=DIFF_PAIR_000 \
  "--pairs=$probe/diff_pairs.txt" > "$probe/router.log" 2>&1
cmp "$probe/board_fastroute.ses" "$base/board_fastroute.ses"
```
