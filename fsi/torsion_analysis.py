#!/usr/bin/env python3
"""torsion_analysis.py — blade torsion and bending stiffness from the static coin test (TORSION_TEST.md), and what
they predict for the spinning blade (aeroelastic_estimate.py).

Input: a CSV, one row per photo, with pixel coordinates read from the end-on photos (x right, y down, as in any image
viewer):

  photo, load, coins, mass_g, pb_x, pb_y, pt_x, pt_y, hb_x, hb_y, ht_x, ht_y, thread_x
    load      none | LE | MID | TE           coins  number of 1-yen coins hung (1.00 g each)
    mass_g    optional: the weight as weighed (coins + hook); if empty, coins x 1.00 g
    pb, pt    base and top of the paper pointer on the blade (glued square to the blade surface at r_load)
    hb, ht    base and top of the toothpick flag on the hub (to subtract the hub rocking on the shaft)
    thread_x  x of the hanging thread just under the blade (loaded rows only): where the force acts

Every loaded row is compared with the mean of the nearest 'none' rows before and after it (cancels drift and creep
recovery). The section rotation is the pointer's rotation minus the hub flag's; the torque arm is the horizontal
distance from the thread to the elastic axis, which is fitted together with the torsional compliance:

  dphi / F = -C_t (x_thread - x_ea)        (x from the pointer base, mm; dphi counter-clockwise in the image)

Usage:
  python torsion_analysis.py points.csv --px-per-mm 30.1 [--r-load-mm 27] [--t-mm 0.7] [--rho 1000]
  python torsion_analysis.py --selftest          # synthetic photos from a known blade, checks the fit recovers it
"""
import argparse
import csv
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import aeroelastic_estimate as ae                   # noqa: E402

G0 = ae.G0
COIN_G = 1.00                                       # a 1-yen coin is 1.00 g


def ang(ax, ay, bx, by):
    """Angle of the segment a -> b in the image, counter-clockwise from +x, with y pointing up (rad)."""
    return math.atan2(-(by - ay), bx - ax)


def read(path):
    rows = []
    for r in csv.DictReader(open(path, encoding="utf-8-sig")):
        r = {k.strip(): (v.strip() if isinstance(v, str) else v) for k, v in r.items()}
        if not r.get("load"):
            continue
        coins = int(r.get("coins") or 0)
        mass = float(r["mass_g"]) if r.get("mass_g") not in (None, "") else coins * COIN_G   # weighed hook + coins
        d = dict(photo=r.get("photo", ""), load=r["load"].upper(), coins=coins, mass_g=mass if coins else 0.0)
        for k in ("pb_x", "pb_y", "pt_x", "pt_y", "hb_x", "hb_y", "ht_x", "ht_y", "thread_x"):
            d[k] = float(r[k]) if r.get(k) not in (None, "") else None
        rows.append(d)
    return rows


def reduce(rows, px_per_mm):
    """Per loaded row: force (N), thread position x (mm from the pointer base), section rotation dphi (rad),
    pointer-base deflection dz (mm, up +). Plus the rest geometry from the unloaded rows."""
    ref = [i for i, r in enumerate(rows) if r["load"] == "NONE"]
    if not ref:
        raise SystemExit("need at least one row with load = none")

    def geom(r):
        return dict(ap=ang(r["pb_x"], r["pb_y"], r["pt_x"], r["pt_y"]),
                    ah=ang(r["hb_x"], r["hb_y"], r["ht_x"], r["ht_y"]) if r["hb_x"] is not None else 0.0,
                    zb=-r["pb_y"] / px_per_mm, zh=-r["hb_y"] / px_per_mm if r["hb_y"] is not None else 0.0,
                    xb=r["pb_x"] / px_per_mm)

    g = [geom(r) for r in rows]
    out = []
    for i, r in enumerate(rows):
        if r["load"] == "NONE":
            continue
        before = [j for j in ref if j < i][-1:]
        after = [j for j in ref if j > i][:1]
        nb = before + after
        g0 = {k: np.mean([g[j][k] for j in nb]) for k in g[i]}
        dphi = (g[i]["ap"] - g0["ap"]) - (g[i]["ah"] - g0["ah"])
        dz = (g[i]["zb"] - g0["zb"]) - (g[i]["zh"] - g0["zh"])
        x = r["thread_x"] / px_per_mm - g0["xb"]
        out.append(dict(photo=r["photo"], load=r["load"], coins=r["coins"], F=r["mass_g"] * G0,
                        x_mm=x, dphi=dphi, dz_mm=dz))
    rest = np.mean([g[j]["ap"] for j in ref])
    return out, rest


def fit(red):
    F = np.array([d["F"] for d in red])
    x = np.array([d["x_mm"] for d in red]) * 1e-3
    y = np.array([d["dphi"] for d in red]) / F                      # rad per N
    A = np.vstack([np.ones_like(x), x]).T
    (a, b), *_ = np.linalg.lstsq(A, y, rcond=None)
    Ct = -b                                                          # rad / (N m)
    x_ea = a / Ct                                                    # m
    res = y - A @ np.array([a, b])
    w_ea = np.array([d["dz_mm"] * 1e-3 for d in red]) + np.array([d["dphi"] for d in red]) * x_ea
    Cb = float(np.mean(-w_ea / F))                                   # m / N, downward deflection under a downward load
    return dict(Ct=float(Ct), x_ea_mm=float(x_ea * 1e3), Cb=Cb, rms_rad_per_N=float(np.sqrt(np.mean(res ** 2))),
                Cb_sd=float(np.std(-w_ea / F)))


