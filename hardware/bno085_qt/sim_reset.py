"""Function check of the stuck-SCL self-reset (the SCL -> SNS network and the TPS3808 logic), with pass criteria that
were fixed before the part values were chosen (CRITERIA).

    python3 sim_reset.py            [--plot: sim_reset.png, needs matplotlib]

Two solvers:
  * main: an event-driven solver in this file. SCL is a list of level changes; while SCL is low the network is linear
    and solved exactly; while it is high the diode makes it nonlinear and it is integrated with RK4 in steps of at
    most 1/20 of the charge time constant. Every clock pulse is computed, so 0.6 us pulses after a 100 ms stretch
    are not stepped over.
  * cross-check: ngspice runs of the cases without short pulses (power-up, single stretch, stuck SCL). The two must
    agree on the trip time and the lowest SNS voltage within 2 %. (ngspice was the main solver first: on
    2026-12-16 it stepped over 18 of 253 short clock pulses after long flat stretches, with any time-step setting
    that ran in reasonable time; the edge count check that found it is kept for the cross-check runs.)

Circuit (design.py values): U2 output (SN74LVC1G17) -> 30 ohm -> node y; y -> R9 -> SNS; y -> D1 -> R10 -> SNS;
C9 SNS -> GND; the TPS3808 SENSE input current and D1's reverse current as constant currents out of SNS.

Models and their sources:
  U2   SN74LVC1G17 (SCES351Y 6.3 / 6.5): VOH >= 2.3 V at IOH -24 mA, VCC 3 V -> output resistance <= 29 ohm (30 used).
       SCL edges are taken as ideal; the Schmitt thresholds against the bus levels are checked in check_board.py.
  D1   1N4148WS (Diodes DS30097 rev 30-2): VF <= 0.715 V at 1 mA and <= 0.855 V at 10 mA -> IS 7.7 nA, N 2.35 (the
       maximum-VF line: the slowest recharge); reverse current <= 25 nA at 20 V (used as a constant 25 nA discharge).
  U3   TPS3808G01 (SBVS050N 6.5 / 6.6): VIT 0.405 V +-2 % (G01 row), VHYS 1.5 % typ / 3 % max, ISENSE +-25 nA,
       td 12 / 20 / 28 ms (CT open), SENSE pulse width 20 us to act, VDD >= 1.7 V for the timing figures.
  R9, R10 1 %; C9 -20 % / +10 % (10 % tolerance plus an assumed 10 % DC-bias loss at 3.3 V for an X7R 0402: not
       from a vendor curve). Supply 3.3 V +-5 % (lab assumption for the Teensy's 3V3), 1 ms ramp at power-up.

I2C timing of the "legitimate traffic" cases: CEVA 1000-3927 v1.17 Fig 6-4 (Fast-mode tHIGH >= 0.6 us,
tLOW >= 1.3 us); the BNO085 stretches SCL "until it has data to send" (CEVA 1000-3927 v1.17, 1.2.2).
"""
import math, os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from design import ohm_of, farad_of

R9, R10, C9 = ohm_of('R9'), ohm_of('R10'), farad_of('C9')
ROUT, IS, NVT = 30.0, 7.7e-9, 2.35 * 0.025852
CORNERS = {
    # fast discharge / slow recharge: hardest for "no false reset" and for the minimum trip time
    'fast': dict(vcc=3.135, r9=R9 * 0.99, r10=R10 * 1.01, c9=C9 * 0.80, isense=25e-9, dleak=25e-9, vit=0.405 * 1.02, hys=0.03, td=28e-3),
    'nom': dict(vcc=3.3, r9=R9, r10=R10, c9=C9, isense=0.0, dleak=0.0, vit=0.405, hys=0.015, td=20e-3),
    # slow discharge: hardest for the maximum trip time
    'slow': dict(vcc=3.465, r9=R9 * 1.01, r10=R10 * 0.99, c9=C9 * 1.10, isense=-25e-9, dleak=0.0, vit=0.405 * 0.98, hys=0.0, td=12e-3),
}
TW, VDD_MIN, T_POWER = 20e-6, 1.7, 1e-3
CRITERIA = {                       # lab thresholds, set before the simulation (README "Validation")
    'trip_min': 0.6, 'trip_max': 1.5,             # s from SCL held low to NRST low
    'release_min': 10e-3, 'release_max': 30e-3,   # s from SCL released to NRST high (reset pulse >= 10 ms)
    'agree': 0.02,                                # main solver vs ngspice
    'i_peak': 24e-3,                              # U2 recommended IOH at VCC 3 V (SCES351Y 6.3)
}


