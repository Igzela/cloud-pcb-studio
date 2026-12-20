# 铜图严格解析复用

保存的 Case 1 制造包首遍严格解析四层用时约 24.23 CPU 秒。独立复查耗时 22.21 CPU 秒，同次求解中复用已通过的严格解析结果后，第二次复查耗时 1.10 CPU 秒。两份报告逐字段相同，均匹配 488 项镀通铜盘。该对照仅覆盖一个真实制造包的第二次复查。

39 项聚焦测试通过，涵盖内容变化、漏盘和非法光圈。优化器和独立命令仍各自重新读取并严格验证铜图。

从此分支的完整仓库根目录复跑：

```bash
source scripts/env.sh
PYTHONPATH="$PWD" python artifacts/optimization/diagnostics/20261202-copper-parser-reuse/benchmark.py \
  artifacts/optimization/runs/20261202T015124954249Z-integrated-cam-lands-completion/case1
```
