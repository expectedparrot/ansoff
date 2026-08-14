from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path
from typing import Optional

import typer
import httpx
from pydantic import ValidationError

from .collect.fetch import capture, fetch_url, register_file
from .models import Claim, Decision, Evidence, Recommendation, Source, StrategicOption, Survey, SurveyQuestion, SurveyTarget, Watch, now
from .options import kahn_payload, readiness
from .rules import check as run_check, recompute, walk_slots
from .store import Store, StoreError
from .synth import render

app = typer.Typer(help="An evidence-ledger CLI for strategy development.", no_args_is_help=True)
source_app = typer.Typer(help="Manage who or what is testifying."); app.add_typer(source_app, name="source")
evidence_app = typer.Typer(help="Manage descriptive observations; interpretations belong in claims."); app.add_typer(evidence_app, name="evidence")
claim_app = typer.Typer(help="Manage interpretive claims. Status thresholds implement rules R1-R6."); app.add_typer(claim_app, name="claim")
framework_app = typer.Typer(help="Fill typed framework slots with claim references."); app.add_typer(framework_app, name="framework")
collect_app = typer.Typer(help="Capture immutable document snapshots."); app.add_typer(collect_app, name="collect")
watch_app = typer.Typer(help="Manage standing collection requirements."); app.add_typer(watch_app, name="watch")
triage_app = typer.Typer(help="Review documents and accept proposed evidence.", invoke_without_command=True); app.add_typer(triage_app, name="triage")
doc_app = typer.Typer(help="Inspect captured documents."); app.add_typer(doc_app, name="doc")
survey_app = typer.Typer(help="Design and ingest discriminating surveys."); app.add_typer(survey_app, name="survey")
decision_app = typer.Typer(help="Record decisions against the strategy kernel."); app.add_typer(decision_app, name="decision")
option_app = typer.Typer(help="Compare evidence-backed strategic alternatives before recommending one."); app.add_typer(option_app, name="option")


def st() -> Store: return Store(Path.cwd())
def dump(value, json_mode=True):
    typer.echo(json.dumps(value, indent=2, sort_keys=True, default=str) if json_mode else value)
def ids(value: str | None) -> list[str]: return [x.strip() for x in (value or "").split(",") if x.strip()]
def docs(store):
    result = {}
    for p in (store.base / "objects").glob("*/*.json"):
        from .models import DocumentMeta
        result[p.stem] = DocumentMeta.model_validate(store.read_json(p))
    return result
def worksheets(store):
    return {p.stem: store.read_json(p, {}) for p in (store.base / "store" / "worksheets").glob("*.json")}
def refresh(store):
    claims, ev, sources = store.load("claims"), store.load("evidence"), store.load("sources")
    changed = recompute(claims, ev, sources, docs(store), store.project().get("status_rules")); store.save("claims", claims)
    return changed
def mutate(store, cmd, actor, created=None, updated=None, note=None): store.event(cmd, sys.argv[1:], actor=actor, created=created, updated=updated, note=note)


@app.callback()
def root(): pass


@app.command()
def init(name: Optional[str] = typer.Option(None), json_output: bool = typer.Option(False, "--json")):
    store = st(); created = store.init(name); dump({"created": created, "root": str(store.base), "name": store.project()["name"]}, json_output)


NOTES = {
 "grades": "Source reliability A-F (or S simulated) multiplied by evidence credibility 1-6. S has zero status weight.",
 "statuses": "R1 stale; R2 contested; R3 supported by two independent chains; R4 internal testimony cap; R5 indicated; R6 assumed.",
 "independence": "Evidence from one source or documents joined by derived_from forms one chain; only its strongest item counts.",
 "frameworks": "Porter, VRIO, and Rumelt kernel slots cite claim IDs. Rationales display but do not create assertions.",
 "loop": "init → source add → collect/register → evidence add → claim add/link → framework init/set → check → gaps → synth; use gaps to drive the next collection cycle.",
}
@app.command()
def explain(topic: str):
    if topic not in NOTES: raise typer.BadParameter(f"topic must be one of: {', '.join(NOTES)}")
    typer.echo(NOTES[topic])


@source_app.command("add")
def source_add(name: str = typer.Option(...), type: str = typer.Option(...), reliability: str = typer.Option("F"), internal: bool = typer.Option(False), notes: Optional[str] = None, actor: str = "cli", json_output: bool = typer.Option(False, "--json")):
    store=st(); values=store.load("sources"); oid=store.next_id("S"); values[oid]=Source(id=oid,name=name,type=type,reliability=reliability.upper(),internal=internal,notes=notes); store.save("sources",values); mutate(store,"source add",actor,created=[oid]); dump(values[oid].model_dump(mode="json"),json_output)
