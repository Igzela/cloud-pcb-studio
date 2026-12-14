# 七板回归归档复核

`round-pointer.json` 保存完成时的轮次指针。`integrity-receipt.json` 记录全部 440 个逐板文件的复核结果和逐板铜盘证据。执行时使用 PR #24 的哈希绑定逻辑。归档保留审计时的绝对文件路径，复核时把该轮次所在仓库放在原路径 `/workspace/cloud-pcb-studio`。

在哈希绑定分支的仓库根目录执行：

```bash
source scripts/env.sh
checkout=/workspace/cloud-pcb-studio
evidence="$checkout/artifacts/optimization/diagnostics/20261202-completed-cam-round"
PYTHONPATH="$PWD" python "$evidence/verify-round.py" \
  "$checkout" artifacts/optimization/runs/20261202T015124954249Z-integrated-cam-lands-completion \
  "$evidence/round-pointer.json" da12311a51925a16844526cc36ee72197ce71b21
```
