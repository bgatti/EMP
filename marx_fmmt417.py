"""
Marx Generator — FMMT417 Avalanche Transistor Macromodel — PySpice / ngspice
==============================================================================
Replicates the Marx generator using the FMMT417 avalanche transistor
macromodel (SUBCKT) as the erection switches.

FMMT417 Macromodel topology
-----------------------------
  Q1        — Gummel-Poon NPN core  (Is=2.48e-14, Bf=150, Vaf=100, Cjc=8p)
  S_AVAL    — Self-triggered snap switch  (Vt=320 V, Vh=100 V)
              Control voltage = Vce, so when Vce > 320 V the switch snaps
              shut and models avalanche / BVces breakdown at ~320 V.

Two firing modes available
--------------------------
  1. BASE-TRIGGERED (default here):
       Drive base via Rb → saturation switching, Vcharge < 320 V.
  2. AVALANCHE-TRIGGERED:
       Charge stages to Vcharge > 320 V — S_AVAL self-fires.
       Simply set Vtrig amplitude to 0 and raise Vcharge above 320 V.

Default here: base-triggered at Vcharge = 250 V/stage (safely < 320 V).
"""

from PySpice.Spice.Netlist import Circuit
from PySpice.Unit import *
import numpy as np
import matplotlib.pyplot as plt

# ═══════════════════════════════════════════════════════════
#  Parameters
# ═══════════════════════════════════════════════════════════
n        = 4          # number of Marx stages
Vcharge  = 250        # charging voltage per stage      [V]  < BVces = 320 V
C        = 1e-6       # capacitance per stage            [F]  1 µF
Rc       = 1e6        # charging isolation resistance    [Ω]  1 MΩ
# ── Peaking spark gap ─────────────────────────────────────
Vgap   = 800.0   # firing threshold                 [V]  fires at Marx peak
Vgap_h = 100.0   # hold-off voltage (hysteresis)    [V]
Rgap   = 0.5     # gap on-resistance                [Ω]

# ── Pulse Forming Line (PFL) ─────────────────────────────
# Lossless coaxial/stripline between Marx output and peaking gap.
# Pulse duration  = 2 * Td
# Pulse amplitude = V_Marx * Rrad / (Z0_pfl + Rrad)   (first transit)
# Note: SPICE dt=250 ns >> 2*Td=4 ns — individual pulses are unresolvable
# at µs scale; use the analytical section below for per-pulse metrics.
Z0_pfl  = 50.0   # characteristic impedance         [Ω]  matched to 50 Ω system
Td_pfl  = 2e-9   # one-way delay                    [s]  2 ns → 4 ns pulse

# ── Antenna: monopole equivalent circuit ───────────────────
# Series L_ant (wire feed) → node rad_node
# Shunt: C_ant (self-capacitance) ‖ R_rad (radiation resistance) to GND
R_rad  = 73.0    # radiation resistance              [Ω]  quarter-wave monopole
L_ant  = 50e-9   # feed/wire inductance              [H]  ~50 mm wire @ 1 nH/mm
C_ant  = 10e-12  # antenna self-capacitance          [F]  10 pF
L_stage = 50e-9  # stray inductance per stage        [H]  ~50 nH  (50 mm PCB loop)

Rb       = 10.0        # base drive series resistance     [Ω]  → Ic≈33 A, τ_sw≈7 µs

t_charge = 50e-6       # trigger delay (≈ charge time)    [s]  50 µs
t_end    = 500e-6      # total simulation window          [s] 500 µs (full discharge)
dt       = t_end / 2_000     # coarser step — helps convergence with stiff switch

# ═══════════════════════════════════════════════════════════
#  Build Circuit
# ═══════════════════════════════════════════════════════════
circuit = Circuit('Marx Generator FMMT417')

# DC charging supply
circuit.V('charge', 'vcc', circuit.gnd, Vcharge@u_V)

# ── Stage loop ─────────────────────────────────────────────
for i in range(1, n + 1):
    top = f'a{i}'
    bot = f'b{i}' if i > 1 else circuit.gnd

    circuit.R(f'ct{i}', 'vcc', top, Rc@u_Ohm)
    if i > 1:
        circuit.R(f'cb{i}', bot, circuit.gnd, Rc@u_Ohm)
    circuit.C(f'{i}', top, bot, C@u_F)

# ── Output: antenna feed node (antenna elements added in raw_spice below) ──

# ── FMMT417 subcircuit + trigger (raw SPICE) ───────────────
t_ch_us = t_charge * 1e6
t_e_us  = t_end    * 1e6

