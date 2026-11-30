# PCB 优化轮次

状态：incomplete；可晋升基线：False；工程验收：未认证。

改进假设：Re-run interrupted coverage in a fresh directory without changing source or inputs. Use one KiCad-compatible coordinate precision per saved ground zone with six-decimal fallback when four changes ring or copper topology. Expect Case 11 top fill to read as valid with no routing, manufacturing, or comparable quality regressions across all seven exposed cases.

| Case | 未布通 | LVS 开/短 | 真实间距 | 地填充 | 电容距离代理 mm |
| --- | --- | --- | --- | --- | --- |
| case1 | 0 | 0/0 | 0 | 86.49% | 3.345 |
| case2 | 0 | 0/0 | 0 | 91.54% | 7.706 |
| case3 | 0 | 0/0 | 0 | 89.88% | 3.949 |

## 本轮比较

```json
{
  "eligible_for_baseline": false,
  "hard_gates_passed": false,
  "engineering_pass": null,
  "full_suite": false,
  "tests_passed": true,
  "reason": "Original process was absent after workspace restart. Case 4 produced a PCB before its case completion and browser evidence were finalized.",
  "invalid": [
    {
      "case": "case4",
      "reason": "Original process was absent after workspace restart. Case 4 produced a PCB before its case completion and browser evidence were finalized."
    }
  ]
}
```

## 下一步任务


所有已解封案例只能用于回归。该流程不读取参考 PCB，不自动修改源代码、输入约束或 DRC 门槛。差分网级铜长差不是端到端时延证明。
