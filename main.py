"""Start the display server: python3 main.py

Runs the app under gunicorn with the settings in gunicorn.conf.py (one
worker, threads for the SSE streams). Handy for a boot task, such as the
Synology Task Scheduler, that just runs a Python file.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

if __name__ == "__main__":
    # Synology's Task Scheduler passes DSM's own CGI variables to the task.
    # gunicorn treats SCRIPT_NAME as the app's URL prefix and then rejects
    # every request ("Request path '/' does not start with SCRIPT_NAME").
    os.environ.pop("SCRIPT_NAME", None)
    os.chdir(HERE)  # so .env and the app are found from a boot task
    sys.path.insert(0, HERE)
    from gunicorn.app.wsgiapp import run

    sys.argv = ["gunicorn", "-c", os.path.join(HERE, "gunicorn.conf.py"), "wsgi:app"]
    sys.exit(run())
