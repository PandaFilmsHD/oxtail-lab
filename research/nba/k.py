import requests, time, json
API="https://api.elections.kalshi.com/trade-api/v2"
S=requests.Session()
def get(path, params=None, tries=12):
    for i in range(tries):
        try:
            r=S.get(API+path, params=params, timeout=40)
        except Exception as e:
            time.sleep(2+2*i); continue
        if r.status_code==429: time.sleep(min(3+3*i,30)); continue
        if r.status_code>=500: time.sleep(2+2*i); continue
        r.raise_for_status(); return r.json()
    raise RuntimeError(path)
def pages(path, params, key="markets", maxp=1000):
    cur=None; n=0
    while True:
        j=get(path, dict(params, limit=1000, **({"cursor":cur} if cur else {})))
        yield from j.get(key) or []
        cur=j.get("cursor"); n+=1
        if not cur or n>=maxp: break