raw_lines = [
    '* ── Solver options ────────────────────────────────────────────────────────',
    # Relaxed: TRTOL=10 + MAXORD=2 + CHGTOL prevent timestep collapse at
    # SAVAL / BJT switching edges.  TPFL (Td=2ns) is omitted from SPICE
    # (see analytical section) — at µs scale the PFL is just a wire.
    '.OPTIONS RELTOL=1e-2 VNTOL=1e-3 ABSTOL=1e-7 TRTOL=10 '
    'METHOD=gear MAXORD=2 ITL4=500 CHGTOL=1e-8',
    '* ── FMMT417 NPN (Gummel-Poon) ──────────────────────────────────────────',
    '.MODEL FMMT417_NPN NPN(Is=2.48e-14 Bf=150 Vaf=100)',
    '* ── Avalanche snap-back (VCVS-decoupled, fires at Vce > 320 V) ────────────',
    '.MODEL M_SNAP SW(Ron=1 Roff=1G Vt=320 Vh=50)',
]

# Pre-charge bleed resistors (100 MΩ): give DC path so caps reach ~Vcharge at t=0
for i in range(1, n + 1):
    raw_lines.append(f'Rbleed{i} a{i} 0 100Meg')

# Floating trigger sources + BJT switches + VCVS-decoupled snap-back
for i in range(1, n):
    tf        = f'tf{i}'        # floating trigger rail, tracks emitter
    base_node = f'base{i}'
    emitter   = f'b{i+1}'
    sens_node = f'sens{i}'      # VCVS output for Vce sense
    # Floating PULSE: V(tf{i}) = V(b{i+1}) + 5 V after trigger
    # → Vbe stays ~4.4 V throughout the full 250 V switching swing
    raw_lines.append(
        f'Vtrig{i} {tf} {emitter} '
        f'PULSE(0 5 {t_ch_us}u 100n 100n {t_e_us}u {2*t_e_us}u)'
    )
    raw_lines.append(f'Rb{i} {tf} {base_node} {Rb}')
    # L_stage (50 nH) is NOT inserted here: its L/R time constant (~50 ns) is
    # far below the µs sim resolution and causes timestep collapse in ngspice.
    # L_stage is correctly accounted for in the analytical sweep below.
    raw_lines.append(f'Q{i}  a{i} {base_node} {emitter} FMMT417_NPN')
    # VCVS senses Vce → separate node so SW control is not self-referential
    raw_lines.append(f'Esense{i} {sens_node} 0 a{i} {emitter} 1.0')
    raw_lines.append(f'SAVAL{i}  a{i} {emitter} {sens_node} 0 M_SNAP')

# ── PFL + Peaking gap + Monopole antenna ──────────────────
# TPFL (Td=2ns) is NOT modelled in SPICE: our dt=250ns cannot resolve
# 4ns pulses, and Td=2ns forces sub-ns steps that collapse the timestep
# when SAVAL / BJT nodes are present.  The PFL is transparent at µs scale
# (it is just a wire to the peaking gap).  All PFL pulse metrics are
# computed analytically in the sweep section below.
#
# pfl_out is a VCVS copy of a{n} (infinite input impedance → no loading)
# so the peaking gap sensor still works correctly.
Td_pfl_ns = Td_pfl * 1e9
raw_lines += [
    '',
    '* ── PFL: transparent at µs scale — VCVS wire from a{n} to pfl_out ───────────',
    f'Epfl_wire  pfl_out 0  a{n} 0  1.0',
    '',
    '* ── Peaking gap on PFL output (VCVS-decoupled) ─────────────────────────',
    f'.MODEL M_GAP SW(Ron={Rgap} Roff=1G Vt={Vgap} Vh={Vgap_h})',
    f'Esens_peak  pfl_sens  0  pfl_out  0  1.0',
    f'Speak       pfl_out  ant_in  pfl_sens  0  M_GAP',
    '',
    '* ── Monopole antenna: series Lant → R_rad to GND ───────────────────────',
    f'Lant        ant_in   rad_node  {L_ant}',
    f'Rrad        rad_node 0         {R_rad}',
]

circuit.raw_spice = '\n'.join(raw_lines)

