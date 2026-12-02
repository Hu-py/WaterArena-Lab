"""Native multi-action SWMM regression and independent fresh-process replay."""
from __future__ import annotations
import argparse
import hashlib
import math
from pathlib import Path
import subprocess
import sys
from .common import dump, read, require, sha, digest
from .modular_drainage import generate, GENERATOR_ID, VERSION
from .swmm_tools import inspect_inp, report_diagnostics

CASES = {
    "parallel": (2, 2, 1, 2, "parallel", "orifices", "single"),
    "cross_connected": (3, 2, 2, 2, "cross_connected", "orifices", "staggered"),
    "split_rejoin": (4, 3, 1, 3, "split_rejoin", "orifices", "double"),
    "mixed_equipment": (2, 2, 1, 2, "cross_connected", "mixed_pump_weir", "double"),
}

def parameters(name):
    d,b,s,o,mode,equipment,event = CASES[name]
    return {"generator_id":GENERATOR_ID,"generator_version":VERSION,"seed":8120+d+b+s+o,
            "district_count":d,"branches_per_district":b,"storage_per_district":s,
            "outfall_count":o,"topology_mode":mode,"equipment":equipment},event

def validate_action(action, schema):
    require(set(action)==set(schema),"Action vector must contain exactly the declared actuator IDs")
    for key,value in action.items():
        require(type(value) in (int,float) and math.isfinite(value) and 0<=value<=1, "Invalid actuator setting")
        require(schema[key]["kind"]!="binary" or value in (0,1),"Pump requires binary control")

