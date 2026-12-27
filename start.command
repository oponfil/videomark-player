#!/bin/zsh
# Double-click to start the player. The video folder is the first argument; without it,
# the last folder is used, or you are asked to choose one. Keep the Terminal window open.
APP="$(cd "$(dirname "$0")" && pwd)"
DIR="$1"
[ -z "$DIR" ] && [ -f "$APP/.last_folder" ] && DIR="$(cat "$APP/.last_folder")"
if [ -z "$DIR" ] || [ ! -d "$DIR" ]; then
  DIR="$(osascript -e 'POSIX path of (choose folder with prompt "Folder with videos to review")' 2>/dev/null)" || exit 1
fi
echo "$DIR" > "$APP/.last_folder"
export PATH="$HOME/.local/bin:$HOME/.pixi/bin:/opt/homebrew/bin:$PATH"
PY="$HOME/.local/share/uv/tools/mlx-whisper/bin/python"   # the Python that has mlx-whisper
[ -x "$PY" ] || PY="$(command -v python3)"
(sleep 1.5; open "http://127.0.0.1:8765/") &
exec "$PY" "$APP/server.py" "$DIR"
