# Case 3 固定候选数对照

从完整七板轮次的密集区归档读取同一份 DSN，对照关闭优化和仅运行一遍、最多 96 个候选。两种配置均使用板内计数和两个路由线程，分别在默认 CPU 亲和性与 CPU 0 亲和性执行。FastRoute 与输入的 SHA-256 从冻结证据核验。引擎上限 145 秒，调用进程上限 160 秒。四次实际退出码均为零，均未触及时限。

| 配置 | 默认与单核的 SES | 原始线长 mm | 未布通 | 原生间距违规 |
| --- | --- | ---: | ---: | ---: |
| 关闭优化 | 逐字节相同 | 1122.4520 | 0 | 0 |
| 一遍、96 个候选 | 逐字节相同 | 1111.1508 | 0 | 0 |

两次有界优化均完成了 96 个候选。这个对照覆盖一份真实布线输入和两种 CPU 亲和性。真实保存板、覆铜、独立连通性与制板证据单独复查。

从仓库根目录执行。第三个参数须为父目录已存在的新输出路径。

```bash
d=artifacts/optimization/diagnostics/20261202-case3-count-budget
bash "$d/route-control.sh" bounded-items default .run/case3-bounded-default
bash "$d/route-control.sh" bounded-items one-cpu .run/case3-bounded-one-cpu
```