@source_app.command("list")
def source_list(json_output: bool=typer.Option(False,"--json")): dump([x.model_dump(mode="json") for x in st().load("sources").values()],json_output)
@source_app.command("show")
def source_show(id: str, json_output: bool=typer.Option(False,"--json")): dump(st().load("sources")[id].model_dump(mode="json"),json_output)
@source_app.command("set")
def source_set(id: str, name: Optional[str]=None, reliability: Optional[str]=None, internal: Optional[bool]=None, notes: Optional[str]=None, actor: str="cli", json_output: bool=typer.Option(False,"--json")):
    store=st(); v=store.load("sources"); o=v[id]
    for k,val in {"name":name,"reliability":reliability.upper() if reliability else None,"internal":internal,"notes":notes}.items():
        if val is not None: setattr(o,k,val)
    o.updated=now(); store.save("sources",v); refresh(store); mutate(store,"source set",actor,updated=[id]); dump(o.model_dump(mode="json"),json_output)


@evidence_app.command("add")
def evidence_add(text: str=typer.Option(...), source: str=typer.Option(...), type: str=typer.Option(...), credibility: int=typer.Option(...), doc: Optional[str]=None, locator: Optional[str]=None, observed_at: Optional[str]=None, tags: str="", actor: str="cli", json_output: bool=typer.Option(False,"--json")):
    store=st(); sources=store.load("sources");
    if source not in sources: raise typer.BadParameter(f"unknown source {source}")
    digest=store.resolve_doc(doc) if doc else None; v=store.load("evidence"); oid=store.next_id("E"); v[oid]=Evidence(id=oid,text=text,source=source,type=type,credibility=credibility,doc=digest,locator=locator,observed_at=date.fromisoformat(observed_at) if observed_at else None,tags=ids(tags)); store.save("evidence",v); mutate(store,"evidence add",actor,created=[oid]); dump(v[oid].model_dump(mode="json"),json_output)
@evidence_app.command("list")
def evidence_list(json_output: bool=typer.Option(False,"--json")): dump([x.model_dump(mode="json") for x in st().load("evidence").values()],json_output)
@evidence_app.command("show")
def evidence_show(id: str, json_output: bool=typer.Option(False,"--json")): dump(st().load("evidence")[id].model_dump(mode="json"),json_output)
@evidence_app.command("set")
def evidence_set(id: str, text: Optional[str]=None, credibility: Optional[int]=None, tags: Optional[str]=None, actor: str="cli", json_output: bool=typer.Option(False,"--json")):
    store=st(); v=store.load("evidence"); o=v[id]
    if text is not None:o.text=text
    if credibility is not None:o.credibility=credibility
    if tags is not None:o.tags=ids(tags)
    o.updated=now();store.save("evidence",v);changed=refresh(store);mutate(store,"evidence set",actor,updated=[id]);dump({"evidence":o.model_dump(mode="json"),"status_diff":changed},json_output)
@evidence_app.command("retire")
def evidence_retire(id: str, actor: str="cli", json_output: bool=typer.Option(False,"--json")):
    store=st();v=store.load("evidence");v[id].retired=True;v[id].updated=now();store.save("evidence",v);changed=refresh(store);mutate(store,"evidence retire",actor,updated=[id]);dump({"retired":id,"status_diff":changed},json_output)


@claim_app.command("add")
def claim_add(text: str=typer.Option(...), about: str=typer.Option(...), supports: str="", contradicts: str="", half_life_days: Optional[int]=None, tags: str="", actor: str="cli", json_output: bool=typer.Option(False,"--json")):
    store=st(); ev=store.load("evidence"); links=ids(supports)+ids(contradicts)
    if any(x not in ev for x in links): raise typer.BadParameter("unknown evidence id")
    v=store.load("claims");oid=store.next_id("C");v[oid]=Claim(id=oid,text=text,about=about,supports=ids(supports),contradicts=ids(contradicts),half_life_days=half_life_days,tags=ids(tags));store.save("claims",v);changed=refresh(store);mutate(store,"claim add",actor,created=[oid]);dump({"claim":store.load("claims")[oid].model_dump(mode="json"),"status_diff":changed},json_output)
