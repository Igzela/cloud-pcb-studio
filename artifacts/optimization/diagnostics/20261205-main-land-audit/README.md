# 七块公开冻结 PCB 制板铜盘复核

独立入口只读取保存的 KiCad 文件和项目求解器 Gerber，按各铜层检查镀通焊盘和过孔的真实图形、坐标与极性。独立核对器不参与求解器候选选择。

活动基线七板的原始 CAM 共缺 1,532 个内层铜盘。对另一批冻结最终板同时做旧版和试验版导出，旧版缺 1,530 个，试验版匹配 5,580 个铜盘。KiCad 9.0.2 原生 Gerber 独立核验也匹配 5,580 个。试验版本只改变两张内层铜图，其余 77 个文件逐字节一致。[逐板测量和源码、输入哈希](replay.json)

Case 3 的旧 CAM 返回退出码 1，修复版返回 0。从修复版取出 In1.Cu 中 J1.1 的闪绘后，只报告该项缺失并返回 1。[旧包](case3-cli-unchanged.json) · [修复包](case3-cli-new.json) · [单项删除](case3-cli-omitted-land.json)

Case 5 的原生 KiCad 对照中，两个壳脚铜盘偏移 0.10 mm，保留原槽。按原生图形生成的项目格式铜图匹配全部 540 项。将同一保存板与原来居中的铜图混用时，每层精确检出该连接器的两处不匹配。[偏移实板对照](case5-offset-lands.json) · [100 项聚焦测试](pytest-release-v2.txt)

七板复跑脚本使用单独的实验导出源码 `df2d824`，从相同保存板分别导出旧、新项目 Gerber 和 KiCad 原生 Gerber。默认发布仅新增独立复核入口。运行方式见 `replay.py --help`。[试验导出源码](https://github.com/Igzela/cloud-pcb-studio/tree/work/pcb-main-land-export-experiment)
