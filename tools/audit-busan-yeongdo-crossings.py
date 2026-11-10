"""Review centreline crossings; heights are draft values, not clearance surveys."""
import json
from pathlib import Path
root=Path(__file__).resolve().parents[1]
def read(p):return json.loads((root/p).read_text(encoding="utf-8"))
geo={int(f["id"]):f for f in read("docs/concepts/busan-major-road-geography.json")["features"]}
guides={int(f["id"]):f for f in read("unity/InputProbe/Assets/BusanEnvironment/Editor/Data/BusanBridgeDraft.json")["guides"]}
ramp={800579304,705053184,705053185}
def cross(a,b):return a[0]*b[1]-a[1]*b[0]
def hit(a,b,c,d):
    r=(b["x"]-a["x"],b["z"]-a["z"]);s=(d["x"]-c["x"],d["z"]-c["z"])
    den=cross(r,s)
    if abs(den)<1e-9:return None
    q=(c["x"]-a["x"],c["z"]-a["z"]);t=cross(q,s)/den;u=cross(q,r)/den
    if not (0<=t<=1 and 0<=u<=1):return None
    return t,u
rows=[];seen=set()
for ai in sorted(ramp):
    ap=guides[ai]["points"]
    for bi,bg in guides.items():
        if ai==bi or tuple(sorted((ai,bi))) in seen:continue
        for i,(a,b) in enumerate(zip(ap,ap[1:])):
            for j,(c,d) in enumerate(zip(bg["points"],bg["points"][1:])):
                h=hit(a,b,c,d)
                if h is None:continue
                if set(geo[ai]["nodeIds"][i:i+2]) & set(geo[bi]["nodeIds"][j:j+2]):continue
                t,u=h;ya=a["y"]+t*(b["y"]-a["y"]);yb=c["y"]+u*(d["y"]-c["y"])
                rows.append({"rampWay":ai,"otherWay":bi,"rampSegment":i,"otherSegment":j,"x":a["x"]+t*(b["x"]-a["x"]),"z":a["z"]+t*(b["z"]-a["z"]),"rampDraftY":ya,"otherDraftY":yb,"centrelineSeparationM":abs(ya-yb),"rampSourceLayer":geo[ai]["tags"].get("layer"),"otherSourceLayer":geo[bi]["tags"].get("layer"),"upperDraftWay":ai if ya>yb else bi})
        seen.add(tuple(sorted((ai,bi))))
report={"status":"draft_crossing_review_not_clearance_validation","crossings":rows,"limitations":["Only bridge centreline crossings involving three loop-ramp ways; ground roads, self-crossings and deck width excluded","Deck thickness, piers, barriers and vehicle envelope excluded","Source layer tags are relative ordering hints, not metre elevations","All elevations remain provisional; separation is not usable headroom"]}
(root/"docs/busan-yeongdo-crossings.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
print(json.dumps(report))
