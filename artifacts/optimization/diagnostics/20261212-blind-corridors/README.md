# 双折线通道的预布线诊断

仅读取公开基线的 board_unrouted.kicad_pcb 和 effective_spec.json，保留既有线孔。枚举同面、两端、中心距不超过 6 mm、无既有线孔的非声明差分网。比较先横或先纵、经过一段 45 度斜线的单调路径，按 0.025 mm 枚举斜线轴向长度并包含最大值。使用 0.16 和 0.10 mm 两种试验线宽，异网铜距 0.20 mm。仅试放 0.16 mm 下没有单拐候选且存在双拐候选的网，按最短、间距最大、坐标顺序固定选择。

[筛查](screen.json)识别 Case 1、4、5 各一条。[另存重读](verified.json)三条均闭合，七板均未新增开路、短路或过孔压焊盘，原有待布网络仍然存在。[带孔距和网格裕量复查](clearance.json)三条直连均不符合条件，选定双折线均满足试验条件。0.20 mm 时依次有 24、43、67 条候选，0.22 mm 时为 22、41、0。此处未加入外部禁布区，固定试验值不能代替实际网络规则。未进行全板重布、制板或基线晋升。

从主线 eee7e01 执行，d 为本归档绝对路径，run 为活动基线目录。后两个脚本读取已归档的 screen.json 并核对输入。

```bash
export PYTHONPATH="$PWD:${PYTHONPATH:-}"
source scripts/env.sh
python "$d/screen.py" "$run"/case{1,2,3,4,5,10,11}
source scripts/env.sh
python "$d/verify.py" "$run"
source scripts/env.sh
python "$d/clearance.py" "$run"
```

## 网类和原生导入

[网类复核](seed.json)从未布线板的实际位置重建规则，在原 DSN 中核对类名、线宽、间距和允许层。三条候选均为 DEFAULT，宽 0.16 mm，原始类间距分别为 0.13、0.13、0.125 mm。采用现有孔和禁布区检查，纳入 4、5、0 个禁布区，按既有下限及额外 0.20 mm 下限分别验证，三个选中路径均可容纳。不能推断阻抗或电流能力。Case 5 没有候选满足额外 0.22 mm 试验。

用合成 SES 作为坐标转换输入，通过 prepare_protected_seed 生成只增加一条固定折线的 DSN。逐点核对 0.1 µm 格点、层、宽、网络和 fix 标记，拒绝重复添加。合成输入没有冒充路由结果。原生 FastRoute 0.1.14 二进制 SHA-256 为 a4efebd6bfbb6614c9bac0535441dd65983d1a8e2cb3e00ebcf3ce90f2757d9f。两组都忽略全部网络类别，日志显示无新布线。真实输出及报告见 [归档](native.tar.gz)。

[往返结果](roundtrip.json)中 Case 1、4、5 原生未连接条数分别由 82、247、98 降至 81、246、97。只有目标网消失。间距明细不变，Case 4 保留两条既有违规。三块板均提示一个盘内端点被路由器接到中心，不能宣称内部路径逐点不变。每对原生 SES 逐字节相等，不含固定铜。用原始底板和带固定线底板分别导入对应 SES，另存重读后开路网数分别为 37→36、98→97、43→42。两套计数口径不同。初次临时回写遗漏新线段标识，KiUtils 无法重读；补充确定性 UUID 后使用相同的原生输出复核。默认生成器不变。

```bash
out=$(mktemp -d)
source scripts/env.sh
PYTHONPATH="$PWD:${PYTHONPATH:-}" python "$d/seed.py" "$run"
bash "$d/import_only.sh" "$run" "$out" "$PWD/bin/fastroute"
source scripts/env.sh
PYTHONPATH="$PWD:${PYTHONPATH:-}" python "$d/check_import.py" "$run" "$out"
```
