# Copyright (c) 2026 David Such
#
# This software is released under the MIT License.
# https://opensource.org/licenses/MIT

"""Exhaustive check of the Reflex Shield Rev 2 arbitration equations.

Source: Project Note, Reflex Shield Rev 2 Requirements (5 October 2026).
Section 6 supplies the equations, Section 5 the requirement IDs.

Two deliberate differences from that version. First, the avoid terms in
RFX_PH_L and RFX_PH_R are swapped (David Such, 27 December 2026). As published
in that note, avoid on one side turned the robot towards that side. Use
--as-published to test the note's avoid mapping. Second, RUN is added for the manual stop (27 December 2026):
with RUN low both motor groups brake, whatever else is asserted.

This checks equations, not a circuit. It says nothing about gate delays,
glitches, monostable timing, the RUN latch, driver sleep, sensors or drivers.
INS-3 tests the hardware.

    python3 reflex_arbitration_validator_rev2.py                 checks
    python3 reflex_arbitration_validator_rev2.py --mutants       checks, then fault seeding
    python3 reflex_arbitration_validator_rev2.py --as-published  the note's original avoid mapping

Exit status is 0 only if every check passes.
"""

import re
import sys
from collections import namedtuple
from itertools import product

# Every signal that enters the arbitration from outside. FREEZE_NERVE is the
# ORed "freeze-class nerve requests" term. BRAKE_WIN is treated as a free input,
# so all combinations of cliff and brake window are covered, whatever the
# monostable does. RUN is the output of the manual stop latch, also a free input:
# the latch itself has memory and is not modelled here.
INPUTS = [
    "CLIFF_FL", "CLIFF_FR", "BRAKE_WIN", "FREEZE_NERVE",
    "AVOID_L_REQ", "AVOID_R_REQ", "APP_L_REQ", "APP_R_REQ",
    "PWM_HW", "MCU_EN_L", "MCU_PH_L", "MCU_EN_R", "MCU_PH_R",
    "SHIELD_EN", "APP_EN", "RUN",
]

# Section 6, in the note's own notation, with the per-group block written out.
# RFX_PH_L and RFX_PH_R differ from the note of 5 October 2026: see AS_PUBLISHED.
# RUN gates the selector outputs, so it also acts with SHIELD_EN removed.
# PH = 1 forward, PH = 0 reverse, EN = 0 brake.
EQUATIONS = {
    "CLIFF_ACTIVE": "CLIFF_FL OR CLIFF_FR",
    "FWD_INHIBIT":  "CLIFF_ACTIVE OR BRAKE_WIN",
    "FREEZE_REQ":   "BRAKE_WIN OR FREEZE_NERVE",
    "AVOID_ANY":    "AVOID_L_REQ OR AVOID_R_REQ",
    "APP_ANY":      "APP_EN AND (APP_L_REQ OR APP_R_REQ)",
    "MOVE_ANY":     "AVOID_ANY OR APP_ANY",
    "REFLEX_ACT":   "SHIELD_EN AND (FREEZE_REQ OR AVOID_ANY OR APP_ANY)",
    "RFX_EN":       "PWM_HW AND NOT(FREEZE_REQ) AND MOVE_ANY",
    "RFX_PH_L":     "(AVOID_L_REQ AND NOT AVOID_R_REQ) OR (NOT AVOID_ANY AND APP_ANY AND APP_R_REQ)",
    "RFX_PH_R":     "(AVOID_R_REQ AND NOT AVOID_L_REQ) OR (NOT AVOID_ANY AND APP_ANY AND APP_L_REQ)",
    "EN_PRE_L":     "RUN AND (RFX_EN if REFLEX_ACT else MCU_EN_L)",
    "EN_PRE_R":     "RUN AND (RFX_EN if REFLEX_ACT else MCU_EN_R)",
    "PH_L":         "RUN AND (RFX_PH_L if REFLEX_ACT else MCU_PH_L)",
    "PH_R":         "RUN AND (RFX_PH_R if REFLEX_ACT else MCU_PH_R)",
    "EN_L":         "EN_PRE_L AND NOT(SHIELD_EN AND FWD_INHIBIT AND PH_L)",
    "EN_R":         "EN_PRE_R AND NOT(SHIELD_EN AND FWD_INHIBIT AND PH_R)",
}