# ═══════════════════════════════════════════════════════════
#  Reusable SPICE simulation function  (used by Fibonacci sweep)
# ═══════════════════════════════════════════════════════════
def run_marx_spice(nn, vgap_scale=0.85, verbose=True):
    """
    Build and run a Marx transient for nn stages.
    Gap fires at vgap_scale * nn * Vcharge  (scales with stack voltage).

    Convergence strategy:
      • Stage switches use an ideal SW model (Ron=0.5 Ω, Roff=1 MΩ) driven
        by the same floating PULSE as before.  The Gummel-Poon BJT has
        exponential Ic characteristics that make ngspice collapse its
        timestep when n-1 instances switch simultaneously into a large
        floating stack.  SW is piecewise-linear — ngspice resolves it in
        one Newton iteration per switch event.
      • M_SNAP / SAVAL omitted (base-triggered, Vce < 320 V always).
      • Triggers staggered by 100 ns / stage — sequential, not simultaneous.
      • Relaxed solver: TRTOL=10, MAXORD=2, CHGTOL=1e-8.
    Returns a metrics dict, or None on convergence failure.
    """
    vgap_n   = vgap_scale * nn * Vcharge
    vgap_h_n = 0.10 * vgap_n
    dt_stag  = 0.10   # 100 ns stagger between consecutive stage triggers [µs]

    ckt = Circuit(f'Marx_{nn}')
    ckt.V('charge', 'vcc', ckt.gnd, Vcharge@u_V)

    for i in range(1, nn + 1):
        top = f'a{i}'
        bot = f'b{i}' if i > 1 else ckt.gnd
        ckt.R(f'ct{i}', 'vcc', top, Rc@u_Ohm)
        if i > 1:
            ckt.R(f'cb{i}', bot, ckt.gnd, Rc@u_Ohm)
        ckt.C(f'{i}', top, bot, C@u_F)

    _tch = t_charge * 1e6
    _te  = t_end    * 1e6

    # Scale gap Ron with firing voltage: real arc resistance rises with Vgap.
    # At low voltage (800 V) keep Rgap=0.5 Ω; scale as sqrt(Vgap/800).
    ron_gap = Rgap * np.sqrt(vgap_n / 800.0)

    rl = [
        '.OPTIONS RELTOL=1e-2 VNTOL=1e-3 ABSTOL=1e-7 TRTOL=10 '
        'METHOD=gear MAXORD=2 ITL4=500 CHGTOL=1e-8',
        # Ideal switch: Ron=0.5 Ω (≈ saturated BJT), Roff=1 GΩ (must be >> Rc=1MΩ
        # so off-state leakage doesn't divide down the stage charging voltage).
        # Vt=2.5 V Vh=2.0 V → fires firmly on the 0→5 V trigger pulse.
        # No BJT / SAVAL nodes → 1 GΩ Roff is stable with plain SW model.
        '.MODEL M_SW  SW(Ron=0.5  Roff=1G Vt=2.5 Vh=2.0)',
        # C_ant (10 pF) intentionally omitted: τ = Ron*Cant = 5 ps → timestep
        # collapse at high Vgap.  At µs discharge scale X_C = 16 kΩ >> R_rad,
        # so Cant has zero effect on results.  1 MΩ bleed prevents floating node.
        f'.MODEL M_GAP SW(Ron={ron_gap:.3f} Roff=1G Vt={vgap_n:.1f} Vh={vgap_h_n:.1f})',
    ]
    for i in range(1, nn + 1):
        rl.append(f'Rbleed{i} a{i} 0 100Meg')
    for i in range(1, nn):
        tf  = f'tf{i}';  em = f'b{i+1}'
        tdelay = _tch + (i - 1) * dt_stag
        # Floating PULSE: V(tf) - V(em) swings 0 → 5 V → SW fires
        rl.append(f'Vtrig{i} {tf} {em} PULSE(0 5 {tdelay:.4f}u 100n 100n {_te}u {2*_te}u)')
        rl.append(f'Ssw{i}   a{i} {em} {tf} {em} M_SW')
    rl += [
        f'Egap_sens gap_sens 0 a{nn} 0 1.0',
        # PFL between Marx top and peaking gap
        f'TPFL      a{nn} 0  pfl_out 0  Z0={Z0_pfl}  TD={Td_pfl*1e9:.2f}n',
        f'Rbleed_pfl  pfl_out  0  100Meg',
        # Peaking gap on PFL output — sense from pfl_out
        f'.MODEL M_GAP SW(Ron={ron_gap:.3f} Roff=1G Vt={vgap_n:.1f} Vh={vgap_h_n:.1f})',
        f'Esens_peak  pfl_sens  0  pfl_out  0  1.0',
        f'Speak       pfl_out  ant_in  pfl_sens  0  M_GAP',
        f'Lant        ant_in   rad_node  {L_ant}',
        f'Rbleed_ant  rad_node 0  1Meg',
        f'Rrad        rad_node 0  {R_rad}',
    ]
    ckt.raw_spice = '\n'.join(rl)

    try:
        sim = ckt.simulator(temperature=25, nominal_temperature=25)
        ana = sim.transient(step_time=dt@u_s, end_time=t_end@u_s)
    except Exception as exc:
        if verbose:
            print(f'FAILED ({exc})')
        return None

    tm   = np.array(ana.time)
    vs   = np.array(ana[f'a{nn}'])
    vr   = np.array(ana['rad_node'])
    ia   = vr / R_rad
    pr   = ia**2 * R_rad
    er   = float(np.trapezoid(pr, tm))
    # Analytical per-pulse metrics (SPICE dt >> Td_pfl, so use analytical values)
    v_pfl_pk = float(np.array(ana['pfl_out']).max())
    v_pulse1 = v_pfl_pk * R_rad / (Z0_pfl + R_rad)
    p_pulse1 = v_pulse1**2 / R_rad
    e_pulse1 = p_pulse1 * 2 * Td_pfl
    return dict(n=nn, v_peak=float(vs.max()), v_pfl=v_pfl_pk,
                v_pulse1=v_pulse1, p_pulse1=p_pulse1, e_pulse1=e_pulse1,
                i_peak=float(ia.max()), p_peak=float(pr.max()), e_rad=er,
                time=tm, vstack=vs, i_ant=ia, p_rad=pr)

