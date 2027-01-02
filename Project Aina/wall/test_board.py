import io, json, os, random, stat, tempfile, threading, time, unittest, urllib.request, urllib.error
from unittest import mock
from http.server import ThreadingHTTPServer
from PIL import Image
import board as B
OURS={"names":["Ana","Ben"],"station":"Palo Alto","days":{"met":{"date":"2019-04-06"},"court":{"date":"2020-07-20","text":"City hall"},"wedding":{"date":"2020-07-23"},"proposal":{"date":"2018-09-05"},"birthday":{"date":"2000-11-07","name":"Marisa"}}}
_t=tempfile.mkdtemp()+"/personal.json"  # made-up people, whatever personal.json is next to board.py
json.dump(OURS,open(_t,"w")); _src=open(B.__file__).read().replace('os.path.join(HERE, "personal.json")',repr(_t)); exec(compile(_src,B.__file__,"exec"),B.__dict__)
def png(c):
    o=io.BytesIO(); Image.new("RGB",(300,300),c).save(o,"JPEG"); return o.getvalue()
JFK={"iata_code":"JFK","latitude":40.64,"longitude":-73.78}; LAX={"iata_code":"LAX","latitude":33.94,"longitude":-118.41}
SONG={"is_playing":True,"progress_ms":60000,"item":{"name":"Tide","duration_ms":120000,"artists":[{"name":"A"}],
 "album":{"images":[{"url":"http://i/640","width":640},{"url":"http://i/300","width":300},{"url":"http://i/64","width":64}]}}}
class Fragile:
    """A stand-in for the newer Pixoo, as measured: one single picture on top of a loop makes it restart, and its counter jumps."""
    def __init__(s): s.loop,s.falls,s.down,s.flag,s.sizes=False,0,0,1000,[]
    def post(s,url,body):
        k=json.loads(body)
        if s.down: s.down-=1; raise urllib.error.URLError(ConnectionRefusedError())
        s.flag+=1; n=k.get("PicNum")
        if n and k["PicOffset"]==n-1:
            s.sizes.append(n)
            if n==1 and s.loop: s.falls+=1; s.down,s.loop,s.flag=3,False,s.flag-681
            else: s.loop=n>1
        return 200,json.dumps({"ReturnCode":0,"PacketFlag":s.flag,"SelectIndex":0}).encode()