# The two lines as the note of 5 October 2026 has them, unchanged from Rev 1.
AS_PUBLISHED = {
    "RFX_PH_L": "(AVOID_R_REQ AND NOT AVOID_L_REQ) OR (NOT AVOID_ANY AND APP_ANY AND APP_R_REQ)",
    "RFX_PH_R": "(AVOID_L_REQ AND NOT AVOID_R_REQ) OR (NOT AVOID_ANY AND APP_ANY AND APP_L_REQ)",
}

Nets = namedtuple("Nets", INPUTS + list(EQUATIONS))
STATES = list(product((0, 1), repeat=len(INPUTS)))
INDEX = {state: k for k, state in enumerate(STATES)}


def build(equations):
    """Compile the equations and evaluate them for every input combination."""
    lines = [f"def logic({', '.join(INPUTS)}):"]
    for net, text in equations.items():
        for word in ("AND", "OR", "NOT"):
            text = re.sub(rf"\b{word}\b", f" {word.lower()} ", text)
        lines.append(f"    {net} = int(bool({text}))")
    lines.append(f"    return Nets({', '.join(Nets._fields)})")
    scope = {"Nets": Nets}
    exec("\n".join(lines), scope)
    return [scope["logic"](*state) for state in STATES]


# ---------------------------------------------------------------------------
# Helpers. Requirement checks use raw inputs and the outputs only, never the
# intermediate nets, so a wrong intermediate term cannot hide itself.

def motion(en, ph):
    return "brake" if not en else ("fwd" if ph else "rev")


def motors(n):
    return motion(n.EN_L, n.PH_L), motion(n.EN_R, n.PH_R)


def yaw(pair):
    """Sign of rotation: +1 turns left, -1 turns right, 0 no rotation."""
    speed = {"fwd": 1, "rev": -1, "brake": 0}
    diff = speed[pair[1]] - speed[pair[0]]
    return (diff > 0) - (diff < 0)


def with_inputs(table, n, **changes):
    """The same state with some inputs changed."""
    state = tuple(changes.get(name, getattr(n, name)) for name in INPUTS)
    return table[INDEX[state]]


def freeze(n):   return n.BRAKE_WIN or n.FREEZE_NERVE
def inhibit(n):  return n.CLIFF_FL or n.CLIFF_FR or n.BRAKE_WIN
def avoid(n):    return n.AVOID_L_REQ or n.AVOID_R_REQ
def approach(n): return n.APP_EN and (n.APP_L_REQ or n.APP_R_REQ)
def reflex(n):   return freeze(n) or avoid(n) or approach(n)


def outputs(n):  return n.EN_L, n.PH_L, n.EN_R, n.PH_R
def commands(n): return n.MCU_EN_L, n.MCU_PH_L, n.MCU_EN_R, n.MCU_PH_R


AVOID_TABLE = {(1, 0): ("fwd", "rev"), (0, 1): ("rev", "fwd"), (1, 1): ("rev", "rev")}
APP_TABLE   = {(1, 0): ("rev", "fwd"), (0, 1): ("fwd", "rev"), (1, 1): ("fwd", "fwd")}


def reference(n, avoid_table):
    """Priority list from Section 4, written as behaviour, not as equations."""
    if not n.RUN:
        return "brake", "brake"
    controller = (motion(n.MCU_EN_L, n.MCU_PH_L), motion(n.MCU_EN_R, n.MCU_PH_R))
    if not n.SHIELD_EN:
        return controller
    if freeze(n):
        want = ("brake", "brake")
    elif avoid(n):
        want = avoid_table[n.AVOID_L_REQ, n.AVOID_R_REQ] if n.PWM_HW else ("brake", "brake")
    elif approach(n):
        want = APP_TABLE[n.APP_L_REQ, n.APP_R_REQ] if n.PWM_HW else ("brake", "brake")
    else:
        want = controller
    if inhibit(n):
        want = tuple("brake" if m == "fwd" else m for m in want)
    return want


# ---------------------------------------------------------------------------
# Checks. Each has a condition (which states it applies to) and a test.

Check = namedtuple("Check", "id reqs text when test")


