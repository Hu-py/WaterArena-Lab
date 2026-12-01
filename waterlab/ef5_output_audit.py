"""Independent audit of actual persisted EF5 inputs and native outputs.

Read a materialized artifact even when a wrapper failed after solver
completion. Do not treat an audit as a successful builder job or scientific
acceptance. Native output raster crop is checked against the input mask.
"""
import argparse,csv,json,math
from datetime import datetime,timedelta
from pathlib import Path
from .common import require,read,sha,dump

def audit(folder):
    import numpy as np
    import rasterio
    from rasterio.windows import Window
    folder=Path(folder);top=read(folder/"topology.json")
    def grid(name):
        with rasterio.open(folder/name) as ds:
            return ds.read(1,masked=True),ds.transform,ds.crs
    dem,transform,crs=grid("dem.tif");ddm,tr,c=grid("ddm.tif");fam,tr2,c2=grid("fam.tif");wm,tr3,c3=grid("wm.tif")
    require(transform==tr==tr2==tr3 and crs==c==c2==c3,"Native input grids not aligned")
    cells=set(map(tuple,np.argwhere(~np.ma.getmaskarray(dem))))
    require(cells==set(map(tuple,top["active_cells"])) and len(cells)==top["nodes"],"Basin mask mismatch")
    require(all(set(map(tuple,np.argwhere(~np.ma.getmaskarray(a))))==cells for a in (ddm,fam,wm)),"Input masks disagree")
    directions={1:(0,1),2:(1,1),4:(1,0),8:(1,-1),16:(0,-1),32:(-1,-1),64:(-1,0),128:(-1,1)}
    outlet=tuple(top["outlet"]);edges={};upstream={cell:[] for cell in cells}
    for y,x in cells:
        code=int(ddm[y,x]);require(code in directions and ddm[y,x]==code,"Invalid ESRI D8 code")
        dy,dx=directions[code];dest=(y+dy,x+dx)
        if (y,x)==outlet:
            require(dest not in cells,"Outlet does not leave basin");continue
        require(dest in cells and float(dem[y,x])>float(dem[dest]),"Invalid downhill D8 path")
        edges[(y,x)]=dest;upstream[dest].append((y,x))
    require(edges=={tuple(e["from"]):tuple(e["to"]) for e in top["edges"]},"Materialized D8 topology mismatch")
    for cell in cells:
        seen=set();p=cell
        while p!=outlet:
            require(p not in seen and p in edges,"D8 cycle/disconnected cell");seen.add(p);p=edges[p]
        require(float(fam[cell])==1+sum(float(fam[x]) for x in upstream[cell]),"Flow accumulation recurrence failed")
    require(float(fam[outlet])==len(cells) and np.ptp(wm.compressed())>0,"Outlet accumulation or soil heterogeneity absent")
    y0=min(y for y,x in cells);y1=max(y for y,x in cells)+1;x0=min(x for y,x in cells);x1=max(x for y,x in cells)+1
    expected_mask=np.ma.getmaskarray(dem)[y0:y1,x0:x1]
    from rasterio.windows import transform as window_transform
    expected_transform=window_transform(Window(x0,y0,x1-x0,y1-y0),transform)
    def output_grid(path):
        a,tr,crsout=grid(path)
        # The pinned Simulator declares GridWriterFull, which writes the
        # complete original DEM extent rather than GridWriter's basin crop.
        # Verify exact mask and georeferencing before extracting the crop.
        require(a.shape==dem.shape and np.array_equal(np.ma.getmaskarray(a),np.ma.getmaskarray(dem)),
                "Native full-grid mask or shape mismatch: "+str((path,a.shape,dem.shape,a.count(),len(cells))))
        require(max(abs(a-b) for a,b in zip(tr,transform))<=1e-5,"Native output georeferencing mismatch")
        a=a[y0:y1,x0:x1]
        require(a.shape==expected_mask.shape and np.array_equal(np.ma.getmaskarray(a),expected_mask),"Native basin crop mask mismatch")
        require(crsout is not None and crsout.to_epsg()==4326,"Native output CRS mismatch")
        require(np.isfinite(a.compressed()).all(),"Nonfinite native grid")
        return a
    output=folder/"output";summary=read(output/"results.json")
    require(summary["missingQPE"]==0 and summary["missingQPF"]==0 and "Missing PET file" not in (folder/"native.log").read_text(),"Missing native forcing")
    files=list(output.glob("ts.out.*.csv"));require(len(files)==1,"Native outlet time series absent")
    with files[0].open(newline="") as f:series=list(csv.DictReader(f))
    require(len(series)==48,"Native hourly duration mismatch")
    max_rain_error=0.;smlo=100.;smhi=0.;q=[];rain_files=[];state_files=[]
    for i,row in enumerate(series,1):
        t=datetime(2020,1,1)+timedelta(hours=i);stamp=t.strftime("%Y%m%d_%H%M");time=t.strftime("%Y-%m-%d %H:%M")
        require(row["Time"]==time,"Native outlet timestamp mismatch")
        value=float(row["Discharge(m^3 s^-1)"]);require(math.isfinite(value) and value>=0,"Invalid discharge");q.append(value)
        r=output_grid("output/precip."+stamp+".crest.tif")
        s=output_grid("output/sm."+stamp+".crest.tif")
        source,_,_=grid("rain/"+t.strftime("%Y%m%d%H")+".tif")
        expected=source[y0:y1,x0:x1]
        max_rain_error=max(max_rain_error,float(np.max(np.abs(r.compressed()-expected.compressed()))))
        smlo=min(smlo,float(s.min()));smhi=max(smhi,float(s.max()))
        rain_files.append(sha(output/("precip."+stamp+".crest.tif")));state_files.append(sha(output/("sm."+stamp+".crest.tif")))
    require(max_rain_error<=1e-4 and 0<=smlo<=smhi<=100.0001 and max(q[7:40])>max(q[:7]),"Native spatial rainfall/state/response gate failed")
    return {"status":"ef5_persisted_artifact_physical_audit_passed","layout":top["layout"],"active_cells":len(cells),"d8_edges":len(edges),"native_hours":len(series),"native_soil_grid_count":len(state_files),"max_cellwise_rainfall_error_mm_h":max_rain_error,"native_soil_moisture_range_percent":[smlo,smhi],"peak_outlet_discharge_m3s":max(q),"source_outlet_csv_sha256":sha(files[0]),"input_hashes":{n:sha(folder/n) for n in ("dem.tif","ddm.tif","fam.tif","wm.tif","control.txt","topology.json")},"soil_output_hashes":state_files,"precip_output_hashes":rain_files,"full_water_balance":"not_assessed","scientific_acceptance":False,"builder_job_acceptance":False}

if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--incoming",type=Path,required=True);a.add_argument("--out",type=Path,required=True);p=a.parse_args()
    folders=[x.parent for x in p.incoming.rglob("control.txt") if (x.parent/"output/results.json").is_file()]
    require(folders,"No actual native output artifacts");reports=[audit(x) for x in sorted(folders)]
    result={"record_type":"ef5_persisted_artifact_audit","reports":reports,"scientific_acceptance":False}
    dump(p.out,result);print("EF5_PERSISTED_AUDIT="+json.dumps(result,allow_nan=False))
