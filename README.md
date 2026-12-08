# AI Epitaxy Designer

Windows原生Qt桌面软件，用于化合物半导体外延结构设计、一维能带与量子态仿真、参数扫描和科学绘图。该公开版基于v0.13.1，提供17个有公开来源的结构模板。运行时可自行配置商用模型或自定义API。无API时可使用本地候选。

## 从源码运行

在Windows x64安装Python 3.14后，在仓库根目录运行以下PowerShell命令。

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock.txt
.\.venv\Scripts\python.exe desktop.py
```

点击“一句话搭建结构”，输入“设计目标1310nm的DFB激光器”，再点“搭建并计算”。也可从文件菜单打开 examples/DFB-1310nm.epiexplore.json。1310nm为设计目标，实际激射波长需独立验证。

## 验证与打包

使用 pytest 运行 tests 下的回归测试。Windows安装包构建需安装 packaging/requirements-build.lock.txt 中的依赖与Inno Setup 6，运行 scripts/build_installer.py --compiler 指定ISCC.exe路径。构建时工作目录为仓库根目录。

## 许可与数据

原创代码采用[MIT许可证](LICENSE)。第三方组件、资源和引用资料适用各自的许可。参见[第三方声明](packaging/THIRD_PARTY_NOTICES.txt)、[材料来源](docs/SOURCES.md)及[结构库来源](docs/STRUCTURE_CATALOG_SOURCES.md)。
