# Case 5 差分绕线被端子铜盘直接连通的证据

沿冻结保存板的差分中心线从两端查找同层的最后一个端子铜接触点。在已保存的端子铜内量一条从起点到该接触点的直线，把绕线路径与这条直线分别保留为几何证据。合成路径的原前缀为 6 mm，直接经过铜盘只需 2 mm。实测覆盖七块活动基线及 Case 5 零开路原姿态样板。

| Case 5 零开路样板 | 原走线中心线偏斜 | 采用已证实的端子铜内直线路径时的几何差 |
| --- | ---: | ---: |
| /U3SRX_P/N | 0.100027 mm | 2.526980 mm |
| /U3STX_P/N | 0.099658 mm | 0.292732 mm |
| /U2D_P/N | 2.941910 mm | 3.777673 mm |

KiCad 9.0.2 原生顶层 Gerber 的独立闪绘复查确认，四条记录的替代线均完整落在对应 USB 铜盘内部。USB1-9 的绕线前缀为 2.995561 mm，而盘内直接连接为 0.568608 mm。当前几何量测不反映宽铜盘中的实际电流和传播路径，后续布线补偿应避开端子铜内已有直接通路。表中替代路径用于定位几何歧义，传播时延仍需独立仿真或测量。

[全部实板测量和源哈希](measurement.json) · [原生闪绘及端点复核](native-pad-replay.json) · [原生顶层铜图](native-f-copper.gtl.gz) · [零开路保存板证据](../20261203-case5-placement-routing/README.md)

在原始项目根目录加载环境，用逗号分隔每个标签、保存板路径和有效规格路径。重复参数可检查多块板。解压原生铜图后用第二条命令核对铜盘范围。

~~~bash
source scripts/env.sh
PYTHONPATH="$PWD" python <此目录>/measure.py case5-zero-open,<保存板>,<有效规格>
source scripts/env.sh
PYTHONPATH="$PWD" python <此目录>/native-pad-replay.py <测量JSON> <原生铜图>
~~~
