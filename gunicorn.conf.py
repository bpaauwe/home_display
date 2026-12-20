# One worker so there is exactly one ISY websocket and one calendar
# download loop. Threads serve the page, the API and the long-lived
# Server-Sent Events streams (one thread per open display).
import os

from dotenv import load_dotenv

# Ignore a SCRIPT_NAME inherited from Synology's Task Scheduler (see main.py).
os.environ.pop("SCRIPT_NAME", None)

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

bind = "0.0.0.0:" + os.environ.get("PORT", "8000")
workers = 1
worker_class = "gthread"
threads = 16
# SSE responses stay open; keepalives are sent every 15 s.
timeout = 0
graceful_timeout = 5
accesslog = None
