"""Start one local server and open the browser only after a successful health check."""
import json
import socket
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
import uvicorn

ROOT=Path(__file__).resolve().parent
def main():
    if not (ROOT/"frontend/dist/index.html").is_file():
        raise SystemExit("Frontend build missing")
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1",8000))==0:
            raise SystemExit("Port 8000 is already in use. Close the previous HMS window first.")
    def open_when_ready():
        for _ in range(120):
            try:
                with urllib.request.urlopen("http://127.0.0.1:8000/api/health",timeout=1) as r:
                    if json.load(r).get("version")=="0.2.0":
                        webbrowser.open("http://127.0.0.1:8000");return
            except Exception: pass
            time.sleep(.5)
    threading.Thread(target=open_when_ready,daemon=True).start()
    print("Keep this window open. Ctrl+C stops HMS.",flush=True)
    uvicorn.run("backend.app.main:app",host="127.0.0.1",port=8000)
if __name__=="__main__": main()
