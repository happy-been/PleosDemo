"""Check source-node joins against the current Unity reference geometry."""
import json, math
from pathlib import Path
root=Path(__file__).resolve().parents[1]
def read(p): return json.loads((root/p).read_text(encoding="utf-8"))
geo={f["id"]:f for f in read("docs/concepts/busan-major-road-geography.json")["features"]}
ground={int(f["id"]):f for f in read("unity/InputProbe/Assets/BusanEnvironment/Editor/Data/BusanTerrain.json")["guides"]}
bridge={int(f["id"]):f for f in read("unity/InputProbe/Assets/BusanEnvironment/Editor/Data/BusanBridgeDraft.json")["guides"]}
guides={**ground,**bridge}
chain=[374786802,1123296785,800579304,705053184,705053185,726084113]
pairs=list(zip(chain,chain[1:]))+[(374785779,726084113)]
joins=[]
for a,b in pairs:
    source_same=geo[a]["nodeIds"][-1]==geo[b]["nodeIds"][0]
    pa,pb=guides[a]["points"][-1],guides[b]["points"][0]
    delta={k:pb[k]-pa[k] for k in ["x","y","z"]}
    joins.append({"fromWay":a,"toWay":b,"sameSourceNode":source_same,"fromNode":geo[a]["nodeIds"][-1],"toNode":geo[b]["nodeIds"][0],"deltaMetres":delta,"gapMetres":math.sqrt(sum(v*v for v in delta.values()))})
segments=[]
for i in chain:
    pts=guides[i]["points"]
    for a,b in zip(pts,pts[1:]):
        run=math.hypot(b["x"]-a["x"],b["z"]-a["z"])
        if run>0:segments.append({"wayId":i,"gradePercent":100*abs(b["y"]-a["y"])/run,"horizontalLengthM":run,"start":a,"end":b})
report={"status":"reference_geometry_audit_not_vehicle_validation","joins":joins,"allSourceJoinsMatch":all(j["sameSourceNode"] for j in joins),"allReferenceGapsUnderOneCentimetre":all(j["gapMetres"]<.01 for j in joins),"steepestDraftSegments":sorted(segments,key=lambda x:x["gradePercent"],reverse=True)[:5],"limitations":["Height assumptions and coarse terrain remain unverified","Centreline continuity does not establish road-surface seams, lane transitions or legal access","No vehicle, collider or clearance validation"]}
out=root/"docs/busan-yeongdo-draft-audit.json"
out.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
print(json.dumps(report))
