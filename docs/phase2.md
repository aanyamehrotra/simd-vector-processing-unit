# Phase II Evaluation and Contributions

## Reproduce the submission

Run the simulation, synthesize both top levels, route five seeds for each, and compile the IEEEtran report from the repository root.

    python3 scripts/build_phase2.py

The build requires Python 3, Icarus Verilog, Yosys, nextpnr-ice40 with its device database, and pdfLaTeX with IEEEtran, PGF/TikZ, and standard LaTeX packages. The [Phase II workflow](../.github/workflows/phase2.yml) lists the Ubuntu packages and bundles the raw logs, CSVs, JSON, PDF, and page previews in its artifact. To evaluate FPGA results without LaTeX, pass the --measure-only option. Outputs are written to build/phase2/.

The checked-in [submission snapshot](../evidence/phase2/) preserves the data behind the [final report](../report/Phase_II_IEEE_Report.pdf). The snapshot comes from the [Ubuntu 24.04 Phase II workflow run](https://github.com/aanyamehrotra/simd-vector-processing-unit/actions/runs/45222586181). Resource counts come from the Yosys netlists. The clock estimate for each seed is the final post-routing value in the nextpnr log. The Lattice iCE40 HX8K CT256 run requests 25 MHz with automatic pin placement. Timing estimates cover internal register-to-register paths. Board pin constraints, external I/O delays, hardware demonstration, and power measurements are outside this evaluation. Tool releases and implementation seeds affect frequency, so use the tool version record when comparing results.

To edit the report against the recorded results, extract the [raw evidence archive](../evidence/phase2/raw_evidence.zip), place [phase2.tex](../report/phase2.tex) alongside phase2_metrics.tex and phase2_waveform.tex, and run pdflatex phase2.tex twice.

## Benchmark boundaries

The independent batch begins at the first accepted instruction and ends at the last completion. It checks 25 batches of 16 vectors per architecture and measures 47 SIMD cycles and 95 scalar cycles per batch.

The dependent chain initializes an accumulator in register 0 and constants in registers 1 to 3, then executes 64 in-place updates. Each request reads the previous completed result, cycles across all five operations, and rotates among the constants. Timing begins at the first accepted instruction and ends at the last completion. SIMD takes 191 cycles and scalar takes 383. Both produce final accumulator 0x7F90FF59.

The host-loaded batch writes two operands through the host port for each of 64 vectors. Timing begins at the first host write and ends at the last completion. SIMD takes 319 cycles and scalar takes 511. This measurement includes the two operand loads per vector. It excludes external memory and software overhead.

## Individual contributions

The table lists implementation work evidenced by the original commits. Commit authorship and a team member's ongoing Phase II participation are separate records. Phase II technical changes and the final report were prepared with Codex assistance through the repository owner's authorized session.

| Team member | Recorded work | Representative commits |
|---|---|---|
| Vachan Gupta | Lane ALU and directed and exhaustive ALU testing | [54ab4fe](https://github.com/aanyamehrotra/simd-vector-processing-unit/commit/54ab4fe) |
| Aditya Srivastava | Vector register file, controller, and component testbenches | [b5bb333](https://github.com/aanyamehrotra/simd-vector-processing-unit/commit/b5bb333) |
| Aanya Mehrotra | SIMD top-level integration, integrated verification, and architecture documentation | [d949f49](https://github.com/aanyamehrotra/simd-vector-processing-unit/commit/d949f49), [f58db9b](https://github.com/aanyamehrotra/simd-vector-processing-unit/commit/f58db9b), [5da48b8](https://github.com/aanyamehrotra/simd-vector-processing-unit/commit/5da48b8) |
| Abhay | Scalar baseline, integrated verification, matched workload benchmark, and simulation workflow | [b951f98](https://github.com/aanyamehrotra/simd-vector-processing-unit/commit/b951f98), [b9873df](https://github.com/aanyamehrotra/simd-vector-processing-unit/commit/b9873df), [a53ccdf](https://github.com/aanyamehrotra/simd-vector-processing-unit/commit/a53ccdf), [c1dc018](https://github.com/aanyamehrotra/simd-vector-processing-unit/commit/c1dc018) |

Use GitHub commits, pull requests, and reviews from each member's own account to document any further Phase II work. The repository history is the evidence of work completed or reviewed by each individual.
