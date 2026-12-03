#!/usr/bin/env python3
"""aeroelastic_estimate.py — how much does the toy propeller deform while it spins, and does it matter for thrust?

Order-of-magnitude check before any CFD-FSI on RIKYU. One blade is a cantilever beam clamped at the hub
(r = 0.345 R .. R, chord from bemt.CHORD, uniform plate thickness t). Its stiffness is calibrated from the bench test
"1 gf at the tip -> 0.5 mm" and its loads come from the twin's hover BEMT (twin/bemt.py, params.json fit).

  flap     Euler-Bernoulli FE beam + centrifugal (geometric) stiffening N(r) w'' ; load = BEMT thrust per span
  torsion  Saint-Venant FE (GJ = G c t^3/3 (1 - 0.63 t/c)), loads = centrifugal twisting moment (tennis-racket,
           pulls the pitch towards 0) and the flat plate's aerodynamic moment (lift at c/4, elastic axis at c/2,
           nose up); the propeller moment w^2 I cos 2theta adds stiffness
  aero     BEMT with the twisted pitch theta(r) = 18 deg + dtheta(r), iterated to a fixed point (weak coupling)

Low aspect ratio (span 21 mm ~ chord 25 mm) makes beam torsion too soft (no warping restraint), so torsion is also
shown with a stiffness factor; the real value needs a measurement or a plate FEM.

Usage: python aeroelastic_estimate.py [--repo ..] [--out fsi_estimate.json]
"""
import argparse
import json
import math
import os
import sys

import numpy as np

G0 = 9.80665e-3                                     # N per gf


def load_bemt(repo):
    sys.path.insert(0, os.path.join(repo, "twin"))
    import bemt                                      # the twin's own BEMT (polar, chord table)
    P = json.load(open(os.path.join(repo, "twin", "params.json")))["aero"]
    bemt.KL_M = P["kL_m"]
    return bemt, P["kL"], P["kD"]


def bemt_sections(bemt, w, kL, kD, theta):
    """Hover BEMT per station with a pitch per station theta[i] (rad). Returns per-blade loads per unit span."""
    R, HUB, B, NU, RHO = bemt.R, bemt.HUB, bemt.B, bemt.NU, bemt.RHO
    dTdr, dLdr, T = [], [], 0.0
    for x, c, th in zip(bemt.X, bemt.C, theta):
        r, Ut = x * R, w * x * R

        def f(phi):
            s = math.sin(phi)
            F = (2 / math.pi) * math.acos(math.exp(-B / 2 * (1 - x) / (x * s))) * \
                (2 / math.pi) * math.acos(math.exp(-B / 2 * (x - HUB) / (x * s)))
            U2 = Ut * Ut / math.cos(phi) ** 2
            cl, cd = bemt.polar(th - phi, math.sqrt(U2) * c / NU, kL, kD)
            return 4 * math.pi * r * F * (Ut * math.tan(phi)) ** 2 - 0.5 * U2 * B * c * (cl * math.cos(phi) - cd * s)

        phi = bemt.brentq(f, 1e-5, th + 0.2)
        U2 = Ut * Ut / math.cos(phi) ** 2
        cl, cd = bemt.polar(th - phi, math.sqrt(U2) * c / NU, kL, kD)
        q = 0.5 * RHO * U2 * c                        # per blade, per unit span
        dTdr.append(q * (cl * math.cos(phi) - cd * math.sin(phi)))
        dLdr.append(q * cl)
        T += B * dTdr[-1] * R * bemt.DX
    return np.array(dTdr), np.array(dLdr), T


