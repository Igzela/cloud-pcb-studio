# PCB 优化轮次

状态：complete；可晋升基线：False；工程验收：未认证。

改进假设：Repeat the interrupted board-level screening under the same frozen source, test inputs, and routing configuration. Test whether the 145 second micro-escape deadline preserves LVS, differential paths, reference copper and CAM.

| Case | 未布通 | LVS 开/短 | 真实间距 | 地填充 | 电容距离代理 mm |
| --- | --- | --- | --- | --- | --- |
| case5 | 1 | 1/0 | 0 | 78.86% | 6.884 |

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
      "case": "case5",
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
      "case": "case4",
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

- P0 `case5` [input_blocker] 固定机械接口与制造规则冲突（证据 ID `d1dfd4f44472`）
- P1 `case5` [solver] 按独立 LVS 断开组诊断布线拥塞（证据 ID `c2e203b23f1d`）
- P1 `case5` [solver] 修复可测量的差分端到端几何长度差（证据 ID `daf1580def09`）
- P1 `case5` [input_and_solver] 处理装配碰撞并补齐有依据的外壳尺寸（证据 ID `383c46192fe7`）
- P2 `case5` [solver] 改进去耦优先级与供电脚局部摆位（证据 ID `6002e3407c36`）
- P2 `case5` [solver] 改善地参考完整性（证据 ID `0ee0f830844c`）

所有已解封案例只能用于回归。该流程不读取参考 PCB，不自动修改源代码、输入约束或 DRC 门槛。差分网级铜长差不是端到端时延证明。
