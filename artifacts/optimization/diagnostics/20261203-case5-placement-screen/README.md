# Case 5 输出去耦电容的同面摆位筛选

从活动板独立开路记录中选择目标，再用 `local_output_decoupler_targets` 确认它由一个同面的两端去耦电容和唯一的 `power_out` 引脚组成。固定其他 51 个器件、原接地过孔和板边接口。在原电容中心 2 mm 范围内，以 0.25 mm 网格搜索同面四种旋转。使用 0.28 mm 体廓余量和四层板规则的 0.5 mm 铜边距。投影中的异网铜距至少 0.151 mm，走线宽度为 0.16 mm，原接地线宽为 0.22 mm。每个候选评估同层短链路和到原通孔的接地支路。

| 保留的铜 | 通过上述几何检查的摆位 | 接地支路不长于原 0.850 mm |
| --- | ---: | ---: |
| 已布整板其余铜 | 0 | 0 |
| 已布整板受保护和接地铜 | 0 | 0 |
| 正式布线前的冻结接地铜 | 208 | 36 |

检查了 788 个姿态，其中 340 个因体廓间距剔除。最短原引脚逃逸在原整板上受邻接 VDD5 过孔和两根线阻挡。过孔边缘离中心线最近只有 0.078016 mm，筛选需要 0.231 mm。预布线对照在原姿态恢复已归档的 4.148906 mm 同层去耦走线，中心线与旧记录的最大偏差 0.0005 mm。

| 预布线姿态 | 信号线 mm | 接地支路 mm | 几何最小铜距 mm |
| --- | ---: | ---: | ---: |
| 原姿态 | 4.148906 | 0.850000 | 0.189408 |
| 保持中心，旋转到 270° | 3.851326 | 0.649661 | 0.189408 |
| 移动 0.25 mm，旋转到 270° | 3.642331 | 0.802420 | 0.220000 |

这些是摆位和几何走廊的筛选，尚未重布线或从新保存板复测，不表示已经闭合或保住参考面。下一轮将原姿态、只旋转、旋转加位移作为三组独立对照，保留原接地过孔和其他器件，复测逐层参考铜、独立 LVS、实际铜距、制造文件、受保护网络和已测量差分路径。若必须保持旧受保护走线几何，先排除本次摆位搜索范围，另行比较局部走线或过孔位置。

在仓库根目录运行，输出路径须为新文件。脚本校验冻结清单及五份输入，并核验历史预布线证据。两次重放得到相同的 JSON。把预期清单 SHA-256 改成全零会报错，且不会生成输出。

```bash
source scripts/env.sh
diagnostic=/path/to/case5-placement-screen
active=artifacts/optimization/runs/20261122T134458373666Z-exact-geometry-and-micro-escape/case5
history=artifacts/optimization/runs/20261126T012118417153Z-local-output-preroute
PYTHONPATH="$PWD" PYTHONDONTWRITEBYTECODE=1 nice -n 19 python "$diagnostic/placement_screen.py" \
  "$active" "$history" .run/case5-placement-replay.json \
  --expect-manifest-sha256 7309e96543ef15e2d5c2fa1afe3e53f37665e7d9bbe80f76fa3940542f46c418
cmp "$diagnostic/verified-result.json" .run/case5-placement-replay.json
```
