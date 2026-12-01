"""Shared native experiment result, volume accounting and reservoir wrapper.

No autonomous model selection, private Registry or Task/Scenario dependencies.
"""
from __future__ import annotations
from .common import DAY, require, dump, digest, finite
from . import reservoir_native as morl

def result(engine,level,components,processes,states,trace,diagnostics,topology,forcing,ledger=None,ports=None):
    return {"engine":engine,"engine_level":level,"components":components,"processes":processes,
            "states":states,"capabilities":["run_forward_model","read_state"],"data_roles":["forcing"],
            "trace":trace,"diagnostics":diagnostics,"topology":topology,"forcing":forcing,
            "ledger":ledger,"output_port":ports,"scientific_acceptance":False}

def series(values):
    require(len(values)==30 and all(finite(v) and v>=0 for v in values),"30 finite nonnegative daily volume intervals required")
    return list(values)

def pulse(q):
    return [q*DAY*(1.4 if 10<=d<20 else 1.0) for d in range(30)]

def balance(rows):
    errors=[]
    for row in rows:
        require(all(finite(row[k]) for k in ("before_m3","input_m3","output_m3","loss_m3","after_m3")),"Nonfinite ledger")
        require(min(row[k] for k in ("before_m3","input_m3","output_m3","loss_m3","after_m3"))>=0,"Negative volume")
        errors.append(row["after_m3"]-row["before_m3"]-row["input_m3"]+row["output_m3"]+row["loss_m3"])
    error=max(map(abs,errors))
    require(error<=1e-4,"Conservation failed")
    return {"max_balance_error_m3":error,"steps":len(rows)}

def port(values):
    return {"quantity":"water_volume","unit":"m3","semantics":"integrated_over_half_open_interval","interval_seconds":DAY,
            "start_utc":"2020-01-01T00:00:00Z","values":series(values)}

def coupled_input(incoming):
    require(incoming is not None and {k:incoming.get(k) for k in ("quantity","unit","semantics","interval_seconds","start_utc")}==
            {k:port([0.0]*30)[k] for k in ("quantity","unit","semantics","interval_seconds","start_utc")},"Incompatible exchange semantics")
    return series(incoming["values"])

def reservoir(p,folder,upstream,incoming=None):
    require(upstream,"Pinned MORL4Water checkout required")
    n=p["reservoir_count"];layout=p["layout"]
    require(incoming is None or n==1,"Coupling port supports one reservoir only")
    cfg=morl.configuration("single")
    cfg["layout"]=layout
    cfg["nodes"]={f"R{i+1}":{"area_m2":p["area_m2"]*(1+i*0.08),"capacity_m3":p["area_m2"]*(1+i*0.08)*8,
                                      "initial_m3":p["area_m2"]*(1+i*0.08)*2,"max_release_m3s":20.0} for i in range(n)}
    cfg["edges"]=[["R1","REACH1"],["REACH1","R2"]] if layout=="cascade" else []
    cfg["reach_delay_steps"]=1 if layout=="cascade" else 0
    external=coupled_input(incoming) if incoming is not None else series(pulse(p["inflow_m3s"]))
    cfg["forcing"]={name:[v/DAY/(1+i) for v in external] for i,name in enumerate(cfg["nodes"])}
    # Physical feasibility is enforced before calling native release evolution.
    # The nominal fixed fraction is bounded by water available above the
    # explicitly declared engineering reserve; do not change forcing/geometry
    # after failure or clip native storage after simulation.
    import numpy as np
    from datetime import datetime
    from dateutil.relativedelta import relativedelta
    cls=morl.native_class(upstream)
    def run_native():
        reservoirs={}
        for name,x in cfg["nodes"].items():
            cap=x["capacity_m3"];area=x["area_m2"];maxq=x["max_release_m3s"]
            r=cls(name=name,max_capacity=cap,max_action=[maxq],objective_function=lambda _:0.0,
                  integration_timestep_size=relativedelta(hours=1),evap_rates=np.zeros(365),
                  evap_rates_timestep_size=relativedelta(days=1),storage_to_minmax_rel=[[0,cap],[0,0],[maxq,maxq]],
                  storage_to_level_rel=[[0,cap],[0,cap/area]],storage_to_surface_rel=[[0,cap],[area,area]],stored_water=x["initial_m3"])
            r.current_date=datetime(2020,1,1);r.timestep_size=relativedelta(days=1);reservoirs[name]=r
        rows=[];transit=0.;bounded_steps=0
        for d in range(30):
            prior_transit=transit;nxt=0.;ns={}
            for name,r in reservoirs.items():
                x=cfg["nodes"][name];prior=float(r.stored_water);ext=cfg["forcing"][name][d]
                arrival=prior_transit/DAY if layout=="cascade" and name=="R2" else 0.
                reserve=0.05*x["initial_m3"];maxq=x["max_release_m3s"]
                # Do not assume any future inflow. Reserve based on current storage only.
                fraction=min(p["release_fraction"],max(0.,(prior-reserve)/(DAY*maxq)))
                if fraction<p["release_fraction"]:bounded_steps+=1
                r.set_inflow(d,ext+arrival)
                release=float(r.determine_outflow(np.array([fraction],dtype=np.float64)));r.timestep+=1
                require(not r.is_terminated(),"Native reservoir storage limit violated")
                internal=layout=="cascade" and name=="R1"
                if internal:nxt=release*DAY
                ns[name]={"before_m3":prior,"after_m3":float(r.stored_water),"external_m3s":ext,
                          "incoming_m3s":arrival,"release_m3s":release,"boundary_outflow_m3s":0. if internal else release,
                          "release_fraction":fraction,"level_m":float(r.storage_to_level(r.stored_water))}
            transit=nxt
            rows.append({"day":d,"reach_before_m3":prior_transit,"reach_after_m3":transit,"nodes":ns})
        return rows,bounded_steps
    rows,bounded=run_native();diag=morl.audit(cfg,rows)
    require(digest(rows)==digest(run_native()[0]),"Native deterministic replay failed")
    diag.update({"nominal_release_fraction":p["release_fraction"],"reserve_fraction_of_initial_storage":0.05,"feasibility_limited_decisions":bounded})
    ledger=[]
    for row in rows:
        ns=list(row["nodes"].values())
        ledger.append({"before_m3":sum(x["before_m3"] for x in ns)+row["reach_before_m3"],
                       "input_m3":DAY*sum(x["external_m3s"] for x in ns),
                       "output_m3":DAY*sum(x["boundary_outflow_m3s"] for x in ns),"loss_m3":0.0,
                       "after_m3":sum(x["after_m3"] for x in ns)+row["reach_after_m3"]})
    diag.update(balance(ledger));dump(folder/"native_configuration.json",cfg)
    return result("MORL4Water native Reservoir","external_native",["reservoir","outlet"]+(["river_reach"] if layout=="cascade" else []),
                  ["reservoir_storage_balance","controlled_release"],["reservoir_storage","reservoir_level","release"],rows,diag,
                  {"nodes":n+(layout=="cascade"),"edges":cfg["edges"],"representation":layout},
                  {"external_volume_m3":external},ledger,port([x["output_m3"] for x in ledger]))

