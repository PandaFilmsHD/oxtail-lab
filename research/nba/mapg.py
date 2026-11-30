import json, gzip, datetime as dt, collections
G=json.load(open("espn_games.json"))
E2K={"GS":"GSW","NY":"NYK","SA":"SAS","NO":"NOP","UTAH":"UTA","WSH":"WAS"}
MON=dict(JAN=1,FEB=2,MAR=3,APR=4,MAY=5,JUN=6,JUL=7,AUG=8,SEP=9,OCT=10,NOV=11,DEC=12)
idx={}
for g in G:
    t=dt.datetime.fromisoformat(g["date"].replace("Z","+00:00"))-dt.timedelta(hours=5)
    key=(t.date().isoformat(), E2K.get(g["away"],g["away"]), E2K.get(g["home"],g["home"]))
    idx[key]=g
def game_of(event_ticker):
    s=event_ticker.split("-")[1]
    d=dt.date(2000+int(s[:2]),MON[s[2:5]],int(s[5:7])); teams=s[7:]
    a,h=teams[:3],teams[3:]
    return idx.get((d.isoformat(),a,h))
