import gzip
import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
from datetime import datetime
from http.client import HTTPException
from itertools import count
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


SITE = 'https://www.bilibili.com/'
API = 'https://api.bilibili.com'
USER_AGENT = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
              '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')
MIXIN_KEY_ORDER = (
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
    33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40,
    61, 26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11,
    36, 20, 34, 44, 52,
)


class DownloadError(Exception):
    pass


def open_url(url, referer=SITE, headers=None):
    request_headers = {'User-Agent': USER_AGENT, 'Referer': referer, **(headers or {})}
    return urlopen(Request(url, headers=request_headers), timeout=30)


def read_payload(url, referer=SITE):
    with open_url(url, referer, {'Accept-Encoding': 'gzip'}) as response:
        payload = response.read()
    return gzip.decompress(payload) if payload.startswith(b'\x1f\x8b') else payload


def get_bili_data(url, referer):
    result = json.loads(read_payload(url, referer))
    if result.get('code') != 0:
        raise DownloadError(f"B 站返回：{result.get('message') or '请求失败'}（{result.get('code')}）")
    return result.get('data') or {}


def embedded_json(page, variable):
    match = re.search(rf'window\.{variable}\s*=\s*', page)
    if match:
        try:
            result, _ = json.JSONDecoder().raw_decode(page, match.end())
            if isinstance(result, dict):
                return result
        except json.JSONDecodeError:
            pass
    return {}


def get_video_details(bvid, page_url):
    page = ''
    try:
        page = read_payload(page_url).decode('utf-8', errors='replace')
    except (OSError, EOFError, HTTPException):
        pass
    details = embedded_json(page, '__INITIAL_STATE__').get('videoData') or {}
    if details.get('bvid') == bvid and details.get('cid'):
        return details, page
    return get_bili_data(f'{API}/x/web-interface/view?bvid={bvid}', page_url), page


def get_signed_playback(bvid, cid, page_url):
    nav = json.loads(read_payload(f'{API}/x/web-interface/nav'))
    # 未登录时，nav 仍可在 data 中提供 WBI 签名材料。
    keys = (nav.get('data') or {}).get('wbi_img') or {}
    original_key = ''.join(Path(keys.get(name, '')).stem for name in ('img_url', 'sub_url'))
    if len(original_key) < len(MIXIN_KEY_ORDER):
        raise DownloadError('B 站未返回可用的播放签名。')
    mixin_key = ''.join(original_key[index] for index in MIXIN_KEY_ORDER[:32])
    params = {'bvid': bvid, 'cid': cid, 'fnval': 4048, 'fourk': 1, 'wts': int(time.time())}
    query = urlencode(sorted(params.items()))
    signature = hashlib.md5((query + mixin_key).encode()).hexdigest()
    return get_bili_data(f'{API}/x/player/wbi/playurl?{query}&w_rid={signature}', page_url)


def get_playback(bvid, cid, page_url, page):
    try:
        playback = get_signed_playback(bvid, cid, page_url)
        if playback.get('dash') or playback.get('durl'):
            return playback
        raise DownloadError('B 站未提供可下载的播放地址。')
    except (DownloadError, OSError, EOFError, HTTPException, json.JSONDecodeError):
        # 公开视频页有时会在初始 HTML 中附带播放器数据。
        result = embedded_json(page, '__playinfo__')
        if result.get('code') == 0 and result.get('data'):
            return result['data']
        raise


def stream_urls(stream):
    primary = stream.get('baseUrl') or stream.get('base_url') or stream.get('url')
    backups = stream.get('backupUrl') or stream.get('backup_url') or []
    return list(dict.fromkeys(url for url in [primary, *backups] if url and url.startswith('https://')))


def best_stream(streams, score):
    return max((stream for stream in streams or [] if stream_urls(stream)), key=score, default={})


def download_stream(stream, target, page_url, label, show_status):
    http_code = None
    for url in stream_urls(stream):
        try:
            show_status(f'正在下载{label}…')
            with open_url(url, page_url, {'Range': 'bytes=0-'}) as response, target.open('wb') as file:
                total = int(response.headers.get('Content-Length') or 0)
                if response.status == 206:
                    byte_range = re.fullmatch(r'bytes 0-(\d+)/(\d+)', response.headers.get('Content-Range', ''))
                    if not byte_range or int(byte_range[1]) + 1 != int(byte_range[2]):
                        continue
                    total = int(byte_range[2])
                received = 0
                last_update = 0
                while chunk := response.read(256 * 1024):
                    file.write(chunk)
                    received += len(chunk)
                    now = time.monotonic()
                    if now - last_update >= 0.2:
                        progress = f'{received / total:.0%}' if total else f'{received / 1048576:.1f} MB'
                        show_status(f'正在下载{label} · {progress}')
                        last_update = now
                if received and (not total or received == total):
                    return
        except HTTPError as error:
            http_code = error.code
        except (URLError, TimeoutError, ConnectionError, HTTPException):
            continue
    detail = f'（HTTP {http_code}）' if http_code else ''
    raise DownloadError(f'{label}下载中断或服务器拒绝了请求{detail}，请稍后重试。')


