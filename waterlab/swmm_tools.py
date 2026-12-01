"""Standalone SWMM text inventory and native report checks."""
import math
import re
from pathlib import Path

NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?"
HEADINGS = ("Runoff Quantity Continuity", "Flow Routing Continuity",
            "Node Flooding Summary", "Outfall Loading Summary")



def report_diagnostics(report):
    """Read named RPT sections; never infer an error from its position alone."""
    sections = {}
    lines = report.splitlines()
    for i, line in enumerate(lines):
        heading = line.strip()
        # SWMM prints continuity section names on the same row as volume units.
        title = next((name for name in HEADINGS if heading == name or
                      heading.startswith(name + " ")), None)
        if title is None:
            continue
        body = []
        started = False
        for row in lines[i + 1:]:
            clean = row.strip()
            # Continuity tables use star separators with unit/column labels.
            if re.match(r"^\*{3,}(?:\s|$)", clean):
                if started:
                    break
                continue
            if clean:
                started = True
                body.append(clean)
        sections[title] = body

    def error(title):
        found = [re.search(r"Continuity Error\s*\(%\)\s*\.*\s*(" + NUMBER + r")\s*$", row)
                 for row in sections.get(title, [])]
        values = [float(m.group(1)) for m in found if m]
        return values[0] if len(values) == 1 and math.isfinite(values[0]) else None

    outfall = sections.get("Outfall Loading Summary", [])
    rows = [r.split() for r in outfall if r.split() and r.split()[0] == "OF1"]
    # The native report rounds volume to 0.001 million litres. Preserve that precision.
    of1 = None
    if any("CMS" in r and "10^6 ltr" in r for r in outfall) and len(rows) == 1 and len(rows[0]) == 5:
        of1 = {"max_flow_cms_report_rounded": float(rows[0][3]),
               "volume_m3_report_rounded": float(rows[0][4]) * 1000.0}
    flooding = sections.get("Node Flooding Summary", [])
    routing = sections.get("Flow Routing Continuity", [])
    return {
        "runoff_continuity_error_pct": error("Runoff Quantity Continuity"),
        "routing_continuity_error_pct": error("Flow Routing Continuity"),
        "no_nodes_flooded_reported": (True if any("No nodes were flooded" in r for r in flooding)
                                      else False if flooding else None),
        "flooding_loss_report_lines": [r for r in routing if "Flooding Loss" in r],
        "of1": of1,
        "warning_lines": [r.strip() for r in lines if re.match(r"\s*WARNING\b", r, re.I)],
        "error_lines": [r.strip() for r in lines if re.match(r"\s*ERROR\b", r, re.I)],
        "flooding_summary_lines": flooding,
        "scientific_acceptance": "not_assessed",
    }



def inspect_inp(path):
    sections={}
    key=None
    for raw in Path(path).read_text().splitlines():
        line=raw.split(";",1)[0].strip()
        if line.startswith("[") and line.endswith("]"):
            key=line[1:-1].upper()
            sections.setdefault(key,[])
        elif line and key:
            sections[key].append(line.split())
    return {"sections":sections,"nodes":[row[0] for key in ("JUNCTIONS","OUTFALLS","STORAGE") for row in sections.get(key,[])],
            "links":[row[:3] for key in ("CONDUITS","PUMPS","WEIRS","ORIFICES") for row in sections.get(key,[])]}
