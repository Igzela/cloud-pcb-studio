# Case 5 内层地铜分片与实际断裂

局部退让板有一处新增的 In1 孤铜告警。退让切出的保存分片面积 6.48134 mm²，内部没有直接接地过孔。该片与右侧含接地孔的同网铜片共边 7.0502 mm。保留原孔位、线和其它覆铜，合并这两个分片后仅写入一个有效、无孔的简单轮廓。

- 两种序列化的四层原生 Gerber 按网络比较，含 GND 的对称差面积均为 0 mm²。独立保存板检查零开路、零短路、零过孔压盘。947 个其它网走线和过孔保持原样。
- 原板、局部退让板、合并分片板依次有 97、98、97 条 KiCad 孤铜告警。对应 DRC 总数为 1045、1046、1045。原板和合并分片板共有 1037 条逐项相同，各余 8 条不同的净距记录。保留 [DRC 明细](comparison.json)。全板仍存在违规，未晋升。
- 新的保存面比较器在最初未清理的顶层发现一个区域分裂成三块，最小片 0.01458009 mm²，清理后 9 个区域恢复。两者 In1 覆铜并集均为一个区域。该比较器只测量单层覆铜，不能替代钻后接地或信号完整性测试。[分裂测量](first.json) · [清理后测量](cleaned.json)

本实验固定选择这块板的已定位分片。要将该方案应用到通用生成器，需要对合并后的孔洞、真实断裂、细铜颈和 KiCad 保存精度做单独验证。

从项目根目录复查，在空目录解包[上一轮输入](../20261211-case5-local-ground/native.tar.gz)并保留其原生输出。以下变量分别指本目录、上一轮目录。

```bash
d=$(mktemp -d)
tar xzf "$previous/native.tar.gz" -C "$d"
mv "$d/candidate-gerber" "$d/before"
cp "$previous"/*.py "$d/"
cp "$here/cut.py" "$here/compare_artwork.py" "$d/"
bash "$previous/replay.sh" "$d"
source scripts/env.sh
PYTHONPATH=. python "$d/compare_artwork.py" "$d/before" "$d/candidate-gerber"
```

[原生板及制板证据](connected.tar.gz) · [铜图差异](planar-delta.json) · [独立验收](native.json)
