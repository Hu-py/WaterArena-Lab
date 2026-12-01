"""Synthetic distributed EF5 CREST-KW World generator.

Build actual georeferenced raster inputs, not a lumped surrogate. All cells,
flow paths, forcings and storage parameter grids are synthetic engineering
fixtures. Validate independent D8 reachability and native output masks.
"""
from collections import defaultdict
from datetime import datetime,timedelta
from pathlib import Path
import csv,math,os,subprocess
from .common import require,sha,dump,read,digest
PIN="d71621b948c9e13c4d74c4cd69e11bdf6c09c50a"
ND=-9999
CELL=.01
WEST=-84.
NORTH=36.

def geometry(rows,cols,layout):
    require(4<=rows<=10 and 4<=cols<=10 and layout in ("comb","convergent"),"Unsupported grid grammar")
    cells={(y,x) for y in range(1,rows+1) for x in range(1,cols+1)}
    outlet=(rows,cols if layout=="comb" else (cols+1)//2)
    edges={};ranks={}
    for y,x in sorted(cells):
        if (y,x)==outlet:continue
        if layout=="comb":
            dest=(y+1,x) if y<rows else (y,x+1)
        else:
            dest=(y,x+(1 if x<outlet[1] else -1)) if x!=outlet[1] else (y+1,x)
        require(dest in cells,"D8 target missing");edges[(y,x)]=dest
    fam={c:0 for c in cells}
    for c in sorted(cells):
        p=c;seen=set()
        while True:
            require(p not in seen,"Cycle in D8 drainage");seen.add(p);fam[p]+=1
            if p==outlet:break
            p=edges[p]
        ranks[c]=len(seen)-1
    require(fam[outlet]==len(cells) and len(edges)==len(cells)-1,"Disconnected basin")
    return cells,outlet,edges,ranks,fam

def ef5_world(p,folder):
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin
    from .engines import result
    root=Path(os.environ.get("WATERARENA_EF5_ROOT","")).resolve()
    require((root/"bin/ef5").is_file(),"Pinned EF5 executable not provisioned")
    require(subprocess.check_output(["git","-C",str(root),"rev-parse","HEAD"],text=True).strip()==PIN,"EF5 source revision mismatch")
    binary=root/"bin/ef5"
    folder=folder.resolve()
    rows=p["grid_rows"];cols=p["grid_cols"]
    cells,outlet,edges,ranks,fam=geometry(rows,cols,p["layout"])
    shape=(rows+2,cols+2)
    transform=from_origin(WEST,NORTH,CELL,CELL)
    def raster(path,values):
        a=np.full(shape,ND,dtype="float32")
        for (y,x),v in values.items():a[y,x]=v
        with rasterio.open(path,"w",driver="GTiff",width=shape[1],height=shape[0],count=1,dtype="float32",crs="EPSG:4326",transform=transform,nodata=ND) as ds:ds.write(a,1)
    code={(0,1):1,(1,0):4,(0,-1):16}
    raster(folder/"dem.tif",{c:100+2*ranks[c] for c in cells})
    raster(folder/"ddm.tif",{c:code[(edges[c][0]-c[0],edges[c][1]-c[1])] if c in edges else 4 for c in cells})
    raster(folder/"fam.tif",fam)
    wm={c:p["soil_capacity_mm"]*(.8+.4*c[1]/cols) for c in cells}
    raster(folder/"wm.tif",wm)
    # Verify actual persisted raster bytes/metadata, not just generated arrays.
    for name in ("dem","ddm","fam","wm"):
        with rasterio.open(folder/(name+".tif")) as ds:
            require(ds.transform==transform and ds.shape==shape and ds.count==1 and ds.crs.to_epsg()==4326,"Raster alignment mismatch")
            require(set(map(tuple,np.argwhere(~np.ma.getmaskarray(ds.read(1,masked=True)))))==cells,"Persisted basin mask mismatch")
    start=datetime(2020,1,1);forcing=[]
    (folder/"rain").mkdir();(folder/"pet").mkdir();(folder/"output").mkdir()
    for i in range(49):
        t=start+timedelta(hours=i);name=t.strftime("%Y%m%d%H")+".tif"
        rain={c:(p["rain_peak_mm_h"] if 8<=i<20 else .1)*(.7+.6*c[0]/rows) for c in cells}
        pet={c:.04 for c in cells}
        raster(folder/"rain"/name,rain);raster(folder/"pet"/name,pet)
        if i:forcing.append({"time":t.strftime("%Y-%m-%d %H:%M"),"rainfall_cell_mean_mm_h":sum(rain.values())/len(cells),"pet_mm_h":.04})
    control=f"""[Basic]
DEM=dem.tif
DDM=ddm.tif
FAM=fam.tif
PROJ=geographic
ESRIDDM=true
SelfFAM=true

[PrecipForcing RAIN]
TYPE=TIF
UNIT=mm/h
FREQ=1h
LOC=rain
NAME=YYYYMMDDHH.tif

[PETForcing PET]
TYPE=TIF
UNIT=mm/h
FREQ=1h
LOC=pet
NAME=YYYYMMDDHH.tif

[Gauge OUT]
CELLX={outlet[1]}
CELLY={outlet[0]}
OUTPUTTS=TRUE
WANTCO=FALSE
WANTDA=FALSE

[Basin SYN]
GAUGE=OUT

[CrestParamSet CRESTP]
gauge=OUT
WM_GRID=wm.tif
wm=1
b=1
im=5
ke=1
fc=20
iwu=25

[kwparamset KWP]
gauge=OUT
under=1
leaki=1
th=3
isu=0
alpha=1
beta=1.5
alpha0=0.1

[Task Simu]
STYLE=SIMU
MODEL=CREST
ROUTING=KW
BASIN=SYN
PRECIP=RAIN
PET=PET
OUTPUT=output
PARAM_SET=CRESTP
ROUTING_PARAM_SET=KWP
TIMESTEP=1h
TIME_BEGIN=202001010000
TIME_END=202001030000
OUTPUT_GRIDS=soilmoisture|precip

[Execute]
TASK=Simu
"""
    (folder/"control.txt").write_text(control,encoding="ascii")
    topology={"nodes":len(cells),"edges":[{"from":list(c),"to":list(d)} for c,d in sorted(edges.items())],"representation":"distributed_D8_grid","active_cells":[list(c) for c in sorted(cells)],"outlet":list(outlet),"raster_shape":list(shape),"cell_size_deg":CELL,"crs":"EPSG:4326","layout":p["layout"]}
    dump(folder/"topology.json",topology)
    inputs={str(x.relative_to(folder)):sha(x) for x in sorted(folder.rglob("*")) if x.is_file()}
    env={**os.environ,"OMP_NUM_THREADS":"1","TZ":"UTC"}
    run=subprocess.run([str(binary),"control.txt"],cwd=folder,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=120)
    (folder/"native.log").write_text(run.stdout)
    require(run.returncode==0 and "Missing PET file" not in run.stdout,"Native EF5 failed or missed PET: "+run.stdout[-1800:])
    summary=read(folder/"output/results.json");require(summary["missingQPE"]==0 and summary["missingQPF"]==0,"Missing native precipitation files")
    outcsv=list((folder/"output").glob("ts.out.*.csv"));require(len(outcsv)==1,"Outlet native CSV not found: "+str(list((folder/"output").iterdir())))
    with outcsv[0].open(newline="") as f:native=list(csv.DictReader(f))
    require(len(native)==48,"Incomplete EF5 hourly simulation")
    sm=sorted((folder/"output").glob("sm.*.tif"));pr=sorted((folder/"output").glob("precip.*.tif"))
    require(len(sm)==len(pr)==48,"Native distributed output grid missing")
    def values(path):
        with rasterio.open(path) as ds:
            a=ds.read(1,masked=True)
            # EF5 may crop the output bounding box to the active basin.
            require(a.count()==len(cells),"Native output does not cover every active cell")
            vals=a.compressed().astype(float)
            require(np.isfinite(vals).all(),"Nonfinite native raster")
            return vals
    trace=[]
    for i,row in enumerate(native):
        time=row["Time"];q=float(row["Discharge(m^3 s^-1)"])
        require(time==forcing[i]["time"] and math.isfinite(q) and q>=0,"Invalid outlet timestamp/discharge")
        moisture=values(sm[i]);rain=values(pr[i])
        require(np.min(moisture)>=-1e-4 and np.max(moisture)<=100.0001,"Soil moisture outside percent bounds")
        require(abs(float(rain.mean())-forcing[i]["rainfall_cell_mean_mm_h"])<1e-4,"Native precipitation grid not bound to generated forcing")
        trace.append({"time":time,"outlet_discharge_m3s":q,"soil_moisture_percent":moisture.tolist(),"rainfall_cell_mean_mm_h":float(rain.mean())})
    require(max(x["outlet_discharge_m3s"] for x in trace)>0 and max(x["outlet_discharge_m3s"] for x in trace[7:40])>max(x["outlet_discharge_m3s"] for x in trace[:7]),"No native response to spatial rainfall pulse")
    require(all(sha(folder/k)==v for k,v in inputs.items()),"Native input bytes changed")
    diag={"native_hours":len(trace),"active_cells":len(cells),"native_soil_grid_count":len(sm),"missing_precipitation":0,"peak_discharge_m3s":max(x["outlet_discharge_m3s"] for x in trace),"native_source_commit":PIN,"binary_sha256":sha(binary),"input_manifest_sha256":digest(inputs),"full_water_balance":"not_assessed"}
    from .ef5_output_audit import audit as audit_persisted
    spatial=audit_persisted(folder)
    diag["independent_spatial_audit"]={k:v for k,v in spatial.items() if k not in ("soil_output_hashes","precip_output_hashes","input_hashes","builder_job_acceptance")}
    dump(folder/"independent_spatial_audit.json",spatial)
    dump(folder/"input_hashes.json",inputs)
    return result("EF5 native CREST-KW distributed grid","external_native",["catchment","grid_cell","outlet_gauge"],["rainfall_runoff","soil_water_storage","channel_routing","distributed_hydrology"],["soil_moisture_grid","outlet_discharge"],trace,diag,topology,{"rain_pet_profile":forcing,"input_hashes":inputs,"synthetic":True})
