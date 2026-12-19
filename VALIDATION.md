# Validation Summary

This document describes how kicad-happy is tested and validated. Every change to the analysis engine is verified against a corpus of real-world KiCad projects before release.

*Auto-generated on 2026-12-19 by `generate_validation_md.py`.*

## Why this matters

Hardware design review tools must be trustworthy. A false negative (missed bug) can cost a board respin ($5K-$50K). A false positive (phantom warning) erodes trust until engineers ignore the tool entirely. kicad-happy addresses both through large-scale automated validation that no human reviewer could replicate.

## Test corpus

The [test harness](https://github.com/aklofas/kicad-happy-testharness) contains 6,130 open-source KiCad projects — the kind of designs real engineers actually build.

**Corpus diversity:**

| Dimension | Coverage |
|-----------|----------|
| Project types | Hobby boards, production hardware, motor controllers, RF frontends, battery management systems, IoT devices, audio amplifiers, power supplies, sensor boards, dev kits |
| KiCad versions | KiCad 5, KiCad 6, KiCad 7, KiCad 8, KiCad 9, KiCad 10 |
| File formats | `.kicad_sch` (S-expression), legacy `.sch` (EESchema), `.kicad_pcb` |
| Design complexity | Single-sheet through multi-sheet hierarchical, 2-layer through 6-layer |
| Component counts | 3 to 500+ components per project |
| Net complexity | Simple power supplies to multi-bus digital designs (I2C, SPI, UART, CAN, USB, Ethernet, HDMI) |

**KiCad version distribution:**

| Version | Repos |
|---------|------:|
| KiCad 5 | 2,235 |
| KiCad 6 | 1 |
| KiCad 7 | 9 |
| KiCad 8 | 1,265 |
| KiCad 9 | 1,455 |
| KiCad 10 | 373 |

A repo is counted once for each KiCad version string found in its files, so the 511 repos that hold files from more than one version appear in more than one row (KiCad 8.0 and 8.99 both count under KiCad 8); the 1,437 repos whose version the harness catalog records as unknown, empty or older than KiCad 5 are not counted.

**Category distribution:**

| Category | Repos |
|----------|------:|
| Miscellaneous KiCad projects | 2,024 |
| Keyboards | 461 |
| Synthesizers / audio | 335 |
| Motor controllers / robotics | 321 |
| LED / display | 312 |
| ESP32 | 312 |
| Arduino recreations | 301 |
| Networking / radio / SDR | 264 |
| Sensor boards / IoT | 254 |
| Retro computing | 246 |
| USB / interface adapters | 216 |
| Power / battery | 209 |
| RP2040 / Raspberry Pi | 199 |
| STM32 | 183 |
| ADC / DAC / measurement | 110 |
| *(other categories)* | 433 |

The corpus is sourced from public GitHub repositories. It is not curated for "easy" designs — it includes incomplete projects, unusual topologies, non-standard conventions, and designs with real bugs.

## What gets tested

Every analysis script runs against every applicable file in the corpus. Units that time out or crash on both the baseline and the candidate are carried as accepted baseline debt in the harness ledger (`reference/baseline_debts/`), never silently dropped.

### Crash testing

| Analyzer | Output files |
|----------|-------------|
| Schematic (`analyze_schematic.py`) | 42,100 |
| PCB (`analyze_pcb.py`) | 21,224 |
| Gerber (`analyze_gerbers.py`) | 6,067 |
| EMC (`analyze_emc.py`) | 42,100 |
| SPICE (`simulate_subcircuits.py`) | 42,100 |

The counts are output files present in the corpus tree. A new unhandled exception on any file is a release blocker; the corpus gate's `candidate_failures` count is the measured value.

### Regression assertions

Hard assertions on known-good output values. If a previously correct result changes, the assertion fails and the change must be investigated.

*Measured via `regression/run_checks.py --json` at the v3.0.3 corpus regen (`5274641`): 3,380,568 passed / 0 failed / 0 errors out of 3,380,568 (100.0000 %).*

| Category | Assertion count | Pass rate |
|----------|----------------|-----------|
| STRUCT | 1,800,690 | 100.0000 % |
| SEED | 1,576,936 | 100.0000 % |
| FND | 2,705 | 100.0000 % |
| BUGFIX | 237 | 100.0000 % |
| **Total** | **3,380,568** | **100.0000 %** |

Assertions are seeded from validated output and checked on every run. When analyzer logic changes intentionally (new fields, corrected calculations), affected assertions are re-seeded after manual verification.

### Layer 1 regression gate (pre-tag requirement)

Before any release is tagged, the harness runs the candidate over the full corpus and diffs every analyzer envelope unit by unit against a baseline: the previous release, or, for a release built in gated waves, the previous accepted candidate of each wave. Every unit that moves (FAIL, Disappeared, Downgrades, NewUnknown) must be attributed to a budget class pre-registered in the change's review record; unexplained movement, including a severity downgrade no class covers, fails the gate. The run below is the v3.0.3 release gate, `6b9767e` (the v3.0.2 release) → `5274641` against `6b9767e`, gated once over the whole release range on the v3.0.3 corpus (the v3.0.2 corpus plus two batches of new KiCad 10 / 11-dev projects and KiCad 9 → 10 upgrade pairs, added during v3.0.3). The range was built in waves (12a, 12b, 12c, 12d, 12d-2, 12d-3, 12h, 12k), each gated against the previous accepted candidate and accepted before the next began. Wave 12k (release docs) changed no output; Wave 12a moved one declared PCB diagnostics field on one new board; Waves 12b to 12h were output-changing, and a per-unit judge attributed every moved unit to a declared class or a filed finding (FULL standard + full-chain). In the run below, a unit the range moved is claimed when a wave moved it and that wave's judge claimed it, and the candidate tree equals the Wave 12k candidate tree unit for unit (normalized digests; the only 4 differences are the EMC and cross-analysis runs of the two boards whose v3.0.2 PCB run timed out, KH-1133). Records: harness `results/v303_range_gate{,_fc,_aux}/`, the wave records `results/v303_b2_gate*/` and `results/v303_w12*_gate{,_fc,_aux,_do}/`, and the per-wave verdict entries in the coordination log.

Latest run: section `v303_range_std`, 195,708 analyzer-runs. Verdict: **CLEAN — FULL standard 171,434 unit pairs (149,633 on the v3.0.2 corpus, 21,801 new): 41,653 moved (schematic 31,592, PCB 3,471, EMC 2,687, thermal 2,442, cross-analysis 1,461, Gerber 0), 13,456,449 field deltas, every moved unit claimed by a wave that moved it (12b 2,165, 12c 7,964, 12d 2,159, 12d-2 1,675, 12d-3 524, 12h 5,201, 12a 1, more than one wave 21,964), 0 unexplained; full-chain 29,873 unit pairs: 8,106 moved, 0 unexplained; 0 candidate failures, and the two v3.0.2 PCB timeouts resolved (KH-1133); SPICE-offline 1,395 / 8,778 reports moved, all following a moved schematic; text oracle 674 artefacts, each moved by a wave (the wave chain re-run on the release fixture set); `--schema` changed in the config_hash description only (12a); distributor-offline 0 / 310; Gerber `--full` 0 / 6,064**.

| Outcome | Count | Attribution |
|---------|------:|-------------|
| PASS | 145,903 | |
| FAIL | 21,265 | attributed to `wave-12b` (7,068 units), `wave-12c` (15,827 units), `wave-12d` (13,799 units), `wave-12d2` (9,707 units), `wave-12d3` (3,116 units), `wave-12h` (2,348 units) |
| Disappeared | 96,128 | 96,128 findings in 20,982 units, attributed to `wave-12b` (7,049 units), `wave-12c` (15,581 units), `wave-12d` (13,719 units), `wave-12d2` (9,639 units), `wave-12d3` (3,087 units), `wave-12h` (2,347 units) |
| Downgrades | 1,826 | 1,826 findings in 1,089 units, attributed to `wave-12b` (499 units), `wave-12c` (951 units), `wave-12d` (727 units), `wave-12d2` (621 units), `wave-12d3` (322 units), `wave-12h` (130 units) |
| Upgrades | 231 | 231 findings in 103 units, attributed to `wave-12b` (15 units), `wave-12c` (9 units), `wave-12d` (6 units), `wave-12d2` (3 units), `wave-12d3` (2 units), `wave-12h` (88 units) |
| NewKnown | 643 | 643 findings in 454 units, attributed to `wave-12b` (247 units), `wave-12c` (430 units), `wave-12d` (324 units), `wave-12d2` (395 units), `wave-12d3` (167 units), `wave-12h` (43 units) |
| NewUpgraded | 150 | 150 findings in 68 units, attributed to `wave-12b` (45 units), `wave-12c` (60 units), `wave-12d` (58 units), `wave-12d2` (33 units), `wave-12d3` (12 units), `wave-12h` (10 units) |
| NewUnknown | 47,610 | 47,610 findings in 17,605 units, attributed to `wave-12b` (5,712 units), `wave-12c` (13,064 units), `wave-12d` (11,961 units), `wave-12d2` (8,108 units), `wave-12d3` (2,016 units), `wave-12h` (2,219 units) |
| WARN | 4,268 | attributed to `resolved baseline debt` (2 units), `wave-12b` (1,031 units), `wave-12c` (2,281 units), `wave-12d` (710 units), `wave-12d2` (1,037 units), `wave-12d3` (197 units), `wave-12h` (1,015 units) |
| SKIP | 24,272 | 8 both failed, 12 dependency missing, 24,252 not applicable, 20 in the baseline ledger |

*A gate is CLEAN when every unit counted under `FAIL`, `Disappeared`, `Downgrades` or `NewUnknown` is attributed to a budget class pre-registered in the adjudication record (a zero-delta gate has none to attribute); the Attribution column names the classes that claimed each counter's units. A unit can be counted under several outcomes. `NewKnown`/`NewUpgraded` are intentional new findings; `SKIP` units have no comparable baseline.*

## Signal detector coverage

72 active schematic detectors verified against the corpus:

| Detector | Repos with hits |
|----------|----------------|
| audit_lifecycle_skipped | 6,158 |
| audit_esd_protection | 5,354 |
| detect_design_observations | 5,305 |
| audit_rail_sources | 4,747 |
| detect_decoupling | 4,391 |
| audit_datasheet_coverage | 4,337 |
| audit_sourcing_gate | 4,252 |
| audit_led_circuits | 3,297 |
| detect_power_regulators | 3,273 |
| audit_connector_ground_distribution | 3,042 |
| analyze_connectivity | 2,886 |
| detect_rc_filters | 2,785 |
| validate_pullups | 2,684 |
| detect_voltage_dividers | 2,582 |
| detect_transistor_circuits | 2,430 |
| detect_crystal_circuits | 2,004 |
| detect_protection_devices | 1,784 |
| detect_solder_jumpers | 1,503 |
| analyze_usb_compliance | 1,426 |
| suggest_certifications | 1,382 |
| validate_power_sequencing | 1,255 |
| detect_wireless_modules | 1,160 |
| detect_debug_interfaces | 1,129 |
| detect_label_aliases | 1,118 |
| audit_power_pin_dc_paths | 954 |
| detect_opamp_circuits | 857 |
| validate_usb_bus | 773 |
| detect_lc_filters | 687 |
| detect_memory_interfaces | 497 |
| detect_key_matrices | 446 |
| detect_sensor_interfaces | 428 |
| detect_level_shifters | 418 |
| validate_i2c_bus | 416 |
| detect_addressable_leds | 406 |
| detect_pwm_led_dimming | 405 |
| analyze_voltage_derating | 398 |
| validate_voltage_levels | 396 |
| detect_buzzer_speakers | 344 |
| detect_reset_supervisors | 328 |
| detect_adc_circuits | 323 |
| detect_battery_chargers | 305 |
| detect_power_path | 299 |
| detect_motor_drivers | 294 |
| detect_shorted_two_pin_components | 290 |
| detect_led_drivers | 267 |
| detect_audio_circuits | 239 |
| detect_current_sense | 225 |
| detect_clock_distribution | 223 |
| detect_rf_matching | 170 |
| detect_isolation_barriers | 160 |
| detect_bridge_circuits | 148 |
| detect_rf_chains | 138 |
| validate_can_bus | 137 |
| detect_rtc_circuits | 135 |
| detect_ethernet_interfaces | 134 |
| validate_spi_bus | 121 |
| detect_led_driver_ics | 93 |
| validate_feedback_stability | 86 |
| detect_hdmi_dvi_interfaces | 86 |
| detect_headphone_jack | 83 |
| detect_energy_harvesting | 71 |
| validate_crystal_load_caps | 69 |
| detect_integrated_ldos | 65 |
| detect_display_interfaces | 62 |
| validate_led_resistors | 56 |
| detect_thermocouple_rtd | 51 |
| audit_dnp_rate | 47 |
| detect_bms_systems | 27 |
| format_version_gate | 25 |
| detect_transformer_feedback | 23 |
| detect_i2c_address_conflicts | 22 |
| detect_lvds_interfaces | 17 |

## How to reproduce

Anyone can reproduce the validation:

```bash
# 1. Clone the harness
git clone https://github.com/aklofas/kicad-happy-testharness.git
cd kicad-happy-testharness

# 2. Clone test repos
python3 checkout.py

# 3. Run analyzers (auto-parallelizes across all CPU cores)
python3 run/run_schematic.py --resume
python3 run/run_pcb.py --resume
python3 run/run_emc.py --resume

# 4. Run regression assertions
python3 regression/run_checks.py
```

The harness requires Python 3.10+ and a checkout of the corpus repos. ngspice is optional but recommended for SPICE assertions. Use `--cross-section smoke` for a quick 20-repo validation.

## Issue tracking

All analyzer bugs found during validation are tracked with sequential IDs:

- `KH-001` through `KH-1542`: analyzer issues (1,496 filed, 1,060 closed, 436 open: 2 HIGH, 66 MEDIUM, 368 LOW; LOW-MEDIUM counts as MEDIUM)
- `TH-001` through `TH-126`: harness infrastructure issues (121 filed, 115 closed, 6 open: 6 LOW)

172 of the 1,060 closed analyzer issues have a bugfix regression guard (176 guard entries in `regression/bugfix_registry.json`): an assertion that fails if the bug returns.

## Numbers at a glance

| Metric | Value |
|--------|-------|
| Repos in corpus | 6,130 |
| Schematic files | 42,100 |
| PCB files | 21,224 |
| Gerber directories | 6,067 |
| EMC analyses | 42,100 |
| SPICE analyzer runs | 42,100 |
| Components parsed | 1,554,985 |
| Nets traced | 2,186,450 |
| Regression assertions | 3,380,568 at 100.0000 % |
| Bugfix guards | 176 |
| Closed issues | 1,060 analyzer + 115 harness |
| Open issues | 436 analyzer (2 HIGH, 66 MEDIUM, 368 LOW) + 6 harness (6 LOW) |
| Schematic detectors | 72 |
