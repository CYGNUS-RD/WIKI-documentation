#!/usr/bin/env python3
"""Build CYGNO_radioactivity.xlsx and the CYGNO-MC inputs for the v4 geometry.

    python3 build.py    # writes CYGNO_radioactivity.xlsx and cygno04_v4/CYGNO04_<run>{Activity.txt,.mac}

Requires openpyxl.
"""
import csv
import re
from collections import defaultdict
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

HERE = Path(__file__).resolve().parent
DRU = 1 / (365 * 19 * 0.55)                    # events/yr -> /(keV kg d): 1-20 keV, 0.55 kg of gas
SCI = ("Bq_kg", "1_20keV", "days", "dru")     # columns shown as 0.000E+00


def read_csv(name):
    with open(HERE / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def num(v):
    if not isinstance(v, str):
        return v
    for t in (int, float):
        try:
            return t(v)
        except ValueError:
            pass
    return v or None


def sheet(wb, title, header, rows):
    ws = wb.create_sheet(title)
    ws.append(header)
    for r in rows:
        ws.append([num(v) for v in r])
    for c in ws[1]:
        c.font, c.fill = Font(bold=True), PatternFill("solid", fgColor="DDDDDD")
    for i, h in enumerate(header, start=1):
        width = max([len(h)] + [len(str(r[i - 1])) for r in rows])
        ws.column_dimensions[get_column_letter(i)].width = min(width + 2, 60)
        if any(s in h for s in SCI):
            for (c,) in ws.iter_rows(min_row=2, min_col=i, max_col=i):
                c.number_format = "0.000E+00"
    ws.freeze_panes, ws.auto_filter.ref = "A2", ws.dimensions


def live_time_days(r):
    if not int(r["n_events"] or 0):
        return ""
    return int(r["n_events"]) / (float(r["activity_x_BR_Bq_kg"]) * float(r["mass_kg"]) * 86400)


def build():
    meas, mc = read_csv("measurements.csv"), read_csv("cygno04_mc.csv")
    wb = Workbook()
    wb.remove(wb.active)
    sheet(wb, "Measurements", list(meas[0]), [list(r.values()) for r in meas])
    sheet(wb, "CYGNO04_MC", list(mc[0]) + ["live_time_days"],
          [list(r.values()) + [live_time_days(r)] for r in mc])

    comp, ev, nr = {}, defaultdict(float), defaultdict(float)
    for r in mc:
        comp[r["key"]] = r["component"], r["status"], r["sides"]
        if r["events_cpy_1_20keV"]:
            ev[r["key"]] += float(r["events_cpy_1_20keV"]) * int(r["sides"])
            nr[r["key"]] += float(r["NR_cpy_1_20keV"] or 0) * int(r["sides"])
    rows = [[k, c, s, n, ev.get(k, ""), nr.get(k, ""), ev[k] * DRU if k in ev else ""]
            for k, (c, s, n) in comp.items()]
    base = [k for k in ev if comp[k][1] == "in use"]
    for lens in (k for k in ev if comp[k][1] == "candidate"):
        e, n = sum(ev[k] for k in base) + ev[lens], sum(nr[k] for k in base) + nr[lens]
        rows.append(["TOTAL", f"internal, with {comp[lens][0]}", "", "", e, n, e * DRU])
    sheet(wb, "CYGNO04_summary",
          ["key", "component", "status", "sides", "events_cpy_1_20keV", "NR_cpy_1_20keV", "dru"], rows)
    wb.save(HERE / "CYGNO_radioactivity.xlsx")
    print("wrote CYGNO_radioactivity.xlsx")


MACRO = """\
# CYGNO-04 v4 background source: {run} ({origin}), written by Radioactivity/build.py
# submit_jobs_lngs.py rewrites /gps/ion, /run/beamOn, /CYGNO/outfile and /random/setSeeds per job

# GENERATION OF RADIOACTIVE PARTICLES
/gps/particle ion
/gps/ion 19 40
/gps/energy 0. keV
# uniform in {volume}: points are drawn in this box (world frame) and kept if inside the volume
/gps/pos/shape Para
/gps/pos/centre {centre} cm
/gps/pos/halfx {hx} cm
/gps/pos/halfy {hy} cm
/gps/pos/halfz {hz} cm
/gps/pos/type Volume
/gps/pos/confine {volume}

# Physics: radioactive decay enabled
/process/had/rdm/thresholdForVeryLongDecayTime 1.0e+60 year
/run/initialize
/run/verbose 0
/event/verbose 0
/tracking/verbose 0
/CYGNO/outfile CYGNO04_{run}
/random/setSeeds 575841909 838392975
/run/beamOn 10000
"""
CHAINS = ["238U", "232Th", "235U", "40K", "60Co", "137Cs", "138La"]
IN_PARENT_EVENT = {"212Po"}   # tau < 1 us: CYGNO-MC decays it inside the 212Bi event


def write_runs(outdir=HERE / "cygno04_v4"):
    """CYGNO-MC isotope list and macro per v4 source volume: all isotopes, fixed decays each."""
    isotopes = {}
    for r in read_csv("cygno04_mc.csv"):
        if r["isotope"] not in IN_PARENT_EVENT:
            isotopes.setdefault(r["isotope"], r)
    isotopes = sorted(isotopes.values(), key=lambda r: CHAINS.index(r["chain"]))
    outdir.mkdir(exist_ok=True)
    for run in read_csv("cygno04_v4_runs.csv"):
        name = f"CYGNO04_{run['run']}"
        with open(outdir / f"{name}Activity.txt", "w", encoding="utf-8", newline="\n") as f:
            f.write("Name, Z, A, IonicCharge, ExcitationEnergy[keV], NEvents\n")
            f.write(f"# {run['run']}: python3 scripts/submit_jobs_lngs.py -m {name} -f {name}Activity.txt "
                    f"-e {run['events_per_job']} --tag {name}\n")
            for r in isotopes:
                a, meta, elem = re.match(r"(\d+)(m?)([A-Z][a-z]?)$", r["isotope"]).groups()
                f.write(f"{meta}{elem}{a}, {r['Z']}, {r['A']}, 0, {r['excitation_keV']}, {run['n_events']}\n")
        hx, hy, hz = run["gps_half_cm"].split()
        with open(outdir / f"{name}.mac", "w", encoding="utf-8", newline="\n") as f:
            f.write(MACRO.format(run=run["run"], origin=run["stl"] or "analytic volume",
                                 volume=run["geant4_volume"], centre=run["gps_centre_cm"],
                                 hx=hx, hy=hy, hz=hz))
    print(f"wrote {outdir.name}/: {len(isotopes)} isotopes for each of the v4 source volumes")


if __name__ == "__main__":
    build()
    write_runs()