def choose(policy, observations, schema, step):
    if policy=="fixed_open":
        return {k: (1.0 if a["kind"]=="continuous" else 0.0) for k,a in schema.items()}
    if policy=="threshold":
        return {k: (float(observations[a["observe"]]>=0.3) if a["kind"]=="binary"
                    else 1.0 if observations[a["observe"]]>=0.4 else 0.35) for k,a in schema.items()}
    require(policy=="independent_probe","Unknown policy")
    # Distinct continuous controls expose accidental broadcasting/cross-wiring.
    return {k: (float(observations[a["observe"]]>=0.15) if a["kind"]=="binary"
                else 0.25 + 0.25*((i+step//20)%4)) for i,(k,a) in enumerate(schema.items())}

def execute(source, folder, policy=None, replay=None):
    require((policy is None)!=(replay is None),"Choose policy or replay")
    manifest,graph=read(source/"manifest.json"),read(source/"graph.json")
    require(digest(graph)==manifest["graph_sha256"],"Graph digest mismatch")
    require(digest(read(source/"event.json"))==manifest["event_sha256"],"Event digest mismatch")
    require(sha(source/"world.inp")==manifest["inp_sha256"],"INP digest mismatch")
    folder.mkdir(parents=True,exist_ok=False)
    inp,rpt,out=folder/"episode.inp",folder/"episode.rpt",folder/"episode.out"
    inp.write_bytes((source/"world.inp").read_bytes())
    inventory=inspect_inp(inp)
    require(set(inventory["nodes"])=={n["id"] for n in graph["nodes"]},"Native input node inventory mismatch")
    require({tuple(x) for x in inventory["links"]}=={(e["id"],e["from"],e["to"]) for e in graph["links"]},
            "Native input link inventory mismatch")
    schema=graph["action_schema"]
    fields=graph["observation_schema"]
    from pyswmm import Links,Nodes,Simulation
    trace=[]
    ended=False
    with Simulation(str(inp),str(rpt),str(out)) as sim:
        nodes,links=Nodes(sim),Links(sim)
        require({n.nodeid for n in nodes}=={n["id"] for n in graph["nodes"]},"Native node inventory mismatch")
        require({l.linkid for l in links}=={e["id"] for e in graph["links"]},"Native link inventory mismatch")
        sim.step_advance(30)
        sim.start()
        iterator=iter(sim)
        start=sim.start_time
        previous=sim.current_time
        def observe():
            values={k:float(nodes[k].depth) for k in fields}
            require(all(math.isfinite(v) and v>=0 for v in values.values()),"Invalid depth")
            return values
        for i in range(240):
            before=observe()
            if replay is not None:
                require(i<len(replay),"Missing replay action")
                action=replay[i]
            else:
                action=choose(policy,before,schema,i)
            validate_action(action,schema)
            for k,v in action.items():
                links[k].target_setting=v
            terminal=False
            try:
                next(iterator)
            except StopIteration:
                terminal=True
                ended=True
            now=sim.current_time
            if now==previous and terminal:
                # SWMM may not expose its last boundary as a readable state.
                # Preserve the actual observation count rather than invent a row.
                break
            require((now-previous).total_seconds()==30,"Unexpected native time advance")
            after=observe()
            actual={k:float(links[k].current_setting) for k in schema}
            flows={e["id"]:float(links[e["id"]].flow) for e in graph["links"]}
            require(all(math.isfinite(v) for v in list(actual.values())+list(flows.values())),"Nonfinite native state")
            require(all(abs(actual[k]-action[k])<=1e-9 for k in schema if schema[k]["kind"]=="continuous"),
                    "Orifice action application mismatch")
            # Native pumps can be overridden by physical dry-well protections.
            # Keep target/readback separately; require real pump response below.
            trace.append({"elapsed_seconds":(now-start).total_seconds(),"before":before,"after":after,
                          "requested":action,"actual":actual,"link_flows_m3s":flows})
            previous=now
            if terminal:
                break
        reached=sim.current_time>=sim.end_time
    require(len(trace) in (239,240) and trace[-1]["elapsed_seconds"]==len(trace)*30,
            "Incomplete native observation trajectory")
    require(ended or reached,"Native horizon did not terminate")
    if replay is not None:
        require(len(trace)==len(replay) or len(trace)+1==len(replay),"Replay length mismatch")
    diagnostics=report_diagnostics(rpt.read_text(errors="replace"))
    require(not diagnostics["error_lines"],"Native SWMM errors")
    for k in ("runoff_continuity_error_pct","routing_continuity_error_pct"):
        require(diagnostics[k] is not None and abs(diagnostics[k])<=5,"Engineering continuity gate: "+k)
    require(any(v>0 for row in trace for v in row["after"].values()),"No native hydraulic response")
    result={"input_sha256":sha(inp),"native_termination":True,
            "observed_steps":len(trace),"last_observed_seconds":trace[-1]["elapsed_seconds"],
            "trace":trace,"diagnostics":diagnostics,"scientific_acceptance":False}
    dump(folder/"trace.json",result)
    if policy in ("threshold","independent_probe"):
        for k,a in schema.items():
            if a["kind"]=="binary":
                require({r["requested"][k] for r in trace}=={0.0,1.0},"Pump command was not exercised")
                require(any(r["actual"][k]>0.5 and r["link_flows_m3s"][k]>0 for r in trace),
                        "Pump did not exhibit positive native flow under on command")
    return result

def evaluate(original,replayed,graph):
    require(original["input_sha256"]==replayed["input_sha256"],"Replay INP mismatch")
    a,b=original["trace"],replayed["trace"]
    require(len(a)==len(b),"Replay length mismatch")
    for x,y in zip(a,b):
        require(x["elapsed_seconds"]==y["elapsed_seconds"],"Replay time mismatch")
        for k in ("before","after","requested","actual","link_flows_m3s"):
            require(set(x[k])==set(y[k]) and all(abs(v-y[k][id_])<=1e-7 for id_,v in x[k].items()),"Replay "+k+" mismatch")
    for k in ("runoff_continuity_error_pct","routing_continuity_error_pct"):
        require(abs(original["diagnostics"][k]-replayed["diagnostics"][k])<=1e-7,"Replay continuity mismatch")
    outlet_links=[e["id"] for e in graph["links"] if e["to"].startswith("OF")]
    return {"status":"passed","observed_steps":len(a),"last_observed_seconds":a[-1]["elapsed_seconds"],
            "peak_depth_by_node_m":{k:max(r["after"][k] for r in a) for k in graph["observation_schema"]},
            "outfall_sampled_integral_m3":{k:sum(max(0,r["link_flows_m3s"][k])*30 for r in a) for k in outlet_links},
            "actuators":{k:{"requested_values":sorted({r["requested"][k] for r in a}),
                            "max_readback_error":max(abs(r["requested"][k]-r["actual"][k]) for r in a)}
                         for k in graph["action_schema"]},
            "runoff_continuity_error_pct":original["diagnostics"]["runoff_continuity_error_pct"],
            "routing_continuity_error_pct":original["diagnostics"]["routing_continuity_error_pct"],
            "scope":"sampled metrics; not a calibrated scientific score"}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--case",choices=CASES)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--replay-source",type=Path)
    p.add_argument("--replay-trace",type=Path)
    args=p.parse_args()
    if args.replay_source:
        rows=read(args.replay_trace)["trace"]
        # If the final boundary was not yielded, use the already known last
        # command solely to terminate the iterator; never record a fictitious row.
        actions=[r["requested"] for r in rows]
        if len(actions)==239:
            actions.append(actions[-1])
        execute(args.replay_source,args.out,replay=actions)
        return
    require(args.case is not None,"Case required")
    params,event=parameters(args.case)
    world=generate(params,event)
    args.out.mkdir(parents=True,exist_ok=False)
    for k in ("manifest","graph","event"):
        dump(args.out/(k+".json"),world[k])
    (args.out/"world.inp").write_text(world["inp_text"],encoding="utf-8")
    policies=("fixed_open","threshold","independent_probe")
    results=[]
    for policy in policies:
        folder=args.out/policy
        try:
            original=execute(args.out,folder,policy=policy)
            replay_dir=args.out/(policy+"-replay")
            subprocess.run([sys.executable,"-m","waterlab.modular_drainage_native","--out",str(replay_dir),
                            "--replay-source",str(args.out),"--replay-trace",str(folder/"trace.json")],
                           check=True,timeout=180)
            score=evaluate(original,read(replay_dir/"trace.json"),world["graph"])
            dump(folder/"evaluation.json",score)
            results.append({"policy":policy,**score})
        except Exception as exc:
            results.append({"policy":policy,"status":"failed","reason":str(exc)})
    success=all(x["status"]=="passed" for x in results)
    dump(args.out/"summary.json",{"case":args.case,"manifest":world["manifest"],"results":results,
        "status":"passed" if success else "failed","scientific_acceptance":False})
    require(success,"At least one native or replay gate failed")

if __name__=="__main__":
    main()
