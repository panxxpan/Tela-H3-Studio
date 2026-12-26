# ImageHub 本地图片控制台

ImageHub 是一个运行在本机的图片生成、编辑与资产管理控制台。后端使用 Python 标准库提供本地 HTTP 服务，前端为单文件原生 HTML/CSS/JavaScript；生成能力通过本机 ComfyUI、Tela Studio/H3-Image 等后端完成。

## 功能

- 图片生成：MOSS、Krea2、H3-Image、千问 2.1 等引擎入口。
- 多 LoRA 参数：支持多个 LoRA、权重、比例、分辨率/MP、步数、种子等参数。
- 图片编辑：智能编辑、遮罩涂鸦、参考图换装、ReActor 换脸、四边扩图。
- 参考图工作流：主图、服装/人脸参考图、附加参考图、遮罩和 `<imageN>` 引用。
- 资产管理：本地产出目录、分页、收藏、仅看收藏、批量删除、打开输出目录。
- 任务体验：任务步骤、计时、取消、完成提示音、成品预览和卷帘对比。
- 硬件监控：读取 CPU、内存、NVIDIA GPU 利用率、温度、功耗和显存；可收起为屏幕边缘竖条。
- 进程清理：关闭控制台时清理由 ImageHub 启动的托管子进程。

## 目录说明

```text
app/                    后端、前端、启动器和图标
workflows/              ComfyUI API 工作流模板
config/                 提示词预设与配置示例
data/                   运行后生成：上传图、成品、临时文件、回收站（不提交用户数据）
logs/                   运行日志（不提交）
启动ImageHub.vbs         Windows 便携包启动入口（需要 runtime/python）
调试启动_显示日志.bat     使用系统 Python 或便携 Python 显示日志启动
停止ImageHub.bat         停止服务并清理 ImageHub 托管进程
```

## 源码运行

1. 准备 Windows x64 Python 3.12（或使用包含 `runtime/python` 的发布包）。
2. 复制配置示例：

   ```text
   copy config\presets.example.json config\presets.json
   ```

3. 按本机环境编辑 `config/presets.json` 中的 ComfyUI、Tela Studio、模型目录和豆包 CLI 路径。
4. 启动：

   ```text
   python app\server.py
   ```

   或双击 `调试启动_显示日志.bat`。
5. 浏览器打开 <http://127.0.0.1:17960/>。

便携发布包若包含 `runtime/python/pythonw.exe`，可直接双击 `启动ImageHub.vbs`。

## 外部依赖

- ComfyUI 与对应模型、自定义节点需要另行安装；ImageHub 不包含大模型、LoRA、ControlNet 或换脸模型。
- H3-Image/Tela 相关功能需要本机 Tela Studio 与对应引擎。
- NVIDIA GPU 监控依赖 `nvidia-smi`；非 NVIDIA 环境会隐藏或显示不可用。
- 豆包写词/翻译/反推为可选功能，需要本机可用的豆包 CLI；不配置不影响 ComfyUI 基础生成。

## 隐私边界

源码仓库不提交以下内容：

- `data/uploads`、`data/outputs`、`data/temp`、`data/.trash` 中的图片和资产索引；
- `logs` 中的运行日志；
- `runtime` 便携 Python；
- 包含本机绝对路径的 `config/presets.json`；
- 模型、压缩包、缓存和临时文件。

## 说明

本项目是本地控制台，只监听 `127.0.0.1`。它不替代 ComfyUI/Tela Studio 本体，也不内置任何第三方大模型。
