<img width="1600" height="840" alt="01-cover" src="docs/readme/01-cover.png" />
<img width="1600" height="900" alt="02-features" src="docs/readme/02-features.png" />
<img width="1600" height="1000" alt="03-four-steps" src="docs/readme/03-four-steps.png" />
<img width="1600" height="1000" alt="04-reply-candidates" src="docs/readme/04-reply-candidates.png" />
<img width="1600" height="900" alt="05-privacy" src="docs/readme/05-privacy.png" />

# unspoken affection · 无言

> 想陪 TA 一起吐槽，也想好好安慰 TA —— 只是有时候，话到嘴边只剩一句「没事的」。

**unspoken affection（无言）** 是一个 Windows 桌面聊天回复助手：它先了解你的说话习惯，再看着你框选的微信聊天窗口，在对方发来新消息时给出 3–4 条回复候选。复制、修改、发送，都由你自己来。

它不是自动聊天机器人：**不注入微信、不读取微信数据库、不替你发送消息**。截图只在你框选的范围内、于本机内存中做 OCR，只有识别出来的文字会交给你自己配置的模型接口。

<img src="docs/promo/cover-hook.png" width="300" alt="unspoken affection · 无言 宣传片封面">

[▶ 看 56.7 秒宣传片（配乐版）](docs/promo/wuyan-promo.mp4) · [分镜文案](docs/promo/script.md) · [宣传片素材目录](docs/promo/README.md)

## 为什么做

很多聊天里的「不太会说话」并不等于不在意。朋友吐槽、埋怨或倾诉时，明明想站在 TA 那边，想陪 TA 一起生气，想认真安慰，却常常只能打出一句「没事的」「别伤心」「他怎么这样啊」。

无言想补上这一步：**保留你平时说话的口吻，接住对方当下的情绪，把没说出口的在意组织成一句真的能发出去的话。** 它不替你决定该不该发，也不会代你按发送键。

## 它能做什么

- **先了解你的说话习惯**：读取一份聊天样本，让模型总结你的句长、语气词、常用说法、已经做得好的沟通习惯和可以提升的地方。模型会给出可读的画像，不是微调模型。
- **自动读屏**：框选微信聊天窗口即可。之后每约 0.45 秒检查一次框内画面；只有画面变化时才在本机重新 OCR，新消息稳定约 1.2 秒后请求候选。
- **分清谁说了什么**：优先根据微信气泡颜色判断说话人（绿色=我，浅色=对方），颜色不确定时再看左右位置。我自己发出的消息只作为上下文，不会被当成 TA 的新消息来回复。
- **3–4 条不同方向的候选**：不是只给一句「高情商模板」。它会保留你的句长和语气，同时尝试不同的回应角度——先共情、一起吐槽、问细节、给出陪伴或实际帮助。
- **自动跟随聊天对象**：读取微信顶栏的聊天标题；换了聊天，就换到那个人的定位和上下文。如果当前聊天正好是学习样本对象，则会使用更完整的画像。
- **双向定位**：可以记录「TA 在我心里是什么样 / 我猜 TA 怎么看我 / 当前目标」。两边都可以直接输入自定义内容；按联系人分别保存，随时能改、能重置。没填过就是默认状态，不拿上一个人的定位去套下一个人。
- **输入框干扰处理**：如果框选时把输入框也框进去，会尝试识别「发送」按钮并在下方截断，不把工具栏、草稿或桌面图标当成聊天消息。
- **只在内存里看截图**：识别用本地离线 OCR；截图不会保存成文件，也不会上传给除模型接口之外的任何地方。

## 隐私与边界

- 需要你自己准备 **API Key**；仓库里没有任何密钥，也没有作者提供的服务器。
- 学习画像时，完整的聊天样本会发送给你配置的模型接口一次；之后每次生成，发送的是最近消息、当前截图识别出的文字和画像等必要上下文。接口提供商会如何处理这些数据，取决于你选的服务和它的隐私条款。
- API Key 可选择用 Windows DPAPI 加密后保存在本机；也可以不保存，只在当前进程内存里使用。
- **不会自动发送消息。** 生成的候选需要你复制到微信，自己修改、自己发送。
- OCR 在本机完成：首选 RapidOCR（PP-OCRv6，ONNX Runtime），不可用时回退到 Windows 自带的 `Windows.Media.Ocr`；不调用云端 OCR。
- 本地配置在 `%APPDATA%\Wuyan\config.json` 和 `profiles.json`（设置、画像、定位）。可以用 `WUYAN_HOME` 环境变量指向隔离的目录。
- **请不要把自己的 `dataset.txt`、聊天截图、API Key、`config.json` 或 `profiles.json` 提交到 Git。** 仓库的 `.gitignore` 已忽略常见私有文件。

