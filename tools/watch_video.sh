#!/usr/bin/env bash
# watch_video.sh — 让 LLM "看"视频 / 审 AI 镜头。优先用 crv（claude-real-video），没有就用纯 ffmpeg 等价实现。
#
#   watch_video.sh watch <video|url> [out]      # 看视频：场景感知抽帧 + 去重 + 3x3 接触表（+ crv 时有转录）
#   watch_video.sh qa    <shot.mp4>  [out]      # 审片：亮度/帧差/饱和度/scene 序列 + 问题清单 + 审片接触表
#   watch_video.sh cut   <a.mp4> <b.mp4> [out]  # 剪切点：A 末帧 vs B 首帧 并排 + 色彩跳变
#   watch_video.sh dense <shot.mp4>  [out]      # crv 审片档：不去重太狠（每 0.25s 一帧，dedup 2%）
#
# 源视频只读；所有输出写到 out（默认 /workspace/work/review-out/<名字>）。
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
export PATH="$HOME/.local/bin:$PATH"
cmd="${1:-}"; shift || true
name() { b="$(basename "${1%%\?*}")"; echo "${b%.*}"; }
has_crv() { command -v crv >/dev/null 2>&1 || pip install -q "claude-real-video" >/dev/null 2>&1; command -v crv >/dev/null 2>&1; }

case "$cmd" in
  watch)
    src="$1"; out="${2:-/workspace/work/review-out/$(name "$src")-watch}"
    if has_crv; then
      CRV_NO_MEMORY=1 crv "$src" -o "$out" --overwrite --grid ${CRV_ARGS:-}
    else
      [[ "$src" == http* ]] && { echo "无 crv 时不支持 URL，先 yt-dlp 下载"; exit 2; }
      python3 "$HERE/shot_qa.py" watch "$src" -o "$out"
    fi ;;
  dense)
    src="$1"; out="${2:-/workspace/work/review-out/$(name "$src")-dense}"
    if has_crv; then
      CRV_NO_MEMORY=1 crv "$src" -o "$out" --overwrite --no-transcribe --grid \
        --fps-floor 0.25 --dedup-threshold 2 --dedup-window 1 --frame-width 720 --report ${CRV_ARGS:-}
    else
      python3 "$HERE/shot_qa.py" watch "$src" -o "$out" --fps-floor 0.25 --dedup 2 --window 1 --width 720
    fi ;;
  qa)
    src="$1"; out="${2:-/workspace/work/review-out/$(name "$src")-qa}"
    python3 "$HERE/shot_qa.py" qa "$src" -o "$out" ;;
  cut)
    a="$1"; b="$2"; out="${3:-/workspace/work/review-out/cut-$(name "$a")-$(name "$b")}"
    python3 "$HERE/shot_qa.py" cut "$a" "$b" -o "$out" ;;
  *) sed -n '2,12p' "$0"; exit 1 ;;
esac
