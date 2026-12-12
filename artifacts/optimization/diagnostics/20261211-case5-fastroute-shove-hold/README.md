# Case 5 差分预布线的可推动锁定

比较 [同一首轮 DSN 的默认锁定八轮运行](../20261211-case5-primary-count/README.md) 与上游 `FASTROUTE_PAIR_HOLD=shove`。两组均使用八轮上限、串行、单起点、Count 模式、160 秒内部上限和 180 秒外部上限。

| 实测 | 默认锁定 | 可推动锁定 |
| --- | ---: | ---: |
| 锁定阶段记录的轮数 | 8 | 2 |
| 释放阶段记录的轮数 | 8 | 0 |
| 内部限时 | 未触发 | 160 秒 |
| 最终路由器未完成连接 | 12 | 31 |
| 保存板独立 LVS 开路网络 | 12 | 22 |
| 保存板独立 LVS 短路 | 0 | 0 |
| 退出码 | 0 | 0 |

可推动组在锁定阶段触及内部限时，日志没有释放阶段记录。两次运行的主机负荷未严格同步。这个结果保留作负例。两组的未覆铜保存板均未达到连通要求，活动基线继续使用原参数。[上游开关定义](https://github.com/parisxmas/fastroute/blob/19c3b75322da6a0dc2f87a616fc0afe34a98f07e/crates/fastroute/src/main.rs#L625) · [出入结果及逐网变化](comparison.json) · [独立保存板报告](independent-board.json)

从冻结提交 `0b607bc75c91ecaf24c372f5f27ae313e8ef3df9` 的仓库根目录执行 `bash run.sh <新诊断目录> <首轮 DSN 归档目录> <FastRoute 绝对路径>`。脚本核对工具、冻结输入和源码。独立审计复用首轮对照中的 `review_sessions.py`，参数取同一准备板的 `prepared/` 以及本目录 `pass-8/`。