## 运行

**环境：** Windows 10/11 + Python 3.14（带 Tkinter）。OCR 依赖固定在 `requirements.txt` 中，不再随仓库提交（RapidOCR、ONNX Runtime、Pillow、NumPy、OpenCV、pywinrt 等，安装后约 270 MB）。不需要另装 Tesseract。

1. 下载这个仓库（或 `git clone` 后进入目录）。
2. 双击 `run.bat`。首次运行时会自动创建 `.venv`（已被 Git 忽略），从 `requirements.txt` 安装依赖；这一步需要联网，通常只需等待一次。安装完成后会直接启动应用，之后 OCR 可离线使用。

也可以手动安装并运行：

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

如果 Python 3.14 不在默认启动器里，请把 `py -3.14` 换成你本机的 Python 3.14 路径。安装失败或想更新依赖时，可重新运行 `setup.bat`。其他 Python 版本需要自行安装对应的依赖版本。

> **如果从受限终端或沙盒启动：** 某些 AI 编程助手或代码工具的受限环境没有写入 `%APPDATA%\Wuyan` 的权限。程序会提示「设置暂未保存，可以继续」，本次设置仍然只在当前窗口有效。需要持久保存时，请关闭窗口，从 Windows 资源管理器双击 `run.bat` 重新启动；不要从受限终端或沙盒里启动。

首次启动会进入四步向导：

1. **选聊天样本**：选自己的聊天记录文件，或在第一步使用 `samples/chat_sample.txt` 之类的小样本试跑。仓库不带真实聊天记录；`dataset.txt` 被忽略，放入你自己导出的文件后会自动出现在候选中。
2. **我的画像**：模型根据样本总结说话习惯、沟通优势和可提升点（这一步会调用你配置的模型）。
3. **双向定位（可选）**：写下 TA 在你心里的位置、你对 TA 看法的判断，以及当前目标；随时能改。
4. **框选开始**：点「框选聊天区域…」，框住微信聊天窗口（包含顶部聊天标题和消息区），先点「测试识别」确认预览，再开始监听。

> 框选时给候选小窗留出一点空位。不要最小化微信窗口，也不要让其他窗口遮住你框住的区域。微信界面或字号更新后，建议重新做一次识别预览。

## 模型设置

入口在向导/自动模式窗口里的 **模型设置**：填一个 OpenAI 兼容的接口地址、模型名和 API Key 即可。不同服务商的模型名和权限不同，以你控制台里实际显示、并有权限调用的模型为准。任何兼容 Chat Completions 的服务都可以，不绑定某一家。

- 如果接口返回 401/403，先检查 Key 是否填错、是否对目标模型有权限、以及接口地址是通用地址还是专属业务空间地址。
- 模型回复会直接生成候选，提示词要求只返回 JSON；如果模型听不懂指令或经常不返回合法 JSON，可以换一个指令遵循能力更好的模型。
- 这一步需要联网（请求你自己填写的接口）。离线 OCR 本身不需要网络。

## 支持的聊天样本

`samples/` 里有四种格式的合成示例（人物均为虚构的「阿杰」「小明」）：

- `chat_sample.txt`：`2026-12-23 20:15:03 阿杰：今天加班到九点，累死了`
- `chat_sample_multiline.txt`：时间 + 发言人一行，正文在下一行
- `chat_sample.json`：含 `my_name` 和 `messages` 数组
- `chat_sample.csv`：`时间,发送人,内容` 三列

也支持带聊天标题和分隔线的整理稿：

```text
聊天记录（与“小林”）
说明：绿色气泡为“我”，白色气泡为“她”；【表情包：…】为对表情包的描述。

——— 2024年1月5日 20:15 ———

我：周末有空吗
她：有空呀
（系统：“小林”撤回了一条消息）
```

