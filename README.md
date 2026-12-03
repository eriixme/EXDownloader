# EXDownloader | YouTube Downloader

![EXDownloader showcase](assets/exdownloader-showcase.webp)

A lightweight Windows desktop app for downloading YouTube videos and audio, powered by [yt-dlp](https://github.com/yt-dlp/yt-dlp).

## Features

- Download videos as MP4 with Best, 1080p, 720p, 480p, and 360p quality options
- Extract audio as MP3 (128, 192, or 320 kbps)
- Optional HTTP/SOCKS proxy support
- Automatic retry without the configured proxy after certain network errors
- Download progress, speed, and estimated time remaining
- Choose a download folder and open it from the app
- Native desktop window using pywebview, with a browser fallback
- Local-only web server bound to `127.0.0.1`

## Download for Windows

Download the latest `EXDownloader.exe` from the project's **GitHub Releases** page. The executable is not committed to this source repository.

**FFmpeg is required** for MP3 extraction and for merging separate video/audio streams. Install it and make sure `ffmpeg` is available on your system PATH. For example, on Windows:

```powershell
winget install Gyan.FFmpeg
```

## Run from source

1. Install Python.
2. Clone this repository and open its folder in a terminal.
3. Install dependencies:

   ```bash
   python -m pip install -r requirements.txt
   ```

4. Start the desktop app:

   ```bash
   python app.py
   ```

To run the browser-based fallback/server mode instead:

```bash
python server.py
```

## Build the Windows executable

On Windows, double-click `build_exe.bat`, or run it from Command Prompt:

```bat
build_exe.bat
```

The single-file executable will be created at:

```text
dist\EXDownloader.exe
```

The build script installs the dependencies and PyInstaller automatically.

## Proxy configuration

If YouTube is not reachable directly, enter a proxy URL in the app, for example:

```text
socks5://127.0.0.1:10808
```

Use the address and port provided by your own proxy software. A proxy is optional.

## Project structure

| File | Purpose |
| --- | --- |
| `app.py` | Desktop entry point and pywebview window |
| `server.py` | Local HTTP API and yt-dlp download engine |
| `index.html` | Application interface |
| `icon.ico` | Application icon |
| `requirements.txt` | Python dependencies |
| `build_exe.bat` | Windows executable build script |
| `EXDownloader.spec` | PyInstaller configuration |

## Notes

- The local server listens on the loopback interface (`127.0.0.1`), not on your public network interface.
- Download availability and format selection depend on YouTube and yt-dlp behavior and may change over time.
- Only download content that you own or are authorized to download. You are responsible for complying with applicable laws and the terms of service of the websites you use.

## AI Assistance

AI tools were used as assistants during the development process, including **ChatGPT**, **Claude**, and **Z.AI**. The project was reviewed, tested, and finalized by the developer.

## License

No license has been specified yet. Until a license is added, do not assume that this repository grants permission to reuse, modify, or redistribute the source code.
