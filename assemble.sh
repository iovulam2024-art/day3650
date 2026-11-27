#!/bin/bash
# Usage: ./assemble.sh  (expects clips/s01.mp4..s16.mp4 from Wan I2V, audio/score.wav)
# Timeline: 1.5s black open, 16 shots x 4.0s (trim to 4.0s, upscale to 1080x1920), 5.5s end card -> 71s
set -e
cd /workspace/work/day3650
mkdir -p build
if [ -z "$SKIP" ]; then
for i in $(seq -w 1 16); do
  ffmpeg -v error -y -i clips/s$i.mp4 -t 4.0 -vf "scale=1080:1920:flags=lanczos,fps=24,setsar=1,format=yuv420p" -an -c:v libx264 -crf 16 -preset slow build/s$i.mp4
done
# open black and end card (last frame of s16 fades to black + title)
ffmpeg -v error -y -f lavfi -i color=black:s=1080x1920:r=24:d=1.5 -c:v libx264 -pix_fmt yuv420p build/open.mp4
ffmpeg -v error -y -sseof -0.05 -i build/s16.mp4 -frames:v 1 build/last.png
FONT=$(fc-list :lang=zh -f "%{file}\n" | head -1)
ffmpeg -v error -y -loop 1 -i build/last.png -t 5.5 -vf "fps=24,fade=out:st=1.2:d=1.3,drawtext=fontfile='$FONT':text='第 3650 天':fontcolor=white:fontsize=96:x=(w-tw)/2:y=(h-th)/2:alpha='if(lt(t,2.6),0,if(lt(t,3.4),(t-2.6)/0.8,1))',format=yuv420p" -c:v libx264 -crf 16 build/end.mp4
fi
# concat with dissolves at flashback in/out (s02->s03, s05->s06) via xfade chain
INPUTS="-i build/open.mp4"; for i in $(seq -w 1 16); do INPUTS="$INPUTS -i build/s$i.mp4"; done; INPUTS="$INPUTS -i build/end.mp4"
ffmpeg -v error -y $INPUTS -i audio/score.wav -filter_complex "$(python3 - <<'P'
durs=[1.5]+[4.0]*16+[5.5]
fx={2:'fadewhite',5:'dissolve',9:'dissolve',12:'fadeblack'}  # transition after clip index (1-based shot) -> type
parts=[f'[{k}:v]setsar=1,fps=24,settb=AVTB,format=yuv420p[i{k}]' for k in range(18)]; cur='[i0]'; t=1.5
for k in range(1,18):
    d=0.5 if (k-1) in fx else 0.0
    if d:
        off=t-d; out=f'[v{k}]'; parts.append(f"{cur}[i{k}]xfade=transition={fx[k-1]}:duration={d}:offset={off:.3f}{out}"); t=off+durs[k]
    else:
        out=f'[v{k}]'; parts.append(f"{cur}[i{k}]concat=n=2:v=1:a=0{out}"); t+=durs[k]
    cur=out
print(';'.join(parts)+f";{cur}format=yuv420p[vout]")
P
)" -map "[vout]" -map 18:a -c:v libx264 -crf 17 -preset medium -c:a aac -b:a 256k -shortest -movflags +faststart /tmp/final_3650.mp4 && cp /tmp/final_3650.mp4 final_3650.mp4
ffprobe -v error -show_entries format=duration -of csv=p=0 final_3650.mp4
