import argparse
import json
import logging
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import time
import urllib.request

from board_credentials import DATA, get_key, save_key, get_airlabs_key, save_airlabs_key, get_key_2, save_key_2

ROOT = Path(__file__).resolve().parent
PYTHON = Path(r"D:\anaconda\python.exe")
ENGINE = Path(r"D:\steam\steamapps\common\wallpaper_engine\wallpaper64.exe")
PROJECT = ENGINE.parent / "projects" / "myprojects" / "FlightBoard-HTML-v5"
TOKEN_FILE = DATA / "board_token.txt"
NO_WINDOW = subprocess.CREATE_NO_WINDOW

logging.basicConfig(filename=DATA / "launcher.log", encoding="utf-8",
                    level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def setup_key():
    import tkinter as tk
    from tkinter import messagebox
    import webbrowser
    window=tk.Tk()
    window.title("FlightBoard | 数据源密钥")
    window.resizable(False,False)
    window.attributes("-topmost",True)
    tk.Label(window,text="留空可保留现有密钥。密钥仅保存在本机。").pack(padx=24,pady=(16,8))
    tk.Label(window,text="飞常准 1 号 MCP Key").pack()
    vf=tk.Entry(window,show="*",width=44)
    vf.pack(padx=24,pady=5)
    tk.Label(window,text="飞常准 2 号 MCP Key").pack()
    vf2=tk.Entry(window,show="*",width=44)
    vf2.pack(padx=24,pady=5)
    tk.Label(window,text="AirLabs API Key").pack()
    air=tk.Entry(window,show="*",width=44)
    air.pack(padx=24,pady=5)
    tk.Button(window,text="申请 AirLabs 免费密钥",command=lambda:webbrowser.open("https://www.airlabs.co/signup")).pack(pady=4)
    def save():
        try:
            if vf.get().strip(): save_key(vf.get().strip())
            if vf2.get().strip(): save_key_2(vf2.get().strip())
            if air.get().strip(): save_airlabs_key(air.get().strip())
        except OSError:
            messagebox.showerror("FlightBoard","无法保存密钥。",parent=window)
            return
        window.destroy()
    tk.Button(window,text="保存并关闭",command=save).pack(pady=(6,16))
    window.bind("<Return>",lambda event:save())
    air.focus_set()
    window.mainloop()


def prepare_project():
    if not TOKEN_FILE.exists():
        TOKEN_FILE.write_text(secrets.token_urlsafe(32), encoding="ascii")
    token = TOKEN_FILE.read_text(encoding="ascii").strip()
    source = (ROOT / "index.html").read_text(encoding="utf-8-sig")
    marker="/*BOARD_CONNECTION*/ {base:'',token:'__BOARD_TOKEN__'}"
    if marker not in source:
        raise RuntimeError("The HTML connection marker has changed.")
    connection=json.dumps({"base":"http://127.0.0.1:8380","token":token})
    source=source.replace(marker,connection)
    PROJECT.mkdir(parents=True, exist_ok=True)
    (PROJECT / "index.html").write_text(source, encoding="utf-8")
    shutil.copytree(ROOT / "airline-logos" / "svg", PROJECT / "airline-logos" / "svg", dirs_exist_ok=True)
    shutil.copy2(ROOT / "airline-logos" / "SOURCES.md", PROJECT / "airline-logos" / "SOURCES.md")
    shutil.copy2(ROOT / "airline-logos" / "manifest.json", PROJECT / "airline-logos" / "manifest.json")
    shutil.copy2(ROOT / "fonts" / "Segment7-LICENSE.txt", PROJECT / "Segment7-LICENSE.txt")
    project = {"title": "FlightBoard HTML v4", "type": "web", "file": "index.html",
               "contentrating": "Everyone", "version": 0,
               "general": {"properties": {}}}
    (PROJECT / "project.json").write_text(json.dumps(project, indent=2), encoding="utf-8")


def healthy():
    try:
        with urllib.request.urlopen("http://127.0.0.1:8380/health", timeout=1) as response:
            return response.read() == b"FlightBoard-HTML-v5"
    except OSError:
        return False


def engine_running():
    output = subprocess.check_output(["tasklist", "/FI", "IMAGENAME eq wallpaper64.exe", "/NH"],
                                     creationflags=NO_WINDOW)
    return b"wallpaper64.exe" in output.lower()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--startup", action="store_true")
    parser.add_argument("--setup-key", action="store_true")
    args = parser.parse_args()
    if args.setup_key or (not args.startup and not get_key()):
        setup_key()
    prepare_project()
    if not healthy():
        with (DATA / "board-service.log").open("ab") as log:
            subprocess.Popen([str(PYTHON), "-u", str(ROOT / "board.py"), "--no-browser"],
                             cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                             creationflags=NO_WINDOW)
        for _ in range(30):
            if healthy():
                break
            time.sleep(0.5)
        else:
            raise RuntimeError("Local service did not start. See board-service.log.")
    if not engine_running():
        subprocess.Popen([str(ENGINE)], cwd=ENGINE.parent, creationflags=NO_WINDOW)
        for _ in range(60):
            if engine_running():
                break
            time.sleep(1)
        else:
            raise RuntimeError("Wallpaper Engine did not start.")
    time.sleep(3)
    subprocess.Popen([str(ENGINE), "-control", "openWallpaper", "-file",
                      str(PROJECT / "project.json"), "-monitor", "0"],
                     cwd=ENGINE.parent, creationflags=NO_WINDOW)
    logging.info("Service ready; sent wallpaper command to monitor 0.")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        logging.exception("Launch failed")
