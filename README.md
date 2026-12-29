# VideoMark Player

A local player for reviewing video drafts. Put a mark at the right second and say what to fix. Your voice is transcribed on your own computer with Whisper, and the marks are saved next to the video as a plain text file that you can hand to an editor or an AI assistant.

![VideoMark Player with a video on the left and marks with comments on the right](docs/screenshot.png)

## Requirements

- Python 3.9 or newer and [ffmpeg](https://ffmpeg.org/) in `PATH`.
- For voice comments, a Whisper package:
  - macOS on Apple Silicon: `uv tool install mlx-whisper`
  - Windows: `pip install faster-whisper`. An NVIDIA GPU makes it faster; without one it runs on the CPU.

Without Whisper the player still works: you can type comments, and voice recordings are saved without text. The Whisper model is downloaded from the internet on first use. After that, nothing leaves your computer.

## Start

- macOS: double-click `start.command` and choose the folder with your videos. The next start uses the same folder.
- Windows: double-click `start.cmd` and choose the folder, or drop the folder on the file.
- Terminal: `python server.py "path/to/videos"`, then open http://127.0.0.1:8765/.

The list shows `.mp4`, `.mov` and `.webm` files from that folder, newest first.

## Controls

| Key | Action |
| --- | --- |
| `←` `→` | 3 seconds back or forward, 15 with `Shift` |
| `Space` | Play or pause |
| `M` | Add a mark |
| `C` | Copy the current time |
| `F` | Full screen |

Choose the playback speed, from 0.5× to 3×, in the list above the video.

The **+ Mark and voice** button adds a mark and starts recording. Click it again to stop, and the text appears in the mark.

The clock button on a mark inserts the current time into its text, for example to show where a cut ends.

Drag the left edge of the marks panel to make it wider or narrower. The width is remembered, and a double-click on the edge resets it.

The interface is in English. The **RU** button in the top right corner of the player switches it to Russian, **EN** switches it back, and the choice is remembered.

## Where the marks are saved

The player creates a `Marks` folder next to your videos:

- `Marks.md`: all marks by file and time, easy to read
- `marks.json`: the same data for programs
- `voice/`: the original voice recordings
- `backup/`: earlier copies of `marks.json`, made every 10 minutes of work and before several marks are removed at once; the last 50 are kept

## Settings

Optional environment variables:

| Variable | Meaning |
| --- | --- |
| `REVIEW_LANG` | Speech language, such as `en` or `ru`. Detected automatically by default. |
| `REVIEW_PROMPT` | Names and terms from the video, to help transcription. |
| `WHISPER_MODEL` | faster-whisper model on Windows, `large-v3-turbo` by default, the same as on macOS. |
| `VIDEOMARK_PORT` | Port for `server.py`, 8765 by default. The start scripts always open 8765. |

The server listens only on this computer and rejects requests from other websites.

## Files

- `player.html`: the page
- `server.py`: the server and transcription
- `start.command`, `start.cmd`: launchers for macOS and Windows
- `tests/`: server tests, run with `python -m unittest discover tests`

## License

[MIT](LICENSE)