def convert_media(ffmpeg, inputs, output, audio_only):
    command = [ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-y']
    for path in inputs:
        command.extend(['-i', str(path)])
    if audio_only:
        command.extend(['-map', '0:a:0', '-vn', '-c:a', 'libmp3lame', '-b:a', '192k'])
    else:
        audio_input = '1:a:0' if len(inputs) == 2 else '0:a:0?'
        command.extend(['-map', '0:v:0', '-map', audio_input, '-c', 'copy', '-movflags', '+faststart'])
    result = subprocess.run(
        [*command, str(output)], stdin=subprocess.DEVNULL, capture_output=True,
        encoding='utf-8', errors='replace', creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if result.returncode or not output.is_file() or not output.stat().st_size:
        detail = result.stderr.strip().splitlines()[-1:] or ['未生成有效的输出文件。']
        raise DownloadError(f'FFmpeg 处理失败：{detail[0]}')


def save_output(output, folder, title):
    destination = folder / f'{title}{output.suffix}'
    for index in count(2):
        try:
            # Windows 上 rename 在目标已存在时会失败，保留同名文件。
            output.rename(destination)
            return destination
        except FileExistsError:
            destination = folder / f'{title} ({index}){output.suffix}'


def download(bvid, folder, audio_only, show_status):
    ffmpeg_file = Path(__file__).with_name('ffmpeg.exe')
    ffmpeg = str(ffmpeg_file) if ffmpeg_file.is_file() else shutil.which('ffmpeg')
    if not ffmpeg:
        raise DownloadError('找不到 FFmpeg。')

    show_status('正在读取视频信息…')
    page_url = f'{SITE}video/{bvid}/'
    details, page = get_video_details(bvid, page_url)
    cid = details.get('cid')
    if not cid:
        raise DownloadError('B 站未返回视频的播放编号。')

    show_status('正在获取播放地址…')
    playback = get_playback(bvid, cid, page_url, page)
    dash = playback.get('dash') or {}
    audio = best_stream(dash.get('audio'), lambda stream: stream.get('id') or 0)
    video = best_stream(dash.get('video'), lambda stream: (
        stream.get('id') or 0, str(stream.get('codecs') or '').startswith('avc'),
    ))
    combined = playback.get('durl') or []
    use_dash = bool(audio if audio_only else video)
    if not use_dash and (len(combined) != 1 or not stream_urls(combined[0])):
        raise DownloadError('B 站未提供此稿件所需的音视频流。')

    title = re.sub(r'[\\/:*?"<>|\x00-\x1f]', '_', details.get('title') or bvid)
    title = title[:85].strip(' .') or bvid
    if pubdate := details.get('pubdate'):
        title += datetime.fromtimestamp(pubdate).strftime('_%Y-%m-%d')
    title += f'_{bvid}'

    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.bili-', dir=folder) as temporary:
        temp = Path(temporary)
        if use_dash:
            inputs = []
            if not audio_only:
                video_path = temp / 'video.m4s'
                download_stream(video, video_path, page_url, '视频', show_status)
                inputs.append(video_path)
            if audio:
                audio_path = temp / 'audio.m4a'
                download_stream(audio, audio_path, page_url, '音频', show_status)
                inputs.append(audio_path)
        else:
            media_path = temp / 'media.bin'
            download_stream(combined[0], media_path, page_url, '视频', show_status)
            inputs = [media_path]

        show_status('正在转换为 MP3…' if audio_only else '正在生成 MP4…')
        output = temp / ('output.mp3' if audio_only else 'output.mp4')
        convert_media(ffmpeg, inputs, output, audio_only)
        return save_output(output, folder, title)


class DownloaderWindow:
    def __init__(self, root):
        self.root = root
        self.events = queue.SimpleQueue()
        self.busy = False
        self.bvid = tk.StringVar()
        self.mode = tk.StringVar(value='mp3')
        program = Path(sys.executable if getattr(sys, 'frozen', False) else __file__)
        self.folder = tk.StringVar(value=str(program.resolve().parent / 'download'))
        self.status = tk.StringVar(value='')

        root.title('B 站下载器')
        root.minsize(520, 280)
        root.columnconfigure(0, weight=1)
        root.protocol('WM_DELETE_WINDOW', self.close)
        frame = ttk.Frame(root, padding=24)
        frame.grid(sticky='nsew')
        frame.columnconfigure(1, weight=1)

        ttk.Label(frame, text='B 站下载器', font=('Microsoft YaHei UI', 16, 'bold')).grid(
            row=0, column=0, columnspan=3, sticky='w', pady=(0, 16))
        ttk.Label(frame, text='BV 号').grid(row=1, column=0, sticky='w', padx=(0, 12))
        bvid_entry = ttk.Entry(frame, textvariable=self.bvid, width=42)
        bvid_entry.grid(row=1, column=1, columnspan=2, sticky='ew')
        ttk.Label(frame, text='保存到').grid(row=2, column=0, sticky='w', pady=12)
        folder_entry = ttk.Entry(frame, textvariable=self.folder)
        folder_entry.grid(row=2, column=1, sticky='ew', padx=(0, 8))
        browse = ttk.Button(frame, text='浏览…', command=self.choose_folder)
        browse.grid(row=2, column=2, sticky='e')

        ttk.Label(frame, text='格式').grid(row=3, column=0, sticky='w')
        formats = ttk.Frame(frame)
        formats.grid(row=3, column=1, columnspan=2, sticky='w')
        video = ttk.Radiobutton(formats, text='视频（MP4）', value='mp4', variable=self.mode)
        audio = ttk.Radiobutton(formats, text='音频（MP3）', value='mp3', variable=self.mode)
        video.pack(side='left', padx=(0, 16))
        audio.pack(side='left')

        button = ttk.Button(frame, text='开始下载', command=self.start)
        button.grid(row=4, column=0, columnspan=3, sticky='w', pady=(16, 8))
        status_label = ttk.Label(frame, textvariable=self.status, wraplength=470, justify='left')
        status_label.grid(row=5, column=0, columnspan=3, sticky='w')
        frame.bind('<Configure>', lambda event: status_label.configure(wraplength=event.width - 48))
        self.controls = (bvid_entry, folder_entry, browse, video, audio, button)
        root.bind('<Return>', self.start)
        bvid_entry.focus_set()
        root.after(100, self.poll)

    def choose_folder(self):
        current = Path(self.folder.get().strip()).expanduser()
        folder = filedialog.askdirectory(parent=self.root, title='选择保存位置',
                                         initialdir=current if current.is_dir() else current.parent)
        if folder:
            self.folder.set(folder)

    def start(self, _event=None):
        if self.busy:
            return
        bvid = self.bvid.get().strip()
        if not re.fullmatch(r'(?i:BV)[0-9A-Za-z]{10}', bvid):
            self.status.set('请输入完整的 BV 号，例如 BV1GJ411x7h7。')
            self.controls[0].focus_set()
            return
        folder = self.folder.get().strip()
        if not folder or not Path(folder).is_absolute():
            self.status.set('请选择保存文件夹，或输入它的完整路径。')
            self.controls[1].focus_set()
            return

        self.busy = True
        for control in self.controls:
            control.state(['disabled'])
        self.status.set('正在准备下载…')
        threading.Thread(target=self.run_download,
                         args=('BV' + bvid[2:], Path(folder), self.mode.get() == 'mp3')).start()

    def run_download(self, bvid, folder, audio_only):
        try:
            output = download(bvid, folder, audio_only, lambda status: self.events.put((False, status)))
            message = f'已保存\n{output}'
        except HTTPError as error:
            message = f'下载失败：B 站返回 HTTP {error.code}。'
        except (URLError, TimeoutError, ConnectionError, HTTPException):
            message = '下载失败：连接 B 站超时或中断。'
        except json.JSONDecodeError:
            message = '下载失败：B 站未返回有效的播放数据。'
        except (DownloadError, OSError) as error:
            message = f'下载失败：{error}'
        except Exception as error:
            message = f'下载失败：{type(error).__name__} · {error}'
        self.events.put((True, message))

    def poll(self):
        while not self.events.empty():
            done, status = self.events.get_nowait()
            self.status.set(status)
            if done:
                self.busy = False
                for control in self.controls:
                    control.state(['!disabled'])
        self.root.after(100, self.poll)

    def close(self):
        if self.busy:
            messagebox.showinfo('正在处理', '当前任务结束后即可关闭窗口。', parent=self.root)
        else:
            self.root.destroy()


if __name__ == '__main__':
    root = tk.Tk()
    DownloaderWindow(root)
    root.mainloop()
