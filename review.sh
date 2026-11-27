#!/bin/bash
# usage: review.sh sXX URL
s=$1; u=$2; cd /workspace/work/day3650
curl -sL -X POST "$u" -o /tmp/$s.mp4 || exit 1
ffprobe -v error -show_entries stream=width,height,nb_frames -show_entries format=duration -of compact /tmp/$s.mp4
for t in 0.3 1.2 2.0 2.8 3.7; do ffmpeg -v error -y -ss $t -i /tmp/$s.mp4 -frames:v 1 -vf scale=272:480 review/${s}_$t.png; done
ffmpeg -v error -y -i review/${s}_0.3.png -i review/${s}_1.2.png -i review/${s}_2.0.png -i review/${s}_2.8.png -i review/${s}_3.7.png -filter_complex hstack=5 review/${s}_sheet.png
ffmpeg -v error -i /tmp/$s.mp4 -vf "signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=-" -f null - | grep YAVG | awk -F= '{printf "%.0f ", $2}'; echo
