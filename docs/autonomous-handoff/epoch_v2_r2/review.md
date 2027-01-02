# PCB 优化轮次

状态：complete；可晋升基线：False；工程验收：未认证。

改进假设：Honest post-#69-#72 Epoch v2 7-board baseline verification with stdout redirected to log file to avoid harness BrokenPipeError

| Case | 未布通 | LVS 开/短 | 真实间距 | 地填充 | 电容距离代理 mm |
| --- | --- | --- | --- | --- | --- |
| case1 | 0 | 0/0 | 0 | 86.49% | 3.345 |
| case2 | 0 | 0/0 | 0 | 91.49% | 7.706 |
| case3 | 0 | 0/0 | 0 | 89.80% | 3.949 |
| case4 | 0 | 0/0 | 0 | 94.03% | 13.875 |
| case5 | 2 | 5/0 | 0 | 78.78% | 6.884 |
| case10 | 0 | 0/0 | 0 | 87.50% | 12.392 |
| case11 | 0 | 2/0 | 0 | 90.45% | 14.28 |

## 本轮比较

```json
{
  "eligible_for_baseline": false,
  "hard_gates_passed": false,
  "engineering_pass": null,
  "engineering_acceptance": "not_certified: endpoint SI, verified current/thermal limits and human wirelength comparison require separate evidence",
  "regressions": [
    {
      "case": "case2",
      "layer": "F.Cu",
      "metric": "reference_copper_area_mm2",
      "before": 2606.062491,
      "after": 2590.640912,
      "change_mm2": -15.421578
    },
    {
      "case": "case2",
      "layer": "In1.Cu",
      "metric": "reference_copper_area_mm2",
      "before": 3308.411934,
      "after": 3306.669151,
      "change_mm2": -1.742782
    },
    {
      "case": "case2",
      "layer": "In2.Cu",
      "metric": "refill_priority_overlap_mm2",
      "other_net": "+3.3V",
      "priority": 0,
      "before": 36.65541262615775,
      "after": 39.92188002485676
    },
    {
      "case": "case3",
      "layer": "B.Cu",
      "metric": "reference_copper_area_mm2",
      "before": 2117.951959,
      "after": 2117.748554,
      "change_mm2": -0.203404
    },
    {
      "case": "case3",
      "layer": "In1.Cu",
      "metric": "reference_copper_area_mm2",
      "before": 2245.63065,
      "after": 2244.930537,
      "change_mm2": -0.700112
    },
    {
      "case": "case3",
      "layer": "In2.Cu",
      "metric": "reference_copper_area_mm2",
      "before": 2084.694351,
      "after": 2084.336864,
      "change_mm2": -0.357487
    },
    {
      "case": "case4",
      "layer": "F.Cu",
      "metric": "reference_copper_area_mm2",
      "before": 7717.926932,
      "after": 7710.636061,
      "change_mm2": -7.290871
    },
    {
      "case": "case4",
      "layer": "In1.Cu",
      "metric": "reference_copper_area_mm2",
      "before": 9446.369609,
      "after": 9445.507694,
      "change_mm2": -0.861915
    },
    {
      "case": "case4",
      "layer": "In2.Cu",
      "metric": "reference_copper_area_mm2",
      "before": 8919.367349,
      "after": 8903.0227,
      "change_mm2": -16.344649
    },
    {
      "case": "case4",
      "metric": "wirelength_mm",
      "before": 3226.585,
      "after": 3230.733
    },
    {
      "case": "case5",
      "metric": "open_net_components",
      "net": "/M3_N",
      "before": 1,
      "after": 2
    },
    {
      "case": "case5",
      "metric": "npth_track_clearance_mm",
      "layer": "In2.Cu",
      "drill_axis_mm": [
        [
          6.3415000000000035,
          15.215
        ]
      ],
      "before": -0.7682,
      "after": -1.1549,
      "required_mm": 0.25,
      "raw_overlap": true
    },
    {
      "case": "case5",
      "layer": "F.Cu",
      "metric": "reference_copper_area_mm2",
      "before": 512.320165,
      "after": 511.508046,
      "change_mm2": -0.812118
    },
    {
      "case": "case5",
      "layer": "In1.Cu",
      "metric": "reference_copper_area_mm2",
      "before": 771.660769,
      "after": 770.827061,
      "change_mm2": -0.833707
    },
    {
      "case": "case5",
      "layer": "In2.Cu",
      "metric": "reference_copper_area_mm2",
      "before": 597.986826,
      "after": 596.53488,
      "change_mm2": -1.451946
    },
    {
      "case": "case5",
      "pair": [
        "/U2_P",
        "/U2_N"
      ],
      "metric": "differential_skew_excess_mm",
      "before": [
        0.8187750985530766,
        0.8207750985530826
      ],
      "after": [
        2.3457027073365824,
        2.3477027073365884
      ]
    },
    {
      "case": "case5",
      "pair": [
        "/U3TX_P",
        "/U3TX_N"
      ],
      "metric": "differential_skew_excess_mm",
      "before": [
        2.784938805776611,
        2.786938805776628
      ],
      "after": [
        6.047508762995451,
        6.049508762995468
      ]
    },
    {
      "case": "case5",
      "metric": "unrouted",
      "before": 1,
      "after": 2
    },
    {
      "case": "case5",
      "metric": "ground_fill_deficit",
      "before": 0.06140000000000001,
      "after": 0.06220000000000003
    },
    {
      "case": "case10",
      "layer": "B.Cu",
      "metric": "reference_copper_area_mm2",
      "before": 1724.370773,
      "after": 1672.281791,
      "change_mm2": -52.088982
    },
    {
      "case": "case10",
      "layer": "In1.Cu",
      "metric": "reference_copper_area_mm2",
      "before": 1910.7001,
      "after": 1908.032119,
      "change_mm2": -2.667982
    },
    {
      "case": "case10",
      "layer": "In2.Cu",
      "metric": "reference_copper_area_mm2",
      "before": 1521.28915,
      "after": 1507.523622,
      "change_mm2": -13.765527
    }
  ],
  "improvements": [
    {
      "case": "case1",
      "metric": "plated_lands_match_gerbers",
      "before": false,
      "after": true
    },
    {
      "case": "case2",
      "metric": "plated_lands_match_gerbers",
      "before": false,
      "after": true
    },
    {
      "case": "case2",
      "metric": "wirelength_mm",
      "before": 1248.608,
      "after": 1240.953
    },
    {
      "case": "case3",
      "metric": "plated_lands_match_gerbers",
      "before": false,
      "after": true
    },
    {
      "case": "case3",
      "metric": "wirelength_mm",
      "before": 1123.486,
      "after": 1113.652
    },
    {
      "case": "case4",
      "metric": "plated_lands_match_gerbers",
      "before": false,
      "after": true
    },
    {
      "case": "case5",
      "metric": "plated_lands_match_gerbers",
      "before": false,
      "after": true
    },
    {
      "case": "case5",
      "pair": [
        "/M0_P",
        "/M0_N"
      ],
      "metric": "differential_skew_excess_mm",
      "before": [
        2.9302786499210933,
        2.9342786499210733
      ],
      "after": [
        0.37500792872993854,
        0.37900792872991856
      ]
    },
    {
      "case": "case5",
      "pair": [
        "/M1_P",
        "/M1_N"
      ],
      "metric": "differential_skew_excess_mm",
      "before": [
        3.925942972440155,
        3.9299429724401493
      ],
      "after": [
        1.2920538659213066,
        1.2960538659213008
      ]
    },
    {
      "case": "case5",
      "pair": [
        "/M2_P",
        "/M2_N"
      ],
      "metric": "differential_skew_excess_mm",
      "before": [
        2.029659424169469,
        2.033659424169463
      ],
      "after": [
        1.310500543508032,
        1.3145005435080261
      ]
    },
    {
      "case": "case5",
      "pair": [
        "/U2D_P",
        "/U2D_N"
      ],
      "metric": "differential_skew_excess_mm",
      "before": [
        0.9353039241165615,
        0.9353039241165899
      ],
      "after": [
        0.25494115523229083,
        0.25494115523231925
      ]
    },
    {
      "case": "case5",
      "pair": [
        "/U3SRX_P",
        "/U3SRX_N"
      ],
      "metric": "differential_skew_excess_mm",
      "before": [
        2.416332232299882,
        2.418332232299913
      ],
      "after": [
        0.23796665349956853,
        0.2399666534995994
      ]
    },
    {
      "case": "case5",
      "pair": [
        "/U3STX_P",
        "/U3STX_N"
      ],
      "metric": "differential_skew_excess_mm",
      "before": [
        3.941990481741496,
        3.9419904817415388
      ],
      "after": [
        3.889679752861414,
        3.889679752861457
      ]
    },
    {
      "case": "case5",
      "metric": "opens",
      "before": 6,
      "after": 5
    },
    {
      "case": "case10",
      "metric": "plated_lands_match_gerbers",
      "before": false,
      "after": true
    },
    {
      "case": "case10",
      "metric": "wirelength_mm",
      "before": 1618.22,
      "after": 1600.534
    },
    {
      "case": "case11",
      "metric": "plated_lands_match_gerbers",
      "before": false,
      "after": true
    }
  ],
  "invalid": [
    {
      "case": "case4",
      "reason": "candidate evidence errors",
      "details": [
        "Freerouting comparison did not complete: Freerouting process did not finish successfully (rc=-1)"
      ]
    },
    {
      "case": "case5",
      "pair": [
        "/M3_P",
        "/M3_N"
      ],
      "reason": "known differential path evidence unavailable or changed"
    }
  ],
  "full_suite": true,
  "tests_passed": true,
  "policy": "per-case Pareto with a mandatory candidate fabrication land pass; incomplete wire length and cap distance never rewarded; improvement is not engineering acceptance; measured reference copper area must be retained independently on each layer and no new refill priority ties",
  "differential_unknown": [
    {
      "case": "case1",
      "pair": [
        "CAN_H",
        "CAN_L"
      ],
      "max_skew_mm": null,
      "reason": "distinct pair nets and a finite non-negative skew limit are required",
      "reason_code": null
    },
    {
      "case": "case2",
      "pair": [
        "/usb+",
        "/usb-"
      ],
      "max_skew_mm": null,
      "reason": "distinct pair nets and a finite non-negative skew limit are required",
      "reason_code": null
    },
    {
      "case": "case2",
      "pair": [
        "/usb_mcu+",
        "/usb_mcu-"
      ],
      "max_skew_mm": null,
      "reason": "distinct pair nets and a finite non-negative skew limit are required",
      "reason_code": null
    },
    {
      "case": "case10",
      "pair": [
        "/D+",
        "/D-"
      ],
      "max_skew_mm": 0.2,
      "reason": null,
      "reason_code": null
    },
    {
      "case": "case11",
      "pair": [
        "/Ethernet/PHY_RD+",
        "/Ethernet/PHY_RD-"
      ],
      "max_skew_mm": 0.2,
      "reason": null,
      "reason_code": null
    },
    {
      "case": "case11",
      "pair": [
        "/Ethernet/PHY_TD+",
        "/Ethernet/PHY_TD-"
      ],
      "max_skew_mm": 0.2,
      "reason": null,
      "reason_code": null
    }
  ],
  "reference_copper_unknown": [
    {
      "case": "case11",
      "layer": "F.Cu",
      "baseline_status": "UNKNOWN",
      "candidate_status": "MEASURED",
      "issues": [
        "Baseline: Invalid filled polygon 20 for zone 'GND_F_Cu': Self-intersection[7.38370000000001 54.4087]"
      ]
    },
    {
      "case": "case11",
      "layer": "In2.Cu",
      "refill_priority_status": "UNKNOWN",
      "baseline_issues": [
        "POWER_island: expected one exterior with optional cutouts"
      ],
      "candidate_issues": [
        "POWER_island: expected one exterior with optional cutouts"
      ]
    }
  ],
  "preexisting_refill_priority_ties": [
    {
      "case": "case1",
      "layer": "In2.Cu",
      "other_net": "+5V",
      "priority": 0,
      "baseline_overlap_mm2": 380.2148621737404,
      "candidate_overlap_mm2": 380.2148621737404
    },
    {
      "case": "case2",
      "layer": "In2.Cu",
      "other_net": "+5V",
      "priority": 0,
      "baseline_overlap_mm2": 169.09514635170513,
      "candidate_overlap_mm2": 167.74859409831978
    }
  ]
}
```