class Blade:
    def __init__(self, bemt, t, rho_m, nu=0.35, load_x=0.95, defl=0.5e-3, kGJ=1.0, ne=60):
        R, HUB = bemt.R, bemt.HUB
        self.R, self.r0, self.L = R, HUB * R, (1 - HUB) * R
        self.ne, self.l = ne, (1 - HUB) * R / ne
        self.s = np.linspace(0, self.L, ne + 1)                     # nodes from the root
        sm = 0.5 * (self.s[1:] + self.s[:-1])
        self.xm = (self.r0 + sm) / R                                 # element mid r/R
        cmin = 0.15 * 2 * 0.46 * R                                   # keep the tip element finite
        self.c = np.maximum(2 * np.interp(self.xm, *zip(*bemt.CHORD)) * R, cmin)
        self.t, self.rho_m = t, rho_m
        self.m = rho_m * self.c * t                                  # kg/m
        self.Ic = rho_m * t * self.c ** 3 / 12                       # chordwise mass moment per span, kg m
        # E from the bench test: unit-E compliance at the load point
        self.EI1 = self.c * t ** 3 / 12
        self.GJ1 = self.c * t ** 3 / 3 * (1 - 0.63 * t / self.c) / (2 * (1 + nu))
        ip = int(round((load_x * R - self.r0) / self.l))
        self.ip = ip
        f = np.zeros(2 * (ne + 1)); f[2 * ip] = G0
        w = self.flap_solve(self.EI1, np.zeros(ne), f)               # deflection with E = 1 Pa
        self.E = w[2 * ip] / defl
        self.EI, self.GJ = self.E * self.EI1, kGJ * self.E * self.GJ1
        self.mass = self.m.sum() * self.l

    # --- flap -------------------------------------------------------------------------------------
    def flap_K(self, EI, N):
        n, l = self.ne, self.l
        K = np.zeros((2 * (n + 1),) * 2)
        for e in range(n):
            ke = EI[e] / l ** 3 * np.array([[12, 6 * l, -12, 6 * l], [6 * l, 4 * l * l, -6 * l, 2 * l * l],
                                            [-12, -6 * l, 12, -6 * l], [6 * l, 2 * l * l, -6 * l, 4 * l * l]])
            kg = N[e] / (30 * l) * np.array([[36, 3 * l, -36, 3 * l], [3 * l, 4 * l * l, -3 * l, -l * l],
                                             [-36, -3 * l, 36, -3 * l], [3 * l, -l * l, -3 * l, 4 * l * l]])
            i = slice(2 * e, 2 * e + 4)
            K[i, i] += ke + kg
        return K

    def flap_M(self):
        n, l = self.ne, self.l
        M = np.zeros((2 * (n + 1),) * 2)
        for e in range(n):
            me = self.m[e] * l / 420 * np.array([[156, 22 * l, 54, -13 * l], [22 * l, 4 * l * l, 13 * l, -3 * l * l],
                                                 [54, 13 * l, 156, -22 * l], [-13 * l, -3 * l * l, -22 * l, 4 * l * l]])
            i = slice(2 * e, 2 * e + 4)
            M[i, i] += me
        return M

    def tension(self, w):
        """Centrifugal tension at each element middle, N."""
        r = self.r0 + 0.5 * (self.s[1:] + self.s[:-1])
        dF = self.m * self.l * w * w * r                             # per element
        return np.cumsum(dF[::-1])[::-1] - 0.5 * dF

    def flap_solve(self, EI, N, f):
        K = self.flap_K(EI, N)
        free = np.arange(2, K.shape[0])                               # clamped root
        u = np.zeros(K.shape[0])
        u[free] = np.linalg.solve(K[np.ix_(free, free)], f[free])
        return u

    def flap_load(self, q):
        n, l = self.ne, self.l
        f = np.zeros(2 * (n + 1))
        for e in range(n):
            f[2 * e:2 * e + 4] += q[e] * np.array([l / 2, l * l / 12, l / 2, -l * l / 12])
        return f

    def flap_freq(self, w):
        from scipy.linalg import eigh
        K, M = self.flap_K(self.EI, self.tension(w)), self.flap_M()
        free = np.arange(2, K.shape[0])
        ev = eigh(K[np.ix_(free, free)], M[np.ix_(free, free)], eigvals_only=True)
        return np.sqrt(ev[:2]) / (2 * math.pi)

    # --- torsion ----------------------------------------------------------------------------------
    def tors_K(self, w, theta):
        n, l = self.ne, self.l
        K = np.zeros((n + 1,) * 2)
        N = self.tension(w) if w else np.zeros(n)
        for e in range(n):
            kp = w * w * self.Ic[e] * math.cos(2 * theta[e])          # propeller moment (adds stiffness)
            gj = self.GJ[e] + N[e] * (self.c[e] ** 2 + self.t ** 2) / 12   # + tension-torsion (trapeze) stiffening
            K[e:e + 2, e:e + 2] += gj / l * np.array([[1, -1], [-1, 1]]) + kp * l / 6 * np.array([[2, 1], [1, 2]])
        return K

    def tors_solve(self, w, theta, mt):
        K = self.tors_K(w, theta)
        f = np.zeros(self.ne + 1)
        for e in range(self.ne):
            f[e:e + 2] += mt[e] * self.l / 2
        u = np.zeros(self.ne + 1)
        u[1:] = np.linalg.solve(K[1:, 1:], f[1:])
        return u

    def tors_freq(self, w, theta0):
        from scipy.linalg import eigh
        K = self.tors_K(w, np.full(self.ne, theta0))
        M = np.zeros_like(K)
        for e in range(self.ne):
            M[e:e + 2, e:e + 2] += self.Ic[e] * self.l / 6 * np.array([[2, 1], [1, 2]])
        return math.sqrt(eigh(K[1:, 1:], M[1:, 1:], eigvals_only=True)[0]) / (2 * math.pi)


