"""WFAM-04 bounded pumped-storage hydraulic construction.

Native EPANET PDD, a fixed-speed head pump, and a cylindrical tank.
No pump-energy, water-quality or control capability is inferred. The
hourly report grid does not establish an exact integrated tank ledger.
"""
from .common import DAY,require,sha,dump

def pumped_supply(p,folder):
    import wntr
    import numpy as np
    import networkx as nx
    from importlib.metadata import version
    w=wntr.network.WaterNetworkModel()
    w.options.time.duration=DAY
    w.options.time.hydraulic_timestep=900
    w.options.time.report_timestep=3600
    w.options.time.pattern_timestep=3600
    w.options.hydraulic.demand_model="PDD"
    w.options.hydraulic.minimum_pressure=0.0
    w.options.hydraulic.required_pressure=20.0
    w.options.hydraulic.pressure_exponent=0.5
    w.add_reservoir("SRC",base_head=20.)
    w.add_pattern("D",[0.65,1.0,1.35,1.0]*6)
    n=p["node_count"]
    for i in range(1,n+1):
        w.add_junction("J"+str(i),base_demand=p["demand_lps"]/1000.,demand_pattern="D",elevation=12.+0.3*i)
    w.add_tank("T1",elevation=38.,init_level=p["tank_initial_level_m"],min_level=0.,max_level=25.,diameter=p["tank_diameter_m"])
    h=p["pump_shutoff_head_m"]
    w.add_curve("HC","HEAD",[(0.,h),(.03,.78*h),(.07,0.)])
    w.add_pump("PU1","SRC","J1",pump_type="HEAD",pump_parameter="HC",speed=1.)
    edges=[("J"+str(i-1),"J"+str(i)) for i in range(2,n+1)]+[("J"+str(n),"T1")]
    if p["grammar"]=="loop":edges.append(("J1","J"+str(n)))
    for i,(a,b) in enumerate(edges):
        w.add_pipe("P"+str(i+1),a,b,length=80+10*i,diameter=.25,roughness=120,minor_loss=0.)
    path=folder/"world.inp"
    wntr.network.write_inpfile(w,str(path),units="LPS",version=2.2)
    original=sha(path)
    # Parse the materialized native input; inspect actual components.
    m=wntr.network.WaterNetworkModel(str(path))
    require(set(m.pump_name_list)=={"PU1"} and set(m.tank_name_list)=={"T1"} and len(m.junction_name_list)==n,"Native component mismatch")
    require(m.options.hydraulic.demand_model in ("PDD","PDA"),"Native pressure-demand model mismatch")
    require(abs(m.get_node("T1").diameter-p["tank_diameter_m"])<1e-6,"Native tank geometry mismatch")
    graph=nx.Graph();graph.add_nodes_from(m.node_name_list)
    links=list(m.links())
    for name,l in links:graph.add_edge(l.start_node_name,l.end_node_name)
    require(nx.is_connected(graph),"Disconnected native network")
    r=wntr.sim.EpanetSimulator(m).run_sim(file_prefix=str(folder/"native"),version=2.2,convergence_error=True)
    require(sha(path)==original,"Native input changed")
    pr=r.node["pressure"];head=r.node["head"];d=r.node["demand"];q=r.link["flowrate"]
    times=list(range(0,DAY+1,3600))
    require(all(list(f.index)==times and np.isfinite(f.to_numpy()).all() for f in (pr,head,d,q)),"Incomplete or nonfinite hydraulic trace")
    tank=m.get_node("T1")
    level=head["T1"]-tank.elevation
    require(float(level.min())>=tank.min_level-1e-4 and float(level.max())<=tank.max_level+1e-4,"Tank level outside native limits")
    require(abs(float(level.iloc[0])-tank.init_level)<1e-4,"Tank initial state mismatch")
    require(float(level.max()-level.min())>1e-4,"Tank storage evolution not exercised")
    gain=head["J1"]-head["SRC"]
    active=q["PU1"]>1e-7
    require(bool(active.any()) and float(gain[active].min())>0 and float(q["PU1"].min())>=-1e-7,"Native pump head/flow not established")
    residual=0.;demand_error=0.
    for name in m.junction_name_list:
        net=sum((q[lid] if l.end_node_name==name else -q[lid] if l.start_node_name==name else 0) for lid,l in links)
        residual=max(residual,float((net-d[name]).abs().max()))
        node=m.get_node(name)
        nominal=node.base_demand*np.asarray([.65,1.,1.35,1.]*7)[:len(times)]
        # Compare delivered demand against the PDD law, not just the
        # nominal upper bound. Native toolkit reports in m3/s and metres.
        fraction=np.clip((pr[name].to_numpy()-m.options.hydraulic.minimum_pressure)/(m.options.hydraulic.required_pressure-m.options.hydraulic.minimum_pressure),0.,1.)**m.options.hydraulic.pressure_exponent
        demand_error=max(demand_error,float(np.max(np.abs(d[name].to_numpy()-nominal*fraction))))
    require(residual<=1e-5 and demand_error<=1e-5,"Junction continuity or pressure-demand response failed")
    require(float(pr[m.junction_name_list].min().min())>=-1e-5,"Negative junction pressure")
    trace=[{"seconds":int(t),"pressure_m":{k:float(v) for k,v in pr.loc[t].items()},"delivered_demand_m3s":{k:float(d.loc[t,k]) for k in m.junction_name_list},"flow_m3s":{k:float(v) for k,v in q.loc[t].items()},"tank_level_m":float(level.loc[t]),"pump_head_gain_m":float(gain.loc[t])} for t in times]
    diagnostics={"native_steps":len(times),"minimum_junction_pressure_m":float(pr[m.junction_name_list].min().min()),"max_junction_balance_error_m3s":residual,"max_pdd_error_m3s":demand_error,"tank_level_range_m":[float(level.min()),float(level.max())],"pump_positive_flow_samples":int(active.sum()),"max_pump_flow_m3s":float(q["PU1"].max()),"pdd_deficit_observed":bool((pr[m.junction_name_list]<20).any().any()),"wntr_version":version("wntr"),"epanet_version":"2.2","tank_interval_mass_balance":"not_assessed"}
    from .engines import result
    return result("EPANET 2.2 pumped storage","external_native",["junction","pipe","source_reservoir","pump","tank"],["pressurized_hydraulics","demand_response","pumping","tank_storage","pressure_driven_demand"],["nodal_pressure","pipe_flow","pump_flow","pump_head_gain","tank_level","delivered_demand"],trace,diagnostics,{"nodes":len(m.node_name_list),"edges":[{"id":k,"from":l.start_node_name,"to":l.end_node_name,"type":l.link_type} for k,l in links],"representation":"pumped_storage_network"},{"native_input_sha256":original,"pattern":"D","duration_seconds":DAY})
