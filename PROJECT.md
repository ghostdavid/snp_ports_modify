# 项目记忆

## 项目概况与现状

- 正式中文名为用户指定的“S参数端口批处理 for Cadence Sigrity”，英文名为用户指定的 `snp_ports_modify`。当前版本 v3.3.0，是 Windows Tkinter 启动器：按界面设置生成代码交给 Cadence 执行，不在本地计算 S 参数，不落盘任务脚本。
- 按用户要求交付完整目录版，目标入口为 `dist/snp_ports_modify-v3.3.0/snp_ports_modify-v3.3.0.exe`；必须一同分发 `_internal/`。正式配置为 Windows 目录版、GUI 无控制台、禁用 UPX、未签名。v3.3.0 功能说明按源码静态核对；已在 Windows 11 以 Python 3.14.5、PyInstaller 6.22.3 正式构建，核对了同名目录、EXE、包内图标与 Cadence 入口文件。转换页截图尚未按新控件重截和目检。未运行测试、启动发布版或执行 Cadence 任务。

## 资料与文件地图

- `main.py`：主窗口、关键词、输入检查、Cadence 命令与整批路径预检。`app_host.py` 管理当前 Windows 会话内的单实例、主窗口和三个独立页面。
- `runtime_jobs.py`：进程启动、任务状态、文件读取调度和认证回环连接；`cadence_bootstrap.py` 是包内必须存在的真实文件，由 Cadence 通过 `-py` 加载。`windows_files.py` 提供不添加最近记录的 Windows 现代文件对话框。
- `snp_scan.py` 是三页共用的抬头与首频点扫描器；`port_names.py` 处理 Ansys 名称转换和排序字段。`port_conversion.py` 和 `window_ui.py` 管理双栏预览、逐文件草稿及回读后的单文件替换；转换页自行选择文件。`reorder.py` 管理顺序调整、每文件排列及独立的 Cadence 任务。
- `assets/portcut.svg` 是白底端口裁剪标志原图；同源多尺寸 `assets/portcut.ico` 由 Tk 窗口和 EXE 共用。
- `README.md` 是公开使用手册，简介后展示三个页面的客户区截图。`.gitattributes` 约定批处理 CRLF、源码和文档 LF。
- `requirements.txt` 说明无第三方 pip 运行依赖；`requirements-build.txt` 锁定构建依赖。Tk/Tcl 来自 Python 安装及打包钩子；`curvedb` 由外部 Cadence 提供，不作为 pip 依赖或隐藏导入。
- `main.spec` 是唯一正式目录版配置（`EXE(exclude_binaries=True)`、`COLLECT`）。`build.bat` 使用项目 `.venv`，不自动安装依赖。`.gitignore` 排除本地环境、IDE、构建输出、缓存与验证资料；`.verify/` 供一次性验证使用，没有永久测试套件。

在根目录用 `py -3.14 -m venv .venv` 创建环境，通过 `.venv\Scripts\python.exe -m pip install -r requirements-build.txt` 安装依赖，按需执行 `.venv\Scripts\python.exe -m pip check`。PowerShell 中运行 `.\build.bat`；脚本执行 PyInstaller `--clean --noconfirm main.spec`，会替换同名发布目录，不在其中存放个人文件。

## 规则与限制

- 主窗口顶部固定为转换、裁剪、顺序调整三页，各自独立选择文件与设置。裁剪和调整仅接受带 Cadence 主表的 S 参数。
- 关键词为 UTF-8（可带 BOM），逐行分组，中英文逗号分词，空格不分词。无表头或 CSV 引号语义。仅 `*` 通配，按完整端口名匹配，默认不区分大小写；包含匹配需两端加 `*`。组内任一词命中即入组，组间独立。关键词 CSV 在同目录写入临时文件并同步成功后再替换原文件。
- 裁剪按 Cadence 主表行序识别矩阵位置，不按工程编号排序，辅助表与差分引用不计数。后缀与主表须一致；有首频点时检查复数数，无频点但选项与主表有效时提醒而不阻止准备代码。不保证无数据文件能被 Cadence 裁剪，不是通用 Touchstone 解析器。
- 仅从 `%SIGRITY_EDA_DIR%\tools\bin` 查找 `Clarity3DLayout.exe`；未找到时留空，由用户指定。默认隐藏 GUI（`-NoUI`）；自动关闭默认勾选，仅显示 GUI 时生效。自动关闭时分别报告裁剪完成与启动进程退出情况，不用发送退出请求代替退出确认。
- 输入、缓存、结果和清理路径均为绝对路径，按源目录处理。启动前核对整批输入与各生成目标，冲突则拒绝整批运行。每份输入相关网络关闭后，裁剪和调整均逐项删除有效结果对应的同名 `.ckt`，不存在则跳过；已有同名 `.ckt` 也会被删除，不扫描目录。
- 后台线程池按可用处理器自动分配，各页独立维护任务和日志；裁剪与调整仅显示状态回报，不预览发送的源码。转换按序提交覆盖，Cadence 在每个会话内顺序处理文件。本地文件任务期间不关闭主窗口；等待 Cadence 时可主动断开监控并关闭，不终止外部进程，执行端写入保护解除前不允许重开执行。
- 顺序调整按器件/网络两级自然排序，同键保留原序。文件切换保留拖动结果，变更优先级重算整批。Cadence 通过 `set_matrix_port_rearrangement` 的 `SingleMode` 指定完整名称，点击开始后直接逐文件另存 `_reorderport` 并关闭。两页从 Cadence 内部逐条回传调用开始、返回值或异常。真实矩阵置换及退出行为待实机确认。
- 转换默认仅读抬头并原样复制数据。单选可只读核验首频点；清理数据段整行注释是独立开关，仅限单个 Cadence 文件，保留行内注释。多选隔离草稿、逐文件说明覆盖或跳过，一次确认后依序写入；中途失败不回滚先前文件。覆盖前检查源文件身份、大小、时间戳及链接状态，并回读同目录临时文件的目标主表。
- Ansys 按编号映射，不额外加矩阵编号前缀；能无歧义转入的自由名保留、网名可空。ADS 依据网络声明与 MA 列对，无厂商端口表文件依据与后缀一致的端口数声明或已核验首点，按位置生成 `! PortN::`，不推测物理名称。无频点或首点在文件末尾截断时，有独立端口依据可处理抬头，不补数据。厂商混杂、声明冲突或结构不支持时不覆盖。
- Cadence 主表只读精简清空来源、移除辅助表与 GNDNET/NETSLIST 声明，按位置更新旧式纯数字主表。差分引用核对网名、完整名和零基索引。不同 Cadence 版本的实际裁剪、结果命名、覆盖、退出及导入兼容性仍需实机确认。