def run_case(bemt, kL, kD, blade, rpm, theta0, coupled=True, it=30, nodal=False):
    w = rpm * math.pi / 30
    xs = bemt.X
    dth = np.zeros(blade.ne)                                         # twist at element middles
    for _ in range(it if coupled else 1):
        th_st = theta0 + np.interp(xs, blade.xm, dth)
        dT, dL, T = bemt_sections(bemt, w, kL, kD, th_st)
        q = np.interp(blade.xm, xs, dT)
        mt_aero = np.interp(blade.xm, xs, dL) * blade.c / 4         # nose up
        theta = theta0 + dth
        mt_ctm = -w * w * blade.Ic * math.sin(theta0) * math.cos(theta0)   # towards flat pitch (moment at theta0)
        phi = blade.tors_solve(w, theta, mt_aero + mt_ctm)
        new = 0.5 * (phi[1:] + phi[:-1])
        if np.max(np.abs(new - dth)) < 1e-7:
            dth = new
            break
        dth = 0.5 * dth + 0.5 * new                                  # under-relaxed fixed point
    uf = blade.flap_solve(blade.EI, blade.tension(w), blade.flap_load(q))
    un = blade.flap_solve(blade.EI, np.zeros(blade.ne), blade.flap_load(q))
    ip = blade.ip
    extra = dict(nodal=dict(w=uf[0::2], w_nocf=un[0::2], phi=phi)) if nodal else {}
    return dict(extra, rpm=rpm, T_gf=T / G0, tip_twist_deg=math.degrees(dth[int(0.9 * blade.ne)]),
                mean_twist_deg=math.degrees(np.average(dth, weights=q * (blade.r0 + blade.s[:-1]))),
                flap_tip_mm=uf[2 * ip] * 1e3, flap_tip_nonrot_mm=un[2 * ip] * 1e3,
                coning_deg=math.degrees(uf[2 * ip] / (blade.s[ip])),
                ctm_uNm=float(np.sum(-w * w * blade.Ic * math.sin(theta0) * math.cos(theta0)) * blade.l * 1e6),
                aero_moment_uNm=float(np.sum(np.interp(blade.xm, xs, dL) * blade.c / 4) * blade.l * 1e6),
                tension_root_N=float(blade.tension(w)[0]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "fsi_estimate.json"))
    a = ap.parse_args()
    bemt, kL, kD = load_bemt(a.repo)
    theta0 = bemt.PITCH
    rpms = [695, 1190, 1592, 2184, 3067]
    rigid = [bemt_sections(bemt, r * math.pi / 30, kL, kD, np.full(len(bemt.X), theta0))[2] / G0 for r in rpms]
    out = dict(rigid_T_gf=dict(zip(rpms, rigid)), cases=[])
    print("rigid BEMT thrust (gf):", ", ".join(f"{r}:{T:.3f}" for r, T in zip(rpms, rigid)))
    for t in (0.5e-3, 0.7e-3, 0.9e-3):
        for kGJ in (1.0, 3.0):
            b = Blade(bemt, t, 1000.0, kGJ=kGJ)
            rows = [run_case(bemt, kL, kD, b, r, theta0) for r in rpms]
            Tel = [x["T_gf"] for x in rows]
            ex_r = np.polyfit(np.log(rpms[1:]), np.log(rigid[1:]), 1)[0]
            ex_e = np.polyfit(np.log(rpms[1:]), np.log(Tel[1:]), 1)[0]
            fr = b.flap_freq(3067 * math.pi / 30)
            case = dict(t_mm=t * 1e3, kGJ=kGJ, E_MPa=b.E / 1e6, blade_mass_g=b.mass * 1e3,
                        flap_f1_nonrot_Hz=float(b.flap_freq(0.0)[0]), flap_f1_3067_Hz=float(fr[0]),
                        flap_f2_3067_Hz=float(fr[1]),
                        tors_f1_nonrot_Hz=b.tors_freq(0.0, theta0), tors_f1_3067_Hz=b.tors_freq(3067 * math.pi / 30, theta0),
                        thrust_exponent_rigid=float(ex_r), thrust_exponent_elastic=float(ex_e), rows=rows)
            out["cases"].append(case)
            r = rows[-1]
            print(f"t={t*1e3:.1f} mm kGJ={kGJ:.0f}: E={b.E/1e6:6.0f} MPa, blade {b.mass*1e3:.2f} g, flap f1 "
                  f"{case['flap_f1_nonrot_Hz']:.0f} Hz (still) -> {fr[0]:.0f} Hz @3067 rpm (1P 51 Hz), tors f1 "
                  f"{case['tors_f1_nonrot_Hz']:.0f}->{case['tors_f1_3067_Hz']:.0f} Hz | @3067: flap tip "
                  f"{r['flap_tip_mm']:.3f} mm (no CF {r['flap_tip_nonrot_mm']:.3f}), coning {r['coning_deg']:.2f} deg, "
                  f"tip twist {r['tip_twist_deg']:+.2f} deg, T {r['T_gf']:.3f} gf ({(r['T_gf']/rigid[-1]-1)*100:+.1f} %), "
                  f"exponent {ex_r:.2f}->{ex_e:.2f}")
            print("      dT/T by rpm: " + ", ".join(f"{x['rpm']}:{(x['T_gf']/T0-1)*100:+.1f}%" for x, T0 in zip(rows, rigid))
                  + f" | CTM {r['ctm_uNm']:.0f} uNm, aero moment {r['aero_moment_uNm']:.0f} uNm, root tension {r['tension_root_N']:.2f} N")
    json.dump(out, open(a.out, "w"), indent=1)
    print("wrote", a.out)


if __name__ == "__main__":
    main()