class T(unittest.TestCase):
    def setUp(s):
        s.d=tempfile.TemporaryDirectory(); s.addCleanup(s.d.cleanup)
        for p in (mock.patch.object(B,"CONFIG",s.d.name+"/c.json"),mock.patch.object(B,"fetch",s.net),mock.patch.object(B,"MEDIA",s.d.name+"/m"),mock.patch.object(B,"FINDS",s.d.name+"/f")): p.start(); s.addCleanup(p.stop)
        s.calls=[]; s.wx={"temperature_2m":4.2,"weather_code":61,"is_day":1,"wind_speed_10m":9}; s.now=(200,SONG); s.ac=[{"flight":"DAL417 ","lat":39.0,"lon":-95.0,"alt_baro":36000,"gs":468.2}]; s.route=200
        s.b=B.Board({**B.copy.deepcopy(B.SETTINGS),"pin":"4321","routine":False,"client_id":"x","refresh_token":"old"})
    def net(s,u,data=None,headers=None):
        s.calls.append(u)
        if "token" in u: return 200,json.dumps({"access_token":"a","expires_in":3600,"refresh_token":"new"}).encode(),{}
        if "divoom" in u: return 200,b'{"ReturnCode":0,"DeviceList":[{"DeviceName":"Pixoo64","DevicePrivateIP":"10.0.0.25"}]}',{}
        if "currently" in u: return s.now[0],json.dumps(s.now[1]).encode(),{"Retry-After":"7"}
        if "http://i" in u: return 200,png((200,30,30)),{}
        if "adsbdb" in u: return s.route,json.dumps({"response":{"flightroute":{"callsign_icao":"DAL417","origin":JFK,"destination":LAX}} if s.route==200 else "unknown callsign"}).encode(),{}
        if "open-meteo" in u: return 200,json.dumps({"current":s.wx,"daily":{"sunset":["2026-12-28T16:42"]}}).encode(),{}
        return 200,json.dumps({"ac":s.ac}).encode(),{}
    def test_music(s):
        s.assertEqual(s.b.spotify.poll(),5); s.assertIn("http://i/300",s.calls); s.b.direct(); s.assertEqual(s.b.view(),"art")
        s.assertEqual(json.load(open(B.CONFIG))["refresh_token"],"new"); s.assertEqual(stat.S_IMODE(os.stat(B.CONFIG).st_mode),0o600)
        f=s.b.frames(); s.assertEqual(len(f),B.FRAMES); s.assertEqual(len(f[0].tobytes()),12288); s.assertGreater(f[0].getpixel((9,20))[0],150)
        s.b.spotify.track["title"]="Señorita & a very long song title 愛"; s.b.frames(); s.assertEqual(B.plain("Señor 愛 x"),"SENOR X"); s.b.spotify.track["title"]="愛"; s.b.spotify.track["artist"]=""; s.b.frames()
        s.b.spotify.track["playing"]=False; s.assertEqual(len(s.b.frames()),1)
        s.b.spotify.poll(); s.assertEqual(s.calls.count("http://i/300"),1)
        s.now=(429,{}); s.assertEqual(s.b.spotify.poll(),8)
        s.now=(204,None); s.b.spotify.poll(); s.b.direct(); s.assertNotEqual(s.b.view(),"art")
    def test_flight_pace(s):
        """The plane service is asked about once a minute at most, less often when it is busy, and soon after the host picks a flight."""
        b=s.b; b.cfg.update(lat=1.0,lon=2.0,mode="sky",flight=""); now=[0]; at=[]; code=[200]
        class Done(BaseException): pass
        def nap(t):
            now[0]+=t
            if now[0]==600: code[0]=429
            if now[0]>2400: raise Done
        def fetch(*a,**k): at.append(now[0]); return code[0],b'{"ac":[]}',{}
        with mock.patch.object(B.time,"sleep",nap),mock.patch.object(B,"fetch",fetch),mock.patch.object(B.LOG,"say"),s.assertRaises(Done): b.flight_loop()
        s.assertEqual(at[:3],[0,45,90]); s.assertGreaterEqual(at[-1]-at[-2],300); s.assertIn("busy",b.flights.error)
    def test_flight(s):
        s.b.change({"flight":"dl 417","mode":"flight"}); s.b.flights.poll_one()
        s.assertTrue(s.calls[-1].endswith("/callsign/DAL417")); f,left=s.b.flights.trip(); s.assertTrue(.4<f<.52 and 2000<left<2400,(f,left))
        s.b.frame()
        s.ac=[]; s.b.change({"flight":"UA82"}); s.route=404; s.b.flights.poll_one(); s.assertTrue(s.calls[-1].endswith("UAL82")); s.b.frame()
        s.ac=[{"lat":1,"lon":1,"alt_baro":"ground"}]; s.b.flights.poll_one(); s.b.cache=None; s.b.frame()
    def test_sky(s):
        s.b.cfg.update(lat=40.7,lon=-74.0,mode="sky"); s.b.direct()
        s.ac=[{"flight":"DAL1","lat":40.9,"lon":-74.0,"alt_baro":9000},{"lat":40.7,"lon":-74.2},{"flight":"G","lat":40.7,"lon":-74,"alt_baro":"ground"},{"flight":"FAR","lat":45,"lon":-74},{"flight":"X"}]
        s.b.flights.poll_near(); s.assertEqual(len(s.b.flights.near),2); s.b.frame()
        q=next(q for q in s.b.flights.near if q["name"]=="DAL1"); s.assertEqual((q["to"],s.calls.count(s.b.flights.ROUTES+"DAL1")),("LAX",1)); s.b.flights.poll_near(); s.assertEqual(s.calls.count(s.b.flights.ROUTES+"DAL1"),1)
        s.b.flights.routes.clear(); s.route=404; s.b.flights.poll_near(); s.assertNotIn("to",next(q for q in s.b.flights.near if q["name"]=="DAL1"))
        for tr in (None,10,270):
            for n in range(3): s.b.flights.near[0]["track"]=tr; s.assertEqual(len(B.scene_sky(s.b.flights,s.b.weather.now(),n)),30)
        s.b.flights.near=[dict(d=n,x=1,y=2,name=c,track=t,to="LHR",city=y) for n,(c,t,y) in enumerate((("A1",90,"Oslo"),("LONGNAME9",300,"Thiruvananthapuram"),("",None,"")))]; s.b.flights.near_at=time.time()
        for n in range(3): s.assertGreater(B.liveliest(B.scene_sky(s.b.flights,s.b.weather.now(),n),4)[1],.12)
        s.b.pixoo.slow=s.b.cfg["moves"]=True; s.assertTrue(s.b.pixoo.moving("sky")); s.b.start("sky"); one=s.b.draw()[0].tobytes(); s.b.started_at-=290; s.assertEqual(s.b.draw()[0].tobytes(),one); s.b.started_at-=20; s.assertNotEqual(s.b.draw()[0].tobytes(),one)  # one plane per visit
        s.b.flights.near=[]; B.scene_sky(s.b.flights,s.b.weather.now())
    def test_http(s):
        v=ThreadingHTTPServer(("127.0.0.1",0),B.handler(s.b)); threading.Thread(target=v.serve_forever,daemon=True).start(); s.addCleanup(v.server_close); s.addCleanup(v.shutdown)
        u=f"http://127.0.0.1:{v.server_port}"; o=lambda p,d=None,h={}:urllib.request.urlopen(urllib.request.Request(u+p,d,h))
        J={"Content-Type":"application/json"}; P={**J,"X-Pin":"4321"}
        def bad(code,*a):
            with s.assertRaises(urllib.error.HTTPError) as e: o(*a)
            s.assertEqual(e.exception.code,code); return e.exception.read()
        s.assertEqual(len(o("/frame.rgb").read()),12288); Image.open(o("/frame.png")).verify(); s.assertEqual(Image.open(o("/frame.gif")).size,(64,64))
        s.assertIn(b"PIN",o("/").read()); s.assertIn(b"high score",o("/g").read())
        for u2,d in (("/settings",b'{"mode":"fun"}'),("/review",b'{}'),("/photo",b'x'),("/unphoto",b'{}'),("/find",b'{"look":true}'),("/package",b'{"day":"x"}'),("/leave",b'{}'),("/focus",b'{}'),("/taken",b'{}'),("/party",b'{}'),("/spin",b'{}'),("/note",b'{}')): bad(403,u2,d,J); bad(403,u2,d,{**J,"X-Pin":"1"})
        bad(403,"/status"); o("/settings",b'{"mode":"trippy","pin":"1","lat":5}',P); st=json.load(o("/status",None,{"X-Pin":"4321"}))
        s.assertEqual((st["mode"],st["view"]),("trippy","trippy")); s.assertNotIn("4321",str(st)); s.assertEqual((s.b.cfg["pin"],s.b.cfg["lat"]),("4321",None))
        bad(404,"/guest",b'{"text":"hi"}',{"Content-Type":"text/plain"}); bad(400,"/settings",b"[1]",P); bad(400,"/settings",b"{",P); bad(413,"/guest",b"x"*41000,J)
        for p in("/config.json","/../config.json","/media/../config.json"): bad(404,p)
        r=o("/art.png"); s.assertIn("immutable",r.headers["Cache-Control"]); s.assertEqual(r.read(),B.ART)  # the pictures on the tiles
        import base64
        pic=base64.b64encode(bytes(range(256))*108).decode()
        r=json.load(o("/guest",json.dumps({"name":"Zo\u00eb<b>","image":pic}).encode(),J)); s.assertTrue(r["ok"]); s.assertEqual(s.b.view(),"trippy")
        bad(400,"/guest",b'{"image":"abcd"}',J); bad(400,"/guest",'{"text":"\u611b"}'.encode(),J); o("/guest",b'{"text":"hello all"}',J); o("/guest",b'{"text":"three"}',J); bad(400,"/guest",b'{"text":"four"}',J)
        ps=json.load(o("/status",None,{"X-Pin":"4321"}))["pending"]; s.assertEqual([(q["name"],q["text"]) for q in ps[:2]],[("ZOEB",""),("A GUEST","hello all")])
        o("/review",json.dumps({"id":ps[0]["id"],"ok":True}).encode(),P); s.assertEqual(s.b.view(),"guest"); s.b.frames()
        o("/review",json.dumps({"id":ps[1]["id"],"ok":False}).encode(),P); s.assertEqual((len(s.b.guests),len(s.b.pending)),(1,1))
        s.assertTrue(json.load(o("/score",b'{"score":7,"name":"Al"}',J))["best"]); s.assertFalse(json.load(o("/score",b'{"score":3}',J))["best"])
        for q in (b'{"score":true}',b'{"score":99999}',b'{"score":"9"}'): bad(400,"/score",q,J)
        s.b.until=0; s.b.direct(); s.assertEqual((s.b.view(),s.b.extra),("house","ZOEB")); s.b.frames(); s.b.direct(); s.assertEqual(s.b.view(),"house")
        s.b.until=0; s.b.direct(); s.assertEqual(s.b.view(),"best"); s.b.frames(); s.b.until=0; s.b.direct(); s.assertEqual(s.b.view(),"trippy")
        o("/settings",json.dumps({"family":["Ana","\u611b","Ben","C","D","E"],"birthdays":["Ana 3/14","junk"]}).encode(),P); s.assertEqual(s.b.cfg["family"],["ANA","BEN","C"])
        with mock.patch.object(B.time,"localtime",lambda *a:time.struct_time((2026,3,14,12,0,0,0,1,0))): s.assertEqual(s.b.birthday(),"Ana")
        s.assertEqual(json.load(o("/status",None,{"X-Pin":"4321"}))["inside"],["ZOEB"]); s.b.put_up({**s.b.guests[0]}); s.assertEqual(len(s.b.home()),1); s.assertEqual([q[0] for q in s.b.queue],["guest"]); s.b.queue=[]
        o("/settings",b'{"goodbye":true}',P); s.assertEqual(s.b.home(),[])
        g=io.BytesIO(); fr=[Image.new("RGB",(120,80),(n*5,0,0)) for n in range(45)]; fr[0].save(g,"GIF",save_all=True,append_images=fr[1:],duration=50)
        o("/photo",g.getvalue(),{"X-Pin":"4321"}); o("/photo",png((1,2,200)),{"X-Pin":"4321"}); bad(400,"/photo",b"not an image",{"X-Pin":"4321"})
        n=B.photos(); s.assertEqual(len(n),2); s.assertEqual(sorted(len(B.load_photo(q)) for q in n),[1,30]); bad(403,"/media/"+n[0]); o("/media/"+n[0],None,{"X-Pin":"4321"})
        for q in n: s.assertEqual(B.scene_picture(B.load_photo(q))[0].size,(64,64))
        o("/unphoto",json.dumps({"name":"../c.json"}).encode(),P); s.assertTrue(B.os.path.exists(B.CONFIG)); o("/unphoto",json.dumps({"name":n[0]}).encode(),P); s.assertEqual(len(B.photos()),1)
    def test_auto_mix(s):
        s.b.cfg.update(message="Welcome home",lat=40.7,lon=-74.0,flight="DL417",house_facts=["We met at a taco truck"]); s.b.address="http://10.0.0.77:8080/g"; now=[time.time()]
        with mock.patch.object(B.time,"time",lambda:now[0]):
            s.b.spotify.poll(); s.b.flights.poll_one(); s.ac=[{"flight":"DAL1","lat":40.9,"lon":-74.0,"alt_baro":9000}]; seen=[]
            for n in range(1300):
                now[0]+=1; s.b.spotify.track["seen"]=s.b.flights.near_at=s.b.flights.seen=now[0]; s.b.flights.near=s.b.flights.near or [dict(d=20,x=1,y=20,name="DAL1")]; s.b.direct()
                if not seen or seen[-1]!=s.b.seed: seen.append(s.b.seed); kinds=[*locals().get("kinds",[]),s.b.kind]; s.assertIn(len(s.b.frames()),(30,4))
            s.assertEqual(kinds[0],"art"); s.assertTrue({"art","house","sky","flight","fun","cities","game","message","trippy","facts","clock","scan"}<=set(kinds),kinds)
            s.assertTrue(all(a!=b for a,b in zip(kinds,kinds[1:])),kinds); s.b.change({"off":["fun","trippy"]})
            s.b.flights.near=[dict(d=3,x=1,y=2,name="LOW")]; s.b.start("clock"); s.b.direct(); s.assertEqual(s.b.view(),"sky")
            s.b.change({"mode":"facts"}); a=s.b.seed; now[0]+=31; s.b.direct(); s.assertEqual((s.b.view(),s.b.seed),("facts",a+1))
    def test_match_day(s):
        kick=1798920000; now=[kick-40*3600]; f=s.b.football
        def ev(state,h,a,clock="",detail="",goals=(),i="7"):
            return {"id":i,"league":{"slug":"esp.1"},"date":time.strftime("%Y-%m-%dT%H:%MZ",time.gmtime(kick)),"status":{"displayClock":clock,"type":{"state":state,"shortDetail":detail,"name":"X"}},"competitions":[{"competitors":[
              {"homeAway":"home","score":str(h),"team":{"id":"88","abbreviation":"ESP","displayName":"Espanyol","color":"0070b8"}},{"homeAway":"away","score":str(a),"team":{"id":"83","abbreviation":"BAR","displayName":"Barcelona"}}],
              "details":[{"scoringPlay":True,"clock":{"displayValue":m},"team":{"id":t},"athletesInvolved":[{"shortName":n}]} for t,n,m in goals]}]}
        other=ev("pre",0,0,i="9"); other["competitions"][0]["competitors"][1]["team"]["id"]="1"
        feed=[ev("pre",0,0)]; hits=[]
        def net(u,*a,**k):
            hits.append(u)
            return 200,json.dumps({"events":[other,{"id":"bad"}]+(feed if "esp.1/" in u or "all/teams" in u else [])}).encode(),{}
        with mock.patch.object(B,"fetch",net),mock.patch.object(B.time,"time",lambda:now[0]):
            w,g=f.poll(); s.assertEqual((f.match["id"],f.phase(),w,g,len(hits)),("7","",900,None,2)); f.poll(); s.assertEqual(len(hits),2)
            now[0]=kick-3*3600; f.poll(); s.assertEqual(f.phase(),"today"); s.assertIn("match",s.b.ready()); s.assertEqual(len(B.scene_match(f.match,"today")),30)
            now[0]=kick+60; feed[0]=ev("in",0,0,"1'"); s.assertIsNone(f.poll()[1]); s.assertEqual(f.phase(),"live"); s.b.direct(); s.assertEqual(s.b.view(),"match"); s.b.frames()
            feed[0]=ev("in",0,1,"23'",goals=[("83","L. Someone","23'")]); w,g=f.poll(); s.assertEqual((w,g["goals"]),(30,[("SOMEONE","23'")])); s.b.queue.insert(0,("goal",20,g)); s.b.direct(); s.assertEqual(s.b.view(),"goal"); s.assertEqual(len(s.b.frames()),30)
            now[0]+=21; s.b.direct(); s.assertEqual(s.b.view(),"match"); feed[0]=ev("in",1,1,"45'","HT"); s.assertIsNone(f.poll()[1]); s.b.frames(); feed[0]=ev("in",1,0,"50'"); s.assertIsNone(f.poll()[1])
            for h,a in ((1,2),(2,1),(1,1),(10,11)): B.scene_match({**f.match,"home":{**f.match["home"],"score":h},"away":{**f.match["away"],"score":a}},"over")
            feed[0]=ev("post",1,3,"90'","FT"); f.poll(); s.assertEqual(f.phase(),"over"); s.b.until=0; s.b.direct(); s.assertNotEqual(s.b.view(),""); now[0]+=2800; f.poll(); s.assertEqual(f.phase(),"")
            feed[0]=ev("pre",0,0); feed[0]["status"]["type"]["name"]="STATUS_POSTPONED"; f.looked_at=0; f.match=None; f.poll(); s.assertIsNone(f.match)
    def test_match_story(s):
        """Cards, penalties and VAR show up once each, for the right team, and a shootout is counted kick by kick."""
        f=s.b.football; now=[2e9]; P=lambda text,kind="",i=None,per=2,t="50'":{"text":text,"time":{"displayValue":t},**({"play":{"id":i or text,"type":{"id":"1","text":kind},"period":{"number":per}}} if kind else {})}
        said=[P("Old News (Barcelona) is shown the yellow card.","Yellow Card")]; m={"league":"esp.1","id":"7"}
        with mock.patch.object(B.time,"time",lambda:now[0]),mock.patch.object(B,"fetch",lambda u,*a,**k:(200,json.dumps({"commentary":said}).encode(),{})):
            f.listen(m); s.assertEqual(f.news,[])  # it happened before we looked
            new=[P("Frenkie de Jong (Barcelona) is shown the yellow card for a bad foul.","Yellow Card"),P("Second yellow card to Seb Bosell\u00ed (Getafe) for a bad foul.","Red Card"),P("Penalty conceded by Job Ochieng (Real Sociedad) with a handball in the penalty area.","Foul"),
                P("Penalty saved. Lamine Yamal (Barcelona) left footed shot saved in the corner by Julen A (Racing).","Penalty - Saved"),P("GOAL OVERTURNED BY VAR: Lamine Yamal (Barcelona) scores but the goal is ruled out after a VAR review.","Deleted After Review"),P("VAR Decision: No Goal Valencia 0-1 Barcelona.","VAR - Referee decision cancelled"),
                P("VAR Decision: Goal Valencia 0-5 Barcelona (Lamine Yamal).","VAR"),P("VAR Decision: No Penalty Barcelona.","VAR"),P("Delay in match (Elche). VAR checking."),P("VAR Decision: Card upgraded Aur\u00e9lien Tchouam\u00e9ni (Real Madrid).","VAR"),P("Attempt missed. Pedri (Barcelona) header.","Shot Off Target"),{"text":None},{"play":5}]
            got=[]
            for x in new: said.append(x); now[0]+=30; f.listen(m); got+=[(e["kind"],e["big"],e["who"],e["ours"]) for e in f.news]; f.news=[]
            s.assertEqual(got,[("yellow","YELLOW CARD","DE JONG",True),("red","2ND YELLOW","BOSELLI",False),("penalty","PENALTY!","",True),("missed","PEN SAVED!","YAMAL",True),("var","NO GOAL!","YAMAL",True),("var","GOAL STANDS","YAMAL",None),("var","NO PENALTY","",True),("var","CHECKING...","",None),("var","CARD UPGRADE","TCHOUAMENI",False)])
            f.listen(m); s.assertEqual(f.news,[]); said+=[P("Goal! A B (Barcelona) converts the penalty.","Penalty - Scored",str(n),5) for n in range(2)]+[P("Penalty missed. C D (Getafe) is too high.","Penalty - Missed","z",5)]; f.listen(m); s.assertEqual((f.news,m["kicks"]),([],[(True,True),(True,True),(False,False)]))
        side=lambda n,g,c="":{"name":n,"score":g,"colour":c}; m={"home":side("BAR",2),"away":side("RMA",12,"ffffff"),"ours":"home","theirs":"away","clock":"90'+4'","cup":"LA LIGA","goals":[],"period":2,"reds":{"home":5,"away":1},"every":[("home","LEWANDOWSKI","90+4","OG")]*14,"kicks":[(True,True)]*12,"pens":(4,3)}
        for x in (m,{**m,"every":[]},{**m,"period":5},{**m,"period":4},{**m,"clock":"HT"},{**m,"away":side("X",0,"zz")}): s.assertEqual(len(B.scene_live(x)),30)
        for e in [e for e in ("yellow","red","var","penalty","missed")]:
            for ours in (True,False,None): s.assertEqual(len(B.scene_moment(m,{"kind":e,"big":"2ND YELLOW","who":"A"*15,"ours":ours,"minute":""})),30)
        level={**m,"home":side("BAR",1),"away":side("RMA",1)}; s.assertNotEqual(B.scene_match(level,"over")[3].tobytes(),B.scene_match({**level,"pens":(3,4)},"over")[3].tobytes())
        s.b.football.match={**m,"state":"in","kick":now[0]}; s.b.queue=[("moment",12,(m,{"kind":"red","big":"RED CARD","who":"X","ours":False,"minute":"9"}))]; s.b.direct(); s.assertEqual(s.b.view(),"moment"); s.assertEqual(len(s.b.frames()),30)
        s.b.until=0; s.b.direct(); s.assertEqual(s.b.view(),"match"); s.b.scene(); s.b.frames()
    def test_f1(s):
        t0=1804000020; now=[t0-3*3600]
        def feed(state,lap=0): return {"events":[{"circuit":{"address":{"city":"Monaco"}},"competitions":[{"date":time.strftime("%Y-%m-%dT%H:%MZ",time.gmtime(t0)),"type":{"abbreviation":k},"status":{"period":lap,"type":{"state":state}},
            "competitors":[{"order":n+1,"athlete":{"shortName":x}} for n,x in enumerate(("M. Verstappen","S. Pérez","O. Piastri","L. Hamilton"))]} for k in ("FP1","Race")]}]}
        d=[feed("pre")]
        with mock.patch.object(B,"fetch",lambda *a,**k:(200,json.dumps(d[0]).encode(),{})),mock.patch.object(B.time,"time",lambda:now[0]):
            q=s.b.racing; s.assertEqual(q.poll(),3*3600); s.assertEqual((q.show["kind"],q.show["order"][:2],q.show["where"]),("RACE",["VER","PER"],"MONACO")); s.assertEqual(len(B.scene_f1_live(q.show)),30)
            now[0]=t0+600; d[0]=feed("in",7); s.assertEqual(q.poll(),45); s.b.direct(); s.assertEqual(s.b.view(),"f1"); s.assertEqual(len(s.b.frames()),30)
            now[0]=t0+7200; d[0]=feed("post",58); q.poll(); s.assertFalse(q.live_race()); s.assertEqual(len(B.scene_f1_live(q.show)),30); now[0]=t0+30*3600; q.poll(); s.assertIsNone(q.show)
    def test_tennis(s):
        t0=1804000020; now=[t0+3600]
        def m(i,rnd,a,b,state="in",ranks=(50,60),done=True): return {"id":i,"date":time.strftime("%Y-%m-%dT%H:%MZ",time.gmtime(t0)),"round":{"displayName":rnd},"status":{"type":{"state":state,"completed":done}},"competitors":[{"order":n+1,"winner":n==0 and state=="post","curatedRank":{"current":ranks[n]},"athlete":{"displayName":"X "+x,"shortName":"X. "+x},"linescores":[{"value":6.0},{"value":3.0+n}]} for n,x in enumerate((a,b))]}
        ms=[m("1","Round 1","Aa","Bb"),m("2","Round 1","Cc","Dd",ranks=(3,80)),m("3","Final","TBD","TBD","post",done=False),m("4","Final","Ee","Ff","post",done=False)]; major=[True]
        ev=lambda:{"events":[{"name":"US Open","major":major[0],"groupings":[{"grouping":{"slug":"mens-singles"},"competitions":ms},{"grouping":{"slug":"mens-doubles"},"competitions":[m("9","Final","Gg","Hh")]}]}]}
        q=s.b.tennis
        with mock.patch.object(B,"fetch",lambda *a,**k:(200,json.dumps(ev()).encode(),{})),mock.patch.object(B.time,"time",lambda:now[0]):
            s.assertEqual(q.poll(),90); s.assertEqual([x["id"] for x in q.shows],["2"]); s.assertFalse(q.big()); s.assertEqual(q.shows[0]["sides"][1]["sets"],[6,4]); s.assertEqual(len(B.scene_tennis_score(q.shows[0])),30)
            s.b.change({"tennis":["bb",""]}); s.assertEqual(s.b.cfg["tennis"],["bb"]); q.poll(); s.assertEqual(q.shows[0]["id"],"1"); s.assertTrue(q.big()); s.b.start("clock"); s.b.until=0; s.b.direct(); s.assertEqual(s.b.view(),"tennis"); s.b.frames(); s.b.until=0; s.b.direct(); s.assertNotEqual(s.b.view(),"tennis")
            s.b.change({"tennis":[]}); major[0]=False; q.poll(); s.assertEqual(q.shows,[]); ms.append(m("5","Final","Ii","Jj","post")); q.poll(); s.assertEqual(q.shows[0]["id"],"5"); s.assertEqual(len(B.scene_tennis_score(q.shows[0])),30)
    def test_daily_routine(s):
        os.environ["TZ"]="America/New_York"; time.tzset(); s.addCleanup(lambda:(os.environ.pop("TZ"),time.tzset()))
        at=lambda d,h,m=0:time.mktime((2027,1,d,h,m,0,0,0,-1)); now=[at(4,23,0)]; b=s.b; b.cfg.update(routine=True,message="Hi")  # a Monday
        def tick(t):
            now[0]=t; b.direct(); now[0]+=1; b.direct(); s.assertTrue(len(b.frames())); return b.kind
        with mock.patch.object(B.time,"time",lambda:now[0]):
            real=time.localtime
            with mock.patch.object(B.time,"localtime",lambda x=None:real(now[0] if x is None else x)):
                s.assertNotIn(tick(at(4,20)),("goodnight","off")); s.assertEqual(b.brightness(),80); tick(at(4,23)); s.assertEqual(b.brightness(),26)
                s.assertEqual(tick(at(4,23,31)),"goodnight"); s.assertEqual(tick(at(4,23,33)),"off"); s.assertEqual(tick(at(5,3)),"off")
                b.change({"message":"awake"}); s.assertNotIn(b.kind,("goodnight","off")); tick(at(5,4,30)); s.assertEqual(tick(at(5,4,33)),"off")
                s.assertEqual(tick(at(5,7,0)),"morning"); s.assertEqual(b.step,1)
                for k in range(1,12): s.assertEqual(tick(at(5,7,0)+k*45),"morning")
                s.assertGreater(b.step,9); s.assertNotEqual(tick(at(5,7,31)),"morning"); s.assertNotIn(tick(at(5,12)),("off","goodnight","morning"))
                tick(at(9,7,1)); s.assertEqual(tick(at(9,7,5)),"off"); s.assertEqual(tick(at(9,8,31)),"morning")  # Saturday
                now[0]=at(9,21); b.change({"bed":True}); s.assertEqual(b.kind,"goodnight"); s.assertEqual(tick(at(9,22)),"off"); s.assertEqual(tick(at(10,8,30)),"morning"); s.assertNotIn(tick(at(10,9,30)),("off","goodnight"))
                now[0]=at(11,5); s.assertEqual(tick(at(11,5)),"goodnight"); b.change({"up":True}); s.assertEqual(b.kind,"morning"); s.assertNotIn(tick(at(11,5,40)),("off","morning")); s.assertNotEqual(tick(at(11,7,5)),"morning")
                b.change({"wake":"25:99","sleep":"01:00"}); s.assertEqual((b.cfg["wake"],b.cfg["sleep"]),("07:00","01:00")); s.assertNotIn(tick(at(12,0,30)),("off","goodnight")); s.assertEqual(tick(at(12,1,5)),"goodnight")
    def test_screen_off(s):
        sent=[]; x=B.Pixoo({"pixoo":"h","animate":True}); x.command=lambda **k:sent.append(k["Command"]); x.light(True,80); x.light(True,80); x.light(True,26); x.light(False,26); x.light(False,26)
        s.assertEqual(sent,["Channel/OnOffScreen","Channel/SetBrightness","Channel/SetBrightness","Channel/OnOffScreen"])
    def test_finds(s):
        g=io.BytesIO(); fr=[Image.new("RGB",(178,100),(n*20,0,0)) for n in range(8)]; fr[0].save(g,"GIF",save_all=True,append_images=fr[1:],duration=80); hits=[]; code=[200]; n=[0]
        def net(u,*a,**k):
            hits.append(u)
            if "/v1/gifs/search" not in u: return 200,(b"junk" if "bad" in u else g.getvalue()),{}
            n[0]+=1; mk=lambda i,h:{"id":f"{i}{n[0]}","images":{"original":{"width":"480","height":"270"},"fixed_height_small":{"url":h}}}
            return code[0],json.dumps({"data":[mk("a","https://media1.giphy.com/x.gif"),mk("b","https://evil.example/x.gif"),mk("c","https://media.giphy.com/bad.gif"),mk("d","http://media1.giphy.com/x.gif"),{"id":None}]}).encode(),{}
        f=s.b.finds
        with mock.patch.object(B,"fetch",net):
            s.assertFalse(f.due()); s.b.cfg["giphy_key"]="secret"; s.assertTrue(f.due()); f.look(); w=B.photos(B.FINDS); s.assertTrue(1<=len(w)<=10); s.assertFalse(any("evil" in u or u.startswith("http://") for u in hits)); s.assertTrue(all("rating=g" in u for u in hits if "search" in u))
            st=s.b.status(); s.assertNotIn("secret",str(st)); s.assertEqual(len(st["finds"]),len(w)); s.assertEqual(B.photos(),[]); s.assertNotIn("photos",s.b.ready())
            f.decide("../c.json",True); f.decide(w[0],True); s.assertEqual(B.photos(),[w[0]]); s.assertEqual(len(B.load_photo(w[0])),8); s.assertIn("photos",s.b.ready())
            for q in w[1:]: f.decide(q,False)
            s.assertEqual(B.photos(B.FINDS),[]); s.assertEqual(B.Finds(s.b.cfg).book["seen"],f.book["seen"])
            for _ in range(6): f.look()
            f.SIZE=5; f.look(); s.assertEqual(len(B.photos(B.FINDS)),5); s.assertEqual(set(f.book["titles"]),set(B.photos(B.FINDS)))  # the oldest make room
            f.book["day"]=""; f.book["today"]=0; f.A_DAY=6; before=B.photos(B.FINDS); turns=0; tick=iter(range(2*10**9,2*10**9+9999))
            with mock.patch.object(B.time,"time",lambda:next(tick)),mock.patch.object(B.time,"localtime",lambda *a:time.struct_time((2030,1,2,5,0,0,0,1,0))):
                while f.due() and turns<9: f.look(); turns+=1
                s.assertTrue(2<=turns<=4); s.assertFalse(f.due())
            s.assertFalse(set(before)&set(B.photos(B.FINDS))); s.assertEqual(len(B.photos(B.FINDS)),5); code[0]=403; s.assertFalse(s.b.find_now()); s.assertIn("key",f.error); s.assertNotIn("secret",f.error)
            s.b.change({"topics":["cats"," "]}); s.assertEqual(s.b.cfg["topics"],["cats"])
    def test_every_scene_comes_up(s):
        s.b.cfg["mode"]="fun"; got=[]
        for _ in range(len(B.FUN)): s.b.start("fun"); got.append(s.b.fun)
        s.assertEqual(set(got),set(B.FUN)); s.assertGreaterEqual(len(got),33)
    def test_nothing_comes_back_soon(s):
        """A scene that is not made for right now waits until at least ten others were up."""
        b=s.b; b.cfg["mode"]="auto"; drawn=[]
        for _ in range(300): b.start("fun"); drawn.append(b.fun)
        made_for_now=[f for f,fit in B.FUN.items() if fit(b.weather.now())>=5]; plain=[f for f in drawn if f not in made_for_now]
        s.assertFalse(any(plain[n] in plain[max(0,n-10):n] for n in range(len(plain))))
    def test_gif_shuffle(s):
        """Every GIF has a turn before one comes back, also after a restart. Topics alternate, and a removed one is gone."""
        B.os.makedirs(B.FINDS); b=s.b; s.assertNotIn("gifs",b.ready()); names=[f"{1000+n}-{n:08x}.png" for n in range(60)]
        for n,name in enumerate(names): fr=[Image.new("RGB",(64,64),(n*4,k*40,0)) for k in range(5)]; fr[0].save(B.os.path.join(B.FINDS,name),"PNG",save_all=True,append_images=fr[1:]); b.finds.book["titles"][name]=f"T{n%6}"
        s.assertIn("gifs",b.ready()); b.fill_bag(); s.assertEqual(b.bag.count("gifs"),5); up=[]
        for n in range(150):
            if n==30: b.seen_at=0; b.remember(); old=b; b=B.Board(b.cfg); b.finds.book["titles"]=old.finds.book["titles"]
            b.start("gifs"); up.append(b.gif)
        s.assertEqual(set(up[:60]),set(names)); s.assertTrue(all(up[n] not in up[max(0,n-19):n] for n in range(150)))
        s.assertLess(sum(names.index(a)%6==names.index(c)%6 for a,c in zip(up,up[1:])),9)
        s.assertEqual(len(b.frames()),5); gone=b.gif; b.finds.decide(gone,False); b.cache=None; s.assertEqual(len(b.frames()),5); s.assertNotEqual(b.gif,gone); s.assertEqual(b.status()["gif"],b.gif)
    def test_it_remembers_after_a_restart(s):
        b=s.b; b.seen_at=0
        b.start("fun"); b.seen_at=0; b.start("fun"); again=B.Board(b.cfg); s.assertEqual(again.seen,b.seen); s.assertIn("fun",again.seen)
        p=B.os.path.join(B.os.path.dirname(B.CONFIG),"seen.json")
        for junk in ("","[]",'{"fun":3}','{"fun":["gone"],"hero":[1]}'):
            open(p,"w").write(junk); x=B.Board(b.cfg); [x.start("fun") for _ in range(9)]
        B.os.remove(p)
    def test_new_looks(s):
        """The dog and the racing cars look different each time, and the same for as long as they are up."""
        w=s.b.weather.now(); print_of=lambda f,**k:hash(b"".join(i.tobytes() for i in f({**w,**k})))
        for f in (B.fun_dog,B.fun_dog_fetch,B.fun_f1_start,B.fun_f1_race,B.fun_f1_pit): s.assertEqual(print_of(f,look=5),print_of(f,look=5)); s.assertGreater(len({print_of(f,look=n) for n in range(12)}),8,f)
    def test_house(s):
        w=s.b.weather.now()
        for h in (2,8,13,19,23.8):
            for c in B.CAPERS:
                for g in ([],["LEO"]*12):
                    for a in (None,(200,40,90)): s.assertEqual(len(B.scene_house({**w,"hour":h,"day":(12,3),"sky":"snow"},["ANA"],g,a,"Song","MIA" if h==13 else None,"Ana" if h==8 else "",c)),30)
    def test_weather(s):
        w=s.b.weather; w.poll(); s.assertEqual(s.calls,[]); s.assertFalse(w.now()["known"]); s.b.cfg.update(lat=40.7,lon=-74.0)
        def names(code,c=15,wind=5,day=1,at=(6,3,14)):
            s.wx.update(weather_code=code,temperature_2m=c,wind_speed_10m=wind,is_day=day); w.poll()
            with mock.patch.object(B.time,"localtime",lambda *a:time.struct_time((2026,at[0],at[1],at[2],0,0,0,1,0))):
                n=w.now(); dice=random.Random(1); return n,{f.__name__[4:] for f in (B.choose_fun(n,dice) for _ in range(400))}
        n,k=names(61); s.assertEqual((n["sky"],n["temp"]),("rain",59)); s.assertIn("rainy_duck",k); s.assertFalse(k&{"snowman","beach_dog","kite","cozy_storm","fireworks"})
        n,k=names(75,-3); s.assertEqual(n["sky"],"snow"); s.assertIn("snowman",k); s.assertNotIn("rainy_duck",k)
        s.assertEqual(names(96)[0]["sky"],"storm"); s.assertEqual(names(45)[0]["sky"],"fog"); s.assertEqual(names(3)[0]["sky"],"cloud")
        n,k=names(0,30); s.assertTrue({"beach_dog","cactus"}<=k); n,k=names(1,18,50); s.assertEqual(n["sky"],"wind"); s.assertIn("kite",k)
        s.assertIn("coffee",names(0,at=(6,3,8))[1]); s.assertIn("fireworks",names(0,day=0,at=(12,31,22))[1]); s.assertIn("pumpkin",names(0,at=(10,30,20))[1]); s.assertIn("tree",names(0,at=(12,20,20))[1])
        dice=random.Random(2); s.assertNotIn(B.fun_window_cat,[B.choose_fun(n,dice,(B.fun_window_cat,)) for _ in range(99)])
    def test_qr(s):
        n=[len(B.qr_code("x"*k)) for k in (17,18,32,33,53,78,106)]; s.assertEqual(n,[21,25,25,29,29,33,37])
        with s.assertRaises(ValueError): B.qr_code("x"*107)
        try: import cv2, numpy
        except ImportError: cv2=None
        for ip in ("10.0.0.50","192.168.100.100","10.0.0.7"):
            for end in ("/g","/"):
                u=f"http://{ip}:8080{end}"; im=Image.open(io.BytesIO(B.qr_picture(u))); s.assertGreater(im.width,400)
                if cv2: s.assertEqual(cv2.QRCodeDetector().detectAndDecode(numpy.array(im.convert("L")))[0],u)
        v=ThreadingHTTPServer(("127.0.0.1",0),B.handler(s.b)); threading.Thread(target=v.serve_forever,daemon=True).start(); s.addCleanup(v.server_close); s.addCleanup(v.shutdown)
        u=f"http://127.0.0.1:{v.server_port}"
        with mock.patch.object(B,"own_ip",lambda:"10.0.0.50"):
            for k,end in (("guest","g"),("host","")): s.assertEqual(urllib.request.urlopen(f"{u}/qr/{k}.png").read(),B.qr_picture("http://10.0.0.50:8080/"+end))
        with mock.patch.object(B,"own_ip",lambda:""): urllib.request.urlopen(u+"/qr/guest.png"); s.assertEqual(s.b.address,"http://10.0.0.50:8080/g")
        page=urllib.request.urlopen(u+"/qr").read(); s.assertIn(b"Host controls",page); s.assertNotIn(b"4321",page)
    def test_special_days(s):
        s.assertEqual([B.bday(n) for n in ("Ana","Marisa")],["HAPPY BDAY ANA","BDAY: MARISA"])
        on=lambda y,m,d:mock.patch.object(B.time,"localtime",lambda *a:time.struct_time((y,m,d,12,0,0,0,1,0)))
        for y,m,d,want in ((2023,7,20,"3 YEARS TODAY!"),(2021,7,20,"1 YEAR TODAY!"),(2020,7,20,"JULY 20 2020"),(2027,7,21,"JULY 20 2020")):
            with on(y,m,d): s.assertEqual(B.since(B.our_day("court")["date"]),want)
        with on(2029,9,5): s.assertEqual(B.since(B.our_day("proposal")["date"]),"11 YEARS TODAY!"); B.scene_proposal()
        for *_,f in B.DATES: s.assertEqual([x.size for x in f()],[(64,64)]*30)
        s.assertNotIn("dates",s.b.ready()); s.b.cfg["mode"]="dates"; seen=set()  # on demand, any day
        with mock.patch.object(B,"DATES",[(m,d,(lambda n:lambda:seen.add(n) or B.scene_met())(n)) for n,(m,d,_) in enumerate(B.DATES)]):
            for _ in range(11): s.b.start("dates"); s.b.frames()
            s.assertEqual(len(seen),5)
            for n,(m,d,_) in enumerate(B.DATES):
                with mock.patch.object(B.time,"localtime",lambda *a:time.struct_time((2027,m,d,12,0,0,0,1,0))):
                    s.b.cfg.update(mode="auto",off=[]); s.assertIn("dates",s.b.ready()); s.b.kind="clock"; kinds=[]; seen.clear()
                    for _ in range(12): s.b.until=0; s.b.direct(); kinds.append(s.b.kind); s.b.frames()
                    s.assertGreaterEqual(kinds.count("dates"),6); s.assertEqual(seen,{n})
                    s.b.cfg["off"]=["dates"]; s.b.bag=[]; s.b.until=0; s.b.direct(); s.assertNotEqual(s.b.kind,"dates")
    def test_cities(s):
        w=s.b.weather; at=lambda *a:B.calendar.timegm(a+(0,0,0)); f=lambda t:mock.patch.object(B.time,"time",lambda:t)
        with f(at(2027,1,4,20,15)):
            m,l=w.cities(); s.assertEqual([(c["name"],c["weekday"],c["time12"],c["half"],c["temp"]) for c in (m,l)],[("MUMBAI","TUE","1:45","AM",None),("LONDON","MON","8:15","PM",None)])
            w.poll_cities(); s.assertEqual([(c["temp"],c["sky"]) for c in w.cities()],[(40,"rain")]*2); s.assertFalse(w.now()["known"]); s.b.cfg["celsius"]=True; s.assertEqual(w.cities()[0]["temp"],4)
        with f(at(2027,7,4,11,0)): s.assertEqual([c["time24"] for c in w.cities()],["16:30","12:00"]); s.assertIsNone(w.cities()[0]["temp"])
        base=w.cities()[0]
        for sky in ("clear","cloud","rain","snow","storm","fog","wind"):
            for n in (True,False): s.assertEqual(len(B.scene_cities([{**base,"sky":sky,"night":n,"temp":-12}]*2,n)),30)
        s.b.cfg["mode"]="cities"; s.b.start("cities"); s.assertEqual(len(s.b.frames()),30); s.assertIn(B.fun_aquarium,B.FUN)
    def test_countdowns(s):
        on=lambda y,m,d:mock.patch.object(B.time,"localtime",lambda *a:time.struct_time((y,m,d,12,0,0,0,1,0))); b=s.b
        with on(2026,12,28):
            s.assertEqual([B.read_countdown(x) for x in ("Goa trip 3/14/2027","Tahoe: 1/2/27","Party 12/28","Old 1/1/2020","Leap 2/29")],[("Goa trip",76),("Tahoe",5),("Party",0),("Old",-2553),("Leap",428)])
            for x in ("Goa","Goa 13/40","3/14","Goa 2/30/2027","\u611b 3/14"): s.assertIsNone(B.read_countdown(x),x)
            s.assertEqual(b.counting(),[("New Year",4)]); b.change({"countdowns":["Goa trip 3/14/2027","Old 1/1/2020","nonsense",""],"birthdays":["Ana 1/10","Leo 6/1","junk"]})
            s.assertEqual(b.counting(),[("New Year",4),("Ana's birthday",13),("Goa trip",76)]); st=b.status(); s.assertEqual((st["passed"],st["unread"]),(["Old"],["nonsense"])); s.assertIn("countdown",b.ready())
            b.cfg["mode"]="countdown"; b.start("countdown"); s.assertEqual(len(b.frames()),30); b.fill_bag(); s.assertEqual(b.bag.count("countdown"),2)
            b.kind,b.step="morning",4; s.assertEqual(len(b.draw()),30)
        b.cfg.update(countdowns=[],birthdays=["Marisa 11/7"])
        with on(2027,7,1): s.assertEqual([c[1] for c in b.counting()],[19,22])
        with on(2027,11,1): s.assertEqual(b.counting(),[("Marisa's birthday",6)])
        with on(2027,11,7): s.assertEqual(b.counting(),[])
        with on(2027,3,1): s.assertEqual(b.counting(),[("Holi",21)])
        with on(2027,5,1): s.assertEqual(b.counting(),[]); s.assertNotIn("countdown",b.ready()); b.kind="countdown"; s.assertEqual(len(b.draw()),30)
        s.assertEqual([B.theme_of(x) for x in ("Goa trip","Ana's birthday","The day we met","Concert")],["trip","birthday","love","party"])
        for n in ("Goa trip","Ana's birthday","Wedding day","A very long name for a concert"):
            for d in (0,1,5,45,365,99999): s.assertEqual(len(B.scene_countdown(n,d)),30)
    def test_trash_day(s):
        b=s.b; on=lambda d,h,m=1,y=2027:mock.patch.object(B.time,"localtime",lambda *a:time.struct_time((y,m,d,h,0,0,B.datetime.date(y,m,d).weekday(),1,0)))
        with on(4,12):  # Monday; collection on Wednesday
            s.assertIsNone(b.trash.next()); s.assertEqual(b.trash.status()["next"],""); b.change({"trash_day":2,"bins":{"trash":"weekly","recycling":"now","compost":"next"}})
            st=b.trash.status(); s.assertEqual((st["next"],st["bins"]),("Wednesday, January 6: trash, recycling",{"trash":"weekly","recycling":"now","compost":"next"}))
        for d,h,want in ((5,16,None),(5,17,("tonight",["trash","recycling"])),(6,0,("morning",["trash","recycling"])),(6,9,("morning",["trash","recycling"])),(6,10,None),(12,20,("tonight",["trash","compost"])),(19,20,("tonight",["trash","recycling"]))):
            with on(d,h): s.assertEqual(b.trash.due(),want,(d,h))
        with on(6,11): s.assertEqual(b.trash.status()["bins"],{"trash":"weekly","recycling":"next","compost":"now"})
        with on(5,18):
            s.assertIn("trash",b.ready()); b.kind=b.before="clock"; kinds=[]
            for _ in range(8): b.until=0; b.direct(); kinds.append(b.kind); s.assertIn(len(b.frames()),(30,4))
            s.assertEqual(kinds.count("trash"),4); b.kind,b.step="morning",2; b.draw(); b.change({"trash_out":True}); s.assertIsNone(b.trash.due()); s.assertTrue(b.trash.status()["out"]); s.assertNotIn("trash",b.ready())
            b.change({"trash_out":False}); s.assertIsNotNone(b.trash.due()); b.change({"trash_later":True}); s.assertIsNone(b.trash.due()); s.assertIn("Thursday, January 7",b.trash.status()["next"])
        with on(6,20): s.assertEqual(b.trash.due()[0],"tonight")
        with on(7,8): s.assertEqual(b.trash.due()[0],"morning")
        with on(12,20): s.assertEqual(b.trash.due(),("tonight",["trash","compost"]))
        with on(5,18): b.change({"trash_day":"x"}); s.assertIsNone(b.trash.due()); b.kind="trash"; s.assertEqual(len(b.draw()),30)
        import itertools
        for n in (1,2,3):
            for bins in itertools.combinations(B.BINS,n):
                for w in ("tonight","morning"): s.assertEqual(len(B.scene_trash(w,list(bins))),30)
    def test_packages(s):
        b=s.b; on=lambda d:mock.patch.object(B.time,"localtime",lambda *a:time.struct_time((2027,1,d,12,0,0,0,1,0)))
        with on(4):
            b.package({"name":"Dog food","day":"2027-01-05"}); b.package({"name":"\u611b","day":"2027-01-08"}); s.assertEqual(b.parcels(),[("Dog food",1)])
            for bad in ("2020-01-01","x",None,"2029-01-01"):
                with s.assertRaises(ValueError): b.package({"name":"x","day":bad})
            with s.assertRaises(ValueError): b.package({"id":"nope"})
        with on(5): s.assertEqual(b.parcels(),[("Dog food",0)])
        with on(8):
            s.assertEqual(b.parcels(),[("Dog food",-3),("A package",0)]); i=b.cfg["packages"][0]["id"]; b.package({"id":i,"here":True}); s.assertEqual(b.parcels()[0],("Dog food",None)); b.direct(); s.assertEqual(b.view(),"package")
            kinds=[]
            for _ in range(8): b.until=0; b.direct(); kinds.append(b.kind); b.frames()
            s.assertGreaterEqual(kinds.count("package"),3); b.package({"id":i}); s.assertEqual([p["name"] for p in b.cfg["packages"]],["A package"])
        with on(12): s.assertEqual(b.parcels(),[])
        with on(30): b.package({"name":"New","day":"2027-01-30"}); s.assertEqual(len(b.cfg["packages"]),1)
        for l in (None,1,0,-2): s.assertEqual(len(B.scene_package("A very long package name",l)),30)
    def test_music_and_urgent(s):
        b=s.b; b.spotify.poll(); b.change({}); b.cfg["packages"]=[{"id":"a","name":"Lamp","day":B.today().isoformat(),"here":True}]; kinds=[]
        for _ in range(12): b.spotify.track["seen"]=time.time(); b.until=0; b.direct(); kinds.append(b.kind)
        s.assertEqual(kinds.count("art"),6); s.assertEqual(kinds.count("package"),3)
    def test_leave(s):
        b=s.b; D=B.datetime.datetime; P=lambda **k:{"id":"a","name":"Work","day":"2027-01-04","time":"09:00","travel":30,"repeat":"once","gone":"",**k}
        L=lambda now,**k:(B.next_leave([P(**k)],now) or (0,None))[1]; at=lambda d,h,m,sec=0:D(2027,1,d,h,m,sec)
        s.assertEqual([L(at(4,h,m)) for h,m in ((7,59),(8,0),(8,20),(8,30),(8,39),(8,40))],[None,30,10,0,-9,None]); s.assertEqual(L(at(4,8,20,30)),10)
        s.assertIsNone(L(at(5,8,20))); s.assertEqual(L(at(5,8,20),repeat="weekdays"),10); s.assertIsNone(L(at(9,8,20),repeat="weekdays")); s.assertEqual(L(at(11,8,20),repeat="weekly"),10); s.assertIsNone(L(at(12,8,20),repeat="weekly"))
        s.assertIsNone(L(at(4,8,20),gone="2027-01-04")); s.assertEqual(L(at(3,23,30),time="00:10"),10); s.assertIsNone(L(at(1,8,20),repeat="weekdays"))
        now=[at(4,8,5)]; stamp=lambda x=None:now[0].timetuple() if x is None else time.gmtime(x)
        with mock.patch.object(B.time,"localtime",stamp):
            for bad in ({"day":"x"},{"time":"25:00"},{"travel":-1},{"travel":True},{"repeat":"x"},{"time":"08:00"}):
                with s.assertRaises(ValueError): b.leave({**{k:P()[k] for k in("name","day","time","travel","repeat")},**bad})
            b.leave({k:P()[k] for k in("name","day","time","travel","repeat")}); i=b.cfg["leaving"][0]["id"]; s.assertEqual(b.status()["alert"],{"id":i,"left":25})
            b.kind=b.before="clock"; b.until=0; b.direct(); s.assertEqual(b.view(),"leave"); s.assertEqual(len(b.frames()),30); b.until=0; b.direct(); s.assertNotEqual(b.view(),"leave")
            b.kind,b.step="morning",2; b.draw(); now[0]=at(4,8,21); b.start("clock"); b.queue=[("house",20)]; b.direct(); s.assertEqual(b.view(),"leave"); b.until=0; b.direct(); s.assertEqual((b.view(),len(b.queue)),("leave",1))
            b.cfg.update(routine=True,wake="09:30"); s.assertTrue(b.night()); b.direct(); s.assertEqual(b.view(),"leave"); b.leave({"id":i,"gone":True}); b.queue=[]; b.direct(); s.assertEqual(b.view(),"goodnight"); b.cfg["routine"]=False
            b.leave({"id":i}); s.assertEqual(b.cfg["leaving"],[])
        for n in (30,1,0,-9): B.scene_leave("A long appointment name",n,b.weather.now())
    def test_focus(s):
        b=s.b; now=[time.time()]; f=lambda **k:{"name":"","work":25,"rest":5,"rounds":2,"start":0,"paused":0,**k}
        s.assertEqual([(B.focus_phase(f(),m*60) or [0]*3)[:3] for m in (0,24.5,25,29.9,30,54.9,55)],[("focus",25,1),("focus",1,1),("break",5,1),("break",1,1),("focus",25,2),("focus",1,2),[0]*3])
        with mock.patch.object(B.time,"time",lambda:now[0]):
            with s.assertRaises(ValueError): b.timer({"do":"start","work":0,"rest":5,"rounds":1})
            b.timer({"do":"start","name":"Taxes","work":25,"rest":5,"rounds":2}); s.assertEqual(b.view(),"focus"); s.assertEqual(len(b.frames()),30); b.queue=[("house",20)]; now[0]+=700; b.direct(); s.assertEqual(b.view(),"focus")
            b.timer({"do":"pause"}); left=b.timing()["left"]; now[0]+=600; s.assertEqual(b.timing()["left"],left); b.frames(); b.timer({"do":"resume"}); s.assertEqual((b.timing()["left"],b.timing()["paused"]),(left,False))
            now[0]+=(left-1)*60+61; b.direct(); s.assertEqual(b.view(),"house"); now[0]+=21; b.direct(); s.assertEqual(b.view(),"focus"); b.frames()
            now[0]+=1800; b.direct(); s.assertEqual((b.view(),b.focus),("focusdone",None)); b.frames(); now[0]+=5; b.direct(); s.assertEqual(b.view(),"focusdone"); now[0]+=20; b.direct(); s.assertNotIn(b.view(),("focus","focusdone"))
            b.timer({"do":"start","work":25,"rest":5,"rounds":1}); b.timer({"do":"stop"}); s.assertNotEqual(b.view(),"focus"); s.assertIsNone(b.timing())
            b.timer({"do":"start","work":25,"rest":5,"rounds":1}); b.timer({"do":"pause"}); now[0]+=7300; b.direct(); s.assertIsNone(b.focus)
        for g in (0,.1,.5,.8,.85,1): B.scene_focus("x",("focus",5,1,g),1,0)
    def test_memories(s):
        b=s.b; n=[B.add_photo(png((9,9,n*40))) for n in range(5)]; on=lambda y,m,d:mock.patch.object(B.time,"localtime",lambda *a:time.struct_time((y,m,d,12,0,0,0,1,0)))
        with on(2027,6,16):
            for k,d in zip(n,("2026-06-16","2024-06-14","2027-06-15","2025-01-01","2028-01-01")): b.date_photo(k,d)
            s.assertEqual(len(b.cfg["taken"]),4); s.assertEqual([(m[0],m[2]) for m in b.memories()],[(n[0],True)]); s.assertIn("memory",b.ready()); b.kind="memory"; s.assertEqual(len(b.draw()),30)
        with on(2027,6,13): s.assertEqual({m[0] for m in b.memories()},{n[0],n[1]}); b.kind="memory"; s.assertEqual(len(b.draw()),30)
        with on(2026,12,30): s.assertEqual([m[0] for m in b.memories()],[n[3]])
        with on(2027,5,5): s.assertEqual(b.memories(),[]); b.draw()
        b.date_photo(n[0],""); s.assertNotIn(n[0],b.cfg["taken"])
        with s.assertRaises(ValueError): b.date_photo(n[0],"x")
        b.date_photo("../c.json","2020-01-01"); s.assertNotIn("../c.json",b.cfg["taken"])
    def test_festivals(s):
        b=s.b; on=lambda y,m,d:mock.patch.object(B.time,"localtime",lambda *a:time.struct_time((y,m,d,12,0,0,0,1,0)))
        for y,row in B.FESTIVALS.items():
            s.assertEqual(len(row),6); s.assertEqual((B.datetime.date(y,*row[4])-B.datetime.date(y,*row[3])).days in (8,9),True,y)
            for (name,scene),md in zip(B.FESTIVE,row):
                with on(y,*md): f=B.festivals_today(); s.assertEqual(len(f),1,(y,name)); s.assertIn("dates",b.ready()); s.assertEqual(name=="Navratri" or f[0] is scene,True)
        with on(2027,10,8): s.assertEqual(len(B.festivals_today()[0]()),30)
        with on(2027,10,9): s.assertEqual(B.festivals_today(),[B.scene_dussehra])
        with on(2027,10,28): s.assertIn(("Diwali",1),b.counting())
        with on(2040,1,2): s.assertEqual(B.festivals_today(),[]); b.counting()
        for _,f in B.FESTIVE: s.assertEqual(len(f()),30)
    PIT={"car":{"position":4,"lap":5,"totalLaps":15,"lastLap":87587,"compound":17,"tyreAge":6,"safety":0,"session":15},"live":True,"race":True,"best":87375,"track":"Monza","focus":{"n":12},"messages":[]}
    def test_pit_wall_race(s):
        """The F1 game: the board comes up by itself, a call goes up at once, then the result, then the usual mix."""
        b=s.b; p=b.pit; now=[1.8e9]; say=lambda n,t,age=1:{"id":n,"text":t,"age":age}; V=lambda car={},**k:{**s.PIT,"car":{**s.PIT["car"],**car},**k}; feed=[None]
        with mock.patch.object(B.time,"time",lambda:now[0]),mock.patch.object(p,"ask",lambda:feed[0]):
            b.clock=(now[0],b.clock[1]); real=B.Board.mind_the_clock; b.mind_the_clock=lambda:None
            s.assertEqual(p.poll(),10); b.cfg["pitwall"]="192.168.1.20"; s.assertEqual((p.poll(),p.there,p.phase()),(20,False,"")); s.assertNotIn("pit",b.ready())
            feed[0]=V(live=False); s.assertEqual((p.poll(),p.there,p.phase()),(10,True,"")); b.direct(); s.assertNotEqual(b.kind,"pit")
            feed[0]=V(messages=[say(1,"Safety car. Old news",50)]); s.assertEqual((p.poll(),p.phase()),(3,"board")); b.direct(); s.assertEqual(b.kind,"pit"); s.assertEqual(len(b.draw()),B.FRAMES); seed=b.seed
            b.direct(); feed[0]=V({"position":3}); now[0]+=3; p.poll(); b.direct(); s.assertEqual(b.seed,seed)   # a new place waits a moment
            now[0]+=30; p.poll(); b.direct(); s.assertEqual(b.seed,seed+1)
            feed[0]=V(messages=[say(2,"This is the ideal lap to box. Box, box if you want it.")]); now[0]+=3; p.poll(); b.direct(); s.assertEqual((b.seed,p.phase(),p.call[0]),(seed+2,"call","BOX BOX")); b.draw()
            p.poll(); b.direct(); s.assertEqual(b.seed,seed+2)   # the same call is said once
            now[0]+=31; p.poll(); b.direct(); s.assertEqual((p.phase(),b.seed),("board",seed+3))
            b.cfg["off"]=["pit"]; b.direct(); s.assertNotEqual(b.kind,"pit"); b.cfg["off"]=[]; b.cfg["mode"]="clock"; b.direct(); s.assertEqual(b.kind,"clock"); b.cfg["mode"]="auto"; b.direct(); s.assertEqual(b.kind,"pit")
            feed[0]=V({"lap":15},messages=[say(3,"Chequered flag. P4. Good job today.")]); p.poll(); b.direct(); s.assertEqual(p.phase(),"result"); b.draw()
            now[0]+=241; p.poll(); s.assertEqual(p.phase(),""); b.direct(); b.direct(); s.assertNotEqual(b.kind,"pit")   # still in the menus after the race
            feed[0]=V({"lap":1},messages=[say(4,"Lights out. Go, go, go!")]); p.poll(); s.assertEqual((p.phase(),p.call[0]),("call","GO GO GO!"))
            feed[0]=None; now[0]+=60; p.poll(); s.assertEqual(p.phase(),"board"); now[0]+=40; s.assertEqual(p.phase(),"")   # a pause is fine, and then it is over
            b.cfg["mode"]="pit"; b.direct(); s.assertEqual(b.kind,"pit"); b.draw()
    def test_pit_wall_keeps_the_wall_up(s):
        """A race after bedtime keeps the wall awake, unless somebody sent it to bed by hand."""
        b=s.b; b.cfg.update(routine=True,sleep="00:00",wake="23:59",wake_weekend="23:59"); b.up_until=b.woke=b.slept=0
        with mock.patch.object(B.Spotify,"playing",lambda x:False):
            at=time.localtime()
            if at[1:3] in ((12,31),(1,1)) or at.tm_hour==23 and at.tm_min==59: return
            s.assertTrue(b.night()); b.pit.read(s.PIT); s.assertFalse(b.night()); b.cfg["off"]=["pit"]; s.assertTrue(b.night()); b.cfg["off"]=[]; b.slept=time.time()-60; s.assertTrue(b.night())
    def test_pit_wall_pictures(s):
        r={"track":"MONZA","race":True,"best":87375,"position":20,"lap":78,"totalLaps":78,"lastLap":101202,"compound":16,"tyreAge":40,"safety":2,"session":15,"fix":12}; q={"quick":True}
        for w in (None,q):
            for x in (r,{**r,"race":False},{**r,"race":False,"best":0,"lastLap":0,"compound":0,"track":"","safety":3},{**r,"position":1,"fix":0}):
                for f in (B.scene_pit,B.scene_pit_result): s.assertEqual(len(f(x,w)),4 if w else B.FRAMES)
        said=("Red flag. Red flag. Slow down and come back to the pits.","Safety car. Slow down and hold position.","Virtual safety car. Keep your delta positive.","Track is green. Push now.","Lights out. Go, go, go!","Last lap. Bring it home.",
              "This is the ideal lap to box. Box, box if you want it.","Box this lap, box this lap. Hards are ready.","A stop is cheap under the safety car, about 11 seconds. Box this lap for hards.","Giro veloce! That's the fastest lap of the race, 1:26.870.","Good move. P3.","Time penalty. We now have 10 seconds to serve.","Front wing damage, 40 percent. We should box and change it.","It's raining. Be careful on the painted lines and kerbs.")
        for n,t in enumerate(said):
            p=B.PitWall({}); p.read({**s.PIT,"messages":[{"id":n,"text":t,"age":0}]}); big,line,_=p.call; s.assertNotIn("{",big+line); s.assertEqual(B.plain(big+line),B.plain(big+line).upper()); s.assertLessEqual(len(line),16); s.assertEqual(len(B.scene_pit_call(*p.call,q)),4)
            s.assertTrue(all(c in B.GLYPHS or c==" " for c in big+line))
    def test_pit_wall_address(s):
        for a,z in (("http://192.168.1.20:8080","192.168.1.20"),("192.168.1.20:8080/","192.168.1.20"),(" My-Mac.local ","my-mac.local"),("8.8.8.8",None),("127.0.0.1",None),("evil.com",None),("http://evil.com/a.local",None),("",None)): s.assertEqual(B.pit_address(a),z)
        b=s.b; b.change({"pitwall":"http://192.168.1.20:8080"}); s.assertEqual(b.cfg["pitwall"],"192.168.1.20"); b.change({"pitwall":"evil.com"}); s.assertEqual(b.cfg["pitwall"],"192.168.1.20"); s.assertEqual(b.status()["pitwall"],"192.168.1.20"); b.change({"pitwall":""}); s.assertEqual(b.cfg["pitwall"],"")
        s.assertIn("pitwall",B.PRIVATE)
    def test_pit_wall_feed(s):
        """Only the first line of an endless answer is read, and a Mac that is away is no trouble."""
        import http.server, socket
        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(q):
                q.send_response(200 if q.path=="/events" else 404); q.end_headers()
                try:
                    while 1: q.wfile.write(b"data: "+json.dumps(s.PIT).encode()+b"\n\n"); q.wfile.flush(); time.sleep(.02)
                except OSError: pass
            def log_message(q,*a): pass
        v=http.server.ThreadingHTTPServer(("127.0.0.1",0),H); v.daemon_threads=True; threading.Thread(target=v.serve_forever,daemon=True).start(); s.addCleanup(v.server_close); s.addCleanup(v.shutdown)
        p=B.PitWall({"pitwall":"127.0.0.1"}); p.PORT=v.server_port; s.assertEqual((p.poll(),p.phase(),p.race["track"]),(3,"board","MONZA"))
        l=socket.create_server(("127.0.0.1",0)); p.PORT=l.getsockname()[1]; l.close(); s.assertEqual((p.poll(),p.there,p.error),(20,False,""))
    def test_cricket(s):
        b=s.b; c=b.cricket; now=[1.8e9]; ev=lambda i,st,a,z,at,sa="",sb="",said="Live",kind="T20",win=0:{"id":i,"date":time.strftime("%Y-%m-%dT%H:%M:00Z",time.gmtime(at)),"status":st,"summary":said,"eventType":kind,"fullStatus":{"battingTeamId":6,"summary":"India won by 5 wkts"},
            "competitors":[{"id":"6" if n in("India","India Women") else "2","displayName":n,"abbreviation":n[:3].upper(),"color":"#050ceb","score":x,"winner":w} for n,x,w in((a,sa,win==1),(z,sb,win==2))]}
        s.assertEqual([B.innings(x) for x in ("247 & 200/2 (49 ov)","143/5 (22.4/32 ov, target 143)","720/9d","",None)],[("200/2","49",0,200),("143/5","22.4",143,143),("720/9D","",0,720),("","",0,0),("","",0,0)])
        feed=[]; days=[]
        def net(u,*a,**k): days.append(u[-8:]); return 200,json.dumps({"sports":[{"leagues":[{"events":feed+[{"id":"bad"}]}]}]}).encode(),{}
        with mock.patch.object(B,"fetch",net),mock.patch.object(B.time,"time",lambda:now[0]):
            s.assertEqual(c.poll(),10800); s.assertEqual((c.phase(),len(days)),("",2)); s.assertNotIn("cricket",b.ready()); b.kind="cricket"; b.draw()
            feed[:]=[ev("9","in","Oman","Nepal",now[0]),ev("1","pre","India","Australia",now[0]+7200,said="Scheduled")]; s.assertEqual(c.poll(),7200); s.assertEqual(c.phase(),"today"); s.assertEqual(len(b.draw()),30)
            now[0]+=7300; feed[:]=[ev("1","in","India","Australia",now[0]-100,"143/5 (17.2/20 ov, target 189)","188/6"),ev("2","in","India Women","Australia",now[0])]; days.clear(); s.assertEqual(c.poll(),90); s.assertEqual((c.match["id"],c.phase(),len(days)),("1","live",1)); k=b.scene(); s.assertEqual(len(b.draw()),30)
            feed[0]["competitors"][0]["score"]="149/5 (18/20 ov, target 189)"; c.poll(); s.assertNotEqual(k,b.scene())
            b.kind=b.before="clock"; b.until=0; b.direct(); s.assertEqual(b.view(),"cricket"); b.until=0; b.direct(); s.assertNotEqual(b.view(),"cricket")
            feed[:]=[ev("1","in","India","Australia",now[0],"100/2","",said="Stumps",kind="Test")]; s.assertEqual(c.poll(),600); s.assertEqual(c.phase(),"resting"); b.kind="cricket"; b.draw()
            feed[:]=[ev("1","post","India","Australia",now[0]-9000,"189/5","188/6",said="Result",win=1)]; c.poll(); s.assertEqual(c.phase(),"over"); b.draw(); now[0]+=43300; s.assertEqual(c.phase(),""); c.poll(); s.assertIsNone(c.match)
            for w in (0,2): feed[:]=[ev("5%d"%w,"post","India","Australia",now[0]-9000,"1","2",win=w)]; c.poll(); b.draw()
            b.change({"cricket":[]}); s.assertEqual(c.poll(),60); b.change({"cricket":["Mumbai Indians"]}); s.assertEqual(b.cfg["cricket"],["Mumbai Indians"])
        with mock.patch.object(B,"fetch",lambda *a,**k:(500,b"",{})),s.assertRaises(RuntimeError): c.poll()
    def test_party(s):
        b=s.b; now=[time.time()]; no=lambda f,*a:s.assertRaises(ValueError,f,*a)
        with mock.patch.object(B.time,"time",lambda:now[0]):
            for bad in ({"question":"","options":["a","b"]},{"question":"Q","options":["a"]},{"question":"Q","options":"ab"},{"question":"Q"}): no(b.host_game,{"do":"poll",**bad})
            b.host_game({"do":"poll","question":"Biryani or tacos?","options":["Biryani"," ","Tacos"]}); s.assertEqual(b.view(),"party"); i=b.game["id"]; s.assertEqual(b.game["options"],["Biryani","Tacos"])
            for bad in ({"id":"x","pick":0},{"id":i,"pick":2},{"id":i,"pick":True},{"id":i,"pick":-1}): no(b.play,{"do":"vote",**bad},"1")
            b.frames(); k=b.scene(); b.play({"do":"vote","id":i,"pick":0},"1"); b.play({"do":"vote","id":i,"pick":1},"1"); b.play({"do":"vote","id":i,"pick":1},"2"); s.assertEqual(b.counts(),[0,2]); 
            now[0]+=5; k2=b.scene(); s.assertNotEqual(k,k2); b.play({"do":"vote","id":i,"pick":1},"3"); s.assertEqual(b.scene(),k2); now[0]+=5; s.assertNotEqual(b.scene(),k2); s.assertEqual(len(b.draw()),30)
            s.assertNotIn("counts",b.playing("1")); s.assertEqual((b.playing("1")["mine"],b.playing("9")["mine"],b.playing()["counts"]),(1,None,[0,3]))
            no(b.play,{"do":"emoji","emoji":"heart"},"1"); now[0]+=175; b.direct(); s.assertTrue(b.game["done"]); s.assertEqual(b.view(),"party"); b.draw(); no(b.play,{"do":"vote","id":i,"pick":0},"1"); now[0]+=26; b.direct(); s.assertIsNone(b.game); s.assertNotEqual(b.view(),"party")
            for bad in ({"truths":["a","b"],"lie":0},{"truths":"abc","lie":0},{"truths":["a","b","愛"],"lie":0},{"truths":["a","b","c"],"lie":None},{"truths":["a","b","c"],"lie":3},{"truths":["a","b","c"],"lie":True}): no(b.ask,bad,"1")
            b.ask({"truths":["I met Messi","I juggle","I hate chocolate"],"lie":2,"name":"Priya"},"1"); s.assertIsNone(b.game); st=b.status(); s.assertNotIn("lie\"",json.dumps(st["pending"])); s.assertIn("I juggle",st["pending"][0]["text"])
            b.review({"id":b.pending[0]["id"],"ok":True}); s.assertEqual(b.view(),"house"); now[0]+=26; b.direct(); s.assertEqual((b.view(),b.game["kind"]),("party","truths")); s.assertNotIn("lie",b.playing("2")); b.draw(); b.play({"do":"vote","id":b.game["id"],"pick":2},"2"); b.host_game({"do":"end"}); s.assertEqual(b.playing("2")["lie"],2); b.draw(); b.host_game({"do":"end"}); s.assertIsNone(b.game)
            b.host_game({"do":"draw"}); s.assertEqual(len(b.draw()),30); no(b.host_game,{"do":"keep"}); no(b.play,{"do":"paint","cells":"x"},"1"); no(b.play,{"do":"paint","cells":[[0,0,0]]*401},"1")
            b.play({"do":"paint","cells":[[0,0,2],[31,31,11],[32,0,1],[-1,0,1],[0,1,12],[1,1,True],"x",[1]]},"1"); s.assertEqual((b.grid[0],b.grid[-1],sum(map(bool,b.grid))),(2,11,2)); f=b.draw(); s.assertEqual((len(f),f[0].getpixel((1,1))),(1,B.CORAL)); s.assertEqual(b.playing("1")["grid"][0],"2")
            s.assertIn("Saved",b.host_game({"do":"keep"})); s.assertEqual(len(B.photos()),1); b.queue.append(("guest",45,{"text":"hi","name":"A"})); b.direct(); s.assertEqual(b.view(),"guest"); now[0]+=46; b.direct(); s.assertEqual(b.view(),"party")
            b.timer({"do":"start","work":25,"rest":5,"rounds":1}); s.assertIsNone(b.game); b.host_game({"do":"clear"}); s.assertFalse(any(b.grid)); b.host_game({"do":"draw"}); s.assertIsNone(b.focus); now[0]+=1801; b.direct(); s.assertIsNone(b.game)
            no(b.play,{"do":"emoji","emoji":"x"},"1"); b.kind="clock"; b.play({"do":"emoji","emoji":"heart"},"1"); b.play({"do":"emoji","emoji":"dog"},"1"); s.assertEqual(sum(q[0]=="storm" for q in b.queue),1); b.until=0; b.direct(); s.assertEqual(b.view(),"storm"); s.assertEqual(len(b.draw()),30)
            b.cfg["guests"]=False; no(b.play,{"do":"emoji","emoji":"heart"},"1"); no(b.play,{},"1")
        s.assertEqual({len(r) for rows,_ in B.MOJI.values() for r in rows},{9}); s.assertTrue(all(set("".join(rows))-{"."}<=set(ink) for rows,ink in B.MOJI.values()))
        for n in (2,3,4):
            for votes in ([0]*n,[3]*n,[99]+[1]*(n-1)):
                for done in (False,True): B.scene_poll("What movie should we all watch together now",["Mind reading now"]*n,votes,done)
    def test_wheel_and_notes(s):
        b=s.b; now=[time.time()]
        s.assertEqual(B.read_wheel("Dinner: Tacos, , Dosa"),("Dinner",["Tacos","Dosa"])); s.assertEqual([B.read_wheel(x) for x in ("Dinner","Dinner: a",": a, b","")],[None]*4)
        for n in range(2,9):
            for p in range(n):  # the winning slice really sits under the pointer
                im,d=B.blank(); B.wheel(d,32,40,22,n,-B.TURN/4-B.TURN*(p+.5)/n); s.assertEqual(im.getpixel((32,26)),(B.CORAL,B.SUN,B.AQUA,B.BUBBLE,(120,210,100),(255,150,50),(110,120,250),B.CREAM)[p],(n,p))
        with mock.patch.object(B.time,"time",lambda:now[0]):
            with s.assertRaises(ValueError): b.spin({"name":"x"})
            b.spin({"name":"Dinner"}); s.assertEqual(b.view(),"spin"); b.frames()
            with s.assertRaises(ValueError): b.spin({"name":"Dinner"})
            now[0]+=9; b.direct(); s.assertEqual(b.view(),"picked"); b.frames(); now[0]+=26; b.direct(); s.assertNotEqual(b.view(),"picked")
            at=lambda t:dict(zip(("day","time"),time.strftime("%Y-%m-%d %H:%M",time.localtime(t)).split()))
            for bad in ({"text":""},{"text":"x","day":"2027-01-01"},{"text":"x",**at(now[0]-7200)}):
                with s.assertRaises(ValueError): b.note(bad)
            b.until=0; b.note({"text":"Love you!","name":"Ana"}); s.assertEqual(b.view(),"note"); s.assertEqual(len(b.draw()),30); s.assertIn("note",b.ready()); now[0]+=46; b.direct(); s.assertNotEqual(b.extra and b.view(),"note"); b.start("note"); b.draw(); b.start("note"); b.draw()
            b.note({"text":"Later","name":"",**at(now[0]+7200)}); s.assertEqual(sum(not n["shown"] for n in b.status()["notes"]),1); now[0]+=7300; b.direct(); s.assertTrue(all(n["shown"] for n in b.cfg["notes"])); s.assertTrue(b.view()=="note" or any(q[0]=="note" for q in b.queue))
            for n in list(b.cfg["notes"]): b.note({"id":n["id"]})
            s.assertEqual((b.cfg["notes"],b.ready().count("note")),([],0)); b.kind="note"; b.draw()
            b.cfg.update(routine=True); b.woke=0; b.up_until=0
            with mock.patch.object(b,"night",lambda:True): b.note({"text":"Morning!","name":"K"}); s.assertFalse(b.cfg["notes"][0]["shown"]); s.assertRaises(ValueError,b.play,{"do":"emoji","emoji":"heart"},"1")
            with mock.patch.object(b,"night",lambda:False): b.direct(); s.assertTrue(b.cfg["notes"][0]["shown"])
    def test_recap(s):
        b=s.b; on=lambda y,m,d:mock.patch.object(B.time,"localtime",lambda *a:time.struct_time((y,m,d,12,0,0,0,1,0)))
        with on(2026,12,31):
            s.assertIn("recap",b.ready()); s.assertEqual(len(b.draw()),30)
            for n in ("PRIYA","PRIYA","SAM"): b.tally("guests",n)
            b.tally("artists","A VERY LONG ARTIST NAME INDEED"); b.tally("artists",""); b.tally("planes"); b.tally("games"); b.tally("best",12); b.tally("best",3); s.assertEqual(b.cfg["years"]["2026"]["best"],12)
            b.date_photo(B.add_photo(png((1,2,3))),"2026-06-16"); seen=[]
            with mock.patch.object(B,"scene_recap",lambda y,c:seen.append((y,)+c) or B.scene_clock(False)):
                for _ in range(20): b.start("recap"); b.draw()
            s.assertEqual(len(set(seen)),7); s.assertIn((2026,"TOP GUEST","PRIYA","2 THINGS SENT"),seen); b.start("recap"); b.draw(); b.start("recap"); b.draw()
            B.scene_recap(2026,("TOP ARTIST","A VERY LONG ARTIST NAME INDEED","1 SONG"))
        with on(2027,1,1): s.assertIn("recap",b.ready()); b.tally("planes"); s.assertEqual(sorted(b.cfg["years"]),["2026","2027"])
        with on(2028,1,2): s.assertNotIn("recap",b.ready()); b.tally("planes"); s.assertEqual(sorted(b.cfg["years"]),["2027","2028"])
        b.saved_at=0; b.direct(); s.assertFalse(b.dirty); s.assertIn("2027",json.load(open(B.CONFIG))["years"])
    def test_power(s):
        b=s.b; b.change({"mode":"house"}); s.assertEqual(b.power(),{"on":True,"bright":80,"mode":"house","bed":False,"host":False,"wifi":False})
        b.change({"power":False}); s.assertEqual(b.view(),"off"); s.assertFalse(b.power()["on"]); s.assertTrue(json.load(open(B.CONFIG))["dark"])
        b.change({"mode":"auto","quiet":True}); b.change({"bright":40}); b.change({"up":False}); b.direct(); s.assertEqual((b.view(),b.cfg["mode"]),("off","auto"))
        b.change({"power":True}); s.assertNotEqual(b.view(),"off"); b.change({"power":False}); b.change({"mode":"house"}); s.assertEqual(b.view(),"house")
        b.change({"bed":True}); s.assertTrue(b.power()["bed"]); s.assertEqual(b.view(),"goodnight"); b.change({"bed":False}); s.assertEqual((b.view(),b.power()["bed"]),("house",False))
        b.change({"bed":True}); b.change({"power":True}); s.assertFalse(b.power()["bed"]); s.assertTrue(b.power()["on"])
        with mock.patch.object(b,"night",return_value=True): b.until=0; b.kind="off"; s.assertFalse(b.power()["on"])
        s.assertNotIn("dark",json.loads(__import__("zipfile").ZipFile(B.make_backup(b.cfg)).read("board.json"))["settings"])
    def shot(s,colour=(9,90,200)):
        f=io.BytesIO(); B.Image.new("RGB",(200,200),colour).save(f,"PNG"); return B.add_photo(f.getvalue())
    def switch(s,name): return {i:on for i,_,on in s.b.switches()}[name]
    def test_named_photo(s):
        b=s.b; one,two=s.shot(),s.shot((200,9,9)); b.name_photo(one," Mia  and Leo "); b.name_photo(two,"The beach"); mia,sea=B.voice_id("mia and leo"),B.voice_id("The beach")
        s.assertEqual([x[1] for x in b.switches()][-2:],["The beach","Mia and Leo"][::-1])
        for bad in ("mia AND leo","Wall fun","party wall","x"*33,"é"*17):
            with s.assertRaises(ValueError): b.name_photo(two,bad)
        b.name_photo("../c.json","Oops"); s.assertEqual(len(b.cfg["called"]),2)
        b.change({"power":False}); b.change({"switch":{"id":mia,"on":True}}); s.assertEqual((b.view(),b.framed,s.switch(mia)),("picture",one,True)); a=b.frames()
        b.change({"switch":{"id":sea,"on":True}}); s.assertEqual((b.framed,s.switch(mia),s.switch(sea)),(two,False,True)); s.assertNotEqual(B.fingerprint(a),B.fingerprint(b.frames()))
        b.change({"switch":{"id":mia,"on":False}}); s.assertEqual(b.framed,two)
        b.queue.append(("best",20,("MIA",5))); b.direct(); s.assertEqual(b.view(),"best"); b.until=0; b.direct(); s.assertEqual(b.view(),"picture")
        b.framed_until=time.time()-1; b.direct(); s.assertNotEqual(b.view(),"picture"); s.assertFalse(s.switch(sea))
        for other in ({"skip":True},{"mode":"house"},{"message":"hi"},{"power":False},{"bed":True},{"up":True},{"picture":""}):
            b.change({"picture":two}); s.assertEqual(b.view(),"picture",other); b.change(other); s.assertNotEqual(b.view(),"picture",other)
        b.change({"picture":"../c.json"}); s.assertIsNone(b.framed)
        b.change({"picture":two}); os.remove(os.path.join(B.MEDIA,two)); b.direct(); s.assertNotEqual(b.view(),"picture"); s.assertEqual(len([x for x in b.switches() if x[0]==sea]),0)
        b.name_photo(one,""); s.assertEqual(b.cfg["called"],{})
    def test_photo_at_night(s):
        b=s.b; one=s.shot(); b.change({"bed":True}); b.change({"picture":one}); s.assertEqual(b.view(),"picture"); b.up_until=b.framed_until=b.until=0; b.direct(); s.assertEqual(b.view(),"goodnight")
    def test_categories(s):
        b=s.b; s.assertEqual([x[1] for x in b.switches()],["Wall bedtime","Wall fun","Wall sports","Wall travel","Wall guests"])
        b.change({"switch":{"id":"mix-fun","on":True}}); seen=[]
        for _ in range(12): seen.append(b.view()); b.until=0; b.direct()
        s.assertLessEqual(set(seen),set(B.MIXES["mix-fun"])); s.assertGreaterEqual(len(set(seen)),4); s.assertTrue(all(x!=y for x,y in zip(seen,seen[1:])))
        s.assertTrue(s.switch("mix-fun")); b.change({"switch":{"id":"mix-sports","on":False}}); s.assertEqual(b.cfg["mode"],"mix-fun")
        b.change({"power":False}); s.assertFalse(s.switch("mix-fun")); b.change({"switch":{"id":"mix-fun","on":False}}); s.assertEqual((b.view(),b.cfg["mode"]),("off","auto"))
        b.change({"switch":{"id":"mix-sports","on":True}}); s.assertEqual(b.view(),"empty"); b.frames(); b.until=0; b.direct(); s.assertEqual(b.cfg["mode"],"auto"); s.assertNotEqual(b.view(),"empty")
        b.cfg["off"]=["cities","fun"]; b.change({"mode":"mix-travel"}); s.assertEqual(b.view(),"cities"); s.assertTrue(b.wanted("sky")); s.assertGreater(b.until-time.time(),200); b.frames()
        b.address="http://10.0.0.50:8080/g"; b.change({"mode":"mix-guests"}); s.assertEqual(b.view(),"scan"); b.cfg.update(wifi_name="Home",wifi_password="x"*8); b.until=0; b.direct(); s.assertEqual(b.view(),"wifi"); b.frames()
        for junk in ({"id":"zzz","on":True},{"id":["a"]},{},{"id":"next","on":False}): b.change({"switch":junk}); s.assertEqual(b.cfg["mode"],"mix-guests")
        b.change({"voice":["host","nope","bed"]}); s.assertEqual(b.cfg["voice"],["bed","host"]); b.change({"switch":{"id":"host","on":True}}); s.assertTrue(s.switch("host")); b.change({"switch":{"id":"bed","on":True}}); s.assertTrue(s.switch("bed"))
    def test_worst_case(s):
        for art,pages in B.WORST.items():
            s.assertEqual(len(pages),4)
            for x in pages: s.assertLessEqual(len(B.wrap(x,15,99)),3,x); s.assertTrue(all(len(w)<=15 for w in B.plain(x).split())); s.assertEqual(B.plain(x),x.upper())
            f=B.scene_worst(art); s.assertEqual((len(f),len({i.tobytes() for i in f})),(4,4),art)
            for moves in (False,True):
                s.b.cfg["moves"]=moves; some,ms=s.b.pixoo.choose(f,"facts"); s.assertEqual((some,ms),(list(f),B.PAGE_MS))
        s.b.kind="facts"
        for many in (3,7,14,42,49,77):
            with mock.patch.object(s.b,"dice_offset",return_value=0): s.assertEqual({s.b.pick(range(many)) for s.b.seed in range(many)},set(range(many)))
    def test_host_code(s):
        b=s.b; b.address="http://10.0.0.50:8080/g"; b.change({"mode":"house"}); b.change({"power":False}); b.change({"host":True})
        s.assertEqual((b.view(),b.power()["host"],b.power()["on"]),("hostcode",True,True)); b.frames()
        with mock.patch.object(B,"scene_scan",wraps=B.scene_scan) as m: b.cache=None; b.draw(); m.assert_called_with("http://10.0.0.50:8080/",True)
        s.assertNotIn("4321",b.address); b.change({"host":False}); s.assertEqual((b.view(),b.power()["host"]),("house",False))
        b.change({"host":True}); b.until=time.time()-1; b.direct(); s.assertEqual((b.view(),b.power()["host"]),("house",False))
        b.change({"bed":True}); b.change({"host":True}); s.assertEqual(b.view(),"hostcode"); b.up_until=b.until=0; b.direct(); s.assertEqual(b.view(),"goodnight")
    def test_wifi_switch(s):
        b=s.b; b.change({"mode":"house"}); b.change({"wifi":True}); s.assertEqual((b.view(),b.power()["wifi"]),("house",False))
        b.cfg.update(wifi_name="Home Net",wifi_password="sup3r-secret"); b.change({"power":False}); b.change({"wifi":True})
        s.assertEqual((b.view(),b.power()["wifi"],b.power()["on"]),("wifi",True,True)); s.assertNotIn("sup3r",json.dumps(b.power()))
        b.change({"host":True}); s.assertTrue(b.power()["host"]); b.change({"wifi":False}); s.assertEqual((b.view(),b.power()["wifi"]),("hostcode",False))
        b.change({"host":False}); b.change({"wifi":True}); b.until=time.time()-1; b.direct(); s.assertEqual((b.view(),b.power()["wifi"]),("house",False))
        b.change({"power":False}); b.show_wifi(); s.assertEqual(b.view(),"wifi")
    def test_no_repeats(s):
        b=s.b; b.kind=b.before="facts"; b.bag=["facts","facts","trippy","facts"]; b.until=0
        with mock.patch.object(b,"ready",return_value=["facts","trippy"]): b.direct(); s.assertEqual((b.view(),b.bag),("trippy",["facts"]*3)); b.bag=["trippy"]; b.until=0; b.direct(); s.assertEqual(b.view(),"trippy")
    def test_door(s):
        t=[1e9]
        with mock.patch.object(B.time,"time",lambda:t[0]):
            d=B.Door(); c=lambda w,p:d.check(w,p,"123456")
            s.assertIsNone(c("host","123456")); s.assertEqual(c("a",""),"PIN needed"); [s.assertEqual(c("a","111111"),"PIN needed") for _ in range(50)]
            [c("a",str(n)) for n in range(4)]; s.assertIn("Too many",c("a","123456")); t[0]+=61; s.assertEqual(c("a","x"),"PIN needed"); s.assertIn("2 min",c("a","123456")); t[0]+=121; s.assertIsNone(c("a","123456"))
            for n in range(60): c(f"p{n}",str(n))
            s.assertEqual(len(d.lately),20); s.assertIn("Too many",c("new","123456")); s.assertIsNone(c("host","123456")); t[0]+=601; s.assertIsNone(c("new","123456"))
            t[0]+=90000; c("z","1"); s.assertEqual(list(d.wrong),["z"])
        for h in ("10.0.0.50:8080","mypi.local:8080","localhost","mypi",""): s.assertTrue(B.our_name(h),h)
        for h in ("evil.example","evil.example:8080","10.0.0.50.evil.com","a.local.evil.com"): s.assertFalse(B.our_name(h),h)
    def test_personal(s):
        s.assertEqual(B.read_personal("/nope")["days"],{}); f=s.d.name+"/p.json"
        for bad in ("{","[]",'{"days":{"met":{"date":"x"}}}','{"names":["One"]}'):
            open(f,"w").write(bad); s.assertEqual(B.read_personal(f)["names"],["Alex","Sam"])
        o=B.read_personal(os.path.join(os.path.dirname(os.path.abspath(B.__file__)),"personal.example.json")); s.assertEqual(set(o["days"]),set(B.OUR_SCENES))
        s.assertEqual([y[2] for y in B.YEARLY],["New Year","The day we met","Court wedding day","Wedding day","Proposal day","Marisa's birthday"])
        with mock.patch.dict(B.OURS,{"days":{},"names":["Bartholomew","Maximiliana"]}): [s.assertEqual(len(f()),30) for f,_ in B.OUR_SCENES.values()]
    def test_no_single_picture(s):
        """Whatever the wall shows, for hours, with moving scenes on or off: the Pixoo never has a reason to restart."""
        for moves in (True,False):
            b=B.Board({**B.SETTINGS,"pixoo":"h","moves":moves,"every":15,"routine":False}); px=Fragile(); now=[time.time()]; b.misses=0; px.loop=True
            with mock.patch.object(B.time,"time",lambda:now[0]),mock.patch.object(B.time,"sleep",lambda t:now.__setitem__(0,now[0]+t)),mock.patch.object(B,"post_whole",px.post),mock.patch.object(B.Pixoo,"DOORS",("/x","/divoom_api")),mock.patch.object(B.LOG,"say"):
                b.pixoo.door,b.pixoo.slow="/divoom_api",True
                for n in range(2500):
                    b.direct()
                    if n%400==399: b.queue.append(("fun",15,n))
                    try: wait=b.send(b.scene(),b.frames())
                    except Exception as e: wait=b.lost_pixoo(e,1)
                    now[0]+=wait
            s.assertEqual(px.falls,0,moves); s.assertGreater(len(px.sizes),25); s.assertGreaterEqual(min(px.sizes),3)
    def test_new_scenes_are_gentle(s):
        """The same promise for the comics, the named photos and the categories, while somebody keeps switching between them."""
        one=s.shot()
        for moves in (True,False):
            b=B.Board({**B.SETTINGS,"pixoo":"h","moves":moves,"every":15,"routine":False}); px=Fragile(); now=[time.time()]; b.misses=0; px.loop=True; b.name_photo(one,"Us"); asks=["mix-fun",B.voice_id("Us"),"mix-sports","next","mix-travel","mix-guests"]; seen=set()
            with mock.patch.object(B.time,"time",lambda:now[0]),mock.patch.object(B.time,"sleep",lambda t:now.__setitem__(0,now[0]+t)),mock.patch.object(B,"post_whole",px.post),mock.patch.object(B.Pixoo,"DOORS",("/x","/divoom_api")),mock.patch.object(B.LOG,"say"),mock.patch.object(B,"QUESTIONS",()),mock.patch.object(B,"FACTS",("Hi",)):
                b.pixoo.door,b.pixoo.slow="/divoom_api",True
                for n in range(2500):
                    if n%120==0: b.change({"switch":{"id":asks[n//120%len(asks)],"on":True}})
                    b.direct(); seen.add(b.view())
                    try: wait=b.send(b.scene(),b.frames())
                    except Exception as e: wait=b.lost_pixoo(e,1)
                    now[0]+=wait
            s.assertEqual(px.falls,0,moves); s.assertGreaterEqual(min(px.sizes),3); s.assertLessEqual(max(px.sizes),4); s.assertLessEqual({"picture","facts","empty","cities"},seen)
    def test_pixoo_moved(s):
        p=B.Pixoo({"pixoo":"10.0.0.9"}); s.assertTrue(p.moved()); s.assertEqual(p.cfg["pixoo"],"10.0.0.25"); s.assertFalse(p.moved()); p.looked_at=0; s.assertFalse(p.moved())
        for found in ([],[("a","8.8.8.8")],[("a","10.0.0.1"),("b","10.0.0.2")]):
            with mock.patch.object(B.Pixoo,"find",return_value=found): p.looked_at=0; s.assertFalse(p.moved()); s.assertEqual(p.cfg["pixoo"],"10.0.0.25")
        b=s.b; b.cfg["pixoo"]="10.0.0.9"; n=[0]
        def nap(t):
            n[0]+=1
            if n[0]>5: raise SystemExit
        def cmd(self,**k):
            if self.cfg["pixoo"]!="10.0.0.25": raise OSError("No route")
        with mock.patch.object(B.time,"sleep",nap),mock.patch.object(B.Pixoo,"command",cmd),mock.patch("builtins.print"):
            with s.assertRaises(SystemExit): b.pixoo_loop()
        s.assertEqual((b.cfg["pixoo"],b.pixoo.error,json.load(open(B.CONFIG))["pixoo"]),("10.0.0.25","","10.0.0.25"))
    def test_many_phones(s):
        v=B.Server(("127.0.0.1",0),B.handler(s.b)); threading.Thread(target=v.serve_forever,daemon=True).start(); s.addCleanup(v.server_close); s.addCleanup(v.shutdown); s.b.start("trippy"); bad=[]
        def look():
            for _ in range(6):
                try: Image.open(io.BytesIO(urllib.request.urlopen(f"http://127.0.0.1:{v.server_port}/frame.gif").read())).verify()
                except Exception as e: bad.append(repr(e))
                s.b.cache=None
        t=[threading.Thread(target=look) for _ in range(8)]; [x.start() for x in t]; [x.join() for x in t]; s.assertEqual(bad,[])
    def test_slow_stay(s):
        """The time a scene is up starts when it can be seen, and is never too short for the newer model."""
        b=s.b; left=lambda k:round(b.start(k) or b.until-time.time()); b.cfg["every"]=20; s.assertEqual(left("trippy"),20); s.assertFalse(b.status()["slow"]); b.pixoo.slow=True; b.cfg["every"]=15; s.assertEqual(left("trippy"),38)
        s.assertFalse(b.status()["moves"]); b.change({"moves":True}); s.assertTrue(b.status()["moves"] and b.status()["slow"]); s.assertEqual((left("trippy"),left("clock")),(38,38)); b.change({"every":3}); s.assertEqual(b.cfg["every"],15); b.change({"every":120}); s.assertEqual(b.status()["every"],120); s.assertEqual(left("clock"),128)
        b.pixoo.sent_at=time.time(); s.assertEqual(left("clock"),140); b.pixoo.falls=[(time.time(),"restarted")]*2; b.cfg["every"]=15; s.assertEqual(left("trippy"),73)
    def test_one_scene(s):
        """A scene picked by hand stays, and is not sent over and over."""
        b=s.b; now=[time.time()]; p=b.pixoo; p.slow=True; n=[]
        with mock.patch.object(B.time,"time",lambda:now[0]),mock.patch.object(p,"command",lambda **k:n.append(k["Command"])),mock.patch.object(p,"breathe"):
            b.change({"mode":"match"})
            for _ in range(600): b.direct(); p.show(b.frames(),b.scene()); now[0]+=1
        s.assertEqual(b.view(),"match"); s.assertLessEqual(n.count("Draw/SendHttpGif"),3*(600//60+2))
    def test_record(s):
        """The whole title stays still on the screen, and the record and the bar move."""
        from types import SimpleNamespace as N
        s.assertEqual(B.lines_of("Yellow",4),["YELLOW"]); s.assertEqual(B.lines_of("Song (feat. Somebody With A Really Long Name And Friends)",2),["SONG"])
        for text in ("Everybody Wants To Rule The World","Supercalifragilisticexpialidocious","(","a "*200,"I Bet You Look Good On The Dancefloor While The Lights Go Down"):
            s.assertTrue(all(0<len(l)<=15 for l in B.lines_of(text,4))); s.assertLessEqual(len(B.lines_of(text,4)),4)
        s.assertEqual("".join(B.lines_of("Everybody Wants To Rule The World",4)).replace(" ",""),"EVERYBODYWANTSTORULETHEWORLD")
        def art(at,title="Everybody Wants To Rule The World",playing=True): return B.scene_art(N(track=dict(title=title,artist="Tears For Fears",at=at,length=200,seen=time.time(),playing=playing),cover=Image.new("RGB",(64,64),(200,60,60))))
        f=art(50); s.assertEqual(len(f),B.FRAMES); s.assertEqual(len({x.crop((0,34,64,64)).tobytes() for x in f}),1); s.assertGreater(len({x.crop((32,0,64,32)).tobytes() for x in f}),20)
        s.assertNotEqual(f[0].crop((0,59,64,63)).tobytes(),art(120)[0].crop((0,59,64,63)).tobytes()); s.assertEqual(len(art(50,playing=False)),1)
        for title in ("","!","\u6f22\u5b57","a "*200): art(0,title); art(999,title)
    def test_liveliest(s):
        def bar(x): im=Image.new("RGB",(64,64)); im.paste((255,255,255),(x,0,x+8,64)); return im
        wave=[bar(4+(n%4)*9) if n%15 else bar(4) for n in range(28)]+[bar(4)]*2
        some,much=B.liveliest(wave,4); s.assertEqual(len(some),4); s.assertGreater(much,.2)
        for n in (1,2,3,4,7): s.assertEqual(len(B.liveliest(wave[:n],min(4,n))[0]),min(4,n))
        s.assertEqual(B.liveliest([bar(4)]*30,4)[1],0)
        x=B.Pixoo({"animate":True,"moves":True,"pixoo":"h"}); x.slow,x.level=True,50; sent=[]; x.command=lambda **k:sent.append(k)
        s.assertTrue(x.show(wave,("fun",2))); s.assertEqual([k.get("PicNum") for k in sent],[None]+[4]*4)
    def test_listen(s):
        """A restart between two scenes is noticed, because the number in the answers jumps."""
        x=B.Pixoo({"animate":True,"moves":True,"pixoo":"h"}); now=[1e9]; x.slow,x.door,x.lit,x.level=True,x.DOORS[1],True,50; got=[]; number=[1000]
        def post(u,b): got.append(json.loads(b)["Command"]); number[0]+=2; return 200,json.dumps({"ReturnCode":0,"PacketFlag":number[0]}).encode()
        with mock.patch.object(B.time,"time",lambda:now[0]),mock.patch.object(B,"post_whole",post),mock.patch("builtins.print"):
            for _ in range(40): x.listen(); now[0]+=1
            s.assertEqual(got,["Channel/GetIndex"]*4)
            for jump in (-5,-681,3000):  # the first two are from a real one
                number[0]+=jump-2; now[0]+=10
                with s.assertRaises(ConnectionResetError): x.listen()
                now[0]+=10; x.listen()  # told once
            number[0]+=30; now[0]+=10; x.listen()  # somebody uses the Divoom app
            with mock.patch.object(B,"post_whole",side_effect=urllib.error.URLError(ConnectionRefusedError())):
                now[0]+=10
                with s.assertRaises(urllib.error.URLError): x.listen()
            x.door,x.slow="/post",False; n=len(got); now[0]+=60; x.listen(); s.assertEqual(len(got),n)
    def test_power_cut(s):
        import tempfile
        with tempfile.TemporaryDirectory() as d,mock.patch.object(B,"CONFIG",d+"/config.json"),mock.patch("builtins.print"):
            s.assertEqual(B.load(),B.SETTINGS); one={**B.SETTINGS,"message":"one"}; B.save(one); B.save({**one,"message":"two"}); s.assertEqual(B.load()["message"],"two")
            for f in ("config.json","config.json.bak"): s.assertEqual(stat.S_IMODE(os.stat(d+"/"+f).st_mode),0o600)
            for junk in ("",'{"message": "tw',"\0"*50,"[1]"):
                open(d+"/config.json","w").write(junk); s.assertEqual(B.load()["message"],"one")
            B.save({**one,"message":"three"}); s.assertEqual(B.load()["message"],"three")
            open(d+"/config.json","w").write(""); s.assertEqual(B.load()["message"],"one"); os.remove(d+"/config.json"); s.assertEqual(B.load()["message"],"one")
            open(d+"/config.json.bak","w").write("")
            with s.assertRaises(ValueError): B.load()
    def test_careful(s):
        x=B.Pixoo({"animate":True,"moves":True,"pixoo":"h"}); x.slow,x.level=True,80; now=[1e9]; sent=[]; x.command=lambda **k:sent.append(k)
        import base64
        white=Image.new("RGB",(64,64),(255,255,255)); dark=Image.new("RGB",(64,64),(40,0,0)); shine=lambda:base64.b64decode(sent[-1]["PicData"])[0]/255*.8
        with mock.patch.object(B.time,"time",lambda:now[0]),mock.patch("builtins.print") as said:
            s.assertTrue(x.show([white],("a",))); s.assertAlmostEqual(shine(),.45,2); now[0]+=30; x.show([dark],("b",)); s.assertEqual(base64.b64decode(sent[-1]["PicData"]),dark.tobytes())
            x.since=now[0]-600; x.fell(ConnectionResetError()); s.assertEqual((x.care,x.health()["falls"],x.health()["last"][1]),(1,1,"restarted")); s.assertTrue(x.moving("house")); s.assertIn("after 10 min and",said.call_args[0][0]); s.assertIn("after b (3 pictures",said.call_args[0][0])
            now[0]+=11; s.assertFalse(x.show([white],("c",))); s.assertEqual(x.due(),4); now[0]+=5; s.assertTrue(x.show([white],("c",))); s.assertAlmostEqual(shine(),.45,2)
            for e in (urllib.error.URLError(ConnectionRefusedError()),urllib.error.URLError(OSError(113,"No route")),TimeoutError()): x.since=now[0]; x.fell(e)
            s.assertEqual([w for _,w in x.falls],["restarted","restarted","dropped off the Wi-Fi","dropped off the Wi-Fi"]); s.assertEqual((x.care,x.stay()),(3,60)); json.dumps(x.health())
            now[0]+=7300; s.assertEqual((x.care,x.health()["falls"]),(0,4)); now[0]+=86400; s.assertEqual(x.health()["falls"],0)
    def test_one_piece(s):
        """A picture's headers and body leave in one go, and a hang-up is told apart from no answer."""
        import socket
        l=socket.create_server(("127.0.0.1",0)); s.addCleanup(l.close); u=f"http://127.0.0.1:{l.getsockname()[1]}/divoom_api"; body=b'{"Command":"x"}'; got=[]
        def serve():
            c,_=l.accept(); got.append(c.recv(65536)); c.sendall(b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n2\r\n{}\r\n0\r\n\r\n'); c.close(); c,_=l.accept(); c.recv(65536); c.close()
        t=threading.Thread(target=serve,daemon=True); t.start(); s.assertEqual(B.post_whole(u,body),(200,b"{}")); s.assertTrue(got[0].endswith(b"\r\n\r\n"+body))
        with s.assertRaises(ConnectionResetError): B.post_whole(u,body)
    def test_restart(s):
        """The Pixoo restarts itself: wait, give it a moment, then send brightness and picture again."""
        b=s.b; b.cfg["pixoo"]="10.0.0.25"; b.start("trippy"); did=[]; b.pixoo.slow=True; n=[0]
        def cmd(**k):
            did.append(k["Command"].split("/")[1]); n[0]+=1
            if 4<n[0]<8: raise ConnectionResetError("closed")
        def nap(t):
            did.append(t)
            if len(did)>40: raise SystemExit
        real=time.time; off=[0]
        with mock.patch.object(b.pixoo,"command",cmd),mock.patch.object(B.time,"sleep",lambda t:(off.__setitem__(0,off[0]+t),nap(t))),mock.patch.object(B.time,"time",lambda:real()+off[0]),mock.patch("builtins.print"):
            with s.assertRaises(SystemExit): b.pixoo_loop()
        s.assertEqual(did[:4],["OnOffScreen",2,"SetBrightness",2]); did=[d for d in did if d!=2]  # one thing at a time
        s.assertEqual(did[:4],["OnOffScreen","SetBrightness","ResetHttpGifId","SendHttpGif"]); bad=[i for i,d in enumerate(did) if d==15]; s.assertEqual(len(bad),3)
        k=did.index(10); s.assertEqual(did[k-2:k],["OnOffScreen","SetBrightness"]); s.assertEqual(did[k+1:k+3],["ResetHttpGifId","SendHttpGif"]); s.assertEqual(b.pixoo.error,"")
    def test_wifi(s):
        b=s.b
        with s.assertRaises(ValueError): b.show_wifi()
        c=lambda n,p:B.wifi_text({"wifi_name":n,"wifi_password":p}); s.assertEqual(c("Home","a;b\\c:d,e\"f"),'WIFI:T:WPA;S:Home;P:a\\;b\\\\c\\:d\\,e\\"f;;'); s.assertEqual((c("Open",""),c("","x")),("WIFI:T:nopass;S:Open;;",""))
        b.cfg.update(wifi_name="Home Net",wifi_password="sup3r-secret"); b.until=0; b.show_wifi(); s.assertEqual(b.view(),"wifi"); s.assertEqual(len(b.frames()),1); s.assertNotIn("sup3r",json.dumps(b.status())); B.scene_wifi(c("x"*20,"y"*50))
    def test_smoother_motion(s):
        """Four close pictures that play quickly, without a jump or a flicker. Not for stories, not after a restart, and not when it is off."""
        x=B.Pixoo({"animate":True,"moves":True,"smooth":True,"pixoo":"h"}); x.slow=True; w={**s.b.weather.now(),"look":1}; at=lambda f,some:[next(n for n,g in enumerate(f) if g is q) for q in some]
        for f in B.FUN.keys()-B.STORIES:
            fr=f(w); some,ms=x.choose(fr,"fun"); s.assertEqual(len(some),4,f); s.assertTrue(150<=ms<=300); n=at(fr,some); s.assertLessEqual(max((b-a)%30 for a,b in zip(n,n[1:3])),3,f)
        fr=B.scene_trippy(1); s.assertEqual(x.choose(fr,"trippy")[1],150); slow=x.choose(fr,"dates"); s.assertEqual(slow[1],750)
        fr.story=True; s.assertEqual(x.choose(fr,"trippy")[1],750); fr.story=False; x.cfg["smooth"]=False; s.assertEqual(x.choose(fr,"trippy")[1],750); x.cfg["smooth"]=True
        x.falls=[(time.time(),"x")]; s.assertEqual(x.choose(fr,"trippy")[1],750); x.falls=[]
        still=B.Loop([Image.new("RGB",(64,64),(9,9,9)) for _ in range(30)]); s.assertEqual(x.choose(still,"gifs")[1],750)
        flash=B.Loop([Image.new("RGB",(64,64),(255,)*3 if n%2 else (0,)*3) for n in range(30)]); s.assertGreaterEqual(x.choose(flash,"gifs")[1],300); s.assertEqual(x.choose(B.fun_frog(w),"fun")[1],300)
        for n in (4,5,7): s.assertEqual(len(x.choose(B.Loop(list(fr)[:n],400),"gifs")[0]),4)
        b=s.b; b.fun=B.fun_toaster; b.kind="fun"; s.assertTrue(b.draw().story); b.fun=B.fun_penguins; s.assertFalse(b.draw().story)
        s.assertTrue(b.status()["smooth"]); b.change({"smooth":False}); s.assertFalse(b.status()["smooth"]); b.change({"smooth":"yes"}); s.assertFalse(b.status()["smooth"])
    def test_perfect_loops(s):
        """Scenes drawn for four pictures: the step back to the start is like the others. If anything is wrong, the wall picks four as before."""
        b=s.b; x=b.pixoo; b.cfg.update(moves=True,smooth=True); x.slow=True; x.level=80; step=lambda p,q:sum(B.ImageStat.Stat(B.ImageChops.difference(p,q)).mean)
        for look in range(6):
            for f in B.LOOPERS:
                b.kind,b.fun,b.look="fun",f,look; out=b.draw(); s.assertEqual(len(out),30); some,ms=x.choose(out,"fun"); s.assertEqual((len(some),ms),(4,B.QUICK_MS),f)
                d=[step(some[n],some[(n+1)%4]) for n in range(4)]; s.assertLess(max(d),1.9*min(d)+3,(f,look,d)); s.assertGreater(min(d),1)
        for n in (0,2,4):
            q=B.scene_trippy(n,True); d=[step(q[k],q[(k+1)%4]) for k in range(4)]; s.assertLess(max(d),1.2*min(d))
        b.fun=B.fun_train; real=B.fun_train; 
        def broken(w):
            if w.get("quick"): raise ValueError("no")
            return real(w)
        with mock.patch.object(B,"LOOPERS",{broken}): b.fun=broken; out=b.draw(); s.assertIsNone(out.quick); s.assertEqual(len(x.choose(out,"fun")[0]),4)
        b.fun=real
        for off in ({"smooth":False},{"moves":False}):
            b.cfg.update(off); s.assertIsNone(b.draw().quick); b.cfg.update(moves=True,smooth=True)
        x.falls=[(time.time(),"x")]; s.assertIsNone(b.draw().quick); s.assertEqual(x.choose(b.draw(),"fun")[1],750); x.falls=[]; x.slow=False; s.assertIsNone(b.draw().quick)
    def test_gifs_that_loop_well(s):
        """Of the GIFs it tries, it keeps the ones that loop best, and a rating that fails is no trouble."""
        B.os.makedirs(B.FINDS,exist_ok=True); ball=lambda at:(lambda im:(B.ImageDraw.Draw(im).ellipse((at,20,at+20,40),fill=(255,80,40)),im)[1])(Image.new("RGB",(64,64),(20,30,60)))
        def put(name,fr): fr[0].save(B.os.path.join(B.FINDS,name),"PNG",save_all=True,append_images=fr[1:],duration=100); return name
        smooth=put("1000-00000001.png",[ball(round(22+16*B.math.sin(k*B.TURN/8))) for k in range(24)]); still=put("1000-00000002.png",[ball(20) if k%2 else ball(20).point(lambda v:min(255,v+1)) for k in range(24)])
        wild=put("1000-00000003.png",[Image.new("RGB",(64,64),B.POP[k%5]) for k in range(24)]); F=B.Finds
        s.assertLess(F.loops(smooth),F.loops(wild)); s.assertLess(F.loops(wild),F.loops(still)); s.assertEqual(F.loops("1000-0000000f.png"),2)
        f=s.b.finds; order=iter([still,smooth,wild]); s.b.cfg["giphy_key"]="k"
        with mock.patch.object(f,"search",lambda *a:[{"id":str(k)} for k in range(3)]),mock.patch.object(f,"take",lambda g,t:next(order)): s.assertEqual(f.gather("x",B.random.Random(1),1),1)
        s.assertEqual(B.photos(B.FINDS),[smooth])
    def test_the_badge(s):
        """Ours is the real badge, with the same number of points in every row. The other team keeps its plain shield."""
        for rows in (B.BADGE,B.BIG_BADGE): s.assertEqual(len({len(r) for r in rows}),1); s.assertEqual(set("".join(rows)),set(".KGWRYBN"))
        im=Image.new("RGB",(64,64)); d=B.ImageDraw.Draw(im); B.shield(d,13,8,{"colour":"ffffff","name":"X"},False); s.assertNotIn(B.BADGE_INK["N"],{c for _,c in im.getcolors()}); B.shield(d,40,8,{"colour":"","name":"B"},True); s.assertIn(B.BADGE_INK["N"],{c for _,c in im.getcolors()})
    def test_real_badges(s):
        """The other team's real badge is fetched once and kept. If that fails, there is a plain shield."""
        big=Image.new("RGBA",(500,500),(0,0,0,0)); B.ImageDraw.Draw(big).ellipse((100,20,400,480),fill=(10,200,90,255)); raw=io.BytesIO(); big.save(raw,"PNG"); asked=[]; answer=[(500,b"",{})]
        def net(u,*a,**k): asked.append(u); return answer[0]
        team=lambda logo:{"home":{"name":"BAR","colour":"004d98","score":0,"logo":""},"away":{"name":"XYZ","colour":"ff8800","score":0,"logo":logo},"ours":"home","theirs":"away"}
        def green():
            im=Image.new("RGB",(64,64)); B.shield(B.ImageDraw.Draw(im),54,8,f.match["away"],False); return sum(n for n,c in im.getcolors() if c[1]>c[0]+90 and c[1]>c[2]+40)
        with mock.patch.object(B,"fetch",net),mock.patch.object(B,"BADGES",s.d.name+"/b"),mock.patch.dict(B.badges,clear=True):
            f=B.Football(); f.fetch_badges()
            for bad in ("https://evil.example/500/7.png","http://a.espncdn.com/500/7.png","https://a.espncdn.com/../x.png","") : f.match=team(bad); f.badge_tried.clear(); f.fetch_badges(); s.assertEqual(green(),0)
            s.assertEqual(asked,[]); f.badge_tried.clear(); f.match=team("https://a.espncdn.com/i/teamlogos/soccer/500/86.png"); f.fetch_badges(); f.fetch_badges(); s.assertEqual(len(asked),1); s.assertEqual(green(),0)
            f.badge_tried.clear(); answer[0]=(200,b"junk",{}); f.fetch_badges(); s.assertEqual(green(),0)
            f.badge_tried.clear(); answer[0]=(200,raw.getvalue(),{}); f.fetch_badges(); s.assertGreater(green(),100); s.assertEqual(B.badges["86"].size,(14,21)); n=len(asked); f.fetch_badges()
            B.badges.clear(); g=B.Football(); g.match=f.match; g.fetch_badges(); s.assertEqual(len(asked),n); s.assertGreater(green(),100)  # after a restart it comes from the card
        read=lambda t:B.Football().read({"id":"1","date":"2030-01-01T10:00Z","competitions":[{"competitors":[{"homeAway":"home","team":{"id":"83","abbreviation":"BAR"}},{"homeAway":"away","team":{"id":"9","abbreviation":"X",**t}}],"status":{"type":{"state":"pre"}}}]},"esp.1")["away"]["logo"]
        s.assertEqual(read({"logo":"a"}),"a"); s.assertEqual(read({"logos":[{"href":"b"}]}),"b"); s.assertEqual(read({"logos":[]}),""); s.assertEqual(read({}),"")
    def test_nothing_looks_frozen(s):
        """A GIF moves wherever it is shown, also a short one. One that only seems to move is not kept."""
        s.b.cfg.update(moves=True,smooth=True); x=s.b.pixoo; x.slow=True; B.os.makedirs(B.FINDS,exist_ok=True); noise=lambda:Image.effect_noise((64,64),60).convert("RGB")
        car=lambda at:(lambda im:(B.ImageDraw.Draw(im).rectangle((at,30,at+30,44),fill=(210,30,30)),im)[1])(Image.new("RGB",(64,64),(90,100,90)))
        def put(name,fr,folder): fr[0].save(B.os.path.join(folder,name),"PNG",save_all=True,append_images=fr[1:],duration=90); return name
        B.os.makedirs(B.MEDIA,exist_ok=True); drive=[car(8+round(12+12*B.math.sin(n*B.TURN/20))) for n in range(20)]; name=put(f"{int(time.time())}-00000001.png",drive,B.MEDIA)
        different=lambda fr:len({f.tobytes() for f in fr})
        s.b.cfg["years"]={}; s.b.start("recap"); s.b.recap=1; s.assertEqual(len(s.b.draw()),20); some,ms=x.choose(s.b.draw(),"recap"); s.assertGreaterEqual(different(some),2); s.assertLessEqual(ms,300)
        x.falls=[(time.time(),"x")]; s.assertGreaterEqual(different(x.choose(s.b.draw(),"recap")[0]),3); x.falls=[]
        s.b.cfg["taken"]={name:"2020-01-01"}; s.assertGreaterEqual(different(x.choose(B.scene_memory(drive,B.datetime.date(2020,1,1)),"memory")[0]),3)
        for n in (2,3): some,ms=x.choose(B.Loop(drive[:n*3:3],70),"gifs"); s.assertEqual(different(some),n); s.assertTrue(3<=len(some)<=4); s.assertEqual(ms,150)
        grain=[Image.blend(car(20),noise(),.04) for _ in range(20)]; s.assertIsNone(B.burst(grain)); s.assertIsNotNone(B.burst(drive))
        a=put("1000-0000000a.png",grain,B.FINDS); b=put("1000-0000000b.png",drive,B.FINDS); f=s.b.finds; f.book["day"]="2030-01-01"; f.book["titles"]={a:"A",b:"B"}
        s.assertEqual(f.check(),2); s.assertEqual(B.photos(B.FINDS),[b]); s.assertEqual((f.book["day"],f.book["good"],f.book["titles"]),("",[b],{b:"B"})); s.assertEqual(f.check(),0); s.assertEqual(B.Finds(s.b.cfg).book["good"],[b])
    def test_custom_channel(s):
        """The Pixoo plays its own GIFs after one command, and the wall carries on if it does not want to."""
        b=s.b; x=b.pixoo; x.slow=True; b.cfg["moves"]=True; sent=[]; no=[False]
        def ask(**k):
            sent.append(k["Command"]+str(k.get("SelectIndex","")))
            if no[0] and k["Command"]=="Channel/SetIndex": raise B.Refused("no")
            return {}
        with mock.patch.object(x,"ask",ask),mock.patch.object(B.time,"sleep",lambda *a:None):
            s.assertIn("divoom",B.copy.deepcopy(b.cfg)["off"] or ["divoom"]); b.cfg["off"]=[]; b.start("divoom"); s.assertGreaterEqual(b.until-time.time(),119); b.send(b.scene(),b.frames()); s.assertEqual(sent.count("Channel/SetIndex3"),1); s.assertNotIn("Draw/SendHttpGif",sent)
            b.send(b.scene(),b.frames()); b.start("divoom"); b.send(b.scene(),b.frames()); s.assertEqual(sent.count("Channel/SetIndex3"),1); s.assertEqual(x.motion(b.scene()),"Moving")  # it stays on
            x.sent_at=x.checked_at=0; sent.clear(); b.start("trippy"); b.send(b.scene(),b.frames()); s.assertEqual(sent.count("Draw/SendHttpGif"),4); s.assertIn("Draw/ResetHttpGifId",sent)
            x.sent_at=0; no[0]=True; b.start("divoom"); b.send(b.scene(),b.frames()); s.assertEqual(b.until,0); s.assertNotIn("divoom",b.ready()); x.scene=None; sent.clear()
            b.cfg["mode"]="divoom"; b.direct(); s.assertNotEqual(b.kind,"divoom"); x.refused_at=time.time()-3601; s.assertIn("divoom",b.ready())
        old={"lively":2,"off":["clock"]}; s.assertTrue(B.liven(old)); s.assertEqual(old,{"lively":3,"off":["clock","divoom"]}); s.assertFalse(B.liven(old))
    def test_moves_on(s):
        """A restart does not freeze the scenes, because stills are no safer than loops."""
        x=B.Pixoo({"animate":True,"moves":True,"pixoo":"h"}); x.slow=True; up=[]; x.ask=lambda **k:k["Command"].endswith("HttpGif") and up.append(k["PicNum"])
        with mock.patch.object(B.LOG,"say"),mock.patch.object(B.time,"sleep"): [x.fell(ConnectionResetError()) for _ in range(3)]; x.show([B.Image.new("RGB",(64,64),(n*8,n*50%255,0)) for n in range(30)],("fun",1))
        s.assertEqual(up,[4]*4)
    def test_new_scenes(s):
        """Every fun scene draws in all weathers, by day and by night."""
        for f in B.FUN:
            for sky,night in (("snow",True),("clear",False)): s.assertEqual({i.size for i in f({**B.Weather({**B.SETTINGS}).now(),"sky":sky,"night":night})},{(64,64)},f)
    def test_no_rush(s):
        """No command right after a picture, and no picture at all when the wall is switched on at night."""
        x=B.Pixoo({"animate":True,"moves":False,"pixoo":"h"}); x.slow,x.lit,x.level=True,True,80; now=[1e9]; sent=[]; x.command=lambda **k:sent.append(k["Command"])
        with mock.patch.object(B.time,"time",lambda:now[0]),mock.patch.object(B.time,"sleep"):
            x.show([Image.new("RGB",(64,64),(9,9,9))],("clock",)); sent.clear(); now[0]+=1; x.light(True,26); s.assertEqual(sent,[]); now[0]+=4; x.light(True,26); s.assertEqual(sent,["Channel/SetBrightness"])
        b=s.b; b.cfg["routine"]=True
        with mock.patch.object(b,"night",lambda:True):
            b.seed=0; b.kind="clock"; b.direct(); s.assertEqual(b.view(),"off"); b.kind="clock"; b.direct(); s.assertEqual(b.view(),"goodnight")
    def test_lively(s):
        """The plain scenes leave the auto mix once, and come back for good if the host wants them."""
        cfg={**B.copy.deepcopy(B.SETTINGS),"off":["tennis"]}; s.assertTrue(B.liven(cfg)); s.assertEqual(set(cfg["off"]),{"tennis",*B.PLAIN}); cfg["off"]=[]; s.assertFalse(B.liven(cfg)); s.assertEqual(cfg["off"],[])
        b=s.b; b.address="http://x"; b.cfg["lively"]=False; B.liven(b.cfg); seen=[]
        for _ in range(80): b.until=0; b.direct(); seen.append(b.kind)
        s.assertFalse(set(seen)&set(B.PLAIN),seen); s.assertGreater(seen.count("fun"),max(seen.count(k) for k in set(seen)-{"fun"}))
        b.change({"mode":"scan"}); s.assertEqual(b.view(),"scan"); b.change({"mode":"auto"})
        b.cfg["transit_key"]="k"
        for day,t,want in ((0,8,1),(5,8,0),(0,14,0)):
            with mock.patch.object(B.time,"localtime",lambda *a,d=day,h=t:time.struct_time((2027,5,10,h,0,0,d,130,1))): s.assertEqual(b.train_time(),bool(want))
        old={**B.SETTINGS,"lively":True,"off":["facts","scan"]}; s.assertTrue(B.liven(old)); s.assertEqual(old["off"],["scan","divoom"]); old["off"].append("facts"); s.assertFalse(B.liven(old))
    def test_log(s):
        """Troubles also land in a small CSV file, without keys, and only the host can fetch it."""
        import csv,tempfile
        now=[time.time()]
        with tempfile.TemporaryDirectory() as d,mock.patch("builtins.print"),mock.patch.object(B.time,"time",lambda:now[0]):
            l=B.Log(); l.say("pixoo","before there is a file"); l.path,l.cfg=d+"/wall-log.csv",{"transit_key":"se cret/1","pin":"123456","phones":{}}
            rows=lambda:list(csv.DictReader(open(l.path,newline="")))
            l.say("trains","bad se cret/1 and se+cret%2F1, 123456"); s.assertEqual(rows()[0]["event"],"bad *** and ***, ***"); s.assertEqual(stat.S_IMODE(os.stat(l.path).st_mode),0o600)
            for _ in range(20): l.say("flights",'no, "luck"\nat all'); now[0]+=60
            s.assertEqual([r["event"] for r in rows() if r["part"]=="flights"],['no, "luck" at all']*2)
            x=B.Pixoo({"moves":True,"pixoo":"h"}); x.slow=True; x.dim([Image.new("RGB",(64,64),(9,9,9))]*4,"trippy"); x.since=now[0]-600; x.sent_count=31
            with mock.patch.object(B,"LOG",l): x.fell(ConnectionResetError())
            r=rows()[-1]; s.assertEqual([r[k] for k in ("part","showing","pictures","minutes_up","pictures_sent","careful_level","moving_scenes")],["pixoo","trippy","4","10.0","31","1","on"]); s.assertTrue(r["event"].startswith("restarted after 10 min"))
            l.FULL=10; l.say("wall","started"); s.assertTrue(os.path.exists(l.path+".old")); s.assertEqual(len(rows()),1)
            l.path="/nowhere/x.csv"; l.say("wall","still runs")
            with mock.patch.object(B.LOG,"path",d+"/wall-log.csv"):
                v=B.Server(("127.0.0.1",0),B.handler(s.b)); threading.Thread(target=v.serve_forever,daemon=True).start(); s.addCleanup(v.server_close); s.addCleanup(v.shutdown); s.b.cfg["pin"]="4321"; u=f"http://127.0.0.1:{v.server_port}/log.csv"
                with s.assertRaises(urllib.error.HTTPError) as e: urllib.request.urlopen(u)
                s.assertEqual(e.exception.code,403); got=urllib.request.urlopen(urllib.request.Request(u,headers={"X-Pin":"4321"})).read().decode(); s.assertEqual(got.count("careful_level"),1); s.assertIn("restarted after",got); s.assertIn("started",got)
    def test_phones(s):
        """Who is home, by phones their owners added."""
        b=s.b; p=b.phones; p.WAIT=0; now=[time.time()]; A,C,R,X="aa:00:00:00:00:01","aa:00:00:00:00:02","aa:00:00:00:00:99","aa:00:00:00:00:41"; net={"192.168.1.1":R,"192.168.1.5":A,"192.168.1.6":C,"192.168.1.41":X}; asked=[]
        b.cfg.update(pixoo="192.168.1.41"); b.change({"family":["ANA","BEN"]}); b.kind="clock"
        def knock(ips): asked.append(set(ips)); return {i:m for i,m in net.items() if i in ips}
        with mock.patch.object(B.time,"time",lambda:now[0]),mock.patch.object(p,"table",lambda:dict(net)),mock.patch.object(p,"router",lambda:"192.168.1.1"),mock.patch.object(p,"knock",knock):
            s.assertEqual(p.poll(),([],False)); s.assertEqual(asked,[])  # nobody added a phone: ask nobody
            with s.assertRaises(ValueError): b.mine({"name":"EVE","on":True},"192.168.1.5")
            with s.assertRaises(ValueError): b.mine({"name":"ANA","on":True},"192.168.1.200")
            b.mine({"name":"BEN","on":True},"192.168.1.5"); b.mine({"name":"ANA","on":True},"192.168.1.5"); s.assertEqual(list(b.cfg["phones"]),["ANA"]); b.mine({"name":"BEN","on":True},"192.168.1.6")
            told=json.dumps(b.status()); s.assertEqual(b.status()["phones"],{"ANA":True,"BEN":True}); s.assertNotIn(A,told); s.assertNotIn("192.168.1.5",told)
            def minutes(n):
                out=[]
                for _ in range(n): now[0]+=60; out.append(p.poll())
                return out
            minutes(5); s.assertEqual(p.out(),[]); del net["192.168.1.6"]; minutes(18); s.assertEqual(p.out(),[]); k=(b.start("house"),b.scene())[1]; minutes(4); s.assertEqual(p.out(),["BEN"]); s.assertNotEqual(k,b.scene())
            with mock.patch.object(B,"scene_house",wraps=B.scene_house) as h: b.draw(); s.assertEqual(h.call_args[0][1],["ANA"])
            s.assertFalse(any("192.168.1.41" in a for a in asked)); wide=sum(len(a)>200 for a in asked); minutes(30); s.assertLessEqual(sum(len(a)>200 for a in asked)-wide,2)  # leaves the Pixoo in peace, and rarely asks everybody
            net["192.168.1.77"]=C; got=[g for g in minutes(16) if g[0]]; s.assertEqual(got,[(["BEN"],True)]); s.assertEqual(b.cfg["phones"]["BEN"]["ip"],"192.168.1.77"); s.assertEqual(p.out(),[])
            saved=dict(net); net.clear(); minutes(60); s.assertEqual(p.out(),[]); net.update(saved)  # the Pi was cut off, not the people
            del net["192.168.1.5"]; del net["192.168.1.77"]; minutes(25); s.assertEqual(p.out(),["ANA","BEN"]); s.assertEqual(len(b.draw()),30)
            b.mine({"name":"BEN"},"x"); s.assertEqual(list(b.cfg["phones"]),["ANA"]); b.change({"family":["BEN"]}); s.assertEqual(b.cfg["phones"],{})
        s.assertIn("phones",B.PRIVATE)
        arp="IP address       HW type     Flags       HW address            Mask     Device\n192.168.1.5      0x1         0x2         AA:00:00:00:00:01     *        wlan0\n192.168.1.6      0x1         0x0         00:00:00:00:00:00     *        wlan0\n"
        with mock.patch("builtins.open",mock.mock_open(read_data=arp)): s.assertEqual(B.Phones.table(),{"192.168.1.5":A})
        route="Iface Destination Gateway Flags RefCnt Use Metric Mask MTU Window IRTT\nwlan0 00000000 0101A8C0 0003 0 0 600 00000000 0 0 0\nwlan0 0001A8C0 00000000 0001 0 0 600 00FFFFFF 0 0 0\n"
        with mock.patch("builtins.open",mock.mock_open(read_data=route)): s.assertEqual(B.Phones.router(),"192.168.1.1")
    def test_turns(s):
        """The most important line is up halfway, the moment that a still shows."""
        for n in (1,2,3,4): s.assertEqual(B.turns(list("abcd")[:n],15),"a"); s.assertEqual({B.turns(list("abcd")[:n],i) for i in range(30)},set("abcd"[:n]))
    def test_no_flash(s):
        """No scene goes up with a picture that is all one colour, as a wipe between two parts has."""
        from PIL import ImageStat
        detail=lambda f:ImageStat.Stat(f.convert("L").resize((16,16))).stddev[0]
        for *_,scene in B.DATES:
            f=scene(); usual=sorted(map(detail,f))[15]; p,_=B.liveliest(f,4); s.assertGreater(min(map(detail,p)),usual*.45)
    def test_lively_days(s):
        """Special days and the house move enough to go up as loops."""
        w=s.b.weather.now()
        for f in [x[-1] for x in B.DATES]+[x[-1] for x in B.FESTIVE]: s.assertGreater(B.liveliest(f(),4)[1],.09)
        with mock.patch.object(s.b.weather,"now",lambda:{**w,"hour":13.,"night":False}): s.b.start("house"); s.assertGreater(B.liveliest(s.b.draw(),4)[1],.07)  # by day: at night they sleep
    def test_new_year(s):
        """Nobody goes to bed before midnight on New Year's Eve, unless they say so."""
        b=s.b; b.cfg["routine"]=True; now=[0]; lt=time.localtime; at=lambda *t:now.__setitem__(0,time.mktime((*t,0,0,0,-1)))
        with mock.patch.object(B.time,"time",lambda:now[0]),mock.patch.object(B.time,"localtime",lambda t=None:lt(now[0] if t is None else t)):
            b.up_until=b.woke=b.slept=0
            for t,dark in (((2026,12,30,23,40),True),((2026,12,31,23,40),False),((2027,1,1,0,10),False),((2027,1,1,0,31),True),((2026,12,31,3,0),True)): at(*t); s.assertEqual(b.night(),dark,t)
            b.seed=5; at(2026,12,31,23,50); b.until=0; b.direct(); s.assertEqual(b.view(),"midnight"); k=b.scene(); at(2026,12,31,23,51); s.assertEqual(B.new_year(),9); b.direct()
            with mock.patch.object(B,"scene_new_year",wraps=B.scene_new_year) as n:
                b.draw(); s.assertEqual(n.call_args[0],(9,)); at(2027,1,1,0,0); b.direct(); s.assertEqual(b.view(),"newyear"); b.draw(); s.assertEqual(n.call_args[0],(0,))
            at(2027,1,1,0,30); b.direct(); s.assertEqual(b.view(),"goodnight")
            at(2026,12,31,23,50); b.slept=now[0]-60; s.assertTrue(b.night()); b.slept=0
            at(2027,1,1,12,0); b.kind="newyear"; b.until=now[0]+500; b.direct(); s.assertNotEqual(b.view(),"newyear")
    def test_clock_put_back(s):
        """After a power cut the Pi guesses the time. Nothing may wait for a time that has gone."""
        b=s.b; now,steady=[2e9],[50.]
        with mock.patch.object(B.time,"time",lambda:now[0]),mock.patch.object(B.time,"monotonic",lambda:steady[0]),mock.patch("builtins.print"):
            b.clock=now[0],steady[0]; b.pixoo.sent_at=b.weather.at=2e9-10; b.pixoo.falls=[(2e9-30,"x")]; b.until=2e9+9999; b.cfg["message"]="hi"
            now[0]+=1; steady[0]+=1; b.mind_the_clock(); s.assertEqual(b.until,2e9+9999)
            now[0]-=36000; steady[0]+=1; b.mind_the_clock(); s.assertEqual(b.until,0); s.assertLess(b.pixoo.sent_at,now[0]); s.assertGreater(b.pixoo.sent_at,now[0]-20); s.assertLess(b.weather.at,now[0]); s.assertLess(b.pixoo.falls[0][0],now[0])
            b.until=now[0]+50; b.mind_the_clock(); s.assertEqual(b.until,now[0]+50)
    def test_odd_answers(s):
        """Half an answer from a service is turned away, and what was known before stays."""
        b=s.b; b.cfg.update(lat=40.,lon=-74.); good={"current":{"temperature_2m":4.2,"weather_code":61,"is_day":1,"wind_speed_10m":None},"daily":{"sunset":["2026-12-28T16:42"],"temperature_2m_max":["x"]}}; say=lambda d:mock.patch.object(B,"fetch",lambda *a,**k:(200,json.dumps(d).encode(),{}))
        with say(good): b.weather.poll()
        s.assertEqual((b.weather.data["c"],b.weather.data["max"],b.weather.data["wet"]),(4.2,None,0)); good["current"]["temperature_2m"]="warm"
        with say(good),s.assertRaises(ValueError): b.weather.poll()
        s.assertEqual(b.weather.data["c"],4.2); s.assertIsNone(B.Flights.tidy({"lat":None,"lon":3})); s.assertEqual(B.Flights.tidy({"lat":1,"lon":3,"alt_baro":"x","gs":[]})["alt_baro"],None)
        s.assertIsNone(B.Flights.tidy_route({"origin":{"iata_code":"JFK"}})); s.assertEqual(B.plain(None),""); s.assertEqual([B.figure(x) for x in (1,2.5,None,"3",True,float("nan"),float("inf"))],[1,2.5]+[None]*5)
    def test_own_slip(s):
        """A mistake in a scene is not counted as a restart of the Pixoo."""
        b=s.b; b.pixoo.since=1; n=[0]
        def stop(_): n[0]+=1; (_ for _ in ()).throw(KeyboardInterrupt()) if n[0]>2 else None
        with mock.patch.object(b,"scene",side_effect=TypeError("oops")),mock.patch.object(B.time,"sleep",stop),mock.patch("builtins.print"),s.assertRaises(KeyboardInterrupt): b.pixoo_loop()
        s.assertEqual(b.pixoo.falls,[])
    def test_at_once(s):
        """Whoever taps Next gets a whole scene after a short rest, and a scene that is up is left alone."""
        x=B.Pixoo({"animate":True,"moves":True,"pixoo":"h"}); now=[1e9]; x.slow=True; up=[]; x.ask=lambda **k:up.append(k["PicNum"]) if k["Command"].endswith("HttpGif") else None
        def f(c): return [B.Image.new("RGB",(64,64),(c,i*8,(i*50)%255)) for i in range(30)]
        with mock.patch.object(B.time,"time",lambda:now[0]),mock.patch.object(B.time,"sleep",lambda _:None),mock.patch.object(B,"liveliest",lambda a,n:(a[:n],.3)):
            def go(c,t,kind="fun"): now[0]+=t; up.clear(); x.show(f(c),(kind,c)); return up[:]
            s.assertEqual(go(1,0),[4]*4); s.assertTrue(x.settled(("fun",1))); s.assertEqual(go(2,11),[]); s.assertEqual(x.due(),1); s.assertEqual(go(2,1),[4]*4); s.assertEqual(go(2,200),[])
            s.assertEqual(go(3,100,"clock"),[3]*3); s.assertEqual(go(3,59,"clock"),[]); s.assertEqual(go(3,1,"clock"),[3]*3)  # another moment of a still
    def test_cover(s):
        """A record turns with three pictures for every song, and stands still when the music does."""
        from types import SimpleNamespace as N
        x=B.Pixoo({"animate":True,"moves":True,"pixoo":"h"}); now=[1e9]; x.slow=True; up=[]; x.ask=lambda **k:k["Command"].endswith("HttpGif") and up.append((round(now[0]-1e9),k["PicNum"],k["PicSpeed"],k["PicData"]))
        art=lambda n,on=True:B.scene_art(N(track=dict(title=f"S{n}",artist="A",at=9,length=200,seen=now[0],playing=on),cover=B.Image.new("RGB",(64,64),(200,60,60))))
        with mock.patch.object(B.time,"time",lambda:now[0]),mock.patch.object(B.time,"sleep",lambda _:None):
            one,two,off=art(1),art(2),art(2,False)
            for n in range(110): x.show(one,("art",1,"u1","S1",True)); now[0]+=1
            s.assertEqual([u[:3] for u in up],[(0,3,500)]*3); s.assertEqual(len({u[3] for u in up}),3); s.assertEqual(x.motion(("art",1,"u1","S1",True)),"Moving"); up.clear()
            x.show(two,("art",1,"u2","S2",True)); s.assertEqual([u[0] for u in up],[110]*3); up.clear(); now[0]+=12
            x.show(off,("art",1,"u2","S2",False)); s.assertEqual((len(up),len({u[3] for u in up})),(3,1)); s.assertIn("still",x.motion(("art",1,"u2","S2",False)))
    def test_one_new_song(s):
        """The new cover and the new title come at the same moment, so a song is never announced twice."""
        b=s.b; b.cfg["refresh_token"]="x"; b.spotify.expires=time.time()+999; seen=[]; raw=io.BytesIO(); B.Image.new("RGB",(80,80),(9,9,200)).save(raw,"PNG")
        song=lambda n:json.dumps({"is_playing":True,"progress_ms":5000,"item":{"name":f"S{n}","duration_ms":200000,"artists":[{"name":"A"}],"album":{"images":[{"url":f"http://i/{n}","width":300}]}}}).encode()
        now=[1]
        def fetch(url,*a,**k):
            seen.append(b.playing_now())
            return (200,raw.getvalue(),{}) if url.startswith("http://i/") else (200,song(now[0]),{})
        with mock.patch.object(B,"fetch",fetch):
            b.spotify.poll(); s.assertEqual(b.playing_now(),("S1","http://i/1")); now[0]=2; seen.clear(); b.spotify.poll()
            s.assertEqual(set(seen),{("S1","http://i/1")}); s.assertEqual(b.playing_now(),("S2","http://i/2")); s.assertIsNotNone(b.spotify.cover)
    def test_small_news(s):
        """Small news in a moving scene, like another song in the house, is not worth a new hourglass. Two people coming home are two scenes."""
        x=B.Pixoo({"animate":True,"moves":True,"pixoo":"h"}); now=[1e9]; x.slow=True; up=[]; x.ask=lambda **k:k["Command"].endswith("HttpGif") and up.append(round(now[0]-1e9))
        pics=lambda c:[B.Image.new("RGB",(64,64),(i*8,c,i*50%255)) for i in range(30)]
        with mock.patch.object(B.time,"time",lambda:now[0]),mock.patch.object(B.time,"sleep",lambda _:None),mock.patch.object(B,"liveliest",lambda a,n:(a[:n],.3)):
            for n in range(480): x.show(pics(n//50),("house",1,f"song {n//50}")); now[0]+=1
            s.assertEqual(up,[0]*4+[300]*4); x.show(pics(99),("house",2,"song")); s.assertEqual(up[8:],[480]*4)
    def test_song_now(s):
        """A new song shows its cover right away, whatever is up."""
        b=s.b; now=[time.time()]; b.pixoo.slow=True; b.cfg.update(moves=True,routine=False); song=lambda n:(setattr(b.spotify,"track",dict(title=f"S{n}",artist="A",at=0,seen=now[0],playing=True,length=200)),setattr(b.spotify,"cover_url",str(n)))
        with mock.patch.object(B.time,"time",lambda:now[0]):
            for n,kind in enumerate(("clock","trippy")): b.start(kind,300); b.pixoo.scene=b.scene(); b.pixoo.checked_at=now[0]; song(n); b.direct(); s.assertEqual(b.view(),"art")
    def test_motion_words(s):
        """The host page says whether a scene moves."""
        x=B.Pixoo({"animate":True,"moves":True,"pixoo":"h"}); f=("fun",1); s.assertEqual(x.motion(f),""); x.slow=True; s.assertEqual(x.motion(("off",)),""); s.assertIn("On its way",x.motion(f)); x.command=lambda **k:None
        with mock.patch.object(B.time,"sleep"): x.show([B.Image.new("RGB",(64,64),(n*8,n*50%255,0)) for n in range(30)],f)
        s.assertEqual(x.motion(f),"Moving"); s.assertIn("On its way",x.motion(("clock",1))); x.checked_at-=999; s.assertEqual(x.motion(f),"Moving"); x.cfg["moves"]=False; s.assertEqual(x.motion(f),"")
        s.assertIn("motion",s.b.status())
    def test_stumble(s):
        """A command that only works the second time leaves a line in the log."""
        x=B.Pixoo({"animate":True,"moves":True,"pixoo":"h"}); x.slow=True; said=[]; bad=[True]
        def ask(**k):
            if k["Command"].endswith("HttpGif") and k["PicOffset"]==2 and bad: bad.pop(); raise ConnectionResetError()
        x.ask=ask
        with mock.patch.object(B.time,"sleep"),mock.patch.object(B.LOG,"say",lambda *a,**k:said.append(a[1])): x.upload([B.Image.new("RGB",(64,64))]*4)
        s.assertEqual(said,["stumbled at Draw/SendHttpGif 3 of 4, no picture yet: ConnectionResetError"]); s.assertEqual(x.sent_count,4)
    def test_restart_unseen(s):
        """A restart in the middle of a scene, that a second try gets past, counts as one: logged, careful, and all of it again later."""
        import http.server,struct
        got=[]; state={"n":0}
        class H(http.server.BaseHTTPRequestHandler):
            def log_message(s,*a): pass
            def do_POST(s):
                k=json.loads(s.rfile.read(int(s.headers["Content-Length"]))); got.append(k["Command"]); state["n"]+=k["Command"].endswith("HttpGif")
                if state["n"]==2:  # it falls over...
                    state["n"]=3; s.connection.setsockopt(B.socket.SOL_SOCKET,B.socket.SO_LINGER,struct.pack("ii",1,0)); s.connection.close(); return
                if state["n"]==4: threading.Event().wait(.6)  # ...and is back while the wall still tries
                b=b'{"ReturnCode":0,"error_code":0}'; s.send_response(200); s.send_header("Content-Length",str(len(b))); s.end_headers(); s.wfile.write(b)
            def handle(s):
                try: super().handle()
                except (OSError,ValueError): pass
        v=http.server.ThreadingHTTPServer(("127.0.0.1",0),H); threading.Thread(target=v.serve_forever,daemon=True).start(); s.addCleanup(v.server_close); s.addCleanup(v.shutdown)
        p=s.b.pixoo; said=[]; s.b.misses=0
        with mock.patch.object(B.Pixoo,"DOORS",(f":{v.server_port}/no",f":{v.server_port}/divoom_api")),mock.patch.object(p,"AWAY",.5),mock.patch.object(B.time,"sleep",lambda t:None),mock.patch.object(B.LOG,"say",lambda *a,**k:said.append(a[1])):
            p.cfg["pixoo"]="127.0.0.1"; p.door,p.slow,p.since=B.Pixoo.DOORS[1],True,time.time()-300; p.was="art (4 pictures, 20% light)"
            with s.assertRaises(ConnectionResetError) as e: p.upload([B.Image.new("RGB",(64,64),(n,0,0)) for n in range(4)])
            s.assertEqual(s.b.lost_pixoo(e.exception,1),15)
        text="|".join(said); s.assertIn("stumbled at Draw/SendHttpGif 2 of 4",text); s.assertIn("restarted after 5 min",text); s.assertIn("after art",text); s.assertEqual(p.care,1); s.assertIsNone(p.scene); s.assertEqual(got.count("Draw/SendHttpGif"),3)
    def test_pace(s):
        """However often somebody taps Next, there is a rest after each scene, and a longer one after restarts."""
        for care,rest in ((0,12),(3,30)):
            x=B.Pixoo({"animate":True,"moves":True,"pixoo":"h"}); now=[1e9]; x.slow=True; up=[]; x.falls=[(1e9,"x")]*care
            def ask(**k): now[0]+=1.5; k["Command"].endswith("HttpGif") and up.append((now[0],k["PicOffset"]))
            x.ask=ask; pics=[B.Image.new("RGB",(64,64),(n%256,n//256,0)) for n in range(2000)]
            with mock.patch.object(B.time,"time",lambda:now[0]),mock.patch.object(B.time,"sleep",lambda t:now.__setitem__(0,now[0]+t)),mock.patch.object(B,"liveliest",lambda a,n:(a[:n],.3)):
                for n in range(900): x.show(pics[n:n+30],("fun",n//5)); now[0]+=1
            gaps=[b[0]-a[0] for a,b in zip(up,up[1:]) if b[1]==0]; s.assertGreaterEqual(min(gaps),rest); s.assertLess(max(gaps),rest+10); s.assertGreater(len(gaps),15)
        s.assertEqual(B.Pixoo({}).due(),0)
    def test_stencil(s):
        """Words are cut out once, and look the same as when they were written dot by dot."""
        im,d=B.blank(); B.write(d,"Ab1",2,3,(9,8,7),2); at=lambda x,y:im.getpixel((x,y)); s.assertEqual(at(2,3)==(9,8,7),B.GLYPHS["A"][0] in "4567"); dots=sum(bin(int(c)).count("1") for ch in "AB1" for c in B.GLYPHS[ch])
        s.assertEqual(sum(p==(9,8,7) for p in im.getdata()),dots*4); s.assertIs(B.stencil("AB1",2),B.stencil("AB1",2)); B.write(d,"",0,0,(1,1,1)); B.write(d,7,0,0,(1,1,1))
    def test_in_words(s):
        """The host page never shows technical words, and no answer is tried again soon, but not for ever at that pace."""
        slow=urllib.error.URLError("_ssl.c:1012: The handshake operation timed out")
        for name in B.WHO:
            for e in (slow,TimeoutError("timed out"),B.http.client.RemoteDisconnected("x"),KeyError("current"),ValueError("Expecting value: line 1"),TypeError("NoneType")):
                said=B.in_words(name,e); s.assertNotRegex(said,"[<>_]|Error|None|line|timed|current"); s.assertTrue(said.startswith(B.WHO[name]))
        s.assertEqual(B.in_words("weather",RuntimeError("Weather answered 429")),"Weather answered 429")
        class Done(BaseException): pass
        def go(results,retry=300):
            naps,left,log=[],list(results),[]
            def look():
                if not left: raise Done
                x=left.pop(0)
                if isinstance(x,Exception): raise x
                s.b.weather.error=""; return x
            with mock.patch.object(B.time,"sleep",naps.append),mock.patch.object(B.LOG,"say",lambda *a,**k:log.append(a)),s.assertRaises(Done): s.b.keep_asking("weather",s.b.weather,look,retry)
            return naps,log
        naps,log=go([slow]*6+[900,slow]); s.assertEqual(naps,[30,60,120,240,300,300,900,30]); s.assertIn("handshake",log[0][1]); s.assertIn("did not answer",s.b.weather.error)
        s.assertEqual(go([RuntimeError("Weather answered 429"),KeyError("x"),900])[0],[300,300,900]); s.assertEqual(s.b.weather.error,"")
    def test_cricket_names(s):
        """Women's teams end in -W in the feed, which does not fit twice."""
        c=lambda i,n,a:{"id":i,"displayName":n,"abbreviation":a,"color":"050ceb"}; e={"id":"1","status":"pre","date":"2026-12-30T16:00Z","eventType":"T20","summary":"x","competitors":[c(1,"South Africa Women","SA-W"),c(2,"India Women","IND-W")]}
        m=s.b.cricket.read(e); s.assertEqual([x["name"] for x in m["sides"]],["SA","IND"]); said=[]; real=B.turns
        with mock.patch.object(B,"turns",lambda l,i:said.append(l) or real(l,i)): B.scene_cricket(m,"today")
        s.assertIn("WOMEN'S T20",said[0])
    def test_trains(s):
        b=s.b; now=[1798560000.0]; iso=lambda m:time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime(now[0]+m*60)); t=b.trains
        v=lambda name,aim,exp,way="N",line="Local Weekday":{"MonitoredVehicleJourney":{"LineRef":line,"DirectionRef":way,"MonitoredCall":{"StopPointName":name,"AimedDepartureTime":iso(aim),"ExpectedDepartureTime":exp and iso(exp)}}}
        feed=[v("Palo Alto Caltrain Station Northbound",5,9),v("Palo Alto Caltrain Station Southbound",12,None,"S","Express"),v("South San Francisco",3,3),v("Palo Alto Caltrain Station Northbound",-4,-3),v("Palo Alto Caltrain Station Northbound",40,40),v("Palo Alto Caltrain Station Northbound",200,200),{"x":1}]
        reply=[200,b"\xef\xbb\xbf"+json.dumps({"ServiceDelivery":{"StopMonitoringDelivery":{"MonitoredStopVisit":feed}}}).encode()]; urls=[]
        with mock.patch.object(B,"fetch",lambda u,*a,**k:(urls.append(u),(*reply,{}))[1]),mock.patch.object(B.time,"time",lambda:now[0]):
            s.assertFalse(b.train_time()); b.cfg["transit_key"]="k y"; t.poll(); s.assertIn("api_key=k+y&agency=CT",urls[0]); s.assertEqual([(x["north"],x["late"],x["kind"]) for x in t.next()],[(True,4,"LOCAL"),(False,0,"EXPRESS"),(True,0,"LOCAL")]); s.assertIn("SOUTH SAN FRANCISCO",t.stations)
            b.cfg["trains"]="south"; s.assertEqual(len(t.next()),1); b.change({"trains":"x"}); b.change({"trains":"north","mode":"trains"}); s.assertEqual(len(t.next()),2); s.assertEqual(b.view(),"trains"); s.assertIn("trains",b.ready()); s.assertEqual(len(b.draw()),30); k=b.scene(); now[0]+=60; s.assertNotEqual(k,b.scene())
            b.cfg["mode"]="auto"
            with mock.patch.object(b,"alert",lambda:({"name":"Work"},25,None)): b.kind=b.before="clock"; b.until=0; b.direct(); one=b.view(); b.until=0; b.before="clock"; b.direct(); s.assertEqual({one,b.view()},{"leave","trains"}); 
            with mock.patch.object(b,"train_time",lambda:True): b.kind,b.step="morning",3; b.draw()
            now[0]+=1300; s.assertEqual(t.next(),[]); b.kind="trains"; b.draw()
            for bad in ([401,b""],[429,b""],[500,b""],[200,b"<html>"],[200,b"[]"],[200,b"{}"]):
                reply[:]=bad
                with s.assertRaises(RuntimeError): t.poll()
            reply[:]=[200,b'{"ServiceDelivery":{"StopMonitoringDelivery":[{}]}}']; t.poll(); s.assertEqual(t.next(),[])
    def test_backup(s):
        b=s.b; b.cfg.update(client_id="CID",refresh_token="TOK",giphy_key="GIF",transit_key="TRN",wifi_name="NET",wifi_password="WPW",pixoo="10.0.0.25",countdowns=["Goa 3/14/2027"],message="hi"); b.tally("guests","PRIYA")
        n=[B.add_photo(png((9,9,40*k))) for k in range(3)]; b.date_photo(n[0],"2025-08-16"); f=B.make_backup(b.cfg); raw=f.read(); f.close()
        z=B.zipfile.ZipFile(io.BytesIO(raw)); s.assertEqual(sorted(z.namelist()),sorted(["board.json"]+["photos/"+x for x in n])); inside=z.read("board.json").decode()
        for x in ("CID","TOK","GIF","TRN","NET","WPW","4321","10.0.0.25"): s.assertNotIn(x,inside)
        os.remove(B.MEDIA+"/"+n[0]); extra=B.add_photo(png((1,1,1))); b.cfg.update(countdowns=[],message="new",pin="9999"); s.assertIn("1 picture came",b.restore(io.BytesIO(raw))); s.assertEqual((b.cfg["countdowns"],b.cfg["message"],b.cfg["pin"],b.cfg["giphy_key"],b.cfg["taken"]),(["Goa 3/14/2027"],"hi","9999","GIF",{n[0]:"2025-08-16"})); s.assertEqual(len(B.photos()),4); s.assertEqual(json.load(open(B.CONFIG))["message"],"hi")
        def pack(cfg,files={},mark=1):
            o=io.BytesIO(); z=B.zipfile.ZipFile(o,"w"); z.writestr("board.json",json.dumps({"backup":mark,"settings":cfg})); [z.writestr(k,v) for k,v in files.items()]; z.close(); return o
        for bad in (io.BytesIO(b"x"),io.BytesIO(b""),pack({},mark=2),pack([])): s.assertRaises(ValueError,b.restore,bad)
        was=B.copy.deepcopy(b.cfg)
        for cfg in ({"leaving":[1]},{"notes":[{"id":1}]},{"packages":["x"]},{"taken":{n[0]:5}},{"years":{"2026":3,"2027":3}},{"wake":"zz:zz","notes":[{"text":1}]}): 
            s.assertRaises(ValueError,b.restore,pack(cfg)); s.assertEqual(b.cfg,was)
        b.restore(pack({"mode":"nope","pin":"1","every":"x","unknown":1,"message":"ok"})); s.assertEqual((b.cfg["mode"],b.cfg["pin"],b.cfg["every"],b.cfg["message"]),("auto","9999",15,"ok")); s.assertNotIn("unknown",b.cfg)
        big=io.BytesIO(); Image.new("RGB",(500,500)).save(big,"PNG"); s.assertIn("2 could not",b.restore(pack({},{"photos/../../evil.png":b"x","photos/1-aaaaaaaa.png":b"junk","photos/2-aaaaaaaa.png":big.getvalue(),"evil.txt":b"x"}))); s.assertEqual(len(B.photos()),4); s.assertEqual([x for x in os.listdir(B.MEDIA) if x.endswith("tmp")],[])
        v=ThreadingHTTPServer(("127.0.0.1",0),B.handler(b)); threading.Thread(target=v.serve_forever,daemon=True).start(); s.addCleanup(v.server_close); s.addCleanup(v.shutdown); u=f"http://127.0.0.1:{v.server_port}"; H={"X-Pin":"9999"}
        o=lambda p,d=None,h=H:urllib.request.urlopen(urllib.request.Request(u+p,d,h))
        for p in ("/backup","/qr/wifi.png"):
            with s.assertRaises(urllib.error.HTTPError) as e: o(p,None,{})
            s.assertEqual(e.exception.code,403)
        with s.assertRaises(urllib.error.HTTPError) as e: o("/restore",raw,{})
        s.assertEqual(e.exception.code,403); got=o("/backup").read(); time.sleep(.2); s.assertEqual(b.cfg["backed_up"],B.today().isoformat()); s.assertTrue(json.load(o("/restore",got))["ok"]); s.assertEqual(o("/qr/wifi.png").read()[:4],b"\x89PNG")
        with s.assertRaises(urllib.error.HTTPError) as e: o("/restore",b"junk")
        s.assertEqual(e.exception.code,400); s.assertEqual([x for x in os.listdir(s.d.name) if x.startswith("tmp")],[])
    def test_all_scenes(s):
        w=s.b.weather.now()
        for sky in ("clear","cloud","rain","snow","storm","fog","wind"):
            for n in (True,False): s.assertEqual(len(B.fun_window_cat({**w,"sky":sky,"night":n,"temp":41})),30)
        for q in B.FUN:
            for n in (True,False): s.assertEqual(len(q({**w,"night":n})),30)
        for n in (True,False): B.scene_aquarium(3,n)
        for n in range(20): s.assertEqual(len(B.scene_trippy(n)),30)
        for x in B.FACTS+B.QUESTIONS: s.assertLessEqual(len(B.wrap(x,15,99)),6,x); s.assertTrue(all(len(w)<=15 for w in B.plain(x).split()))
        for m in ("Hi","Welcome home","a"*90,"happy birthday to the best dog in the whole wide world!"): B.scene_message(m); B.scene_message(m,"Ana")
    def test_setup(s):
        import contextlib,urllib.parse,re
        out=io.StringIO(); a=iter(["y","","cid",None,"gkey","tkey","Home Net","dl417","40.712, -74.006"])
        def ask(_):
            x=next(a)
            if x is None: x="http://127.0.0.1:8080/callback?code=z&state="+re.search(r"state=([\w-]+)",out.getvalue())[1]
            return x
        with mock.patch("builtins.input",ask),mock.patch.object(B.getpass,"getpass",lambda _:"hidden-pw"),contextlib.redirect_stdout(out): B.setup()
        c=json.load(open(B.CONFIG)); s.assertEqual((c["refresh_token"],c["flight"],c["lat"],c["pixoo"]),("new","DL417",40.71,"10.0.0.25")); s.assertEqual((c["transit_key"],c["wifi_name"],c["wifi_password"]),("tkey","Home Net","hidden-pw")); s.assertNotIn("hidden-pw",out.getvalue())
        a=iter(["n","","","","","N"*32,"",""])
        with mock.patch("builtins.input",ask),mock.patch.object(B.getpass,"getpass",lambda _:"p"*63),contextlib.redirect_stdout(out): B.setup()
        s.assertEqual(json.load(open(B.CONFIG))["wifi_name"],"Home Net"); s.assertIn("too long",out.getvalue())
class P(unittest.TestCase):
    def test_pixoo(s):
        import base64
        from http.server import BaseHTTPRequestHandler
        got=[]; err=[0]
        class H(BaseHTTPRequestHandler):
            def do_POST(q):
                got.append(json.loads(q.rfile.read(int(q.headers["Content-Length"])))); o=json.dumps({"error_code":err[0]}).encode()
                q.send_response(200); q.send_header("Content-Length",str(len(o))); q.end_headers(); q.wfile.write(o)
            def log_message(q,*a): pass
        v=ThreadingHTTPServer(("127.0.0.1",0),H); threading.Thread(target=v.serve_forever,daemon=True).start(); s.addCleanup(v.server_close); s.addCleanup(v.shutdown)
        x=B.Pixoo({"animate":True,"pixoo":f"127.0.0.1:{v.server_port}"}); a=Image.new("RGB",(64,64),(1,2,3)); b=Image.new("RGB",(64,64),(9,9,9))
        s.assertTrue(x.show([a,b,a],"art")); s.assertEqual([g["Command"] for g in got],["Draw/ResetHttpGifId"]+["Draw/SendHttpGif"]*3); s.assertEqual([(g["PicOffset"],g["PicNum"]) for g in got[1:]],[(0,3),(1,3),(2,3)]); s.assertEqual(base64.b64decode(got[1]["PicData"]),a.tobytes())
        s.assertFalse(x.show([a,b,a],"art")); s.assertFalse(x.show([b]*3,"art")); s.assertTrue(x.show([b]*3,"flight"))
        x.sent_at-=31; s.assertFalse(x.show([b]*3,"flight")); s.assertTrue(x.show([a,b,a],"flight")); x.sent_at-=301; s.assertTrue(x.show([a,b,a],"flight"))
        err[0]=1
        with s.assertRaises(RuntimeError): x.show([a,b,a],"sky")
        err[0]=0; s.assertTrue(x.show([a,b,a],"sky"))
    def new_model(s):
        """A stand-in for the Pixoo 64 II: port 80 shut, 9000 open, other replies."""
        from http.server import BaseHTTPRequestHandler
        got=[]; code=[0]
        class H(BaseHTTPRequestHandler):
            protocol_version="HTTP/1.1"
            def do_POST(q):
                raw=q.rfile.read(int(q.headers["Content-Length"])); assert raw.startswith(b'{"Command"') and q.path=="/divoom_api"; got.append(json.loads(raw))
                o=json.dumps({"Command":got[-1]["Command"],"DeviceId":1,"ReturnCode":code[0],"ReturnMessage":""}).encode()
                q.send_response(200); q.send_header("Transfer-Encoding","chunked"); q.end_headers(); q.wfile.write(b"%x\r\n%s\r\n0\r\n\r\n"%(len(o),o))
            def log_message(q,*a): pass
        v=ThreadingHTTPServer(("127.0.0.1",0),H); threading.Thread(target=v.serve_forever,daemon=True).start(); s.addCleanup(v.server_close); s.addCleanup(v.shutdown)
        import socket
        k=socket.socket(); k.bind(("127.0.0.1",0)); shut=k.getsockname()[1]; k.close()
        for q in (mock.patch.object(B.Pixoo,"DOORS",(f":{shut}/post",f":{v.server_port}/divoom_api")),mock.patch("builtins.print")): q.start(); s.addCleanup(q.stop)
        x=B.Pixoo({"animate":True,"moves":False,"pixoo":"127.0.0.1"}); return x,got,code
    def test_new_model(s):
        x,got,code=s.new_model(); c=[Image.new("RGB",(64,64),(n,2,3)) for n in range(30)]; s.assertFalse(x.slow)
        x.light(True,80); s.assertTrue(x.slow); s.assertEqual([g["Command"] for g in got],["Channel/OnOffScreen","Channel/SetBrightness"]); got.clear()
        now=[1e9]; t=mock.patch.object(B.time,"time",lambda:now[0]); t.start(); s.addCleanup(t.stop)
        import base64
        sent=lambda:[(g["PicNum"],g["PicSpeed"],base64.b64decode(g["PicData"])[0]) for g in got if g["Command"]=="Draw/SendHttpGif"]
        s.assertTrue(x.show(c,("fun",1))); s.assertEqual(sent(),[(3,500,15)]*3); s.assertFalse(x.show(c[1:],("trippy",1))); now[0]+=5; s.assertFalse(x.show(c,("trippy",1))); now[0]+=8; s.assertFalse(x.show(c,("trippy",1))); s.assertEqual(x.scene,("trippy",1))  # a rest first, and nothing to send if it is up already
        now[0]+=59; s.assertFalse(x.show(c,("trippy",1))); now[0]+=1; s.assertTrue(x.show(c,("trippy",1))); now[0]+=60; s.assertTrue(x.show(c,("trippy",1))); s.assertEqual([k[2] for k in sent()][::3],[15,25,5])
        got.clear(); same=[c[3]]*30; now[0]+=20; s.assertTrue(x.show(same,("qr",)))
        for _ in range(90): now[0]+=1; s.assertFalse(x.show(same,("qr",)))
        x.show(c,("spin",1)); s.assertEqual(sent()[-1][2],29); got.clear(); now[0]+=20
        x.cfg["loops"]=True; s.assertFalse(x.moving("house"))  # an older setting does not switch it on
        x.cfg["moves"]=True; lively=[Image.new("RGB",(64,64),(n*37%256,90,3)) for n in range(30)]; s.assertTrue(x.show(lively,("house",1))); s.assertEqual([k[:2] for k in sent()],[(4,750)]*4)
        now[0]+=200
        code[0]=1; got.clear()
        with mock.patch.object(B.time,"sleep") as nap,s.assertRaises(RuntimeError): x.show(c,("sky",))
        s.assertEqual((len(got),[k.args[0] for k in nap.call_args_list]),(3,[1,2])); got.clear()
        with mock.patch.object(B.time,"sleep",lambda t:code.__setitem__(0,0)): s.assertTrue(x.show(c,("sky",)))  # refused once, then fine
        s.assertEqual([k["Command"][5:] for k in got],["ResetHttpGifId"]*2+["SendHttpGif"]*4); now[0]+=9; code[0]=1
        now[0]+=20
        with mock.patch.object(B.time,"sleep"),s.assertRaises(RuntimeError): x.show(c[4:],("sky2",))
        code[0]=0; s.assertTrue(x.show(c[4:],("sky2",))); now[0]+=20; x.cfg["pixoo"]="127.0.0.2"
        with mock.patch.object(B,"post_whole",side_effect=urllib.error.URLError(ConnectionRefusedError(111,"refused"))),s.assertRaises(urllib.error.URLError): x.show(c[8:],("x",))
        s.assertTrue(x.slow)
        s.assertIsNone(x.door)
    def test_ip(s): s.assertEqual([B.home_ip(i) for i in("10.0.0.5 ","8.8.8.8","127.0.0.1","x/y")],["10.0.0.5",None,None,None])
class C(unittest.TestCase):
    def test_every_hour(s):
        real=time.localtime()
        for h in range(24):
            with mock.patch.object(B.time,"localtime",lambda *a:time.struct_time((2026,12,28,h,5,0,0,362,0))): s.assertEqual(len(B.scene_clock(h%2)),30)
class HostPage(unittest.TestCase):
    def test_every_button_exists(s):  # the script may only ask for things the page has, and every id is there once
        import re; ids=re.findall(r"\bid=([\w-]+)",B.HOST.split("<script>")[0]); s.assertEqual(len(ids),len(set(ids)))
        asked=set(re.findall(r"\$\('([\w-]+)'\)",B.HOST)); s.assertGreater(len(asked),80); s.assertEqual(asked-set(ids),set())
    def test_tab_icon(s):
        """Every page has a picture for its tab, and it needs no PIN."""
        for page in (B.HOST,B.GUEST,B.CARD): s.assertIn('href="/icon.png"',page)
        s.assertEqual({len(r) for r in B.ICON}|{len(B.ICON)},{16}); s.assertEqual(Image.open(io.BytesIO(B.icon_picture())).size,(192,192)); s.assertLess(len(B.icon_picture()),4000)
    def test_every_tile_has_a_picture_and_a_panel(s):
        import re; from PIL import Image; s.assertEqual(set(B.SCENES)-set(B.ART_NAMES),set()); w,h=Image.open(io.BytesIO(B.ART)).size; s.assertGreaterEqual(w*h,64*64*len(B.ART_NAMES))
        block=B.HOST.split("TOOLS = {")[1].split("\n  };")[0]; tools=re.findall(r"^    (\w+): \['(\w+)', '(\w+)'",block,re.M); s.assertEqual(len(tools),22)
        for name,tab,art in tools: s.assertIn(f"<dialog id=d-{name} ",B.HOST); s.assertIn(f"id=t-{tab}>",B.HOST); s.assertIn(art,B.ART_NAMES)

unittest.main()