@claim_app.command("list")
def claim_list(json_output: bool=typer.Option(False,"--json")): dump([x.model_dump(mode="json") for x in st().load("claims").values()],json_output)
@claim_app.command("show")
def claim_show(id: str,json_output: bool=typer.Option(False,"--json")): dump(st().load("claims")[id].model_dump(mode="json"),json_output)
@claim_app.command("link")
def claim_link(id: str, supports: str="", contradicts: str="", actor: str="cli",json_output: bool=typer.Option(False,"--json")):
    store=st();v=store.load("claims");ev=store.load("evidence"); requested=ids(supports)+ids(contradicts)
    if any(x not in ev for x in requested):raise typer.BadParameter("unknown evidence id")
    v[id].supports=sorted(set(v[id].supports+ids(supports)));v[id].contradicts=sorted(set(v[id].contradicts+ids(contradicts)));v[id].updated=now();store.save("claims",v);changed=refresh(store);mutate(store,"claim link",actor,updated=[id]);dump({"claim":store.load("claims")[id].model_dump(mode="json"),"status_diff":changed},json_output)
@claim_app.command("unlink")
def claim_unlink(id: str, supports: str="", contradicts: str="", actor: str="cli",json_output: bool=typer.Option(False,"--json")):
    store=st();v=store.load("claims");v[id].supports=[x for x in v[id].supports if x not in ids(supports)];v[id].contradicts=[x for x in v[id].contradicts if x not in ids(contradicts)];v[id].updated=now();store.save("claims",v);changed=refresh(store);mutate(store,"claim unlink",actor,updated=[id]);dump({"claim":store.load("claims")[id].model_dump(mode="json"),"status_diff":changed},json_output)
@claim_app.command("set")
def claim_set(id: str,text: Optional[str]=None,about: Optional[str]=None,status_override: Optional[str]=None,override_note: Optional[str]=None,half_life_days: Optional[int]=None,actor: str="cli",json_output: bool=typer.Option(False,"--json")):
    store=st();v=store.load("claims");o=v[id]
    for k,val in {"text":text,"about":about,"status_override":status_override,"override_note":override_note,"half_life_days":half_life_days}.items():
        if val is not None:setattr(o,k,val)
    if o.status_override and not o.override_note:raise typer.BadParameter("status override requires --override-note")
    o.updated=now();store.save("claims",v);changed=refresh(store);mutate(store,"claim set",actor,updated=[id]);dump({"claim":store.load("claims")[id].model_dump(mode="json"),"status_diff":changed},json_output)
@claim_app.command("retire")
def claim_retire(id: str,actor: str="cli",json_output: bool=typer.Option(False,"--json")):
    store=st();v=store.load("claims");v[id].retired=True;v[id].updated=now();store.save("claims",v);mutate(store,"claim retire",actor,updated=[id]);dump({"retired":id},json_output)


@framework_app.command("init")
def framework_init(name: str, actor: str="cli", json_output: bool=typer.Option(False,"--json")):
    store=st();path=store.base/"store"/"worksheets"/f"{name}.json"
    if name=="porter": value={x:{"claims":[],"severity":"medium","trajectory":"stable","what_would_change":"","rationale":None} for x in ["rivalry","buyer_power","supplier_power","entry_threat","substitutes"]}
    elif name=="vrio":value={"resources":[]}
    elif name=="kernel":value={"diagnosis":{"text":"","claims":[]},"guiding_policy":{"text":"","claims":[]},"actions":[]}
    else:raise typer.BadParameter("framework must be porter, vrio, or kernel")
    existed=path.exists();
    if not existed:store.write_json(path,value);mutate(store,"framework init",actor,created=[f"framework:{name}"])
    dump({"framework":name,"created":not existed,"worksheet":store.read_json(path)},json_output)
@framework_app.command("set")
def framework_set(name: str, slot: Optional[str]=typer.Argument(None), claims: str="", severity: Optional[str]=None, trajectory: Optional[str]=None, what_would_change: Optional[str]=typer.Option(None,"--what-would-change"), text: Optional[str]=None, rationale: Optional[str]=None, add_resource: Optional[str]=typer.Option(None,"--add-resource"), valuable: bool=False, rare: bool=False, inimitable: bool=False, organized: bool=False, addresses: str="", actor: str="cli", json_output: bool=typer.Option(False,"--json")):
    store=st();path=store.base/"store"/"worksheets"/f"{name}.json";sheet=store.read_json(path)
    if sheet is None:raise typer.BadParameter("initialize framework first")
    claim_ids=ids(claims); known=store.load("claims")
    if any(x not in known for x in claim_ids):raise typer.BadParameter("unknown claim id")
    if name=="porter":
        target=sheet[slot];target["claims"]=claim_ids
        for k,v in {"severity":severity,"trajectory":trajectory,"what_would_change":what_would_change,"rationale":rationale}.items():
            if v is not None:target[k]=v
    elif name=="kernel":
        if slot=="action":sheet["actions"].append({"text":text or "","claims":claim_ids,"addresses":ids(addresses),"rationale":rationale})
        else:sheet[slot]={"text":text or "","claims":claim_ids,"rationale":rationale}
    elif name=="vrio":
        if not add_resource:raise typer.BadParameter("vrio requires --add-resource")
        verdict="disadvantage" if not valuable else "parity" if not rare else "temporary" if not (inimitable and organized) else "sustained"
        sheet["resources"].append({"name":add_resource,"claims":claim_ids,"valuable":valuable,"rare":rare,"inimitable":inimitable,"organized":organized,"verdict":verdict,"rationale":rationale})
    store.write_json(path,sheet);mutate(store,"framework set",actor,updated=[f"framework:{name}"]);dump(sheet,json_output)
