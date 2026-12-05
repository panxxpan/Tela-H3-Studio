# Add Simplified Chinese and English UI support

## English

Adds a **中文 | English** selector to both Beginner and Pro. Simplified Chinese remains the default. Switching is immediate, and the browser remembers the choice for the same workbench address and profile.

Both languages cover Character Swap, Video, Image, Model Manager, Settings, recipes, preflight, history, and app-defined task messages. English labels and layouts are adjusted for readability. Single-model downloads keep Model Manager open with progress visible. The READMEs describe language switching, and the localization guide includes a read-only audit for future upstream updates.

Inference, model identifiers, checkpoint filenames, API payloads, user prompts, and generation parameters are preserved.

### Validation

- Automated: 7 JavaScript and 7 Python tests passed. PowerShell syntax and the localization audit passed.
- Manual GPU tests confirmed by the contributor on an **NVIDIA RTX 4060 Laptop GPU (8 GB VRAM)**:
  - Character Swap with Ref2VA.
  - Video generation at **1312 × 736**, **5 seconds**.
  - High-resolution image generation at **1536 × 2720**.
  - Live English and Chinese switching, Model Manager, and Global Settings.
- Browser fixture review covered both languages at 1920, 1536, 1440, 1280, 1024, and 768 px.

Manual results cover the hardware and cases above. Fresh dependency installation, model downloads, external AI calls, and interactive native folder picker behavior were not part of this final validation. The native picker title was tested with a mocked subprocess. OS controls and third-party messages may use their own language. Long checkpoint filenames can be truncated in a closed native dropdown.

See [the localization guide](./I18N.md) for architecture, maintenance, and test commands.

## 中文

在新手模式和专业模式中增加 **中文 | English** 切换入口，默认简体中文。切换立即生效，浏览器会为同一工作台地址和浏览器配置保留所选语言。

双语覆盖视频换人、视频生成、超清生图、模型管家、设置、配方、运行前检查、作品历史及应用任务消息。英文文案和布局做了易读性调整。单独下载模型时，模型管家保持打开并显示进度。双语 README 说明切换方法，本地化文档提供上游更新后可运行的只读翻译审查工具。

推理逻辑、模型标识、底座文件名、API 请求数据、用户提示词和生成参数保持不变。

### 验证

- 自动测试：7 项 JavaScript 和 7 项 Python 测试通过。PowerShell 语法检查和本地化审查通过。
- 贡献者在 **NVIDIA RTX 4060 Laptop GPU（8 GB 显存）** 上手动验证：
  - 使用 Ref2VA 进行视频换人。
  - 生成 **1312 × 736、5 秒**视频。
  - 生成 **1536 × 2720** 超清图像。
  - 即时切换中英文，以及使用模型管家和全局设置。
- 使用浏览器模拟数据，在 1920、1536、1440、1280、1024 和 768 像素宽度检查双语界面。

手动测试覆盖上述硬件和案例。本轮未测试全新安装依赖、模型下载、外部 AI 调用或原生文件夹选择器交互。选择器标题通过模拟子进程验证。系统控件和第三方消息可能使用自身语言。原生下拉框收起时，较长的底座文件名可能被截断。

架构、维护流程和测试命令见[本地化文档](./I18N.md)。
