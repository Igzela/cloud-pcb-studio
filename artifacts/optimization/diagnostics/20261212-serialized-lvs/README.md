# 序列化板电气复核

[PR #51](https://github.com/Igzela/cloud-pcb-studio/pull/51) 已合入主线 eee7e01。优化复核读取完整声明与板文件时，先核对端子和网络编号，再独立计算开路、短路、过孔压焊盘。忽略遍历顺序和连通分量编号，保留端子分组和重复次数。报告明细矛盾会阻止晋升，不接受未知铜网编号。

[改前](before.json)在 46004cc 上仅对 Case 5 运行。板文件保持不变，在内存副本删除开路记录并更改对应门，旧版接受了零开路，其他失败门仍然存在。[改后](after.json)七板原件和同一错误声明均已复核。原件无矛盾，错误声明被拒绝，重新测得 1 处开路。合成板另验证保留焊盘而把走线换到另一合法网络时产生开路与短路、错误网号、同数量错误明细和过孔压焊盘。68 项流程测试、本地 446 项全套测试通过，耗时分别 6.83 和 109.49 秒。[PR CI](https://github.com/Igzela/cloud-pcb-studio/actions/runs/48963408323) 通过。复核范围限于现有几何模型，不验证电流能力或生产板品质。

在含测试输入的仓库根目录，d 指向本目录，run 为活动基线目录。旧版参数只用 case5。

```bash
source scripts/env.sh
PYTHONPATH="$PWD:${PYTHONPATH:-}" python "$d/replay.py" "$run" case1 case2 case3 case4 case5 case10 case11
```
