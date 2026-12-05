# 内层铜盘导出对布线选择的 Case 5 实测

原生覆铜主线 `0a05ff96b652adcfae841bf46866ed184bd8a090` 和内层铜盘试验导出 `df2d824dc8b64f7afe0760448aa1fe3d54bcbede` 对同一公开 Case 5 输入运行 `--dense-escape-repair`。沿用本轮冻结工具，按顺序运行，对单板分别设置 900 秒上限。此轮用于判断旧、新导出参与候选比较后的影响。真实求解的排名、超时、最终板和独立复核是该结论的依据。

按 `input-digests.txt` 核对两个 worktree 的路由器及 `benchmark_case/blind_spec_case5.json`。把 Case 5 复制为输出根目录的 `case5.json`。每份 worktree 先准备项目的依赖和 `bin` 工具，运行 `bash run-leg.sh <worktree> <control 或 plated-lands> <精确提交> <绝对输出根目录>`。脚本复查源码、工具链及输入前后哈希，保存独立审计和实际浏览器检查。工作树与工具链须能运行项目既有入口。

主线对照已进入密集候选路由。后台父进程退出后，原求解子进程仍在持久目录运行，由另一会话等待保存板和最终标准输出，随后重新审核。原父进程退出码不可回收。恢复输出若完整且独立核验通过，将作为单板诊断记录。[对照代码](https://github.com/Igzela/cloud-pcb-studio/tree/0a05ff96b652adcfae841bf46866ed184bd8a090) · [试验导出](https://github.com/Igzela/cloud-pcb-studio/tree/work/pcb-main-land-export-experiment)

另一份同板导出对照已经确认旧投影 LVS 把内层信号铜盘算作 GND，产生 99 个虚假孤岛。试验修正从保存板只读取属于 GND 的覆铜，保留实际供电网的开路报告。[诊断修正](https://github.com/Igzela/cloud-pcb-studio/tree/work/pcb-main-land-projected-lvs)
