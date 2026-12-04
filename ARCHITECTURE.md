# 系统架构

## 资料与文件地图

以下为项目根目录。行末注明用途；Git 元数据、本地环境、验证资料和构建产物不展开。

```text
.
├── AGENTS.md                 # 项目概况、交付要求与专属约束
├── ARCHITECTURE.md           # 文件地图与处理链路
├── README.md                 # 用户安装、操作与源码打包说明
├── main.py                   # 应用入口、端口裁剪与关键词 CSV 读写
├── app_host.py               # Windows 会话内单实例、窗口与三页生命周期
├── window_ui.py              # 注释转换页及共用分栏、提示和日志组件
├── windows_files.py          # Windows 原生打开与另存对话框
├── snp_scan.py               # 只读扫描抬头，按需核验首频点
├── port_names.py             # Ansys 名称转换、器件与网络排序键提取
├── port_conversion.py        # 转换及精简预览、草稿校验与源文件替换
├── reorder.py                # 各文件的端口排列与顺序调整任务
├── runtime_jobs.py           # 后台任务调度、文件占用与 Cadence 进程通信
├── cadence_bootstrap.py      # Cadence 解释器加载的固定入口
├── requirements.txt          # 启动器运行依赖声明
├── requirements-build.txt    # 构建依赖及其固定版本
├── build.bat                 # 使用项目虚拟环境运行 PyInstaller
├── main.spec                 # 打包入口、随包资源和输出名称
├── assets/
│   ├── portcut.ico           # 窗口与 EXE 图标
│   └── portcut.svg           # README 使用的标志原图
├── docs/                     # README 引用的三个页面截图
│   ├── port-conversion.png
│   ├── main-window.png
│   └── port-reorder.png
├── .gitattributes            # 跟踪文本的换行约定
├── .gitignore                # 本地专用与生成文件的忽略规则
├── .git/                     # 仓库元数据
├── .idea/                    # 本地 IDE 配置
├── .venv/                    # 本地构建环境
├── .verify/                  # 本地验证资料，不随包交付
├── build/                    # PyInstaller 中间文件
└── dist/                     # 目录版发布输出
```

维护参考来自两个独立仓库（路径各相对于该仓库根目录）：`snp_portrule` 的 `README.md` 索引各厂商抬头与通用数字端口规则；`sigritysuite` 的 `SigritySuite.curvedb.html` 和 `SigritySuite.sigrity.html` 分别用于核对网络操作与退出接口。两者都不是运行或打包依赖。

## 窗口与共享输入

`app_host.py` 为每页创建独立的 `ReadService`，共用线程池和文件占用表。后台读取的结果按选择顺序交回界面。转换写回与 Cadence 作业按路径和已有文件身份登记读写占用，拒绝这些作业之间的跨页读写冲突。页面设置、草稿和日志只存在内存中。

三页共用 `snp_scan.py`，分别看待后缀、主表或声明、首频点三种依据。Cadence 主表行序才是矩阵位置，工程编号不决定行序，辅助端口表不增加端口。差分引用按网名、完整端口名和零基索引绑定，不能另算端口。

## 本地写入

转换页按文件保留预览与草稿。默认逐字节复制数据段；单文件首频点核验是只读操作，与仅适用于单个 Cadence 文件的数据段整行注释清理相互独立。

确认覆盖后，`port_conversion.py` 逐文件写同目录临时文件，回读核对目标主表，再复核源身份、拒绝链接或重解析路径和多硬链接文件，最后才替换原件。中途失败不回滚已完成的替换。关键词 CSV 只在显式保存时写入，也先写同目录临时文件，同步后再替换。

## Cadence 执行

1. 裁剪页按输入文件和关键词组生成裁剪、另存步骤；调整页支持按器件与网络字段排序和手动改序，通过 `SingleMode` 提交最终顺序中的原始完整端口名，而不是排序键。启动前核对整批输入、结果、相关网络缓存和清理目标的路径冲突。
2. `runtime_jobs.py` 以 `-py` 将固定入口的文件路径交给所选 Cadence 程序。`cadence_bootstrap.py` 通过本机回环连接回连启动器。双方认证后，入口校验收到的任务，在 Cadence 解释器中执行；接收确认、`curvedb` 调用的返回值或异常、任务完成状态经同一连接回传。自动关闭 GUI 时另行确认进程退出。
3. 每个会话顺序处理文件。相关结果网络和源网络关闭后，执行端对照保存前后的文件状态，只有结果为本次新增或已更新的非空普通文件，才清理对应 `.ckt`。停止等待只断开监控，不终止 Cadence；执行端仍持有的写入保护会阻止启动器重开。

## 发布边界

`main.spec` 以 `main.py` 为入口，构建无控制台、禁用 UPX 的 PyInstaller 目录版。`cadence_bootstrap.py` 除了被启动器导入，还必须作为真实文件随包提供，供外部 `-py` 加载；它和 `assets/portcut.ico` 都按模块位置查找，不依赖启动时的工作目录。窗口版本见 `main.py` 的 `APP_TITLE`，交付目录与 EXE 名称见 `main.spec`。