@framework_app.command("show")
def framework_show(name: str,json_output: bool=typer.Option(False,"--json")): dump(st().read_json(st().base/"store"/"worksheets"/f"{name}.json"),json_output)


def gap_rows(store, budget=None):
    refresh(store); claims=store.load("claims"); ws=worksheets(store); loads={cid:.5 for cid in claims}; why={cid:[] for cid in claims}
    for name,sheet in ws.items():
        for path,slot in walk_slots(name,sheet):
            weight=3.0 if path=="kernel.diagnosis" else 2.5 if path=="kernel.guiding_policy" else 2.0 if path.startswith("kernel.actions") else 1.5 if path.startswith("vrio") else {"high":2.0,"medium":1.5,"low":1.0}.get(slot.get("severity"),1.0)
            for cid in slot.get("claims",[]):
                loads[cid]=loads.get(cid,0)+weight;why.setdefault(cid,[]).append(path)
    uncertainty={"assumed":1,"contested":.9,"stale":.8,"indicated":.5,"supported":.1}
    ev=store.load("evidence")
    rows=[]
    for cid,c in claims.items():
        if c.retired:continue
        types={ev[x].type for x in c.supports+c.contradicts if x in ev}
        channel="survey/conjoint" if "stated_preference" in types or c.about=="customers" else "exec survey" if c.about=="us" else "more analysis, not more data" if c.status=="contested" else "collection (watch)"
        rows.append({"claim":cid,"status":c.status,"priority":round(loads[cid]*uncertainty[c.status],3),"load_bearing_for":why[cid],"evidence":{"supports":c.supports,"contradicts":c.contradicts},"suggested_channel":channel})
    rows.sort(key=lambda x:(-x["priority"],x["claim"]));return rows[:budget] if budget else rows


@app.command("check")
def check_cmd(strict: bool=False,json_output: bool=typer.Option(False,"--json")):
    store=st();changed=refresh(store); findings=run_check(store.load("claims"),store.load("evidence"),store.load("sources"),docs(store),worksheets(store),store.project().get("status_rules"));option_state=readiness(store.load("options"),store.load("claims"))
    if not option_state["ready"]:findings.append({"rule":"F7","level":"warning","message":"Recommendation readiness is incomplete","context":option_state})
    dump({"findings":findings,"option_readiness":option_state,"status_diff":changed},json_output)
    if any(f["level"]=="error" or (strict and f["level"]=="warning") for f in findings):raise typer.Exit(2)
@app.command()
def gaps(budget: Optional[int]=None,json_output: bool=typer.Option(False,"--json")): dump(gap_rows(st(),budget),json_output)
@app.command()
def synth(out: Path=Path("strategy.md"),actor: str="cli",json_output: bool=typer.Option(False,"--json")):
    store=st();refresh(store);content=render(store.project(),store.load("claims"),store.load("evidence"),store.load("sources"),docs(store),worksheets(store),gap_rows(store,10),store.load("options"),store.load("recommendations"));out.write_text(content,encoding="utf-8");mutate(store,"synth",actor,created=[str(out)]);dump({"out":str(out),"bytes":len(content.encode())},json_output)
@app.command()
def status(json_output: bool=typer.Option(False,"--json")):
    store=st();refresh(store);claims=store.load("claims");events=(store.base/"events.ndjson").read_text().splitlines()[-5:];dump({"project":store.project()["name"],"sources":len(store.load("sources")),"evidence":len(store.load("evidence")),"claims":len(claims),"claim_statuses":{s:sum(c.status==s for c in claims.values()) for s in ["assumed","indicated","contested","supported","stale"]},"triage_depth":sum(x.status=="pending" for x in store.load("triage").values()),"top_gaps":gap_rows(store,5),"last_events":[json.loads(x) for x in events]},json_output)