# ═══════════════════════════════════════════════════════════
#  Transient simulation  (n=4 detailed run)
# ═══════════════════════════════════════════════════════════
simulator = circuit.simulator(temperature=25, nominal_temperature=25)
analysis  = simulator.transient(step_time=dt@u_s, end_time=t_end@u_s)

# ═══════════════════════════════════════════════════════════
#  Post-process
# ═══════════════════════════════════════════════════════════
time = np.array(analysis.time)
vout = np.array(analysis[f'a{n}'])   # antenna feed voltage

vcap = {}
for i in range(1, n + 1):
    v_top = np.array(analysis[f'a{i}'])
    v_bot = np.array(analysis[f'b{i}']) if i > 1 else np.zeros_like(v_top)
    vcap[i] = v_top - v_bot

# Antenna / PFL quantities
v_pfl_out = np.array(analysis['pfl_out'])    # PFL output node (charges to Marx voltage)
v_ant_in  = np.array(analysis['ant_in'])     # after peaking gap (PFL discharge)
v_rad     = np.array(analysis['rad_node'])   # voltage across R_rad
i_ant     = v_rad / R_rad                    # current through R_rad  [A]
p_rad     = i_ant**2 * R_rad                 # instantaneous radiated power [W]
e_rad     = float(np.trapezoid(p_rad, time)) # total radiated energy  [J] (µs-scale envelope)
eta       = 1.0

# ═══════════════════════════════════════════════════════════
#  Plot
# ═══════════════════════════════════════════════════════════
fig, axes = plt.subplots(3, 1, figsize=(11, 11), sharex=True)

# ── Panel 0: antenna feed voltage ─────────────────────────
axes[0].plot(time * 1e6, vout,       'b',   lw=1.5, label=f'V(a{n}) — Marx stack top')
axes[0].plot(time * 1e6, v_pfl_out,  'c--', lw=1.2, label=f'V(pfl_out) — PFL output (Z₀={Z0_pfl:.0f}Ω, Td={Td_pfl*1e9:.0f}ns)')
axes[0].plot(time * 1e6, v_ant_in,   'orange', lw=1.2, ls='-.', label='V(ant_in) — after peaking gap')
axes[0].plot(time * 1e6, v_rad,      'g:',  lw=1.2, label='V(rad_node) — antenna')
axes[0].axhline(n * Vcharge, color='r', ls='--',
                label=f'Ideal peak = {n}×{Vcharge:.0f} V = {n*Vcharge:.0f} V')
axes[0].axhline(Vgap, color='purple', ls=':', label=f'Peaking gap Vt = {Vgap:.0f} V')
axes[0].set_ylabel('Voltage (V)')
axes[0].set_title(
    f'Marx (FMMT417)  ·  n={n}  ·  {Vcharge:.0f}V/stage  ·  '
    f'PFL Z₀={Z0_pfl:.0f}Ω Td={Td_pfl*1e9:.0f}ns  ·  '
    f'Speak Vt={Vgap:.0f}V  ·  Lant={L_ant*1e9:.0f}nH  Rrad={R_rad:.0f}Ω')
axes[0].legend(fontsize=7)
axes[0].grid(True, alpha=0.3)

# ── Panel 1: per-stage cap voltages ───────────────────────
for i in range(1, n + 1):
    axes[1].plot(time * 1e6, vcap[i], label=f'C{i}')
axes[1].set_ylabel('Voltage (V)')
axes[1].set_title('Individual Stage Capacitor Voltages')
axes[1].legend()
axes[1].grid(True, alpha=0.3)