def model_Ct(blade, r_load, theta0):
    """Twist at r_load per unit point torque there, still blade (rad / N m)."""
    ip = int(round((r_load - blade.r0) / blade.l))
    K = blade.tors_K(0.0, np.full(blade.ne, theta0))
    f = np.zeros(blade.ne + 1)
    f[ip] = 1.0
    u = np.zeros(blade.ne + 1)
    u[1:] = np.linalg.solve(K[1:, 1:], f[1:])
    return u[ip]


def model_Cb(blade, r_load):
    ip = int(round((r_load - blade.r0) / blade.l))
    f = np.zeros(2 * (blade.ne + 1))
    f[2 * ip] = 1.0
    return blade.flap_solve(blade.EI, np.zeros(blade.ne), f)[2 * ip]


def predict(fitres, r_load, t, rho, repo):
    bemt, kL, kD = ae.load_bemt(repo)
    th0 = bemt.PITCH
    b1 = ae.Blade(bemt, t, rho, load_x=r_load / bemt.R, defl=fitres["Cb"] * G0, kGJ=1.0)
    kGJ = model_Ct(b1, r_load, th0) / fitres["Ct"]
    b = ae.Blade(bemt, t, rho, load_x=r_load / bemt.R, defl=fitres["Cb"] * G0, kGJ=kGJ)
    rpms = [695, 1190, 1592, 2184, 3067]
    rigid = [ae.bemt_sections(bemt, r * math.pi / 30, kL, kD, np.full(len(bemt.X), th0))[2] / G0 for r in rpms]
    rows = [ae.run_case(bemt, kL, kD, b, r, th0) for r in rpms]
    return dict(E_MPa=b.E / 1e6, kGJ=kGJ, GJ_root=float(b.GJ[0]), blade_mass_g=b.mass * 1e3,
                tip_defl_1gf_mm=float(_tip_1gf(b, bemt.R) * 1e3),
                flap_f1_still=float(b.flap_freq(0.0)[0]), tors_f1_still=b.tors_freq(0.0, th0),
                rows=[dict(rpm=r["rpm"], twist_deg=r["tip_twist_deg"], dT_pct=(r["T_gf"] / T0 - 1) * 100)
                      for r, T0 in zip(rows, rigid)])


def _point(b, r):
    ip = int(round((r - b.r0) / b.l))
    f = np.zeros(2 * (b.ne + 1))
    f[2 * ip] = G0
    return f


def _tip_1gf(b, R):
    ip = int(round((0.95 * R - b.r0) / b.l))
    return b.flap_solve(b.EI, np.zeros(b.ne), _point(b, 0.95 * R))[2 * ip]


def report(red, rest, fr, pr, r_load):
    print(f"rest: pointer {math.degrees(rest):.1f} deg from the image x axis -> blade surface "
          f"{abs(math.degrees(rest) - 90):.1f} deg from level (pitch at r = {r_load*1e3:.0f} mm if the pointer is square)")
    print("photo           load coins  x_thread[mm]  dphi[deg]  dz_base[mm]  dphi/F[deg/gf]")
    for d in red:
        print(f"{d['photo']:<15} {d['load']:<4} {d['coins']:>5}  {d['x_mm']:>11.2f}  {math.degrees(d['dphi']):>9.3f}"
              f"  {d['dz_mm']:>11.3f}  {math.degrees(d['dphi'])/(d['F']/G0):>13.3f}")
    print(f"torsional compliance at r = {r_load*1e3:.0f} mm: {fr['Ct']:.3g} rad/(N m)  "
          f"= {math.degrees(fr['Ct'])*G0*1e-3:.3f} deg per (1 gf x 1 mm)")
    print(f"elastic axis {fr['x_ea_mm']:+.2f} mm from the pointer base (+ = right in the photo); "
          f"fit rms {math.degrees(fr['rms_rad_per_N'])*G0:.3f} deg/gf")
    print(f"bending compliance at the elastic axis: {fr['Cb']*G0*1e3:.3f} mm/gf (sd {fr['Cb_sd']*G0*1e3:.3f})")
    if pr:
        print(f"model: E {pr['E_MPa']:.0f} MPa, torsion {pr['kGJ']:.2f} x beam GJ, blade {pr['blade_mass_g']:.2f} g, "
              f"1 gf at 0.95 R -> {pr['tip_defl_1gf_mm']:.2f} mm (earlier test: 0.5 mm), "
              f"still f1 flap {pr['flap_f1_still']:.0f} Hz / torsion {pr['tors_f1_still']:.0f} Hz")
        print("spinning: " + ", ".join(f"{r['rpm']} rpm {r['twist_deg']:+.2f} deg ({r['dT_pct']:+.1f} % thrust)"
                                        for r in pr["rows"]))
        tw = abs(pr["rows"][-1]["twist_deg"])
        verdict = ("< 1 deg: within the balance's thrust uncertainty, FSI not needed for the twin now" if tw < 1 else
                   "1-3 deg: put the elastic twist into the twin's BEMT and refit kL / Re exponent" if tw < 3 else
                   "> 3 deg: FSI CFD on RIKYU is worth it")
        print("verdict at 3067 rpm:", verdict)


