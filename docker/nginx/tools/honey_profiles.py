"""Offline profile bank for the honey v4 visual prototype.

Adapted from solver-source in the user-provided honig-makro.html.
The material, BDF method and conservative remeshing are unchanged.
Only the inlet geometry, initial portion and feed differ between families.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
from functools import lru_cache
from pathlib import Path
import platform
import tempfile

import numpy as np
import scipy
from scipy.integrate import solve_ivp
from scipy.sparse import lil_matrix

BO, INERTIA = 0.60, 0.03
SPECS = [
    {"id": "inlet-082", "anchor": .82, "feed": .12},
    {"id": "inlet-092", "anchor": .92, "feed": .27},
    {"id": "inlet-100", "anchor": 1.00, "feed": .20},
    {"id": "inlet-108", "anchor": 1.08, "feed": .15},
    {"id": "inlet-118", "anchor": 1.18, "feed": .30},
]


def geometry(length, volume, anchor):
    radius = np.sqrt(volume / length)
    return radius, np.r_[anchor, (radius[:-1] + radius[1:]) / 2, 0.]


def capillary_force(length, volume, anchor):
    radius, nodes = geometry(length, volume, anchor)
    dr = np.diff(nodes)
    slant = np.hypot(dr, length)
    circumference = nodes[:-1] + nodes[1:]
    d_radius = circumference * dr / slant
    grad_nodes = slant[:-1] + slant[1:] + d_radius[:-1] - d_radius[1:]
    grad_radius = (np.r_[0., grad_nodes] + np.r_[grad_nodes, 0.]) / 2
    return circumference * length / slant - grad_radius * radius / (2 * length)


@lru_cache
def sparsity(n):
    pattern = lil_matrix((2 * n + 1, 2 * n + 1), dtype=bool)
    for i in range(n):
        pattern[i, n + i:n + i + 2] = True
    for i in range(n + 1):
        pattern[n + i, max(0, i - 3):min(n, i + 3)] = True
        pattern[n + i, n + max(0, i - 1):n + min(n + 1, i + 2)] = True
    return pattern.tocsc()


def rates(t, state, volume, flow, anchor):
    n = len(volume)
    length, velocity = state[:n], state[n:]
    volume = volume.copy()
    volume[:2] += flow * t / 2
    strain = np.diff(velocity)
    tension = capillary_force(length, volume, anchor) + 3 * volume * strain / length**2
    mass = (np.r_[0., volume] + np.r_[volume, 0.]) / 2
    acceleration = (BO + (np.r_[tension, 0.] - np.r_[0., tension]) / mass) / INERTIA
    if anchor:
        acceleration[0] = 0.
    return np.r_[strain, acceleration]


def remesh(length, volume, velocity):
    old_z = np.r_[0., np.cumsum(length)]
    new_z = np.linspace(0, old_z[-1], len(old_z))
    cum_volume = np.interp(new_z, old_z, np.r_[0., np.cumsum(volume)])
    return np.diff(new_z), np.diff(cum_volume), np.interp(new_z, old_z, velocity)


def check_cells(length, volume, velocity):
    if not all(np.isfinite(a).all() for a in (length, volume, velocity)):
        raise ValueError("Non-finite solver state")
    if np.min(length) <= 0 or np.min(volume) <= 0:
        raise ValueError("Non-positive cell length or volume")


def integrate(length, volume, velocity, duration, flow, anchor, event=None):
    check_cells(length, volume, velocity)
    result = solve_ivp(
        rates, (0, duration), np.r_[length, velocity], args=(volume, flow, anchor),
        method="BDF", atol=2e-8, rtol=3e-6,
        jac_sparsity=sparsity(len(length)), events=event, dense_output=True,
    )
    if not result.success:
        raise RuntimeError(f"BDF failed at t={result.t[-1]:.9g}: {result.message}")
    check_cells(result.y[:len(length), -1], volume, result.y[len(length):, -1])
    return result


def neck_index(radius):
    minima = np.where((radius[1:-1] < radius[:-2]) & (radius[1:-1] < radius[2:]))[0] + 1
    return int(minima[np.argmin(radius[minima])]) if len(minima) else None


def pinch(t, state, volume, flow, anchor):
    volume = volume.copy()
    volume[:2] += flow * t / 2
    _, radius = geometry(state[:len(volume)], volume, anchor)
    neck = neck_index(radius)
    return 1. if neck is None else radius[neck] - .12


pinch.terminal = True
pinch.direction = -1


def shape(length, volume, anchor, offset=0.):
    y = np.r_[0., np.cumsum(length)] + offset
    _, radius = geometry(length, volume, anchor)
    return [[round(float(a), 7), round(float(b), 7)] for a, b in zip(y, radius)]


def generate_family(spec, cells=144):
    anchor, feed = spec["anchor"], spec["feed"]
    initial_length = 1.25 * anchor
    length = np.full(cells, initial_length / cells)
    z = np.linspace(0, initial_length, cells + 1)
    volume = anchor**2 * (1 - ((z[1:] + z[:-1]) / 2 / initial_length)**2) * length
    initial_volume = float(sum(volume))
    relaxed = integrate(length, volume, np.zeros(cells + 1), 3., 0., anchor)
    length, volume, velocity = remesh(relaxed.y[:cells, -1], volume, relaxed.y[cells:, -1])
    frames = [{"time": 0., "bodies": [shape(length, volume, anchor)]}]
    time, mass_error = 0., 0.
    for _ in range(600):
        result = integrate(length, volume, velocity, .06, feed, anchor, pinch)
        dt = float(result.t[-1])
        length, velocity = result.y[:cells, -1], result.y[cells:, -1]
        volume[:2] += feed * dt / 2
        time += dt
        mass_error = max(mass_error, abs(sum(volume) - initial_volume - feed * time))
        if result.status == 1:
            break
        frames.append({"time": time, "bodies": [shape(length, volume, anchor)]})
        if max(length) > 2 * np.mean(length):
            length, volume, velocity = remesh(length, volume, velocity)
    else:
        raise RuntimeError(f"{spec['id']}: no pinch-off within the integration limit")

    _, radius = geometry(length, volume, anchor)
    pinch_body = shape(length, volume, anchor)
    neck = neck_index(radius)
    if neck is None or neck < 2 or neck > cells - 2:
        raise RuntimeError(f"{spec['id']}: unresolved neck")
    upper_l, lower_l = length[:neck].copy(), length[neck:].copy()
    upper_v, lower_v = volume[:neck].copy(), volume[neck:].copy()
    upper_u, lower_u = velocity[:neck + 1].copy(), velocity[neck:].copy()
    offset = float(sum(upper_l))
    split_time, attached_length = time, float(sum(length))
    detached_volume = float(sum(lower_v))

    def save_split():
        frames.append({"time": time, "bodies": [
            shape(upper_l, upper_v, anchor),
            shape(lower_l, lower_v, 0., offset),
        ]})

    save_split()
    for k in range(55):
        top = integrate(upper_l, upper_v, upper_u, .06, feed, anchor)
        bottom = integrate(lower_l, lower_v, lower_u, .06, 0., 0.)
        offset += float(np.trapezoid(bottom.y[len(lower_l), :], x=bottom.t))
        upper_l, upper_u = top.y[:len(upper_l), -1], top.y[len(upper_l):, -1]
        lower_l, lower_u = bottom.y[:len(lower_l), -1], bottom.y[len(lower_l):, -1]
        upper_v[:2] += feed * .06 / 2
        time += .06
        mass_error = max(mass_error, abs(sum(upper_v) + sum(lower_v) - initial_volume - feed * time))
        save_split()
        if k >= 8 and offset > attached_length * 1.65:
            break
        if max(upper_l) > 2 * np.mean(upper_l):
            upper_l, upper_v, upper_u = remesh(upper_l, upper_v, upper_u)
        if max(lower_l) > 2 * np.mean(lower_l):
            lower_l, lower_v, lower_u = remesh(lower_l, lower_v, lower_u)
    else:
        raise RuntimeError(f"{spec['id']}: insufficient post-split travel")

    family = {
        "id": spec["id"], "parameters": {**spec, "cells": cells, "bo": BO, "inertia": INERTIA},
        "splitTime": split_time, "pinchBody": pinch_body, "frames": frames,
        "metrics": {
            "detachedVolume": detached_volume, "attachedLength": attached_length,
            "maxRadius": max(r for frame in frames for body in frame["bodies"] for _, r in body),
            "neckRadius": .12, "massError": mass_error,
            "postSplitDuration": time - split_time,
        },
    }
    validate_family(family)
    print(f"{spec['id']}: {len(frames)} frames; split={split_time:.5f}; "
          f"length={attached_length:.4f}; volume={detached_volume:.5f}; "
          f"mass_error={mass_error:.3g}", flush=True)
    return family


def validate_family(family):
    pinch_points = np.asarray(family["pinchBody"])
    if not np.isfinite(pinch_points).all() or np.any(pinch_points[:, 1] < 0) or np.any(np.diff(pinch_points[:, 0]) <= 0):
        raise ValueError("Invalid pinch profile")
    previous = -1.
    seen_split = False
    for frame in family["frames"]:
        time = frame["time"]
        if not math.isfinite(time) or time <= previous:
            raise ValueError("Frame times must be finite and increasing")
        previous = time
        bodies = frame["bodies"]
        if len(bodies) != (2 if time >= family["splitTime"] else 1):
            raise ValueError("Incorrect body topology")
        seen_split |= len(bodies) == 2
        for body in bodies:
            if len(body) < 3:
                raise ValueError("Incomplete axial body")
            points = np.asarray(body)
            if not np.isfinite(points).all() or np.any(points[:, 1] < 0):
                raise ValueError("Invalid profile values")
            if np.any(np.diff(points[:, 0]) <= 0):
                raise ValueError("Unordered axial coordinates")
    if not seen_split or family["frames"][-1]["time"] <= family["splitTime"]:
        raise ValueError("Missing complete split trajectory")
    if family["metrics"]["massError"] > 1e-8:
        raise ValueError("Non-conservative integration")


def build_bank(specs, cells=144):
    return {
        "schema": 1,
        "generator": {
            "python": platform.python_version(), "numpy": np.__version__, "scipy": scipy.__version__,
            "sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "source": "honig-makro.html#solver-source", "material": {"bo": BO, "inertia": INERTIA},
        },
        "families": [generate_family(spec, cells) for spec in specs],
    }


def self_test():
    body = shape(np.ones(2), np.ones(2), 0.)
    good = {"splitTime": 1., "pinchBody": body, "frames": [
        {"time": 0., "bodies": [body]},
        {"time": 1., "bodies": [body, body]},
        {"time": 2., "bodies": [body, body]},
    ], "metrics": {"massError": 0.}}
    validate_family(good)
    bad_cases = []
    for value in (float("nan"), -1.):
        bad = copy.deepcopy(good)
        bad["frames"][0]["bodies"][0][1][1] = value
        bad_cases.append(bad)
    bad = copy.deepcopy(good)
    bad["frames"][1]["time"] = 0.
    bad_cases.append(bad)
    bad = copy.deepcopy(good)
    bad["frames"] = bad["frames"][:1]
    bad_cases.append(bad)
    for bad in bad_cases:
        try:
            validate_family(bad)
        except ValueError:
            continue
        raise AssertionError("Invalid trajectory accepted")
    length = np.array([.1, .2, .4])
    volume = np.array([.3, .7, .1])
    _, redistributed, _ = remesh(length, volume, np.zeros(4))
    assert abs(sum(redistributed) - sum(volume)) < 1e-12
    print("Self-test: 6 checks passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--check", type=Path)
    parser.add_argument("--cells", type=int, default=144)
    parser.add_argument("--families", default=",".join(spec["id"] for spec in SPECS))
    args = parser.parse_args()
    if args.self_test:
        self_test()
    if args.check:
        bank = json.loads(args.check.read_text())
        for family in bank["families"]:
            validate_family(family)
        print(f"Bank valid: {len(bank['families'])} families")
    if args.output:
        names = args.families.split(",")
        specs = [spec for spec in SPECS if spec["id"] in names]
        if len(specs) != len(names) or args.cells < 32:
            parser.error("Unknown/duplicate family or fewer than 32 cells")
        bank = build_bank(specs, args.cells)
        with tempfile.NamedTemporaryFile("w", dir=args.output.parent, prefix=args.output.name + ".", delete=False) as out:
            temporary = Path(out.name)
            try:
                json.dump(bank, out, separators=(",", ":"), allow_nan=False)
                out.flush()
                os.fsync(out.fileno())
                out.close()
                temporary.replace(args.output)
            finally:
                temporary.unlink(missing_ok=True)
        print(f"Wrote {args.output.name}: {args.output.stat().st_size} bytes")
    if not (args.output or args.check or args.self_test):
        parser.error("Choose --output, --check or --self-test")


if __name__ == "__main__":
    main()