@collect_app.command("register")
def collect_register(file: Optional[Path]=typer.Argument(None), stdin: bool=False, url: Optional[str]=None,title: Optional[str]=None,source: Optional[str]=None,force: bool=False,actor: str="cli",json_output: bool=typer.Option(False,"--json")):
    store=st()
    if stdin:data=sys.stdin.buffer.read();digest,existed=capture(store,data,method="register",url=url,title=title,media_type="text/plain",source=source,force=force)
    elif file:digest,existed=register_file(store,file,url=url,title=title,source=source,force=force)
    else:raise typer.BadParameter("provide FILE or --stdin")
    mutate(store,"collect register",actor,created=[] if existed else [digest],updated=[digest] if existed else []);dump({"doc":digest,"deduplicated":existed},json_output)
@collect_app.command("fetch")
def collect_fetch(url: str,source: Optional[str]=None,force: bool=False,actor: str="cli",json_output: bool=typer.Option(False,"--json")):
    store=st();digest,existed=fetch_url(store,url,source,force);mutate(store,"collect fetch",actor,created=[] if existed else [digest]);dump({"doc":digest,"deduplicated":existed},json_output)
@collect_app.command("link")
def collect_link(doc: str,derived_from: str=typer.Option(...,"--derived-from"),actor: str="cli",json_output: bool=typer.Option(False,"--json")):
    store=st();a=store.resolve_doc(doc);b=store.resolve_doc(derived_from);meta=store.document(a)
    if b not in meta["derived_from"]:meta["derived_from"].append(b);store.write_json(store.base/"objects"/a[:2]/f"{a}.json",meta)
    changed=refresh(store);mutate(store,"collect link",actor,updated=[a]);dump({"doc":a,"derived_from":meta["derived_from"],"status_diff":changed},json_output)
@collect_app.command("edgar")
def collect_edgar(ticker: str=typer.Option(...),forms: str="10-K,10-Q,8-K",since: str="2024-01-01",limit: int=10,json_output: bool=typer.Option(False,"--json")):
    from .collect.edgar import fetch_filings
    store=st();sid,captured=fetch_filings(store,ticker,set(ids(forms)),date.fromisoformat(since),limit);mutate(store,"collect edgar","cli",created=[sid]+[x["doc"] for x in captured]);dump({"source":sid,"documents":captured},json_output)


@doc_app.command("show")
def doc_show(doc: str,json_output: bool=typer.Option(False,"--json")): store=st();digest=store.resolve_doc(doc);dump(store.document(digest),json_output)
@doc_app.command("search")
def doc_search(query: str,json_output: bool=typer.Option(False,"--json")):
    store=st();terms=query.lower().split();rows=[]
    for digest,meta in docs(store).items():
        if not meta.text_path:continue
        text=(store.base/"objects"/meta.text_path[:2]/f"{meta.text_path}.blob").read_text(errors="replace");score=sum(text.lower().count(t) for t in terms)
        if score:rows.append({"doc":digest,"title":meta.title,"score":score,"snippet":text[:300]})
    dump(sorted(rows,key=lambda x:-x["score"]),json_output)


@triage_app.callback(invoke_without_command=True)
def triage_default(ctx: typer.Context,json_output: bool=typer.Option(False,"--json")):
    if ctx.invoked_subcommand is None:triage_list(json_output)
@triage_app.command("list")
def triage_list(json_output: bool=typer.Option(False,"--json")): dump([x.model_dump(mode="json") for x in sorted(st().load("triage").values(),key=lambda x:x.created) if x.status=="pending"],json_output)
@triage_app.command("propose")
def triage_propose(doc: str,json_file: Path=typer.Option(...,"--json-file"),actor: str="cli",json_output: bool=typer.Option(False,"--json")):
    from .models import ProposedExtraction
    store=st();digest=store.resolve_doc(doc);v=store.load("triage");raw=json.loads(json_file.read_text());v[digest].proposed=[ProposedExtraction.model_validate(x) for x in raw];store.save("triage",v);mutate(store,"triage propose",actor,updated=[digest]);dump(v[digest].model_dump(mode="json"),json_output)
@triage_app.command("accept")
def triage_accept(doc: str,only: Optional[str]=None,source: Optional[str]=None,actor: str="cli",json_output: bool=typer.Option(False,"--json")):
    store=st();digest=store.resolve_doc(doc);tri=store.load("triage");item=tri[digest];selected=set(int(x) for x in ids(only)) if only else set(range(len(item.proposed)));ev=store.load("evidence");claims=store.load("claims");created=[]
    attached=[s.id for s in store.load("sources").values() if digest in s.docs]
    for i,p in enumerate(item.proposed):
        if i not in selected:continue
        sid=p.source or source or (attached[0] if len(attached)==1 else None)
        if not sid:raise typer.BadParameter(f"proposal {i} has no resolvable source")
        eid=store.next_id("E");ev[eid]=Evidence(id=eid,text=p.text,source=sid,doc=digest,locator=p.locator,type=p.type,credibility=p.credibility);created.append(eid)
        for link in p.claim_links:
            target=claims[link["claim"]];getattr(target,link["direction"]).append(eid)
    store.save("evidence",ev);store.save("claims",claims);item.status="extracted";store.save("triage",tri);changed=refresh(store);mutate(store,"triage accept",actor,created=created,updated=[digest]);dump({"created":created,"status_diff":changed},json_output)
