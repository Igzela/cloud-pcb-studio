# FastRoute 内部时限与进程超时证据

FastRoute 进程可在自己达到时限后保存最好结果并返回 0。进程包装器的 timed_out 表示外部截止。新的进程记录写入可识别的迭代报告数量、最后已报告的迭代，以及内部限时告警和告警前报告的迭代数。原始日志继续保存，未知格式没有推断的统计。

四份公开 Case 5 日志逐文件核对后复跑。控制臂在两次 110 秒内部限时前分别报告 24 和 16 个 pass，试验臂分别报告 12 和 10 个。四份日志在告警后各多报告了一个 pass，进程包装器均没有超时。此统计来自日志事件，板级门禁仍独立判断。

[原始日志所在实板包](https://github.com/Igzela/cloud-pcb-studio/tree/work/pcb-integrated-cam-gate/artifacts/optimization/diagnostics/20261205-main-land-route-comparison) · [实际统计及文件哈希](case5-replay.json) · [51 项聚焦测试](pytest.txt)

将两组原始日志分别解包到 control/ 和 plated-lands/。从项目根目录加载环境，运行：

~~~bash
source scripts/env.sh
PYTHONPATH="$PWD" python <本目录>/replay.py <两组日志展开根目录>
~~~
