# Download Anything

A multi-segment Windows desktop download manager built with Python 3.11+, CustomTkinter, `requests`, SQLite, `ThreadPoolExecutor`, `yt-dlp`, and `pystray`, paired with a Manifest V3 Chrome/Edge extension.

## 1. Setup & Run from Source

```bash
cd download_anything
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

Optional: Place `ffmpeg.exe` on your system `PATH` (or alongside `DownloadAnything.exe`) to enable adaptive HD video+audio merging with `yt-dlp`.

## 2. Package as a Single Executable (`DownloadAnything.exe`)

First generate `assets/icon.ico` using the built-in brand icon generator:

```bash
python -c "from utils import create_brand_icon; from pathlib import Path; Path('assets').mkdir(exist_ok=True); create_brand_icon(256).save('assets/icon.ico', format='ICO', sizes=[(16,16),(32,32),(48,48),(64,64),(128,128),(256,256)])"
```

Then build the single-file Windows executable with PyInstaller:

```bash
pyinstaller --noconfirm --onefile --windowed --name "DownloadAnything" --icon "assets/icon.ico" --collect-all customtkinter --collect-all yt_dlp --hidden-import pystray._win32 main.py
```

The standalone executable will be generated at `dist/DownloadAnything.exe`.

## 3. Load the Unpacked Chrome / Edge Extension

1. Launch **Download Anything** and click **Browser Ext** in the top toolbar to view your active **Port** (`127.0.0.1`) and **API Token**.
2. Open `chrome://extensions` (Chrome) or `edge://extensions` (Microsoft Edge).
3. Enable **Developer mode** (top-right toggle).
4. Click **Load unpacked** and select the `download_anything/extension` folder.
5. Pin **Download Anything** from the extensions menu, open its popup, paste your **Port** and **API Token**, and click **Save & Test**.