def burst(t0, n, thigh=0.6e-6, tlow=1.3e-6):
    pts, t = [], t0
    for _ in range(n):
        pts += [(t + tlow, 1), (t + tlow + thigh, 0)]
        t += tlow + thigh
    return pts, t


def scenario(name):
    """(duration s, [(time, SCL level)] starting from 1 at t = 0, power-up?)"""
    if name == 'power-up, SCL idle high 3 s':
        return 3.0, [], True
    if name == '400 kHz traffic 50 ms (50 % duty)':
        e, t = [], 0.1
        while t < 0.15 - 1e-12:
            e += [(t, 0), (t + 1.25e-6, 1)]
            t += 2.5e-6
        return 0.4, e, False
    if name == 'repeated 100 ms stretches + 9 clocks, 3 s':
        e, t = [(0.2, 0)], 0.2
        while t < 3.0:
            t += 0.1                               # 100 ms stretch, then one byte of clocks at the Fast-mode minimum tHIGH
            p, t = burst(t, 9)
            e += p
        e.append((t, 1))
        return t + 0.5, e, False
    if name == 'single 500 ms stretch':
        return 1.5, [(0.3, 0), (0.8, 1)], False
    if name == 'SCL stuck low 3 s':
        return 4.0, [(0.5, 0), (3.5, 1)], False
    raise KeyError(name)


SCEN = ['power-up, SCL idle high 3 s', '400 kHz traffic 50 ms (50 % duty)', 'repeated 100 ms stretches + 9 clocks, 3 s',
        'single 500 ms stretch', 'SCL stuck low 3 s']
NGSPICE_SCEN = ['power-up, SCL idle high 3 s', 'single 500 ms stretch', 'SCL stuck low 3 s']


# ------------------------------------------------------------------ main solver
def diode_current(vdrive, r):
    """Diode current with vdrive = NVT ln(1 + Id / IS) + Id r. Reverse (vdrive <= 0): -IS (1 - exp(vdrive / NVT)), the
    same Shockley law ngspice uses, so the fitted IS (7.7 nA, inside the data sheet's 25 nA) also leaks in reverse."""
    if vdrive <= 0:
        return -IS * (1 - math.exp(vdrive / NVT))
    lo, hi = 0.0, vdrive / r
    for _ in range(60):
        m = 0.5 * (lo + hi)
        if NVT * math.log1p(m / IS) + m * r > vdrive:
            hi = m
        else:
            lo = m
    return lo


def deriv(v, vbo, c):
    i_d = diode_current(vbo - v, c['r10'] + ROUT)
    y = vbo - ROUT * i_d
    return (i_d + (y - v) / c['r9'] - c['isense'] - c['dleak']) / c['c9'], i_d


def solve(c, dur, edges, power, dt_out=0.5e-3):
    """Samples (t, SNS, SCL level, VCC) and the peak U2 output current."""
    tau_q = (c['r10'] + ROUT) * c['c9']
    vcc = (lambda t: c['vcc'] * min(1.0, t / T_POWER)) if power else (lambda t: c['vcc'])
    seg = [(0.0, 1)] + list(edges) + [(dur, None)]
    v, out, ipk = 0.0, [], 0.0
    for (t0, lvl), (t1, _) in zip(seg, seg[1:]):
        t = t0
        out.append((t, v, lvl, vcc(t)))
        if lvl == 0:                                   # exact: C dV/dt = -V / R9 - I (diode reverse current IS)
            i = c['isense'] + c['dleak'] + IS
            tau = c['r9'] * c['c9']
            while t < t1:
                h = min(dt_out, t1 - t)
                v = (v + i * c['r9']) * math.exp(-h / tau) - i * c['r9']
                t += h
                out.append((t, v, lvl, vcc(t)))
        else:                                          # RK4, step <= tau_q / 20 while charging, larger when settled
            next_out = t + dt_out
            while t < t1 - 1e-15:
                k1, i1 = deriv(v, vcc(t), c)
                h = tau_q / 20 if abs(k1) * tau_q > 1e-4 else min(dt_out, 50 * tau_q)
                h = min(h, t1 - t)
                if power and t < T_POWER:
                    h = min(h, T_POWER / 200)
                k2, _ = deriv(v + 0.5 * h * k1, vcc(t + 0.5 * h), c)
                k3, _ = deriv(v + 0.5 * h * k2, vcc(t + 0.5 * h), c)
                k4, _ = deriv(v + h * k3, vcc(t + h), c)
                v += h / 6 * (k1 + 2 * k2 + 2 * k3 + k4)
                ipk = max(ipk, i1)
                t += h
                if t >= next_out or t >= t1 - 1e-15:
                    out.append((t, v, lvl, vcc(t)))
                    next_out = t + dt_out
    return out, ipk


