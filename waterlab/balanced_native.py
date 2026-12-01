"""Full native GR4J storage ledger at daily boundaries.

Use the original airGR implementation, not replacement runoff equations.
Each daily end state is extracted from the native prefix of an identical
warmup/evaluation run and checked against a separate continuous native run.
UH index one has already discharged during the current step (source:
airGR 1.7.6 src/frun_GR4J.f90); only indices 2..20/40 are pending storage.
X2 is fixed to zero. No observed-system calibration is implied.
"""
import csv,subprocess
from pathlib import Path
from .common import require,close,digest,dump,finite,sha
from .engines import balance,port
from .hydrology_native import gr4j

def full_state_ledger(rows,continuous,area_km2):
    require(len(rows)==61 and len(continuous)==60,"Complete warmup boundary and 60 end states required")
    def value(row,k):
        v=float(row[k]);require(finite(v),"Nonfinite native state "+k);return v
    def stores(row):
        u1=[value(row,"uh1_"+str(i)) for i in range(1,21)]
        u2=[value(row,"uh2_"+str(i)) for i in range(1,41)]
        p=value(row,"prod_mm");r=value(row,"rout_mm")
        require(min([p,r]+u1+u2)>=0,"Negative native storage")
        return p,r,sum(u1[1:]),sum(u2[1:])
    factor=area_km2*1000.;ledger=[];states=[];max_depth_error=0.
    for i,(a,b,t) in enumerate(zip(rows,rows[1:],continuous)):
        require(b["date"]==t["date"],"Daily native state/flux time mismatch")
        for native,original in (("rain_mm","precipitation_mm"),("pet_mm","potential_et_mm"),("aet_mm","actual_et_mm"),("q_mm","runoff_mm"),("prod_mm","production_store_mm"),("rout_mm","routing_store_mm"),("exchange_mm","actual_exchange_mm")):
            require(close(value(b,native),t[original],1e-10),"Prefix/full native divergence: "+native)
        require(abs(value(b,"exchange_mm"))<=1e-10,"Nonzero external exchange")
        before=stores(a);after=stores(b)
        rainfall=value(b,"rain_mm");q=value(b,"q_mm");et=value(b,"aet_mm")
        require(min(rainfall,q,et)>=0,"Negative native flux")
        depth_error=sum(after)-sum(before)-rainfall+q+et
        max_depth_error=max(max_depth_error,abs(depth_error))
        ledger.append({"before_m3":sum(before)*factor,"after_m3":sum(after)*factor,"input_m3":rainfall*factor,"output_m3":q*factor,"loss_m3":et*factor})
        states.append({**t,"pending_uh1_mm":after[2],"pending_uh2_mm":after[3],"total_native_storage_mm":sum(after)})
    require(max_depth_error<=1e-8,"Native full storage closure failed")
    diag=balance(ledger)
    diag.update(max_balance_error_mm=max_depth_error,initial_storage_mm=sum(stores(rows[0])),final_storage_mm=sum(stores(rows[-1])),pending_unit_hydrograph_states_included=True)
    return ledger,states,diag

def balanced_port(p,folder):
    source=gr4j(p,folder)
    path=folder/"daily_native_full_states.csv"
    script=Path(__file__).with_name("airgr_full_state.R")
    args=["Rscript",str(script),str(folder/"forcing.csv"),str(path),str(p["production_capacity_mm"]),str(p["routing_capacity_mm"]),str(p["hydrograph_time_days"])]
    run=subprocess.run(args,capture_output=True,text=True,timeout=120)
    (folder/"full_state_native.log").write_text(run.stdout+"\n"+run.stderr)
    require(run.returncode==0 and "AIRGR_FULL_NATIVE_STATE_VERSION=1.7.6" in run.stdout,"Native full state extraction failed: "+run.stderr[-1800:])
    with path.open(newline="") as f:rows=list(csv.DictReader(f))
    ledger,states,diag=full_state_ledger(rows,source["trace"],p["catchment_area_km2"])
    dump(folder/"native_full_source_result.json",source)
    dump(folder/"full_60_day_volume_ledger.json",ledger)
    selected=ledger[:30];diagnostics={**source["diagnostics"],"native_evaluated_days":60,"exported_days":30,
         "full_water_balance":"verified_for_native_X2_zero_synthetic_case","full_60_day_balance":diag,"exported_30_day_balance":balance(selected),
         "native_full_state_csv_sha256":sha(path),"full_state_runner_sha256":sha(script),"full_source_result_sha256":digest(source)}
    return {**source,"components":source["components"]+["unit_hydrograph_store"],"processes":source["processes"]+["full_storage_water_balance"],
        "states":source["states"]+["unit_hydrograph_storage"],"trace":states[:30],"ledger":selected,
        "output_port":port([r["output_m3"] for r in selected]),"diagnostics":diagnostics}
