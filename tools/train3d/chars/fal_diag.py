"""Diagnose fal access: storage token + a queue status probe. Prints only server responses (never the key)."""
import os, httpx
key = open(r"T:\dt-work\secrets\fal_key.txt").read().strip()
h = {"Authorization": "Key " + key}
r = httpx.post("https://rest.fal.ai/storage/auth/token?storage_type=fal-cdn-v3", headers=h, json={}, timeout=60)
print("storage token:", r.status_code, r.text[:300].replace(key, "***") if r.status_code != 200 else "ok")
r = httpx.get("https://queue.fal.run/meshy/rigging/requests/00000000-0000-0000-0000-000000000000/status", headers=h, timeout=60)
print("queue probe:", r.status_code, r.text[:300].replace(key, "***"))
