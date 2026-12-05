# Case 5 固定 USB 接口铜盘样板

从原姿态整板的归档提取保存板和制板文件，按原回执核验 89 个文件。两个固定 USB1 镀通焊盘的局部长轴由 4.00 mm 缩到 3.56 mm，短轴仍为 1.60 mm。两个 1.00 × 2.50 mm 长槽、接口坐标和角度均原样保留。将两处长度还原后，解析后的整份 KiCad 文件与原件一致。四层铜图及两面阻焊各仅改变对应的两次闪绘。其他 CAM 文件逐字节一致。

| 独立核验 | 结果 |
| --- | --- |
| 四层 Gerber 最小铜边距 | 各层从 0.300 mm 到 0.500 mm |
| 两个目标长槽的最小环宽 | 各铜层均为 0.300 mm |
| 全板外层环宽验收 | 最小 0.109747 mm |
| 镀通铜盘 | 540/540 匹配 |
| 钻孔 | PTH 135/135，NPTH 4/4，钻孔文件字节不变 |
| 其他铜面影响 | 四层无新增铜，也没有目标铜盘范围外的铜损失 |
| 独立 LVS、差分、参考地铜 | 零开路、零短路、零非热焊盘内过孔。九组差分测量未变，7 组通过、2 组超限。四层参考地铜的增加与减少面积均为 0 |
| 其他实测 | 最小走线宽度通过，两面丝印与阻焊无新增重叠 |

将缩短后的保存板和原铜图混用时，独立检查在四个铜层各检出恰好两个缺失铜盘，均为预期修改的目标焊盘。样板仍有 52 个未核验的器件外壳。供应商铜盘规格和装配适用性尚待核实。

## 重放

在项目根目录以本目录的实际位置配置 diagnostic。源归档来自提交 ead5089。原回执及板和制板文件的摘要随样板保存。

~~~bash
source scripts/env.sh
diagnostic=artifacts/optimization/diagnostics/20261205-case5-usb-land
source_archive=artifacts/optimization/diagnostics/20261203-case5-placement-routing
scratch=$(mktemp -d)
mkdir "$scratch/original"
git show "ead5089:$source_archive/original-boards-and-audit.tar.gz" > "$scratch/original.tar.gz"
expected=$(git show "ead5089:$source_archive/original-boards-and-audit.tar.gz.sha256")
printf '%s  %s\n' "$expected" "$scratch/original.tar.gz" | sha256sum -c -
tar -xzf "$scratch/original.tar.gz" -C "$scratch/original"
PYTHONPATH="$PWD" python "$diagnostic/replay.py" "$scratch/original" \
  "$diagnostic/original-receipt.json" "$scratch/candidate"
source scripts/env.sh
PYTHONPATH="$PWD" python "$diagnostic/verify-stale-art.py" "$scratch/original" \
  "$diagnostic/original-receipt.json" "$scratch/candidate"
~~~

[保存板复查](receipt.json) · [旧铜图负向对照](stale-art-control.json) · [样板与原生 CAM 产物](prototype-and-cam.tar.gz)

## KiCad 原生制板对照

KiCad 9.0.2 另外导出了两块保存板的四张铜图和板框。各层仍实测 0.300 mm → 0.500 mm。每层只有两个目标长圆闪绘改变，其他铜图对象完全一致，铜损失范围均落在这两处焊盘内。底层铜面并集减少 1.3728 mm²，其余三层各减少 1.408 mm²。

展开归档后，用 `sha256sum -c native-gerbers.sha256` 校验清单，再用 `python verify-native-plots.py <展开目录>` 从图形重测。[KiCad 铜图和板框](native-gerbers.tar.gz) · [逐层测量及图纸哈希](native-plot-replay.json)