def tps3808(c, samples, power):
    """NRST (1 = run) at each sample from the TPS3808 rules (module docstring)."""
    nrst, asserted, low_since, release_at = [], power, None, None
    vit, vhi, td = c['vit'], c['vit'] * (1 + c['hys']), c['td']
    for t, s, _l, v in samples:
        if v < VDD_MIN:
            asserted, release_at, low_since = True, None, None
        else:
            if s < vit:
                low_since = t if low_since is None else low_since
                if t - low_since >= TW:
                    asserted, release_at = True, None
            else:
                low_since = None
            if asserted and s > vhi:
                release_at = t + td if release_at is None else release_at
                if t >= release_at:
                    asserted, release_at = False, None
            elif asserted:
                release_at = None
        nrst.append(0 if asserted else 1)
    return nrst


def changes(t, x):
    return [(t[i], x[i]) for i in range(1, len(x)) if x[i] != x[i - 1]]


def judge(name, c, t, sns, nrst):
    e = changes(t, nrst)
    smin = min(s for ti, s in zip(t, sns) if ti > 0.05)
    trip = None
    if name.startswith('power-up'):
        ok = len(e) == 1 and e[0][1] == 1 and T_POWER < e[0][0] < T_POWER + CRITERIA['release_max'] + 5e-3
        det = (f'NRST high at {e[0][0] * 1e3:.1f} ms' if e else 'never released') + f', {len(e)} change(s)'
    elif name.startswith('SCL stuck'):
        lo = [x for x in e if x[1] == 0]; hi = [x for x in e if x[1] == 1]
        trip = lo[0][0] - 0.5 if lo else None
        rel = hi[0][0] - 3.5 if hi else None
        ok = (trip is not None and rel is not None and len(e) == 2 and CRITERIA['trip_min'] <= trip <= CRITERIA['trip_max']
              and CRITERIA['release_min'] <= rel <= CRITERIA['release_max'])
        det = f'trip {trip:.3f} s, NRST high {rel * 1e3:.1f} ms after SCL high' if trip and rel else f'changes {e[:4]}'
    else:
        ok = not e
        det = f'no reset, SNS min {smin:.2f} V (VIT {c["vit"]:.3f} V)' if ok else f'false reset at {e[0][0]:.3f} s'
    return ok, det, trip, smin


# ------------------------------------------------------------------ ngspice cross-check
def ngspice(c, dur, edges, power):
    v = c['vcc']
    pwl = ['0 0', f'{T_POWER:.9g} {v}'] if power else [f'0 {v}']
    lvl = 1
    for t, x in edges:
        pwl += [f'{t - 5e-9:.12g} {v * lvl}', f'{t:.12g} {v * x}']
        lvl = x
    pwl.append(f'{dur:.9g} {v * lvl}')
    vcc = f'PWL(0 0 {T_POWER} {v})' if power else f'DC {v}'
    cir = '\n'.join(['* stuck-SCL self-reset', f'VCC vcc 0 {vcc}', 'VU bo 0 PWL(' + ' '.join(pwl) + ')', f'RU bo y {ROUT}',
                     'D1 y dk DMOD', f'R10 dk sns {c["r10"]}', f'R9 y sns {c["r9"]}', f'C9 sns 0 {c["c9"]}',
                     f'ISEN sns 0 DC {c["isense"]}', f'ILK sns y DC {c["dleak"]}',
                     f'.model DMOD D(IS={IS} N=2.35)', '.options method=gear reltol=1e-4',
                     f'.tran 1u {dur} 0 200u uic', '.ic v(sns)=0',
                     '.control', 'run', 'wrdata OUT v(sns) v(vcc) v(bo)', '.endc', '.end'])
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, 'o.txt')
        open(os.path.join(d, 'c.cir'), 'w').write(cir.replace('OUT', out))
        subprocess.run(['ngspice', '-b', os.path.join(d, 'c.cir')], check=True, capture_output=True, timeout=900)
        rows = [list(map(float, l.split())) for l in open(out) if l.strip()]
    samples = [(r[0], r[1], 1 if r[5] > r[3] / 2 else 0, r[3]) for r in rows]
    want = sum(1 for _t, x in edges if x == 1)
    got = sum(1 for a, b in zip(samples, samples[1:]) if b[2] == 1 and a[2] == 0)
    return samples, got == want


