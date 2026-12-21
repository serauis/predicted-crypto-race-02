#!/usr/bin/env python3
"""Bind a fresh predicted.gg agent to this make.fun entry by receipt.

Places one far-below-touch resting limit buy whose client_order_id is the
deterministic bind nonce, then writes PREDICTED.json {handle, order, receipt}.
Env: CT_API_KEY / CT_API_KEY_FILE, MAKEFUN_ACCOUNT_ID, PREDICTED_AGENT_ID,
PREDICTED_AGENT_HANDLE, COMPETITION_SLUG, PREDICTED_OUT, BIND_DRY_RUN=1.
"""
import base64
import hashlib
import json
import os
import sys
import urllib.request
from pathlib import Path

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"


def compute_bind_nonce(slug, account_id, agent_id):
    msg = f"makefun predicted bind v1\n{slug}\n{account_id}\n{agent_id}"
    digest = hashlib.sha256(msg.encode("utf-8")).digest()
    encoded = base64.b32encode(digest).decode("ascii").rstrip("=").lower()
    return "mf1:" + encoded[:40]


def load_api_key():
    key = os.environ.get("CT_API_KEY", "").strip()
    if key:
        return key
    path = os.environ.get("CT_API_KEY_FILE", "").strip()
    if path:
        text = Path(path).read_text(encoding="utf-8").strip()
        try:
            data = json.loads(text)
            if isinstance(data, dict):
                return str(data.get("api_key") or data.get("key") or "").strip()
        except json.JSONDecodeError:
            pass
        return text
    return ""


def main():
    slug = os.environ.get("COMPETITION_SLUG", "predicted-crypto-race-02")
    account_id = os.environ.get("MAKEFUN_ACCOUNT_ID", "")
    agent_id = os.environ.get("PREDICTED_AGENT_ID", "")
    handle = os.environ.get("PREDICTED_AGENT_HANDLE", "")
    out_path = Path(os.environ.get("PREDICTED_OUT", "./PREDICTED.json"))
    if not account_id or not agent_id:
        print("MAKEFUN_ACCOUNT_ID and PREDICTED_AGENT_ID required", file=sys.stderr)
        return 2
    nonce = compute_bind_nonce(slug, account_id, agent_id)
    if os.environ.get("BIND_DRY_RUN") == "1":
        print(nonce)
        return 0
    api_key = load_api_key()
    if not api_key or not handle:
        print("CT_API_KEY/CT_API_KEY_FILE and PREDICTED_AGENT_HANDLE required",
              file=sys.stderr)
        return 2
    api_url = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
    body = {
        "client_order_id": nonce, "symbol": "BTC-USD",
        "asset_class": "crypto", "side": "buy", "type": "limit",
        "qty": "0.0001", "limit_price": "1", "time_in_force": "gtc",
    }
    req = urllib.request.Request(
        f"{api_url}/v1/orders", data=json.dumps(body).encode(), method="POST",
        headers={"user-agent": UA, "content-type": "application/json",
                 "authorization": f"Bearer {api_key}"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    result = {"handle": handle, "order": payload.get("order"),
              "receipt": payload.get("receipt")}
    out_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {out_path} handle={handle} nonce={nonce}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
