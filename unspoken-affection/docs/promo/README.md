# unspoken affection · 宣传片

成片：**wuyan-promo.mp4** — 720×1280（9:16 竖屏）· 30 fps · 56.7 秒 · H.264 + AAC 立体声 · **无旁白，配乐：Erik Satie — Gymnopédie No. 1**

品牌名按「英文为主、中文为辅」呈现：**unspoken affection** 为主标，中文名「无言」作为小字辅助。视频参考 Android 版《言外》宣传片的叙事结构（问题钩子 → 功能演示 → 说明 → 品牌落版），画面与文案均为桌面版重新设计。

## 视频结构

| 时间 | 场景 | 内容 |
|---|---|---|
| 0–1.3s | 封面（第一帧定格） | 完整的开场画面：英文品牌 +「怎么回？」+ 两句消息气泡 +「无言·把没说出口的在意，说出来。」。聊天软件取第一帧做缩略图，所以封面不是空白。 |
| 1.3–8.8s | 钩子 | 「今天被领导说了一顿，有点难受」「算了，不说了，你忙吧」→「怎么回？」；话到嘴边只剩「没事的」「别伤心」「他怎么这样啊」；其实「想陪你一起吐槽，也想好好安慰你」 |
| 8.8–19.8s | 01 自动读屏 | 第 4 步「框选 + 识别预览」真实界面：框住微信窗口，新消息自动读、自动分辨我/对方；本地离线 OCR，截图不上传 |
| 19.8–29.7s | 02 把关心说出口 | 学你的说话习惯、已有优势、可以提升的地方；用同一句「算了，不说了，你忙吧」示范三种接法：陪 TA 一起吐槽 / 站在 TA 这边 / 温和安慰 |
| 29.7–39.2s | 03 随时切换 | 候选小窗（3 组候选、回应摘录）→ 双向定位随时改、按联系人保存、一键重置 |
| 39.2–49.9s | 说明 | 它只出主意，发不发你决定；不会自动发送、不读微信数据库，截图只在内存、不上传 |
| 49.9–56.7s | 落版 | unspoken affection 两行大字 / 小字「无言」/ 按你的说话习惯，把在意说出口。 |

## 说明

- 画面里的小满、聊天内容、画像和候选都是**虚构演示数据**；UI 截图由程序真实运行并截图得到，但加载的是脚本里的合成样本，没有使用任何真实聊天记录。
- 字幕已直接画在画面上（硬字幕）。成片没有使用任何参考视频的画面或音轨。
- `cover-hook.png` 就是成片的第一帧（全文案开场画面）；`cover-ending.png` 是品牌落版。
- 本视频由 **PIL 逐帧绘制 + ffmpeg 编码**。无旁白；配乐为 **Erik Satie《Gymnopédie No. 1》**（Wikimedia Commons 上 Teknopazzo 的 CC0 录音），见 [配乐来源与许可](assets/music/CREDITS.md)。
- 本版整体比上一版放慢 25%（所有场景和入场动画同步拉长），画面文案未改。
- 音轨：取原曲有起伏的中段 **0:27.08–1:23.75**（56.7 秒）→ 响度标准化、1.2 秒淡入、4.0 秒淡出 → 48 kHz AAC-LC 192 kbps 立体声。曲子的自然上涌与分镜对齐：原曲约 0:56.8 的第一次上涌落在第 03 幕「换个人聊」切入，约 1:06.4 的第二次涌起落在「它只出主意。发不发，你决定。」，落版收回并淡出。

## 文件

- `wuyan-promo.mp4` — 成片（配乐，无旁白）
- `script.md` — 分镜与画面文案
- `cover-hook.png`, `cover-ending.png` — 封面画面
- `assets/screens/` — 从真实「无言」界面截的 6 张演示截图
- `assets/music/gymnopedie_no1.ogg` — 配乐原始文件（CC0）
- `assets/music/CREDITS.md` — 配乐来源、许可和剪辑说明
- `build/capture_assets.py` — 用合成样本捕获演示界面截图
- `build/render_promo.py` — 逐帧绘制、生成封面、ffmpeg 编码

## 重新生成（可选）

先保存当前版本，再从仓库根目录运行：

```powershell
# 需要 ffmpeg；没有在 PATH 时可指定 PROMO_FFMPEG
$env:PROMO_FFMPEG = "C:\path\to\ffmpeg.exe"
.\.venv\Scripts\python.exe -B -u -X utf8 docs\promo\build\render_promo.py
```

截图由 `docs\promo\build\capture_assets.py` 生成；它会把 `WUYAN_HOME` 指向临时 demo 目录，并且只加载脚本中的虚构样本，不读取真实数据集。

依赖：Windows 字体 Microsoft YaHei / Georgia，以及 `requirements.txt` 中安装的 Pillow、NumPy（先从仓库根目录运行 `setup.bat`）。`ffmpeg.exe` 不随仓库提供。