@triage_app.command("dismiss")
def triage_dismiss(doc: str,reason: str=typer.Option(...),actor: str="cli",json_output: bool=typer.Option(False,"--json")):
    store=st();digest=store.resolve_doc(doc);v=store.load("triage");v[digest].status="dismissed";v[digest].dismissed_reason=reason;store.save("triage",v);mutate(store,"triage dismiss",actor,updated=[digest],note=reason);dump(v[digest].model_dump(mode="json"),json_output)


@watch_app.command("add")
def watch_add(claim: str=typer.Option(...),query: str=typer.Option(...),sources: str=typer.Option("", "--sources"),actor: str="cli",json_output: bool=typer.Option(False,"--json")):
    store=st()
    if claim not in store.load("claims"):raise typer.BadParameter("unknown claim")
    v=store.load("watches");oid=store.next_id("W");v[oid]=Watch(id=oid,claim=claim,query=query,source_types=ids(sources));store.save("watches",v);mutate(store,"watch add",actor,created=[oid]);dump(v[oid].model_dump(mode="json"),json_output)
@watch_app.command("list")
def watch_list(json_output: bool=typer.Option(False,"--json")):dump([x.model_dump(mode="json") for x in st().load("watches").values()],json_output)
@watch_app.command("set")
def watch_set(id: str,active: Optional[bool]=None,query: Optional[str]=None,actor: str="cli",json_output: bool=typer.Option(False,"--json")):
    store=st();v=store.load("watches");o=v[id]
    if active is not None:o.active=active
    if query is not None:o.query=query
    o.updated=now();store.save("watches",v);mutate(store,"watch set",actor,updated=[id]);dump(o.model_dump(mode="json"),json_output)
@watch_app.command("run")
def watch_run(id: Optional[str]=None,json_output: bool=typer.Option(False,"--json")):
    watches=st().load("watches");selected=[w for w in watches.values() if (not id or w.id==id) and w.active];dump({"executed":[],"agent_required":[w.model_dump(mode="json") for w in selected],"note":"Only filing watches have a fetcher; execute other queries externally and register results."},json_output)


@survey_app.command("design")
def survey_design(claims: str=typer.Option(...),audience: str=typer.Option(...),name: Optional[str]=None,actor: str="cli",json_output: bool=typer.Option(False,"--json")):
    store=st();ledger=store.load("claims");claim_ids=ids(claims)
    if any(x not in ledger for x in claim_ids):raise typer.BadParameter("unknown claim")
    oid=store.next_id("SV");survey=Survey(id=oid,name=name or f"Survey {oid}",audience=audience,targets=[SurveyTarget(claim=x) for x in claim_ids]);store.save_survey(survey);mutate(store,"survey design",actor,created=[oid]);dump({"survey":survey.model_dump(mode="json"),"brief":[{"claim":x,"status":ledger[x].status,"supports":ledger[x].supports,"contradicts":ledger[x].contradicts,"requirement":"Include an answer that would disconfirm this claim."} for x in claim_ids]},json_output)
@survey_app.command("edit")
def survey_edit(id: str,json_file: Path=typer.Option(...,"--json-file"),actor: str="cli",json_output: bool=typer.Option(False,"--json")):
    store=st();survey=store.surveys()[id];raw=json.loads(json_file.read_text());questions=raw.get("questions",[]) if isinstance(raw,dict) else raw;parsed=[SurveyQuestion.model_validate(x) for x in questions]
    for target in survey.targets:
        maps=[test.get("direction_map",{}) for q in parsed for test in q.tests if test.get("claim")==target.claim]
        if not any("contradicts" in m.values() for m in maps):dump({"error":"non-discriminating instrument","claim":target.claim},json_output);raise typer.Exit(2)
    survey.questions=parsed;survey.updated=now();store.save_survey(survey);mutate(store,"survey edit",actor,updated=[id]);dump(survey.model_dump(mode="json"),json_output)
