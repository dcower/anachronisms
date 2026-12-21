set -eu
v=$1
vid=out/anachronistic_v$v.mp4
uv run --offline -p 3.11 --with numpy --with pillow launch_edit.py "$v" --preset medium > critique/v${v}_render.log
ffprobe -v error -show_entries stream=codec_name,duration,nb_frames:format=size -of compact "$vid"
ffmpeg -v error -i "$vid" -vf "fps=$2,scale=320:320:flags=lanczos,tile=5x5" -frames:v 1 -y critique/v${v}_grid.png
ffmpeg -i "$vid" -vn -af loudnorm=print_format=json -f null - 2>&1 | grep -E 'input_i|input_tp'
