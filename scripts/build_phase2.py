"""Run the Phase II regression, FPGA sweep and IEEEtran report build."""

import argparse
import csv
import json
from pathlib import Path
import re
import shutil
import statistics
import subprocess

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
OUT = BUILD / "phase2"
TOPS = ("simd_top", "scalar_top")
SEEDS = (1, 2, 3, 4, 5)
TESTS = (
    "alu_lane", "vector_control", "vector_regfile", "simd_top",
    "scalar_top", "performance", "phase2",
)
RTL = sorted(path.relative_to(ROOT).as_posix() for path in (ROOT / "rtl").glob("*.v"))
NUMBER = r"[0-9]+(?:\.[0-9]+)?"


def run(args, log, cwd=ROOT, append=False):
    """Save output and fail with its path if a tool returns an error."""
    print(f"{args[0]} -> {log.relative_to(ROOT)}", flush=True)
    with log.open("a" if append else "w", encoding="utf-8") as output:
        result = subprocess.run(args, cwd=cwd, stdout=output, stderr=subprocess.STDOUT)
    if result.returncode:
        raise SystemExit(f"{args[0]} returned {result.returncode}. See {log}.")
    return log.read_text(encoding="utf-8", errors="replace")


def simulate():
    for unit in TESTS:
        executable = f"build/phase2/{unit}.vvp"
        run(["iverilog", "-g2012", "-Wall", "-s", f"tb_{unit}", "-o", executable,
             *RTL, f"tb/tb_{unit}.v"], OUT / f"{unit}_compile.log")
        log_name = "phase2_workload.log" if unit == "phase2" else f"{unit}.log"
        log = run(["vvp", executable], OUT / log_name)
        expected = r"^PASS:" if unit == "alu_lane" else rf"^PASS tb_{unit}\b"
        if not re.search(expected, log, re.MULTILINE) or re.search(r"\bFAIL\b", log):
            raise ValueError(f"Missing PASS or unexpected FAIL in {log_name}")
    shutil.copyfile(ROOT / "performance.csv", OUT / "performance.csv")
    shutil.copyfile(BUILD / "phase2_workloads.csv", OUT / "workloads.csv")


def check_count(unit):
    log = (OUT / f"{unit}.log").read_text()
    return int(re.search(r"(\d+) checks", log).group(1))


def simulation_results():
    with (OUT / "performance.csv").open(newline="") as stream:
        independent = [{k: int(v) for k, v in row.items() if k != "speedup"}
                       for row in csv.DictReader(stream)]
    with (OUT / "workloads.csv").open(newline="") as stream:
        workloads = {row.pop("workload"): {k: int(v) for k, v in row.items()}
                     for row in csv.DictReader(stream)}
    if {(r["trial"], r["opcode"]) for r in independent} != {
        (trial, op) for trial in range(5) for op in range(5)
    } or len(independent) != 25:
        raise ValueError("Incomplete independent workload coverage")
    fixed = {
        "vectors": 16, "simd_latency_cycles": 2, "scalar_latency_cycles": 5,
        "simd_batch_cycles": 47, "scalar_batch_cycles": 95, "elements": 64,
    }
    if any(row[key] != expected for row in independent for key, expected in fixed.items()):
        raise ValueError("Independent batch dimensions or timing changed")
    new = {"resident_chain": (191, 383), "host_loaded": (319, 511)}
    if set(workloads) != set(new):
        raise ValueError("Missing Phase II workload")
    for name, (simd, scalar) in new.items():
        if workloads[name] != {
            "vectors": 64, "elements": 256, "simd_cycles": simd, "scalar_cycles": scalar
        }:
            raise ValueError(f"Unexpected data for {name}")
    log = (OUT / "phase2_workload.log").read_text()
    accumulator = re.search(r"final accumulator ([0-9a-f]{8})", log).group(1)
    return {
        "testbenches": list(TESTS),
        "alu_checks": check_count("alu_lane"),
        "simd_checks": check_count("simd_top"),
        "scalar_checks": check_count("scalar_top"),
        "independent_batches": len(independent),
        "independent_vectors_per_design": sum(row["vectors"] for row in independent),
        "independent_batch": fixed,
        "phase2_workloads": workloads,
        "resident_final_accumulator_hex": accumulator,
    }


def route(top):
    netlist = f"build/phase2/{top}.json"
    run(["yosys", "-p", f"read_verilog {' '.join(RTL)}; synth_ice40 -top {top} "
         f"-json {netlist}; check -assert; stat"], OUT / f"{top}_synth.log")
    cells = json.loads((ROOT / netlist).read_text(encoding="utf-8"))["modules"][top]["cells"]
    types = [cell["type"] for cell in cells.values()]
    mapped = {
        "lut4": types.count("SB_LUT4"),
        "flip_flops": sum(kind.startswith("SB_DFF") for kind in types),
        "carry": types.count("SB_CARRY"),
        "bram": types.count("SB_RAM40_4K"),
    }
    if not mapped["lut4"] or not mapped["flip_flops"]:
        raise ValueError(f"{top} has no implemented LUT or register logic")
    results = []
    for seed in SEEDS:
        log = run(["nextpnr-ice40", "--hx8k", "--package", "ct256", "--seed", str(seed),
                   "--freq", "25", "--pcf-allow-unconstrained", "--json", netlist,
                   "--asc", f"build/phase2/{top}_seed{seed}.asc"],
                  OUT / f"{top}_seed{seed}_pnr.log")
        frequency_samples = re.findall(
            rf"Max frequency for clock '([^']+)': ({NUMBER}) MHz", log
        )
        if len({clock for clock, _ in frequency_samples}) != 1 or "Routing complete" not in log:
            raise ValueError(f"Expected one routed clock in {top} seed {seed}")
        # nextpnr prints an estimate after placement and a final value after routing.
        freq = float(frequency_samples[-1][1])
        packed = {}
        for name in ("ICESTORM_LC", "ICESTORM_RAM", "SB_IO", "SB_GB"):
            match = re.search(rf"\b{name}:\s*(\d+)\s*/\s*(\d+)", log)
            if match is None:
                raise ValueError(f"Missing {name} in {top} seed {seed}")
            packed[name] = {"used": int(match[1]), "available": int(match[2])}
        results.append({"seed": seed, "routed_internal_fmax_mhz": freq, "packed": packed})
    return {"mapped": mapped, "routes": results}


