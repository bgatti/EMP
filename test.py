"""
Marx Generator — PySpice / ngspice
===================================
Charges n identical RC stages in parallel, then erects them
in series via n-1 spark-gap switches to deliver ≈ n·Vcharge
to the load.

Topology (stage i)
------------------
   vcc ──Rct{i}── a{i}
                   │
                  C{i}
                   │
                  b{i}  ──Rcb{i}── GND   (b1 ≡ GND)

Erection switches (raw SPICE S element):
   S{i}: a{i} ── b{i+1}   for i = 1 … n-1

After firing:  GND ─ C1 ─ S1 ─ C2 ─ S2 ─ … ─ C{n} ─ a{n} ─ Rload ─ GND
Peak voltage:  V_out_peak ≈ n · Vcharge
"""

from PySpice.Spice.Netlist import Circuit
from PySpice.Unit import *
import numpy as np
import matplotlib.pyplot as plt

# ═══════════════════════════════════════════════════════════
#  Parameters  (edit these)
# ═══════════════════════════════════════════════════════════
n        = 4          # number of Marx stages (cells)
Vcharge  = 1_000      # charging voltage per stage      [V]
C        = 1e-6       # capacitance per stage            [F]   1 µF
Rc       = 1e6        # charging isolation resistance    [Ω]   1 MΩ
Rload    = 50.0       # load resistance                  [Ω]

t_charge = 50e-6      # trigger delay (≈ charge time)    [s]   50 µs
t_end    = 100e-6     # total simulation window          [s]  100 µs
dt       = t_end / 2_000   # time step                   [s]

# ═══════════════════════════════════════════════════════════
#  Build Circuit
# ═══════════════════════════════════════════════════════════
circuit = Circuit('Marx Generator')

# DC charging supply
circuit.V('charge', 'vcc', circuit.gnd, Vcharge@u_V)

# ── Stage loop ─────────────────────────────────────────────
# Node names:
#   a{i}  →  top  plate of capacitor i  (positive, tied to Vcc via Rct)
#   b{i}  →  bottom plate of cap i      (tied to GND via Rcb; b1 ≡ GND)
for i in range(1, n + 1):
    top = f'a{i}'
    bot = f'b{i}' if i > 1 else circuit.gnd

    circuit.R(f'ct{i}', 'vcc', top, Rc@u_Ohm)        # top charging resistor
    if i > 1:
        circuit.R(f'cb{i}', bot, circuit.gnd, Rc@u_Ohm)  # bottom charging resistor
    circuit.C(f'{i}', top, bot, C@u_F)                # storage capacitor

# ── Output load ────────────────────────────────────────────
circuit.R('load', f'a{n}', circuit.gnd, Rload@u_Ohm)

# ── Spark-gap switches + trigger pulse (raw SPICE) ─────────
# Switch model: closes when V(ctrl) > Vt = 0.5 V
# Trigger pulse fires all gaps simultaneously at t = t_charge
t_ch_us = t_charge * 1e6   # convert to µs for SPICE text
t_e_us  = t_end    * 1e6

raw_lines = [
    f'.model SPARK SW(Ron=0.001 Roff=1G Vt=0.5 Vh=0)',
    f'Vtrig ctrl 0 PULSE(0 10 {t_ch_us}u 1n 1n {t_e_us}u {2*t_e_us}u)',
]
for i in range(1, n):          # S1 … S_{n-1}
    raw_lines.append(f'S{i} a{i} b{i+1} ctrl 0 SPARK')

circuit.raw_spice = '\n'.join(raw_lines)

# ═══════════════════════════════════════════════════════════
#  Transient simulation
# ═══════════════════════════════════════════════════════════
simulator = circuit.simulator(temperature=25, nominal_temperature=25)
analysis  = simulator.transient(step_time=dt@u_s, end_time=t_end@u_s)

# ═══════════════════════════════════════════════════════════
#  Post-process
# ═══════════════════════════════════════════════════════════
time = np.array(analysis.time)
vout = np.array(analysis[f'a{n}'])

# Individual capacitor voltages
vcap = {}
for i in range(1, n + 1):
    v_top = np.array(analysis[f'a{i}'])
    v_bot = np.array(analysis[f'b{i}']) if i > 1 else np.zeros_like(v_top)
    vcap[i] = v_top - v_bot

# ═══════════════════════════════════════════════════════════
#  Plot
# ═══════════════════════════════════════════════════════════
fig, axes = plt.subplots(2, 1, figsize=(11, 7), sharex=True)

# — Output voltage —
axes[0].plot(time * 1e6, vout, 'b', lw=1.5, label=f'V(a{n}) — Output')
axes[0].axhline(n * Vcharge, color='r', ls='--',
                label=f'Ideal peak = {n}×{Vcharge:.0f} V = {n*Vcharge:.0f} V')
axes[0].set_ylabel('Voltage (V)')
axes[0].set_title(
    f'Marx Generator  ·  n = {n} stages  ·  '
    f'{Vcharge:.0f} V/stage  ·  Rload = {Rload} Ω')
axes[0].legend()
axes[0].grid(True, alpha=0.3)

# — Stage capacitor voltages —
for i in range(1, n + 1):
    axes[1].plot(time * 1e6, vcap[i], label=f'C{i}')
axes[1].set_xlabel('Time (µs)')
axes[1].set_ylabel('Voltage (V)')
axes[1].set_title('Individual Stage Capacitor Voltages')
axes[1].legend()
axes[1].grid(True, alpha=0.3)

plt.tight_layout()
plt.savefig('marx_generator.png', dpi=150, bbox_inches='tight')
plt.show()

# ═══════════════════════════════════════════════════════════
#  Summary
# ═══════════════════════════════════════════════════════════
vpeak = float(vout.max())
tau   = Rload * C * 1e6   # discharge time constant in µs

print(f'\n{"─"*56}')
print(f'  Marx Generator — Simulation Summary')
print(f'{"─"*56}')
print(f'  Stages (n)             : {n}')
print(f'  Charge voltage         : {Vcharge:.0f} V / stage')
print(f'  Ideal output peak      : {n*Vcharge:.0f} V')
print(f'  Simulated output peak  : {vpeak:.1f} V  ({vpeak/(n*Vcharge)*100:.1f}% of ideal)')
print(f'  Capacitance            : {C*1e6:.3g} µF / stage')
print(f'  Charge resistance      : {Rc/1e6:.3g} MΩ  (isolation)')
print(f'  Load resistance        : {Rload:.1f} Ω')
print(f'  Discharge τ (RC_load)  : {tau:.2f} µs')
print(f'  Trigger time           : {t_charge*1e6:.1f} µs')
print(f'{"─"*56}')