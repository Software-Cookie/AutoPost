"""Start AutoPost and open it in the browser."""
import sys
import threading
import webbrowser

import uvicorn

from autopost.app import BASE_URL, PORT, app

if __name__ == "__main__":
    if "--no-browser" not in sys.argv:
        threading.Timer(1.5, webbrowser.open, args=(BASE_URL,)).start()
    print(f"\n  AutoPost is running at {BASE_URL}\n  Keep this window open (scheduled posts need it). Press Ctrl+C to stop.\n")
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
