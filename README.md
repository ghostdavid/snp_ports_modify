# S参数端口批处理 for Cadence Sigrity

<img src="assets/portcut.svg" alt="端口批处理" width="64" height="64">

`snp_ports_modify_go` · **v4.1.0** · Windows x64 · **单 EXE 分发**

用四个独立的工作页处理 Touchstone（`.sNp`）文件：转换端口注释、按关键词成组裁剪、按所选行自由裁切、调整矩阵端口顺序。**仅转换注释不需要 Cadence，也不需要安装 Python。** 两种裁剪和顺序调整必须使用支持 `-py`、提供 `curvedb` 且许可证可用的 Cadence Sigrity 程序。不要用同名 pip 包代替它。

## 端口注释转换

![端口注释转换，左侧原始注释，右侧可编辑的 Cadence 主表](docs/conversion.png)

1. 点「加载 S 参数文件」，可多选。下拉框切换文件；草稿按文件分别保留。左侧总是只读，右侧只有新生成的主表可编辑。数字占位名如 `! Port2::` 代表第 2 个矩阵位置，不是已知物理名。
2. 看预览中列出的依据。Ansys 按 `Port[k]` 编号定位；例：`U1.A1.DQ0` → `U1_A1::DQ0`、`Port10:DATA0` → `Port10::DATA0`。ADS 核对网络声明和 MA 列对，缺列、重复、索引歧义或与已知列序冲突时不写。没有厂商表时，只有后缀不足以建表；需要一致的 `[Number of Ports]`，或在单选时勾选「核验首频点（只读）」且核验通过。不能拆解的名称不猜测。
3. 已有 Cadence 主表不能编辑。精简清空来源、删除辅助端口记录和 `GNDNET` / `NETSLIST`，把按位置编号的旧数字行更新为 `PortN::`；差分定义必须按完整端口名、网络和零基索引绑定。
4. 「清理数据段无用注释」默认开启，单选、多选均可关闭。起点是第一个实际网络频点，不是 `#` 或 `[Network Data]`。仅移除其后以 `!` 开头（允许前导空格或制表符）的整行；数值、续行、行末 `!` 注释及其余字节不变。依据不足但数据边界明确时可以仅清理，不生成主表。
5. 点「开始转换」，确认框列出整批文件的动作。结果沿用原名；首次写回把原件留作 `board_backup.S4P`，下次写回保留该备份不动。中途失败即停止，已成功的文件不回滚。预览后文件变化、路径含链接或文件有多个硬链接时拒绝写入。共享盘不能提供有效文件身份时，请复制到本地工作目录。

首点核验独立于清理：核对全矩阵或显式 Upper/Lower 的标量数，**不检验整份文件**。没有频点、或有可靠映射但首点在 EOF 截断时，不补造数值；已知依据冲突时禁止覆盖。

## 按关键词裁剪

![关键词裁剪，属性设置、关键词和已选文件](docs/keywords.png)

在「端口裁剪」加载有 Cadence 主表的文件，选择程序并设置命中 / 未命中属性。程序只在 `%SIGRITY_EDA_DIR%\tools\bin\Clarity3DLayout.exe` 自动查找，未找到时需手选或粘贴完整 EXE 路径。Windows 文件对话框支持输入完整路径。每页的程序路径、选项、文件与日志互不影响。

直接输入关键词或加载 UTF-8 CSV（可带 BOM）。**每行一组，组内为“或”**，支持中英文逗号，忽略空项，不支持引号内逗号或跨行字段。匹配完整端口注释名，默认不区分大小写；只有 `*` 是通配符。下例第一行生成 TX 与 RX 的合并结果，第二行单独生成 CLK 结果：

```text
*TX*,*RX*
*CLK*
```

点「保存检索关键词」才写 CSV：已有来源时写回原位置；新 CSV 只能保存在某个已选 S 参数文件所在目录。命中和未命中可各选 `Port`、`Open`、`Short` 或 `Port Ref Z`，默认分别为 `Port`、`Open`。无命中或没有最终 `Port` 的组跳过。每项结果在对应源文件旁，示例 `board_reduction_saveas_TX_RX.S4P`、`board_reduction2_saveas_CLK.S2P`；每份源文件重新从 `_reduction` 编号，跳过的组不占号。

## 自由切与顺序调整

![端口自由切，原主表行可多选](docs/freecut.png)

「端口自由切」一次加载一份文件。单击选行，Ctrl 增减，Shift 连选，点「裁切」。每次都从原文件开始。结果名记录**一基主表行号**，与选中先后或工程编号无关；扩展名记录**最终设为 `Port` 的数量**。例如选第 1、3 行可得 `board_port1_port3.S2P`；四端口文件只选第 2 行设 `Short`、其余设 `Port`，则得 `board_port2.S3P`。覆盖已有结果前询问，文件名过长时不截断。

![端口顺序调整，左右对照原顺序和提交顺序](docs/reorder.png)

