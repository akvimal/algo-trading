"""Daily futures close and OI for every NSE F&O stock (near, next and far month slots) into /tmp/sbt/futoi.json. Reads only.
Needs /tmp/sbt/futstk.csv: "trading_symbol,security_id,expiry" rows of FUTSTK from Dhan's scrip master."""
import json, os, sys, time, requests
from datetime import datetime, timedelta, timezone

sys.path[:0] = ["/app"]
from app.providers import dhan as d

d.load_persisted_credentials()
H = {"access-token": d.current_access_token(), "client-id": d.settings.dhan_client_id}
IST = timezone(timedelta(hours=5, minutes=30))
OUT = "/tmp/sbt/futoi.json"
done = json.load(open(OUT)) if os.path.exists(OUT) else {}
rows = [l.split(",") for l in open("/tmp/sbt/futstk.csv").read().split("\n") if l]
for i, (sym, sid, exp) in enumerate(rows):
    if sym in done:
        continue
    for attempt in range(4):
        r = requests.post(d.HISTORICAL_URL, headers=H, json={"securityId": sid, "exchangeSegment": "NSE_FNO", "instrument": "FUTSTK",
                          "expiryCode": 0, "fromDate": "2024-01-01", "toDate": "2026-12-23", "oi": True}, timeout=60)
        if r.status_code != 429:
            break
        time.sleep(10)
    if r.status_code == 401:
        sys.exit("token rejected")
    j = r.json() if r.status_code == 200 else {}
    done[sym] = {datetime.fromtimestamp(t, IST).date().isoformat(): [c, o] for t, c, o in
                 zip(j.get("timestamp") or [], j.get("close") or [], j.get("open_interest") or [])}
    if i % 50 == 0:
        json.dump(done, open(OUT, "w"))
        print(i, len(rows), sym, len(done[sym]), flush=True)
    time.sleep(1.5)
json.dump(done, open(OUT, "w"))
print("done", len(done), "empty", sum(1 for v in done.values() if not v))
