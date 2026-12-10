# 投影 LVS 的地网归属对照

公开 Case 5 的两份实板各运行主线与候选的完整制板审计。候选对地网只加入保存板中网名、网号匹配的 In1 填铜。控制包的旧结果已经正确。补齐内层铜盘后的试验包原本报 GND (101 islands)。复算只移除这条误报，保留 /M3_N 和 /LED0 两处开路。两个审计除投影开路列表以外，归一化 JSON 摘要均完全一致。独立四层 LVS 继续记录实际开路，候选选择和工程门禁使用原有审计字段。[实板复算和报告摘要](replay-summary.json) · [两份实板与工具链记录](https://github.com/Igzela/cloud-pcb-studio/tree/work/pcb-integrated-cam-gate/artifacts/optimization/diagnostics/20261205-main-land-route-comparison)

把两份哈希已核验的归档分别展开成 control/ 和 plated-lands/。分别在主线 f96a270 和待审源码的项目根目录执行，并比较结果。

~~~bash
source scripts/env.sh
PYTHONPATH="$PWD" python <本目录>/replay.py <展开根目录>
~~~