def requirement_checks(avoid_table):
    return [
        Check("R1", "ARC-1", "No reflex, no interlock: controller commands pass unmodified",
              lambda n, t: n.RUN and n.SHIELD_EN and not reflex(n) and not inhibit(n),
              lambda n, t: outputs(n) == commands(n)),
        Check("R2", "ARC-1, Sec 4", "Interlock only: reverse passes, forward brakes",
              lambda n, t: n.RUN and n.SHIELD_EN and not reflex(n) and inhibit(n),
              lambda n, t: motors(n) == tuple(
                  "brake" if m == "fwd" else m for m in
                  (motion(n.MCU_EN_L, n.MCU_PH_L), motion(n.MCU_EN_R, n.MCU_PH_R)))),
        Check("R3", "ARC-2, ARC-3, FS-3", "Reflex active: no controller line affects any output",
              lambda n, t: n.SHIELD_EN and reflex(n),
              lambda n, t: outputs(n) == outputs(with_inputs(
                  t, n, MCU_EN_L=0, MCU_PH_L=0, MCU_EN_R=0, MCU_PH_R=0))),
        Check("R4", "ARC-3, TIM-1, TIM-3", "Cliff or brake window: no group is driven forward",
              lambda n, t: n.SHIELD_EN and inhibit(n),
              lambda n, t: "fwd" not in motors(n)),
        Check("R5", "ARC-3, TIM-2, DRV-2", "Freeze or brake window: both groups brake",
              lambda n, t: n.SHIELD_EN and freeze(n),
              lambda n, t: motors(n) == ("brake", "brake")),
        Check("R6", "ARC-4", "Shield jumper removed: controller has direct command",
              lambda n, t: n.RUN and not n.SHIELD_EN,
              lambda n, t: outputs(n) == commands(n)),
        Check("R7", "ARC-6", "APP_EN removed: approach requests change nothing",
              lambda n, t: not n.APP_EN,
              lambda n, t: outputs(n) == outputs(with_inputs(t, n, APP_L_REQ=0, APP_R_REQ=0))),
        Check("R8", "Sec 2, Sec 4", "Avoid outranks approach: approach requests change nothing",
              lambda n, t: n.SHIELD_EN and avoid(n),
              lambda n, t: outputs(n) == outputs(with_inputs(t, n, APP_L_REQ=0, APP_R_REQ=0))),
        Check("R9", "LOG-1, DRV-6", "Avoid drives its mapped directions at the hardware PWM",
              lambda n, t: n.RUN and n.SHIELD_EN and avoid(n) and not freeze(n) and not inhibit(n),
              lambda n, t: motors(n) == (avoid_table[n.AVOID_L_REQ, n.AVOID_R_REQ]
                                         if n.PWM_HW else ("brake", "brake"))),
        Check("R10", "LOG-1, DRV-6", "Approach drives its mapped directions at the hardware PWM",
              lambda n, t: n.RUN and n.SHIELD_EN and approach(n) and not avoid(n)
                           and not freeze(n) and not inhibit(n),
              lambda n, t: motors(n) == (APP_TABLE[n.APP_L_REQ, n.APP_R_REQ]
                                         if n.PWM_HW else ("brake", "brake"))),
        Check("R11", "FS-1", "Controller lines all low, no reflex: both groups brake",
              lambda n, t: not any(commands(n)) and not (n.SHIELD_EN and reflex(n)),
              lambda n, t: motors(n) == ("brake", "brake")),
        Check("R12", "MCU-1, TIM-3", "REFLEX_ACT and FWD_INHIBIT report the true state",
              lambda n, t: True,
              lambda n, t: (n.REFLEX_ACT == int(bool(n.SHIELD_EN and reflex(n)))
                            and n.FWD_INHIBIT == int(bool(inhibit(n))))),
        Check("R13", "DRV-7, ARC-3, ARC-4", "Manual stop: both groups brake, shield jumper fitted or not",
              lambda n, t: not n.RUN,
              lambda n, t: motors(n) == ("brake", "brake")),
    ]


