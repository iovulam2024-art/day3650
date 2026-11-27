# 第 3650 天 · Day 3650

无台词竖屏动画短片（9:16，约 70 秒，水彩/吉卜力风）：生锈的电饭锅机器人在乡村公交站举着黄伞，等一个十年前坐车离开的女孩。

## 结构
- `keyframes/`：16 个镜头的关键帧和角色参考图（768×1376）
- `kaggle/i2v.py`：Wan2.2-TI2V-5B 图生视频渲染脚本。输出 544×960、97 帧、24fps、30 步、CFG 5.0。
  - 环境变量：`ONLY`（例 `s06,s07`）、`SKIP`、`SEED`、`REV`
  - 同一个 SEED 结果相同，重渲要换 SEED
  - 渲染进度通过 ntfy 频道回报（`CLIP sXX <url>`）
- `kaggle/v7job`、`kaggle/v8job`：Kaggle 批处理配置
- `audio/make_audio.py`：用程序合成钢琴和雨声配乐，生成 score.wav（71 秒）
- `assemble.sh`：ffmpeg 合成脚本，片头 1.5 秒 + 16 个镜头各 4 秒 + 片尾字幕 5.5 秒，镜头之间用 xfade 转场
- `review.sh`、`tools/`：审片工具，包括接触表、亮度和闪烁检测、HTML 转 MP4

## 换平台接着跑
- Colab：先下载关键帧和 i2v.py，把脚本里的 `/kaggle/` 换成 `/content/kaggle/`，然后运行：
  `ONLY=s06 SEED=7 REV=1 python i2v.py`
- Kaggle：附上数据集 `lam2001/d3650-kf2`，选 GPU T4，按 v7job 的配置推送

进度日志见 `PROGRESS.md`。仓库不含成片、镜头视频、模型权重和任何密钥。