@survey_app.command("show")
def survey_show(id: str,json_output: bool=typer.Option(False,"--json")):dump(st().surveys()[id].model_dump(mode="json"),json_output)
@survey_app.command("list")
def survey_list(json_output: bool=typer.Option(False,"--json")):dump([x.model_dump(mode="json") for x in st().surveys().values()],json_output)
@survey_app.command("pretest")
def survey_pretest(id: str,simulated: bool=typer.Option(False,"--simulated"),actor: str="cli",json_output: bool=typer.Option(False,"--json")):
    store=st();survey=store.surveys()[id];path=store.base/"store"/"surveys"/f"{id}.pretest.edsl.json";store.write_json(path,{"survey":survey.model_dump(mode="json"),"grade":"S","execution":"external-v1"});survey.status="pretested";store.save_survey(survey);mutate(store,"survey pretest",actor,created=[str(path)],updated=[id]);dump({"artifact":str(path),"message":"Execution is external and lands in v1; ingest simulated results with grade S."},json_output)
@survey_app.command("field")
def survey_field(id: str,reliability: Optional[str]=None,actor: str="cli",json_output: bool=typer.Option(False,"--json")):
    store=st();survey=store.surveys()[id];sources=store.load("sources");sid=store.next_id("S");default="B" if survey.audience=="customers" else "C";sources[sid]=Source(id=sid,name=f"{survey.name} wave",type="survey",reliability=reliability or default);store.save("sources",sources);survey.source=sid;survey.status="fielded";survey.fielded_at=now();store.save_survey(survey);md=store.base/"store"/"surveys"/f"{id}.md";md.write_text("# "+survey.name+"\n\n"+"\n\n".join(f"{q.qid}. {q.text}\n"+"\n".join(f"- {o}" for o in q.options) for q in survey.questions));mutate(store,"survey field",actor,created=[sid,str(md)],updated=[id]);dump({"survey":survey.model_dump(mode="json"),"markdown":str(md)},json_output)
@survey_app.command("ingest")
def survey_ingest(id: str,responses: Path,actor: str="cli",json_output: bool=typer.Option(False,"--json")):
    from collections import Counter
    store=st();survey=store.surveys()[id]
    if not survey.source:raise typer.BadParameter("field the survey before ingest")
    raw=json.loads(responses.read_text());rows=raw.get("responses",raw);ev=store.load("evidence");claims=store.load("claims");created=[]
    for q in survey.questions:
        answers=[row.get(q.qid) for row in rows if row.get(q.qid) is not None]
        if q.qtype=="open":continue
        for answer,count in Counter(map(str,answers)).items():
            eid=store.next_id("E");ev[eid]=Evidence(id=eid,text=f"{count}/{len(answers)} respondents chose '{answer}'",source=survey.source,type="stated_preference",credibility=3);created.append(eid)
            for test in q.tests:
                direction=test.get("direction_map",{}).get(answer,"neutral")
                if direction in {"supports","contradicts"}:getattr(claims[test["claim"]],direction).append(eid)
    store.save("evidence",ev);store.save("claims",claims);changed=refresh(store);survey.status="ingested";store.save_survey(survey);mutate(store,"survey ingest",actor,created=created,updated=[id]);dump({"created_evidence":created,"status_diff":changed},json_output)


@decision_app.command("log")
def decision_log(text: str=typer.Option(...),claims: str="",decided_at: Optional[str]=None,notes: Optional[str]=None,actor: str="cli",json_output: bool=typer.Option(False,"--json")):
    store=st();v=store.load("decisions");oid=store.next_id("DEC");v[oid]=Decision(id=oid,text=text,claims=ids(claims),decided_at=date.fromisoformat(decided_at) if decided_at else date.today(),notes=notes);store.save("decisions",v);mutate(store,"decision log",actor,created=[oid]);dump(v[oid].model_dump(mode="json"),json_output)
@decision_app.command("list")
def decision_list(json_output: bool=typer.Option(False,"--json")):dump([x.model_dump(mode="json") for x in st().load("decisions").values()],json_output)
@decision_app.command("set")
def decision_set(id: str,kernel_consistent: Optional[bool]=typer.Option(None,"--kernel-consistent/--kernel-inconsistent"),notes: Optional[str]=None,actor: str="cli",json_output: bool=typer.Option(False,"--json")):
    store=st();v=store.load("decisions");o=v[id]
    if kernel_consistent is not None:o.kernel_consistent=kernel_consistent
    if notes is not None:o.notes=notes
    o.updated=now();store.save("decisions",v);mutate(store,"decision set",actor,updated=[id]);dump(o.model_dump(mode="json"),json_output)