def selftest(repo):
    """Synthetic photos of a known blade (t 0.7 mm, torsion 2 x beam, elastic axis +1 mm, hub rocking), 0.5 px noise."""
    rng = np.random.default_rng(1)
    bemt, _, _ = ae.load_bemt(repo)
    t, rho, r_load = 0.7e-3, 1000.0, 0.027
    true = ae.Blade(bemt, t, rho, load_x=0.95, defl=0.5e-3, kGJ=2.0)
    Ct, Cb = model_Ct(true, r_load, bemt.PITCH), model_Cb(true, r_load)
    ppm, x_ea, hub_c = 30.0, 1.0e-3, 0.15                            # px/mm, m, deg of hub rocking per gf*cm
    pb = np.array([2000.0, 1500.0])
    hb = np.array([2050.0, 900.0])
    seq = ["none", ("LE", 2), "none", ("MID", 2), "none", ("TE", 2), "none", ("LE", 1), "none", ("TE", 1), "none"]
    xs = dict(LE=-12.0, MID=0.3, TE=12.5)
    rows, n = [], 0
    for s in seq:
        n += 1
        if s == "none":
            load, coins, xl = "none", 0, None
        else:
            load, coins = s
            xl = xs[load]
        F = coins * COIN_G * G0
        dphi = -Ct * F * ((xl or 0) * 1e-3 - x_ea) if coins else 0.0
        hub = math.radians(hub_c) * (-(F / G0) * (xl or 0) / 10) if coins else 0.0      # hub rocks with the torque
        dz = -Cb * F - dphi * x_ea if coins else 0.0                    # pointer base sits x_ea left of the axis
        a_p = math.radians(90 + 18) + dphi + hub
        a_h = math.radians(90) + hub
        drift = np.array([0.3 * n, 0.1 * n])                            # the phone creeps a little
        p0 = pb + drift + np.array([0, -dz * 1e3 * ppm])
        p1 = p0 + 20 * ppm * np.array([math.cos(a_p), -math.sin(a_p)])
        h0 = hb + drift
        h1 = h0 + 25 * ppm * np.array([math.cos(a_h), -math.sin(a_h)])
        noise = lambda: rng.normal(0, 0.5, 2)                           # noqa: E731
        p0n, p1n, h0n, h1n = p0 + noise(), p1 + noise(), h0 + noise(), h1 + noise()
        rows.append(dict(photo=f"IMG_{n:02d}", load=load.upper(), coins=coins, mass_g=coins * COIN_G, pb_x=p0n[0], pb_y=p0n[1],
                         pt_x=p1n[0], pt_y=p1n[1], hb_x=h0n[0], hb_y=h0n[1], ht_x=h1n[0], ht_y=h1n[1],
                         thread_x=(p0[0] + xl * ppm + rng.normal(0, 1.0)) if xl is not None else None))
    red, rest = reduce(rows, ppm)
    fr = fit(red)
    pr = predict(fr, r_load, t, rho, repo)
    report(red, rest, fr, pr, r_load)
    ok = abs(fr["Ct"] / Ct - 1) < 0.05 and abs(fr["x_ea_mm"] - 1.0) < 0.5 and abs(fr["Cb"] / Cb - 1) < 0.05 \
        and abs(pr["kGJ"] - 2.0) < 0.1
    print(f"selftest: Ct {fr['Ct']/Ct:.3f} x true, x_ea {fr['x_ea_mm']:.2f} mm (true 1.00), Cb {fr['Cb']/Cb:.3f} x true, "
          f"kGJ {pr['kGJ']:.2f} (true 2.00) -> {'OK' if ok else 'FAIL'}")
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv", nargs="?")
    ap.add_argument("--px-per-mm", type=float, help="scale at the pointer, from the 10 mm mark drawn on it")
    ap.add_argument("--r-load-mm", type=float, default=27.0, help="radius of the pointer and the threads")
    ap.add_argument("--t-mm", type=float, default=0.7, help="blade thickness (measured)")
    ap.add_argument("--rho", type=float, default=1000.0, help="blade density kg/m3 (floats in water: ~900-950)")
    ap.add_argument("--repo", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        sys.exit(0 if selftest(a.repo) else 1)
    if not a.csv or not a.px_per_mm:
        ap.error("give the CSV and --px-per-mm (or --selftest)")
    red, rest = reduce(read(a.csv), a.px_per_mm)
    fr = fit(red)
    pr = predict(fr, a.r_load_mm * 1e-3, a.t_mm * 1e-3, a.rho, a.repo)
    report(red, rest, fr, pr, a.r_load_mm * 1e-3)


if __name__ == "__main__":
    main()
