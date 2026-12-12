# Case 5 双极局部走线筛查与保存板验证

从已归档的 Case 5 零开路 USB 焊盘样板恢复板和制板数据，并在 KiCad 9.0.2 下重读保存板。搜索保留 B.Cu 两极的原过孔、非目标网络、填铜及 0.18 mm 局部净距门槛。新增中心线还需落在 In2.Cu 的 GND 填铜内缩 0.10 mm 后的投影内。[固定板的原报告](../20261205-case5-usb-land/README.md) · [参考投影方法](../20261205-case5-reference-projection/README.md)

共检查 70,870 个正极局部绕线图形，其中 90 个满足局部覆盖，按位置聚类后保留 26 个。负极有 160 个缩短方案，其中四个通过固定铜避让并分别新增 0.959–1.917 mm 的参考面投影缺口。有限筛查的 74 个可行组合都保留原负极，保存板只在正极的两条原线段各加入一个绕线。组合限三处绕线，候选形状为梯形或倒角 U 形。[筛查样本、负例及坐标](joint-screen.json)

| 保存板独立测量 | 原 USB 样板 | 双绕线板 |
| --- | ---: | ---: |
| `/U2_P` 与 `/U2_N` 端到端偏斜 | 3.469499 mm | 3.138095 mm，仍超过 0.20 mm |
| `/U2_P` 在 B.Cu 的路径长度 | 10.410347 mm | 10.741751 mm |
| 贴邻 In2.Cu 的未覆盖长度 | 4.555407 mm | 4.555407 mm |
| 各层最小铜到板边距离 | 0.500 mm | 0.500 mm |
| LVS 开路、短路、过孔入焊盘 | 0、0、0 | 0、0、0 |

两处局部最小净距分别为 0.184068 mm 和 0.206200 mm，线宽检查通过。保存板仍与原 PTH 135 孔、NPTH 4 孔的已校验钻孔文件匹配。填铜及其余 17 条差分路径的投影保持原样。52 个器件装配包络仍缺证据，连续投影属于几何测量，回流电流和差分阻抗尚待验证。[独立复查回执](review.json) · [保存板和两套 KiCad 铜图](boards-and-native-artwork.tar.gz)

固定负极 B.Cu 的两处原过孔时，负极即使用无障碍直线也最多缩短 1.730453 mm，正极至少仍需增加 1.539047 mm。若严格限制为轴向或 45° 走线，正极至少需增加 2.049640 mm。计入坐标舍入后的三处已筛查小绕线上界为 0.498005 mm，即使搭配任意角度的理想负极直线，偏斜至少 1.241041 mm。后续达到 0.20 mm 需要扩大搜索范围，例如联合调整过孔或跨层路径，再独立复测净距和参考铜。[几何界计算](fixed-via-bounds.json)

## 重放

从 `verifier-revision.txt` 指定的源码和相同工具链复跑。将 `diagnostics` 指向含已归档输入的 `artifacts/optimization/diagnostics` 目录，将 `bundle` 指向本文档所在目录，两者均为绝对路径。从项目根目录运行下列命令。

~~~bash
(cd "$diagnostics" && sha256sum --strict -c "$bundle/frozen-inputs.sha256")
scratch=$(mktemp -d)
mkdir "$scratch/original" "$scratch/usb"
original="$diagnostics/20261203-case5-placement-routing"
usb="$diagnostics/20261205-case5-usb-land"
diff="$diagnostics/20261205-case5-usb-differential"
coverage="$diagnostics/20261205-case5-reference-projection"
tar -xzf "$original/original-boards-and-audit.tar.gz" -C "$scratch/original"
tar -xzf "$usb/prototype-and-cam.tar.gz" -C "$scratch/usb"
(cd "$scratch/original" && sha256sum --strict -c "$original/original-files.sha256")
(cd "$scratch/usb" && sha256sum --strict -c "$usb/prototype-files.sha256")
source scripts/env.sh
PYTHONPATH="$PWD" python "$bundle/replay_joint.py" "$scratch/original" "$scratch/usb" \
  "$usb/receipt.json" "$diff" "$coverage" "$bundle/joint-screen.json" "$scratch/result"
source scripts/env.sh
python "$bundle/derive_bounds.py" "$bundle/joint-screen.json" > "$scratch/bounds.json"
cmp "$scratch/bounds.json" "$bundle/fixed-via-bounds.json"
~~~

`joint_screen.py` 支持重新生成筛查 JSON，参数依次为原姿态目录、USB 样板 PCB、USB 样板回执、差分诊断目录、参考覆盖目录和输出文件。保存板的 SHA-256 位于回执中，KiCad 铜图的导出时间与复跑路径可不同。