「端口顺序调整」可多选文件。按器件名或网名进行自然排序（`DQ2` 在 `DQ10` 前），同键保留原序，未知键置后。器件字段默认 `BGA,DIE`，可用中英文逗号分隔；更改后点「应用」。匹配去掉 `Port数字_` 前缀后，从左侧开头到下划线或末尾的最长完整字段。无匹配时识别 `WavePort_N` 和带编号前缀的坐标管脚，未确定的自由名不猜器件。右栏可直接拖动，切文件保留顺序；改变排序优先级或应用字段将重排所有已加载文件。点「开始调整」生成 `board_reorderport.S4P`。提交的是原始完整端口名，不是排序用的字段。

### Cadence 执行及文件风险

- 裁剪和调整核对主表条数及首点；仅有抬头时可以准备任务，但不保证 Cadence 能处理。首点截断、差分绑定失效、端口完整名不唯一时不能执行。输入注释须为 UTF-8。
- 默认传 `-NoUI`；勾选「显示 GUI」后可选择是否自动关闭。日志分别记录接收任务、API 开始 / 返回 / 异常、完成及请求自动关闭后的进程退出。停止等待**不终止 Cadence**。本地文件任务进行中不能关闭窗口。
- 第一次执行裁剪或重排时，程序在 `%LOCALAPPDATA%\snp_ports_modify_go\cadence\` 建立一个很小的固定 `bootstrap-<摘要>.py`，将其**路径**传给 `-py`。以后核对内容后复用，不在 `%TEMP%`、EXE 旁或输入目录生成任务 `.py`。仅打开软件或做注释转换不会建立入口。缓存中没有业务代码、工程路径、端口名或密钥；关闭程序和 Cadence 后可以删除，下次需要时会重建。若入口内容不符，程序报错而非执行或覆盖。
- 裁剪和重排的固定 Python 业务代码嵌在 EXE 内，只经本机认证连接发送。入口同时校验消息和内置的代码摘要，再由 Cadence 解释器在内存中执行；每次的工程路径、端口名和属性单独按 JSON 发送，不拼进 Python 源码。
- 启动前预检整批源文件、输出、裁剪缓存名和 `.ckt` 路径。冲突则整批不运行。结果存为 TouchStone、S、RI、HZ。仅在本次保存生成或更新了非空普通文件、且相应网络已关闭后，清理同目录同基本名 `.ckt`。**以前就存在的同名 `.ckt` 也可能被删除。** 首次使用先复制输入到没有同名结果的工作目录；API 兼容性、缓存命名和覆盖行为以所用 Cadence 版本为准。

**启动方式的依据：** `sigritysuite_python` 的 2026.1 实践参考（README「PowerSI 能直接接收 Python 源码吗？」及「动态任务」）实测的是 Windows **PowerSI** 的 `-py 脚本路径`；没有确认 `-c`、标准输入或外部接管 GUI。六份模块 API 文档不是启动器命令行手册。原 Python 版同样先传 `cadence_bootstrap.py` 路径再发任务；不据此断言所有 Clarity 版本都没有其他接口。

## 从源码运行和打包

Windows x64，Go 1.27.3 或更新的兼容版本，依赖版本锁定在 `go.mod` / `go.sum`。MyGo 使用 Go 原生 `ui`，不需要 Node、浏览器或 WebView2。以下命令在项目根目录执行：

```powershell
go mod download
go run .
```

使用 PowerShell 7（`pwsh`）打包。本地版从 `.local/author.txt` 读取一行 UTF-8 文字，只在主界面右下角显示；允许空文件，文件缺失或格式不合法则停止。首次配置时：

```powershell
New-Item -ItemType Directory -Force .local | Out-Null
Read-Host 'Local author' | Set-Content -Encoding utf8 -LiteralPath .local/author.txt
.\build.bat --local
```

本地产物是 `.local/dist/snp_ports_modify_go-v4.1.0/snp_ports_modify_go-v4.1.0.exe`，**只需复制这一份 EXE**，不依赖同目录文件或原项目。Cadence 及其许可证仍需由使用者另行安装。本项目和第三方许可已内嵌；如需查看，在 EXE 所在目录执行 `.\snp_ports_modify_go-v4.1.0.exe --licenses | Out-Host`。

仅在需要无署名交付时运行以下命令：

```powershell
.\build.bat --public
```

无署名产物为 `dist/snp_ports_modify_go-v4.1.0/snp_ports_modify_go-v4.1.0.exe`，同样只有一个 EXE，不读取署名文件。重建同版本时只替换该版本的交付物，若目录里有其他文件则停止。源码启动和本手册预览均不显示署名。

本项目在 Python 版 `snp_ports_modify` 的基础上将桌面程序和本地处理重写为 Go。项目使用 [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/deed.zh-hans)，正式条款见 [LICENSE](LICENSE)。[第三方组件](third_party/) 仍按各自许可证提供。