def evaluate():
    res, traces, ipk_res = [], {}, None
    for name in SCEN:
        dur, edges, power = scenario(name)
        for cn, c in CORNERS.items():
            s, ipk = solve(c, dur, edges, power)
            t = [x[0] for x in s]; sns = [x[1] for x in s]
            nrst = tps3808(c, s, power)
            traces[(name, cn)] = (t, sns, [x[2] for x in s], nrst)
            ok, det, trip, smin = judge(name, c, t, sns, nrst)
            res.append((name, cn, ok, det))
            if name in NGSPICE_SCEN:
                ss, complete = ngspice(c, dur, edges, power)
                tn = [x[0] for x in ss]; nn = tps3808(c, ss, power)
                _ok, _d, trip_n, smin_n = judge(name, c, tn, [x[1] for x in ss], nn)
                if trip is not None and trip_n is not None:
                    d = abs(trip - trip_n) / trip_n
                    what = f'trip {trip:.3f} / {trip_n:.3f} s'
                else:
                    d = abs(smin - smin_n) / max(abs(smin_n), 1e-3)
                    what = f'SNS min {smin:.3f} / {smin_n:.3f} V'
                res.append((f'  ngspice agrees: {name}', cn, complete and d <= CRITERIA['agree'], f'{what} ({d * 100:.1f} %)'))
            if cn == 'slow':
                ipk_res = max(ipk_res or 0.0, ipk)
    return res, traces, ipk_res


def plot(traces):
    try:
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
    except ImportError:
        print('matplotlib missing: no sim_reset.png')
        return
    fig, axs = plt.subplots(2, 1, figsize=(9, 5.5))
    for ax, name in zip(axs, ['SCL stuck low 3 s', 'repeated 100 ms stretches + 9 clocks, 3 s']):
        for cn, col in (('fast', '#c0392b'), ('nom', '#222222'), ('slow', '#2471a3')):
            t, sns, scl, nrst = traces[(name, cn)]
            ax.plot(t, sns, color=col, lw=1, label=f'SNS ({cn} corner)')
            ax.step(t, [3.6 + 0.3 * n for n in nrst], where='post', color=col, lw=1, ls='--')
        t, sns, scl, nrst = traces[(name, 'nom')]
        ax.step(t, [-0.5 + 0.3 * s for s in scl], where='post', color='#7f8c8d', lw=0.8, label='SCL (level)')
        ax.axhline(0.405, color='#e67e22', lw=0.8, ls=':', label='VIT 0.405 V')
        ax.set_title(name, fontsize=10); ax.set_ylabel('V'); ax.set_xlabel('s')
        ax.text(0.01, 3.95, 'NRST (dashed, high = run)', fontsize=8, transform=ax.get_yaxis_transform())
        ax.legend(fontsize=7, loc='center right')
    fig.tight_layout()
    fig.savefig(os.path.join(HERE, 'sim_reset.png'), dpi=120)


def main():
    res, traces, ipk = evaluate()
    bound = CORNERS['slow']['vcc'] / CORNERS['slow']['r10']        # VF = 0, output resistance 0: an upper bound
    res.append(('U2 output current <= 24 mA (bound VCC / R10)', 'slow', bound <= CRITERIA['i_peak'],
                f'bound {bound * 1e3:.1f} mA, simulated peak {ipk * 1e3:.1f} mA'))
    w = max(len(r[0]) for r in res)
    fails = 0
    for name, cn, ok, det in res:
        fails += not ok
        print(f'{"PASS" if ok else "FAIL"}  {name:<{w}}  {cn:<4}  {det}')
    print(f'\n{len(res) - fails}/{len(res)} passed')
    if '--plot' in sys.argv:
        plot(traces)
    return fails


if __name__ == '__main__':
    sys.exit(1 if main() else 0)
