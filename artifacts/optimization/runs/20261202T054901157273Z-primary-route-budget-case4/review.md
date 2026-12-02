# PCB 优化轮次

状态：complete；可晋升基线：False；工程验收：未认证。

改进假设：Give the first FastRoute attempt a uniform 130 second total and 85 second optimizer budget, preserving tuning, repair, and every independent gate. Measure whether the archived Case 4 wirelength regression disappears at the complete PCB output.

| Case | 未布通 | LVS 开/短 | 真实间距 | 地填充 | 电容距离代理 mm |
| --- | --- | --- | --- | --- | --- |
| case4 | 0 | 0/0 | 0 | 94.04% | 13.875 |

## 本轮比较

```json
{
  "eligible_for_baseline": false,
  "hard_gates_passed": false,
  "engineering_pass": null,
  "engineering_acceptance": "not_certified: endpoint SI, verified current/thermal limits and human wirelength comparison require separate evidence",
  "regressions": [],
  "improvements": [
    {
      "case": "case4",
      "metric": "plated_lands_match_gerbers",
      "before": false,
      "after": true
    }
  ],
  "invalid": [
    {
      "case": "case1",
      "reason": "case not evaluated"
    },
    {
      "case": "case2",
      "reason": "case not evaluated"
    },
    {
      "case": "case3",
      "reason": "case not evaluated"
    },
    {
      "case": "case5",
      "reason": "case not evaluated"
    },
    {
      "case": "case10",
      "reason": "case not evaluated"
    },
    {
      "case": "case11",
      "reason": "case not evaluated"
    },
    {
      "reason": "dataset coverage mismatch"
    }
  ],
  "full_suite": false,
  "tests_passed": true,
  "policy": "per-case Pareto with a mandatory candidate fabrication land pass; incomplete wire length never rewarded; improvement is not engineering acceptance"
}
```

## 下一步任务

- P1 `case4` [input_and_solver] 处理装配碰撞并补齐有依据的外壳尺寸（证据 ID `9a2d50027ff1`）
- P2 `case4` [solver] 改进去耦优先级与供电脚局部摆位（证据 ID `7adc194e43f7`）
- P2 `case4` [input_and_solver] 检查是否缺少非地供电语义或电气需求（证据 ID `94c403e28d30`）

所有已解封案例只能用于回归。该流程不读取参考 PCB，不自动修改源代码、输入约束或 DRC 门槛。差分网级铜长差不是端到端时延证明。
