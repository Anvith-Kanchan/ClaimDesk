"""Serve the ClaimDesk customer UI on its own port.

The browser app is static; it calls the API on :8000 with credentialed
requests. Keeping the page on :3000 and the API on :8000 matches the required
three-service layout:

  customer UI  :3000  (this file)
  API/backend  :8000  (run.py / server.py)
  ops          :3001  (ops_server.py)

Usage:  python customer_server.py          -> http://127.0.0.1:3000
        CUSTOMER_PORT=3100 python customer_server.py
"""
import os

from flask import Flask, jsonify, send_from_directory

from db import BASE_DIR

CUSTOMER_DIR = os.path.join(BASE_DIR, "customer")

app = Flask(__name__, static_folder=None)


@app.get("/")
def index():
    return send_from_directory(CUSTOMER_DIR, "index.html")


@app.get("/health")
def health():
    return jsonify({"ok": True, "service": "claimdesk-customer-ui"})


if __name__ == "__main__":
    app.run(
        host=os.environ.get("CUSTOMER_HOST", "127.0.0.1"),
        port=int(os.environ.get("CUSTOMER_PORT", "3000")),
        debug=False,
    )
