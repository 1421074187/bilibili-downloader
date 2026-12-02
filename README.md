# B 站下载器 · Bilibili Downloader

[English](#english)

## 中文

Windows 桌面工具。输入 B 站视频的 BV 号，将可访问的内容保存为 MP3 音频或 MP4 视频。

### 下载和使用

1. 在 [GitHub Releases](https://github.com/1421074187/bilibili-downloader/releases/latest) 的 **Assets** 中下载 `BilibiliDownloader-windows-x64.zip`。
2. 解压后双击 `B站下载器.exe`。发布包的 EXE 已内置用于转换的 FFmpeg。
3. 输入完整的 BV 号，选择 MP3 或 MP4，点击「开始下载」。默认保存到 EXE 同级的 `download` 文件夹，也可以点「浏览」更换位置。

程序需要联网。可下载范围取决于 B 站返回的播放流。请下载你有权保存的内容。

### 从源码运行和打包

安装带 Tkinter 的 Windows Python 3.11。将 Windows x64 版 [FFmpeg](https://ffmpeg.org/download.html#build-windows) 的 `ffmpeg.exe` 放在 `bilibili_downloader.py` 同级。使用源码模式时，也可以把 FFmpeg 加入 PATH。

```powershell
py -3.11 bilibili_downloader.py
py -3.11 -m pip install PyInstaller
py -3.11 -m PyInstaller BilibiliDownloader.spec
```

打包输出位于 `dist/B站下载器.exe`。旧版命令行脚本是 `download music.py`，运行需要另装 `requests`，并将 FFmpeg 和 FFprobe 加入 PATH。FFmpeg 许可证和源码见 [第三方说明](THIRD-PARTY.md)。

## English

A Windows desktop tool that saves accessible Bilibili videos as MP3 audio or MP4 video using a BV ID.

### Download and use

1. Download `BilibiliDownloader-windows-x64.zip` from **Assets** on [GitHub Releases](https://github.com/1421074187/bilibili-downloader/releases/latest).
2. Extract the ZIP and double-click `B站下载器.exe`. The release executable includes FFmpeg for media conversion.
3. Enter the full BV ID, select MP3 or MP4, and click **Start download** (开始下载). Files go to the `download` folder next to the EXE by default. Use **Browse** (浏览) to choose another location.

The app requires internet access. Downloads depend on the playback streams Bilibili makes available. Only download content you have permission to save.

### Run and build from source

Install Windows Python 3.11 with Tkinter. Put the Windows x64 `ffmpeg.exe` from [FFmpeg](https://ffmpeg.org/download.html#build-windows) next to `bilibili_downloader.py`. When running from source, you can also add FFmpeg to PATH.

```powershell
py -3.11 bilibili_downloader.py
py -3.11 -m pip install PyInstaller
py -3.11 -m PyInstaller BilibiliDownloader.spec
```

The build generates `dist/B站下载器.exe`. The older command-line entry point, `download music.py`, requires `requests` and both FFmpeg and FFprobe on PATH. See the [third-party notices](THIRD-PARTY.md) for the FFmpeg license and source.
