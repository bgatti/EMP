"""
Marx Generator — FMMT415 Avalanche Transistor — PySpice / ngspice
==================================================================
Replicates the spark-gap Marx generator but replaces every S-element
switch with an FMMT415 NPN avalanche transistor (Zetex / Diodes Inc.).

FMMT415 key specs
-----------------
  BVCEO = 150 V  |  BV(CB) = 160 V  |  IC(max) = 1 A
  Fast avalanche switching, low On-state resistance

Transistor wiring per switch i (i = 1 … n-1)
----------------------------------------------
  Collector → a{i}       (top plate of cap i   — higher potential)
  Emitter   → b{i+1}     (bottom plate of cap i+1)
  Base      ← Rb{i} ←── ctrl   (trigger bus)

Erection: all bases are driven simultaneously by a 5 V pulse at
t = t_charge. The transistors saturate and stack the capacitors.

Vcharge must stay < BVCEO (150 V) so the transistors do not
avalanche spontaneously during the charging phase.
"""

from PySpice.Spice.Netlist import Circuit
from PySpice.Unit import *
import numpy as np
import matplotlib.pyplot as plt

# ═══════════════════════════════════════════════════════════
#  Parameters  (edit these)
# ═══════════════════════════════════════════════════════════
n        = 4          # number of Marx stages
Vcharge  = 100        # charging voltage per stage      [V]   < BVCEO = 150 V
C        = 1e-6       # capacitance per stage            [F]   1 µF
Rc       = 1e6        # charging isolation resistance    [Ω]   1 MΩ
Rload    = 50.0       # load resistance                  [Ω]
Rb       = 100.0      # base drive series resistance     [Ω]

t_charge = 50e-6      # trigger delay (≈ charge time)    [s]  50 µs
t_end    = 100e-6     # total simulation window          [s] 100 µs
dt       = t_end / 2_000   # time step

# ═══════════════════════════════════════════════════════════
#  Build Circuit
# ═══════════════════════════════════════════════════════════
circuit = Circuit('Marx Generator FMMT415')

# DC charging supply
circuit.V('charge', 'vcc', circuit.gnd, Vcharge@u_V)

# ── Stage loop ─────────────────────────────────────────────
for i in range(1, n + 1):
    top = f'a{i}'
    bot = f'b{i}' if i > 1 else circuit.gnd

    circuit.R(f'ct{i}', 'vcc', top, Rc@u_Ohm)        # top charging resistor
    if i > 1:
        circuit.R(f'cb{i}', bot, circuit.gnd, Rc@u_Ohm)  # bottom charging resistor
    circuit.C(f'{i}', top, bot, C@u_F)                # storage capacitor

# ── Output load ────────────────────────────────────────────
circuit.R('load', f'a{n}', circuit.gnd, Rload@u_Ohm)

# ── FMMT415 switches + trigger (raw SPICE) ─────────────────
# Gummel-Poon model extracted from Zetex / Diodes Inc. datasheet
# BV = 160 V (CB breakdown), BVCEO ≈ 150 V
t_ch_us = t_charge * 1e6
t_e_us  = t_end    * 1e6

raw_lines = [
    '.MODEL FMMT415 NPN (',
    '+ IS=8.11E-15 BF=137 NF=0.9956 VAF=151.6 IKF=0.6547',
    '+ ISE=3.189E-13 NE=1.516 BR=6.399 NR=0.9955 VAR=9.793 IKR=0.2445',
    '+ ISC=3.474E-14 NC=1.094 RB=0.3948 IRB=7.213E-02 RBM=0.3948',
    '+ RE=8.684E-02 RC=0.1026 CJE=2.049E-11 VJE=0.7657 MJE=0.3677',
    '+ TF=5.693E-10 XTF=84.97 VTF=9.882 ITF=3.241 PTF=0',
    '+ CJC=4.392E-12 VJC=0.4078 MJC=0.2992 XCJC=0.6193 TR=3.209E-08',
    '+ CJS=0 VJS=0.75 MJS=0 XTB=1.569 EG=1.11 XTI=3',
    '+ KF=0 AF=1 FC=0.5 BV=160 IBV=1E-04)',
    # Trigger pulse: 0 → 5 V at t = t_charge, holds for rest of simulation
    f'Vtrig ctrl 0 PULSE(0 5 {t_ch_us}u 1n 1n {t_e_us}u {2*t_e_us}u)',
]

for i in range(1, n):   # Q1 … Q_{n-1}
    base_node = f'base{i}'
    raw_lines.append(f'Rb{i} ctrl {base_node} {Rb}')
    # Q<name> <collector> <base> <emitter> <model>
    raw_lines.append(f'Q{i} a{i} {base_node} b{i+1} FMMT415')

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

vcap = {}
for i in range(1, n + 1):
    v_top = np.array(analysis[f'a{i}'])
    v_bot = np.array(analysis[f'b{i}']) if i > 1 else np.zeros_like(v_top)
    vcap[i] = v_top - v_bot

# ═══════════════════════════════════════════════════════════
#  Plot
# ═══════════════════════════════════════════════════════════
fig, axes = plt.subplots(2, 1, figsize=(11, 7), sharex=True)

axes[0].plot(time * 1e6, vout, 'b', lw=1.5, label=f'V(a{n}) — Output')
axes[0].axhline(n * Vcharge, color='r', ls='--',
                label=f'Ideal peak = {n}×{Vcharge:.0f} V = {n*Vcharge:.0f} V')
axes[0].set_ylabel('Voltage (V)')
axes[0].set_title(
    f'Marx Generator (FMMT415)  ·  n = {n} stages  ·  '
    f'{Vcharge:.0f} V/stage  ·  Rload = {Rload} Ω')
axes[0].legend()
axes[0].grid(True, alpha=0.3)

for i in range(1, n + 1):
    axes[1].plot(time * 1e6, vcap[i], label=f'C{i}')
axes[1].set_xlabel('Time (µs)')
axes[1].set_ylabel('Voltage (V)')
axes[1].set_title('Individual Stage Capacitor Voltages')
axes[1].legend()
axes[1].grid(True, alpha=0.3)

plt.tight_layout()
plt.savefig('marx_fmmt415.png', dpi=150, bbox_inches='tight')
plt.show()

# ═══════════════════════════════════════════════════════════
#  Summary
# ═══════════════════════════════════════════════════════════
vpeak = float(vout.max())
tau   = Rload * C * 1e6   # discharge τ in µs

print(f'\n{"─"*58}')
print(f'  Marx Generator (FMMT415) — Simulation Summary')
print(f'{"─"*58}')
print(f'  Stages (n)             : {n}')
print(f'  Switch device          : FMMT415 NPN avalanche BJT')
print(f'  BVCEO / BV(CB)         : 150 V / 160 V')
print(f'  Charge voltage         : {Vcharge:.0f} V / stage')
print(f'  Ideal output peak      : {n*Vcharge:.0f} V')
print(f'  Simulated output peak  : {vpeak:.1f} V  ({vpeak/(n*Vcharge)*100:.1f}% of ideal)')
print(f'  Capacitance            : {C*1e6:.3g} µF / stage')
print(f'  Charge resistance      : {Rc/1e6:.3g} MΩ  (isolation)')
print(f'  Base drive resistance  : {Rb:.0f} Ω')
print(f'  Load resistance        : {Rload:.1f} Ω')
print(f'  Discharge τ (RC_load)  : {tau:.2f} µs')
print(f'  Trigger time           : {t_charge*1e6:.1f} µs')
print(f'{"─"*58}')