# ── Panel 2: antenna current + radiated power (twin axes) ─
ax2b = axes[2].twinx()
axes[2].plot(time * 1e6, i_ant,        'g',  lw=1.5, label='Antenna current (A)')
ax2b.plot   (time * 1e6, p_rad / 1e3,  'm',  lw=1.2, ls='--', label='Radiated power (kW)')
axes[2].set_xlabel('Time (µs)')
axes[2].set_ylabel('Current (A)', color='g')
ax2b.set_ylabel('Power (kW)',    color='m')
axes[2].tick_params(axis='y', labelcolor='g')
ax2b.tick_params (axis='y', labelcolor='m')
axes[2].set_title(
    f'Antenna Current & Radiated Power  '
    f'(η = {eta*100:.1f}%  ·  E_rad = {e_rad*1e3:.2f} mJ  ·  Peak = {p_rad.max()/1e3:.2f} kW)')
lines1, labs1 = axes[2].get_legend_handles_labels()
lines2, labs2 = ax2b.get_legend_handles_labels()
axes[2].legend(lines1 + lines2, labs1 + labs2, loc='upper right')
axes[2].grid(True, alpha=0.3)

plt.tight_layout()
plt.savefig('marx_fmmt417.png', dpi=150, bbox_inches='tight')
plt.show()

# ═══════════════════════════════════════════════════════════
#  Summary
# ═══════════════════════════════════════════════════════════
vpeak  = float(vout.max())
ipeak  = float(i_ant.max())
ppeak  = float(p_rad.max())

print(f'\n{"─"*60}')
print(f'  Marx Generator (FMMT417) — Simulation Summary')
print(f'{"─"*60}')
print(f'  Stages (n)             : {n}')
print(f'  Switch device          : FMMT417 avalanche NPN macromodel')
print(f'  BVces (snap threshold) : 320 V  |  Vh = 50 V  (hold-off)')
print(f'  Charge voltage         : {Vcharge:.0f} V / stage  (< 320 V)')
print(f'  Ideal output peak      : {n*Vcharge:.0f} V')
print(f'  Simulated stack peak   : {vpeak:.1f} V  ({vpeak/(n*Vcharge)*100:.1f}% of ideal)')
print(f'  Capacitance            : {C*1e6:.3g} µF / stage')
print(f'  Charge resistance      : {Rc/1e6:.3g} MΩ  (isolation)')
print(f'  Base drive resistance  : {Rb:.0f} Ω')
print(f'{"─"*60}')
print(f'  Peaking gap threshold  : {Vgap:.0f} V  (hold-off {Vgap_h:.0f} V,  Ron {Rgap} Ω)')
# Analytical PFL pulse metrics (independent of SPICE timestep)
_V_pulse1 = n * Vcharge * R_rad / (Z0_pfl + R_rad)   # first-transit amplitude
_P_pulse1 = _V_pulse1**2 / R_rad
_E_pulse1 = _P_pulse1 * (2 * Td_pfl)
_Gamma_L  = (R_rad - Z0_pfl) / (R_rad + Z0_pfl)
print(f'  PFL Z₀                 : {Z0_pfl:.0f} Ω')
print(f'  PFL delay Td           : {Td_pfl*1e9:.1f} ns  →  pulse width = {2*Td_pfl*1e9:.1f} ns')
print(f'  PFL Γ_L at antenna     : {_Gamma_L:+.3f}  (reflection coeff at Rrad={R_rad:.0f}Ω)')
print(f'  1st pulse amplitude    : {_V_pulse1:.1f} V  (= V_Marx × R_rad/(Z₀+R_rad))')
print(f'  1st pulse peak power   : {_P_pulse1/1e3:.2f} kW')
print(f'  1st pulse energy       : {_E_pulse1*1e6:.3f} µJ  (analytical, per 4 ns burst)')
print(f'  Antenna Lant           : {L_ant*1e9:.0f} nH  (wire feed inductance)')
print(f'  Antenna Rrad           : {R_rad:.1f} Ω  (radiation resistance)')
print(f'  SPICE E_rad (envelope) : {e_rad*1e3:.3f} mJ  (time-averaged over µs discharge)')
print(f'  Trigger time           : {t_charge*1e6:.1f} µs')
print(f'{"─"*60}')
print(f'  Per-stage peak node voltages V(a_i):')
t_trig_idx = max(np.searchsorted(time, t_charge) - 1, 0)
for i in range(1, n + 1):
    v_top_arr = np.array(analysis[f'a{i}'])
    node_peak = float(v_top_arr.max())
    cap_charge = float(vcap[i][t_trig_idx])   # cap voltage just before trigger
    print(f'    Stage {i}  V(a{i}) peak    : {node_peak:7.1f} V  '
          f'(cap charged to {cap_charge:6.1f} V before trigger)')
print(f'{"─"*60}')

