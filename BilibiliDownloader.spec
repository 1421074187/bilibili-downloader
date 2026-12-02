# -*- mode: python ; coding: utf-8 -*-
a = Analysis(["bilibili_downloader.py"], binaries=[("ffmpeg.exe", ".")])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="B站下载器", console=False)
