# 系统架构

## 窗口与共享输入

`main.py` 是 Tkinter 入口并实现端口裁剪。`app_host.py` 负责 Windows 会话内单实例、主窗口和三页的生命周期。`windows_files.py` 封装系统文件选择器，`window_ui.py` 提供转换页和共用界面组件。三个页面独立持有输入及任务状态，共用 `snp_scan.py` 读取抬头并按需核验首频点。Cadence 主表行序对应矩阵位置，辅助端口表和差分引用不增加端口数。`port_names.py` 负责 Ansys 名称转换和排序字段提取。

## 本地写入

转换页将扫描结果交给 `port_conversion.py`，按文件保存预览和草稿。默认原样复制数据段，单文件首频点核验与数据注释清理各有独立开关。确认后逐个写同目录临时文件，回读目标主表，核验源身份和链接状态后替换。批次中途失败时已完成的替换保留。裁剪页保存关键词 CSV 时也先写同目录临时文件，同步后替换。

## Cadence 执行

裁剪页按输入文件和关键词组生成调用序列。`reorder.py` 保存每个文件的端口排列，通过 `SingleMode` 向 Cadence 提交完整端口名。启动器预检输入、结果、缓存和清理目标的路径冲突。`runtime_jobs.py` 负责读取调度、进程启动和认证回环连接。Cadence 通过 `-py` 加载 `cadence_bootstrap.py`，接收内存中的任务代码，在外部进程内调用 `curvedb` 并回传状态。

每个会话依次处理文件。源文件及相关网络关闭后，按本次结果的写入状态清理对应 `.ckt`。日志区分调用返回、任务完成和进程退出。停止等待只断开监控，执行端写入保护持续到任务释放。

## 发布边界

`main.spec` 配置 PyInstaller 无控制台、禁用 UPX 的目录版。`cadence_bootstrap.py` 必须作为真实文件随包提供，供外部 Cadence 加载。`assets/portcut.ico` 供窗口与 EXE 使用，标志原图为 `assets/portcut.svg`。运行环境、构建依赖和用户操作分别见 `requirements.txt`、`requirements-build.txt` 和[使用手册](README.md)。
