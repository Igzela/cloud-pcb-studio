# 差分端子铜盘的替代几何路径

独立复核保留走线中心线偏斜，在常规矩形 SMD 铜盘中记录确实存在的另一条同层几何路径。替代路线能跨过既有阈值时，原本的名义通过改为 UNKNOWN。候选晋升禁止以开路、线长等其他改善抵消这种已知歧义。

使用七块活动基线及另外一块 Case 5 零开路诊断板复验。输入哈希和原中心线值均核对一致。七块活动基线的差分状态无变化。诊断板两组差分从 PASS 变为 UNKNOWN。原生 KiCad 顶层铜图验证了两处对应的连续铜路径，复查未测量电气延迟。[原生铜图和几何重放](https://github.com/Igzela/cloud-pcb-studio/tree/work/pcb-integrated-cam-gate/artifacts/optimization/diagnostics/20261210-terminal-pad-bypass) · [七板与诊断板结果](guard-replay.json) · [100 项定向测试](guard-pytest.txt)