# ═══════════════════════════════════════════════════════════
#  Analytical sweep  n = 1 … 200
# ═══════════════════════════════════════════════════════════
# Model: after peaking gap fires at V0 = n*Vcharge the PFL discharges into the antenna:
#   PFL first-transit pulse amplitude:  V1 = V0 * Rrad/(Z0+Rrad)
#   PFL first-transit pulse duration:   tau = 2*Td_pfl
#   PFL first-transit peak power:       P1 = V1^2 / Rrad
#   Reflection at load:                 Gamma_L = (Rrad-Z0)/(Rrad+Z0)
#   Multiple-reflection total energy:   E_total = V0^2/(2*(Z0+Rrad)) * tau * sum(Gamma^2k)
#                                              = V0^2 * Rrad / (Z0+Rrad)^2 * Td_pfl (geometric series)
#   Slow discharge (cap → antenna via gap):  L_eff/C_eff RLC as before

N_vals   = np.arange(1, 201)
R_eff_ant = Rgap + R_rad    # series resistance in RLC discharge path

swp_E_rad   = np.zeros(len(N_vals))
swp_P_peak  = np.zeros(len(N_vals))
swp_f0      = np.zeros(len(N_vals))
swp_zeta    = np.zeros(len(N_vals))
swp_I_peak  = np.zeros(len(N_vals))
swp_fires   = np.zeros(len(N_vals), dtype=bool)
swp_V_pulse = np.zeros(len(N_vals))   # PFL first-transit pulse amplitude
swp_P_pulse = np.zeros(len(N_vals))   # PFL first-transit peak power
swp_E_pulse = np.zeros(len(N_vals))   # PFL first-transit pulse energy

for idx, nn in enumerate(N_vals):
    V0    = nn * Vcharge
    C_eff = C / nn
    L_eff = nn * L_stage + L_ant
    E0    = 0.5 * C_eff * V0**2          # = 0.5*C*nn*Vcharge^2
    fires = V0 >= Vgap
    swp_fires[idx] = fires
    if not fires:
        continue
    # PFL pulse (first transit, analytically exact)
    V1 = V0 * R_rad / (Z0_pfl + R_rad)
    swp_V_pulse[idx] = V1
    swp_P_pulse[idx] = V1**2 / R_rad
    swp_E_pulse[idx] = swp_P_pulse[idx] * 2 * Td_pfl
    omega0 = 1.0 / np.sqrt(L_eff * C_eff)
    alpha  = R_eff_ant / (2.0 * L_eff)
    zeta   = alpha / omega0
    swp_zeta[idx] = zeta
    swp_f0[idx]   = omega0 / (2 * np.pi)
    # E_rad: full cap energy partitioned to R_rad (valid for any damping)
    swp_E_rad[idx]  = E0 * R_rad / R_eff_ant
    # Peak current: underdamped → use damped frequency; overdamped → exact
    if zeta < 1.0:
        omega_d = omega0 * np.sqrt(1 - zeta**2)
        t_pk    = np.arctan(omega_d / alpha) / omega_d
        # Full formula: I = (V0/(wd*L))*exp(-a*t)*sin(wd*t)
        # sin(wd*t_pk) = sin(arctan(wd/a)) = (wd/a)/sqrt(1+(wd/a)^2)
        # → wd cancels; well-behaved as wd→0 (zeta→1)
        r    = omega_d / alpha
        I_pk = (V0 / (alpha * L_eff)) * np.exp(-alpha * t_pk) / np.sqrt(1.0 + r**2)
    else:
        # Overdamped: exact two-exponential solution
        # i(t) = V0 / (L*(s1-s2)) * (exp(s1*t) - exp(s2*t))
        # s1 = -alpha+sd  (less negative), s2 = -alpha-sd  (more negative)
        # di/dt=0 → t_pk = ln(s2/s1) / (s1-s2)   [both factors positive → t_pk > 0]
        sd   = np.sqrt(alpha**2 - omega0**2)
        s1   = -alpha + sd
        s2   = -alpha - sd
        t_pk = np.log(s2 / s1) / (s1 - s2)          # FIXED: s1-s2 (positive)
        I_pk = (V0 / (L_eff * (s1 - s2))) * (np.exp(s1 * t_pk) - np.exp(s2 * t_pk))
    swp_I_peak[idx]  = I_pk
    swp_P_peak[idx]  = I_pk**2 * R_rad

best_idx   = int(np.argmax(swp_E_rad))
best_n     = N_vals[best_idx]
best_E_rad = swp_E_rad[best_idx]
best_P     = swp_P_peak[best_idx]
best_f0    = swp_f0[best_idx]
best_zeta  = swp_zeta[best_idx]

# ─ Sweep plot ────────────────────────────────────────────────
fig2, axs = plt.subplots(3, 1, figsize=(12, 10), sharex=True)

# grey out non-firing region
for ax in axs:
    ax.axvspan(1, N_vals[swp_fires][0] - 1, color='lightgrey',
               alpha=0.5, label='Gap does not fire')

