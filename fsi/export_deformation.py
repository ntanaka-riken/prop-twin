#!/usr/bin/env python3
"""export_deformation.py — spanwise flap deflection and twist of one blade (aeroelastic_estimate.py) for the
deformation viewer: 6 stiffness cases x rpm 0..3200, plus the static coin test of TORSION_TEST.md.

Usage: python export_deformation.py [--repo ..] [--out viewer/deformation.json]
"""
import argparse
import json
import math
import os
import time

import numpy as np

import aeroelastic_estimate as ae

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=os.path.join(HERE, ".."))
    ap.add_argument("--out", default=os.path.join(HERE, "viewer", "deformation.json"))
    ap.add_argument("--step", type=int, default=100)
    a = ap.parse_args()
    bemt, kL, kD = ae.load_bemt(a.repo)
    th0 = bemt.PITCH
    rpms = list(range(0, 3201, a.step))
    if 3067 not in rpms:
        rpms = sorted(rpms + [3067])
    t0 = time.time()
    rigid = [0.0] + [ae.bemt_sections(bemt, r * math.pi / 30, kL, kD, np.full(len(bemt.X), th0))[2] / ae.G0
                     for r in rpms[1:]]
    cases = []
    for t in (0.5e-3, 0.7e-3, 0.9e-3):
        for kGJ in (1.0, 3.0):
            b = ae.Blade(bemt, t, 1000.0, kGJ=kGJ)
            n1 = b.ne + 1
            r_nodes = (b.r0 + b.s) * 1e3
            spin = []
            for rpm in rpms:
                if rpm == 0:
                    spin.append(dict(rpm=0, T=0.0, w=[0.0] * n1, w0=[0.0] * n1, tw=[0.0] * n1, ctm=0.0, aero=0.0, N=0.0))
                    continue
                x = ae.run_case(bemt, kL, kD, b, rpm, th0, nodal=True)
                nd = x["nodal"]
                spin.append(dict(rpm=rpm, T=round(x["T_gf"], 4),
                                 w=[round(v * 1e3, 5) for v in nd["w"]],            # mm, + = down (thrust load)
                                 w0=[round(v * 1e3, 5) for v in nd["w_nocf"]],      # same load, no centrifugal stiffening
                                 tw=[round(math.degrees(v), 4) for v in nd["phi"]],  # deg, + = steeper pitch
                                 ctm=round(x["ctm_uNm"], 1), aero=round(x["aero_moment_uNm"], 1),
                                 N=round(x["tension_root_N"], 3)))
            # static coin test: 2 gf hung at r = 27 mm, 12 mm towards the leading edge from the elastic axis
            F, r_load, arm = 2 * ae.G0, 0.027, 0.012
            ip = int(round((r_load - b.r0) / b.l))
            f = np.zeros(2 * n1)
            f[2 * ip] = F
            wst = b.flap_solve(b.EI, np.zeros(b.ne), f)[0::2]
            K = b.tors_K(0.0, np.full(b.ne, th0))
            ft = np.zeros(n1)
            ft[ip] = F * arm
            tst = np.zeros(n1)
            tst[1:] = np.linalg.solve(K[1:, 1:], ft[1:])
            cases.append(dict(t_mm=t * 1e3, kGJ=kGJ, E_MPa=round(b.E / 1e6, 1), mass_g=round(b.mass * 1e3, 3),
                              f_flap=round(float(b.flap_freq(0.0)[0]), 1), f_tors=round(b.tors_freq(0.0, th0), 1),
                              f_flap_3067=round(float(b.flap_freq(3067 * math.pi / 30)[0]), 1),
                              r=[round(v, 3) for v in r_nodes], spin=spin,
                              static=dict(load_gf=2, r_mm=27, arm_mm=12, w=[round(v * 1e3, 5) for v in wst],
                                          tw=[round(math.degrees(v), 4) for v in tst])))
            print(f"t {t*1e3:.1f} kGJ {kGJ:.0f}: 3067 rpm tip twist {spin[rpms.index(3067)]['tw'][-1]:+.2f} deg, "
                  f"coin test {math.degrees(tst[ip]):.2f} deg at 27 mm  ({time.time()-t0:.0f} s)")
    geo = dict(R=bemt.R * 1e3, hub=bemt.HUB, root=0.31, pitch=math.degrees(th0), sweep=0.12, B=bemt.B,
               chord=[list(p) for p in bemt.CHORD])
    meas = [dict(rpm=r, T=g) for r, g in bemt.THRUST]
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    # one JSON array, one record per line: meta, then per case its constants and one record per rpm
    recs = [dict(kind="meta", about="aeroelastic_estimate.py (beam + BEMT), 2026-12-02; estimates, not measurements",
                 geo=geo, rpm=rpms, rigid_T=[round(v, 4) for v in rigid], measured=meas)]
    for c in cases:
        cid = f"t{c['t_mm']:.1f}_k{c['kGJ']:.0f}"
        recs.append(dict(kind="case", id=cid, **{k: v for k, v in c.items() if k != "spin"}))
        recs += [dict(kind="spin", id=cid, **s) for s in c["spin"]]
    with open(a.out, "w") as f:
        f.write("[\n" + ",\n".join(json.dumps(r, separators=(",", ":")) for r in recs) + "\n]\n")
    print("wrote", a.out, os.path.getsize(a.out) // 1024, "kB")


if __name__ == "__main__":
    main()
