# 项目记忆

## 项目概况与现状

- 正式中文名为用户指定的“S参数端口裁剪工具 for Cadence Sigrity”，英文名 `spara_portcut_sigrity`。当前版本 v2.0.7，是 Windows Tkinter 启动器：按界面设置生成代码交给 Cadence 执行，不在本地计算 S 参数，不落盘任务脚本。
- 按用户要求交付完整目录版，入口为 `dist/spara_portcut_sigrity-v2.0.7/spara_portcut_sigrity-v2.0.7.exe`；必须一同分发 `_internal/`。当前 Windows 11 x64、Python 3.14.5、PyInstaller 6.22.3 正式构建成功，GUI 无控制台、禁用 UPX、未签名。构建不是运行验证；当前版本未运行回归、GUI 或外部 Cadence 验证。

## 资料与文件地图

- `main.py`：主窗口、关键词、输入检查、Cadence 命令与整批路径预检。`app_host.py` 管理当前 Windows 会话内的单实例、隐藏根窗口和两个独立工具窗口。
- `runtime_jobs.py`：进程启动、任务状态、文件读取调度和认证回环连接；`cadence_bootstrap.py` 是包内必须存在的真实文件，由 Cadence 通过 `-py` 加载。`windows_files.py` 提供不添加最近记录的 Windows 现代文件对话框。
- `port_conversion.py` 和 `window_ui.py`：端口注释读取、双栏预览、草稿及事务式覆盖；独立工具自行选择文件，不改变主窗选择。
- `assets/portcut.svg` 是白底端口裁剪标志原图；同源多尺寸 `assets/portcut.ico` 由 Tk 窗口和 EXE 共用。
- `README.md` 是公开使用手册；`docs/main-window.png` 是主窗截图。`.gitattributes` 约定批处理 CRLF、源码和文档 LF。
- `requirements.txt` 说明无第三方 pip 运行依赖；`requirements-build.txt` 锁定构建依赖。Tk/Tcl 来自 Python 安装及打包钩子；`curvedb` 由外部 Cadence 提供，不作为 pip 依赖或隐藏导入。
- `main.spec` 是唯一正式目录版配置（`EXE(exclude_binaries=True)`、`COLLECT`）。`build.bat` 使用项目 `.venv`，不自动安装依赖。`.gitignore` 排除本地环境、IDE、构建输出、缓存与验证资料；`.verify/` 供一次性验证使用，没有永久测试套件。

在根目录用 `py -3.14 -m venv .venv` 创建环境，通过 `.venv\Scripts\python.exe -m pip install -r requirements-build.txt` 安装依赖，按需执行 `.venv\Scripts\python.exe -m pip check`。PowerShell 中运行 `.\build.bat`；脚本执行 PyInstaller `--clean --noconfirm main.spec`，会替换同名发布目录，不在其中存放个人文件。

## 规则与限制

- 两窗按参考比例居中，可调整、独立关闭和复用。主窗保留顶行执行程序、按内容宽度布局的功能区与提示、等宽可拖动关键词及文件区、可调日志区；两窗长行独立横向滚动。预览切换不改变窗口大小或位置。
- 关键词为 UTF-8（可带 BOM），逐行分组，中英文逗号分词，空格不分词。无表头或 CSV 引号语义。仅 `*` 通配，按完整端口名匹配，默认不区分大小写；包含匹配需两端加 `*`。组内任一词命中即入组，组间独立。关键词 CSV 在同目录写入临时文件并同步成功后再替换原文件。
- 裁剪按 Cadence 主表行序识别矩阵位置，不按工程编号排序，辅助表与差分引用不计数。后缀与主表须一致；有首频点时检查复数数，无频点但选项与主表有效时提醒而不阻止准备代码。不保证无数据文件能被 Cadence 缩减，不是通用 Touchstone 解析器。
- 仅从 `%SIGRITY_EDA_DIR%\tools\bin` 查找 `Clarity3DLayout.exe`；未找到时留空，由用户指定。默认隐藏 GUI（`-NoUI`）；自动关闭默认勾选，仅显示 GUI 时生效。自动关闭时分别报告裁剪完成与启动进程退出情况，不用发送退出请求代替退出确认。
- 输入、缓存、结果和清理路径均为绝对路径，按源目录处理。启动前核对整批输入与各生成目标，冲突则拒绝整批运行。全部关闭后仅逐项删除有效结果对应的同名 `.ckt`，不存在则跳过；已有同名 `.ckt` 也会被删除，不扫描目录。
- 全局读服务默认并发 8，可调 1–32；Tk 更新在主线程，Cadence 命令和覆盖操作串行。任务从准备到结束由共享服务持有，重开主窗不可重复启动；任务期间须保留最后一个窗口。会话共用状态日志；可选指令栏仅按接收确认显示操作指令，保留原始换行，不混入回报调用或写盘。
- S参数端口注释转换默认仅读抬头并原样复制数据；只允许单选时开启矩阵读取。多选隔离草稿、一次确认整批处理，出错停止，已写入文件不回滚。按文件句柄标识、大小和时间戳核对覆盖对象。成功后保留只读预览，可继续选文件；无改动仅提示，窗口无底部状态栏。
- Ansys 依据编号映射，缺管脚时省略，不明确的名称保留、缺网名留空；ADS 可保存数字兼容行。抬头有效而无频点或首点缺数时可转换，不造数据。Cadence 主表只读精简按字节清空来源、移除辅助表与 GNDNET/NETSLIST 声明；仅开启矩阵读取时移除数据段整行注释，保留行内注释。不同 Cadence 版本的真实缩减、结果命名、覆盖、退出及导入兼容性仍需实机确认。