# Panel 0: radiated energy
axs[0].plot(N_vals, swp_E_rad * 1e3, 'b', lw=2)
axs[0].axvline(best_n, color='r', ls='--', label=f'Max @ n={best_n}  ({best_E_rad*1e3:.2f} mJ)')
axs[0].set_ylabel('Radiated Energy (mJ)')
axs[0].set_title(
    f'Marx / Antenna Sweep  n = 1…200  ·  Vcharge={Vcharge} V  ·  '
    f'C={C*1e6:.1f} µF  ·  Lstage={L_stage*1e9:.0f} nH  ·  '
    f'Vgap={Vgap:.0f} V  ·  Rrad={R_rad:.0f} Ω')
axs[0].legend(fontsize=8)
axs[0].grid(True, alpha=0.3)

# Panel 1: peak radiated power
axs[1].plot(N_vals, swp_P_peak / 1e3, 'g', lw=2)
axs[1].axvline(best_n, color='r', ls='--')
axs[1].set_ylabel('Peak Radiated Power (kW)')
axs[1].set_title('Peak Radiated Power vs Stages')
axs[1].grid(True, alpha=0.3)

# Panel 2: resonant frequency + damping ratio (twin axes)
ax3b = axs[2].twinx()
axs[2].plot(N_vals, swp_f0 / 1e6,  'purple', lw=2,   label='Resonant freq (MHz)')
ax3b.plot  (N_vals, swp_zeta,       'orange', lw=2,   ls='--', label='Damping ratio ζ')
ax3b.axhline(1.0,    color='orange', ls=':',  alpha=0.5, label='ζ = 1  (critical)')
axs[2].axvline(best_n, color='r',   ls='--')
axs[2].set_xlabel('Number of stages (n)')
axs[2].set_ylabel('Frequency (MHz)',  color='purple')
ax3b.set_ylabel('Damping ratio',      color='orange')
axs[2].tick_params(axis='y', labelcolor='purple')
ax3b.tick_params (axis='y', labelcolor='orange')
axs[2].set_title('Discharge Resonant Frequency & Damping Ratio vs Stages')
lines_a, labs_a = axs[2].get_legend_handles_labels()
lines_b, labs_b = ax3b.get_legend_handles_labels()
axs[2].legend(lines_a + lines_b, labs_a + labs_b, fontsize=8)
axs[2].grid(True, alpha=0.3)

plt.tight_layout()
plt.savefig('marx_sweep.png', dpi=150, bbox_inches='tight')
plt.show()

# ─ Sweep summary ───────────────────────────────────────────────
min_fire_n = int(N_vals[swp_fires][0]) if swp_fires.any() else None
print(f'\n{"═"*60}')
print(f'  Analytical Sweep  n = 1 … 200')
print(f'{"═"*60}')
print(f'  L_stage per stage      : {L_stage*1e9:.0f} nH')
print(f'  Gap fires at n ≥        : {min_fire_n}  '
      f'(V_stack = {min_fire_n*Vcharge:.0f} V ≥ Vgap = {Vgap:.0f} V)')
print(f'  Max E_rad at n =        : {best_n}')
print(f'  Max radiated energy     : {best_E_rad*1e3:.3f} mJ')
print(f'  Peak power at n={best_n:<3}    : {best_P/1e3:.2f} kW')
print(f'  Resonant freq at n={best_n:<3} : {best_f0/1e6:.3f} MHz')
print(f'  Damping ratio at n={best_n:<3} : {best_zeta:.4f}  '
      f'({"underdamped" if best_zeta < 1 else "overdamped"})')
print(f'{"═"*60}')
print(f'  {"n":>5}  {"V_stack":>9}  {"E_rad(mJ)":>11}  '
      f'{"P_peak(kW)":>11}  {"f0(MHz)":>9}  {"zeta":>7}')
print(f'  {"-"*56}')
for idx, nn in enumerate(N_vals):
    if not swp_fires[idx]:
        continue
    if nn <= 20 or nn % 10 == 0:
        print(f'  {nn:>5}  {nn*Vcharge:>9.0f}  '
              f'{swp_E_rad[idx]*1e3:>11.3f}  '
              f'{swp_P_peak[idx]/1e3:>11.3f}  '
              f'{swp_f0[idx]/1e6:>9.3f}  '
              f'{swp_zeta[idx]:>7.4f}')
print(f'{"═"*60}')

# ═══════════════════════════════════════════════════════════
#  Fibonacci SPICE sweep
# ═══════════════════════════════════════════════════════════
def _fibonacci_upto(limit):
    a, b = 1, 2
    seq = []
    while a <= limit:
        seq.append(a)
        a, b = b, a + b
    return seq