@app.command()
def drift(json_output: bool=typer.Option(False,"--json")):
    values=sorted(st().load("decisions").values(),key=lambda x:(x.decided_at,x.created));judged=[x for x in values if x.kernel_consistent is not None];pct=round(100*sum(x.kernel_consistent for x in judged)/len(judged),1) if judged else None;streak=0;alert=False
    for d in values:
        streak=streak+1 if d.kernel_consistent is False else 0
        alert=alert or streak>=3
    dump({"consistent_pct":pct,"unlinked":[x.id for x in values if not x.claims],"mintzberg_alert":alert,"message":"Emergent strategy diverges from deliberate strategy; update the kernel or behavior." if alert else None},json_output)


@option_app.command("add")
def option_add(name: str=typer.Option(...), description: str=typer.Option(...), quadrant: str=typer.Option(...), supporting_claims: str=typer.Option("", "--supports"), challenging_claims: str=typer.Option("", "--challenges"), assumption_claims: str=typer.Option("", "--assumptions"), prediction: list[str]=typer.Option([], "--prediction"), actor: str="cli", json_output: bool=typer.Option(False,"--json")):
    store=st();claims=store.load("claims");refs=ids(supporting_claims)+ids(challenging_claims)+ids(assumption_claims)
    if any(x not in claims for x in refs):raise typer.BadParameter("unknown claim id")
    values=store.load("options");oid=store.next_id("O");values[oid]=StrategicOption(id=oid,name=name,description=description,quadrant=quadrant,supporting_claims=ids(supporting_claims),challenging_claims=ids(challenging_claims),assumption_claims=ids(assumption_claims),predictions=prediction);store.save("options",values);mutate(store,"option add",actor,created=[oid]);dump(values[oid].model_dump(mode="json"),json_output)


@option_app.command("list")
def option_list(json_output: bool=typer.Option(False,"--json")):dump([x.model_dump(mode="json") for x in st().load("options").values()],json_output)


@option_app.command("show")
def option_show(id: str,json_output: bool=typer.Option(False,"--json")):dump(st().load("options")[id].model_dump(mode="json"),json_output)


@option_app.command("link")
def option_link(id: str, supports: str="", challenges: str="", assumptions: str="", prediction: list[str]=typer.Option([], "--prediction"), actor: str="cli", json_output: bool=typer.Option(False,"--json")):
    store=st();values=store.load("options");claims=store.load("claims");requested=ids(supports)+ids(challenges)+ids(assumptions)
    if any(x not in claims for x in requested):raise typer.BadParameter("unknown claim id")
    option=values[id];option.supporting_claims=sorted(set(option.supporting_claims+ids(supports)));option.challenging_claims=sorted(set(option.challenging_claims+ids(challenges)));option.assumption_claims=sorted(set(option.assumption_claims+ids(assumptions)));option.predictions=list(dict.fromkeys(option.predictions+prediction));option.updated=now();store.save("options",values);mutate(store,"option link",actor,updated=[id]);dump(option.model_dump(mode="json"),json_output)


@option_app.command("readiness")
def option_readiness(json_output: bool=typer.Option(False,"--json")):dump(readiness(st().load("options"),st().load("claims")),json_output)


@option_app.command("recommend")
def option_recommend(id: str, rationale: str=typer.Option(...), force: bool=False, override_note: Optional[str]=typer.Option(None,"--override-note"), actor: str="cli", json_output: bool=typer.Option(False,"--json")):
    store=st();options=store.load("options")
    if id not in options or options[id].status != "active":raise typer.BadParameter("unknown or retired option")
    state=readiness(options,store.load("claims"))
    if not state["ready"] and not force:dump({"error":"recommendation_not_ready","readiness":state},json_output);raise typer.Exit(2)
    if force and not override_note:raise typer.BadParameter("--force requires --override-note")
    values=store.load("recommendations");oid=store.next_id("REC");values[oid]=Recommendation(id=oid,option=id,rationale=rationale,override_note=override_note,readiness=state);store.save("recommendations",values);mutate(store,"option recommend",actor,created=[oid]);dump(values[oid].model_dump(mode="json"),json_output)


@option_app.command("export-kahn")
def option_export_kahn(out: Path=typer.Option(...), actor: str="cli", json_output: bool=typer.Option(False,"--json")):
    store=st();payload=kahn_payload(store.load("options"));store.write_json(out,payload);mutate(store,"option export-kahn",actor,created=[str(out)]);dump({"out":str(out),"options":len(payload["options"]),"schema":payload["schema"]},json_output)


def main():
    try: app()
    except (StoreError,ValidationError,KeyError,ValueError,httpx.HTTPError) as exc:
        typer.echo(f"Error: {exc}",err=True)
        raise SystemExit(1)


if __name__ == "__main__": main()
