"""Downloads the 1min NIFTY candles the other scripts here read, into /tmp/sbt/data. Resumable."""
import gzip, json, os, sys, time, urllib.request
from datetime import date, timedelta
sys.path[:0] = ["/app"]

OUT = "/tmp/sbt/data"
os.makedirs(OUT, exist_ok=True)
START, END = date(2025, 12, 1), date(2026, 12, 23)

def chunks(a, b):
    while a <= b:
        z = min(a + timedelta(days=29), b)
        yield a, z
        a = z + timedelta(days=1)

def save(name, obj):
    with gzip.open(f"{OUT}/{name}.tmp", "wt") as f:
        json.dump(obj, f)
    os.replace(f"{OUT}/{name}.tmp", f"{OUT}/{name}")

def get(url):
    for attempt in range(6):
        try:
            return json.load(urllib.request.urlopen(url, timeout=120))
        except Exception as exc:
            print("retry candles", exc, flush=True); time.sleep(20)
    raise SystemExit("candles failed")

for a, z in chunks(START, END):
    name = f"spot_{a}.json.gz"
    if not os.path.exists(f"{OUT}/{name}"):
        save(name, get(f"http://localhost:8000/candles/history?exchange=NSE&symbol=NIFTY&interval=1min&from={a}&to={z}")); time.sleep(3)
print("spot done", flush=True)