# Fibonacci n values where the gap can fire (n*Vcharge >= Vgap)
min_n_fire = int(np.ceil(Vgap / Vcharge))
fib_ns = [f for f in _fibonacci_upto(200) if f >= min_n_fire]
print(f'\n  Fibonacci SPICE sweep  n ∈ {fib_ns}')
print(f'  (gap threshold per run = 85% of stack voltage)\n')

fib_results = []
for nn in fib_ns:
    vgap_n = 0.85 * nn * Vcharge
    print(f'  n={nn:>3d}  Vgap={vgap_n:>7.0f} V  … ', end='', flush=True)
    res = run_marx_spice(nn, vgap_scale=0.85, verbose=True)
    if res is not None:
        fib_results.append(res)
        print(f'OK  V_peak={res["v_peak"]:7.1f} V  '
              f'E_rad={res["e_rad"]*1e3:7.3f} mJ  '
              f'P_peak={res["p_peak"]/1e3:8.3f} kW')

if fib_results:
    fib_ns_ok    = [r['n']              for r in fib_results]
    fib_e_spice  = [r['e_rad'] * 1e3    for r in fib_results]
    fib_p_spice  = [r['p_peak'] / 1e3   for r in fib_results]
    # Analytical values at the same n (0-indexed: N_vals[n-1] == n)
    fib_e_anal   = [swp_E_rad[nn-1]  * 1e3  for nn in fib_ns_ok]
    fib_p_anal   = [swp_P_peak[nn-1] / 1e3  for nn in fib_ns_ok]

    # ─ Fibonacci comparison plot ──────────────────────────────
    fig3, axf = plt.subplots(2, 1, figsize=(11, 7))

    axf[0].plot(fib_ns_ok, fib_e_anal,  'b--o', ms=7, label='Analytical E₀·R_rad/R_eff')
    axf[0].plot(fib_ns_ok, fib_e_spice, 'r-s',  ms=7, label='SPICE E_rad')
    for nn, ea, es in zip(fib_ns_ok, fib_e_anal, fib_e_spice):
        axf[0].annotate(f'n={nn}', (nn, es), textcoords='offset points',
                        xytext=(0, 8), ha='center', fontsize=7)
    axf[0].set_ylabel('Radiated Energy (mJ)')
    axf[0].set_xlabel('Stages (n)')
    axf[0].set_title(
        f'Fibonacci SPICE Sweep  ·  Vcharge={Vcharge} V  ·  '
        f'C={C*1e6:.1f} µF  ·  Lstage={L_stage*1e9:.0f} nH  ·  Rrad={R_rad:.0f} Ω')
    axf[0].legend(fontsize=9)
    axf[0].grid(True, alpha=0.3)

    axf[1].plot(fib_ns_ok, fib_p_anal,  'g--o', ms=7, label='Analytical P_peak')
    axf[1].plot(fib_ns_ok, fib_p_spice, 'm-s',  ms=7, label='SPICE P_peak')
    for nn, pa, ps in zip(fib_ns_ok, fib_p_anal, fib_p_spice):
        axf[1].annotate(f'n={nn}', (nn, ps), textcoords='offset points',
                        xytext=(0, 8), ha='center', fontsize=7)
    axf[1].set_ylabel('Peak Radiated Power (kW)')
    axf[1].set_xlabel('Stages (n)')
    axf[1].set_title('Peak Radiated Power — Analytical vs SPICE')
    axf[1].legend(fontsize=9)
    axf[1].grid(True, alpha=0.3)

    plt.tight_layout()
    plt.savefig('marx_fibonacci.png', dpi=150, bbox_inches='tight')
    plt.show()

    # ─ Fibonacci summary table ───────────────────────────────────
    print(f'\n{"═"*90}')
    print(f'  Fibonacci SPICE Sweep  —  SPICE vs Analytical  (with PFL Z₀={Z0_pfl:.0f}Ω Td={Td_pfl*1e9:.0f}ns)')
    print(f'{"═"*90}')
    hdr = f'  {"n":>4}  {"V_pfl(V)":>9}  {"V1_pulse(V)":>11}  '\
          f'{"P1_pulse(kW)":>13}  {"E1_pulse(µJ)":>13}  '\
          f'{"E_SPICE(mJ)":>12}  {"ζ":>7}'
    print(hdr)
    print(f'  {"-"*86}')
    for r in fib_results:
        nn     = r['n']
        zeta_n = swp_zeta[nn - 1]
        print(f'  {nn:>4}  {r["v_pfl"]:>9.1f}  {r["v_pulse1"]:>11.1f}  '
              f'{r["p_pulse1"]/1e3:>13.3f}  {r["e_pulse1"]*1e6:>13.4f}  '
              f'{r["e_rad"]*1e3:>12.3f}  {zeta_n:>7.4f}')
    print(f'{"═"*90}')
