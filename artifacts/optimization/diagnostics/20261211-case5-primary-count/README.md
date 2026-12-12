# Case 5 首轮耦合布线次数对照

从 [原制板对照](../20261205-main-land-route-comparison/README.md) 保留的 Case 5 规格和主线已合入的首份 DSN 归档代码生成新输入。准备过程在首次 FastRoute 进程启动前结束。输入收据和真实命令参数见 `prepared/fastroute_initial_input.json`、`prepared-command.json`。有效规格和差分规则的摘要与该历史对照一致，首次 DSN 字节来自本轮准备。工具仍是 FastRoute 0.1.14。

按事前记录分别测试上限 8 和 18。两组都串行、单起点、采用 Count 模式，禁用优化器和阶段墙钟限制，同时保留整体 160 秒内部上限及 180 秒外部上限。

| 项目 | 上限 8 | 上限 18 |
| --- | ---: | ---: |
| 差分图元锁定时记录的 pass | 8 | 17 |
| 释放差分图元后记录的 pass | 8 | 1 |
| 差分图元释放时剩余的路由器连接 | 20 | 16 |
| 最终路由器未完成连接 | 12 | 18 |
| 未覆铜保存板独立 LVS 开路网络 | 12 | 15 |
| 独立 LVS 短路、过孔压盘 | 0 / 0 | 0 / 0 |
| 整体内部限时告警 | 无 | 160 秒 |
| 进程退出码 | 0 | 0 |

锁定阶段的前 8 轮具有相同分数、未完成连接、违规数量、完成数量、失败数量和拆线数量。释放阶段从不同的铜状态开跑。上限 18 的运行在释放之后的第一轮触及整体内部时限，结果的开路和独立差分检查退步，拒绝用于基线。下一轮应将两阶段工作量分开观察。干预前需要确认上游是否提供独立预算选项；保留同一个进程的原始阶段证据。

上游固定源码确认两次布线共用设置与停止信号，整体计时在锁定差分前启动，释放后也生效。上限 18 的锁定阶段第 17 轮后日志触发慢轮停滞判定；释放阶段触及整体上限后，程序还跳过后续差分耦合和调长。当前 CLI 没有单独为释放阶段设 pass 上限的参数。后续应先验证阶段预算或阶段回退机制，整个过程仍由同一外部超时约束。[上游固定源码](https://github.com/parisxmas/fastroute/blob/19c3b75322da6a0dc2f87a616fc0afe34a98f07e/crates/fastroute/src/main.rs#L576) · [运行迭代停止判据](https://github.com/parisxmas/fastroute/blob/19c3b75322da6a0dc2f87a616fc0afe34a98f07e/crates/fr-engine/src/pipeline/autorouter.rs#L1079)

独立比较通过同一未布线 PCB 导入两份 SES，写盘重读后测量连通性、过孔与差分。此处未重灌覆铜，未执行制造或 SI 验收。[逐轮统计](comparison.json) · [独立保存板测量](independent-boards.json) · [固定检查条件](test-plan.md)

使用冻结提交 `0b607bc75c91ecaf24c372f5f27ae313e8ef3df9` 的仓库，从其根目录复查已保存证据。

```bash
evidence=<归档目录的绝对路径>
(cd "$evidence" && sha256sum -c SHA256SUMS)
source scripts/env.sh
PYTHONPATH=. python "$evidence/extract.py" "$evidence"
source scripts/env.sh
PYTHONPATH=. python "$evidence/review_sessions.py" "$evidence"
```

`run.sh` 可将已冻结输入复制到全新目录后按相同参数重放。诊断不更改默认运行参数。
