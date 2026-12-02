# Case 10 固定候选数对照

两次执行固定 DSN 和差分调长输入，每次最多一遍、96 个候选。核验了 DSN、调长文件和 FastRoute 的 SHA-256。默认 CPU 亲和性和固定 CPU 0 的两次输出逐字节相同，用时分别为 54.226 和 53.052 秒，均正常退出且未触及时限。

固定候选数的原始 SES 仍有三处未布通和四处原生间距违规，四处均由原生工具标为既有且无法修复。与同一轮的 110 秒密集区候选相比，原始测量线长从 1610.2607 降至 1588.6675 mm，过孔从 115 增至 121。双方都未完全布通。整板集成使用的直接修补和真实焊盘几何回放尚未用于本对照，因此这组数字仅描述原始 SES。[测量清单](matrix.json)

从仓库根目录执行。参数为 CPU 亲和性和新输出目录。

```bash
d=artifacts/optimization/diagnostics/20261202-case10-count-budget
bash "$d/route-control.sh" default .run/case10-bounded-default
bash "$d/route-control.sh" one-cpu .run/case10-bounded-one-cpu
```
