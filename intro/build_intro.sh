#!/usr/bin/env bash
# Builds the intro (~30 s, 1920x1080, 30 fps) with ffmpeg.
# Usage: build_intro.sh album.mp4 wedding_original.jpg wedding_restored.jpg wedding_animated.mp4 title-alpha.mov out.mp4
# Sequence: album 8 s -> original photo (portrait on a dark background) -> restored -> animated 16:9 clip -> title on top.
set -euo pipefail
ALB=$1; ORIG=$2; REST=$3; ANIM=$4; TIT=$5; OUT=$6
BG=0x120e0c
FULL="scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,setsar=1,fps=30,format=yuv420p"
# vertical photo: height 1000 centred on dark background, slow push-in
PORT="scale=-2:2000,zoompan=z='1+0.0006*on':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=DUR:s=WxH:fps=30"
ffmpeg -y -loglevel error \
 -i "$ALB" -loop 1 -i "$ORIG" -loop 1 -i "$REST" -i "$ANIM" -i "$TIT" \
 -filter_complex "
 [0:v]$FULL,trim=0:8,setpts=PTS-STARTPTS[a];
 [1:v]scale=-2:1000,setsar=1,pad=1920:1080:(ow-iw)/2:(oh-ih)/2:color=$BG,fps=30,trim=0:5,setpts=PTS-STARTPTS,zoompan=z='1+0.0005*on':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s=1920x1080:fps=30,format=yuv420p[o];
 [2:v]scale=-2:1000,setsar=1,pad=1920:1080:(ow-iw)/2:(oh-ih)/2:color=$BG,fps=30,trim=0:4.5,setpts=PTS-STARTPTS,zoompan=z='1.025+0.0005*on':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s=1920x1080:fps=30,format=yuv420p[r];
 [3:v]$FULL,setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration=10[m];
 [a][o]xfade=transition=fade:duration=1.5:offset=6.5[ao];
 [ao][r]xfade=transition=fade:duration=1.5:offset=10[aor];
 [aor][m]xfade=transition=fade:duration=1.5:offset=13[seq];
 [seq]trim=0:30,setpts=PTS-STARTPTS,split[b1][b2];
 [b2]trim=19:30,setpts=PTS-STARTPTS,eq=brightness=-0.15,gblur=sigma=5[dark];
 [b1]trim=0:20,setpts=PTS-STARTPTS[pre];
 [pre][dark]xfade=transition=fade:duration=1.5:offset=18.5[sv];
 [4:v]setpts=PTS-STARTPTS+19.5/TB[t];
 [sv][t]overlay=0:0:eof_action=pass,fade=t=in:d=1:st=0,fade=t=out:d=1.5:st=28.5,format=yuv420p[v]" \
 -map "[v]" -t 30 -r 30 -c:v libx264 -crf 16 -preset slow -pix_fmt yuv420p -an "$OUT"
