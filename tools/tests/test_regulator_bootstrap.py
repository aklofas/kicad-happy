"""A switching regulator reports a bootstrap when a pin is named only as one (BST, BOOT, BTST,
VBST, CBOOT) or is named CB / BS / HB / BOOST / VB with a capacitor, directly or behind a
small resistor, to the part's own switch pin. A microcontroller's BOOT pins are not one, and
the bootstrap names alone do not make a part a regulator."""
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from kicad_types import build_analysis_context  # noqa: E402
from signal_detectors import detect_design_observations, detect_power_regulators  # noqa: E402


def _ctx(parts, wiring, rails):
    """*parts*: (ref, type, value, lib_id); *wiring*: net -> [(ref, pin number, pin name, pin type)]."""
    comps = [{"reference": r, "type": t, "value": v, "lib_id": lib, "pins": []} for r, t, v, lib in parts]
    by_ref = {c["reference"]: c for c in comps}
    nets = {}
    for net, pins in wiring.items():
        nets[net] = {"name": net, "pins": [], "point_count": 0, "no_connect": False,
                     "has_pwr_flag": False, "labels": []}
        for ref, num, name, ptype in pins:
            nets[net]["pins"].append({"component": ref, "pin_number": num, "pin_name": name,
                                      "pin_type": ptype})
            by_ref[ref]["pins"].append({"number": num, "name": name})
    return build_analysis_context(comps, nets, {}, known_power_rails=set(rails))


def _buck(value, boot_name, cap=True, series=None, extra_pins=()):
    """U1 *value*: VIN on +12V, SW into L1 to +3V3, FB, and *boot_name* on BOOT_NODE with C1
    100 nF to SW (behind R1 *series* when given; no C1 when *cap* is false)."""
    parts = [("U1", "ic", value, "Custom:" + value), ("L1", "inductor", "4.7uH", "Device:L")]
    wiring = {"+12V": [("U1", "1", "VIN", "power_in")],
              "SW": [("U1", "2", "SW", "output"), ("L1", "1", "", "passive")],
              "+3V3": [("L1", "2", "", "passive")],
              "FB": [("U1", "3", "FB", "input")],
              "GND": [("U1", "4", "GND", "power_in")],
              "BOOT_NODE": [("U1", "5", boot_name, "passive")]}
    for i, (name, net) in enumerate(extra_pins):
        wiring.setdefault(net, []).append(("U1", str(10 + i), name, "bidirectional"))
    if cap:
        parts.append(("C1", "capacitor", "100nF", "Device:C"))
        cap_net = "BOOT_NODE"
        if series:
            parts.append(("R1", "resistor", series, "Device:R"))
            wiring["BOOT_NODE"].append(("R1", "1", "", "passive"))
            wiring["BOOT_RC"] = [("R1", "2", "", "passive")]
            cap_net = "BOOT_RC"
        wiring[cap_net].append(("C1", "1", "", "passive"))
        wiring["SW"].append(("C1", "2", "", "passive"))
    return _ctx(parts, wiring, ("+12V", "+3V3"))


def _bootstrap(ctx):
    regs = detect_power_regulators(ctx, [])
    observed = [o for o in detect_design_observations(ctx, {"power_regulators": regs})
                if o.get("category") == "switching_regulator"]
    return ([(r["ref"], r.get("has_bootstrap", False)) for r in regs],
            [(o["component"], o["has_bootstrap"]) for o in observed])


class BootstrapByItsCapacitor(unittest.TestCase):
    def test_cb_pin_with_a_capacitor_to_sw_is_a_bootstrap(self):
        self.assertEqual(_bootstrap(_buck("LMR51430", "CB")), ([("U1", True)], [("U1", True)]))

    def test_bs_pin_behind_a_small_resistor_is_a_bootstrap(self):
        # TX4138: BS - 5.1 ohm - C1 - SW
        self.assertEqual(_bootstrap(_buck("TX4138", "BS", series="5.1")),
                         ([("U1", True)], [("U1", True)]))

    def test_charger_style_names_are_a_bootstrap_by_name(self):
        for name in ("BTST", "VBST", "CBOOT"):
            self.assertEqual(_bootstrap(_buck("BUCK", name, cap=False)),
                             ([("U1", True)], [("U1", True)]), name)


class NoBootstrap(unittest.TestCase):
    def test_cb_pin_without_a_capacitor_is_not_a_bootstrap(self):
        self.assertEqual(_bootstrap(_buck("LMR51430", "CB", cap=False)),
                         ([("U1", False)], [("U1", False)]))

    def test_microcontroller_boot_pin_with_a_capacitor_is_not_a_bootstrap(self):
        # A motor-control MCU with GPIO ports A and B: its BOOT1 is not the converter's bootstrap
        ctx = _buck("STSPIN32F0", "BOOT1", extra_pins=(("PA0", "IO0"), ("PB0", "IO1")))
        self.assertEqual(_bootstrap(ctx)[0], [("U1", False)])


if __name__ == "__main__":
    unittest.main()