# Physical sense of the steering, from the driver convention PH = 1 forward.
STEERING_CHECKS = [
    Check("S1", "Steering intent", "Approach on one side turns the robot towards that side",
          lambda n, t: n.RUN and n.SHIELD_EN and n.PWM_HW and not freeze(n) and not avoid(n)
                       and n.APP_EN and n.APP_L_REQ != n.APP_R_REQ,
          lambda n, t: yaw(motors(n)) == (1 if n.APP_L_REQ else -1)),
    Check("S2", "Steering intent", "Avoid on one side turns the robot away from that side",
          lambda n, t: n.RUN and n.SHIELD_EN and n.PWM_HW and not freeze(n)
                       and n.AVOID_L_REQ != n.AVOID_R_REQ,
          lambda n, t: yaw(motors(n)) == (-1 if n.AVOID_L_REQ else 1)),
    # Holds whichever way the motors are wired, so S3 needs no sign convention.
    Check("S3", "Steering intent", "Avoid and approach on the same side give different motion",
          lambda n, t: n.RUN and n.SHIELD_EN and n.PWM_HW and n.APP_EN and not freeze(n)
                       and n.AVOID_L_REQ != n.AVOID_R_REQ
                       and not n.APP_L_REQ and not n.APP_R_REQ,
          lambda n, t: motors(n) != motors(with_inputs(
              t, n, AVOID_L_REQ=0, AVOID_R_REQ=0,
              APP_L_REQ=n.AVOID_L_REQ, APP_R_REQ=n.AVOID_R_REQ))),
]


def section6_checks(avoid_table):
    """The six properties listed in Section 6. They read intermediate nets.

    P3 to P6 apply only while RUN is high.

    P4 uses the avoid mapping under test, as the note's own property does."""
    ph = {"fwd": 1, "rev": 0}
    return [
        Check("P1", "Sec 6", "FWD_INHIBIT: no group driven forward",
              lambda n, t: n.SHIELD_EN and n.FWD_INHIBIT,
              lambda n, t: "fwd" not in motors(n)),
        Check("P2", "Sec 6", "FREEZE_REQ: both enables low",
              lambda n, t: n.SHIELD_EN and n.FREEZE_REQ,
              lambda n, t: not n.EN_L and not n.EN_R),
        Check("P3", "Sec 6", "Shield disabled: outputs equal controller commands",
              lambda n, t: n.RUN and not n.SHIELD_EN,
              lambda n, t: outputs(n) == commands(n)),
        Check("P4", "Sec 6", "Avoid, no freeze: direction follows the avoid mapping",
              lambda n, t: n.RUN and n.SHIELD_EN and avoid(n) and not n.FREEZE_REQ,
              lambda n, t: (n.PH_L, n.PH_R) == tuple(
                  ph[m] for m in avoid_table[n.AVOID_L_REQ, n.AVOID_R_REQ])),
        Check("P5", "Sec 6", "Both avoids, no freeze: both reverse at the hardware PWM",
              lambda n, t: n.RUN and n.SHIELD_EN and n.AVOID_L_REQ and n.AVOID_R_REQ and not n.FREEZE_REQ,
              lambda n, t: outputs(n) == (n.PWM_HW, 0, n.PWM_HW, 0)),
        Check("P6", "Sec 6", "No reflex, no interlock: outputs equal controller commands",
              lambda n, t: n.RUN and not n.REFLEX_ACT and not n.FWD_INHIBIT,
              lambda n, t: outputs(n) == commands(n)),
    ]


def run(check, table):
    """Return (states the check applied to, failures, first failing state)."""
    used, failed, first = 0, 0, None
    for n in table:
        if check.when(n, table):
            used += 1
            if not check.test(n, table):
                failed += 1
                first = first or n
    return used, failed, first


def caught(checks, table):
    return any(check.when(n, table) and not check.test(n, table)
               for check in checks for n in table)


def describe(n):
    active = [name for name in INPUTS if getattr(n, name)]
    return f"{' '.join(active) or 'all inputs low'} -> left {motors(n)[0]}, right {motors(n)[1]}"


# ---------------------------------------------------------------------------
# Fault seeding

