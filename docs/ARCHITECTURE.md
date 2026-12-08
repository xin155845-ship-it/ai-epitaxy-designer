# 0.4.0通用接口与原生集成

Project1.2分离material_set_id、electrostatics、interfaces和分层ND/NA。旧掺杂保留可读，显式ND/NA与旧浓度重复时拒绝。界面由相邻稳定层ID绑定，锁定任一侧禁止编辑，结构改变导致孤立绑定时整次修改拒绝。

MaterialProfile返回完整材料/电离数组、来源与界面位置。原生UI通过对话框编辑，在Qt任务队列调用simulate(progress,cancel)。TaskManager只接受当前设计/会话结果；未收敛SP发出诊断事件并终态failed，不改写当前预测。结果预测有效性与输入匹配独立判断。

字段进入统一指纹、缓存、事务版本、恢复草稿、任务历史和原始导出。结果1.2保留原始中心数据和单独绘图重建几何。原始1.0/1.1结果保留模型标识，可作历史比较，不自动伪装为新计算。新增物理的模板重建搜索明确拒绝；保持层ID的扫描可用。

ICO7尺寸随资源进入窗口、EXE和安装器。安装自检在系统PATH环境运行，不加载WebView或浏览器服务。以下为历史架构。

---
# 0.3.0架构补充

原生Qt Widgets界面直接调用本地计算内核。Project1.1通过统一入口兼容1.0；结果保留原模型及版本。统一物理/设计指纹与文档会话身份用于缓存、异步任务和结果恢复；任务只在上下文仍匹配时写入当前视图。

后台队列有界，终态区分完成、失败、取消、超时及过期。SQLite事务原子保存项目、不可变结果和版本关联，result_latest仅指向最新计算，不覆盖历史快照；旧结果按精确输入关联。草稿采用独立原子文件，不冒充正式版本；迁移首次写入前使用SQLite在线备份。任务历史单独保存输入、选项、进度及结果。

网格/Grid1D、通量算子、独立验证、评分、结果比较和缓存分离。冻结程序不包含前端网页或WebEngine，版本号以release.json为唯一来源。以下为旧版架构记录。

---

# 0.2原生桌面架构

desktop.py → QApplication / native_app.window.MainWindow → Document不可变编辑快照 → backend.app.physics.core与design.search。原生QTableWidget、QSplitter、Qt菜单/工具栏/对话框和pyqtgraph QGraphicsScene绘图；无浏览器、WebView、HTTP服务或前端资源依赖。

后台QRunnable在单线程QThreadPool运行，通过Qt信号回到主线程。接收输出前比较Document身份、物理输入hash和目标快照，输入改变时丢弃旧任务结果。未完成任务支持取消和超时。工作线程不直接改Qt控件。

SQLite项目与版本库复用原实现；结果按项目ID、物理输入hash和目标JSON的SHA256索引，精确输入匹配时恢复。目标改变也使导出失效。编辑遵循整体Pydantic校验后原子替换，锁定层不可由普通修改/删除/移动/候选采用绕过。

PyInstaller目录式冻结Python、Qt动态库和数值依赖，Inno Setup生成EXE安装包。仅捆绑材料、来源与示例，不包含frontend。运行数据与安装目录隔离，卸载保留用户数据。

---
以下为历史Web架构：

# 架构与数据契约

采用本地模块化单体。React/TypeScript/Vite/Plotly负责交互和呈现；FastAPI/Pydantic统一输入/结果Schema；NumPy/SciPy计算；SQLite保存项目、快照与结果。构建后的界面由同一个FastAPI服务提供，默认仅监听127.0.0.1:8765。

前端无材料物理公式副本。矩形目标的几何绘制仅表示用户约束，实际带阶、质量和能级全部由后端产生。Pydantic同时定义Project、SketchInterpretation、TargetBandProfile、CalculatedBandProfile、EpitaxyStructure、Layer、MaterialParameterSet、BoundaryConditions、SimulationConfig、SimulationResult、CandidateDesign、ParameterScan、ProvenanceRecord和ExperimentRecord。`scripts/generate_schema.py`生成前端项目与结果类型及JSON Schema。

## 后台任务与一致性

使用两个工作线程执行有界数值任务，API事件循环不执行本征求解。队列上限16，保留最近至多100个内存任务；完成结果存SQLite。每次提交深复制输入，记录结构、边界、全部配置、材料与求解器版本组成的SHA-256。前端用编辑代次阻止旧任务覆盖新设计，物理结果与研究结果各自绑定独立任务ID。项目修订号变化后旧图明确标记历史过期，当前量子态表隐藏。

每个任务有1–300s可配置超时，默认120s；在独立计算单元间检查。取消立即标记状态，并在下一单元边界中止；不能打断已经进入SciPy的单次原生本征求解，返回的迟到结果不会写成成功。

网格点上限12001，域长上限500nm，层数上限81，请求态数上限16，搜索每维2–6点（三维至多216组），扫描至多100点。搜索只保留最多10组完整波函数，再展示最多5个候选，限制临时内存。搜索粗算临时禁用半步长检查，返回供采用的项目保留用户原设置。

## 本地安全边界

限制Host、Origin与跨站请求；有请求体的写接口只接受JSON；流式请求上限14MB；图像上限8MB和2500万像素。导入使用禁止额外字段的Schema，不接受密钥字段、未知版本、NaN和外部图片URL。不接受客户端文件路径，不运行导入表达式，不执行AI生成代码/SQL/Shell。

云服务固定为OpenAI官方Responses API，密钥只读后端环境。每次云识别都要求显式授权，图片中的文本仅作为数据。上游错误经过清理，不返回原始上游响应或密钥。

## 持久化与迁移

项目、快照和结果分别存表，使用参数化SQL与WAL。自动保存延迟1.8s，浏览器同时保存本地草稿；导出JSON可用于交换。当前只接受schema_version=1.0；旧版本明确拒绝，尚无静默转换或通用迁移器。

## 界面

参考用户提供WinMerge2.16.58.2的本地说明与Default.ini，采用浅灰菜单、紧凑工具栏、白底分栏、文档页签和状态栏；菜单有实际操作。深色模式保留。没有复制WinMerge源码、图标或商标。浏览器应用并非WinMerge插件或Windows原生桌面程序。