多个联系人可以放在不同文件里多选。数据解析在本机完成；只有在你点击学习画像后，内容才会发给配置的模型。

## 测试

安装过依赖后，用项目虚拟环境运行（自动 OCR 的测试也会执行）：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

当前 **73 个离线测试**通过，覆盖：聊天记录解析、画像生成/存储/校验、可迁移说话习惯、双向定位持久化、配置目录只读时的降级处理、OCR 文本清理、气泡颜色识别说话人、未知联系人时自动识别标题、RapidOCR、输入框/工具栏噪音过滤后的新消息 diff、Windows OCR 合成图、OpenAI 兼容客户端（本地 mock HTTP）、阿里云百炼预设、Tkinter 界面冒烟，以及切人时自动跟随聊天标题、按人保存/恢复/重置定位。部分 Windows OCR / DPAPI 测试在非 Windows 或缺少系统组件时会自动跳过。

## 项目结构

```text
app.py                     入口
run.bat                    Windows 一键启动
wuyan_desktop/
  ui.py                    手动模式与模型设置
  auto_ui.py               自动模式向导与候选小窗
  autowatch.py             截屏、OCR、消息差分、说话人判断
  dataset.py / chat_parser.py  聊天样本解析
  learning.py              画像生成、双向定位存储
  protocols.py             回复提示词与规则
  llm.py                   OpenAI 兼容客户端
  config.py / secret_store.py  本地设置与 Windows DPAPI
  knowledge.py             回复参考知识
assets/goutoujunshi/       高情商沟通知识库（MIT，原文与 LICENSE 保留）
samples/                   合成聊天样本（四种格式）
tests/                     离线测试
docs/promo/                宣传片成片、封面、截图与生成脚本
docs/readme/               README 展示图片
requirements.txt           固定版本的 OCR / 截屏依赖
setup.bat                  首次安装 / 更新 .venv 依赖
```

## 宣传片

`docs/promo/wuyan-promo.mp4` 是 720×1280 竖屏、56.7 秒的配乐版宣传片：**无旁白**，配乐取 Erik Satie《Gymnopédie No. 1》中段有起伏的 56.7 秒（Wikimedia Commons 上 Teknopazzo 的 CC0 录音，详见 [配乐来源与许可](docs/promo/assets/music/CREDITS.md)）。开场约 1.25 秒的第一帧也是封面图。画面里的「小满」、对话、画像与候选全是合成演示数据，不是真实聊天记录。详见 [docs/promo/README.md](docs/promo/README.md)。

## 已知限制

- 目前仅支持 Windows；读屏和 DPAPI 依赖 Windows API。
- 识别的是屏幕上的**文字**：图片、语音、表情包和已被撤回的消息不在理解范围内。OCR 也可能认错字，尤其是小字号或低对比度气泡。
- 生成结果来自你选择的模型。它可能误解语气、给出不合适的建议，或生成错误 JSON；发之前请自己看一遍。**候选仅供参考，不构成心理、医疗或法律建议。**
- 聊天样本只提供表达习惯和关系背景，不代表对方真实想法；双向定位也只是你自己的判断，不是事实。
- 不读取微信数据库，不自动发送；也请尊重聊天对象的隐私与边界，不要拿它去操控或骚扰别人。

## 致谢与许可

- 提示词与回复规则改写自上游 Android 项目 [YIRC99/yanwai](https://github.com/YIRC99/yanwai)。这个桌面版是独立实现，不是上游官方产物。
- 回复参考知识来自 MIT 许可的 `goutoujunshi`，原始来源和许可证见 `assets/goutoujunshi/SOURCE.txt` 与 `LICENSE`。
- 第三方依赖通过 PyPI 安装，许可证见各包元数据；依赖版本固定在 `requirements.txt`。
- 宣传片配乐：Erik Satie《Gymnopédie No. 1》，演奏/录音：Teknopazzo（CC0 1.0，Wikimedia Commons）；详见 `docs/promo/assets/music/CREDITS.md`。
- 本仓库自己的代码目前未附单独的 `LICENSE` 文件；如果你要公开分发，请自行选择并添加许可证。