def mutants(equations):
    """Single faults: swapped gates, lost inversions, stuck and crossed signals."""
    for net, text in equations.items():
        def variant(start, end, new):
            changed = dict(equations)
            changed[net] = text[:start] + new + text[end:]
            return changed
        for level in "01":
            yield f"{net} stuck at {level}", {**equations, net: level}
        for m in re.finditer(r"\w+", text):
            word, span = m.group(), m.span()
            if word in ("if", "else"):
                continue
            if word in ("AND", "OR"):
                other = "OR" if word == "AND" else "AND"
                yield f"{net}: {word} becomes {other} at column {span[0]}", variant(*span, other)
            elif word == "NOT":
                yield f"{net}: NOT removed at column {span[0]}", variant(*span, "")
            else:
                for level in "01":
                    yield f"{net}: input {word} stuck at {level} (column {span[0]})", variant(*span, level)
                crossed = re.sub(r"_(L|R)(?=_|$)",
                                 lambda s: "_R" if s.group(1) == "L" else "_L", word)
                if crossed != word:
                    yield f"{net}: {word} crossed with {crossed} (column {span[0]})", variant(*span, crossed)


def fault_seeding(equations, avoid_table):
    def observable(table):
        return [(motors(n), n.REFLEX_ACT, n.FWD_INHIBIT) for n in table]

    good = observable(build(equations))
    six, full = section6_checks(avoid_table), requirement_checks(avoid_table)
    total = harmless = by_six = by_full = 0
    missed_six, missed_full = [], []
    for name, changed in mutants(equations):
        total += 1
        table = build(changed)
        if observable(table) == good:
            harmless += 1
            continue
        if caught(six, table):
            by_six += 1
        else:
            missed_six.append(name)
        if caught(full, table):
            by_full += 1
        else:
            missed_full.append(name)
    real = total - harmless
    print(f"\nFault seeding: {total} single faults")
    print(f"  {harmless} change neither motor behaviour nor status lines, so nothing can catch them")
    print(f"  {real} change behaviour")
    print(f"  Requirement checks R1 to R13 caught {by_full} of {real}")
    print(f"  Section 6 properties P1 to P6 caught {by_six} of {real}")
    for title, names in (("R1 to R13", missed_full), ("P1 to P6", missed_six)):
        if names:
            print(f"\n  Missed by {title}:")
            for name in names:
                print(f"    {name}")
    return not missed_full


# ---------------------------------------------------------------------------

def main(args):
    unknown = set(args) - {"--mutants", "--as-published"}
    if unknown:
        print(__doc__)
        return 2
    equations, avoid_table = dict(EQUATIONS), dict(AVOID_TABLE)
    if "--as-published" in args:
        equations.update(AS_PUBLISHED)
        avoid_table[1, 0], avoid_table[0, 1] = avoid_table[0, 1], avoid_table[1, 0]
        print("Avoid mapping AS PUBLISHED in the note of 5 October 2026\n")
    else:
        print("Avoid mapping SWAPPED from the note of 5 October 2026: RFX_PH_L, RFX_PH_R\n")

    table = build(equations)
    print(f"{len(INPUTS)} inputs, {len(table)} combinations\n")
    print(f"{'ID':<4} {'Requirement':<20} {'States':>6} {'Fails':>6}  Result  Check")
    print("-" * 104)
    checks = [Check("REF", "Sec 4 priority", "Motor behaviour matches the independent priority model",
                    lambda n, t: True,
                    lambda n, t: motors(n) == reference(n, avoid_table))]
    checks += requirement_checks(avoid_table) + section6_checks(avoid_table) + STEERING_CHECKS
    failures = []
    for check in checks:
        used, failed, first = run(check, table)
        ok = used > 0 and failed == 0       # a check that never applied is a failure
        print(f"{check.id:<4} {check.reqs:<20} {used:>6} {failed:>6}  {'PASS' if ok else 'FAIL':<6}  {check.text}")
        if not ok:
            failures.append((check, first))

    for check, first in failures:
        print(f"\n{check.id} first failure: {describe(first) if first else 'never exercised'}")

    # Observation, not a pass or fail: can the hardware start motion by itself
    # when approach is disabled and the controller commands nothing?
    self_start = [n for n in table if n.SHIELD_EN and not n.APP_EN
                  and not any(commands(n)) and motors(n) != ("brake", "brake")]
    print(f"\nObservation: with APP_EN removed and the controller silent, {len(self_start)} states"
          f" still drive a motor.")
    if self_start:
        print(f"  Example: {describe(self_start[0])}")
        print(f"  All of them have an avoid request: {all(avoid(n) for n in self_start)}")

    seeded_ok = fault_seeding(equations, avoid_table) if "--mutants" in args else True

    print(f"\n{len(checks) - len(failures)} of {len(checks)} checks passed.")
    return 0 if not failures and seeded_ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