def write_timing_csv(fpga):
    with (OUT / "timing.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["seed", "simd_routed_internal_fmax_mhz", "scalar_routed_internal_fmax_mhz"])
        for index, seed in enumerate(SEEDS):
            writer.writerow([seed, *(f'{fpga[top]["routes"][index]["routed_internal_fmax_mhz"]:.2f}'
                                     for top in TOPS)])


def write_tex(sim, fpga):
    lines = []

    def macro(name, value):
        lines.append(rf"\newcommand{{\{name}}}{{{value}}}")

    for macro_name, key in [("AluChecks", "alu_checks"), ("SimdChecks", "simd_checks"),
                            ("ScalarChecks", "scalar_checks")]:
        macro(macro_name, f"{sim[key]:,}")

    workloads = sim["phase2_workloads"]
    independent = sim["independent_batch"]
    for prefix, vector, scalar in [
        ("Independent", independent["simd_batch_cycles"], independent["scalar_batch_cycles"]),
        ("Chain", workloads["resident_chain"]["simd_cycles"],
         workloads["resident_chain"]["scalar_cycles"]),
        ("Host", workloads["host_loaded"]["simd_cycles"], workloads["host_loaded"]["scalar_cycles"]),
    ]:
        macro(prefix + "Simd", vector)
        macro(prefix + "Scalar", scalar)
        macro(prefix + "Speedup", f"{scalar / vector:.3f}")

    for prefix, top in zip(("Simd", "Scalar"), TOPS):
        sample = fpga[top]
        for macro_name, key in [("Luts", "lut4"), ("Ffs", "flip_flops"),
                                ("Carry", "carry"), ("Ram", "bram")]:
            macro(prefix + macro_name, sample["mapped"][key])
        routes = sample["routes"]
        frequencies = [route["routed_internal_fmax_mhz"] for route in routes]
        macro(prefix + "Packed", routes[0]["packed"]["ICESTORM_LC"]["used"])
        for name, value in [("SeedOne", frequencies[0]), ("Min", min(frequencies)),
                            ("Median", statistics.median(frequencies)), ("Max", max(frequencies))]:
            macro(prefix + name, f"{value:.2f}")

    rows = [
        f'{seed} & {fpga[TOPS[0]]["routes"][i]["routed_internal_fmax_mhz"]:.2f}'
        f' & {fpga[TOPS[1]]["routes"][i]["routed_internal_fmax_mhz"]:.2f} \\\\'
        for i, seed in enumerate(SEEDS)
    ]
    macro("TimingRows", "\n".join(rows))
    (OUT / "phase2_metrics.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")


def render(engine):
    shutil.copyfile(ROOT / "report" / "phase2.tex", OUT / "phase2.tex")
    shutil.copyfile(ROOT / "evidence" / "simd_add_waveform.pdf", OUT / "simd_add_waveform.pdf")
    if engine == "tectonic":
        run(["tectonic", "--keep-logs", "phase2.tex"], OUT / "report_compile.log", cwd=OUT)
    else:
        for attempt in range(2):
            run(["pdflatex", "-halt-on-error", "-interaction=nonstopmode", "phase2.tex"],
                OUT / "report_compile.log", cwd=OUT, append=bool(attempt))
    log = (OUT / "phase2.log").read_text(encoding="utf-8", errors="replace")
    if re.search(r"Overfull|undefined references|Citation .* undefined", log):
        raise ValueError(f"Inspect LaTeX warnings in {OUT / 'phase2.log'}")
    (OUT / "phase2.pdf").replace(OUT / "Phase_II_IEEE_Report.pdf")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=("pdflatex", "tectonic"), default="pdflatex")
    parser.add_argument("--measure-only", action="store_true", help="Skip PDF compilation")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    simulate()
    sim = simulation_results()
    fpga = {top: route(top) for top in TOPS}
    for index, tool in enumerate((["iverilog", "-V"], ["yosys", "-V"], ["nextpnr-ice40", "--version"])):
        run(tool, OUT / "tool_versions.txt", append=bool(index))
    results = {
        "target": {
            "device": "Lattice iCE40 HX8K", "package": "CT256", "requested_clock_mhz": 25,
            "pin_placement": "automatic", "external_io_delay_constraints": False,
        },
        "simulation": sim,
        "fpga": fpga,
    }
    (OUT / "results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    write_timing_csv(fpga)
    write_tex(sim, fpga)
    if not args.measure_only:
        render(args.engine)
    print(f"PASS Phase II build. Results in {OUT}.")


if __name__ == "__main__":
    main()
