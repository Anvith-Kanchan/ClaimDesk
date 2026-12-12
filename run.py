"""Entry point for ClaimDesk.

Usage:  python run.py            -> http://127.0.0.1:8000
        PORT=9000 python run.py
"""
import os

from server import app, start_sla_scheduler

if __name__ == "__main__":
    start_sla_scheduler()
    app.run(
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "8000")),
        debug=False,
    )