## 下一步任务

- P0 `case11` [solver] 修复非镀通孔到走线净空（internal_npth_mask_guard_default 0.25mm）（证据 ID `b21c043982a0`）
- P0 `case4` [verification] 审计证据不完整或互相矛盾（证据 ID `60a8170eca06`）
- P0 `case5` [input_blocker] 固定机械接口与制造规则冲突（证据 ID `d1dfd4f44472`）
- P0 `case5` [solver] 修复非镀通孔到走线净空（internal_npth_mask_guard_default 0.25mm）（证据 ID `62b8a7433d2c`）
- P1 `case1` [input_and_solver] 处理装配碰撞并补齐有依据的外壳尺寸（证据 ID `7447e78cdbab`）
- P1 `case10` [input_and_solver] 处理装配碰撞并补齐有依据的外壳尺寸（证据 ID `35cd5fb0478b`）
- P1 `case11` [solver] 按独立 LVS 断开组诊断布线拥塞（证据 ID `0ac2efe62afe`）
- P1 `case11` [input_and_solver] 处理装配碰撞并补齐有依据的外壳尺寸（证据 ID `b822019a7d5b`）
- P1 `case2` [input_and_solver] 处理装配碰撞并补齐有依据的外壳尺寸（证据 ID `87888d43221c`）
- P1 `case2` [solver] 修复非镀通孔到走线净空（internal_npth_mask_guard_default 0.25mm）（证据 ID `4b25a5908ade`）
- P1 `case2` [input_and_solver] 补齐天线几何证据并保证四层净空（证据 ID `5ca6aa3f5fb2`）
- P1 `case3` [input_and_solver] 处理装配碰撞并补齐有依据的外壳尺寸（证据 ID `dba9bda77b30`）
- P1 `case4` [input_and_solver] 处理装配碰撞并补齐有依据的外壳尺寸（证据 ID `9a2d50027ff1`）
- P1 `case5` [solver] 按独立 LVS 断开组诊断布线拥塞（证据 ID `c2e203b23f1d`）
- P1 `case5` [solver] 修复可测量的差分端到端几何长度差（证据 ID `daf1580def09`）
- P1 `case5` [input_and_solver] 处理装配碰撞并补齐有依据的外壳尺寸（证据 ID `383c46192fe7`）
- P2 `case1` [verification] 定位差分端点及路径证据缺口（证据 ID `51fc25cb1487`）
- P2 `case10` [solver] 改进去耦优先级与供电脚局部摆位（证据 ID `cbd4d72e8d19`）
- P2 `case10` [verification] 定位差分端点及路径证据缺口（证据 ID `c54381450e18`）
- P2 `case11` [solver] 改进去耦优先级与供电脚局部摆位（证据 ID `047f4558be6c`）
- P2 `case11` [verification] 定位差分端点及路径证据缺口（证据 ID `7f53993056c7`）
- P2 `case2` [solver] 改进去耦优先级与供电脚局部摆位（证据 ID `9095e413af45`）
- P2 `case2` [verification] 定位差分端点及路径证据缺口（证据 ID `e920cb98faf7`）
- P2 `case4` [solver] 改进去耦优先级与供电脚局部摆位（证据 ID `7adc194e43f7`）
- P2 `case4` [input_and_solver] 检查是否缺少非地供电语义或电气需求（证据 ID `94c403e28d30`）
- P2 `case5` [solver] 改进去耦优先级与供电脚局部摆位（证据 ID `6002e3407c36`）
- P2 `case5` [verification] 定位差分端点及路径证据缺口（证据 ID `9b54ef4f417a`）
- P2 `case5` [solver] 改善地参考完整性（证据 ID `0ee0f830844c`）

所有已解封案例只能用于回归。该流程不读取参考 PCB，不自动修改源代码、输入约束或 DRC 门槛。差分网级铜长差不是端到端时延证明。
