# Changelog

All notable changes to kicad-happy are documented here.

This project follows [Semantic Versioning](https://semver.org/). Each release is validated against a [corpus of 6,100+ real-world KiCad projects](VALIDATION.md) before tagging.

---

## v3.0.4 — unreleased

### Changed

- JLCPCB skill: the rotation offset table is marked as an unverified rule of thumb to check in JLCPCB's placement preview.
- The fab release gate's text report lists the checks that did not run and says that hole clearance and most other KiCad DRC rules are not checked; a PASS now reads 'every check that ran passed'.
- The fab release gate warns when fewer than 90 % of annotated footprints show their reference designator on silkscreen (a failure with `--strict`).
- With LTspice as the selected simulator, `analyze_emc.py --spice-enhanced` now gets its PDN impedance sweep from LTspice instead of silently using the analytical model.
- Datasheet sync and `fetch_datasheet_* --search`: a part name ending in a digit no longer matches a longer number that continues it with digits (LM3580 for LM358, LM7805 for LM78) unless two or more digits are followed by a letter (LM7805CT); such a name is reported as not found.
- The GitHub Action warns and exits 0 when the repository holds no schematic or PCB; since v2.2.1 it failed and asked for the inputs.
- Without the `pcb` input, when the schematic's folder holds several PCBs and none has the schematic's name, the GitHub Action stops and lists them instead of taking the first.
- Without the `pcb` input, the GitHub Action now pairs the schematic with the PCB of the same name also when the `schematic` input is set or no single project file names the schematic; in those cases it took the first PCB in the folder.
- The GitHub Action no longer picks a KiCad autosave file (`_autosave-*`) as the PCB.
- KiCad 5 schematics: a sheet analysed on its own that has no symbol cache of its own is now read as its project's root schematic is read: with that root's cache and the `sym-lib-table` beside it. The parts the cache holds get their pins, and the sheet's findings and diagnostics change. When several roots with a cache use the sheet, only the symbols their caches define alike are kept, and the table is the nearest root's. Libraries found only from the sheet (its `LIBS:` lines, a `sym-lib-table` in its own folder, a bare name in a table) are no longer searched, so a symbol that the root's cache and table do not supply is left without pins or read from the built-in pin table. Because its parts now have pins, such a sheet can report as missing what the rest of the project holds: a rail's source (RS-001), a pull-up (PU-001, PR-001) or a connector's ground pin (CG-AUD). Read the project from its root schematic to judge those. A sheet with its own cache, or one that no root schematic with a cache in its folder or the five folders above refers to, is read as before.
- KiCad 5 schematics that still hold parts whose pins could not be read: a PP-001 or RS-002 error is reported as a warning, because a part with no pins may be the missing source or path; the description says so. A lowered RS-002 also says `confidence: heuristic`.
- A KiCad 5 sub-sheet analysed on its own, without a symbol cache of its own, when a root schematic with a cache in its folder or the five folders above uses it: a PP-001 or RS-002 error (missing path or source) and a PR-001 error (I2C line with no pull-up) are reported as warnings, because the rest of the project is not read; the description says so, and a lowered RS-002 says `confidence: heuristic`. An RS-001 warning (rail has no declared source) says `confidence: heuristic` too; its severity and text do not change, and the run's `trust_level` can fall with it. Some of the lowered errors are errors of the whole project too: analyse the root schematic, which reports them as errors (PP-001 and RS-002 only when it holds no parts whose pins could not be read).
- KiCad 5 schematics: a sheet file that a sheet symbol names and that does not exist now gives one warning, in the analyzer's `diagnostics` and on stderr, and on stderr from the BOM manager; it was skipped silently. Also, a sheet file name written with backslashes is now found.
- KiCad 5 schematics: a net with several labels is named after the label KiCad 4.0.3 to 5.1 picks: a global label first, then a power symbol; among the labels of sheets the shallowest sheet, there a hierarchical label before a local one, then the lower text as written (case-sensitive), then the lower sheet path. KiCad also offers the name of a part's hidden power-input pin, at a power symbol's rank; the analyzer does not use that name. Net names can change on KiCad 5 designs with hierarchical labels, with several sheets, or with `/` in a label's text, and a finding that judges a net by its name (RS-001 among them) follows the new name.
- KiCad 5 schematics: the output's `diagnostics` now carries one record saying that some of the KiCad 6+ analyses were not run for this format, and the run prints it on stderr. SKILL.md names the main ones.
- A schematic or board that parses but still holds merge-conflict markers (`<<<<<<<` … `>>>>>>>` lines) now gives a warning in `diagnostics` and on stderr, and on stderr from the BOM manager for a KiCad 5 `.sch`. The file is read as it stands, as before, so parts of both sides can be in the result. A KiCad 5 sheet in which every marker comes directly after a `Text` line is not reported.
- KiCad 5 schematics that still hold parts whose pins could not be read: an RS-001 warning (rail has no declared source) always says `confidence: heuristic`, because the source may be one of those parts; its severity and text do not change, and the run's `trust_level` can fall with it.
- `bus_topology.unresolved[]` no longer reports `duplicate_hier_port`.
- A sheet that another schematic in the folder uses is treated as a sub-sheet, also when it keeps `symbol_instances`; a KiCad autosave copy does not count as a user. A used file that has a project file of its own, or that a project in the folder declares as a top-level sheet, stays a root unless it has sheets of its own and no `symbol_instances`. The analyzer reads the design from the root of a project in that folder, or up to five folders above it, whose sheets reach it, or else from the top sheet in that folder that uses it; under `--no-hierarchy` it reads the sheet alone with a warning. When several projects in a folder use a sheet, the first by name is taken.
- When a sub-sheet is read from a root that looks like a sheet of a larger design, or that is not the root of a project and has hierarchical labels on its own page, `hierarchy_warning` says so: nothing above it was read, so nets that leave it may look unconnected or undriven.
- A schematic that looks like a sub-sheet of the folder's project (it has no sheets, no `symbol_instances` and no project file of its own, and no project in the folder declares it as a top-level sheet) but that no schematic uses is analysed on its own with a warning, not as part of that project. In a folder with no project file, a flat schematic that no schematic uses and that has no hierarchical labels gets no warning, as before.
- A board whose zones have no fill now gives a warning in `diagnostics` and on stderr: the checks of zone copper at component pads and, with `--full`, of return paths are skipped, which was not reported before. Other checks may still count such a zone as copper; without `--full`, a net with a zone counts as routed. Fill all zones in KiCad and save the board.
- The schematic analyzer's `inputs` block now lists every sheet file of a multi-sheet design, with a hash for each, so a change in a sub-sheet shows as a changed design in `diff_analysis.py`. With `--analysis-dir`, re-running the analyzer after any edit to a sub-sheet drops the run's results that were built from the older schematic output (EMC, thermal, cross-analysis, SPICE, lifecycle). For a multi-sheet design this also happens once on the first re-run of a run cached by an earlier version. An earlier version's output of such a design holds the hash of only one sheet file; when that file and the configuration are unchanged but the results differ, `diff_analysis.py` says that it cannot tell whether the analyzer or an edit to another sheet is the cause.
- LB-001 now gives one finding for all nets that carry the same global and hierarchical label names drawn in the same sheet files, lists each net and says in its text how many there are: the nets of a sheet used several times, and nets that join the same ports of several sheet symbols. A net that holds a sheet pin with no label of its name in its sheet keeps a finding of its own. Designs with repeated sheets show fewer LB-001 findings, and the run's `trust_level` can fall with it; `label_count` counts distinct labels (name and type).
- LR-001: an LED drawn straight across a supply with no series resistor is a warning, not an error, when its symbol gives its two pins only numbers and no names; the text says that its polarity is unverified and what can go wrong either way round.
- A pin named `~` in a schematic saved before KiCad's 20250318 format, or in a KiCad 5 schematic, is read as a pin with no name, as KiCad reads it. Pin names in `nets`, `components`, `ic_pin_analysis` and elsewhere in the output, and in finding texts, change from `~` to empty.
- `connected_to` in `ic_pin_analysis` and `transistor_pin_analysis` pin entries lists at most the first 16 neighbours of a pin; `nets.<net>.pins` lists every pin of the net. On large designs the output shrinks.

### Fixed

- A malformed number in a board or schematic (`nan`, `inf`, `1e400`, `1.2.3`) in a point, width, size, clearance, angle or design-rule value is read as 0 with one diagnostic, instead of writing NaN or Infinity into the JSON or stopping with a traceback.
- A non-numeric `roundrect_rratio` no longer stops the PCB analyzer; the pad is read with the default corner ratio and a diagnostic is recorded.
- A polygon arc missing its start, mid or end point is reported as a diagnostic instead of being read silently.
- KiCad 10 counterbores and countersinks on pads and vias now cut the zone connections on the copper layers they reach, as KiCad does, so connectivity and RT-001 see the split.
- ADC resolution: `AD7606C_18` and `AD7606C 18` read as 18-bit, and MAX11606 to MAX11609 as 10-bit.
- LR-001 no longer reports a missing current-limiting resistor on the other LEDs of a string wired backwards across a rail, unless the rail is named negative (VEE, V-) and no negative voltage is known for it.
- Install guide: the Python-version section names the `TypeError` that Python 3.9 raises.
- With `-o /dev/stdout` the analyzers keep their analysis folder in `./analysis`, as without `-o`, instead of trying to write into `/dev`.
- The analysis manifest's `scripts` entry lists every analyzer whose output is in the run, not only the last one.
- A Gerber hash key that cannot name a file (a NUL byte or an unencodable character) no longer stops the analysis cache.
- Gerber outputs record absolute input paths, so the analysis cache can check them from any folder.
- `fab_release_gate.py --text --output` writes the JSON file as well as printing the text report; it wrote no file before.
- Deep review no longer takes a datasheet named for a longer part number listed in the manifest; for a listed part whose datasheet file is gone it accepts only `<MPN>.pdf`, not another file whose name starts with the part number.
- LTspice: generated measurements use LTspice's own functions and keep RISE/FALL, and results are read from the deck's `.log` (UTF-8 or UTF-16): a WHEN result is the crossing point, an AC value is converted from LTspice's dB-and-angle form, and a failed measurement is missing rather than a number.
- LTspice under Wine: an absolute deck path is passed in its Windows form, `WINEPREFIX` and a single-user install are searched, an `LTSPICE_PATH` that names an `.exe` runs through wine, and Wine's debug output is off unless `WINEDEBUG` is set.
- BOM manager: `--recursive` reads every top-level sheet of a KiCad 10 project that declares several, as KiCad does.
- BOM manager: `export --add-distributor` warns about a distributor name it does not know instead of dropping it silently.
- BOM manager: the LCSC order summary counts one board's parts; the JLCPCB BOM it writes lists designators, not quantities.
- `edit_properties` and `sync_datasheet_urls` find Value, Footprint, Datasheet and Description in any letter case, as the BOM reader does, instead of adding a second property.
- BOM manager: a multi-unit part is listed DNP when any of its units is DNP, as in KiCad's BOM.
- Lifecycle audit: uses the datasheet sync's part-number test, so values such as `100nF 50V` are not queried; a part number without digits is checked when the part has a DigiKey or Mouser number, and parts left unchecked are named.
- Lifecycle audit: Mouser requests are spaced at least 2 s apart (Mouser allows 30 a minute), whatever `--delay` is.
- Lifecycle audit: active (LC-ACT) and temperature (LT-001) findings carry a description.
- Lifecycle audit and the SPICE spec fetcher: a malformed DigiKey token response no longer crashes them or passes an empty token on.
- Datasheet sync: an MPN property naming a TI base part (TPS61023) accepts its orderable number with a package code (TPS61023DRLR).
- Datasheet sync: with `pdftotext` installed, a datasheet already on disk is re-checked against its part number; a changed verdict is recorded, a worse one with a warning, and the file is kept. An MPN field that lists alternatives is checked against each.
- `format-report --severity` accepts any letter case and warns on an unknown value instead of silently reporting everything; an analysis file that does not hold a JSON object is skipped with a warning; such a file stopped the report with a traceback unless its value was empty, zero, `false` or `null`, and an unreadable file was skipped silently.
- Datasheet verification reads pdftotext's output as UTF-8 whatever the system's code page, and falls back to the raw scan when pdftotext cannot be run; output the code page could not decode, or a pdftotext the system refused to run, used to fail the check.
- `_smoke_v14_roundtrip.py --help` prints usage instead of running the test.
- datasheet_verify's error for mixing a positional path with flag mode names `--self-consistency` too.
- `diff_analysis.py --analysis-dir --type deep_review` explains that the deep review result is one file per project and how to compare two, instead of failing on a missing per-run file; with `--trend` it gives the same error instead of an empty trend.
- Datasheet lookup checks (AM-001, OV-001, TJ-001, EX-001) read a multi-condition limit at 25 °C DC, or its worst case when no entry matches, not the first entry; OV-001 reads the recommended minimum and maximum each that way.
- A datasheet extraction scored below 60, or not scored, is named once in `diagnostics` when the lookup checks skip it.
- `cross_verify`: a decoupling cap with no measured pad distance to an IC on its rail is measured against a fitted connector on that rail when the connector is nearer.
- `what_if --suggest-fixes` proposes the feedback-divider fix for an inverting regulator's negative rail. It proposes none when the rail's name and the computed output have opposite signs.
- `what_if.py --spice` with LTspice or Xyce selected says once that it needs ngspice, and how to select it, instead of repeating an internal warning per subcircuit.
- Datasheet sync (DigiKey, Mouser): a datasheet renamed to its descriptive file name is recorded in the manifest at once; a run that then stopped on an authentication error left the manifest naming the old file.
- AM-001 no longer compares a pin's voltage with a current rating listed among the pin's absolute maximum ratings.
- `fab_release_gate.py` reports an `--output` path it cannot write in one line instead of a traceback.
- KiCad 5 schematics without their libraries: a built-in pin that already sits on a power symbol, a library part's pin, a label, a no-connect marker or a junction is no longer moved to a nearby wire end, and the wire end it would have been moved to is not given to a farther pin unless a fitted part takes it; a resistor, unpolarized capacitor, inductor, crystal or push button with neither pin on a connection is placed by fitting both pins to free wire ends, along or across its built-in direction, when exactly one such placement exists, no wire run joins its two ends and no other part's fit wants either end; a pin nearer to a wire end that went to a fitted part than to any free end moves only to another end of the same wire run.
- KiCad 5 schematics: a library that lies beside the project as `<nickname>.lib` is read when the project's library table has no entry for that nickname; a symbol the project's symbol cache holds under that nickname keeps the cache's definition.
- KiCad 5 schematics without their libraries: most KiCad 5.1 stock regulators get their stock symbol's pins, unless the part's wires show it was drawn with another symbol; `pin_source_coverage` counts them under `builtin_fallback`.
- KiCad 4 schematics without their libraries: the built-in symbols used for the library ids `LED` and `DIODESCH` (no library nickname) no longer name their pins A and K, because KiCad 4 libraries number `LED` either way round and `DIODESCH` the other way round from the built-in symbol; where LR-001 judges such an LED drawn straight across a supply, it gives the polarity-unverified warning, whichever way round it is drawn.
- KiCad 5 schematics: a power symbol with one pin that is not at the symbol's origin now names the net at its pin, when the project's symbol cache holds the symbol under the symbol's library id and the library that the project's table gives for that id, if any, does not define its pin or its power flag differently.
- KiCad 5 schematics: `labels[].angle` carries the label's orientation, and a sheet pin's side, with the values a KiCad 6+ file gives; it was always 0.
- KiCad 5 schematics: bus wires are read. A bus label or bus sheet pin such as `D[0..7]` is no longer a net of its own and no longer names or joins the wires it sits on; it stands for its members `D0` to `D7`. A bus label's member joins the labels of its name on the label's sheet, members that share a bus and an index are one net whatever their names, a bus sheet pin's member meets the hierarchical label or bus member of its name in the pin's sheet (the sheet block needs its timestamp, as KiCad writes it), and a member of a global bus label meets the same member of the global bus labels on other sheets, as in KiCad 5. The name of a net joined this way can differ from KiCad's: it keeps a local label's spelling (`drd13`) where KiCad takes the global bus member's (`DRD13`), and it has no sheet path (`HDMI_D2_P` for KiCad's `/HDMI/HDMI_D2_P`) when no other net has its name. Checks that look a net up on the board by name, such as EMC's differential-pair checks, then do not report on it.
- KiCad 5 schematics without their libraries: the built-in `Q_PMOS_GSD` and `Q_PNP_BEC` symbols have pins 2 and 3 where KiCad's symbols have them; source and drain, and emitter and collector, were on each other's nets.
- KiCad 5 schematics without their libraries: the built-in `SW_Push`, `Crystal_GND24` and `R_PACK4` symbols have their pins where KiCad's symbols have them: 200 mil from the button's centre instead of 300, the crystal's pins 2 and 4 the other way round, and the resistor pack's pins 200 mil higher.
- KiCad 5 schematics read without the library of their `PWR_FLAG` symbols (KiCad's `power` library): a `PWR_FLAG` now marks its net as driven, so RS-001, PP-001, RS-002 and the ERC list's `power_pin_not_driven` and `no_driver` no longer report a net for want of the flag it has. As with the library, the ERC list reports `pin_to_pin` where the flag meets another power output (error) or a bidirectional pin (warning). A flag that KiCad renamed in a rescue library (`PWR_FLAG-power`, `PWR_FLAG-RESCUE-...`) is still not read when that library is missing.
- Schematic buses: a bus wire with no bus label takes its members from the sheet pin KiCad picks (an output-shaped pin, then the first by name), and those members join the sheet's nets of the same name, unless a global bus label on the sheet carries the pin's name or, for a group bus, another bus on the sheet does.
- A bus wire that carries only plain-named sheet pins or hierarchical labels joins them as one net, unless one of the pins leads to a bus in its sheet.
- Schematic buses: a sheet pin and a hierarchical label link a parent and a child bus by name, a plain-named pin or label too where it lies on a bus wire, and every hierarchical label of that name is linked. The members follow the bus label that drives the chain; a vector maps onto a group that drives it by member name, then by position. A bus wire with no bus label takes the bus its sheet pins lead to, but a plain-named hierarchical label on that wire does not carry the bus up to the parent sheet.
- Schematic buses: a bus-named label, hierarchical label or sheet pin on an ordinary wire, or on no wire, now forms a bus as it does in KiCad, unless a plain-named label, a power symbol or a hidden power-input pin on the same net outranks it. A name that holds a `${...}` text variable is not read as a bus there. A bus wire follows the same rule: where a plain-named label on it outranks its bus-named items (a global label, then a local, then a hierarchical one, a sheet pin last, and the lower name at equal rank) the wire is a net, so no bus member joins it there by name or by bus entry, and a bus-named sheet pin or hierarchical label on it carries the net to the other sheet where that side is a net too. The plain-named labels, hierarchical labels and sheet pins on such a wire are one net, also on a bus wire that carries no bus-named item. As in KiCad, the net becomes the first member of a bus on its sheet that carries the name of a bus label on the wire, and takes that member's name, unless a global label or a global power pin (of a power symbol or a hidden power-input pin) drives it. Limits: bus members in the sheets on either side of such a wire are still joined with each other through it, where KiCad keeps them apart unless a bus label in one of those sheets outranks the plain one; a component pin on the end of a bus wire and a net wire that a junction joins to it are not part of the net; an ordinary wire with an outranked bus label does not become a bus member; a bus-named sheet pin and a plain-named one are not ranked against each other, so a bus wire with no label between two such pins stays a bus where KiCad ranks the plain-named one first (an output-shaped pin, then the lower name) and makes it a net.
- Schematic buses: a bus that ends on the middle of another bus is no longer joined to it just by touching it: a bare end and a bus entry do not join the two, as in KiCad, and several bus ends that meet on the middle of a bus join each other only. A junction or a label exactly on the point joins them, on the crossing of two buses too. Limits: a net-class directive label does not join, where KiCad joins; at a sheet pin the bus ends on it join the first bus wire in the file that the pin lies on, and KiCad's choice can differ.
- Text variables in labels and sheet pins (`${SHEETNAME}`, `${#}`, `${##}`, sheet fields, title-block and project variables) are resolved per sheet instance, as KiCad names the nets. Two instances of one sheet no longer share a net through a label such as `LDOO_${#}`, and a label such as `${Instance}.D+` meets the net it names. `${#}` and `${##}` are resolved in symbol fields as well; the page numbers are the ones KiCad 10.0.5 and later show, where a missing or repeated number is replaced on load. `${SHORT_NET_NAME(n)}` in a symbol value shows the name of the net on that pin, or stays as written when the net has no name. In a project with several top-level sheets `${#}` and `${##}` stay as written.
- NT-001 reports a net whose only pin is a stacked pin; each contact of the pin used to count as a pin of its own.
- `bom_manager` marks the same parts DNP or out of the BOM as `analyze_schematic` where a rule area decides it: a symbol the area reaches only through its visible field text and, in KiCad 11 schematics, the symbols of a sheet whose sheet symbol the area touches and an area whose flags a design variant sets.
- A rule area that touches only a symbol's visible field text now marks the symbol, as KiCad does. Text that KiCad does not draw as plain text in its stroke font, and a reference on a sheet used more than once, count by the anchor point; a field name the symbol carries twice and the simulation fields do not count. With `--variant`, a KiCad 10 schematic is marked by the texts without the variant, as KiCad 10 marks it.
- A rule area KiCad cannot collide with marks nothing: one with all its points on one line, or a four-point rectangle less than 0.003 mm wide.
- KiCad 11 schematics: a rule area's flags reach the symbols of a sheet whose sheet symbol it touches, a design variant can set a rule area's flags and a power symbol's value, and a pin map is applied before a part is classified. With `--variant`, a part of the top sheet is marked only where the area reaches it with and without the variant: the field texts the variant changes, and the body of an alternate symbol when KiCad accepts the one the variant names. A sub-sheet read on its own goes by the texts KiCad shows on it below its root.
- KiCad 11 schematics: a bus-alias member that names another alias stands for that alias's members. No alias is expanded when one leads back to itself or is defined in two different ways. Where the project file has an alias table that is not empty, the sheets' own aliases are no longer read, as in KiCad 11. A schematic whose root file KiCad 10 saved keeps KiCad 10's reading, also when KiCad 11 would open it.
- A capacitor value that is nothing but a code with its tolerance letter (`104K`) reads as 100 nF, not 104 kF, and such a part is no longer reported as a supercapacitor. A value that holds more than the code (`104K 50V`) reads as before.
- A part on a plain resistor, capacitor, inductor, diode, LED or transistor symbol (KiCad's own names, such as `C_Small` or `Q_NMOS_GSD`) is now typed by that symbol in three more cases: its reference starts with a digit, a sign or a letter that no reference rule covers (`10k1`, `_R1`, `Z1`, `bC3`, `MT.C1`), its reference is an `A` followed by a digit or sign (`A_R52`), or it has a designator after a point (`F.R2`; here a plain jumper symbol or a spelled-out name such as `RESISTOR_GENERAL` counts too). On any other symbol, a reference such as `RS.U1` is typed by the designator after the point when the analyzer knows it and it is not a lone A, R, C, L, D or Q. Such parts were typed `other`, as an IC, or by the first letter of the block name. A design with such references can get new findings, because more of its parts are checked. Other block prefixes (`D_R1`) are read as before.
- A part with a `VC` reference is typed as an IC, not a capacitor, when it comes from one of KiCad's logic or IC libraries or its value starts with a 74, 40 or 45 series number (`74LS32`, `SN74LS32`), unless its symbol or value is a capacitor's.
- A part whose reference starts with `S` and one or more further letters, the second not `W` (`SAW2`, `SENS1`, `SHIELD1`), and that no more specific rule types, is a switch only when its value, symbol, footprint or description holds a switch word (`Push Button`, `SPDT`, `B3F`, a `Button_Switch_SMD` footprint). The words `switching` and `switched`, a load, analog, Ethernet or Hall switch, a DIP package and a keyboard stabilizer are not switch words, but any other switch word beside them counts (`SPDT analog switch`). Without a switch word it is a connector when its value, symbol or footprint names an FPC, JST, pin header or screw terminal outline or an Arduino shield (a solar cell excepted), else `other`. A part named as a solder bridge, solder jumper or shorting link (`SJ`, `SB_Closed`, `SolderBridge_Open`) is a jumper. `S1` and `SW1` are read as before.
- A part with a reference such as `LCD1`, `DS1` or `TFT1` is no longer typed as an inductor, diode or transformer from the first letter when its value or its symbol's name holds `LCD` (but not the TVS arrays `LCDA05` and `SLCDA05`), `OLED`, `TFT` or e-paper or a common display controller's number (`SSD1306`, `ST7789`): it is `other`. It keeps its type when an inductor's value states an inductance or a ferrite, or a diode's value or symbol says diode, Zener, Schottky, TVS or LED or gives a `BAT54` or `1N4148` style number. A display that none of these words names is read as before.
- A part on a symbol whose name starts with `Conn_` is typed as a connector when its reference has no type of its own (`YG_IN1`, `CN1`, `TX1`) and no more specific rule types it (`Conn_Coaxial_Switch` still reads as a switch). It used to get the type of the reference's first letter, or `other`. A part whose value or footprint is a mounting or screw hole and a reference that starts with `R` or `H` are read as before.
- A two-pin jumper counts as closed as built when its symbol or footprint name has the word `Closed` (`SB_Closed`, `SOLDERJUMPER_CLOSEDWIRE`) or names a shorting link (`SHORTNOHOLE`, `JP2 shorted`), or when its whole value is `Closed`, a jumper name ending in it (`SB_Closed`) or `SHORTNOHOLE`. A supply pin fed through it is no longer reported as having no DC path (PP-001). This holds only when the footprint is empty or its name is a solder jumper (`SJ_2`), solder bridge, shorting link or 0201 to 1206 chip size followed by `Closed` (`JP_0603_Closed`). On any other footprint (`HDR-2`, `CONN-TH_2P`, `R_0402`), and for a name that also says open or not closed or names a selector side (`Closed(1-2)`), the jumper is read as before.
- A part with an `L` reference whose value gives an impedance in kilohms with an ohm word or sign, followed by `@` or `/` and a number (`1kΩ@100MHz`, `1.8k ohm @ 100MHz`), is typed as a ferrite bead, as `600R@100MHz` already was. A value that also writes an inductance with its H unit (`10uH 1.2kΩ/1kHz`) stays an inductor, and so does `1k@100MHz`.
- A part with a `V` reference on a SPICE source symbol (`VPWM` now among them) is no longer typed as an oscillator because its description says so.
- The schematic checks also treat a part as not fitted when its value has `DNE` as a separate word, or `N/F`, `N.F.` or `d.n.p.` set off by spaces, commas, semicolons or parentheses (`10k DNE`, `4.7µF N.F.`, `d.n.p.(HR2x3)`), in upper or lower case. `N.C.`, `N/P` and `N.P.` count when they are the whole value. On a resistor, capacitor, inductor, ferrite bead, diode or LED they also count beside other text when each other word starts with a digit (`10k (N.C.)`, `10k N.P.`), `N.C.` only as the last word; so `COM N.C.` and `Reed N.C.` are read as before. Read as before: `N.C.` on a jumper, switch, relay or test point, `N/P` and `N.P.` on a transistor or after a capacitor's value (non-polar), and `N.F.` or `N/F` after a bare number on a capacitor (nanofarads). The `dnp` field, the BOM and the PCB checks still follow the DNP attribute and the marks they already read.
- A RECOM R-78 module on an R-78 symbol whose value is `IC1`, `REG1`, `PS1` or `VR1` (or `IC`, `REG`, `VR`, `PS`, `Q` or `D` with one or two digits) is recognised as a switching module, and so are Murata OKI-78SR modules, by value or symbol name, which were typed LDO when nothing else marked them as switching. For them, thermal no longer estimates a linear regulator's losses, and the EMC and cross checks treat them as switching regulators. A bare 78xx or 79xx code (`7805`, `78L05`) as the value of an R-78 symbol is no longer read as a module.
- A Schottky, rectifier or switching diode drawn on a TVS symbol no longer counts as USB VBUS or ESD protection when its value or part number says so (`Schottky`, or a common series such as SS34, SD103, RB521, BAT54, 1N5819), or when its description does and neither its value nor its part number names a TVS.
- The ESD credit of a differential pair reads a TVS diode as the other protection checks do: a TVS series such as SMF5.0A or SM6T6V8A, or a description that calls the part a TVS, now counts.
- ESD and TVS array ICs from any library are recognised by one list of part names (SRV05-4, ESD224, NUF2221, AOZ8904 and others were missed outside KiCad's `Power_Protection` library): they are listed as protection devices and count as leakage in the power budget instead of an IC's supply current. The EMC analyzer checks their distance to the connector and their ground vias, so some boards show new ES-001 warnings and ES-002 errors; it no longer asks for a decoupling capacitor at them.
- STEF e-fuses and the NCP349 / NCP361 overvoltage controllers are no longer listed as ESD arrays, and an IC whose name only holds the letters of a protection part (HIP4082, BGB741L7ESD, a JESD21 memory symbol, the SP0256 speech chip) no longer counts as ESD protection of a differential pair.
- An IC outside KiCad's `Power_Protection` library whose description lists protection only as a feature, behind `with`, `w/`, `including` or `Features:` (`USB 2.0 Switch with ESD Protection`), or calls the part a multiplexer before it names a protector, no longer gets the functional class `protection`. E-fuses, ideal diode, reverse polarity and hot swap controllers, surge stoppers, port protectors, ESD arrays and EMI filters keep it when the description names them ahead of that word, and so do the TCPP0x and LM7450x controllers.
- A regulator record names an inductor only when it sits on one of the part's own switch pins (`SW2`, `LX1` and the like count, `SWDIO` or `SWIN` do not) or one shunt (up to 0.1 ohm) past one, or runs from the input pin of a boost to its diode or external switch. An inductor on the bootstrap, input or output pin was taken before, which also named wrong output rails. `sw_net` is now the net that holds the inductor.
- A regulator's output is followed through one current-sense resistor (up to 0.1 ohm) or 0 ohm link behind the inductor to a named rail, except where the resistor is found to be on a boost's input. When an external transistor or a SEPIC's coupling capacitor leaves open which side it is on, no output is named. When that rail has no capacitor of its own, the ones ahead of the resistor are listed as the output capacitors. A buck-boost whose inductor ends on its second switch pin reports the net on its output or SYS pin, or no output, instead of that switch node.
- An inductor marked as not fitted is no longer named in a fitted regulator's record; the output rail drawn behind it is kept.
- A driver with numbered inputs and outputs and no power net or power-typed pin among them (DRV8837, MIC2981) is no longer reported as a regulator, nor is an FM transmitter with an inductor on its RF output.
- PP-001 no longer asks for a supply path to the switch pins of a converter that has its inductor.
- Pins that a symbol types as no-connect or names `NC`, `DNC`, `N/C`, `N.C.` or `NIC` (also numbered, `NC_2`) no longer count when the share of regulator pins decides whether an IC only contains a regulator, except on a part whose library, name or description marks it as protection (an e-fuse on KiCad's `Power_Protection` symbol; not one on a symbol of your own that has no description). LM2675 in WSON-16, LT3990 and TPS73533 are now typed switching or LDO instead of `ic_with_internal_regulator`.
- A part in the switching-frequency table or a 78xx switching module whose symbol has an FB pin, no output pin and no switch pin under a name the analyzer knows (LM2577 and LM2675M-3.3, whose switch pin is called `VSW`) is typed switching, not unknown.
- ADP150 and ADP151 are recorded as LDOs also when their output net is not named like a power rail.
- No output voltage is estimated from a feedback divider whose top resistor is on the net of a converter's switch pin, where the analyzer recognises that pin (`SW`, `LX`, `PH` and the like, not `VSW`), and a boost with such a divider no longer reports its switch node as its output. When the converter's inductor is not found and that net is named like a supply (`5V_SW`), the estimate stays. The divider is still listed in `feedback_divider`. The wiring itself is not reported as a finding.
- When a regulator has several feedback pins or dividers, a resistor-capacitor compensation leg no longer decides which feedback pin is read, nor names a boost's output.
- Regulator output estimates use the data sheet reference of MP1482 (0.923 V, was 0.8 V) and MP9486A (0.2 V, was a guess). AP63203 and AP63205 are read as fixed 3.3 V and 5 V parts, so their output voltage no longer depends on a feedback divider; a divider drawn on their FB pin is listed, not used. Other parts whose number starts with MP1 or AP632, except MP1584, AP63200 and AP63201, no longer take 0.8 V as a known reference: an estimate from their divider is marked heuristic. When a part's value is blank, an MPN that the regulator tables list decides before the symbol's name.
- Resistor, capacitor and IC stress checks (VD-001 to VD-004): the tap of a detected divider to ground is taken at its top rail's voltage times the ratio, not at the voltage in its name (`24V_Vsens`), so the bottom resistor is no longer rated at the full rail and the top one is rated at the rest. When the top net comes from elsewhere and its voltage is unknown, the tap has none. The name still counts when a power symbol or regulator supplies the net, when a part on it may drive it (a supply or output pin, but a pin named `VBUS` or `IN` only when the symbol types it as power or output; a connector, diode, switch, transistor, inductor, or a resistor under ten times the top one), when the ratio gives over 15 % more than the name says, or when the top net may itself be the tap (a rail with a bleeder beside its own sense divider): it has another path to ground through a diode or one or two resistors, and no power symbol or regulator supplies it.
- The same checks read a regulator output at the voltage in `rail_voltages`, and at the raw estimate only when that has none.
- VD-001: a capacitor on an AVSS or VSSA net that an inductor, a ferrite or a resistor of up to 100 ohm feeds from a negative rail is rated at the difference between its two nets. AVSS or VSSA tied to ground by such a part or by a ground symbol stays 0 V.
- A net the analyzer reads as ground is no longer listed as an I2C line or SPI signal. One it reads as a supply is no longer listed because an SDA, SCL or SPI pin is strapped to it, unless the net's own name contains I2C, SDA or SCL (for an I2C line) or an SPI signal word (`PWR_SPI_MISO`; for an SPI signal).
- A net with a UART word of its own in its name (`UART1_TX`, `RXD0`) is no longer read as SDA or SCL from a multi-function pin (`PB6/SCL1/TX1`).
- `SDATA` nets and pins are no longer read as an I2C SDA line, unless the net's name also says I2C.
- A net with I2C in its name but not SDA or SCL is now also listed as an I2C line when the name has the word `SDIN` or `SDIO` (`I2C_SDIO`), when it ends in `I2C_D` or `I2C_C`, with or without a number (`I2C1_D`, `I2C_0C`), or when it is wired to a channel pin (`SD0`, `SC0`) of a part that has both pins of that channel, as an I2C multiplexer does.
- LIN transceivers (TJA1021, TJA1027), FlexRay transceivers (TJA1080), automotive Ethernet PHYs (TJA1103) and the RS-485 parts SN65HVD10 and SN65HVD20 to SN65HVD24 are no longer listed as CAN transceivers, also not in `ic_pin_analysis`, where TCAN, ISO104x, SN65HVD23x and other parts of the list now have that label.
- The CAN bus list and PR-003 (CAN termination) recognise the same transceivers. PR-003 now also covers, among others, the TCAN33x, TCAN10xx and TCAN14xx, MCP2542FD, MCP2557FD, MCP2561, ISO1044 and ISOW1044, TJA14xx, ATA6561 and NCV734x families, and the bus list the MCP2557FD and ISOW1044.
- PR-003 says so when a CAN terminator is in circuit only while a jumper, switch or small header is closed, and names the resistors and the jumper; it said that no termination was found. It no longer reports a missing terminator when one sits beyond a common-mode choke or 0 ohm links, or when a split pair has a jumper or a link on its midpoint, nor for a transceiver whose CANH or CANL is not connected.
- When the value of the resistor in the place of a CAN terminator that is always in circuit cannot be read (`R_1206_120`, an order code), PR-003 names the resistor and asks for a check; it said that no termination was found.
- PR-003's "no termination found" says so when a bus line leaves, by a global or hierarchical label, a sheet that was read without the rest of its project.
- A CAN transceiver on a sub-sheet read alone is listed as a bus when its CANH and CANL nets leave the sheet by a global or hierarchical label.
- `cross_domain_signals`: a part whose value or symbol names a logic gate (SN74LVC1G08, SN74LVC2G32, a symbol called `inverter` or `schmitt`) is no longer listed under `level_translators`; the level-shifter detector already left it out. This includes a translator drawn on such a symbol, for example an SN74LVC1T45 on `74LVC1G04`. `needs_level_shifter` does not change on its nets.
- `cross_domain_signals`: where a pull-up and a pull-down hold an open-drain output below the pull-up rail, `needs_level_shifter` is read from that level and not from the rail. No shifter is needed when the level reaches the other IC's VIH and is at most 0.3 V above its supply, but not above the input maximum VM-001 uses.
- MD-DET types a ULN2003 or ULN2803, or a part drawn on one of their symbols whose MPN and value name no other listed driver, as `sink_driver_array`, a new `driver_type`, and its text says "Sink driver array"; it was typed as an H-bridge motor driver.
- MD-DET types the A4983, A4988, TMC2100, TMC2130, TMC2208, TMC2209, TMC5160 and TB67S10x / 14x / 2xx drivers as `stepper` also when their pin names do not show it, and the DRV8301, DRV8302, DRV8303, DRV8305 and MP6530 as `gate_driver`. The type is read from the MPN, then the value, then the symbol name. The library's name counts only when none of these names a listed driver, and then only for a gate driver.
- The Fanstel BT840 module and its variants (BT840F) are recognised as a radio by WL-001 and CERT-001.
- CERT-001 suggests CE RED beside FCC Part 15 for a wireless module it recognises; it did so only for an RF chain. The CE RED text says that EMC limits still apply, through Article 3(1)(b) of the directive (2014/53/EU). With a target market other than the default, such a board no longer gets the separate "CISPR 32 / CE EMC Directive" suggestion, as a board with an RF chain already did not.
- CERT-001 says "RF signal chain detected" when no part of the RF chain is a transceiver; it said "RF transceiver detected".
- CERT-001 no longer reports a wireless module because of a crystal, oscillator, LED, switch or test point named after one (`ESP32_XTAL`, `SCLK_esp32`), a GPS receiver or an AP62150 regulator. The ESP32-P4 chip, which has no radio, is no longer one for CERT-001, WL-001 or RF-DET; a part whose name says more than the chip's (`ESP32-P4-Module`, `ESP32-P4-NANO`) still is, since P4 modules and boards can carry an ESP32-C6. A part with the chip's own name is a module only when its P4 symbol says module, board, DevKit, NANO, MINI, WROOM, Wi-Fi, C5 or C6.
- Honeywell's HMC1001, HMC1002 and other HMC10xx magnetic sensors are no longer read as RF power detectors. RF-DET keeps that role for Hittite's HMC1010, HMC1020, HMC1021LP and HMC1030.
- A VSS net that a label or a power symbol names as a negative voltage (`VSSA` with a `-5VA` label) gets that voltage in `rail_voltages`; it had none. A GND symbol on the net still makes it ground, a regulator's output voltage and the project config come first, and names that give more than one voltage give none.
- DS-001, DS-002 and DS-003 find more datasheets folders: names such as `DataSheets`, `data_sheets`, `30_Datasheets` or `Component Data Sheets`, also inside a `doc`, `docs`, `document`, `documents` or `documentation` folder. Outside the project's Git repository, and in or above the home folder, only `datasheets` and `datasheet` count, there or in `docs` or `documentation`.
- The number of datasheets in DS-003 no longer includes PDFs in hidden folders, such as one left by an interrupted sync.
- Level shifters (LS-DET): signal pins with no name, or with the same name, all count in `shifted_nets` and `channel_count`; pins named `NC` or marked or typed as no-connect no longer do, unless a marked pin's net also reaches another part.
- Load switches, ideal diodes and power multiplexers (PP-DET) with no input or output pin name the check knows (it knows `VIN1` and `OUT`, not `IN1`, `OUT1` or `V_{IN}`): pins with no name, or with the same name, are read too. The rail on an output-type pin is the output when those pins share one rail; otherwise input and output are still guessed from the net order. Two pins on one rail no longer make it both input and output.
- Debug connectors (DI-DET): pins with no name are matched by their net name, as pins with a generic name (`Pin_1`) are, on a connector with at most 40 connected pins. An SWD or JTAG header without pin names is now listed when its nets carry the usual names (`SWDIO`, `TCK`), and one that its value or symbol calls a debug connector no longer has every line missing then.
- LTspice: generated inductors carry `Rser=0`, so LTspice no longer adds its default 1 mOhm that the other simulators do not; a measurement LTspice cannot evaluate (the frequency at the sweep's own minimum) is no longer requested.
- The schematic analyzer's BOM marks a multi-unit part DNP when any of its units in the BOM is DNP, as KiCad's BOM does; it took the flag of the unit written first. `bom`, `statistics.dnp_parts`, `unique_parts` and the missing-field lists follow.
- KiCad 5 schematics without the library of their power symbols: a power symbol such as `GND` no longer takes the pins of a part in the project's cache or libraries whose name ends the same way (`XTAL_GND`); the ground net was lost and its pins were split over many nets.
- Op-amp stages (OA-DET): transconductance amplifiers known by part number (LM13700, AS13704, CA3080, NE5517) and parts whose symbol has an output common-mode pin (`VOCM`) or an output pin of each polarity (`OUT+` and `OUT-`: fully differential amplifiers such as the THS4521, class-D amplifiers such as the PAM8302) are no longer reported. The input and feedback resistors of a fully differential amplifier are no longer read as RC filters.
- Op-amp stages: input pins without a usual name are told apart by a sign in the name (`VIN-`), then by being the only one left beside a known input, then by the common 5, 8 and 14-pin pinouts; offset, balance, compensation, strobe, enable and shutdown pins are not taken for inputs, except a `COMP` with a sign (`COMP+`). An input that none of these tells is empty, and the configuration is `unknown`, instead of a guess from the pin order; a follower keeps its configuration, and so does a stage whose only empty input is the non-inverting one, where that input cannot change it.
- Op-amp stages: a loop closed by a resistor, resistor network or capacitor whose value cannot be read (`R`, `LDR`, several parts that share a reference), by a capacitor with no input resistor, or through a net that a switch, a transistor or another output is on is reported as `unknown`, no longer as a comparator or with a gain. One with the inverting input on ground has no feedback.
- Op-amp gains follow a feedback path of two resistors: the two in series, a T network with a resistor to ground, and an isolation resistor at the output, which no longer counts as the feedback resistor. A resistor and a capacitor in series give a `compensator` without a gain. A path through the non-inverting input's net is not feedback, and resistors that are not fitted set no gain unless the op-amp is not fitted either. Where the feedback resistance is the equivalent of several parts, `feedback_resistor` lists them in `path_components`, and `what_if` does not recompute the gain from a change to one of them.
- Op-amp stages: no gain is given where a second path of one or two resistors, a trimmer on three nets, a resistor from the inverting input to a supply beside the ground leg, a transistor across the feedback, or a switch, relay or jumper across it (alone or in series with one resistor, unless the jumper is known to be open) also sets it. An input driven by another unit of the same part has a DC bias path.
- Op-amp stages: the AZ4558C is recognised by its value or symbol name.
- `what_if` no longer computes a gain for an op-amp stage whose gain the analysis leaves out; it warns and changes only the resistor's value, and `--fix` proposes no resistor for such a stage. `--spice` shows no figures for it either, and says why: an integrator's, for example, could come from an output driven to a supply rail.
- A resistor and a capacitor at a MOSFET's drain are its snubber only when they run in series from drain to source, the resistor has a readable value of at most 1 kOhm, and the net between them holds nothing else but test points and parallel parts and has no global or hierarchical label. Supply filters, gate delays and the R and C at an IC's compensation pin are no longer credited as snubbers, and `snubber_data` gives the combined value of parallel parts.
- The gate pull of a P-channel MOSFET (`gate_pulldown`) is the resistor to its own source when there is one, also when that net has no supply name; it could name the drive resistor, or nothing. A MOSFET whose gate is tied to ground has no gate pull.
- A diode across a MOSFET's drain and source no longer counts as its flyback diode because another MOSFET of the same channel type joins it drain to drain or source to source.
- Snubber parts, gate pull resistors and flyback diodes that are not fitted are not credited, unless the MOSFET is not fitted either.
- A P-channel MOSFET with its drain on ground no longer reports `drain_is_power`, unless that ground net is named VSS, which can be a negative supply.
- LED drivers (LD-DET): a two-pin LED straight on a transistor's drain or collector (on the emitter of an NPN emitter follower) is reported as driven by that transistor when the net holds nothing else but LEDs, capacitors and test points and the LED's far end, or its series string's, is on a supply (on ground for a high-side switch or a follower). `current_resistor` is the resistor in the source or emitter, or null when none is found there. Where the source or emitter path cannot be read, the LED is not credited. The LED audit (LA-AUD) no longer lists a credited LED.
- LED drivers: an LED with more than two pins (RGB, dual) is matched through its resistor on any of its pins, and `power_rail` is the supply or ground at the other end of that channel. An LED with its own driver (WS2812 and similar) is no longer credited, nor is any LED when different parts share its reference or its resistor's (`D?`, `R?`).
- LED drivers: a resistor to a net on an IC's supply pin is a pull-up, not an LED's resistor, whatever the net is called. LEDs and series resistors that are not fitted are not credited, unless the transistor is not fitted either.
- Addressable LEDs named `...RGBC-2812...` and `IN-PI55...` are recognised by name.
- Current sense (CS-DET): the resistor of at most 0.5 Ohm from the `BRA` or `BRB` pin of a Trinamic motor driver (an IC with `TMC` in its value, MPN or symbol name) to ground is listed. The record states no current, as the driver's trip voltage is not known: `max_current_50mV_A` and `max_current_100mV_A` are null, SPICE reports the resistor as `info`, and `what_if` computes no current from a change to it and `--fix` proposes no resistor for it, each with a message.
- When a placed symbol has two properties for one built-in field (Reference, Value, Footprint, Datasheet or Description, in any letter case), the analyzer and the BOM tools read the first, also when it is empty, as KiCad 10.0.9 and later do; they read the last, except for Reference. `edit_properties` and `sync_datasheet_urls` write to the first; KiCad 10.0.0 to 10.0.8 shows the last. Where no instance gives a reference, these two find a part by the property named exactly `Reference`, or by one in another letter case when there is no such property. The later property is a user field with a number added to its name (`Datasheet_1`), as in KiCad.
- PP-001: a net with a power symbol other than ground is a supply, whatever its name, and a ground pin that reaches ground through a ferrite, inductor, fuse, closed jumper or resistor of up to 1 Ohm is connected. In a KiCad 6+ sub-sheet analysed on its own, and in a KiCad 5 one that has no symbol cache of its own and is read with that of its root schematic, a supply that enters by a global or hierarchical label is no longer reported, because its source may be on a sheet that was not read; analyse the root schematic to check it.
- PP-001 follows a supply through a diode or rectifier bridge that conducts the right way for the pin (from a rail, a supply connector or a transformer winding), a transistor's channel, and a selector jumper of three or more pads that is not known to be open. It does not check that the transistor is switched on, or that a net named as a supply has a source. A diode that points the wrong way for the pin is not a feed; a zener is read the other way round, as a dropper.
- PP-001 no longer reports the pins of a part's own charge pump, when only capacitors, test points and the part itself sit on the pin's net: a flying-capacitor pin (CP1 / CP2, CPH / CPL, CP / CN, C1+ / C1-, C1P / C1N, also C2) whose capacitor goes to another such pin; VCP or CP with its capacitor to a net other than ground, or on a part with a flying capacitor; V+ and V- of a part with two flying capacitors; VCC of a part with two whose value, symbol or MPN contains `OLED` or `SSD1306`; and VGD of a DRV8818. A part without an annotated reference is still reported. A pump pin on a net named as an internal rail (VCAP) keeps its info record. The capacitors' values are not checked.
- PP-001 is info, not an error or a warning, for more pins that the part itself supplies, each only on the part whose data sheet says so: among them DVDD of the DRV8323, VINT of the DRV8833, VMID of the MFRC522, LDOO and VNEG of the PCM5102A, VCC of the LM5118 and VCORE of the MSPM0G3507. COMP of the TPS63700 and PMID of the BQ25620, BQ25622 and BQ25798 are info too, with a text that says the pin is fed or set inside the part.
- A two-pin jumper is read as closed in two more cases. One is a fitted part whose whole value is 0 ohm (`0`, `0R`, `0 ohm`) on chip resistor pads (0201 to 1206), whatever its symbol says, unless the footprint's name says `_Open`; when one fitted 0 ohm part leads from a net that is not ground to ground, and another from the same net to a third net that is not ground, fitting both would ground that third net, so a jumper of such a pair is not read as closed for its value. The other is a symbol or footprint named `Jumper_NC` or `Jumper_NC_Small`, KiCad's normally closed jumper, with no footprint or on a solder jumper, solder bridge or shorting link, unless the word `open` or a pin header is in its value, symbol or footprint name; on any other footprint it stays unknown. The jumper list (SJ-DET), the rail-source checks and PP-001 use the new state. The op-amp gain check does too, without the exception for such pairs: a fitted 0 ohm part under an open jumper symbol across the feedback now leaves the gain unknown.
- RS-002 (rail has no source unless a jumper is soldered) is not raised either when a fitted series part on the rail leads to a net with a source or a supply connector; RS-001 then names the open jumper, as it does for a connector on the rail. The part is a ferrite, an inductor, a transistor (through its channel), or a fuse, resistor of up to 1 Ohm or closed jumper with exactly two nets. A source is whatever RS-001 accepts as one on the rail itself, except that a pin typed as a plain output is not enough, even on a voltage reference or on a regulator that the analyzer does not list. A supply connector is a fitted connector or battery, but not a debug probe's target-reference pin on a rail that powers parts. A closed jumper to a source stays RS-003.
- RS-002: the direction of the current through such a part and the transistor's gate are not checked, so a load behind it can be taken for a supply. Three nets are never taken for one: the switch node of a converter that the analyzer lists; behind a transistor, the output of a P-channel high-side switch that the analyzer recognises; and, behind a transistor, a net that a transistor also joins to ground.
- RS-002 in a sub-sheet analysed on its own (KiCad 6+, and KiCad 5 with no symbol cache of its own, read with that of its root schematic): a power symbol that is not a local one, a global label or the sheet's own hierarchical label, on the rail or behind such a part, also gives RS-001 instead, because the source may be on a sheet that was not read. Analyse the root schematic to check it.
- RS-002: a connector or battery that is not fitted no longer counts as the rail's supply, unless its pin on the rail is typed as a power output; such a pin is a source whether its part is fitted or not, as before.
- RS-001's sentence about open jumpers now ends "if nothing else supplies this net, the jumper must be closed", and is in the plural when several jumpers reach a source. A power symbol whose reference does not start with `#` is no longer read as a part's power input in its text.
- RS-001 (rail with no declared source) and the note on missing decoupling capacitors no longer take a net named like a rail (`5V_ILIM`, `VIN_FOSC`) for a supply when a resistor to ground sets an IC's current limit, charge current, frequency, timer or mode there. The IC pin must have a usual name for such a setting (ILIM, ILM, ISET, RT, FOSC, FREQ, MODE, TMR and the like). This does not apply to a net that also has a power symbol, an IC pin with another name, a part other than resistors, capacitors and test points, a resistor below 1 kOhm to another rail, or a resistor to a net that is neither a rail nor ground; for a divider's tap see the next entry.
- The same two checks no longer take the tap of a resistor divider (at least 1 kOhm to a rail, another resistor to ground) for a rail because a test point or such a setting pin sits on it. A resistor with both ends on one net no longer counts as the upper half of such a divider.
- The output rail of a boost converter (`output_rail`) is now the rail behind the diode or transistor on its switch node. The analyzer recorded the input side of the inductor instead, unless that net was also on the converter's input pin. This needs a divider from the output rail to the feedback pin, and a symbol without an output pin. An LED driver that senses its current, and a converter that also has a feedback divider on the input side of the inductor, are read as before.
- The checks that use the output rail follow. A boost converter read this way no longer counts as the source of its own input rail, so RS-001 or RS-002 can now report that rail when nothing else supplies it. RS-001 and PP-001 no longer report the boosted rail as unsupplied, and PS-001 no longer says that the converter waits for itself when its enable pin is on its input rail. Voltages, capacitor ratings and inrush current are now worked out for the boosted rail. The voltage is calculated from the feedback divider; when the converter's reference voltage is not known, it is an estimate from a common reference value. A calculated voltage more than 15 % away from the one in the boosted rail's name is now recorded as a mismatch in the regulator's voltage observation, and `what_if.py --suggest-fixes` proposes divider values for it. The load current of a boost converter with an external rectifier (a diode or a transistor) whose output capacitors add up to 200 µF or more is no longer estimated from them (they are sized for load pulses); the default of 0.2 A is used, as for a converter without output capacitors.
- Output-voltage estimates use the data-sheet feedback reference of the TPS61040, TPS61041 (also the -Q1 versions) and LN2220, and the SPICE feedback check can now judge these parts when the output rail's name carries a voltage.
- The estimated output voltage of an LM137, LM237, LM337, LT3015, LT1964, TPS7A30, TPS7A33, TPS63700 or LM27761 is now negative because of the part itself; before, a net, part or library name or the description had to say so. This does not apply on an output net whose name starts with `+`. The part is read from the Value, else from the symbol name or MPN, unless the Value is another part number (NCP1117, LM338, a bare `317`) or names a positive voltage (`+5V`, `LDO 3V3`). A linear regulator made negative this way and fed from a positive rail no longer has a dissipation estimate. A 79xx with a voltage known from its part number already read negative, also on a `+` net; one without, such as a KA7912, whose output is worked out from a feedback divider, now reads negative too, except on a `+` net.
- KiCad 6+ schematics: a bus entry no longer joins two wires that cross at its tip without a junction, as in KiCad 10. Nor does it tie its wire to a bus member named only by a label on another sheet, which could merge VCC with GND; the notes on bus entries in `bus_topology.unresolved` also read only the labels of the entry's own sheet.
- KiCad 6+ schematics: a bus no longer merges two different global nets (global labels or global power nets) that reach the same bus member on different sheets, as in KiCad 10, unless a net carries that member and another one on one sheet. Such a net still ties the members it carries together, their global nets included.
- KiCad 6+ schematics: a bus entry with neither end on a bus now connects the wire ends, pins and labels at its two ends the way a piece of wire does, except a local label with a bus name, as in KiCad 10; before, that connection was missing and NT-001 could report single-pin nets there. A wire that only passes under an end of it is still not connected without a junction or a label at that point.
- PU-001 no longer reports a pin alone on its net. It still reports a control input (enable, reset, shutdown, watchdog, boot, mode, configuration or select pin) typed passive, unspecified or free, and in a KiCad 5 schematic also bidirectional, because neither NT-001 nor the ERC list warns about those types. It also no longer reports pin names that only end like a pull-up pin (`ISEN`, `FORCE`, `VCCINT`, `TMR`), 0 ohm straps read as a too-low pull-up, or the STAT pin of an MCP73831 that only the symbol names.
- VM-001 takes a net's level from the pins that drive it. A pin that is an input by its type and name is no longer the source of a voltage when another part on the net can drive it. A pin typed output, or one with an output's name typed tri-state, passive or unspecified, is no longer reported as overdriven, unless a pull-up above its supply is on the net or it is a channel of an analog switch (for CAN transceivers see below). The diode common of a relay-driver array (ULN2003A, ULN2803A, TPL7407L, MC1413) is no longer read as its logic supply. On an I2C bus pulled up to a rail below a part's supply, the part's pin is judged at the pull-up's rail when it is named SDA or SCL and not typed output, or is typed bidirectional on a net named SDA or SCL. The TXD of a CAN transceiver counts as an input and its RXD as an output, except an RXD typed input on a symbol that types any pin as an output or bidirectional. The transceiver is known by its part number, or is another part with at most eight pins on a CANH and a CANL net; a TXD of the latter typed output, tri-state, open collector or open emitter counts as an output. The open-drain status output of the TPS2116, TPS2120 and TPS2121 is read at its pull-up rail, also for `needs_level_shifter`.
- VM-001 takes known boards and modules with 3.3 V I/O as 3.3 V parts also when a higher voltage feeds them; it took the supply's voltage as their logic level. It still does not report a 5 V signal into a board whose 5V or VCC pin, or whose only wired supply pin, is on a 5 V rail, nor such a board's 3.3 V output into a 74HC input at 5 V. Read by name: ESP32 DevKitC and DevKitM, HiLetgo ESP-32S, NodeMCU 1.0, WeMos / LOLIN D1 mini, S2 mini, S3 mini and D32, XIAO (SAMD21, RP2040, nRF52840, ESP32-C3 / C6 / S3), the ST Nucleo-32, Nucleo-64 and Nucleo-144 boards of UM1956, UM1724, UM1974, UM2407, UM2397 and UM2505, Raspberry Pi 4, Pico 2 and Pico 2 W, BeagleBone Black, TinyFPGA BX, 3.2" SPI ILI9341 displays, HLK-LD2450, Ebyte E22 UART modules, and ESP32, ESP32-C3, -S3 and -H2 boards under a generic name (DevKit, DevKit V1, SuperMini, Pro Mini, OLED, CAM, AliExpress, 30 or 38 pins). The ALINX AXAU15, whose banks run at 1.8 V and 3.3 V, no longer gets the level of its 12 V input.
- VM-001 warns of a 3.3 V output into a select or inhibit input of a 4051, 4052 or 4053 at 5 V also when the part has only the bare number (`4051`) and a symbol of a `4xxx` library or of none, or when it is a 74HC4051, HEF4051B or MC14051B on a symbol named by the bare number; it did so for a `CD4051`.
- VM-001 no longer reports a voltage above a part's supply on an input that the part's data sheet rates for it. The rating read is 5.5 V for gates, buffers, latches and other plain logic of the 74LVC, 74LVCH, 74AHC, 74VHC, 74LVX, 74LV-A, 74LVT and 74LVTH families, 15 V for the 4049 and 4050 (CD, MC14, 74HC, or the bare number on a symbol of a `4xxx` library or of none), and 5.5 V for XC9500XL and XCR3000XL CPLDs and, when all its I/O supplies are at 3.0 to 3.6 V, an ispMACH 4000 (`LC4032V`, `LC4256ZE`). A pull-up on the net must be within the rating too. The rating is not used for an output, for a pin whose name and type do not show an input, for analog switches and level translators, for the 74AHC245 and 74VHC245, whose data pins must stay near their supply, for the 74LVX245, on which the maker's data sheets disagree, or for a part whose MPN names a logic part without such a rating. Numbers whose data sheet could not be read, such as the 74LVC161, HEF4050B and MAX 3000A, are judged as before.
- VM-001, `needs_level_shifter` and the I2C bus observation now also read a pull-up that is an element of a resistor network with an `RN`, `RA` or `RM` reference and pins named as in KiCad's `R_PackNN` or `R_NetworkNN` symbols. VM-001 can therefore report a 3.3 V part on a net that a network pulls up to 5 V, and an SN74LVC buffer at 3.3 V with an input pulled up to 5 V that way is listed as a level shifter, both as with a single resistor. Not read: a net on the `common` pin, networks with other pin names, networks that share one reference (`RN?`), and all but at most the first element of an `R_NetworkNN_Split`. The other pull-up checks, among them PU-001, PR-001, PR-002, `bus_analysis`, `protocol_compliance`, the reset-pin observation, enable pins in `power_sequencing` and discrete level shifters, still look for single resistors only and can miss a pull-up in a network.
- VM-001 can now warn, on the nets of a single-supply SN74LVC or SN74AVC buffer, of an output or a pull-up that is too low for an input at a higher supply, when the symbol types that pin as an input (or as bidirectional with an output-enable name such as `OE`) and the analyzer knows its threshold, as with a 3.3 V output into an SN74LVC1G125 at 5 V; it skipped these nets. It still reports nothing on such a net when it reads a voltage there as too high for one of the parts, or when the analyzer lists a part on the net as a level shifter (LS-DET).
- PR-001 reports a missing I2C pull-up as a warning with confidence `heuristic` that names the connector, no longer as an error, when a connector not marked DNP is on both the SDA and the SCL net and PR-001 finds a pull-up on neither, because the pull-ups may be on the other board. Nothing changes when PR-001 finds a pull-up on one of the two nets, when SDA and SCL are one net, or on a KiCad 5 sheet read without its project, where the pull-up may be on another sheet.
- The I2C results of `protocol_compliance` pair a data line with the clock line of its own bus, among the clock nets that share an IC with it: the net of the same name (`I2C1_SDA` with `I2C1_SCL`), else the net on the shared IC's pin of the same name (`SDA1` with `SCL1`, `SD3` with `SC3`), else the net that shares the most ICs. They took the first clock net that shares an IC, so the pull-up and rise-time checks could read another bus.
- The I2C pull-up voltage check in `protocol_compliance` judges a part at its I/O supply when a pin names one (`VDDIO`, `VLOGIC`), and a board that VM-001 knows by name at the level VM-001 uses for it, instead of accepting a match with any of the part's supplies: a 3.3 V pull-up on a part with `VDDIO` at 1.8 V is now a mismatch, as is a 5 V pull-up on an ESP32 DevKitC fed with 5 V, or a 3.3 V pull-up on a 5 V Arduino Nano whose 3V3 pin is wired. A 5 V pull-up fits the boards VM-001 lists as 5 V tolerant (Teensy 3.1, 3.2 and 3.5), and judged as before are a part whose I/O supply has no known voltage, a part other than an FPGA whose named I/O supplies are all further ones (`VDDIO2`), also when it is drawn in several units (one with both `VDDIO` and `VDDIO2` is judged at both levels), and one the analyzer lists as a level shifter (LS-DET).
- The connector checks (ESD audit, ground pins, debug interface, headphone jack) report a connector drawn in several units once, with the pins of all its units; each unit gave the same record again. Parts that share a reference, such as an unannotated `J?`, give one record when symbol, value and footprint are the same. A debug pin with a no-connect marker that is wired to no other part no longer counts as connected, so an unused JTAG or SWD pin no longer makes the interface pass. `SWCLK` is not missing when the header's SWDIO line reaches, directly or through a jumper or resistor, a pin named `SWIO` of an IC without a debug clock pin (`SWCLK`, `SWDCLK`, `SWC`, `TCK`).
- CG-AUD (connector ground pins): a connector net that reaches only relay contacts and connectors no longer counts as a signal that needs a ground pin beside it. A net that reaches a relay's coil pin still counts when the pin is numbered or named `A1` or `A2` or named as a coil (`COIL+`, `+`, `-`), not when it has only another number; so does a net that reaches any other part, such as a snubber. Relay contact nets also still count when the net name or the connector value says RF, antenna, transmit or transmitter, receive or receiver (`TX`, `RX`), or CAN as a word or a line name (`CANH`, `CAN_L`).
- The Ethernet check reads a jack from `RJ45` or `8P8C` in its description or footprint, when it is wired to the PHY or its transformer, and a transformer from `100BASE-T` and the like in its description or, with 12 or more pins, from being wired to both the PHY and a jack. A board where such a transformer sits between the PHY and the jack no longer gets "No magnetics/transformer detected".
- Level shifters (LS-DET): TXS parts read `bidirectional`, not `unidirectional`. A part with a direction pin (`DIR`, `1DIR`, `DIR2`, or drawn as `A->B`, `AB/BA` or `T/R`) reads the new value `direction-controlled` in `direction`, and so do SN74LVC1T45, SN74LVC2T45 and SN74AVC2T45 on a symbol without pin names. A TXB, TXS, GTL2, LSF, FXMA, NLSX, SN74CB3 or SN74CBT part, by its value or else its symbol's name, reads `bidirectional` and a TXU part `unidirectional`, whatever pins the symbol has, a `DIR` pin included (GTL2014).
- Power path (PP-DET): pins with a number or markup in their name (`IN1`, `IN_2`, `V_{IN}`, `OUT_1`) are read as the input and output rails of load switches, ideal diodes and power multiplexers. `IN1` and `IN2` on different nets name no input rail of a load switch, and `OUT1` and `OUT2` on different nets name no output rail. On a symbol with such numbered pins, no rail is guessed from the order of the nets. `VIN1` and `VIN2`, or `VOUT1` and `VOUT2`, on different nets still name one of the two, as before.
- Buzzers and speakers (BZ-DET): `direct_gpio_drive` is no longer set when the driving IC's pin on the buzzer's net, or behind the series resistor, is named as a driver's output (`OUT`, `VO1`, `OUTR+`, `SPK+`, `SP`, `Q`, `1Y2`, `O5`), or has no name and the IC is classified as an audio part.
- Current sense (CS-DET): NCS21671, NCS210R, NCS211R, NCS213R, NCS214R (and their NCV versions), TSC101, ACS37002, ACS37612 and ACS37800 are recognised by name.
- Capacitors: the `dielectric` and `rated_voltage_V` of a detected capacitor are read from its MPN when that is the part number of a Murata GRM, GCM, GRT, GCJ, GRJ or GJM, a Samsung CL or a Taiyo Yuden `*MK` ceramic capacitor. A dielectric that the analyzer knows, named in the value or description, goes first, and so does the first voltage written in the value like `16V`, `6.3 V` or `16VDC`, if it is from 1 to 100 V. If it is not (`250V`), or the value gives a rating only in kV or VAC, the MPN is not read. A voltage in another form (`25V0`, `V16`) is not recognised, and the MPN is read as if the value stated none. X7R and a voltage typical for the rail were assumed where the text states none, and still are where the MPN gives none. `derating_factor`, `effective_farads`, the EMC warning TH-001 and the derating recommendations of `what_if` change with it: a 6.3 V X5R part in 0402 on 3.3 V is now reported, and a 25 V part described as X5R there no longer is. A part number with a size, dielectric or voltage code that the analyzer does not list (Samsung size `R1`, Murata `D7` and `Z7`, Taiyo Yuden `C6`) is not read at all.
- Regulators: the reference voltage of the TPS7A73 is 0.5 V, not 0.9 V, and that of the TPS63802 is 0.5 V, no longer guessed as 0.6 V, so an output voltage estimated from the feedback divider is no longer 1.8 or 1.2 times too high.
- `assembly_complexity.unique_footprints` counts the different footprints (library and name) the parts use, DNP parts included and parts without a footprint left out, as `bom_optimization.total_unique_footprints` does; it counted package classes (0402, QFN, THT and so on).
- `assembly_complexity` counts a footprint as through-hole when its name (library included, any case) holds `PinHeader`, `PinSocket` or `TerminalBlock` (underscore optional) and none of `SMD`, `SMT`, `surface`, `GoldFinger` (underscore optional) or `edge` with no letter on either side. As before, a name holding `THT`, `through_hole`, `DIP`, `TO-220` or `TO-92` is through-hole whatever else it says. `tht_count`, `smd_count`, `package_breakdown`, `difficulty_breakdown`, `complexity_score` and `observations` can change. Only the name is read: a surface-mount header with none of the excluding words counts as through-hole, and an IDC header or screw terminal with none of `PinHeader`, `PinSocket`, `TerminalBlock` or the older words still counts as surface mount.
- The fab release gate's routing pass no longer presents the number of nets that have pads, single-pad nets included, as a number of routed nets. With a `--full` PCB analysis `All nets routed (61/61)` becomes `Every net with two or more pads is routed (61 nets have pads)`; without `--full` the sentence gives the same number as `61 nets have pads`.
- PD-001, PD-002 and TW-001 no longer judge a rail on a current guessed from the regulator's output capacitors. With `project.pdn_transient_current_a` set, PD-001 and PD-002 judge those regulators too. CC-001 takes the current from the power budget. TW-001 judges only a regulator's output rail; an input rail is judged only when it is also another regulator's output. It leaves out a net when at least half of its parts have their origin inside the bounding box of a filled pour of that net, all its pours counted together. A bounding box can overstate an L-shaped or split pour.
- The sleep audit's always-on total leaves out GPIO-driven LEDs and everything on a rail that is off in sleep; it counted both. Pull-ups on such a rail draw nothing in the realistic estimate. A rail is off when every regulator and load switch that feeds it has an enable that something can switch: a pin of an IC or a transistor, a connector, a switch or a jumper, on the enable net or behind a resistor or a diode, unless the net behind it has a supply's name. An enable with only passive parts, test points or other ICs' inputs on it leaves the rail on; it used to count as switched. An IC pin typed as an input still counts as a possible driver when its name is that of an output or a port (`PG`, `GPIO7`), or when neither its name nor its symbol shows that it is an input. Load switches were not looked at before, and one switched regulator was enough. The table in the Action's full report shows each path's current in sleep, and its rows add up to the total; the pull request comment gives that total and the always-on part of it. A regulator whose enable is read under any name (`~{SHDN}`, `EN1`) is no longer described as having no EN pin.
- Power sequencing: a regulator enabled from its own input rail reads `always_on` also when that rail has no supply name. So does a charger that feeds the rail from its SYS or OUT pin, whatever drives its CE pin: CE stops the charging, not the output.
- PS-001: a part enabled from its own output is reported as a circular enable dependency only when the analyzer reads it as an LDO, a buck converter (an inductor from the switch pin to the output rail) or a buck-boost converter (an inductor between two of its own switch pins), with a known input rail that is not the output. A part read as a boost converter is no longer reported: a boost starts when its input reaches the output through its inductor and rectifier. One that disconnects its output in shutdown does not start, and that is no longer reported either. Also no longer reported are a power-path charger read as an IC with an internal regulator and a part with input and output on one net. A boost or a charger that the analyzer takes for one of the three kinds above still is. Two regulators that enable each other are reported as before.
- USB ESD checks recognise ESD arrays and TVS diodes by the same part names as the list of protection devices (SRV05-4, TVS2200, USB6B1 and others were missed), also on a symbol of no known type when its value holds the name; a part that is not fitted no longer counts. UC-002 is no longer reported when such a part is on VBUS. `usb_esd_ic` passes for one on the net of D+ or D-, or behind a fitted resistor of at most 470 Ohm on it; one on VBUS alone counts only when no pin of the connector is read as D+ or D-. For this check a pin is also a data pin under names such as `DP1`, `D-B`, `D_{A}+` or `A6/DP1`.
- EMC connector filtering (IO-001) also counts a part within 25 mm whose value on the board holds a protection part name such as NUP2105, SM712, SMAJ24CA or SRV05-4, when it is fitted and shares a net with the connector that is not a supply or ground. A part on two nets counts only when the other net is a supply, a ground or on the connector too, so a TVS from the connector's line to a switching node or in series with the line does not. The `Board_<n>-` prefix of a panel's net names is ignored there. TVS series without such a name (SMF, P4KE) are not read there. Parts it already counted by the words `ESD`, `TVS`, `USBLC`, `TPD` and a few others still count for every connector within 25 mm.
- The power budget counts what a USB host port may supply. A host port is a USB Type-A receptacle, or a USB-C connector whose CC pull-ups make it a source. It counts 500 mA, or 900 mA when a SuperSpeed pin is connected. A power switch in the path whose current rating or limit the analyzer knows replaces that figure, and the ports behind one switch share it. The load is put on the supply rail that the analyzer finds for the port: the net of its VBUS pin, or a net that the analyzer takes to feed it. A port with no such rail is not counted. A Type-A receptacle can also be a power input, so it counts only when the analyzer finds a regulator output, a power switch, or a USB-B or USB-C connector's VBUS that supplies it. Where such a load is part of an LDO's dissipation, the message says "up to". The thermal analysis, TW-001, CC-001 and the EMC checks leave this load out, because it is a maximum and not a steady current.
- UC-001 and UC-004 on such a port ask for the host-side VBUS capacitance of USB 2.0 (120 uF per host or hub) instead of the 1 uF of a device. They call a USB-C connector a source port, because its CC pull-ups do not tell which end is the data host. They are reported in the same cases as before.
- A MOSFET whose value, MPN or symbol name starts with FQT5P10, with or without an ordering suffix, is read as P-channel, as onsemi's data sheet gives it.
- The datasheet sync and the property editor write nothing for a reference that names different parts in the sheet file, and list those parts; the sync does so when it had a link to write. Symbols are different parts when their Values differ, when one unit number is placed from two library symbols, or when an unannotated name such as `U?` covers two library symbols. When the sheet's root schematic is not found, a name that an earlier annotation left on a different part counts too.
- The datasheet sync goes by each symbol's own part number (its Value when it has none) and its own Datasheet field. Without `--overwrite` it fills only a field that is missing, blank or `~`, also when another unit or an equal part under the same reference has a link or none. `filled` and `overwritten` count the fields written; the other counts, apart from `files_modified`, are symbols. On a repeated sheet it goes by the symbol's first reference.
- Both tools keep the line endings of the sheet file; a file with CRLF was rewritten with LF.
- The property editor and the datasheet sync find a part by the reference KiCad shows for it on the paths where the design places the sheet. They look for the root schematic in the sheet's folder, or by a project file up to five folders above, and read the `symbol_instances` table of a KiCad 6 root. When the root is another file, they print its path. A name that an earlier annotation left in the file no longer reaches a part, and neither does a stored `Reference` beside another instance reference, unless it is unannotated (`R?`) and no part is shown under it. When no root is found, the tools print a warning and go by the references in the sheet: every instance reference of a symbol, or, where it has some, only those of the project whose file lies beside or above the sheet. A symbol without one goes by its stored `Reference`. A sheet with instances of several projects is refused as a whole only when no root is found.
- Where a sheet has its own project and another root also places it, the two tools write nothing for a reference that stands for different symbols in the two designs, and the message names both roots and both parts. The sync judges each symbol by its reference in the other root's design. A reference that only one of the designs shows, or that means the same symbols in both, is treated like any other.
- The property editor warns when it sets a Reference, Value or Footprint for which the table of a KiCad 6 root holds another text, because KiCad goes on showing that text.
- More nets named after a rail are read as signals about it, not as supplies, in the schematic, board, EMC and cross checks: a control or status word other than `CTRL` or `CTL` directly behind a voltage (`3V3EN`, `1V35PG`) or, for most of these words, between others (`1V8_RESET_IN_N`, `VBUS_DET_3V`; not `3V3_ON_BOARD` or `5V_SENSE_IN`); button, hold, wake, alert, interrupt, I2C and `UVLO` words (`PWR_BTN`, `VBAT_ALRT`, `5V_SDA`), and `PWR_KEY`; the net at a converter's or eFuse's programming pin (`24V_{COMP}`, `5V_SS`, `3V3_EFUSE_ILM`), except after a supply word (`AVDD_COMP`); and `<voltage>_ADC` from 6 V up (`12V_ADC`). RS-001 no longer asks for a source of such a net, and the pull-up and logic-level checks now look at it. In the schematic, a power symbol on the net still makes it a supply whatever its name, and an IC's supply pin with a capacitor to ground on the net can do so too. The schematic, board and EMC checks now read names such as `V12PWR`, `V5SYS` and `V3LDO` as supplies.
- Protective earth and chassis nets (`Earth`, `Earth_Protective`, `Protective_Earth`, `PE`, `CHASSIS`, in any case) are not read as supplies any more when a power symbol or flag sits on them. RS-001 asks for no source on them and VM-001 compares no levels there, and a TVS or Schottky diode from a supply to one of them is listed as a protection device. In a design where no net is a ground and a part's ground pin sits on such a net, that net is the circuit ground. Otherwise it is no signal to the schematic checks: they ask for no ESD protection or level shifter on it, PU-001 asks for no pull-up there, it is no row or column of a key matrix and no node of an RC or LC filter, and it does not link two parts (a memory and a processor, an LED and its driver). In the schematic checks a connector pin on it counts neither as a signal nor as a ground pin, and an enable pin on it is tied to ground. On a board such a net is not judged as a signal (return path, trace proximity, layer transitions), its routing is listed with that of the power and ground nets, its pour counts as a reference plane, and `power_net_resolution` no longer lists it under `power`. The checks go by the name alone, so a logic line named `PE` is treated the same way.
- A ground symbol whose value was cleared (`power:GNDREF` with an empty value) is now judged by its library symbol, so the net it sits on is read as ground, as with a `GNDREF` value; before, CG-AUD could say that a connector on that net has no ground pin. KiCad joins all symbols with a cleared value into one net: when another symbol with a cleared value that is not recognised by name as ground or earth (`+3V3`, `COM`, `SHIELD`), or a power symbol whose reference another part shares, is on that net, the cleared ground symbol does not make it the ground.
- The "missing decoupling" note no longer names a rail on which the IC has only return pins: ground pins (`GND`, `AGND`, `GND2`) or a negative input (`-VIN`), exposed pads aside. Examples are the low side of a high-voltage pack (`HV-`), a separate battery return (`VBATT_RET`) and the shunt net at a current monitor's `VIN-`. A `VSS`, `V-` or `VEE` pin still needs a capacitor. So does a ground pin that takes the supply: when a pin read as a supply by its type or name, other than a ground or negative pin, is on ground (a USB clamp drawn the wrong way round), or when the rail has a negative name (`-12V`, `V-`) and no capacitor to the IC's positive supply.
- A supply or ground net whose voltage is not known from the project config, a regulator or its own name now takes the voltage of the nets that net ties join it to, when those of them with a known voltage agree on one: `VDDA` tied to `+3V3` reads 3.3 V, in `rail_voltages` and in the checks that use a rail's voltage, such as capacitor derating and the sleep current estimate. A signal tied to a rail (a reset pin) gets no voltage, and neither does an earth net that is not the circuit ground. Net ties that share one reference (`NT?`) are not followed. The sleep current estimate counts no current through a resistor whose two nets a net tie joins.
- The power budget lists nets that net ties join as one rail, so a regulator is credited with the loads across the tie and a part on several of the nets is counted once. The row is named after the output of a fitted regulator, else after a supply net whose name carries a voltage, else after the supply net with the most supply pins. When several regulators feed the joined nets, each output net keeps its own row. An IC with a supply pin on an output net is listed in that row (on two outputs: where it has more supply pins, else at the regulator whose reference sorts first), and an IC on the other joined nets only is listed in one of the rows. A feedback pin (`FB`, `VFB`) on a joined net is no load. A supply net tied to ground is listed only when a regulator's output is on it. The thermal estimate follows a net tie too: a regulator that feeds another one across a tie carries that one's load.
- The "missing decoupling" and "missing capacitors" notes follow net ties: a fitted capacitor to ground counts when a net tie joins its net to the net of the pin, or its other side to ground, and "missing decoupling" no longer names a net tied to ground. A net that only its pins show to be a supply (`shunt+` on a hot-swap controller's `VCC` pin) is now also read as one when it has no capacitor of its own but a net tie joins it to a supply net.
- A compensation, soft-start, bias or charge-pump pin (`COMP`, `SS`, `MID`, `VQ`, `CNEG`, `CPOS`, `C1`) that a library types as a power output no longer makes its net a supply by itself. Such a net gets no "missing decoupling" note, no decoupling entry and no PDN impedance estimate any more, unless its name or another pin makes it a supply.
- PU-001, PR-001 and PR-002 follow net ties when they look for a pull-up or pull-down resistor: a resistor on a signal net that a net tie joins to the pin's net counts, and so does one whose far net is tied to a supply (for a pull-down, to ground). PU-001 and PR-002 ask for no resistor on a pin that a net tie joins to a supply, ground or earth net, nor PU-001 for a pull-up when another IC is on a net tied to the pin's. When a net that RS-001 reports is on a net tie, the description names the nets tied to it, as none of them has a source either. For these checks as for the others, net ties that share one reference are not followed, and the `nets` list keeps tied nets apart, as KiCad does.
- A voltage divider whose arm is a chain of resistors in series names every resistor of the chain in its components, and the arm's value reads, for example, "2 resistors series", not the value of one of them. No resistor of the chain is reported as part of an RC filter.
- An RC filter record of type `RC-network` (neither the resistor nor the capacitor runs to ground) adds up only capacitors that end on one and the same net. Supplies and earth count as one net here, and capacitors to them come first: with 100 nF to `+5V` and 1 nF to a signal on the shared net, the record holds the 100 nF. Where no capacitor that forms a filter with the resistor goes to one of these, the record keeps the first one in text order of the references (`C10` before `C2`) and those that end on the same net as it. The other capacitors no longer lower the cutoff. The record and its finding id are named after the first capacitor it keeps, which can be another one than before. Capacitors to different grounds still count as one low-pass filter. `provenance.claimed_components` of every RC filter record names all the parts in `components`.
- An RC filter is no longer reported where an IC output pin drives the net that the resistor and the capacitor share, unless the capacitor goes to ground and the resistor is a pull-up to a supply (a reset line) or comes from an output of another IC to a net of at most six pins with no supply output on it. It is no longer reported either where the capacitor runs from an amplifier's output pin back to its own inverting input, or to the `+` input of a part with a single output (hysteresis), and where a resistor beside a voltage divider ends at an input pin with a source-like name (`VREF`, `RFout`).
- `input_net` of an `RC-network` record is now the resistor's far end when the capacitor goes to a supply or earth, except where the resistor leads to a transistor's gate or base or only to IC inputs (none with a source-like name), no IC output is there, and another part that is not a capacitor joins the shared net. With the resistor to earth and the capacitor to a supply, the supply is the input. Otherwise, when an IC output drives the far end of just one of the two parts (a supply or earth does not count), it is that end, and `output_net` is the net the two parts share. Inside an amplifier's own loop the part from its output only feeds back. Where the other part goes to the same amplifier's `+` input and a further part joins the shared net, the shared net is the input and the `+` input the output. Where one of the amplifier's inputs is one more resistor or capacitor away, on a net with no other IC pin, the far end of the other part is the input. Amplifiers in one package are told apart by their symbol units: in one drawn as a single unit with several outputs, any `+` input at the other part's far end counts as the same amplifier's, and an input one part further away does not. Without such evidence the shared net stays the input, as before.
- An RC filter is no longer reported where the capacitor runs from a transistor's gate to its own drain, or from its base to its own collector, and the resistor is on that gate or base. The pins are known by their names (`G` and `D`, `B` and `C`, or with the same digit in a dual part, `G1` and `D1`). A capacitor to the source or emitter, or to a drain or collector on a net that reads as a supply or ground, can still form a filter, and its record can now appear where the gate-to-drain or base-to-collector capacitor on the same resistor was reported before.
- An RC filter is no longer reported for a resistor and a capacitor that only load the net they share, or whose corner is set by parts beyond them:
  - One of the two leads to a net that IC inputs only read, and something other than a test point feeds the shared net: a series resistor into an input with the capacitor ahead of it, or a resistor beside a coupling capacitor into an input. Only input pins without a source-like name (`VREF`, `MICBIAS`), and capacitors or diodes to ground, may be on that net, and no hierarchical label.
  - The resistor feeds only LEDs that return to ground or a supply, the capacitor goes to ground, and something other than a test point feeds the shared net.
  - The capacitor goes to ground or a supply, and resistors of the same value lead from the shared net to at least three different nets (pull-ups, terminations). A resistor of another value on that net does not count as one of them. Some real filters are lost this way, such as an envelope generator with equal potentiometers on one timing capacitor.
  - The capacitor goes to ground or a supply, and two equal resistors of at most 150 ohms form a split termination: only resistors, capacitors and test points are on the shared net, and one part connects to both far ends.
  - Resistor and capacitor are in series between an output and a load that is no IC input and no feedback or compensation pin (`FB`, `VFB`, `COMP`, `ITH`, `EROUT`, whatever its type), with no other part and no global or hierarchical label on the net between them.

  Where several capacitors share the net, the resistor's record can now name another of them.
- EMC: nets named `VUSB`, `V_USB`, `V_IN`, `V_BAT`, `V_BATT`, `V_SYS`, `V_SUPPLY` or `VBUS` with a number (`VBUS1`) are read as supplies, also with a tail after `_` or `-` that leaves `VIN` or `VBUS` a supply (`V_IN_MAIN`; `V_IN_SENSE` stays a signal). These nets no longer get RP-001, BE-001 and GP-001 coverage findings, and IO-002 no longer counts them as signal pins. IO-001 is info on a connector when they and nets it already read as supply or ground are all it has. The name alone decides, so a measuring tap with one of these names is skipped too.
- EMC connector filtering (IO-001): a protection device found by the nets it shares with a connector no longer counts when the only shared nets are such supplies. Parts that IO-001 finds by a word in their board value or library, or by an `FB` reference, still count within 25 mm of a connector whatever nets they are on (for example `PRTR5V0U2X`, `USBLC6-2SC6` or a ferrite bead).
- EMC: reference-plane coverage (GP-001) and trace spacing (XT-001) skip the supplies named above and the protective earth and chassis nets `Earth`, `Earth_Protective`, `Protective_Earth`, `PE` and `CHASSIS`. Supplies with other names that the PCB analyzer does not know as rails, such as `V5` or `PWR`, are still checked.
- EMC: a virtual ground (`VGND`, `HP_VGND`) is a signal in the rules on copper unless its pour is a reference plane: a filled zone whose net, with a name ending in `GND` or `GROUND` and perhaps a number, a fitted two-net capacitor joins to a ground, a supply or earth. Such a pour counts as ground copper in the EMC rules. The supply must be a name the PCB analyzer reads as a rail too (`+5V`, `VCC`, `VIN`, `VBUS`, `VBAT`); `V_IN`, `VUSB`, `V_BAT`, `VBUS1` and the like do not count. In the connector rules (IO-001, IO-002) a pin on a virtual ground still counts as a return when the name ends in `GND`.
- Return-path check (PCB `--full`, GP-001): the pour of a virtual ground with such a capacitor is a reference plane for the traces over it, and the virtual ground itself is not listed as a signal with gaps. The value of the capacitor is not judged. As before, a virtual ground in the rail list (`--schematic`, `--power-rails`) is a rail in this check: its filled pour is a plane with or without a capacitor.
- EMC: clock and high-speed nets are told by the net's own name, word by word, no longer by letters anywhere in its path. `PULSE`, `HSENSE`, `MIXOUT` and `ADDR0` no longer count, nor do the control, supply and slow side lines of a clock or a bus (`CLK_EN`, `PCIE_CLKREQ#`, `USB_CC1`, `HDMI_SCL`, `ETH_LED1`), nor slow lines on a sheet named after a bus (`/usb/power/TDO`). A line whose name has no clock or bus word of its own counts through its sheet or connector only when it looks like one of the bus's or clock's lines (`/USB/TX+`, `/DDR/DQ0`, `/Clock/OUT0`). Nets that no longer count lose CK-001, CK-002, CK-003 and the plane split finding of GP-001, and get a lower severity in GP-001 coverage, RP-001, BE-001 and XT-001, so the EMC risk score of such a board can rise. CK-003 lists a limited number of nets, so it can now name clocks that did not fit before. A real clock or fast line whose own name does not say so, such as `/Oscillator/PA00`, is no longer found through its sheet.
- EMC: a net whose own name is `D+` or `D-`, or ends in one of them after a separator (`MCU_D-`, `Net-(J1-D+)`), is taken as a USB data line and counts as high-speed, as `USB_D+` already did; so does a name with `DPLUS` or `DMINUS`. It does not count when the name, the sheet or the part holds the word `CAN`, `CANBUS`, `CANFD`, `FDCAN`, `DMX`, `RS485`, `RS422`, `T1L` or `T1S` (`/RS-485/D+`), unless a fast bus such as USB is named too, nor does an unused pin (`unconnected-(J1-D+-PadA6)`) through this rule. On such nets RP-001, BE-001 and GP-001 coverage findings can become errors and XT-001 findings warnings, and GP-001 reports where the plane under them changes from one net to another, so the EMC risk score of a board can fall. The name alone decides: a `D+` that is no USB line, such as the exciter terminal of an alternator, counts as well.
- EMC: USB data lines named after the supply (`VUSB_D+`, `VUSB_DP`, `V_USB_DM`, `VBUS_D-`) are no longer read as supplies. Names that begin with another supply, such as `VCC_D+`, still are.
- EMC trace spacing (XT-001) no longer asks to space the two halves of a `D+` / `D-` pair. Two nets are one pair when their names are equal up to the sign behind the last `D` (`/D+` and `/D-`, `TXD+` and `TXD-`); a pad number KiCad adds may differ. Before, only pairs found in the schematic under the same net names as on the board were left out. XT-001 lists a limited number of pairs, so it can now name others that did not fit.

## v3.0.3 — 2026-12-19

### Changed

- An LC filter is reported only when its capacitor returns to ground, a supply rail, earth or a return net. A capacitor that leaves the inductor's node for another signal (a DC block, a coupling or feed-forward capacitor, a bootstrap capacitor) is no longer paired with the inductor; about half of the LC records on RF and converter designs go. A shunt capacitor that a larger series capacitor used to hide is now listed.
- A net name with spaces (5V Out, 12V IN, Usb 5V) is read like the same name with underscores, so such rails now get rail-source, decoupling and trace-width checks; a name that describes a reference or a signal (5V Reference, 1.65V for 12VDC) stays a signal.
- A net named PWR or POWER, V1+ / V2- style names, and a rail switched on (5V_ON) count as power rails when a power pin sits on the net.
- USB VBUS capacitance above 10 µF on a device port with D+ / D- pins whose VBUS no IC output drives (a USB-C sink or a Micro-B, Mini-B or Type-B receptacle) is reported as a warning, since USB 2.0 limits a device to 10 µF at attach. Only fitted capacitors that return to ground, or to the connector's own ground or shield pin, are counted.
- A rail whose only power pins are power symbols is now reported as a heuristic missing-source warning, worded as such, not as a rail that carries power inputs.
- `inputs.config_hash` covers every `.kicad-happy.json` that applied (parent folders and `~/.kicad-happy.json` too), so editing any of them changes it. EMC and thermal now report it for a discovered config as well. The hash is of the merged settings, so it no longer equals the file's `sha256sum`, and the first comparison with a run made by an earlier version sees the config as changed.
- SPICE simulation of detected subcircuits runs on ngspice only: with LTspice or Xyce selected, or found when ngspice is missing, `simulate_subcircuits.py` stops with an error that says so instead of reporting every subcircuit as skipped (their measurement output was never read correctly). `run_external_deck.py` still runs a complete deck on LTspice or Xyce.
- Datasheet pin-voltage checks read a limit that lists several conditions from its 25 °C DC entry (written °C, ºC or ℃); a transient or pulse rating is no longer taken as the DC limit, and when no entry fits the lowest one is used.
- The datasheet-backed checks AM-001, OV-001, TJ-001, FT-001, EX-001 and PM-001 skip an extraction whose PDF changed or is missing, or whose quality score is missing or below 60, as the regulator checks already did; a supply domain no longer takes another named domain's limit (VDDIO's for VDDA), only the part's VDD/VCC rating.
- Datasheet extraction quality scores no longer give free credit: MCU, op-amp, transistor, diode and crystal extractions are scored on their own required fields, the reserved 30 points are gone (an extraction with no part category is scored on its pinout and base alone), and an unnamed pin counts against a legacy extraction.
- Existing datasheet extraction caches in the current format are re-scored with the current rubric when read; a score can only go down. A v1.3-format cache keeps its stored score.
- The Codex plugin listing has an icon. (#21)
- RF matching networks are found from antenna, SMA, U.FL and MMCX connectors, not from small capacitors, resistors and inductors whose symbol name contains "Small". Most earlier matching-network reports came from those parts and are gone.
- Parts with a V reference (V1, VD1, VT1, VIC5) are typed from their symbol. SPICE voltage sources are no longer reported as varistors or protection devices. Diodes, transistors, LEDs and logic ICs keep their own type. A V-referenced part counts as a varistor only when its symbol, value, footprint or description says so.
- Converters whose switch pin is named OUT or VOUT (LM2596, LM2576, XL1509, LM2675 families) now report the inductor's output side as their output rail and are typed as switching regulators; on a custom symbol with no regulator word in its name they are now recognised as regulators.
- MCU internal step-down converters (an STM32 VLXSMPS pin driving an inductor) are recorded as regulators, with their VFBSMPS net as the output rail; a microcontroller's port-G GPIOs (PG1, PG6) are no longer read as power-good pins.
- The HX711's analog-supply regulator (an external PNP driven from its BASE pin) is recorded as an LDO with AVDD as its output, set by the 1.25 V bandgap and the feedback divider; its drop is not counted as the HX711's own dissipation, and an HX711 with the regulator unused is not listed as a regulator.
- Thermal analysis estimates a linear or switching regulator's load from the power budget of its output rail, counting a regulator it feeds at that regulator's own load; a load guessed from output capacitance alone now raises at most an info finding. A switching regulator with no power-budget load is now assessed at that guessed load instead of being skipped.
- The voltage-mismatch check (VM-001) reads a part's logic level from its I/O supply pin (a VCCO bank supply only on an FPGA or CPLD) and no longer reports a net when another supply of the part matches the other side. A part on a negative rail only, or whose I/O supply rail has no voltage in its name, is not judged. A module's VIN, VBAT, VBATT, VUSB, VBUS, VSYS, VSUP, VPWR, AVIN or PVIN input is read as the input of its own regulator, not as its I/O level. Expect far fewer VM-001 findings on FPGAs, SoCs, translators and modules; a 5 V module that also has a 3.3 V output pin is no longer flagged against 3.3 V parts. (#76)
- VM-001 no longer reads a supply-named pin (VIN, VCC, VDD, VBAT, VBUS, VSUP, VPWR) of a part whose symbol types no power pin as a logic endpoint: two regulator inputs on one unnamed net are no longer reported as a 5 V / 3.3 V crossing. Other pins of such a part are still judged.
- FPGA banks drawn as separate units are judged at their own VCCIO rail.
- The voltage-level check now warns when an output drives a CMOS input on a higher supply below its guaranteed input-high level (a 3.3 V output into a 5 V 74HC, 74AHC, 74AC, 74VHC, 74LV, 74LVC or CD4000-series input). An LVC Schmitt single gate (74LVC1G14, 74LVC1G17) is judged at its switching threshold, which a 3.3 V output clears at 5 V.
- `ic_pin_analysis[]` and `transistor_pin_analysis[]` now count and list pins that are wired to nothing (`unconnected_pins`, `unconnected_pin_list`); the fields were empty for every placed pin. The Action report's Unconnected column follows.
- DS-001 and DS-002 name a datasheets folder that holds no PDF instead of reporting that none was found, spelled as it is on disk (the same text on macOS, Windows and Linux), and set `datasheets_dir`. An empty `./datasheets` no longer hides a populated folder one or two levels up or under `docs/`.
- CAN split termination (two 60 Ω resistors to a shared midpoint) is recognised. A transceiver with no terminator on the board is now an info note ("no termination found on this board") instead of a warning, since only bus-end nodes carry one; an unfitted terminator is named.
- KiCad 5 schematics: a `/` inside a label is part of the net's name, shown as `{slash}` in net names as KiCad 6 and later name it (the net's `display_name` keeps the `/`), so net classes read the whole label: `TDIS/GND` is no longer listed as a power rail and `GND/11.6A` reads as ground. Config net patterns written with `/` still match.

### Fixed

- A fitted crystal whose drawn load capacitors are all unfitted gets an XT-001 info note naming them.
- The sleep-current audit leaves out unfitted resistors and regulators, and the power budget names a rail's fitted regulator when an unfitted one shares its output net; the unfitted regulator's net keeps its loads.
- Power sequencing (`power_sequencing`) and the power tree (`power_sequencing_validation.power_tree`) leave out unfitted regulators (the power tree also unfitted load switches), ignore unfitted parts when they look for what drives an enable, and read a charger's CE pin as its enable before its EN1 / EN2 current-limit pins. Both read `CE#`, `CE_N`, `/CE`, `nCE`, `EN#`, `EN_N`, `/EN`, `nEN`, XL1509 / XL7015 EN and BQ25628 / BQ25629 CE as active-low enables.
- A P-channel FET gated by a power mux's status pin (the LM66100 backup path) feeds the mux output from its drain rail, so the mux output no longer gets RS-001.
- TPS2112A is read as a power mux, like TPS2113A.
- USB-C: a sink whose CC1 and CC2 share one pull-down is reported (an e-marked cable's Ra in parallel makes a source withhold VBUS).
- USB-C: the PD controller behind a TPD6S300 / TPD8S300 port protector is named instead of the protector.
- CAN: TI TCAN, Microchip MCP2542 / MCP2558, Infineon TLE925x and other transceivers are recognised, so the CAN bus analysis and protocol compliance check their bus pins. The PR-003 termination check does not recognise the TCAN, MCP2542 / MCP2558 or TLE925x parts.
- CAN: two spellings of one bus line (CAN_H and CAN_HIGH) pair with their own partner, and a found terminator is not lost.
- Ethernet: no magnetics advisory on a sheet that holds neither magnetics nor the connector.
- Ethernet: magnetics behind a common-mode choke are found.
- I2C buses: a net named I2C is a bus line only when its IC pins or a clock / data word in its name say which line; address, interrupt and pull-up control nets are no longer read as SCL.
- The line side of a differential I2C buffer (PCA9614 / PCA9615) is no longer read as an I2C bus.
- I2C bus observations skip a resistor to ground when looking for the pull-up.
- I2C voltage compatibility passes a device when one of its supply rails matches the pull-up (a 1.1 V core or a level shifter's other side is no longer a mismatch).
- A net named with angle brackets (`<GND>`, `<+3V3>`), as KiCad names a net from a label written that way, is read as that ground or rail by the schematic, PCB, EMC and cross-analysis checks. (#72, #73)
- Every script, `analyze_thermal.py` included, runs under `python3 -I` (isolated mode). (#72, #73)
- LTspice installed for all users on Windows (`Program Files\ADI\LTspice`) is found. (#71)
- A resistor whose Value only repeats its reference (`R7` on R7) reads no value.
- No pull-up warning on a charger status pin that drives both ways (MCP73831 STAT) or on a pin tied to its own part's power output.
- A part whose Value marks it not fitted (`DNP`, `DNF`, `DNI`, `NOPOP`, `NOLOAD`, `DO NOT POPULATE`, `Not used`, or a first word `NC`, `NA`, `NF`, `NI`, `NM`, `NP` as in `NA(10k)` or `NC/47pF`) is left out wherever the schematic checks leave out DNP parts; `NC` on a jumper, switch or relay or in a contact list (`NC | COM | NO`) and `NP` on a transistor are not marks. The part's DNP field, the BOM, the sourcing and datasheet-coverage audits, the statistics and the PCB analyzer's footprint checks still follow the DNP attribute.
- EMC connector filtering (IO-001), the cross-check's decoupling and ESD-path checks, CAN termination, USB-C CC resistors, the USB VBUS capacitance sum, I2C pull-up levels, shorted two-pin parts and op-amp gain leave out the same unfitted parts as the detectors, including off-board parts and parts valued as not fitted. The USB VBUS decoupling and ESD checks (UC-001, UC-002) still pass on an unfitted capacitor or clamp.
- Voltage-level (VM-001), LED-resistor (LR-001), pull-up (PU-001), protocol (PR-001..004), power-pin (PP-001), USB connector (UC-001..004) and IC absolute-maximum (VD-002) checks, current-sense ICs, regulator output-voltage observations and LED driver picks skip parts marked DNP, excluded from the board or valued as not fitted. A pull-up whose only resistor is unfitted still counts as drawn, so no missing pull-up is reported.
- LR-001 reports a missing LED resistor only where the sheet shows the whole path: a string straight from a rail with a power symbol to ground, even when ICs share the rail, unless the rail is known to sit at or below the string's forward voltage. An LED on an IC or module pin, a connector, another LED string or a dangling pin is not judged (on a KiCad 6 or later sheet an unconnected pin is still reported as a single-pin net), nor is a string of three or more that only connectors, jumpers, test points or mounting holes feed from a rail of unknown voltage.
- The LED audit reads a 1-10 ohm series resistor (an IR LED's 3 ohm), except one on the node of an IC, which is that IC's current-sense resistor.
- An LED on the drain rail of a P-channel FET is no longer credited to the FET when its gate is tied to ground or a rail, pulled to ground through a resistor or driven by a controller's GATE pin, or when its drain is USB bus power (VBUS); those are reverse-polarity, ideal-diode and power-path shapes.
- A buzzer or speaker an IC output drives on its second pin reports that IC as its driver.
- Decoupling capacitors on a rail with no estimated regulator output voltage (no regulator drives it, or its regulator's output is not estimated) are derated at the voltage the rail's name (or a configured override) gives, so they get an applied voltage, derating factor and effective capacitance like the ones on a regulator output.
- Net names such as `USB_2P0` or `PCIE_3P0` (a version) are no longer read as 2.0 V or 3.0 V, and a channel name such as `V-1` no longer marks a regulator output as negative.
- Connectors whose symbol name counts N x 1 pins (CONN_3x1, JUMP_2x1, HEADER_2x01, Conn_02x01) are reported as single-row, not dual-row.
- A VSS net that a label or a power symbol names as a negative voltage (-5VA) is read as a negative supply, not as ground: it is no longer the ground end of a divider or an RC filter, nor a grounded emitter; a board-ground symbol on the net still makes it ground. A regulator's VO pin typed as an input no longer hides a feedback divider behind it.
- A resistor whose value is a capacitance or inductance (0.1uF, 470 nH) is no longer read as a tiny resistance, which removed false current-sense detections and absurd power-derating errors.
- An inductor-typed ferrite bead valued in ohms (600R, 220r 700mA) is no longer read as hundreds of henries, so it no longer forms an LC filter at a few hertz.
- Resistor values written with E for ohms (100E, 4.7E, 0E, 39.2E_1%, and 4E7 for 4.7 Ω) are now read.
- Resistor values written as a plain number with a package, tolerance or power field (49.9_1%, 100_0402, 10_1W), or as R_ and a number of two or more digits (R_100), are now read as ohms.
- TMUX analog switches, TRACO TSR non-isolated regulators, RF shield cans, IEC mains connectors and power symbols no longer make a board report an isolation barrier, and a library named after the project (`<project>-rescue`) no longer counts as an isolation category. MAX9xxx comparators, sensor interfaces and serializers are no longer reported as audio codecs; the MAX97xx audio amplifiers are reported as amplifiers. An isolated flyback controller's feedback optocoupler is found when its symbol is typed as an optocoupler.
- RF switches, CPLDs and other parts whose library name or order code happens to contain an oscillator maker's prefix (`gsg-`, `-50SG-13`, `Luckfox`) are no longer reported as active oscillators.
- Transistors in a logic gate whose shared node reaches only other transistors are no longer reported as a half bridge.
- Regulator input and output capacitor lists and IC pin decoupling lists leave out capacitors marked DNP or excluded from the board; the pin's neighbour list still shows them.
- Voltage dividers, LC filters, RF matching networks, current-sense shunts, crystal load capacitors and the capacitor and resistor derating checks leave out parts marked DNP or excluded from the board. A resistor whose divider partner is unfitted can now be reported as an RC filter with the capacitor on its node.
- The power budget counts an ESD protection array at its leakage current instead of at an IC's estimated supply current (10 or 50 mA for most arrays), leaves out ICs marked DNP or excluded from the board, and recognises more RGB and bicolour LED pin names.
- The pull-up check no longer asks for a pull-up on an enable or mode pin tied straight to a regulator's input or output rail.
- The STAT pin of an MCP73831 charger is read as a driven output at the charger's supply, not as an open-drain pin at its pull-up: a 5 V STAT into a 3.3 V input is reported as a voltage mismatch and as a level-shifter crossing. The open-drain MCP73832 is unchanged.
- A single-supply SN74LVC or SN74AVC buffer or gate is no longer reported as a level shifter (single gates such as 1G00, 1G04, 1G08 and 1G14 never were, and are unchanged); one with separate VCCA and VCCB pins, or an input or open-drain output pulled up above its own supply, still is. It is no longer listed as a level translator on the cross-domain signals it carries, and its nets stay exempt from the voltage-mismatch check and need no level shifter.
- ERC pin-conflict records name each PWR_FLAG by its own reference and pick the nearest pin as KiCad does; two PWR_FLAGs on one net are reported as a power-output conflict.
- A no-connect flag placed on a hierarchical label or a sheet pin no longer raises "no-connect connected"; KiCad reads it as marking the port unused.
- A sub-sheet from an early KiCad 6 project, read on its own, no longer gives each placement of a multi-unit part the pins of every unit; a symbol with no unit in the file is read as unit 1, as KiCad does.
- A control, status or clock pin tied to a power rail (an enable, reset or clock-select strap whose symbol types it as an output) no longer counts as the rail's source, and a logic output behind an open solder jumper is no longer reported as the rail's missing supply path (RS-002).
- SPI chip-select conflicts count only input pins whose own name is a chip select (`~{CS}`, `NSS`, `SSEL`), so a latch input (`RCLK`, `LOAD`) or a GPIO on a net named like a chip select is no longer a second device, and a net whose only IC pins are a regulator's soft-start (`SS`, `SS/TR`) or a sense pin is not a chip select. A resistor across a CAN differential pair counts as a terminator only when its value is read and below 1 kΩ.
- I2C bus observations now cover numbered and prefixed names (`SDA2`, `SCL_1`, `OLED_SDA`). A line with no pull-up that is another kind of signal is left out of the observations, the I2C bus analysis and its protocol-compliance checks, so it no longer gets "missing pull-up" issues: a display's SPI lines named `LCD_SDA` / `LCD_SCL`, and a numbered address line such as `SDA12` with no SCL partner.
- A BMS cell-voltage pin on a supply-named net (`VBAT_CELL4`, `+Cell12`) counts as a cell tap.
- The Ethernet check recognises more jacks with built-in magnetics: by their centre-tap pins, by a magjack footprint or part number on a generic RJ45 symbol, and by a description that says so. A transformer elsewhere on the sheet no longer hides missing Ethernet magnetics.
- A part is no longer taken for an Ethernet PHY because `phy` or `ethernet` appears inside another word of its symbol or library name, or because its symbol sits in a project library named `ethernet`.
- A switch, isolator or transceiver whose description mentions its own ESD or overvoltage protection is no longer credited as the ESD clamp of a differential pair, nor are Si533xx clock buffers, FSUSB USB switches, ADuM isolators and TP4056 chargers. A transceiver (RS-485, CAN), level translator, mux (TMUX), isolator, regulator or load switch whose description mentions its own ESD or overcurrent protection is no longer classed as `protection`.
- More Type-C controllers that terminate CC themselves are recognised (TUSB320/321/322, HD3SS3220, TPS25730/50/51, PTN5110, HUSB237, STUSB4700, CH224K/A/Q, nPM1300/1304, MAX77751, and a TPD6S300/TPD8S300 with its dead-battery resistor pin tied to CC), so their ports no longer report a missing 5.1 kΩ pull-down; the PD controllers among them are listed as power-path parts.
- A USB Type-C pull-down that returns to the net of the connector's own GND pins counts as a sink Rd when that net is not named as a ground (`Earth`, an unnamed net). The Rd range is 5.1 kΩ ±10 % everywhere, so a 4.7 kΩ pull-down no longer reads as missing.
- A Type-C Rd made of two resistors in series (4.99 kΩ + 120 Ω) is read as one pull-down.
- A TVS or ESD IC whose only protected line is a supply rail (TVS2200, a single-line PESD on VBUS) is listed as a protection device again.
- The ESD ground-via check counts vias on the protection device's own ground net when that net is not named GND.
- A resistor in series with an IC input is no longer reported as the top of a voltage divider when the signal enters at the far side of it; a regulator whose FB pin has such a series resistor reads its output from the real divider.
- The power-pin and rail-source checks know the bootstrap pins named BTST, VBST and CBOOT (TI chargers and converters): they no longer report 'no DC path to a power rail' or 'no declared source' for them.
- An LC filter is no longer hidden when a boot-mode pin is tied straight to ground, or when a microcontroller's boot pin is tied to the supply the filter returns to.
- RGB LEDs whose pins are only numbered count in the power budget, as a 5 mA load on the rail they touch.
- The LED audit no longer gives an LED the resistor of a parallel branch: a chain walk goes on only through an LED that meets the last one anode to cathode, and a power-named net that holds only LEDs, or LEDs and a resistor whose far end is not a rail or ground, is the rail, not an LED node.
- The LED audit reads a current-limit resistor whose value carries a package suffix (`1k_0402`, `330R_0603`) as that resistor, so the LED is judged as resistor-limited instead of "resistor value unparsed" or as driven straight from an IC.
- In the LED-resistor check (LR-001), LEDs in parallel on one resistor share its current, and the resistor's dissipation is reported once.
- Crystal values written without a unit, with a bare `Hz` or with a lower-case `m` for MHz (`32.768`, `7.3728`, `32768Hz`, `8m`) read as the frequency they mean, and a number that cannot be a crystal frequency (a part number, a capacitance) is no longer reported as one.
- A `CSENSE` net is classified as analog, not as a chip select.
- The I2C low-level voltage check judges the SCL pull-up as well as SDA: a strong SCL pull-up (or a mixed-rail pair on SCL) below the UM10204 minimum for a 3 mA sink is reported, and the worse line fills the check.
- Pull-ups that reach their rail through a solder jumper bridged as built are found, so I2C buses, SPI chip selects and reset, enable, interrupt or power-good pins pulled up that way no longer report missing pull-ups.
- A regulator output net named for a voltage (3V3, +5V, -12V) keeps that voltage in `rail_voltages` when the regulator's estimated output differs from it by more than 15 %, or the name is negative and the estimate positive; a negative estimate on a name that reads positive (VEE_12V, 12V_NEG) and a name with two voltages (12V_TO_5V) keep the estimate. The output-voltage mismatch observation still reports a difference in magnitude.
- SPICE transistor benches on a negative supply (-12V, -15V, NEG5V) are skipped with the reason instead of being simulated at +3.3 V, and a regulator output named F+15V or F+8V is read as 15 V or 8 V, so its feedback divider is checked against it.
- A regulator whose output net has a dash between words (TPS-VOUT-3.3V, 5Vout-50V, INJ-2-OUT) is no longer marked inverting, so its output estimate keeps its positive sign.
- Nets named V1P, V2P and the like (an energy meter's voltage-channel inputs, the twins of V1N / V2N) are no longer read as power rails; V1P8 and V3P3 still are.
- Decoupling, inrush and RC-filter results leave out capacitors and resistors marked DNP or excluded from the board. An IC whose only decoupling capacitor is unfitted is now reported as missing decoupling, and unfitted ICs and regulators get no capacitor observations.
- A regulator whose input or output net is unnamed or not named like a rail is no longer reported as missing input or output capacitors when a capacitor to ground sits on that net. (#77)
- A capacitor rated 1 kV or more or marked Y1/Y2 (Y-capacitors, Ethernet shield and isolation-barrier capacitors) is no longer counted as decoupling.
- A capacitor to ground whose value cannot be read (for example `C`, `C_Small` or a part number) now counts as decoupling present; it still adds no capacitance to the rail totals.
- The USB-PD controller record names the controller's own value and lists each CC net once.
- A capacitor value with its voltage glued on (`220u25V`, `1n50V`) reads as the capacitance; part numbers such as `7406N` on a capacitor symbol and a value such as `1e3` are no longer read as capacitances.
- The PWR_FLAG audit now checks every net with a power input pin, as KiCad's ERC does, not only nets with a power symbol, and skips pins marked no-connect. A sub-sheet analysed on its own does not report a net another sheet can drive (one that leaves through a hierarchical or global label, a global power rail, or a net joined by a hidden power pin); analysing the root sheet still checks them.
- Power-sequencing warnings name each sensitive load once instead of once per supply pin.
- An IC's internal-regulator output pin wired only to its decoupling capacitor is reported by PP-001 as information, not as an unpowered supply pin: VCAP, VDDCORE, VREG, VDD_DR, VDDCR, DCOUPL, DCPL, VR_ANA / VR_DIG / VR_PA, REGN, REG and CAP, and per part CP2102N VDD, CH340 V3, ADuM4160 / ADuM3160 VDD1 / VDD2, USB3320 VDD33, USB2244 / USB2517 VDD18 / VDD18PLL, TPSI3050 VDDM, PSoC 4000 VCCD and ATM90E32 VDD18.
- An IC supply pin fed from a battery, from a regulator output on an unnamed net, or through a series filter resistor up to 1 kΩ is no longer reported as having no DC path.
- Trace-width checks (TW-001) take a regulator output's current from the power budget when the regulator has no current estimate, so those rails are checked too, also on boards where no regulator has one.
- The power budget counts each die of an RGB or bicolour LED through its own resistor, finds every addressable LED on its supply pin, and counts loads behind a fuse on the fused rail. Unfitted and off-board LEDs and series resistors add no load.
- TVS diodes named by their series (SMF, SM6T, SM712, P4KE and others) or described as TVS in the symbol are detected as protection devices, so a USB VBUS with one is no longer reported unprotected.
- ESD arrays report the ground they clamp to and the supply rails a diode array protects, and no longer list unconnected pins as protected lines.
- KiCad 5 pins typed not connected (unused connector pins) no longer count as unprotected connector signals in the ESD audits.
- An LED's colour is read from whole words, the value first and then the symbol name: `Infrared` and `Ultraviolet` are read, `LEDRED`, `BlueLED` and `PCAmber` still are, and a library nickname such as `mirrored` or `Shared` no longer makes an LED red. A value `Green` on a red symbol reads green.
- Addressable LEDs (WS2812, SK6812, SK6803, APA102 and similar) no longer get an LR-001 "no current-limiting resistor" error: they set their own current, as the LED audit already assumed.
- A part with an unusual reference prefix (PD1, LD4, POT1, DS1, RF-C10) takes its type from its symbol (resistor, capacitor, inductor, LED, diode or transistor) instead of the prefix's first letter.
- Ferrite beads written as an impedance at a frequency (`330 OHM@100MHZ`, `120 Ohm @ 100 MHz`, `33Ω @ 100MHz`, `600OHM/2A`) are typed as ferrites, not inductors.
- Instrumentation amplifiers are no longer reported as op-amp stages (they showed up as comparator / open-loop); the RC filters at their inputs are reported.
- Current-sense amplifiers are recognised by part number; a part whose library name merely contains "ina" (such as "Trinamic") is no longer read as one.
- ADC resolution reads 10-bit for MAX11610/MAX11611 and 18-bit for AD7606C-18.
- P-channel MOSFETs named only by their part number (IRLML6402, AO3401A, DMG2305UX, Si7463DP, BSS308PE, AOD417, SQJ407EP, WSP4409A and others), by a generic P symbol name such as MOSFET-P_DFN2015, or described as P-CH are read as P-channel, and a P-channel MOSFET whose source sits on ground no longer reports its drain as a power net.
- A diode counts as a MOSFET's flyback diode only when it points the right way and is not a zener or TVS (BZY zeners included). One across drain and source counts only on a bridge leg; a lone switch's flyback diode must run from its drain to the supply, or from ground to a P-channel drain. Diodes whose pins are named A and C are judged by direction too.
- Two MOSFETs stacked in a logic gate are no longer reported as a half bridge; their own transistor records come back.
- A transistor is no longer reported as driving an LED that only shares a supply rail with it: not through a pull-up from its drain or collector to that rail, and not when its drain or collector is ground, an N-channel MOSFET's drain is the rail itself, or the collector of an NPN transistor (an emitter follower) is the rail. That LED is now checked by the LED audit like any other. A drain or collector on a net that is a rail or ground by its name alone (`IR-_GND`, a sub-sheet port named `3V3`), with no power symbol or supply pin, still drives an LED in its switched path.
- ESP32 and ESP8266 modules named only WROOM or WROVER (for example ES-WROOM-32, WROOM32) are recognised as wireless modules and get the FCC suggestion, and Espressif modules and chips (WROOM, WROVER, ESP-12E, ESP32-C6) are recognised on an M or other unmapped reference too, development boards excepted. A KiCad 4/5 rescue symbol name no longer lends its project's words to the part type.
- FCC and CE radio suggestions name the RF transceiver, or the RF chain's parts, instead of an empty name.
- The low-impedance allowance for feedback dividers (FS-001) on LM2596 and LM2576 bucks and on LM317-style and 1117-family LDOs now applies to their adjustable versions only.
- Part-family detection (wireless modules, RF chains, sensors, reset supervisors, LVDS serializers, I2C addresses), certification hints and isolation detection read a rescued symbol by its own part name: a charger, key switch or crystal rescued from a board named after its radio (ESP32, nRF52) is no longer reported as a wireless module or RF transceiver.
- A regulator is no longer hidden, or marked inverting, by the name of the library it sits in: a project library named after its board or main part (an ESP32 Feather, an ADS1262 board, an inverter) no longer drops its LDOs and converters or flips a buck's output negative. ADC detection likewise reads the part, not its library's name.
- DACs (DAC53401, DAC8551), GaN power stages (EPC2310x) and MOSFET gate drivers (NCP81155, ADP3110A, LTC7061) are no longer listed as regulators.
- A regulator's switch node is no longer reported as a rail with no source (RS-001), and a regulator is no longer listed as a sequencing-sensitive load of its own output (PS-001).
- A rail switched on by a P-channel MOSFET from a powered rail is no longer reported as having no source (RS-001), or as powered only through an open solder jumper (RS-002). A reverse-polarity, ideal-diode or USB power-selector FET, whose drain is its input, does not count as powering that input.
- When a regulator's FB pin sees more than one resistor divider, the one fed from the regulator's output sets the output-voltage estimate; a resistor-capacitor compensation leg is no longer read as the divider.
- A regulator whose part number states its output voltage (LM2596S-12, MIC4680-5.0) keeps that voltage when its FB pin also carries a resistor divider; the divider is still listed. A bare two-digit suffix (AP1117-33) does not outrank the divider, and Diodes' `-13` reel code (AP64501SP-13, AL8861Y-13, AP2152SG-13) is no longer read as a 1.3 V output.
- Output-voltage estimates use each part's own data-sheet feedback reference for the TPS6102x, TPS561/562/563/564 families and LM2731/LM27313, and the SPICE feedback check judges these parts and the LMR33640 instead of noting a family default. A member of those families with no entry of its own no longer takes another member's value.
- onsemi NCP1117 / NCV1117 / NCP1117LP order codes (NCP1117ST33T3G, NCP1117DT12G, …), the 12 V and 15 V LM2678, LM2676, LM2575, LM1085 and LM340 parts, and the fixed-output TPS61024-27 / TPS61031-32 now give their fixed output voltage. RECOM R-78 modules (R-78E5.0-0.5, R-78B12-2.0, R-78AA, and names written `R_78`) give their output voltage instead of their output current, and are typed as switching regulators on any symbol.
- A resistor divider hanging from a regulator's sensed output (a DDR reference, an ADC tap, another chip's threshold pin) is no longer reported as its feedback divider, which also removes the 'feedback divider impedance too low' notes it caused.
- MIC23050 is analyzed at its 4 MHz switching frequency, and LM2675 is recognized as a switching regulator (260 kHz), not an LDO.
- Output-voltage estimates use the data-sheet feedback reference of the LT8606, LT8607, LT8608, LT8608S, LT8609, LT8609S, LT8610, LT8614, LT8640, LTC3610, LTC3620, TPS565201, TPS565208, TPS73101, TPS79301 and LM5122, and the SPICE feedback check judges these parts. Other LT860x parts no longer take the LT8640's 0.97 V. The fixed-output LT8607-5, LT8609A-5, LT8610A/AB-5 and LTC3620-1 give their output voltage. A regulator whose Value names a part with no reference-voltage entry no longer takes the entry of the symbol it was drawn with (an LT1085CT on an LM337 symbol).
- The LMR51606 and LMR51610 use their 0.8 V feedback reference (the LMR51610 was read as 0.6 V, the LMR51606 had no entry), including the X and Y frequency options (LMR51610X), so their output-voltage estimate and SPICE feedback check use the right value.
- TV-001 counts a stacked via column (vias at one point on one net, layer to layer) as one via, weighted by its narrowest drill, so an HDI thermal pad is no longer graded as if each layer pair were a separate via.
- A schematic whose sheets are placed hundreds of times is read much faster: the time no longer grows with the square of the instance count. Results are unchanged.
- Writing a large analysis with `--output` needs much less memory (a 470 MB schematic result peaked at 3 GB, now under 1 GB); the file is unchanged.
- ML-001 no longer reports a switching inductor as close to itself when the inductor also sits in an RF chain.
- A schematic or board with a coordinate that is not a finite number (`nan`, `inf`, or text) is analyzed with that coordinate read as 0 and one diagnostics entry. Before, the schematic stopped with a traceback and the board wrote `NaN` into its JSON.
- `--text` together with `--output` or `--analysis-dir` prints the text report and also writes the JSON, on every analyzer. Before, one of the two was silently skipped.
- The `--no-hierarchy` help says what the flag does: a sub-sheet is analyzed as given instead of from its project root.
- An inductor marked `NON SHIELDED` or `SEMI SHIELDED` (with a space) is no longer treated as shielded by the EMC inductor-leakage check.
- A `.kicad_dru` rule that sets one constraint under its old and new name (`hole` and `hole_size`, `mechanical_clearance` and `physical_clearance`) refuses the file, as in KiCad.
- A rail driven by an IC or reference output pin (a reference, charge pump or regulator output typed as an output) is no longer reported as having no source.
- A reference-named net that powers an IC through a V-, VEE, VBAT, VIO or passive supply pin is treated as a supply rail, so the rail-source check (RS-001) and the missing-decoupling observation now look at it.
- More `.kicad_dru` files are read as KiCad 10 reads them. A negated or arithmetic bound without a unit (`-0.1`, `2*0.25`, `solder_paste_rel_margin (opt -0.1)`) no longer refuses the file. A bound KiCad cannot read now does: a unit in the wrong case (`0.1MM`), a unit on `via_count`, time units outside `length` and `skew`, bounds of different kinds in one constraint (a length with a time, an angle or a bare number), a `min_resolved_spokes` count written as a `(min …)` bound, a value without its `(min …)`, a tab or line break inside an expression, a unitless decimal-comma bound such as `(min 0,1)`.
- A `.kicad_dru` whose condition KiCad cannot parse (a missing operand, unbalanced parentheses, a character outside the expression language, or an expression whose only number has no unit, such as `A.Width > 0.2`), or that uses a text variable the board and project do not define, is refused as KiCad refuses it.
- A custom rule whose `(layer …)` names a copper layer by the board's own name for it now applies to that layer's tracks, vias and annular rings, not only to holes.
- Monte Carlo tolerance runs vary each part of a parallel resistor, capacitor or inductor group on its own, at the tolerance in its value, so the reported spread is no longer overstated for paralleled parts.
- `simulate_subcircuits.py` refuses a symlinked `--workdir` even when no simulator is installed, instead of reporting the missing simulator first.
- A failed simulation's diagnostics entry no longer copies the run folder, model-cache or project path from the simulator's error text; those parts read `<workdir>`, `<model-cache>` and `<project>`, so the entry no longer depends on where those folders are.
- `analyze_harmonic_limits.py` and `run_external_deck.py` accept `--output /dev/stdout`, `/dev/null` or another stream, which they write directly instead of failing on a temporary file under `/dev`.
- On Windows, an `--output` that cannot replace a read-only file no longer leaves a temporary file beside it.
- `datasheet_verify` treats an extraction with an infinite, NaN or true/false quality score as untrusted and reports it with no score, so its JSON stays valid; the extraction cache re-queues an extraction whose recorded score, version or retry count is not a finite number.
- Typed datasheet lookups no longer return the extraction of a different part whose number differs only in punctuation (BAV99/215 vs BAV99 215).
- The voltage-derating check (VD-002) finds extractions written by the datasheet cache manager and no longer reads another part's file whose number differs only in punctuation.
- With `--analysis-dir`, a new or updated run drops the previous `gerber.json` when the Gerber files it was built from have changed, instead of carrying it forward; a Gerber file that is missing or cannot be read leaves it in place.
- `capability_mode.json` records `platform: unknown` outside Claude Code instead of always `claude-code`, and its `datasheet_coverage_pct` reads a legacy `datasheets/index.json` download manifest instead of reporting 0 %.
- `analysis/capability_mode.json` reports the datasheet extractions of the analysed project, not of the folder the command was run from.
- On Windows file systems where a file's identity reads differently through the open handle, datasheet extraction reads are refused with a one-time warning instead of silently.
- `cross_verify.py` no longer reports board-only footprints (logos, graphics) as orphans or parts excluded from the board as missing; it reports a DNP setting that differs between a symbol and its footprint instead of warning on every DNP part that has a footprint (boards older than KiCad 8 carry no footprint DNP flag and are not compared); and it measures each fitted decoupling capacitor against the nearest fitted IC on its rail instead of reporting every capacitor as not found. A capacitor further than 5 mm warns only when the PCB analysis measured that distance between pads; bulk capacitors (1 µF or more) and distances taken between footprint centres are reported as info.
- `bom_manager.py` follows sub-sheet file names written with backslashes or project text variables such as `${PROJECTNAME}`, so those sheets' parts are no longer missing from the BOM.
- `bom_manager.py` reads Value, Footprint, Datasheet and Description in any letter case (the last duplicate wins; Reference keeps the first), as the schematic analyzer reads field names and duplicate fields, so BOM lines no longer split or lose those fields over case.
- `diff_analysis --text` on two runs of unchanged design files says `analyzer change only` in its first line and lists the analyzer's regressions as analyzer changes instead of design regressions. JSON output and exit codes are unchanged; gerber and cross-analysis outputs still exit 1, with a message naming the outputs it can compare.
- `diff_analysis --text` on two Deep Review files counts a finding that only changed its wording once, as likely reworded, instead of as one fixed and one new.
- `summarize_findings` counts only the analyzer outputs in a run folder (`schematic.json`, `pcb.json`, `lifecycle.json`, ...) and warns about any other JSON file there instead of adding its findings to the totals.
- Issue bodies from `export_issues` escape `|` in summaries, descriptions and recommendations, and a component value starting with `#`, so analyzer text cannot form a table or a heading on GitHub.
- `diff_analysis --analysis-dir` diffs the run the manifest marks current against the run before it, instead of the two newest folder names; the review instructions point at the project's own `analysis/` folder.
- Deep Review's datasheet check no longer uses a stray `<MPN>_*.pdf` for a part the datasheet manifest records as not found or failed; a datasheet saved by hand as `<MPN>.pdf` is still used.
- Datasheet sync no longer searches distributors for passive value codes and value combinations (`4k7`, `2u2`, `100nF 50V`, `10K 1%`, `1uF/16V`) in MPN or Value fields.
- A `--force-all` refresh whose new datasheet looks like a different part keeps the previous datasheet even when both have the same file name: the new file is checked before it replaces the old one.
- Mouser datasheet sync waits 2 seconds between API calls by default, Mouser's published 30 calls a minute.
- The lifecycle audit now tells a distributor that answered without a match from one that never answered. Rows that no distributor answered are marked heuristic, so the trust level drops. The credentials hint appears only when a distributor that was asked never answered. An LCSC-only run says when LCSC did not answer. stderr names each distributor that never answered, and why.
- `summary.lifecycle_issues` counts only the lifecycle findings a distributor answered for that are not plain active rows.
- A Mouser error reply, such as a rejected API key, no longer stops the lifecycle audit or its `--suggest-alternatives` search.
- An MPN field that lists alternatives (`1012, 1012C`) is also looked up by its DigiKey or Mouser part number; that answer counts only for the alternative it names.
- The lifecycle part-number lookup reports a skipped search hit only when no hit matched, and names it as the search hit.
- `lifecycle_audit --suggest-alternatives` no longer crashes on an end-of-life part with two or more suggested replacements, and a row for an MPN field that lists alternatives keeps naming the part numbers it checked.
- Capacitor and inductor values written with an uppercase prefix (`100N`, `4U7`, `22P`), resistor values with a current rating (`1R/2A`), values with grouped digits (`1 000k`), and values followed by comma-separated fields (`100nF,50V`, `10k,1%`) now read correctly, so filters, dividers, decoupling and crystal load checks include these parts.
- RF matching findings are identified by their antenna, so adding or removing one no longer changes the `finding_id` of the others. Every RF matching `finding_id` changes once with this release.
- Switching regulators on `Regulator_Switching` symbols with a non-U reference (REG1, PS1, VR1) are detected as regulators instead of switches.
- Load and power-distribution switches (Diodes AP2265x/AP2280x/AP2261x/AP255x, Vishay SiP32xxx, Microchip MIC20xx, onsemi FPFxxxx, TI TPS205x) are reported as power-path switches, not LDOs; the part number in the value decides over a borrowed symbol name.
- `-BATT` is read as a battery return like `BATT-`. Names such as `GND_EN`, `GNDDETECT`, `+12V_F19_BKGND`, `0VCC` and `0VDD` are no longer taken for ground, and a dash splits a net name into words (`HP-VGND` is a virtual ground).
- Nets that carry a ground symbol are read as ground whatever label names them, unless the name reads as a supply; this covers the SPICE ground `0` and a board ground that a global label renames. A `COM` net is ground when it carries a ground label or an IC ground pin, or is the common return of an isolated DC-DC converter.
- `rail_voltages` lists 0 V for every net read as ground (of the VSS family only `VSS` itself, since `AVSS` or `VSSA` can be a negative supply), and the ESD gap check (EG-001) no longer lists such a net as an unprotected connector signal.
- A VSS net that a regulator drives, or that the project config gives a negative voltage, is treated as a supply: its capacitors count as decoupling, a missing output capacitor is reported, and it is no longer the ground end of a divider. A VSS net that carries a GND symbol stays ground, and an enable pin on a VSS ground reads as tied to ground.
- ESD arrays whose only return is Earth or chassis name it as their clamp net, and an array pin on Earth is no longer listed as a protected line.
- Net names that end in a monitor, feedback, enable or sense word (`PWR_OK2`, `5V_FAULT`, `5V_ISENSE`, `12V_{FB}`, `VBAT_ADC`, `VBUS_DIV`, `VBAT_READ`) and power-LED nodes (`PWR_LED`) are no longer read as power rails. Rail-source, decoupling and trace-width checks stop firing on them, and a battery or bus sense divider through such a node is now reported. `VDD_ADC`, `+3V3_ADC`, `3V3_LED` and filtered rails such as `VBAT_FLT` stay rails.
- Resistor, capacitor and inductor values written the way KiCad library symbols are named (`R_5k1_0402`, `R-5k1-0402`, `R5k1`, `C_100n_0402`, `10k_0603`) or with an ohm R after the prefix (`5.1kR`, `12kR 1%`, `100mR`) are read, so filter, divider, decoupling, current-sense, USB Type-C, level-shifter and sleep-current checks see them.
- A value with an underscore is no longer read as one long number (`330_0402` was 3.3 MΩ).
- USB-C CC checks pick the 5.1 kΩ pull-down when a CC pin has more than one resistor, no longer pass a 5.1 kΩ resistor that does not go to ground, and treat CYPD3175 and FUSB303 as controllers that terminate CC themselves.
- A sub-ohm shunt or link between two rails no longer gets a power-derating error computed from the difference of the rail voltages.
- A resistor between a negative supply and a VSS-named net such as AVSS or VSSA is no longer rated as if that net were 0 V. A net named VSS, or one that carries a GND symbol, is still read as 0 V.
- A regulator enable pin held only by a pull-up resistor (or a UVLO divider) now reads as always on, and a pull-down is no longer reported as a pull-up; the sleep audit no longer says such a regulator can be disabled. An overbar enable such as `~{EN}`, which the pull-up holds off, stays controlled, and so does a labelled enable in a sub-sheet analysed on its own, whose driver can be on a sheet that was not read.
- A regulator whose power-good drives its own enable is no longer listed as sequenced after itself.
- The sleep audit counts power LEDs wired straight to ground, and reads a battery rail's voltage from the battery symbol (2xAA, coin cells, stacked cells) instead of always assuming 3.7 V.
- TPS54202, TPS54560, LM338, LM350, SPX1117, LMR50410 and LMR51625/LMR51635 take their datasheet feedback reference, and the fixed SPX1117 order codes (`-L-3-3`, `-L-5-0` and the like) and the fixed LMR50410-Q1 versions (Y3, Y5) give their output voltage; the entries for LMR51620, LMR51630, LMR51640 and LMR51660, which do not exist, are gone.
- A regulator whose Value names a different part no longer takes a fixed output voltage from the symbol it was drawn with.
- Rail voltages read from net names understand comma decimals (`3,3V`), P-notation (`1P2V`, `V1P8`, `VDD3P3`) and a minus after a space or underscore (`VEE_-12V`, `GENERATED -5V`); a dash between words (`USB-5V`) is still no sign, and a net named after a part's own pin (`V2P3` on pin 3 of V2) gets no voltage.
- The negative half of a split supply named in pairs reads negative in rail voltages, power rails and regulator outputs: `7V0_N_1` beside `7V0_P`, `F-15V` beside `F+15V`, and `V12N` / `V12P` (-12 V / +12 V); `7V0_N_1` also in op-amp benches. A name without its twin (`230V_N`, `1V5_N`, `USB-5V`) keeps its positive reading.
- ST L78, L78L, L78M, L78S, L79 and L79L regulators (L7805CV, L78L33ACZ, L7912CV) report the fixed output voltage of their order code, also when drawn on a generic 78xx symbol.
- Fixed-output regulators read their voltage from more order codes: ST LD1117 and LDL1117, onsemi NCP1117I, Microchip MIC23050, the TI LMR36506 fixed versions, and the `-5` versions of LM2596, LM2576, LM2575, LM2595, LM2574, LM2675, LM22676 and LM22678; invisible direction marks around a part number no longer hide it. Fixed versions no longer report the adjustable versions' reference (1.25 V for LD1117 and NCP1117I, 1.23 V for LM2596-5), and LD33, which no cited data sheet lists, gets none.
- onsemi and TI negative fixed regulators (MC7912, MC79L05, MC79M05CDTG, uA7905) and bare 79xx values (79L05, 7912) report a negative output voltage, and a fixed part whose part number gives no sign, fed from a negative rail (LM2990SX-5.0 on -12V, LT3015EQ-2.5 on -5VA), is read as negative instead of positive, so a VSS or VSSA supply it drives gets its -5 V in `rail_voltages`. A positive regulator's order code on a negative rail (an L78L33 fed from -3V3) gives no output voltage.
- The "Single-pin nets" design observation lists its net names in `nets`; the list was always empty.
- VM-001 no longer reports a higher-voltage part as overdriving a net where it only has an input (gate-driver, motor-driver and logic inputs, memory address lines); the level on a net comes from the pins that can drive it, or a pull-up. A symbol that types every pin `input` is read as before. (#76)
- VM-001 no longer reads the channel pins of an analog switch or multiplexer (CD4051, 74HC4066, DG4xx, ADG, TMUX, TS5A, MAX306 and BL1550 / BL1551 families, and family symbols such as ADG44x) as drivers: such a part passes the level it is given, so a higher-supply switch does not put its own level on the net. A higher level driven into a lower-supply switch is still reported.
- VM-001 reads a fault flag (`FAULT`, `nFAULT`, `FLT`) that has a pull-up at the pull-up rail, so an open-drain flag pulled up to the logic supply is no longer reported against the driver's higher supply; a flag with no pull-up keeps its supply level. A charger's power-good and standby pins are read as open-drain.
- VM-001 no longer treats an ESD protection array (USBLC6, SRV05-4, PRTR5V0U2X, TPD-family parts) as a logic endpoint: its clamp pins on a lower-voltage data line are no longer reported against the array's supply, as the cross-domain check already did. The other parts on the net are still compared.
- VM-001 and `needs_level_shifter` treat the enable pin of any regulator the analyzer detects as a compatible endpoint, not only of regulators named in its part-family list, and read overbar-named enables (`~{SHDN}`, `~{EN}`, `/SHDN`) as enables. An IC that only contains a regulator (a microcontroller or radio module) keeps its checks.
- `needs_level_shifter` reads an open-drain output (an open-collector pin, a power-good or charger status pin, a pulled-up fault flag) at its pull-up rail: a power-good pulled up above its reader's supply is now flagged, one pulled up to the reader's rail or below it is not, and an open-drain output with no pull-up is not compared.
- `components[].connector_layout` reads the row count in the footprint name when the symbol name gives none, and no longer reads the library nickname.
- CAN buses named with a bus number (`CAN1_H` / `CAN1_L`, `CAN1H`, `CAN_2_L`, `CAN1_HIGH`, `MCAN0_H`, `FDCAN1_H`, `CAN2_H+` / `CAN2_L-`) are detected, paired by number and checked for termination; `CAN1_HS`, `CAN0_LED`, `CAN2_LOAD` and `TCAN1_L` are not bus lines. A numbered name on a label or one part alone, with no device on the net, adds no bus and does not hide a transceiver's own pair. Names with no number between `CAN` and the line letter pair by the same rule (`CAN_H+` with `CAN_L-`, `CAN_HIGH_1` with `CAN_LOW_1`), so two such buses, or one beside a numbered bus, each keep their own result.
- A CAN transceiver whose bus nets carry no bus-line name is judged on its own CANH and CANL pin nets first: a terminator or split termination there is found, and the result names those nets. A terminator on another CAN pair is credited only when it is reached from the transceiver's pins through at most two fitted series parts (a common-mode choke, filter, ferrite, net tie or a resistor under 100 Ω), never through a connector, jumper, IC or rail, so a second transceiver's bus is not credited to the first. An unfitted transceiver is judged only when the board has no other CAN bus. A CAN controller with no bus pins, or a transceiver whose bus pins are unconnected, adds no second bus beside a transceiver's bus, and unconnected bus pins are not reported as a bus.
- A buzzer or speaker whose first pin reaches the supply through a jumper, resistor or diode, and whose second pin a transistor switches to ground or a rail, is reported on that second pin's net as transistor-driven.
- An IC on the supply rail or ground behind a buzzer's series resistor is no longer named as its driver, and no longer marks the buzzer as driven straight from a GPIO.
- PU-001 no longer asks for a pull-up on pins whose name merely ends in OD (QOD quick-output-discharge, VOD, FOD, RF_MOD, a battery protector's OD gate drive); names that end in a separate OD word (`PWRONRSTN_OD`) and `…GOOD` pins are still checked.
- PU-001 no longer sizes the top resistor of a divider into a pin that is not an output (an enable-threshold divider) as a pull-up, too strong or too weak; on an output pin (an open-collector PG) the resistor is still the pull-up and is checked.
- Inductors drawn with KiCad's ferrite-core inductor symbols are no longer reported as ferrite beads when their value gives an inductance.
- Trimmers and potentiometers on RV, V or VR references get their real part type, and a part drawn with a capacitor symbol on a CR, RS, RN, RT, TH or D reference, or valued in farads on a multi-letter R reference such as RF-C10, is a capacitor.
- Resistors, capacitors and headers whose symbol name or description mentions an oscillator (an imported symbol named after its sheet) are no longer reported as oscillators.
- Regulators on V or VR references, and regulators whose KiCad 5 rescue symbol came from one of KiCad's regulator libraries (Regulator_Linear, Regulator_Switching), are found as regulators.
- Fixed-output regulators whose order code carries the voltage (Torex XC6206 / XC6210 / XC6220, Microne ME6211, Holtek HT73xx, TI TLV755 / TLV757 / TLV743 / TLV1117LV / LP5912, MaxLinear SPX3819, onsemi MC78xx, TI µA78xx, Fairchild KA78xx, Nisshinbo NJM78xx, I-Core AiP78xx and bare 7805 / 78L05 codes), AMS1117-5 and NCP1117-5, LM4040 references and the 12 V / 15 V LM2595, LM2574 and LM2675 now report their output voltage. Murata OKI-78SR modules read 3.3, 5 or 12 V instead of their 78 or current rating. XLSEMI XL6009 and XL6019 boost converters use their 1.25 V feedback reference.
- A label Value that states its own voltage (for example `3.3V Reg`) no longer takes a different voltage from the regulator symbol it borrows, and a bare 78xx / 79xx Value names its own part, not the symbol's: `79L05` on an LM7812 symbol reads -5 V.
- A current rating in a regulator name (`LM2596S-12A`) is no longer read as its output voltage, a voltage written with an underscore (`AMS1117-3_3`) is read like `AMS1117-3.3`, and an `SPX1117` fixed-voltage name outside the order codes (`SPX1117M3-L-3-30`) gives no voltage. A positive-only family with a decimal suffix (`LM2596S-5.0`) fed from a negative rail gives no output voltage, like a positive order code.
- An IC supply pin whose net is driven by a power output pin or an IC output, or carries a PWR_FLAG beside a part, a pin or a sheet label that can bring the supply in, no longer reports 'no DC path to a power rail' because the net's name is not a rail name. A PWR_FLAG on a net that holds only capacitors and IC pins keeps the error. A supply fed through an on/off switch from a battery or a rail is no longer reported as AC-coupled. (#77)
- Gate-driver and converter bootstrap pins named HB, CB, BS, BOOST or VB no longer get 'no DC path to a power rail' when a capacitor joins them to the part's own switch pin; converters with such a pin (or BTST, VBST, CBOOT) now report a bootstrap.
- A power multiplexer, ideal diode or power switch the analyzer knows (TPS2112A to TPS2117, TPS2120 / TPS2121, LM66100, LM66200, LTC4417, AP214x / AP215x) counts as its output rail's source only when one of its inputs does. A divider or bias tap named like a rail (2V5, VIN_UVLO) no longer reports 'no declared source'; a rail whose upper resistor leads down to a lower-voltage node that only feeds IC inputs is still a rail.
- A resistor value written as R followed by a number (R470, R22, R49.9) is read as ohms, so USB series resistors, LED resistors and RS-485 terminators are no longer taken for milliohm shunts. A leading zero (R047, R05) keeps the European reading.
- A part with a pin named SW or PH that is not a converter (a PLL's fast-lock switch, a motor driver's phase pin, a clock pin) is no longer reported as a regulator because an inductor sits on one of its other pins; a converter's inductor is looked for on its switch, input, output, feedback and bootstrap pins.
- Design observations no longer list a resistor-divider tap that only feeds IC inputs among an IC's supply rails.
- The switch-node pin a bootstrap capacitor returns to (HS, SW, PH, VS) and the A4910 / TMC5160 CA / CC bootstrap pins no longer raise PP-001 or make their net a rail for RS-001; RS-001 wording on a rail of bootstrap pins follows the same test.
- RS-002 (rail has no source unless a jumper is soldered) is not raised when a connector or battery sits on the rail, except a debug probe's target-reference pin on a rail that powers on-board parts; RS-001 reports it instead and names each open jumper.
- The voltage-level check no longer flags the enable pin of a power module (Murata MYMGK, MPS MPM, MAX42410 / MAX42411), or a regulator or load-switch enable named `ON/OFF`, `EN/UVLO` or `EN/SYNC`.
- An open-drain output with a pull-up and a pull-down is judged at the level the pair sets, and a logic optocoupler output (6N135-6N139, HCPL-0600 / 0601 / 0611 / 0630 / 0631 / 0661, HCPL-2601 / 2611 / 2630 / 2631 / 2730 / 2731, HCPL-4661, H11L) at its pull-up rail.
- Outputs of voltage references from a known family (TL431, LM4040, LM385, REF30xx, ADR44x, MAX60xx and similar) and solid-state relay / photorelay inputs are not judged as logic levels; their enable pins still are.
- Teensy 3.x / 4.x / LC, Raspberry Pi Pico / Pico W and Arduino UNO, Mega, Nano, Nano Every, Leonardo and Micro boards are judged at their I/O voltage, not at their input supply.
- A FET whose drain sits on a ground net is no longer reported as having its drain on a power rail.
- A part in a library named with an oscillator word, other than KiCad's own Oscillator library (an Altium import names the library after the sheet, "Local Oscillator_0_MCP9801_0"), is typed by its own description, and a part matched as an oscillator only by its library or symbol name is not reported as one when its description names another part: a temperature sensor or a flip-flop on such a sheet is no longer an oscillator. A part whose own Value names an oscillator (a SiT8008, a TCXO) is still reported as one.
- Schematic and cross-analysis findings name a part with an empty Value by its symbol (`U2 (W25Q64)`) instead of printing `U2 ()`.
- PCB: footprints saved by KiCad 11 with a transform block are placed at their translation, rotation and scale (they were read at the board origin). A scaled footprint gets a diagnostics line: its pad and drill sizes stay the library sizes.
- PCB: keepout rule areas drawn inside footprints are checked like board keepouts; the footprint that carries a keepout is not reported against it. Footprints with pads on a side a keepout covers but no courtyard on any side it covers cannot be tested, as in KiCad, and are now counted in the diagnostics, for board keepouts too. KO-001 lists every violation (it stopped at 50).
- PCB: the board outline includes Edge.Cuts drawn inside footprints (cut-outs as holes, outline footprints as the outline, as KiCad builds it) and rounded rectangle corners; board size, area and edge-clearance checks use it. A part is not checked against its own footprint's cut-out, and a footprint that draws the outline is not checked against it.
- PCB: a closed board outline sets the board width and height from its own loops, as KiCad sizes the board: a footprint cut-out that runs past the edge, or a stray zero-length Edge.Cuts line, no longer widens them.
- PCB: Edge.Cuts ends are joined into the board outline as KiCad joins them, in whole nanometres: a gap of exactly 0.01 mm closes a loop even where floating point puts it just over, and a loop that needs two such gaps to close stays open, as in KiCad.
- PCB: on KiCad 10 boards, nets named like numbers (`+5`, `0`, `-12`) are read as those nets; an unquoted net number still means that net number (`0` = unconnected).
- PCB: a back-drilled pad or via no longer connects to zones on the layers the back-drill removes (`--full` connectivity); a back-drill whose span ends on a layer the board does not have removes nothing, as in KiCad.
- PCB: KiCad 11 ellipses and elliptical arcs are read on Edge.Cuts, courtyards and copper.
- The EMC ground-pour check at the board edge (BE-002) samples each outline edge along its own shape. A circle (a round board, or a footprint's mounting-hole cut-out, now part of the outline) was sampled on a line from the board origin, which gave false warnings; a rectangle was sampled along its diagonal, an arc along its chord, and a polygon or curve not at all.
- KiCad 10 projects: bus aliases defined in the project file (`.kicad_pro`) now join their members' nets, as KiCad does; a sheet's own alias with the same name still wins.
- Readers that split a net name into words (chip selects, I2C lines, return and reference nets, SuperSpeed lanes) read it as KiCad shows it, so `GPIO8/CS` counts as a chip select.
- Op-amps whose pins have no name (KiCad 10 writes them empty; KiCad 5 libraries mark them `~`) are detected by pin type, so their feedback capacitors are no longer reported as RC filters.
- Schematic rule areas that mark parts DNP, excluded from the BOM or excluded from the board now apply to the symbols inside them, in the analyzer and the BOM manager, as in KiCad 10 (a part whose only overlap with an area is its field text is not counted yet).
- KiCad 11 symbols with pin-to-pad maps report each pin on the footprint pad KiCad connects it to; a multi-unit op-amp is still read per unit.
- KiCad 11 stacked pin numbers that escape a comma or dash with a backslash are split as KiCad 11 splits them.
- With `--variant`, a KiCad 11 variant that swaps a part for an alternate library symbol reports the alternate's value, footprint and fields, in the analyzer and the BOM manager.

### Documentation

- The SPICE report section is called Simulation Results, and passing benches are described as within tolerance or measured rather than confirmed.
- The kicad skill instructions list `fab_release_gate.py`'s own flags; it takes the analyzer JSON files, not `--analysis-dir`.
- The kicad skill instructions say that pad nets and pin / pad numbers are not compared with the schematic, and point to KiCad's DRC with schematic parity (`kicad-cli pcb drc --schematic-parity`) for that check. (#78)

## v3.0.2 — 2026-11-15

### Changed

- Value, Footprint, Datasheet and Description are read in any case and a later duplicate replaces the earlier one, as KiCad 10 does; a KiCad 6 instance value or footprint of only spaces sets it empty.
- Microcontrollers with port H pins (PH0, PH1) are no longer reported as switching regulators; the regulator and sequencing findings built on them go away, and a rail only they appeared to supply now reports no source.
- TPS62161-63 and TPS63001/2 use their datasheet switching frequency (2.25 MHz, 1.5 MHz); EMC harmonic findings for them move accordingly.
- LED forward voltage comes from one cited colour table for the resistor check and the LED audit; red is 2.0 V, and an `ir` hint must start a word (`IR204A`, `XYC-IRA3212`, not `kira`). A green LED with no other hint now reads 3.2 V instead of 2.2 V in the resistor check, so some green over-current warnings go away, and yellow reads 2.1 V instead of 2.0 V in the LED audit. The LED audit's below-forward-voltage check (LA-004) uses lower colour floors (red 1.5 V, orange and amber 1.8 V, blue 2.5 V, white 2.7 V), so fewer LEDs on low rails are reported as below their forward voltage; UV reads 3.5 V instead of 3.3 V in the resistor check, and an IR LED reads 1.2 V instead of 2.0 V in the LED audit.
- A datasheet download connects to the address the URL check approved, on every redirect, so a host cannot switch to a private address between the check and the connect. With `requests` older than 2.32.2 and `datasheets.allow_private_hosts` not set, downloads use urllib (requests cannot be held to the checked address), and the run notes it once; through a proxy, the proxy resolves the host.
- The headless-browser fallback for datasheet downloads runs only when `datasheets.allow_private_hosts` is set: the browser resolves each host itself, so its connection could not be held to the checked address. Datasheets that need JavaScript (Broadcom, Espressif) are reported with their URL instead, and the run notes once why the browser was not tried.
- `analysis.output_dir` in `.kicad-happy.json` must be a relative path without `..`; an absolute or escaping value is ignored with a warning, and the value from a parent config, or `analysis`, is used.
- Nets that cross a sheet through a bus are named after the bus member, as KiCad names them; scripts or config keyed to the old net name need the new one.
- `design_intent.ipc_class` no longer turns to 3 from an inferred medical or aerospace market. That inference is reported as a suggestion, and the class matches the one DFM judges.
- Datasheet coverage counts PDF datasheets only: JSON files (extractions, the sync index) and links to the same PDF no longer count, so a `datasheets/` folder that holds no PDF now gets DS-001 or DS-002 instead of passing.
- A symbol with a second Value field whose text differs (Eagle imports wrote a hidden empty copy) gets a `duplicate_value_field` entry in `property_issues`, naming the value KiCad 10 shows and the text it ignores; a KiCad 6 symbol whose instance value decides what is shown gets none.
- `statistics.board_area_mm2` and the placement density of a board file that holds several boards on Edge.Cuts now use the summed area of the boards, as KiCad's board statistics report it, instead of the box around all of them; the design-intent large-board signal and the via-spacing area of EMC VS-001 follow the summed area. Width and height still give that box. (#69)
- EMC connector checks (IO-001, IO-002, CK-003, BE-003, SH-001 and the test plan) skip DNP connectors, an ESD device whose nearest connector is DNP is not paired with another one, and IO-001 counts a protection device on the connector's schematic net name.
- Nets named `V-` or `VMOT` are read as power rails by their name, as the EMC checks already did. They now get rail-source, decoupling and trace-width checks; expect new rail-source warnings on such nets that have no regulator or power symbol.
- A virtual ground (`VGND`, `HP_VGND`, `VGND1`) is not read as ground by the schematic, cross-analysis and PCB checks (EMC still treats a name ending in GND as ground), and the PCB ground-domain list leaves it out.
- RS-001 no longer reports a reference node (VREF, 2V5_REF) as a rail without a source unless an IC takes its supply from it, and the missing-decoupling observation leaves out reference inputs that nothing drives.
- `export_issues` labels and dry-run output say `error` where they said `high`, the same severity names every analyzer uses; `critical`/`high`/`medium` are still accepted for `--severity`. A GitHub filter on the `severity:high` label no longer matches newly created issues.
- `what_if` log-sweep columns read `12.92k` and `3.162n` instead of `1.292e+04` and `3.162e-09`; a script that reads `value_strs` as plain numbers should use `values`.

### Fixed

- `voltage_overrides` rejects `true`/`false`, NaN and infinity.
- `search_lcsc.py --details` fetches LCSC stock for keyword hits that jlcsearch returned without a figure before `--in-stock`, `--min-stock` or `--sort stock` judges them.
- An `analysis/manifest.json` larger than 10 MB is backed up and treated as corrupt instead of read whole.
- A `.kicad_dru` with unbalanced parentheses is now refused as KiCad refuses it: none of its rules apply and `custom_rules_error` says why.
- A `.kicad_dru` bound written in parentheses or as arithmetic, such as `(min (0.5mm))` or `2*0.1mm`, is now evaluated as KiCad evaluates it, so the rule is checked; a bound KiCad cannot read refuses the file.
- More `.kicad_dru` files that KiCad refuses are now refused too (an unknown constraint type, item or layer name, a malformed condition, the same constraint twice in one rule), so their rules no longer apply where KiCad applies none.
- A `.kicad_dru` rule with two `layer` items is refused as KiCad refuses it, the deprecated `hole` and `mechanical_*` constraint names are read as their current names, and a bound written with a decimal comma is evaluated.
- `analyze_pcb.py --schematic` given a JSON file that is not an object, or not UTF-8, now warns and continues without schematic cross-reference instead of stopping with a traceback.
- DFM no longer carries net-class track-width and via-diameter checks: KiCad treats those class values as routing defaults, not minima, and the checks never ran.
- The connector ESD-gap check no longer reports a VPP or VM net that a power symbol marks as a rail.
- A footprint pad with several fabrication-property tokens, or a footprint that declares its own newer file version, is read as KiCad reads it.
- RS-001 on a rail whose only power_in pins are bootstrap pins is reported as name-based (heuristic).
- An ADC's resolution is read from its own part family, the value before the library name, and an LTC23xx-NN part number gives NN bits (MCP3301-04 are 13-bit, MCP3425-28 16-bit, MCP355x 22-bit; LTC2323 and LTC2486 without a suffix get none).
- An `ipc_class` of `true` passed straight to the PCB analyzer no longer reads as IPC Class 1.
- A design variant overrides a symbol field only when it names the field with the same case, as KiCad does.
- A corrupt or unreadable datasheet extraction file now leaves one `diagnostics` record per part in the schematic output; the IC absolute-maximum voltage check still skips that part, but no longer silently.
- With a datasheet extraction in hand, EX-001 counts only a capacitor to ground as a regulator's input or output capacitor, so a regulator whose only output-side capacitor is a feedforward cap (rail to FB) is now reported as missing its output capacitor.
- The schematic PDN leaves out DNP and off-board capacitors, and a low-frequency anti-resonance points at bulk capacitance or the regulator, not at a cap's SRF.
- Net ties and jumpers count as simulatable in the simulation-readiness summary.
- ESD audits leave out connector pins typed no-connect.
- A UC3845-class COMP pin behind a bridged solder jumper finds its network.
- Part families match the symbol name, not the library nickname.
- The FCC Part 15 suggestion for a wireless module names the part whose value names the radio, else the module the wireless-module check (WL-001) found, never a power symbol, connector or passive; a sheet whose only radio match was a library name no longer gets it.
- An SPI MISO net or a lone `_B` rail no longer reports an isolation barrier.
- A dual load switch sources each output from its own channel.
- Opening a sub-sheet now finds the project root through intermediate sheets, and a sheet counts as another sheet's child only when that sheet names its file by whole path, so a name contained in another (`adc` in `my_adc`, `earth` in `largeregearth`) no longer makes it one.
- Bus labels with quoted member or prefix names (`{"A B" C}`), as KiCad 10 allows, now expand to their members, and a group member containing a space is named with the space escaped (`A\ B`), as KiCad names it.
- Each sheet file is now read once, however many times the design uses it; designs that repeat a large sheet many times analyze several times faster.
- A schematic or board file that is cut short, nests lists more than 200 deep, or is not a KiCad file at all (a Git LFS pointer, a copied `(lib_symbols …)` fragment, a file that starts with a merge-conflict marker) now gets one `diagnostics` record, as does a merge conflict that leaves the file's parentheses unbalanced; whatever parses is still analyzed, and no exit code changes except that very deep nesting no longer crashes the analyzer.
- A sub-sheet whose file does not exist now leaves one `diagnostics` record (missing sheet skipped) instead of disappearing silently. Sheet file names written with backslashes (`COMPONENT_SHEETS\MCU.kicad_sch`) are now found, as KiCad finds them; those sheets were left out.
- A port pin used through a placed alternate (I2C3_SCL on PA8) keeps the single-pin-net exemption.
- A hierarchical label on the top sheet no longer joins a global label or power net of the same name on another sheet.
- Legacy `.sch` results no longer list a feedback-divider finding twice.
- A `.kicad-happy.json` or `.kicad_pro` saved with a UTF-8 byte-order mark (common Windows editors) is now read instead of skipped.
- `"analysis": null` or a non-string entry in `power_rails.ignore` / `flag` is now warned and ignored instead of dropping every power-rail setting.
- A `voltage_overrides` entry now also sets the output voltage used for a regulator's dropout and dissipation, and counts when deciding whether two ICs' I/O rails need a level shifter.
- An LVDS serializer or deserializer identified only by its MPN field is now detected.
- VM-001 no longer reports a regulator's input or output rail as a logic crossing, and an open-drain output (open-collector pin, charger status, regulator power-good) is judged at its pull-up rail. VM-001 and the cross-domain signal list accept a load switch's enable as they accept a regulator's: the TPS2297x ON pin, the enable of a SiP32, TPS205x, AP2280x, AP2261x, AP2265x, AP255x, MIC20xx or FPF part, and the enable of a part whose description says load, power or power-distribution switch.
- With `--spice-enhanced`, the switching-harmonic estimate in EE-002 resamples the simulated waveform evenly before the harmonic analysis, so the amplitudes no longer drift with the simulator's time steps.
- SW-003 no longer appends a radiated-field estimate under `--spice-enhanced`; it could only appear for a switching frequency above 30 MHz.
- A cached project SPICE model is pasted into a testbench only when it holds model-library cards alone (`.subckt`, `.ends`, `.model`, `.param`, `.func`, `.global`, and a final `.end`, which is dropped); output, analysis and option cards, and XSPICE models that read files, make it fall back to the next model source with a diagnostic (`spice.trust_project_models` still overrides).
- A SPICE run with neither `--workdir` nor `--analysis-dir` no longer leaves its temporary `spice_sim_*` folder behind, and no run leaves its per-process model-cache folder behind; pass `--workdir` to keep the testbenches (an `--analysis-dir` run keeps them in `<run>/spice_work/`).
- A SPICE run whose analysis names its schematic by a relative path that does not exist from the current directory caches part models in the run's own folder instead of a `spice/models/` folder in the current directory.
- An unreadable SPICE model manifest (`spice/models/manifest.json`) is left as it is, with a "model not cached" diagnostic, instead of being replaced by a manifest holding only the newest model.
- `analyze_emc.py --severity` accepts `error`, `warning` and `info`, the names its output uses, as well as the older five-level names.
- Cross-analysis no longer reports the return-path check (RP-002) as run when the PCB analysis carries no return-path coverage, or the connector current check (CC-001) as run when the PCB has no track segments.
- The decoupling-adequacy check (DA-001) no longer counts ICs marked DNP or excluded from the board.
- The connector current check (CC-001) measures the routed track between the connector and the regulators it feeds, or, when that path was not measured, the track leaving the connector, not the narrowest track anywhere on the net. The trace-width checks (CC-001, TW-001) load a regulator's input rail with its estimated input current, and both summaries mark the current as an estimate.
- The connector ESD-gap check (EG-001) now checks enable, sense and detect lines named after a rail (VBUS_DET, +5V_EN) instead of skipping them as power.
- The connector ESD-gap check (EG-001) credits a TVS or ESD array reached through one series resistor or ferrite bead, as in the usual USB data-line layout.
- The MPN parity check (XV-004) reports on stderr how many paired parts it skipped because one side has no MPN.
- LTspice and Xyce measurement output with a signed exponent (`1.58e+04`) is read as a number instead of crashing the simulation; ngspice parsing is unchanged.
- The SPICE model resolver now reads `spice_specs` from extractions the `datasheets` skill caches (`datasheets/extracted/`), when the analysis names its project and the run is not `--offline`.
- The SPICE LCSC spec lookup matches parts by the top-level `mfr` field jlcsearch now returns.
- `fab_release_gate.py` leaves board-only graphics (logos) out of the component count and reports DNP footprints separately. When nets are unrouted but the PCB analysis lists no RT-001 finding for them (as when the board's DRC ignores unconnected items), the routing check warns instead of failing, so on its own it no longer makes the gate exit 1 (with `--strict` it still does). It says what a routing pass without `--full` proves. It no longer prints `None` for an unknown drill size.
- `--analysis-dir` no longer fails on a symlinked or malformed run entry, a manifest that is a link, a FIFO or a deeply nested file, and no longer hangs on a FIFO named `manifest.json`.
- A JSON input nested deeper than Python can parse is read as malformed JSON: the analyzers and tools that report a malformed file give it the same error and exit code instead of a traceback. `edit_properties.py` reports malformed `--updates` JSON with a one-line error (exit 1) instead of a traceback, and `validate_sanity_vector.py` does the same for its extraction file.
- Every CLI's `--output` replaces a symlink at the path instead of writing through it, including a symlink under `/dev` (for example in `/dev/shm`). The file is written to a temporary name beside it and renamed, so the folder must be writable. `/dev/stdout`, `/dev/null` and other stream names are still written in place, except by `analyze_harmonic_limits.py` and `run_external_deck.py`, which cannot write to them.
- On Windows, an `--output` file that another program holds open, or that is read-only, gives a one-line error (exit 1).
- Given both `--output` and `--analysis-dir`, the schematic, PCB, EMC and SPICE CLIs write only `--output`, like the other analyzers.
- Analyzers run in parallel into one `--analysis-dir` no longer lose each other's manifest entries; they share the current run folder.
- After a schematic change, `--analysis-dir` drops the previous run's `lifecycle.json` instead of carrying the old parts' lifecycle forward.
- BOM tools read and edit KiCad 9 private fields and escaped text: an existing private field is updated instead of duplicated, an update to the value a field already holds is reported unchanged, and a sub-sheet file name with an escaped quote is followed.
- `edit_properties.py` and `sync_datasheet_urls.py` find a part by the reference KiCad shows on each sheet. An edit through one instance of a repeated sheet writes that sheet once and warns that every instance changes, two instances given different values for one field are refused, and two parts sharing a stale reference no longer receive each other's datasheet URL. A sub-sheet's project is found from the `.kicad_pro` files above it; when the sheet's instances name several projects and none is found, the edit is refused instead of guessing.
- A `Supplier N Part Number` on a symbol without its own `Supplier N` name is filed under the distributor the rest of the project names for that slot.
- BOM tools and the pick-and-place translator read a part as DNP when its Value is `DNF`, `NoPop`, `nostuff` or `Do Not Place`, or when a DNP field holds `Y`, `x` or `*`; both share one marker list.
- Schematic text (component values, net and rail names, finding summaries) in the Action's PR comment and step summary, and in issue bodies from `export_issues.py`, is escaped so it can no longer form Markdown links, raw HTML or @mentions, or open a heading or table cell on a line of its own. GitHub still links a bare URL or `www.` address, and an issue reference such as `#12`, in that text.
- With `severity: critical`, the Action's Top Risks lists only error findings. A thermal run that could not be scored reads "not scored" in the Findings table, not "None/100". Suppressed EMC findings are left out of the EMC score line and the full-report EMC table, and the EMC and thermal suppressed counts come from their findings.
- The Action no longer reports plain-mode PCB routing as "100% complete": without `--full` the report says every multi-pad net has copper.
- The GitHub Action passes the schematic analysis to the PCB analysis, and does the same for the base-branch re-run, so power nets come from the schematic and switching-regulator loops are measured from pads. SW-003 in the Action's EMC section grades them. When the base schematic cannot be analyzed, the PCB diff is skipped with a notice instead of comparing runs that resolved power nets differently.
- With `diff-base: true`, sub-sheets stored outside the root schematic's folder (for example `../shared/…`) are taken from the base branch too, so the diff no longer reports them as removed.
- The fork-safe comment example posts only to the pull request whose head is the analysed commit, and refuses a PR number that is not a plain integer, so a fork can no longer choose which PR or issue the write-token job comments on.
- The Action's `derating-profile` input is deprecated: it never changed the analysis (the commercial profile is always used), and GitHub now warns when it is set.
- Deep Review quotes against a datasheet saved by the datasheet sync (`<MPN>_<description>.pdf`, or listed in `datasheets/manifest.json`) are now checked; they were graded partial because the gate looked only for `<MPN>.pdf`.
- DigiKey datasheet sync: a run longer than the API token's ten-minute life fetches a new token instead of failing every later part as an access error.
- `search_lcsc.py`: `--in-stock` no longer drops an exact LCSC-code hit whose stock only the LCSC lookup reports. An LCSC-code search that jlcsearch returns nothing for and whose LCSC lookup is unreachable now exits 2, the script's API-error code, instead of 1, and the error names both services when both fail.
- Mouser datasheet sync: the product page it reads for a datasheet link is fetched under the same address and redirect checks as datasheet downloads, and stops at 4 MB or 30 s.
- Datasheet downloads: a server that stalls while sending headers no longer keeps its connection and a thread open after the download gives up.
- `datasheet_verify.py` now exits 0 when an extraction has only warnings (exit 1 is kept for errors). It reports one warning per unresolved `power_domain` value instead of one per pin, and reports a null or malformed pin entry instead of crashing.
- Datasheet downloads refuse NAT64, 6to4 and IPv4-compatible IPv6 addresses that embed a private or loopback IPv4 address.
- The browser fallback for datasheet downloads blocks service workers and (with Playwright 1.48 or newer) WebSockets, checks the declared size before reading a response into memory, and stops at the download deadline.
- A project copied or moved to another folder keeps trusting its datasheet extractions: the PDF is found in `datasheets/` by name when the recorded path no longer exists, and new extractions record the path relative to `datasheets/`. An extraction that is still not trusted is named in the schematic analysis `diagnostics`.
- `plan_extraction.py --use-cached-scout` with no saved scout or an unreadable one, and `merge_results.py` with an unreadable plan, stop with a one-line message and exit 2 instead of a traceback; the extraction pipeline no longer follows a symlinked cache file or waits on a named pipe.
- Datasheet verification after a download no longer fails with an import error when the distributor scripts are used from another tool.
- `datasheet_verify`, the datasheet feature helpers and the lifecycle audit now find a part's extraction the same way (a v1.4 extraction named after the part first, then the extraction manifest, then the file named after the part), so they no longer read different extractions for the same part; in a cache that holds both a v1.4 and a v1.3 extraction of a part, all three read the v1.4 one (the feature helpers still read the v1.3 one for facts the v1.4 format does not carry, such as MCU USB features).
- `capability_mode.json` reports `datasheet_coverage_pct`: the share of the parts in `datasheets/manifest.json` that have an extraction (it was always 0).
- Deep Review: a pin cited by name on a part where some pins carry no name is graded partial instead of quarantined, and `RESET` matches a `~{RESET}` pin (not the other way round).
- Deep Review: a datasheet quote whose exponent the PDF text splits with a space or a line break (`1e- 3`) matches again, and a quote that drops such an exponent's sign, or reads its negative exponent as a negative value, no longer passes. A datasheet the sync marked as the wrong part is not used to check quotes.
- Deep Review: a datasheet whose text `pdftotext` cannot extract within 30 s leaves the quote graded partial instead of stalling the gate.
- Datasheet sync `--force-all`: a refreshed datasheet that looks like a different part, saved under another name, no longer replaces a datasheet already on file and deletes it.
- The lifecycle audit no longer tells you to replace a part that no distributor returned (LC-004); it says to check the part number and the distributor credentials (only the part number when a distributor returned the part without a lifecycle status).
- The lifecycle audit looks up each part of an MPN field that lists alternatives (`1012, 1012C`, `LM358 / LM2904`) instead of searching for the whole field; part numbers that contain a slash (`BAV99/215`) are unchanged.
- The lifecycle audit looks a part up by its DigiKey or Mouser part number from the schematic first, so a short MPN that the keyword search buries (BSS138) gets its real status instead of "unknown"; a part number that names a different part is ignored with a warning.
- Lifecycle and datasheet sync no longer read a dielectric (`X7R`, `C0G`) or a bare voltage (`50V`) as a part number, so a value field such as `X7R, 50V` is not split into two searches.
- On Windows, JSON and text that the analyzers and the other CLIs (including `export_issues`, `deep_review_gate`, `translate_bom_pnp`, `datasheet_verify` and `edit_properties`) print to stdout end their lines with LF, as their `--output` files already do.
- `translate_bom_pnp.py bom` carries the source BOM's LCSC part number into JLCPCB's `LCSC Part #` column instead of leaving it empty.
- `what_if --output` with a change that affects no subcircuit no longer also prints the result JSON to stdout, matching a change that does.
- `export_issues --create` works on a repository with 1,000 or more open kicad-happy issues; it lists them all instead of refusing.
- `simulate_subcircuits.py` given a JSON file whose top level is not an object (analysis or `--parasitics`) reports a named error or warning instead of a traceback.
- `check_report_sections.py --report` counts each report header toward one required section only, so a "Gerber Verification" header no longer also satisfies "Analyzer Verification".
- `diff_analysis` says when both sides were produced from byte-identical design files, so changes that come from a newer analyzer are not read as design changes.
- On regulators with several feedback pins the Vout estimate uses the pin whose divider feeds the reported output rail, independent of net order; when a feedback pin is tied straight to the output rail and no divider feeds that rail, another channel's divider no longer gives it an estimate.
- LM79xx fixed regulators read as negative (−5 V for an LM7905), and a boost whose feedback divider tops out on a `V-` or `VEE` rail is reported as inverting with a negative output; negative LDOs get a dissipation estimate, and negative regulators an inrush estimate.
- A regulator whose input and output rails have opposite signs no longer gets an LDO dissipation estimate.
- Fixed-output suffixes `-10/-12/-15/-05` read from the data sheet for LM2596, LM2576, LM2940, TL780, NCP1117 (`NCP1117-12`), XL1509 and AP7361C. TPS61030 uses its 0.5 V feedback reference and LTC3558 its 0.8 V reference; a part with any other such two-digit suffix (`LM1117-12`, `LM2596-15`) no longer gets an adjustable regulator's reference.
- Power sequencing links a regulator's power-good output to the enable it drives whichever regulator the schematic lists first.
- LC-filter capacitors from a regulator output to ground now carry DC-bias derating, and a capacitor between two rails of known voltage is judged at their difference (a cap between +12V and +5V sees 7 V), with the finding naming both nets.
- Crystal values with a decimal comma (`9,84375 MHz`) read their frequency; a ferrite written `600 Ohm @ 100MHz` has no resistance value; `0R/2A` reads 0 Ω.
- A low-value shunt between two named rails (`VBAT` to `VBAT_LOAD`) is now found as a current sense when a current-sense amplifier such as an INA219 reads across it; an op-amp across such a shunt still is not.
- On an N-channel MOSFET, a zener or TVS clamp from drain to a supply rail, or a diode whose pins put its anode on the supply, no longer counts as the flyback diode.
- Single-row connectors (`Conn_01xNN`) report `connector_layout: single`.
- An inductor whose footprint, value or MPN says non-shielded or semi-shielded no longer reads as shielded.
- A part on a stock Device R, C or L symbol whose unknown reference prefix starts with R or L is typed by the symbol (RF-C10 on Device:C is a capacitor).
- FS-001 no longer calls the LM2596/LM2576 datasheet divider too low and no longer prescribes a 10 nF compensation cap.
- The Ethernet check no longer warns about missing magnetics when the jack has them built in (Amphenol RJMG, Würth 7499010/7499111, Abracon ARJC, Link-PP LPJG, Bel SI-46 and similar), and such a jack is listed as the interface's connector.
- PU-001 no longer asks for a pull-up on SPI MISO pins.
- `cross_domain_signals` no longer asks for a level shifter on a regulator enable or power-good pin that VM-001 accepts.
- The connector ground check (CG-AUD) counts a connector's ground-named pins when an unlabelled wire joins them to another part, so such a connector is no longer reported as having no ground pins.
- A V-prefixed jumper or connector (a `Jumper_2_Bridged`, a `Header_1x2`, a VGA socket) is typed jumper or connector, not varistor; a V-prefixed potentiometer stays a resistor.
- ES-002 no longer asks for ground vias at a varistor that clamps to a supply rail or another line rather than to ground.
- Net classification reads the net's own name, not its sheet path.
- When `datasheets.allow_private_hosts` lets the headless-browser fallback run, it now saves a datasheet whose URL is served as a PDF download; before, the browser's aborted navigation hid the download and the fallback always failed.
- A datasheet extraction file named after a different MPN (`BAV99_215.json` recorded for `BAV99/215`) is no longer used for `BAV99-215` or `BAV99.215`.
- A datasheet extraction whose quality score is NaN, infinite or a boolean is reported as untrusted by the datasheet feature helpers, which report its score as none, and its regulator reference voltage is not used.
- SPICE spec lookup reads the datasheet extraction cache through the same reader as the other datasheet consumers and skips a non-finite quality score.
- Deep Review's datasheet quote check no longer takes another listed part's PDF (`LM317_NOPB_….pdf`) as the datasheet for `LM317`.
- AM-001 checks a pin's own absolute maximum even when the datasheet gives no limit for its power domain.
- The Action's PR comment and step summary escape analyzer text that starts with a number and `.` or `)` (`1.`, `2)`), so it no longer renders as a numbered list.
- The DigiKey sync's closing hint names the extraction cache file `<sanitized_mpn>.json`.
- A buck whose description mentions light-load switching (MIC2305x) is detected as a regulator again; a description marks a part as a load switch only when it says load switch, power switch or power distribution switch as whole words.
- VM-001 no longer reports a domain crossing on a net that only one part's pins share (an MC34063's switch collectors tied to its own current-sense input).
- A board file that mixes KiCad 5 `module` and newer `footprint` entries (ergogen output) reads all of its parts.
- A stackup that lists the board's layers twice is read as KiCad reads it, up to the first repeated layer, so stackup and reference-plane checks no longer judge the copy.
- A board with no stackup and copper on B.Cu only gets an inferred dielectric above that copper, as an F.Cu-only board gets one below it.
- A thermal pad whose vias meet the count only before drill weighting is graded adequate, not good.
- Thermal-pad via counts include only vias that reach the pad's copper layer, directly or through a stacked via chain.
- A via inside both a pin pad and an exposed-pad aperture is attributed to the pad on its own net.
- The silkscreen revision check reads marks such as `rev2`, `Rev1.0` and `board_v1.1`, so boards that carry them no longer report a missing revision.
- The fiducial check no longer counts capacitive touch electrodes as SMD parts to place.
- With `--full`, an unrouted-net finding on a net whose zones are not filled in the saved file says to refill zones before trusting it.
- On a KiCad 5 board the project file's net classes and design rules are no longer reported as the rules in use.
- A custom rule naming a layer by its other KiCad name (`F.Silkscreen` / `F.SilkS`) applies.
- Gerber folders no longer list gerbv projects, CAM logs or G-code as unreadable layers.
- KiCad 5 job files (`-job.gbj`, the Gerber-attribute form, and JSON with a trailing comma) are read.
- Nightly KiCad 8.99/9.99 job files with the 9.0.0-9.0.4 inner-layer numbering are corrected.
- DC-002 no longer asks for decoupling on connectors, test points, crystals or motors with a U/IC reference.
- On a power or mixed inner layer that carries ground or power fill, pours on other named nets (such as a split-plane island KiCad named after a pad, `Net-(3V3_2-Pad1)`) count toward its plane fill, so SU-001, SU-002, CK-001 and DP-004 see the plane.
- BE-001 (`--full`) measures a trace's distance to a polygon or curve board outline from the outline itself; it measured from the drawing origin.
- A ground-plane split crossing (GP-001) counts a bridging capacitor near the crossing itself, not only near the two samples around it, and a J or P part on a capacitor footprint no longer counts as a bridging capacitor.
- SPICE `--parasitics` trace resistance and the EMC power-tree trace resistance take each segment's own layer copper thickness from the stackup, not the first copper layer's (35 µm outer / 70 µm inner: 24 mΩ, not 48 mΩ, on an inner trace).
- Thermal reads SOT-23 and SOT-223 footprint names written without a hyphen (`SOT23-5`, `SOT223`, `SOT23_Transistor_RevA_03Aug2010`) by their package, not as an unknown package or a 2010 resistor; the IPC name `SOT230P696X180-4N` is not taken for a SOT-23.
- Thermal finds a datasheet extraction the way the other datasheet readers do (the extraction manifest, then the files named after the part), so a junction or operating temperature limit saved by the extraction cache is used; an extraction below the trust gate (v1.4 quality score 60, else v1.3 score 6) or with no score is ignored.
- SPICE op-amp benches measure the gain below a feedback capacitor's pole, read `(-)5V` and `_P`/`_N` split rails, report a bench whose output never moved as not measured, and use TL072/TL074's 4.5 V minimum supply.
- A rail named with its sign in parentheses (`(-)5V`) reads as negative in `rail_voltages`.
- SPICE transistor benches: PNP parts are swept in their own polarity and report VBE(on), P-channel thresholds report VGS (negative), and diode-connected transistors, and PNP or P-channel parts whose collector or drain is on ground, are skipped.
- A failed SPICE simulation leaves a diagnostics record with the simulator's error.
- With `spice.trust_project_models` set, a cached project model's trailing `.end` is dropped like an untrusted one's, so it no longer ends the SPICE bench early.
- A regulator Value written as a label (`LDO1`, `BUCK5V`, `DCDC24V/5V NUM`) no longer stops the SPICE regulator bench from judging the divider against the symbol's reference voltage.
- Net names such as `V24.RX`, `V1_CLK1` or `V2OUT`, labels joined with an escaped slash such as `SDIO_CMD{slash}3V3`, and enable lines such as `EN_VCC` are no longer read as power rails by their name: a `V<number>` name with more after the number counts as a rail only when that is a voltage or a rail word (`V12` and `V33` alone still count), a slash inside a label is part of the label, and an enable or sense prefix keeps a `_VCC` / `_VDD` name a signal. Rail-source, decoupling and trace-width checks stop firing on these signals, and EMC return-path checks now cover them.
- A net KiCad names after a pin with an escaped slash, such as `Net-(VR1-ADJ{slash}GND)`, is not read as ground or VSS.
- A net named `COM` is ground only when a power symbol names it; analog-switch, relay, optocoupler and transformer commons are signals.
- `AVSS`, `DVSS`, `GROUND` and names that carry a ground word as one part (`AGND_CODEC`, `PGND_3V3`, `HEATER_GND_1`, `ESP_GND2`) read as ground; a 0-10 V interface net such as `0V_10V` does not.
- Every ground-named net now gets 0 V in `rail_voltages`, not only `GND`, `VSS`, `AGND` and `DGND`. A VSS-family name other than `VSS` itself (`AVSS`, `VSSA`, `VSS_IO`), which can be a negative supply, gets none from its name, and neither does a `COM` or `0` net that only its power symbol makes ground.
- A VSS-named net that a regulator output drives (a negative LDO, an isolated converter's -Vout) keeps the regulator's output rail and gets no 0 V in `rail_voltages`.
- KO-001 tests a via against the rule area's outline, cut-outs left out, and reports one whose copper crosses the edge, as KiCad does; vias in the corners or cut-outs of a round, ring or L-shaped area are no longer reported. (#70)
- KO-001 judges a footprint by its courtyard on the side the rule area covers, as KiCad does, so a part whose courtyard reaches into the area is reported and one whose centre only lies in the area's bounding box is not; an `F&B.Cu` area covers parts on both sides, an inner-layer-only area judges none, and a footprint with no readable courtyard on a covered side is not judged. (#70)
- Cross-analysis reads ground names with the schematic's rule plus EARTH and CHASSIS, so GNDPWR, GND1, VSSA and a sheet-pathed /Power/GND count as ground.
- The plane-split check (PS-002) skips a ground or power net that has no copper zone on the board, so an unrouted or track-only net is no longer reported as a split plane with signals crossing it.
- A voltage divider continues through a node named like a rail (12V_FBM) when only local labels name it and two resistors are its only parts, so a regulator's feedback divider reads its full top resistance.
- A voltage divider names the two resistors on its own nets: a pair checked after one whose ends were swapped to put ground at the bottom no longer takes that pair's resistor as an arm, which gave the divider a resistor off its bottom net, a wrong ratio, and could hide a regulator's real feedback divider.
- A divider resistor whose other end holds only capacitors and IC inputs, at a node where another resistor shares its resistor to ground (a DAC output's series resistor after its attenuator, into an op-amp input), forms an RC filter with a capacitor on that end; feedback dividers, an end with another resistor on it, and a capacitor on the shared node stay excluded.
- RC filters add capacitors together only when they sit on the same node of the resistor; a capacitor on the resistor's other end, such as a differential capacitor across two inputs, is reported as a filter of its own instead of lowering the cutoff.
- `rail_voltages` carries the voltage in the name of a regulator output that the name rules do not call a rail (`3V3_OFF`), unless its sign disagrees with the regulator.
- A rail named `<n>V<n>_N` beside its `_P` twin (4V5_N / 4V5_P) reads as negative in rail_voltages, statistics.power_rails and its regulator's estimated output.

### Documentation

- SECURITY.md lists, for each kind of input (your files, a downloaded repository, project config, datasheets, SPICE models, local programs, distributor responses), what the tools do and do not trust.
- The datasheets skill names PyYAML as the sanity-vector helper's dependency and says that extraction files carry no capability mode.
- The kicad skill no longer tells the agent that SPICE and EMC runs are mandatory proof. It reports a SPICE pass as a check, an `info` or generic-model bench as a measurement, and heuristic EMC findings as screening. A board with no datasheet evidence may still state KiCad-file facts (nets, pads, tracks, DRC/ERC) as verified.
- Review reports no longer list "lifecycle audit not run" next to a lifecycle section produced by a standalone `lifecycle_audit.py` run.
- The Gerber guides no longer call `_SilkS` names and region-drawn mask openings KiCad 5 markers; both appear in either version, and the software string identifies the version. `analyze_gerbers` documents that its component analysis needs X2 object attributes from KiCad 5.1 on, not 6+.
- The file-format guide says why kicad-cli DRC/ERC on a copied project reports library warnings, and where the 2.x script modules (`sexp_parser`, `kicad_utils`) went.
- The EMC docs no longer say the EMI-filter checks (EF-001/EF-002) run a SPICE sweep with `--spice-enhanced`; they are analytical, and only the PDN and switching-harmonic checks use the simulator.

### Removed

- Removed `skills/kicad/review/scripts/run_phase4_exercise.py`, a development exercise that needed a fixture outside the product and called no review consumer.

## v3.0.1 — 2026-11-06

### Security

- Datasheet syncs write their temporary files under random names and ignore manifest `file` entries that point outside `datasheets/`, so a planted symlink or a crafted manifest can no longer redirect writes or moves. A `datasheets/` folder that is itself a symlink is refused unless named with `--output`. A worker error in `--parallel` mode is no longer swallowed. (KH-497)
- The datasheet syncs read `manifest.json` without following a link or reading past 10 MB, stop with an error on a manifest they cannot read instead of replacing it, and read null fields in a precomputed BOM as empty.
- Datasheet downloads accept only `http`/`https` URLs on public addresses, checked on every redirect, and stop at 50 MB or 120 s (`--max-download-mb`, `--download-timeout`). Private hosts need `datasheets.allow_private_hosts: true` in `~/.kicad-happy.json`. Spaces after the host are sent as `%20`; URLs with credentials, a backslash, a blank or `%` in the host or a control character are refused, since parsers disagree on their host. The browser fallback runs only for URLs that pass the same check. (KH-498)
- The 120 s datasheet download limit also holds while a server is still sending the status line and headers through `requests`: the download stops at the limit instead of waiting for the headers to finish.
- SPICE netlists strip line breaks and other control characters from component references, values and net names, so schematic text can no longer add simulator commands. A reference that contains a comma, such as `C8,9`, now simulates instead of failing. (KH-499)
- ngspice runs without reading `.spiceinit` init files (a project's or the user's), and each SPICE run writes its testbenches into a new `spice_sim_*` folder inside the workdir; a `--workdir` that is a symlink is refused.
- SPICE no longer pastes a project's cached model (`spice/models/*.sub`) into the netlist when it contains simulator control commands or includes any file; the part falls back to the next model source with one `diagnostics` record. `spice.trust_project_models: true` in `~/.kicad-happy.json` restores verbatim use. Model files are written without following symlinks and with the usual umask-based mode. A project whose `spice/` or `spice/models/` folder is a symlink caches its models in the run's workdir instead, with one `diagnostics` record; an explicit `--model-cache-dir` is used as given. (KH-500)
- The DigiKey access token is cached in a private per-user folder (`~/.cache/kicad-happy` (or `$XDG_CACHE_HOME/kicad-happy`), or `%LOCALAPPDATA%\kicad-happy`) with mode 0600 from creation, bound to the client ID, shared by the three DigiKey callers. The old `/tmp/digikey_token_cache.json` is no longer read. (KH-501)
- `analysis/` runs never copy from or write through a symlinked file; such a file is skipped with a warning, and no run reports it as written or updated. (KH-502)
- `sync_datasheet_urls.py --recursive` writes only schematics inside the root sheet's folder; sheets outside it are reported and left alone. Schematic writes from `sync_datasheet_urls.py` and `edit_properties.py` are atomic, line breaks in property values and new property names are escaped. (KH-503)
- `plan_extraction.py` and `merge_results.py` name their files with the same MPN-to-filename mapping as the extraction readers, so MPNs with `/` (such as `LM317/NOPB`) work and no MPN can write outside the cache. (KH-505)
- The Action report reads and writes UTF-8 whatever the host locale. (KH-504)
- Analyzers no longer read datasheet extractions from a shared temporary directory (`$TMPDIR/kicad-happy/datasheets/extracted`) when the analysis names no project; the project is found from the analysis `inputs.source_files` (a relative path, as `analyze_schematic.py board.kicad_sch` records it, only when that schematic exists from the working directory), and with none there is no extraction cache. Thermal and the lifecycle audit no longer read `datasheets/extracted` beside the input JSON either (a JSON written to `/tmp` read `/tmp/datasheets/extracted`); thermal now finds the project's cache from an `analysis/<run>/schematic.json`. The schematic analyzer's datasheet verification reads only the project's own `datasheets/extracted` (it also tried the parent folder, so a schematic in `/tmp/<project>/` read `/tmp/datasheets/extracted`), and reads an extraction `manifest.json` with the same symlink refusal and size cap as the extraction files. (KH-782)
- Typed datasheet lookups no longer fall back to the parent folder's `datasheets/extracted`. (KH-819)
- `analyze_pcb.py --output` and `diff_analysis.py --output` write atomically and replace a symlink at that path instead of writing through it. (KH-806)
- Datasheet extraction files are opened without following links and checked as opened, so a link swapped in after the check is no longer read, and a named pipe in the cache no longer hangs the analyzers. The extraction cache (`datasheets/extracted/`) is not read when the project's `datasheets/` or `extracted/` folder is a symlink (one warning on stderr); replace the link with a real folder, or for `analyze_thermal.py` name it with `--datasheets`. The SPICE spec fetcher and the voltage-derating abs-max check now read extractions with the same checks, the size cap, and the same refusal of manifest `file` values that leave the cache. (KH-811)
- SPICE model and datasheet manifests are read bounded and as regular files, project `.sub` models are size-capped, and the PDF spec fallback reads only a plain file inside `datasheets/`.
- A cached datasheet PDF path (`source.local_path`) is read only inside the project's `datasheets/` folder and only as a regular file, so an absolute or `..` path that leaves `datasheets/`, a device or a pipe is treated as a missing PDF; `datasheet_features` maps an MPN to its cache file the same way the typed lookup does and no longer reads outside `extracted/`. (KH-870, KH-782)
- The GitHub Action's inline JSON readers run Python in isolated mode, so a `json.py` (or any module) in the checked-out workspace is never imported by an Action step.

### Changed

- DP-003 (a differential pair changing layers) is a warning when a transition has no ground via within RP-001's stitching radius, or when the PCB analysis has no via list (run with `--full`), and info when every transition has one; it was always an error.
- SU-001, CK-001 and DP-004 judge a copper layer a reference plane by its zone fill: an inner layer whose ground and power zone fill covers at least a quarter of the board's bounding box (of the boards' outline area when the file holds several boards) is a plane whatever KiCad's layer type says, so 4-layer boards with GND/power planes on inner layers left at the default `signal` type no longer report adjacent signal layers, and CK-001/DP-004 no longer ask for stripline routing on a board whose inner layers are all planes. A pour on a signal net is not a plane. Outer layers, and inner layers without ground or power fill, go by the KiCad layer type (`power` or `mixed`); a `jumper` layer no longer counts as a plane. SU-002 uses the same planes.
- With `--full`, trace impedance on top and bottom layers uses the effective permittivity of a microstrip (Hammerstad), so `impedance_ohm` rises by about 7–23 % (typically 22 %); inner-layer values are unchanged. (KH-820)
- On hierarchical schematics, a net named by labels on several sheets takes the name KiCad gives it: the label on the shallower sheet, then the lower full name (`/Amplifier/EN` before `/Video/AMP_STB`). The analysis no longer depends on the order the sheets are stored in the file. KiCad 5 `.sch` files are unchanged: there, sibling sheets still resolve by sheet order. (KH-800)
- Lifecycle audit uses a distributor result only when it is the requested part number (case, spacing, dashes, slashes, commas and parentheses aside; an ordering variant such as `LM358DRG4`, `/NOPB`, `MAX3232ECUE+` or `#PBF` is another part number, and `.` counts, so `AP2112K-3.3` is not `AP2112K-33`; Mouser is searched with its exact option), so a sibling such as `TPS54332DR` for `TPS54331DR` no longer supplies the status, and a part no distributor lists reads unknown (LC-004). LCSC lookups read the current jlcsearch row shape (top-level `mfr`, no `extra` block), so LCSC answers again (KH-600).
- LC-005 (single source) counts only distributors that state a lifecycle status; a distributor that returns no status no longer makes a DigiKey-active part look single-sourced, and an outage still never counts (KH-601).
- Lifecycle status takes the worst status any distributor reports, whatever the query order, reads discontinuation flags, and maps "Discontinued at DigiKey" to discontinued and "Not Recommended for New Designs" to NRND (KH-577).
- Datasheet sync no longer searches a distributor with an empty query for parts known only by another distributor's part number: such parts count as skipped, and Mouser no longer files them under one empty key. Such a part is also no longer fetched from its schematic Datasheet URL by the other providers; the provider that owns the number still fetches it. The skip counts and their labels name the rule (`skipped without an MPN or <distributor> part number`). (KH-488)
- Re-exporting the BOM tracking CSV keeps manual `Reference` = `--` rows (after the schematic rows) and matches each line to its old row by part (MPN, or value and footprint without one) instead of by MPN alone, so two lines sharing an MPN (a fitted part and its DNP twin) keep their own notes and `Validated`. `Validated`, stock and CSV-only distributor numbers carry over only when the part is the same; a reference that now holds a different part keeps its notes and distributor choice only. Distributor columns filled on any row are kept, and the CSV is written atomically (KH-617).
- A board reads only the `.kicad_pro` / `.kicad_dru` with its own file name, as KiCad does; a sibling project's settings and rules are no longer borrowed. Schematic analysis keeps finding a KiCad 10 multi-root project by its sibling.
- The pick-and-place translator (`translate_bom_pnp.py pnp`) needs `--units mm|in|mil` when a position file does not state its unit (without it the run stops with a usage error, exit 2, and writes no output); it used to read a KiCad position CSV (which has no unit marker, and which `kicad-cli pcb export pos` writes in inches by default) as millimetres. A unit in the Mid X / Mid Y header or in the cell still wins.
- `fab_release_gate.py` exits 1 when the verdict is FAIL (most real projects today: 289 of 300 sampled full-chain projects end in FAIL) and 2 when a path given on the command line does not exist, holds an empty JSON object or is the wrong analyzer's output; it was 0 in both cases. Scripts that run it under `set -e` must handle exit 1. (KH-563)
- Legacy (KiCad 5 `.sch`) pins now sit where KiCad connects them. Every legacy pin was flipped top-to-bottom and components whose orientation matrix starts with `-` (about one in eight) ignored their rotation, so asymmetric parts, diode/LED/electrolytic polarity and IC pins were mis-mapped; only symbols from the built-in fallback table are still snapped to a nearby wire end, and only to one no other pin, power symbol or label holds. Legacy `angle`/`mirror_x`/`mirror_y` now describe the placement (an unmirrored part read `mirror_x: true`), and `legacy_analysis_quality.pin_source_coverage` counts built-in symbols under `builtin_fallback` (they were counted as `parsed_lib`). Expect different nets and findings on most KiCad 5 projects. (KH-511)
- KiCad 5 hierarchical sheets now connect through their sheet pins (the parent wire and the child's hierarchical label were never joined, and same-name labels in different sheets were merged), and a sheet used more than once contributes each instance's components with its own reference from the symbol's `AR` record (the `L` reference when there is none). Hierarchical net names become `/<sheet timestamp>/NAME`, `sheets_parsed`/`sheet_files` list every instance, and BOM counts grow on projects that repeat a sheet. A sheet that includes itself or one of its ancestors is skipped with one `diagnostics` record (`sheet file X includes its own ancestor Y`). (KH-513)
- Nets named like a rail plus a control suffix (`VCC_EN`, `3V3_PG`, `VBUS_SENSE`, `PWR_ON`) are signals by name, not power rails (one whose pins make it a supply is still a rail, below); power-rail lists and rail-source findings shrink accordingly, and pull-up, label and LED-resistor checks now see these nets. A rail listed in the project's power rails keeps its classification. (KH-518)
- Negative rails keep their sign: net names such as `-5V`, `NEG12V` and `-3V3`, also under a sheet path (`/Analog/-5V`), read as -5, -12 and -3.3 V in `power_rails`, `rail_voltages` and the rail-compatibility checks. Checks that scale with magnitude (sleep current, voltage derating, level shifters, IC supply domains, supervisor thresholds) use the absolute value. Abs-max and recommended-range lookups and the LED rail-floor check skip negative rails. An I2C device's negative supply is no longer taken as its logic level. (KH-519)
- A local label joins the global label or power symbol of the same name on its own sheet, as KiCad does (rails such as `GND` and `+3V3` and signals such as `nRST` were split in two); a local label on another sheet stays apart. Power symbols in files older than KiCad 8 (version before 20230221) and in KiCad 5 schematics are named from their hidden power pin, as KiCad 10 does on load: a `power:+3.3V` symbol whose pin is `+3V3` is the `+3V3` net, and a `power:VCC` symbol relabelled `+1V8` is `VCC`; `power_symbols`, `power_rails` and `rail_voltages` follow. A power symbol whose pin is visible keeps its Value.
- Net names follow KiCad's driver priority and tie-break: a net carrying a local label and a hierarchical label or sheet pin is named after the local label, and equal-rank names resolve to the shallower sheet, then the lower full net name, sheet path included (sheet names escaped as KiCad escapes them; in KiCad 5 `.sch` files, sibling sheets of equal depth still resolve by sheet order); finding ids that embed a net name change with it. The hierarchical-label `unconnected_hierarchical` list no longer reports labels that a net carries.
- Root-sheet references and KiCad 6 per-instance values and footprints are read as KiCad reads them: every symbol takes the instance whose path is its sheet's full path (root-sheet symbols kept a stale `Reference` field, often `R?` or a copied project's number), a KiCad 6 root's `symbol_instances` value and footprint replace the placed fields (whole KiCad 6 projects showed empty values or footprints, and empty-Value `PWR_FLAG`s joined unrelated rails into one net), a newer file's leftover `symbol_instances` is ignored, and a symbol with no instance for its path takes its project's first instance. A field whose text is `~` in a file older than format 20250318 is empty, so most parts in such files no longer report the datasheet `~` (the instance-value half of KH-403/404).
- Net names keep KiCad's escaped form (`{slash}`) as their identity, in the schematic and on the board, as KiCad does: a label shown as `A/B`, whether written `A{slash}B` or (KiCad 6) with a plain `/`, is the net `A{slash}B`, other escapes are decoded as KiCad shows them (`A{comma}B` is `A,B`), and a power symbol's Value, a bus alias member and a bus group member are escaped the same way. A schematic net whose name carries an escape gains a decoded `display_name`; finding summaries, descriptions and recommendations, and the rail, ground and signal-name heuristics, still use the decoded name, and suppression patterns match either form. Two board nets whose names differ only by an escape (`{slash}RAS` and `/RAS`) are no longer merged into one. Legacy `.sch` labels are unchanged.
- Pins carry the alternate function KiCad assigns: a placed pin whose alternate (e.g. `USBDM` on an MCU pin `PA11`) is set in the schematic takes that name and electrical type in `nets`, `ic_pin_analysis` and the pin-name checks, as in KiCad's netlist; an alternate the library pin does not define is ignored. Pull-up checks can now see function names such as `I2C1_SCL` and `SPI1_MISO`, and MCU pins that only looked like regulator switch pins by their port name are no longer detected as regulators.
- In KiCad 7+ files a symbol's do-not-populate flag comes from its DNP attribute, as in KiCad, not from a "DNP" value: a `DNP` value on a symbol marked `(dnp no)` is populated, so it now counts in the BOM, sourcing audit and statistics. KiCad 6 files, which have no attribute, keep the value guess. A symbol with no Value property reads the value of its cached library symbol under `lib_name` when it has one. (KH-088)
- Component values are read the way KiCad's simulator reads them: a Greek μ or the Ω sign, SPICE `Meg`, a decimal comma (`4,7k`, `0,1uF`), digit-group spaces (`78 182`), a sign, `fF`/`fH`, and a value followed by a comma-separated field list (`0.1uF, 50V`) now parse; spaced `10 μF` values were read 10⁶ times too small. A lone comma before three digits (`1,000`) may be a decimal mark or a thousands separator, so it is left unparsed with a `diagnostics` record on resistors, capacitors and inductors instead of guessed. Expect new RC/LC/divider and decoupling detections on designs that use these notations.
- Several bus labels on one bus wire now join their members onto the label KiCad picks to drive that bus (a global label first, then a label whose members include all the others', then the alphabetically first), as in KiCad's own netlist: vector labels pair by position and group labels by member name, so a `D[4..7]` label on a wire that also carries `D[0..7]` joins D4 with D0, D5 with D1 and so on. Relabelling part of a bus can short members you meant to keep apart. The `ambiguous_bus_width` note is gone.
- Vias inherit the board's tenting setting, as KiCad 10 reads it: a via without its own setting is tented unless the board says otherwise, and KiCad ≤ 8 boards (`viasonmask false`) now report tented vias. A KiCad 9 via `(tenting none)` now means "board default", as KiCad 10 loads it. VP-001 and the TV-001 note judge a via inside a pad by the pad's own mask opening, which exposes the via whatever its tenting: such vias stay warnings, now worded "exposed by the pad's mask opening"; only a via in a pad with no mask opening is judged by its tenting. KiCad 5 vias saved without a drill take their net class's via (or micro-via) drill instead of 0, so annular-ring and drill checks now see them.
- `bom_manager` accepts KiCad 5 `.sch` projects (read only), through the schematic analyzer's legacy reader: user fields, per-instance references of repeated sheets and multi-unit parts follow the same grouping as `.kicad_sch`. A KiCad 5 field whose text is `~` is shown as `~` on the BOM line, as KiCad 5 keeps it. `edit_properties.py` and `sync_datasheet_urls.py` still need a `.kicad_sch` and say so.
- `--variant <name>` selects a KiCad 10 design variant in `analyze_schematic` and `bom_manager`: each symbol and sheet takes the DNP, BOM and board flags and the field values that variant sets, including MPN, Manufacturer and distributor part numbers (files saved before KiCad's 20260306 format store a variant's BOM flag inverted; that is read as KiCad reads it). Power nets keep their own names. Without `--variant` the default variant is used and output is unchanged; an unknown name is a usage error (exit 2) listing the project's variants. `analyze_schematic` reports the selected name as `project_settings.variant`.
- Cross-analysis pairs each PCB footprint with its schematic part by the footprint's schematic path, as KiCad's Update PCB does (the reference only when no path matches), so a re-annotated schematic no longer compares the wrong parts; a part whose PCB reference differs from the schematic's is reported as one XV-001 finding with `reason: reference_mismatch` instead of a missing plus an extra part. A footprint that no symbol owns although its reference is used by another symbol is reported as `reason: unlinked_footprint` rather than "in PCB but not schematic". Schematic `components[]` carry that path as `instance_path`. XV-003 (documented, never emitted until now) reports a PCB footprint that differs from the symbol's (its lowest unit's) footprint: a `warning` per part when the footprint name differs, one `info` listing the parts that differ only in the library name; a KiCad 5 `.sch` Value or Footprint of `~` (a footprint assigned outside the schematic, through CvPcb) is not compared. XV-004 reports a footprint MPN that differs from its symbol's when both are set, and `checks_run` gains an `XV-004` entry. XV-002 now also reports a value never synchronised to the PCB (the footprint name left as the value), which it used to skip, and DA-001 counts a multi-unit IC once. Symbols that share a reference but are not units of one multi-unit part are compared and counted separately. `cross_verify.py` pairs the same way and lists `reference_mismatches`. (KH-426)
- Negative rails (`-12V`, `-5V_F`, `-BATT`, `-VIN`), decimal rails (`3.3V`, `1.25V_REF`), `VEE`/`VPP`/`VM`/`VNEG` and rails behind a domain prefix (`MCU3V3`, `D+5V`, `CAN+5V`) are recognised as power nets everywhere power nets are used: power budget, sleep audit, decoupling, pull-up and rail-source checks, PCB power routing, return paths and EMC ground-plane checks. A leading `-` before anything else (`-RESET`) and a control prefix (`PWM3V3`, `PG3V3`) or signal word after a decimal level (`3.3V_SDA`) stay signals. On those rails expect new decoupling detections and `DO-DET` "missing decoupling" and `RS-001` "no declared source" findings where nothing feeds or decouples them, including reference nodes named like rails (`1.25V_REF`, `2.5V`, `REV2V5`); pull-up, rail-source and power-pin findings that the unrecognised rail caused go away. A net named `VPP` or `VM` is power only when a power pin is on it or no IC pin is (an OLED's VPP on a connector and capacitor, a motor driver's VM); a PIC's ~MCLR/VPP line or an op-amp node named `Vm` stays a signal. On the board the pad pin type (KiCad 7+) decides the same way; older boards keep the name rule. A split-supply IC's logic level for the voltage-domain check is its positive rail, not its negative one.
- `analysis.power_rails.voltage_overrides` and `ignore` now apply before detection (VM-001, AM-001, OV-001, FT-001, LR-001, sleep audit, power budget, regulator dissipation), not only to the summary.
- An unknown regulator's reference voltage is chosen to agree with its rail name when one of the common references does (0.6, 0.8, 1.0, 1.22, 1.25 V): a 511 k / 162 k divider on `3V3` reads 3.32 V, not 2.49 V. A known part keeps its own reference even when its divider disagrees with the rail name. (KH-675)
- Part families are matched by the longest keyword (part number first, then value, then library id); ties are left unclassified. A LIS3MDL is a magnetometer, a TPS3823 a watchdog, an STM32WL a LoRa part, an HMC540 an attenuator, and an HMC5883L no longer an RF amplifier.
- I2C address conflicts compare resolved 7-bit addresses across part models (built-in tables by longest part-number prefix); devices whose address pins cannot be resolved give one info per bus instead of an error.
- Schematic ERC lists follow KiCad 10's pin-conflict table and default severities: `output_conflict` becomes `pin_to_pin` with a per-record `severity` and KiCad's markers (one per marked pin, naming the nearest conflicting pin); no-connect-type pins never join a net; `multi_driver_nets` lists only error-level driver conflicts; `no_driver` follows KiCad (passive pins drive, open-collector pins do not, unnamed and single-pin nets checked) and power nets report `power_pin_not_driven`; NC pins and markers on connected nets report `no_connect_connected`.
- Footprint-filter warnings match as KiCad does (lower-case; a filter with `:` matches `library:name`, otherwise the footprint name; only `*` and `?` are wildcards) and each record carries `severity: "info"`, since KiCad ignores the check by default.
- Parts of one kind between the same two nets are treated as one equivalent part (1/Σ1/R, 1/Σ1/L, ΣC) in voltage dividers, feedback networks, regulator feedback, current-sense shunts and crystal load legs; the record names the first ref and lists all members in `parallel_refs`; DNP alternates are left out. Dividers no longer carry `parallel_count`; a crystal's load capacitance sums the capacitors on each leg, and a crystal whose load capacitors all sit on one leg has no `effective_load_pF`. A divider whose two ends are one net or both ground (a series leg that returns to the other end) is not reported. `what_if` recomputes a group's or a series chain's value when any member changes, and `--suggest-fixes` gives the value the whole group needs (`combined_refs`) (KH-539).
- RC and LC filters with parallel parts report the equivalent part (1/Σ1/R, 1/Σ1/L, ΣC): one record per group, named for the first ref, with every member in `parallel_refs` and `components` (capacitor groups keep `parallel_caps` and "N caps parallel"; resistor and inductor groups read "N resistors parallel" / "N inductors parallel"), and the summary quotes the merged cutoff. A potentiometer whose three pins sit on three nets is not paired as a filter resistor; one wired as a rheostat is.
- Each unit of a multi-unit op-amp has its own detection id (units after the first previously shared one, so diffs could drop a change to unit 2-4); unit-1 ids are unchanged. The plain finding id now always names unit 1: where another unit sorted first, it used to name that unit and unit 1 carried a `#N` suffix, so a suppression keyed on the plain id now applies to unit 1.
- SPICE phases are in degrees (`phase_at_fc_deg` read radians, so an RC filter at its cutoff showed -0.78 instead of -45); op-amp results report the phase at their -3 dB bandwidth (`phase_at_bw_deg`, never measured before); a bench with no acceptance criterion (an op-amp stage with no expected gain: transimpedance, integrator, or a gain network with a potentiometer) reports `info` instead of `pass`, counted in `summary.info`, which every report now carries, and in `by_severity.info`.
- A SPICE `pass` means the check's measurement was taken and is in tolerance for regulator feedback; the protection-device, decoupling and BMS-balance benches still pass on a generic threshold or without a measurement, and the RC, LC, divider, feedback-network, op-amp gain and current-sense benches compare the simulation with the formula of the same parts. Regulator feedback is compared against the part's reference voltage (from the part table or a datasheet) with the rail at the voltage its name carries, across OUT-ADJ for LM317-family regulators (pass within 2 %, warn within 5 %, fail beyond; `delta.vfb_vs_vref_pct` replaces the always-zero `vfb_error_pct`), else `info` — also `info` when the table entry is a family prefix shorter than the part number (`TPS6103` for a TPS61032, `SY8` for an SY8253) or a divider arm is a potentiometer or trimmer; half-bridge and transistor (MOSFET, BJT) benches report `info` instead of `pass`, since their threshold and on-current are the generic model's with a fixed load; series-chained L/pi/T matching networks are skipped and other RF networks report `info`; inrush measures its current (`i_peak_A`, `t_peak_us` = the time the current first reaches its peak) and is a warning when it cannot; a voltage divider or feedback network with no expected voltage reports `info` (KH-618, KH-619).
- Design-rule compliance uses KiCad's own minima when the project sets none, a KiCad 5 board's setup minima (its project's board settings are then ignored, as in KiCad), and holds micro vias to the net class micro-via size instead of the through-via minima.
- Checks the board's KiCad project sets to `ignore` are not reported: courtyard overlap (PM-001), items in a rule area (KO-001), unconnected items (RT-001; the routing facts stay, and `fab_release_gate.py` still fails routing on the unrouted count), copper edge clearance (BV-001), and track width, via diameter, hole size and annular width in `design_rule_compliance`, where an ignored check no longer counts toward `rules_checked`. A board with KiCad 5 `(setup ...)` design rules does not load the project's severities, so nothing is ignored there.
- Footprint `type` and flags follow KiCad: `board_only`, `virtual` and the exclude flags no longer imply each other, a footprint with no technology attribute is `unspecified` (KiCad 5 boards: through-hole), and pad fiducial / test-point properties count for FD-001 / TE-001.
- A board with no stackup gets KiCad's default stackup for its copper count and thickness (`setup.stackup_source: inferred`) for impedance, copper presence and return paths; dielectric sublayers add their thickness and weight εr by thickness.
- PM-002 measures component clearance to the real board outline (curves, notches, slots and cutouts) instead of its bounding box. A courtyard partly outside the outline (including into a cutout or notch) reports its overhang; a part is off-board only when neither its courtyard nor any pad is on the board. An outline that does not close, or a shape drawn twice, keeps the bounding-box measure and records one diagnostic.
- With `--full`, `routing_complete` and `unrouted_count` come from proven copper connectivity (track ends inside a same-net fill now join it): a net whose pads sit on separate copper islands is unrouted (RT-001 'Incompletely routed'). Without `--full` the value means every multi-pad net has copper, and the `routing_complete` descriptions in `--schema` say so; the fab gate's routing check follows (KH-364).
- Return-path coverage counts only ground or power-rail zone copper; other nets' copper, tracks and pads no longer count as a reference plane (more GP-001 / RP-002 findings where signals run over foreign copper). The reference layer is the nearest layer that carries ground or power zone copper, so an empty inner layer is never the reference (KH-417).
- Datasheet sync stores a search hit only when it is the requested part (ordering suffixes like `/NOPB`, `#PBF`, `-TR` allowed; a family match only for parts named by their Value; a distributor part number must match exactly), so a different part's datasheet no longer reaches the schematic. Such parts are reported `not_found` with the closest result named, and a downloaded datasheet is verified against the requested MPN. (KH-605)
- Datasheet sync records which distributors failed a part (`failed_providers` in `manifest.json`): a datasheet one distributor could not find is still tried at the others, and only the distributors that failed it skip it on the next run. Failures recorded by older versions name no distributor and are retried once by each distributor (KH-615).
- Extraction task results carry the SHA-256 of the PDF they were read from (`pdf_sha256` in the wrapper, copied from the plan), and `merge_results.py` rejects a result without it or from a different PDF revision. Re-planning for a changed PDF removes the previous plan's result files. Results written before this change need one re-dispatch. A cached scout may record the PDF's SHA too: `plan_extraction.py --use-cached-scout` refuses a scout made from a different PDF and warns about one with no SHA. (KH-614)
- The Deep Review gate no longer certifies a datasheet quote that differs from the page in a number, sign, decimal point, comparison operator or unit letter (`µ`, `Ω`): "55 V" against a page saying "5.5 V", "40 °C" against "−40 °C", "15 V" against "±15 V", "<" against ">" and "10 µA" against "10 A" are quarantined, while case, spacing, punctuation, Unicode minus/dash spellings and line-wrap hyphenation stay tolerated. A quote with no letter or digit (`...`), a page below 1 or past the end of the PDF, and an `evidence` block that is not an object are quarantined instead of verified or crashing; a non-array `findings`/`quarantined`, or an analysis `schematic.json`/`pcb.json` that is not readable as a JSON object, is an input error (exit 2, naming the file). The gate reads and writes UTF-8 (KH-580).
- `diff_analysis` compares every finding (schematic, PCB, EMC, thermal) by its identity and reports footprint swaps. Rich findings without a `detection_id`, findings that shared one, PCB findings (new `findings` section in a PCB diff) and severity changes now appear, so totals rise. A finding is matched by its `finding_id` unless the id is positional (a `#N` collision suffix or an `__unnamed_N` net), then by its content, so the diff's identity matching reports no change for a re-run of the same design with its sheets in another order, or with unnamed nets renumbered (the schematic analyzer's own output can still depend on sheet order); this also holds for ERC warnings and connectivity issues on unnamed nets. EMC findings keep their identity when their components change, and the EMC severity counts are read from `summary.by_severity`. Because a finding change counts as a major change, a finding-only change in a PCB or schematic re-run now starts a new `--analysis-dir` run instead of overwriting the current one (KH-572).
- `diff_analysis` reports routing-, statistics- and score-only changes: `has_changes` is true whenever any diff section changed, and `--text` prints routing, unrouted and statistics lines; the GitHub Action's PR comment shows its "Changes from Base" section for such a diff. `total_changes` counts listed items (components, detections, footprints, findings, BOM lines, connectivity issues, ERC warnings, per-net scores, simulation results, Monte Carlo concerns, assessments); the scalar paths that moved are listed in a new `summary.metric_changes`. A higher EMC risk score is an improvement (0 = worst, 100 = lowest risk): a fall is reported as the regression, a rise no longer is. Routing changes now classify as major, so a routing-only re-run starts a new `--analysis-dir` run at the default `diff_threshold`; statistics-only changes stay minor, and score-, BOM-, connectivity-, resolved-ERC-, per-net-score-, SPICE-summary-, Monte-Carlo- and assessment-only changes, which classified as no change, are now minor too: they still overwrite the current run at the default threshold and start a new one at `diff_threshold: minor`. The `--text` findings block is labelled by source (PCB, thermal), its "… and N more" count no longer counts printed lines, and `--output` writes UTF-8 (KH-572, KH-585).
- The Action PR comment includes the PCB diff alongside the schematic diff, lists added and removed findings and detections, escapes `|` in table cells, shows metric-only changes, and counts the items it did not list in its "...and N more" row. (KH-572)
- `what_if --emc` reports the EMC risk score as a number (`before_risk`/`after_risk` = `summary.emc_risk_score`, 0 = worst, 100 = lowest risk) and a new `worsened` list beside `improved`; findings are matched as `diff_analysis` matches them. New `what_if --offline` flag: with `--spice`, part models come from the cache and the built-in table only. `--spice` with a sweep is a usage error (exit 2) instead of being ignored (KH-571).
- Exported GitHub issues are matched by finding, so a new instance of a rule that already has an open issue is exported. Each issue body starts with a hidden `finding_id` marker; issues without one are matched once by exact title. The marker also carries a content key, so renumbered unnamed nets and reordered collision suffixes do not file a duplicate; `@mentions` in issue text are neutralised; and a failed or full-page `gh issue list` now exits 1 and exports nothing. (KH-595)
- An `--analysis-dir` run no longer carries thermal, EMC, cross-analysis or SPICE results built from an older schematic or board: when a schematic or PCB re-run changes `schematic.json` or `pcb.json`, every derived output built from the old file (read from its `inputs.upstream_artifacts`; SPICE output, which records none, counts as built from both) leaves the run, whether the re-run starts a new run or overwrites the current one, and a stderr `Note:` line names it; re-run that analyzer to fill it. A re-run that reproduces the same file keeps them; a re-run with different options or from a moved project writes a different file, so it also counts as a change and drops them until they are re-run. A run's `source_hashes` now keep the hash of every source behind its outputs (and drop the `schematic.json`/`pcb.json` hashes an EMC or SPICE run recorded once that output leaves the run), and an output that was not carried forward no longer stays listed in the run's `outputs` (KH-596).
- GR-002 reports copper outside the board outline instead of comparing layer extent sizes: a copper layer that extends past the Edge.Cuts extent by more than max(2 mm, 5 % of that side) is named with its distance ("F.Cu extends 5.0mm outside the board outline"); moves that draw nothing do not count as copper. Extents are in millimetres for every file (an inch outline beside mm copper no longer misfires), arcs and full circles count their full sweep, several outline files together bound the board, an Edge.Cuts file that spans only one axis (a single line) is not taken as the outline, and drill files are not compared. Most earlier GR-002 warnings were copper layers that do not reach the board edge, which a correct export always has; `alignment.layer_extents` now reports millimetres for inch files as its schema states (KH-484).
- `what_if --spice` without `--offline` now runs the patched design through the SPICE model lookup, which can query distributors (network); pass `--offline` to avoid it (KH-571).
- Code comments and docstrings across the analyzers and skills describe the current code: release-history notes, issue and session references and stale line numbers are gone, and comments that contradicted the code are corrected.
- Dead code removed and small duplicates merged, with no change to any analyzer output: the uncalled `NetlistQueries` methods; the unused helpers `hash_source_files`, `estimate_cap_esl`, `get_xy`, the module-level `get_two_pin_nets` and `count_by_severity`; unused `VALID_*` tables; `ResolvedConfig.mode`; the unread `audience` argument; unread what-if, thermal and cross-analysis inputs; dead distributor-provider members; EMC's duplicate severity map (it uses the core normaliser); `validate_v2_extraction` and the SPICE `ELEMENT_PREFIX` and `DEFAULT_MODEL` tables; and an unreachable check in the datasheet round-trip smoke script. Named-pin lookup, pin-net annotation and S-expression property decoding each have one shared helper, and lifecycle audit writes its analysis output through the shared derived-output writer. The one visible effect: `lifecycle_audit --analysis-dir` prints the normalised path when an absolute `--analysis-dir` contains `..`. (KH-830, KH-831, KH-832, KH-833, KH-834, KH-835, KH-836, KH-837, KH-838, KH-839, KH-840, KH-841)
- The analysis cache drops `ensure_analysis_dir`, `sources_changed` and `unpin_run`, and names its run-folder generator `generate_run_folder_name`, distinct from the provenance `run_id`. `capability_mode.get_or_create_run_id`, `detection_schema.get_identity_and_value_fields` and `AnalysisContext.generator_version` are gone, and the datasheet verifier's private helpers have descriptive names. (KH-842, KH-843, KH-844)
- Two internal moves, with no change to any analyzer output: the circuit detectors query the netlist through `ctx.nq.components_on_net` directly (the `_get_net_components` wrapper is gone), and the lifecycle engine (distributor queries, extraction temperature reads, `audit_component`, `audit_bom`) lives in `lifecycle_engine.py`, with `lifecycle_audit.py` as its CLI; the schematic analyzer's `--lifecycle` run imports the engine, not the CLI. (KH-845, KH-846)
- Internal restructures, with no change to any analyzer output: the four sync CLIs share one argument declaration; distributor downloads build their manifest entry in one place; the four overlay consumers share one merged-overlay path rule, and `summarize_findings` scans its run once; the schematic and PCB pipelines pass facts and checks without relay copies; design intent and risk scoring live in `design_intent.py` and `risk_summary.py`; the Action's compact and full reports share their input projections; and `check_refactor` prints budget rows from one helper.
- The Action's nonzero-exit notice for EMC and thermal no longer says the analyzer reported blocking findings. (KH-852)
- PCB `--full` point-in-fill queries test only nearby fill edges: same results, much faster on boards with large pours.
- A pin whose type is no-connect is a net of its own, as in KiCad, in legacy `.sch` files too: a wire, label or other pin on it no longer joins it to a net, and ERC reports it once per point as `no_connect_connected`. (KH-685)
- A net whose pins make it a supply (IC supply-input, supply-named and power-output pins, with a capacitor to ground) is now a power rail to the schematic detectors whatever its name (`power` in `net_classification`; it is not added to `statistics.power_rails`, so a PCB `--schematic` run does not see it, and `rail_voltages` reads no voltage from its name: it gets one only from a regulator that drives it or from the project config). Supplies named like `CAN_VCC_PROTECTED` or `4.5V-28V IN` get decoupling records, lose false RC filters made from pull-ups, and no longer raise "no DC path to a power rail" unless they are AC-coupled: only IC pins and capacitors on the net, a two-pin capacitor to another rail, and no power output, PWR_FLAG or regulator output on it. A net with REF in its name, a resistor to ground or a motor-driver output on it stays a signal, as does a bridge output (`OUT1` beside an `OUT2`) unless it feeds a supply input on the same net. VM-001 no longer checks such a net as a signal, but still takes an IC's logic level from its named rails; current-sense detection still reads rails by name. (KH-894, KH-877)
- KO-001 follows KiCad's rule areas: the vias restriction covers through vias only, an area with no copper layer restricts nothing, and an area's net no longer exempts the vias and footprints on it (KiCad clears that net). KO-001 findings drop the `keepout_allowed_net` field.
- PCB decoupling placement no longer counts a capacitor that shares only the IC's signal-pin nets (a crystal load, filter or timing cap) as its decoupling, so EMC DC-001 measures the real bypass cap and DC-002 reports an IC that has none. Needs pad pin types (KiCad 6 and later); a supply pin its library types as an input or output keeps its cap when the net is named like a rail or the pin is named like a supply (VCC, VDD, VIN…).
- Switching hot-loop area (`switching_loop_areas`, read by SW-003) is measured from pads — input-cap supply pad to regulator supply pad, regulator SW pad to inductor SW pad, regulator ground pad to input-cap ground pad — through the input cap nearest the regulator, instead of a triangle through part centres. Each record carries `method: "pad"`, `loop_pads` and the pad positions; when the pads cannot be matched by net the area is null (`estimate: "pads_unresolved"`), not 0. (#62, KH-796)
- SW-003 grades a hot loop (warning from 25 mm², error over 100 mm²) only when it was measured from pads, which needs `analyze_pcb --schematic`. Without it, the loop is estimated from the part-centre triangle and reported as info with that estimate and the command to measure it, since the centre triangle rarely matches the loop through the pads; the EMC risk score no longer counts it.
- RP-002 and PS-002 plane-gap crossings are `heuristic`: a crossing is a track overlapping the rectangle between two copper islands' bounding boxes, not a copper-geometry check. RP-002 reports a crossing only on a net whose measured reference-plane coverage is below 95 %, so a board without zone fills, or one where every signal net measured clean, no longer gets crossings from the rectangle alone. A PS-002 that reports only the island count stays `deterministic`.
- EMC stackup (SU-), PDN impedance (PD-001..004) and emission-estimate (EE-) findings belong to the layout stage, so `--stage layout` keeps an SU-001 error and stage readiness reports it under layout instead of schematic.
- SPICE inrush and snubber results report `info` instead of `pass`: the inrush peak restates the assumed soft-start and the snubber time constant is R times C from the schematic, so neither is a measured check. A snubber time constant outside 1 ns–100 µs still warns. `summary.pass` falls and `summary.info` rises by the same count; findings are unchanged.
- Courtyard overlaps (PM-001) are tested per courtyard layer, as KiCad's DRC does: a front part's B.CrtYd now collides with a back-mounted part's B.CrtYd, and two parts whose courtyards are on different layers no longer collide because their outlines overlap. A pair that collides on both layers is reported once, and its `layer` is the courtyard layer (`F.Cu` for F.CrtYd, `B.Cu` for B.CrtYd).
- A regulator enable pin held on a ground net is reported as `tied_to_ground` instead of always enabled: `en_source` in `power_sequencing.dependencies` and `enable_type` in `power_sequencing_validation.power_tree`, where such a regulator no longer starts the sequence at order 0. An overbar active-low enable on ground (`~{EN}`; in `power_tree` also `~{ON}/OFF`) is enabled by it, so it stays `always_on` (in `power_tree` it was `tied_to_rail`) and still starts the sequence at order 0. The "regulator(s) always enabled" observation no longer lists the regulators tied to ground. An enable on a `VSS`-named net is classified as before, since VSS can be a negative supply.

### Added

- `skills/emc/scripts/analyze_harmonic_limits.py` — a standalone screen that compares harmonic lines you supply (RMS, with their unit) against limit values you supply, flat or sloped across a band, and reports the margin per band as `screening_only`. The repository ships no limit tables, and the result is not a compliance determination. (#63 — contributed by janos-varga.)
- `skills/spice/scripts/run_external_deck.py` — runs a complete user-supplied SPICE deck and reports whether the simulator completed, with an explicit-only PSpice backend (never auto-detected or chosen by `SPICE_SIMULATOR`). The author tested it against an installed PSpice; here it is exercised with stub simulator processes only. (#64 — contributed by janos-varga.)

### Fixed

- On Windows, ngspice, LTspice, Xyce, `pdftotext`, `pdfinfo` and `gh` are found only through absolute `PATH` entries and launched by their full path, so a program of that name sitting in a project folder you open is no longer run. A `.cmd`/`.bat`-only install is no longer found, and a tool kept inside a project needs its `NGSPICE_PATH`, `LTSPICE_PATH` or `XYCE_PATH` variable. Linux and macOS are unchanged.
- EMC rules IO-001, IO-002, BE-001 and RP-001 classify power and ground nets with the same name rules as the rest of the analyzers, not their own shorter list: rails such as `MCU3V3` and `/sheet/VCC` are power, and control nets such as `VCC_EN`, `3V3_PG` and `PWR_ON` are signals. Names the shared rules do not cover (`5V PCIE`, `PWR`, `V-`) keep their earlier classification.
- SW-002 sizes switching-node zone copper from the zone's fill, not its outline.
- A capacitor marked do-not-populate no longer counts as bridging a split between reference planes (GP-001).
- ES-001 and ES-002 now check discrete TVS diodes (SMAJ, SMBJ, PESD, ESD5Z and similar two-pin parts), which the protection detector reports as type `diode`; only ESD arrays and varistors were checked before. A discrete TVS diode whose clamp net is not a ground (one across a supply rail) gets no ES-002.
- EMC DC-002 no longer skips ICs whose value merely contains `tp` (TPS…, TP4056, MAX31865ATP); only a part valued `TP` is a test point. ESD/TVS arrays the schematic identifies as protection devices (USBLC6, RCLAMP, SRV05) are no longer reported as ICs without decoupling.
- The SPICE op-amp supply is read from the voltage in the rail's own name wherever it sits in the leaf: `VCC_1V8`, `/Analog/+1V8` and `A+2V5` with `A-2V5` no longer fall back to the default supply, and a `/A/-12V` VEE is no longer read as single-supply, so a part run below its minimum supply on such a rail is reported as a named-rail warning instead of an assumed-rail note. A rail name shared by both supplies (`±12V`) gives V+ the positive and V- the negative value.
- Gerber analysis: a file that cannot be read, or is not a Gerber, no longer counts as a layer and is reported in diagnostics; version-control entries (`.git*`), macOS `._*` files and `:Zone.Identifier` markers are not taken for layers; a damaged job file or a dangling archive link is reported instead of stopping the run or being skipped silently.
- TE-001 and the schematic test coverage no longer count capacitive touch pads with TP references (a touch footprint or value, as CP-003 reads them) as test points.
- USB power switches and load switches (RT9742, TPS2061, AP2171, MT9700, SY6280) are no longer reported as LDO regulators; the regulator screen and the power-path detector share one load-switch part list. The output net of a load switch fed from a sourced rail counts as sourced in RS-001, directly or through a bridged solder jumper.
- `what_if.py --output`, the BOM export and `build_review_plan.py --output` write into a named pipe or `/dev/stdout` instead of replacing it, so piping them works and a redirected file keeps its inode.
- `lifecycle_audit.py` now exits with the return code of `main()` instead of discarding it; it is always 0 today, so no run changes.
- The GitHub Action reports a failed (or missing) schematic or PCB analysis as an incomplete review instead of "No issues found": the report opens with a banner, `summary.json` lists `failed_analyzers`, the commit status is `error`, and the step fails when every selected analysis failed.
- A jlcsearch or LCSC product-detail reply of the wrong JSON shape (a list root, a non-list `components`, a null or numeric `mfr`) no longer raises: it is no hit, or for a long query a fuzzy hit whose malformed fields read as empty. A part whose sync raises is recorded as an `error` entry while the queue goes on, a BOM `type` that is not a string no longer breaks the eligible-part count, and the datasheet URL backfill stops with an error on a manifest it cannot read.
- A datasheet extraction cache whose blocks have the wrong JSON type (a null required block, a non-object `extraction_metadata`, a non-empty non-object `features` or `peripherals`, a non-object pin, a string version, score or pin threshold) is now a cache miss for the feature helpers, the staleness check, the thermal and SPICE readers and the VD-002 abs-max reader instead of a traceback.
- A copy into `analysis/` that is refused because of a symlink is no longer listed in the run manifest, reported as "Analysis cached", or counted as success, and a corrupt manifest whose `.bak` backup is refused says "no backup made" instead of "backed up".
- A project text variable that refers to itself, such as `A` holding twenty copies of `${A}`, no longer grows a field into hundreds of megabytes: expansion stops once the text would pass 64 KiB, keeps the last complete pass and prints one warning.
- A manifest, `.gbrjob` job file or run output that is not valid UTF-8 is skipped like malformed JSON instead of stopping the analyzer with a `UnicodeDecodeError`: the `datasheets/manifest.json` beside a schematic, the Gerber job file, the `--analysis-dir` manifest and run outputs, and the run outputs read by `summarize_findings.py` and `diff_analysis.py --trend`.
- A high-speed or clock trace that crosses a split between two plane nets, such as the gap between `+3V3` and `+5V` planes, is now reported (GP-001). The PCB return-path check records where a trace's reference plane changes from one plane net to another (`reference_plane_changes`, with `--full`); a plane net counts only where it holds over about 2 mm of trace, so a pad-sized island is not a split, and a crossing with a capacitor joining the two plane nets within 5 mm of the plane samples on either side of the change is not reported. (KH-795)
- A frequency exactly on an emission-limit band edge (88, 216 and 960 MHz for FCC; 230 MHz for CISPR 32 and CISPR 25) gets the tighter limit of the two bands, following the band-edge convention of 47 CFR 15.209(b) (the tighter limit applies at a band edge) and the CISPR transition-frequency convention, instead of the looser upper-band one; the 1000 MHz top edge of the CISPR 32 table is inside it instead of returning no limit. (KH-864)
- OR-001 treats a passive at 179.6° (or 359.6°, or -0.4°) as the same orientation as 0° instead of counting it as a deviator. (KH-863)
- A board file without a `(setup)` section keeps the thickness from its `(general)` section, so `setup.board_thickness_mm` is reported and the inferred stackup uses it. (KH-851)
- Without `--full`, the PCB analyzer no longer reports its routing-completeness caveat as a `ValueError` entry in `diagnostics` and a stderr `Warning:` line (about 86 % of plain runs carried it). The caveat is in the `routing_complete` descriptions of `--schema`. (KH-825)
- `--force-all` removes the old PDF when a refresh finds the datasheet under a file of another name, instead of leaving an orphan no manifest entry names. A refresh that finds no datasheet (not found, a different part, no datasheet listed, a failed download) keeps the `ok` entry and its PDF, whichever distributor gave the answer. A file another entry names, a link, and anything outside `datasheets/` are left alone. (KH-813)
- The Deep Review gate no longer verifies a quote `15 V` against a page that reads `± 15 V` (a ± set apart from its number, or at the end of a wrapped line); it also accepts the quote `±15 V` against that spaced page. (KH-807)
- `merge_results.py` writes the extraction and plan files atomically; an interrupted merge no longer leaves a truncated file in the cache. (KH-797)
- `what_if.py` takes the confidence of a suggested regulator-Vout fix from the detector's own Vout provenance instead of the Vref source, so `--suggest-fixes` labels a lookup-table Vref `heuristic` and only a datasheet Vref `deterministic`, as the regulator detector does. A `±tol` suffix with a sweep and `--output` with a sweep are usage errors (exit 2) instead of being silently ignored, and `--output` with no affected subcircuit writes the unchanged analysis and says so on stderr instead of writing nothing. (KH-826, KH-827, KH-828)
- The EMC risk score, per-net scores, test plan and regulatory coverage no longer depend on `--severity`: they cover every unsuppressed finding, and `--severity` filters only the emitted `findings` list and its counts. (KH-818)
- A `--config` path that does not exist now prints `Warning: config file not found: <path>; using built-in defaults` on stderr; the run still uses the defaults and exits as before. Discovery with no config file stays silent. (KH-822)
- The analysis cache, the capability sidecar, the datasheet and SPICE model manifests and the generated `output-schema.md` are read and written as UTF-8 on any locale; a hand-edited non-ASCII manifest no longer crashes a run under a non-UTF-8 default encoding (KH-829).
- When `--lifecycle` cannot import the lifecycle engine, the LC-007 finding and the stderr warning name `lifecycle_engine` and the import error instead of "lifecycle_audit.py not found". (KH-853)
- A switching-loop area that cannot be estimated (parts in a line) is reported as not estimated instead of 0 mm² (KH-790).
- USB connectors are treated as Type-C only by a Type-C name or CC pins, and CC checks run only on connectors that have CC pins. A CC resistor whose value cannot be read (`5.1kR`, a part number) is reported as info instead of a missing pull-down, every Type-C Rp value within the spec's tolerance counts as a source pull-up (56k/36k ±20 %, 22k/12k/10k ±5 %: 56k/22k/10k to 5 V or the connector's VBUS, 36k/12k/4.7k to 3.3 V; 4.7k reads as Rp from 4465 Ω to just under 4800 Ω), a resistor in the 4.8k–5.6k Rd band is never Rp, so a 5.1k Rd tied to a rail is not a pull-up, a DNP resistor counts as absent, and a plug's single CC pin is checked as one side (KH-789).
- `analyze_pcb.py --gp001-debug` writes `gp001_debug.json` into `--analysis-dir` when given, as every other output file, else beside `--output`, else in the board's directory, through an atomic write that refuses a symlinked target, instead of dropping it next to the board (KH-788).
- The PCB analyzer reports an empty return-path result when it checked and found no gaps, so EMC no longer asks for `--full` that was already given; GP-001 now says when `--full` ran but the board has no ground or power plane fill to check against (KH-787).
- A malformed datasheet cache (`null`, not an object, non-UTF-8, UTF-16, symlinked or oversized) is a lookup miss instead of stopping the schematic analyzer, and partial package dimensions are accepted. The cache manager writes its manifest and extraction files through unique temp files that keep an existing file's mode, joins manifest file names as leaf names only, reads an unreadable manifest as empty, and never overwrites one: the extraction is still written, the manifest update is skipped with a warning. The `lookup()` line in the datasheets SKILL.md describes staleness and quality instead of promising a `None`. (KH-622, KH-652)
- Datasheet verification finds extractions written by the cache manager, reads their quality score, and checks a multi-unit IC once per reference instead of once per unit. It used to skip those caches silently, and a manifest entry naming a file outside the folder, or a cache file that is not a JSON object, is now ignored. (KH-606, KH-781, KH-652)
- The generic-transistor symbol audit sees datasheets downloaded by the sync tools: a part with an `ok` entry under the manifest's `parts` is reported as having a datasheet in `datasheets/`. (KH-780)
- The four `sync_datasheets_*` help texts describe the current behaviour (providers skip parts without an MPN or their own part number, `--force` retries only a distributor's own failures, `--force-all` keeps an entry whose refresh fails, `--json` prints one document on stdout) and no longer cite a tracker id.
- `search_lcsc` uses LCSC's direct lookup only when it answers for the requested code: an answer for another code is ignored (or reported as not found), and an answer without a code is shown under the requested one. (KH-605)
- `search_lcsc` shows JLCPCB stock consistently with `--in-stock` and `--sort stock`: a real 0 from jlcsearch is no longer replaced by LCSC's warehouse stock after the filter ran, and an exact-code search whose jlcsearch and direct lookups both fail exits 2. (KH-634)
- Datasheet sync: a dropped connection or other network failure during a datasheet download is recorded as `error` (with the distributor's own message after it) and retried next run (it was a permanent `failed`); a file the download cannot write, a refused URL, an exceeded size or time limit and a redirect loop are not network failures. `--force-all` keeps an existing `ok` entry and its file whenever the refresh does not produce a datasheet (a failed download, a network failure, not found, a different part, no datasheet listed). LCSC sync looks up an LCSC code that jlcsearch does not list on LCSC's own product page and keeps the hit only when LCSC answers with that code, and element14 sync goes on to its SKU and keyword searches when the part-number search returns a different part. DigiKey rate limits (HTTP 429) stop after three retries and leave the part `error` for the next run; they were retried without limit. (KH-615, KH-492)
- Datasheet URL write-back (`sync_datasheet_urls`) matches each symbol by its own part number (its MPN, then a distributor or supplier-slot part number it carries, then its Value only when it has neither), so a replaced part no longer inherits its predecessor's URL; only manifest entries with status `ok` are used (KH-625).
- `bom_manager` files a `Supplier N` part number under the distributor that symbol names in its own `Supplier N` field (a project mixing distributors in one slot had every slot number filed under the first symbol's distributor), and recognises the `Supplier Part Number N`, `Supplier Part Num N`, `Supplier_N P/N` and `supplier N pn` spellings (KH-624).
- The JLCPCB translator (`translate_bom_pnp`) leaves out rows marked in a DNP or population column (`DNP`, `Populate`, `Fitted`), expands KiCad's `R1-R4` reference ranges in the BOM and in the `pnp --bom` designator set, and no longer reads a part number that contains `DNP` (such as `OPT4003DNPRQ1`) as DNP. Ranged parts used to be dropped from the CPL as orphans and DNP parts assembled. (KH-604)
- `bom_manager` reads `POPULATE` as a population flag: `1`, `yes`, `true` or an empty value means fitted (it used to count as DNP), `0`, `no`, `false`, `n`, `DNP`, `DNF`, `do not fit`, `do not populate`, `not fitted` or `unfitted` (the whole value, any case, the same list the JLCPCB translator reads in a population column) means not fitted, so a part number containing `DNP` stays fitted. `(dnp yes)` and the `DNP` fields still mark a part not fitted. (KH-603)
- Symbol and sheet mandatory fields (Reference, Value, Footprint, Datasheet, Description, sheet name, sheet file) lose leading and trailing spaces, the sheet-file property is read in any case, and a KiCad 6 value on a repeated sheet reaches every instance, as KiCad 10 reads them. A `" ~"` Datasheet reads as `~`; user fields keep their spaces. (KH-708, KH-705)
- `bom_manager` takes a multi-unit part's Value, Footprint, Datasheet, Description and other fields from its lowest unit that sets them, as KiCad's netlist does, instead of from whichever unit comes first in the file; a DNP part no longer joins a fitted part's BOM line and gets a line of its own.
- Power-net routing statistics include arc tracks, so `track_count`, `total_length_mm` and `min_width_mm` can change (a narrow arc lowers the minimum width).
- Board outlines, zone outlines and courtyards drawn as polygons with arc segments are read whole; a board outline made only of arcs no longer reads as empty.
- A double quote inside an unquoted word (a KiCad 5 board value such as `0.96"_OLED`) no longer swallows the rest of the board; four corpus boards regain their footprints and copper. A `#` mid-line is part of a word, a quoted `"private"` or `"hide"` is a string and not the keyword, `(hide)` with no value reads as hidden, and quoted `\x41`, octal and `\a`/`\t` escapes decode as KiCad reads them.
- A quoted `(` or `)` in a text or property value no longer swallows the rest of the file: the schematic and PCB parsers read it as a string. Components, tracks, zones and board outlines that followed such a value now appear in the analysis. (KH-510)
- The fab release gate reports missing gerber layers (including inner copper) and active EMC errors; it read keys no analyzer writes and passed both. (KH-563)
- Gerber completeness requires the inner copper layers the stackup implies (from X2 copper positions, drill spans or the job file), and uppercase `.GL<n>` inner copper files are found. Inner copper files without X2 attributes (`.GL<n>`, `.G<n>L`) count toward those layers without being mapped to a layer number, so only the shortfall is reported missing. A 4-layer set missing an inner layer was reported complete. (KH-564)
- GR-005 checks whether the board outline closes: round and arc-closed outlines no longer get "open outline", and open outlines with four or more draws now do. A closed outline with extra Edge.Cuts lines gets no finding; a duplicated or reversed segment does not close a loop. (KH-565)
- X2 pin entries in `analyze_gerbers.py --full` connectivity carry the net declared with the pin; they took whatever net was active before the pin (usually none). (KH-591)
- CC-001, EG-001, DA-001 and TW-001 read the keys the analyzers write; they emitted nothing on any real project. CC-001 and TW-001 take the current from the regulator output-capacitance estimate (heuristic). EG-001 is reported as info and ignores sheet-qualified grounds and power rails (`/USB/VBUS`, `/Power/+5V`). TW-001's width table interpolates below 0.5 A instead of requiring 0.25 mm at any current. DP-005 pairs `...DP`/`...DM` nets. (KH-566, KH-567)
- Thermal no longer costs a current-sense resistor at its full-scale current (a misread capacitor reported 2e9 W); it is listed as skipped until an operating current is known (KH-568).
- MSOP and VSSOP (one body, 200 °C/W) and TSSOP (by pin count) footprints get their own junction-to-ambient resistance instead of the SOIC/SOP value. SOIC-14, SSOP and QSOP footprints no longer take the 8-pin SOIC value from an `8` elsewhere in the name and get the generic SOP value; exposed-pad variants keep the generic value (KH-569).
- The thermal text report shows the component table and severity counts and no longer crashes on summary-only findings; `cross_verify` thermal-via checks read the same keys (KH-570).
- The Action report's Top Risks section appears: it scored only uppercase severities and never rendered with current severity names. `summarize_findings` counts and filters `datasheet-backed` findings and accepts every evidence source; the schematic severity histogram built before finalization counts `error` findings (KH-582).
- Regulator inductor and output-rail picks (and the thermal and TW-001 values computed from them), clock-buffer consumers, op-amp feedback parts, the CP-001 description, EMC ML-001 victims and test-plan protocols, datasheet decoupling lists, lifecycle sources, `what_if` trace parasitics and merged config order no longer depend on Python's hash seed. Candidates are visited in sorted name order, so the same design always gives the same pick; a connector carrying several pair types is ranked by its riskiest protocol, ties going to the alphabetically last protocol name (KH-509, KH-584, KH-607, KH-620, KH-581, KH-579, KH-421).
- De Morgan symbols carry only the placed body's pins: a part drawn with its normal body no longer also carries the alternate body's pins (each pin appeared twice, the second copy at the alternate body's position, where it could join an unrelated wire), and a part placed with the alternate body (`(convert 2)`, `(body_style 2)`, legacy `U unit 2`) gets the alternate pins. KiCad 5 hidden power pins (`VCC`, `GND` on a 74xx part) join the net of their name, as KiCad connects them; legacy pins carry `hidden: true` like KiCad 6+ pins (KH-515, KH-512).
- A KiCad 5 project's `sym-lib-table` libraries are read even when a `<project>-cache.lib` exists; a component `nick:Name` takes its pins from that project library, ahead of the cache's copy (a project without a `sym-lib-table` keeps the cache copy; see below) instead of the built-in `R`/`C`/`L` table. Relative library paths start at the project directory, and entries whose path holds an unresolved variable other than `${KIPRJMOD}` are skipped. (KH-662)
- LB-001 counts one alias per drawn label name: a net that reaches the same hierarchical label through several sheet instances (`/A/SIG`, `/B/SIG`) is no longer reported as having multiple labels, and `aliases` lists each drawn name once. (KH-668)
- A global bus label (`D[0..7]` as a `global_label` on a bus) names global member nets, as KiCad does: the same member under a global bus on several sheets is now one net, and a global label or power symbol named after a member (`D3`) joins it. Each sheet's members used to stay separate, so cross-sheet buses showed many single-pin nets (NT-001) and their member nets lost their other pins. (KH-514)
- A bus entry onto a net that an earlier entry had already joined to its bus member is no longer reported as an unlabelled tap in `bus_topology.unresolved`, and now joins its member as well. (KH-670)
- Capacitor values with an explicit uppercase `F` unit or a bare exponent are read as farads: `1F`, `120F 2.3v`, `1 F` and `10e-12` were scaled as picofarads or microfarads, so supercapacitors were missed (SC-001 now sees them) and PDN and RC results used the wrong capacitance. Bare plain numbers (`100`, `0.1`) and a lowercase `f` keep the legacy picofarad / microfarad reading; E-series snapping picks the nearest value by log distance and knows 10 as the top of each decade, so 9.9 kΩ snaps to 10 kΩ rather than 8.2 kΩ and EMC anti-resonance recommendations read 1 nF where they said 820 pF. (KH-516, KH-517)
- KiCad 5 board-outline arcs (`gr_arc` with the centre in `start`, the first point in `end` and a sweep `angle`) are read the way KiCad converts them, so the outline edges, bounding box and board size no longer include the arc centre; an outline arc that sweeps far from its endpoints no longer inflates the board (a keyboard plate once measured 2312 mm wide). Boards drawn in KiCad 5 report different `board_outline` edges, board dimensions and the findings that use them. (KH-575)
- Circular and arc footprint courtyards (including KiCad 5 `fp_arc`) are real shapes: a round courtyard gets its full bounding box instead of a zero-height line, and `courtyard_poly` is reported for mixed line and arc outlines, so PM-001 placement overlaps and PM-002 edge clearances follow the shape rather than a box. A courtyard outline that draws a segment twice on one side (F.CrtYd or B.CrtYd) is malformed in KiCad (`malformed_courtyard`): it is ignored, as KiCad ignores it, with one `diagnostics` record per footprint. The same outline drawn on both sides is not malformed and counts as one shape. Boards with round or arc courtyards report different courtyard boxes and PM-001/PM-002 findings. (KH-575)
- Silkscreen reference, value and footprint-text visibility reads the `hide` flag where KiCad writes it (bare `hide` or `(hide yes)` next to the text; `(hide no)` is visible), so hidden references and values are no longer counted as visible on the silkscreen. Boards report fewer `refs_visible_on_silk`, more `hidden_refs`, and different `values_visible_on_silk`, `user_silk_texts` and `silkscreen_completeness`. A revision marking that exists only in hidden footprint text now raises the `missing_revision` entry in the silkscreen `documentation_warnings`, and with it the fab release gate's revision-marking check. (KH-576)
- Board-edge via clearance (BV-001, `--full`) measures arcs, circles, polygons and curves as well as lines and rectangles, so vias near a round or curved outline are reported. An outline arc without a mid point is skipped rather than measured as its chord. (KH-575)
- The `--full` copper connectivity graph joins copper that overlaps: a pad or via joins every track it touches (including a track that runs through it, not only the nearest track end), arc tracks are copper, tracks that overlap without sharing an end point are one conductor, and a via inside a pad joins it. Contact uses the real pad shape (circle, oval, rectangle, rounded rectangle from `roundrect_rratio`), so a long thin pad no longer reaches a track 0.7 mm away. `F&B.Cu` pads have copper on both outer layers and NPTH pads are not copper. Boards report fewer `connectivity_graph` islands and different, mostly fewer, PS-002 / RP-002 findings. (KH-574, KH-364)
- Schematic points join only at KiCad's exact coordinates (its 100 nm grid): a wire end 0.001 mm off a pin, or a label 0.03 mm off a wire, was joined and is not any more; a label still joins a wire it lies on (within 100 nm), a junction joins the wires it lies exactly on, and a power symbol joins a wire only at a wire end, as KiCad connects them. A point left unjoined within 0.01 mm of another point, or within 0.05 mm of a wire, is listed in `diagnostics` (`CoordinateNearMiss`, at most 20 per run plus one summary) instead of being joined. Almost no real project changes. (KH-560)
- Hierarchical buses map their members as KiCad does: vectors by position after reading the range ascending and up to the narrower bus, groups by member name; group members may be separated by commas and keep their markup (`I2C{SDA,SCL}`, `CTL{~{OE} WE}`); `D[3..3]` is not a bus; a junction joins buses that cross through it; sheet pins that share a bus wire with no label map through the pin KiCad picks to drive it, so `X[2..5]` beside `X[0..5]` joins its X2 to X0 instead of chaining X0, X2 and X4 into one net.
- PWR_FLAG and other power-output symbols no longer join nets by name: only a power symbol with a power-input pin names its net, as in KiCad. Boards whose PWR_FLAGs had an empty Value were collapsed into one net; a PWR_FLAG-only symbol still marks its net `has_pwr_flag`. (KH-403, KH-404)
- A net that a power symbol names `0` (the SPICE ground symbol, now named as KiCad names it) is ground in the schematic analysis: it no longer drew a missing-ground-pin CG-AUD finding or missing CC pull-down UC-003 findings. A connector pin or label named `0` stays a signal.
- Library symbols whose own name ends in `_<n>_<n>` (e.g. `Connector:Raspberry_Pi_2_3`) are no longer mistaken for sub-units; their placements get their pins and connect. A placed unit that has no pins of its own no longer borrows the other units' pins (it has only the common unit-0 pins, as in KiCad), and KiCad 10 body styles beyond the De Morgan pair use their own pins.
- KiCad 10 stacked pin numbers (`[1-5]`, `[6,7,9-11]`) expand to one pin per number, and KiCad 10 jumper symbols (`jumper_pin_groups`, `duplicate_pin_numbers_are_jumpers yes`) connect their linked pins.
- KiCad 5 schematics: quoted fields, sheet pins and library datasheets that contain `\"` or `\\` (a value `1.3"-128x64`, a Windows datasheet path) are read as KiCad reads them, and a wire whose header carries `width`/`style` tokens is kept.
- KiCad 5 schematics: a `sym-lib-table` without a cache resolves `nick:symbol` through the library named `nick` (not whichever table library defines the symbol last); `~` in a symbol's library id reads as a space; `$(KIPRJMOD)` library paths resolve like `${KIPRJMOD}`; the power-input pins of a `DEF … P` library symbol join by pin name even when visible. Placed symbols whose library the analyzer cannot load, and, in a project with no `sym-lib-table`, placed symbols whose cache copy differs from the copy in a `.pro` library (the cache copy is used, as KiCad 10's rescue step keeps it), are reported in `diagnostics` instead of falling back silently. (KH-662)
- Symbol fields that use KiCad text variables (`${MPN}`, `${REVISION}`, `${SHEETNAME}`, project `text_variables`, cross references such as `${U1:VALUE}`) are read with the variables resolved, as KiCad shows them; they were taken literally, so a value like `${MPN}` reached the BOM and the detectors as written. Pin and net functions (`${SHORT_NET_NAME(1)}`), page numbers (`${#}`) and `@{…}` arithmetic stay as written.
- A multi-unit part's line in `analyze_schematic`'s BOM takes each field from the lowest unit that sets it, as KiCad's netlist does (the lowest unit wins when units disagree); a blank first unit no longer leaves the part without a footprint or MPN.
- Symbols on a sheet marked 'exclude from BOM', 'do not populate' or 'exclude from board' (KiCad 9+) inherit those marks, through nested sheets, in the BOM, statistics and sourcing audits. A BOM line no longer mixes fitted and DNP parts.
- KiCad 10 projects with several top-level sheets are analysed as one schematic: every declared sheet is read, each with its own instance references, even when one of them has sub-sheets; a declared top-level sheet is no longer reported as a sub-sheet, and a project or directory input opens the declared root sheet (a missing declared file falls back to `<project>.kicad_sch`, as KiCad repairs it).
- KiCad 5 boards whose copper layers were renamed (`Top`/`Bottom`, `Front`/`Back`, …) are read the way KiCad maps them, by their position in the layer table, so their SMD pads, sides, tracks and zones are no longer lost; a layer's `hide` flag is no longer reported as its alias. CP-001 checks a pad against the zones on the copper side the pad is on, not its footprint's side.
- Tracks saved with a solder-mask opening (KiCad 9+ `(layers "F.Cu" "F.Mask")` form) keep their copper layer. Copper drawn as board graphics with a net (KiCad 8+ copper shapes) now connects pads in the `--full` graph, as in KiCad, and nets routed only by such shapes are no longer reported unrouted (RT-001).
- Custom pads connect through their drawn primitives, not only their anchor, in the `--full` graph; a circle anchor has the diameter of the pad size's x and a `rect` anchor is the size box, as in KiCad.
- KiCad 5 zone fills are read at their real width (the fill outline grown by half its minimum thickness, as KiCad loads a fill saved before 20250210 without `(filled_areas_thickness no)`); fill areas and copper-presence checks on those boards change.
- NPTH pads whose copper is larger than their hole (a mounting hole with a copper ring) carry copper, as in KiCad: in the `--full` graph such a pad with a net joins the copper it touches on its first copper layer, and copper-presence checks no longer treat a bare NPTH hole (hole as large as the pad) as copper. (KH-417)
- The recursive BOM (`bom_manager --recursive`) and the datasheet-URL sync follow KiCad 6 sub-sheets (`"Sheet file"`); they were skipped. All three BOM scripts see symbols that start with `(lib_name …)`. `bom_manager` reports each sheet instance's own reference and unit (repeated sheets, KiCad 6 root `symbol_instances` incl. their value and footprint, renamed roots); it listed the first instance only. It drops symbols under a sheet excluded from the BOM and marks symbols under a DNP sheet as DNP (KiCad 9+ sheet attributes, inherited by nested sheets), reads `~` as empty in files older than 20250318, and lists each schematic file once.
- Properties added to a KiCad 6 or 7 schematic (`edit_properties.py`, `sync_datasheet_urls.py`) are written with the bare `hide` those versions read; `(hide yes)` is used from format 20231120 (KiCad 8). Before, an insert made the file unloadable in KiCad 6/7.
- A sheet-local net named like a power symbol elsewhere (a local label `X` on one sheet and an `X` power symbol on another) is no longer treated as that power net; KiCad keeps them as two nets and only the power symbol's is a rail by name (a local net whose pins make it a supply is still a rail, above). (KH-678)
- Rail voltages come from the net's own name, not its sheet name, and only power and ground nets get a voltage from their name (a sheet called `3v3_buck` no longer puts 3.3 V on its switch and ground nets; USB data lines and `EN_5V`-style signals no longer get an entry in the rail map, `rail_voltages`; other voltage readers are unchanged). A name such as `SX1250.VREG` no longer reads as 1250 V.
- AM-001, OV-001, FT-001 and the sleep-current audit read the voltage of the exact net a pin sits on, so two instances of one sheet with different supplies are checked separately.
- A regulator on a hierarchical sheet net is no longer read as inverting because of a hyphen in the sheet UUID; an output named `V-` is negative. A regulator's part number and a trusted datasheet extraction give its reference voltage (new table entries: TPS63020, TPS82084/85), and the estimate's provenance names the reference it used. A regulator with no output estimate gives its output net the voltage in its sheet's name (`/5V_regulator/VOUT_SEN` is 5 V); its input, switch node and an IC's internal-regulator pin do not. (KH-675)
- A boost converter's input rail is no longer recorded as its output: the output is the rail at the top of its feedback divider. LM317-style adjustable regulators use their own output formula, Vref × (1 + R2/R1) with Vref across the OUT–ADJ resistor; with a potentiometer in the divider no output voltage is estimated, and the rail keeps the voltage in its name. `what_if --suggest-fixes` solves those dividers with the same formula.
- A differential pair's `esd_protection` lists only protection parts (TVS/ESD diodes and arrays, varistors) and `has_esd` requires one on each leg; transceivers, MCUs and hubs on both lines no longer count as protection.
- SPI chip-select conflicts count slave chip-select inputs only: the controller and a part's repeated pins are not a conflict, and nets such as `VSS` or `SSP1_SCK` are no longer read as chip selects. CAN termination is judged per bus: each CANH/CANL pair gets its own terminator (a placed DNP terminator is reported as the unfitted per-node option, not as missing), and protocol checks report one result per bus with the bus nets named (TX/RX nets get none; a bus seen only as a CAN differential pair is still checked). An I2C line whose rise time exceeds the Standard-mode limit has no `max_speed_mode` and a `rise_time_warning`, instead of reporting Standard.
- The I2C VOL check uses the pull-up's lower bound (VDD − 0.4 V)/3 mA with parallel pull-ups combined; it no longer warns on every standard pull-up (`max_for_vol` is now `min_for_vol`).
- Missing-unit warnings use the library's unit count, so a missing last unit (usually the power unit) is reported; each record carries `type` and `severity`, and missing units with power-input, input or bidirectional pins add `missing_power_pin` (error), `missing_input_pin` and `missing_bidi_pin` records as KiCad's ERC does. Unannotated references (`U?`) are not grouped.
- Current-sense records for one shunt with several candidate ICs come in reference order, the same under every hash seed (KH-669).
- High-pass RC filters report the capacitor's far node as input and the R–C node as output (they reported ground as the output, so SPICE skipped every high-pass bench); capacitors from different sources onto one resistor are separate filters, not "parallel".
- USB design observations count every net an ESD array protects, not only the first.
- ADC detections list their anti-aliasing filters, matched by the R–C junction on each input channel (the cross-reference never matched).
- Clock-distribution records for an active oscillator carry its frequency in `frequency_hz` and the summary.
- Non-inverting op-amp stages are recognised (gain 1 + Rf/Rg, the ground leg recorded as `input_resistor`); they were reported as transimpedance or buffer stages with no gain. A resistor from the inverting input to a power rail is a bias, not the gain leg. A stage whose gain network holds a potentiometer or trimmer, or another resistor beside Rf or the gain leg, keeps its configuration but carries no `gain`/`gain_dB` (the gain is adjustable). Parallel feedback and input resistors and feedback capacitors count as one equivalent, with every member in `parallel_refs`.
- LR-001 and the LED audit take the resistor in the LED's own current path (high or low side), recognise resistor networks and transistor drivers, sum forward voltage along an LED string, and no longer report a missing resistor when one leads to a transistor, IC or network; a diode from a rescue library whose project name contains "LED" is no longer typed as an LED. The LED audit no longer names an IC on the supply rail or ground as the LED's driver, nor ground as its supply (KH-672, KH-699).
- FS-001 asks for compensation only on regulators with a compensation pin and never prescribes a capacitor on a feedback node, and adjustable linear regulators are not told their divider is too low; VM-001 exempts only a compatible regulator enable pin, and an IC with a supply on an ignored rail has no VM-001 domain (its other supply no longer stands in); a PS-001 enable cycle is reported once.
- USB-PD controllers are not told their CC pins lack resistors they provide internally, and CC pull-ups are recognised as source Rp (56k/22k/10k to 5 V, 36k/12k/4.7k to 3.3 V; a pull-down other than 5.1 kΩ is `unexpected_value`, not a source); Ethernet jacks with integrated magnetics count as magnetics.
- Single-supply op-amp benches are biased at mid-supply and negative rails are read (`-12V`, `NEG15V`, `-3V3`; a negative rail named without a voltage, such as `VEE`, is assumed at -VCC and the result's `model_note` says so), so working amplifiers no longer warn of near-zero gain. A bench whose supply is below the part model's minimum does not pass: it warns when the rails come from voltages in their net names and reports `info` when the supply was assumed, with the supply and the minimum in `model_note`; a reference input on a ground net other than the bench ground (GNDA) moved to mid-supply is named there too (KH-442).
- The RT6150A/B buck-boost's reference voltage is 0.5 V (its datasheet), not the 0.6 V of the `RT6` family default, so its estimated output voltage and the regulator output-voltage checks no longer report a mismatch on a correct divider.
- SPICE half-bridge benches power the low-side switch through the load (they never conducted, so every bench was skipped) and hold a P-channel high side off with its source at the supply; a P-channel low side (a power mux, not a half bridge) is skipped. P-channel switch benches measure their on-state current (the off-state current was read, giving a false "very low on-state current" warning). Potentiometers, thermistors, fuses and other passives whose designator starts with another SPICE element letter (`VR1`, `TH1`, `F1`) are simulated as resistors, capacitors or inductors, not as sources or other SPICE elements.
- LC benches no longer warn about a Q factor that is the bench's own assumed inductor ESR; the crystal bench measures series and load resonance and reports them as `info` (KH-611, KH-612).
- A transistor bench on a supply that reads 0 V is skipped with a reason instead of hanging the simulator (KH-676).
- VM-001 no longer reports a domain crossing on a USB data line or a `D+`/`D-` pair (`USB_D+`, `LsD+`/`LsD-`, `TD+`/`TD-`; USB data lines swing at most 3.6 V whatever the device supply); a net that only ends in `D+` or `D-`, such as `HOLD-` or `SPEED-`, is still checked. A regulator's power-good output (`PG`, `PGOOD`, `PWRGD`, `nPG`) and an active-low `nSHDN` input are compatible endpoints like `EN`.
- FS-001 no longer reports a low divider impedance on the LM1084, LM1085, LT1117, LT317A, LM117, LM217, LD1085 and LD1086 minimum-load adjustable regulators.
- A regulator output on a sheet whose name carries two voltages (`12V_to_5V`) no longer takes the first one as its voltage.
- A DNP CAN terminator's observation names the part's own value instead of a fixed 120 Ω; a what_if change to a member of a parallel group or series chain writes the arm's new equivalent value, not the old group label.
- SPICE: an RC bench is judged against 1/(2πRC) of its own parts, so sub-hertz filters no longer warn about the analyzer's 0.01 Hz rounding; a PNP transistor bench is labelled PNP and warns "not measured" instead of reporting a VBE(on) and collector current it never reached; current sense without an expected current, a snubber without a time constant and an RF link budget built from heuristic per-role gains report `info`, not `pass`; a regulator bench reports `info` when its Vref comes from a symbol whose value names another part, or when the divider's top resistor is not on the output rail.
- KO-001 no longer reports footprints or vias inside a rule area that allows them (`allowed` was read as prohibited).
- Custom `.kicad_dru` rules check maximum bounds, plated pad holes and annuli, custom `via_diameter` rules are checked against their minimum and maximum, honour their layer and `(severity ignore)`, read `mil`/`in` units, and a custom minimum outranks the board minimum as in KiCad (KH-427).
- Touching courtyards are not an overlap (KiCad's 0.005 mm allowance), thin crossings are no longer missed by the overlap sample, and an open courtyard outline is reported in `diagnostics` instead of judged by its bounding box.
- Thermal-pad via counts include only vias on the pad's net inside the pad's real outline, with exposure judged on the pad's open side; via-in-pad checks a footprint's signal pads even when it has a thermal pad (KH-710).
- The `--full` copper graph joins pads that share a reference and number only when their copper touches or the footprint marks them as jumpers (`duplicate_pad_numbers_are_jumpers`, `jumper_pad_groups`), and joins overlapping pads of different footprints, as KiCad does; a repeated pad is listed as `REF:N#k` in `connectivity_graph`.
- EMC holds USB pairs to the full-speed skew budget unless the part is known to be high-speed (a USB 3 part's D+/D- pair is held to the high-speed budget, its SuperSpeed TX/RX lanes to the USB 3 one), and the IO-001 fallback and the test plan read the PCB's connector pad nets and every net an ESD array protects (fuses, reverse-polarity diodes and DNP parts do not count as I/O protection).
- PDN impedance adds capacitor and regulator branches as complex impedances, so anti-resonance peaks are no longer understated (EMC PD-001/PD-004 and the schematic `pdn_impedance` now agree on the combination); trace inductance uses the free-space phase velocity; a rail's plane capacitance comes only from its own zone copper facing a ground zone across a thin dielectric, not from the whole board; PD-004 names the downstream regulator with the largest transient, and a rail's decoupling capacitors join the EMC power tree.
- EF-001/EF-002 judge a switching regulator's input filter from the inductor and capacitors on its own input rail instead of the first LC filter on the board; a filter whose cutoff is at or above the switching frequency is not reported.
- Net classes in `design_analysis.net_classification` match keywords on name tokens. Keywords of three or more letters still match anywhere inside a token (`CLKOUT`, `SSTXP`); a two-letter keyword (`TX`, `RX`, `EN`, `CS`, `SS`, `CE`) counts only as a whole token or at its start or end, also before an active-low `B`/`N`, so `VBUS_SENSE` is no longer a control net and `ASSERT` no longer a chip select. A supply-stem token (`VCCINT`, `VCCADC`) matches no keyword except as that rail's enable (`VCCOEN`), so `VCCINT` is no longer an interrupt net. A net still left as a plain signal is power when every non-passive IC pin on it is a `power_in` supply input by name (VCC/VDD stems, `V+`, `VIN`, `IN`, `VBAT`, ...; never GND, `0V`, LX/SW, VCAP or VREF pins, a `VIN-` return, or the `VS` of a driver that has a `VB` pin). (KH-750)
- A failing `fab_release_gate.py` routing check names the unrouted nets in its details (`unrouted_nets`, taken from the PCB's RT-001 findings, so none when the project sets `unconnected_items` to ignore); the list was always empty.
- Datasheet sync fetches a part used on several BOM rows once and records every reference (other fields from the first row that has them; the MPN is matched strictly when any row has it as a property), keeps progress messages off stdout, prints JSON for every `--json` run (including one with nothing to do or one that stops on an error), and reports errors such as a refused symlinked `datasheets/` folder or a missing analyzer JSON instead of exiting silently or with a traceback. A distributor listing with null fields is a failed part, not a crash (KH-616).
- Datasheet decoupling checks no longer read the X5R/X7R digit, "max" or a pad size as a capacitor count; they read "2 x 10uF", "22uFx2" and the Greek mu ("10μF"). Input and output capacitor recommendations are checked on the pins of their role (a power pin marked `passive` or with no direction takes its role from its function or name), and a capacitor counts only when its other end is on ground (a ground-named net or one of the IC's own ground pins), so a capacitor returned through a series resistor or placed rail-to-rail is not counted. (KH-620)
- Datasheet pin-voltage checks on v1.4 extractions check every number of a grouped pin record (only the first was checked), use a pin's own recommended limit before its power domain's, and give a 5 V-tolerant pin only its own limits: without them it gets no check instead of the domain's supply limit. (KH-621)
- The page selector keeps the last page (package and ordering information) when it caps the page list, and `validate_sanity_vector.py --help` works without PyYAML.
- The datasheet schemas `base`, `pinout` and `extraction` carry a version, so the capability record lists them. Regulator extractions may say `ceramic` for a generic ceramic output capacitor (regulator schema 0.4). The extraction prompts ask only for shapes the schemas accept: pin types from the KiCad ERC vocabulary, alternate functions as objects, MSL and compliance as objects, and `"pinout": []` in the base task (KH-330, KH-633).
- Lifecycle audit: temperature ranges parse negative maxima, decimal and Unicode-minus bounds; the cold-side shortfall is positive like the hot side; lead times in days round up to whole weeks, so 90 days crosses the 12-week threshold; a blank-padded status label counts as no status (KH-579, KH-602).
- Lifecycle audit finds the project's datasheet extractions from the analysis JSON's source files (an `analysis/<run>/schematic.json` input used to look beside itself) and reads the temperature rating of current extractions (the ambient operating range, never the junction range); a malformed extraction is skipped with a warning instead of a traceback, and `analyze_schematic.py --lifecycle` no longer crashes on one. Temperature strings with the bounds reversed are read in order, a Fahrenheit range is not read as Celsius, and fractional lead weeks round up (KH-578).
- `build_review_plan.py` points the design_context task at the current run's `schematic.json` (from `analysis/manifest.json`, confined to a run folder inside `analysis/`) instead of a flat `analysis/schematic.json` that a run layout does not have, and writes `--output` in one step. The Deep Review gate reads an unreadable manifest as a flat layout instead of crashing (KH-783).
- `check_report_sections.py` keeps the required sections of an analyzer whose JSON file is present but unreadable or not an object, with one stderr `Warning:`, instead of treating that analyzer as never run (KH-585).
- `what_if --spice` simulates the changed subcircuit with the patched values (it used to simulate nothing, or the original circuit), and `--emc` previews EMC on the patched design: the export now carries the new value in a component's numeric `parsed_value`, which EMC's input-filter check reads. `what_if --output` replaces each patched finding in place, so other findings sharing its `detection_id` (one per rail for decoupling) are kept; `changes[].before` is filled in for scalar `parsed_value` and when no subcircuit is affected (KH-571).
- `what_if` tolerance corners cover every recalculable field, including one whose nominal value did not change (`R49=1k±5%` on a 1k part used to report no spread); `--suggest-fixes` sizes both crystal load caps together (it changed one and reported 9.43 pF for a 12 pF target); a log sweep with a bound at or below zero exits 2 with a message instead of a traceback; a patched detection recomputes its time constant, crystal load-cap error and status, and regulator `power_dissipation` with the new value, while text fields stay as analysed. `--emc` `improved`/`worsened` rows name their finding (`detail`); `--output` sets `parsed_value` even when the analysis had none, and reads and writes UTF-8, the export written atomically. `references/what-if.md`: an opamp `--fix` target is linear gain (20 dB is `--target 10`) (KH-571, KH-585, KH-637).
- Gerber completeness counts the inner copper layers a job file implies (its layer count, when the job lists both outer copper sides), reads KiCad 9.0.0-9.0.4 job files' inner-layer numbering correctly (a listed file that is present names its own layer; those versions wrote `In1.Cu` as `L5`, so complete sets were reported missing `In4.Cu`/`In6.Cu`), and warns when an inner copper layer is missing. A bare `.g<n>` inner-layer file from KiCad 8 or older is numbered from its layer id (`.g2` = `In1.Cu`) (KH-784).
- The Gerber reader registers pad components (KiCad writes `%TO.P` with the reference and no `%TO.C` on pads), decodes `\uXXXX` escapes in object attributes as KiCad does, reads attributes written as `G04 #@!` structured comments (KiCad 5.1, or X2 off), counts every aperture shape (rotated and custom pads) in aperture-function totals, clears the aperture function on `%TD.AperFunction*%`, and ignores empty net names (`%TO.N,*%`) (KH-785).
- Gerber-format drill files (`-drl.gbr`), `.xln`/`.nc` drill files and Excellon route-mode slots are counted as drills (a slot is one hole, as in KiCad's drill report); the reference designators a Gerber drill file carries stay out of `component_analysis`, and a directory or dangling link named `*.drl` is skipped with a diagnostic instead of crashing the analyzer (KH-786, KH-592, KH-585).
- `--help` and `--schema` descriptions now match the values the analyzers accept and the fields they emit: `summarize_findings.py --confidence` and `--evidence-source` list exactly the accepted values (the help named `simulation`, `user_config` and `lookup`, which are rejected), `board_thickness_mm` is described as the thickness used by the current-capacity check (1.6 when the board gives none, present only with current-capacity findings), `via_analysis` lists `via_in_pad` and `fanout_patterns`, and the thermal `skipped` reason lists `no_operating_current`; help text no longer cites spec sections or phases, `simulate_subcircuits --pcb` says parasitics apply to RC-filter testbenches, and the malformed-sidecar warning drops its issue tag (KH-659, KH-847, KH-848).
- Reports, review files and SPICE artefacts are read and written as UTF-8 on every platform; a non-UTF-8 locale (Windows cp1252) no longer crashes or mis-decodes them (KH-849).
- The Action's `has-critical` and `findings-count` count voltage-derating findings again (they had been read from a retired key). (KH-814)
- `--schema` declares `fix_params` on findings and five PCB keys the analyzer already emitted (`layer_transitions`, `dimensions`, `groups`, `thermal_pad_scan`, `copper_presence_summary`). (KH-821, KH-854)
- `analysis/manifest.json` is written with the usual umask-based mode (an existing manifest keeps its mode) instead of owner-only; an existing owner-only (0600) manifest is rewritten with that mode. (KH-791)
- A ferrite bead value written as impedance with a rated current or test frequency (`600R/200mA`, `220Ω/100MHz`) is no longer read as a resistance, so it no longer appears as a 600 H inductor in an LC filter. (KH-850)
- `summarize_findings.py`, `diff_analysis.py`, `what_if.py` and `lifecycle_audit.py` read a reviewed copy in `analysis/merged/` only while it still equals the current raw output once its `llm_*` fields are stripped; a stale copy is reported and the raw file is read.
- PCB `--schema` declares `decoupling_placement` as a list and the `decoupling_proximity`, `switching_loop_areas` and `return_path_continuity` lists the analyzer already emitted.
- The Gerber `zip_archives` schema text lists the keys the scan writes (`modified`, `vs_loose_files`, `age_delta_hours`, `error`) and no longer names a `staleness_warning` it never emits.
- `analyze_gerbers.py --analysis-dir` and `analyze_thermal.py --analysis-dir` help names the file written (`gerber.json`, `thermal.json`) and says it goes into the current run.
- `fetch_datasheet_digikey.py`, `_mouser.py`, `_lcsc.py` and `_element14.py` `--search` refuse a hit that is another part (exit 2, naming the closest result) instead of downloading its datasheet; a family match and the distributor's own part number are accepted, and the PDF is verified against the part asked for.
- SPICE model metadata (such as the op-amp `model_source`) is echoed one word per value, so a part value like `LM358 gain_1k=20` can no longer add or overwrite a measured result.
- The GitHub Action's `severity` input now filters the EMC and thermal rows of the Findings table and the findings count too; `critical` no longer keeps their warning rows.
- The GitHub Action's PR comment lists PCB footprint changes (added, removed, modified) and shows the "...and N more" count even when none of the changed items could be listed.
- The Deep Review gate no longer verifies a quote that starts or ends inside a comma-grouped number: "500 mA" against "1,500 mA" is quarantined.
- The Deep Review gate records a finding that cites a computation as `evidence_checked: partial`, since it checks that the script exists but never runs it; `full` now means every source was checked.
- The Deep Review gate quarantines a pin citation that names a pin its component does not have (`U3.99`) or that is not `REF.PIN` (`U3`); a pin number or name from the analyzer JSON passes.
- A suppression that names a net matches it on the root sheet too (`/NAME`).
- A regulator's fixed output voltage is read from a part-name suffix only where it is unambiguous: package names (`_SOT-23`, `SOT-89`, `QFN-48`) are ignored, a two-digit suffix is a decimal (`-33` is 3.3 V) of at least 0.5 V (`LC78_03-05` gives none), and suffixes that are also common supply voltages (`-05`, `-09`, `-10`, `-12`, `-15`, `-24`, `-48`) give no estimate, since KiCad's own library reads them both ways (`AP7361C-12E` is 1.2 V, `LM1085-12` is 12 V). A regulator whose symbol or value names a shorter part family than its MPN (`RT6` against `RT6150`) takes the reference voltage of the longer part number. A part without an estimate falls back to its reference-voltage table entry or its feedback divider; estimates are removed or corrected, none are added, and the thermal, EMC and SPICE results that used them follow.
- Every script writes UTF-8 to a stream whose encoding is not UTF-8 (a Windows pipe under cp1252, or a non-UTF-8 locale elsewhere). Under the default cp1252 code page `summarize_findings.py --help` crashed on its `→`, and other scripts' help and messages reached UTF-8 readers as cp1252 bytes (an em dash as `0x97`).
- On Windows, the files a script writes end their lines with LF, as on Linux and macOS: JSON, text, manifests, the SPICE model cache and the reports a script writes itself (`--output`, `--analysis-dir`) no longer come out CRLF, and a schematic that `edit_properties.py` or `sync_datasheet_urls.py` rewrites keeps KiCad's LF line endings. CSV rows keep CRLF on every platform (the `csv` module default), and output redirected from stdout on Windows is CRLF.
- On Windows, a directory named like a Gerber layer (`b.GL3`) is reported as a directory, as on Linux, instead of as a permission error, and a directory named like a drill file (`g.drl`) gets one diagnostic instead of two (Windows matches `*.drl` and `*.DRL` to the same name).
- The Deep Review gate asks `pdftotext` for UTF-8 text. xpdf's `pdftotext` (some Windows installs) writes Latin-1 by default, so quotes with `µ`, `Ω` or `±` failed to verify there. A cited page past the end of the PDF is reported as such with xpdf too (it exits 0 with no output, where poppler exits 99).
- IB-DET counts a power rail as isolated only when its name has `ISO` or a whole `_B` / `_SEC` token (`3.3V_B`, `VCC_B2`, `5V_SEC_OUT`). Rails like `V_BAT`, `MIC_BIAS`, `PWR_BUTTON` or `/line_buffer/VCC` no longer report an isolation barrier on a board with several ground domains and no isolation part. (KH-944)
- Rail-source (RS-001) and power-pin (PP-001) audits treat a net tie as one conductor: a rail fed through a net tie is sourced, and a pin tied to ground is a ground pin. Net names stay as KiCad gives them, and two net ties that share a reference (`NT?`) join nothing.
- A `.kicad_dru` that KiCad refuses (no leading version statement, an unknown severity or top-level form, a rule without a name, a length bound without a unit; unbalanced parentheses are not detected yet) applies none of its rules, as in KiCad, and lists none of its conditional rules as skipped; `project_settings.custom_rules_error` gives KiCad's message. A comment on the first or last line no longer drops the file.
- On KiCad 10 boards a net named only on a copper graphic keeps its name and id.
- PCB ground domains no longer count a net KiCad names after a pin (`unconnected-(U1-GND-Pad3)`, `Net-(U1-GND)`); a 0 V or battery-negative net is a ground domain, other GND-, VSS- or GROUND-named nets (`AGND_CODEC`, `PGND2`) stay ones, and `COM` counts only when it is a known power rail (from the `--schematic` analysis or `--power-rails`). EMC GP-005 lists the domain names (it listed `?`), and its count, the risk score and the ground-plane summary follow.
- A datasheet URL whose host is not ASCII (`http://faß.example.com/`) is refused instead of being handed to the transports, which disagree on how to resolve it; an ASCII `xn--` host and non-ASCII characters in the path still download.
- A datasheet download no longer reads the body of a redirect response, so the size cap holds across redirects and a server cannot make the download stream data it will not keep.
- A datasheet manifest, extraction cache or Deep Review input nested deeply enough to overflow the JSON parser is reported as unreadable (a cache miss, a named `manifest.json` error, or the gate's exit 2) instead of ending the run with a traceback.
- A cached datasheet extraction with a null pin or spec entry, or a quoted or boolean number where a spec value or page is expected, is ignored as a whole (a cache miss) instead of crashing the schematic analyzer or replacing the datasheet verification with an error; a null pin no longer breaks the pin-function and regulator lookups, and an extraction whose `extraction` block is not an object no longer fails the quality check.
- A configuration file that is not UTF-8 or is nested too deeply, a suppression whose `components` or `nets` holds a non-string pattern, and `"project": null` are each warned about and skipped instead of ending the run with a traceback; the suppression is dropped whole, never narrowed to match every finding of the rule.
- A `.kicad_dru` rule whose severity, constraint type or layer is written as a nested list, such as `(severity (error))`, is refused as KiCad refuses it (no custom rule applies, `custom_rules_error` says why) instead of ending `analyze_pcb.py` with a traceback.
- `summarize_findings.py` skips an analysis output, `deep_review.json` or findings list that is unreadable or not the expected JSON shape, or nested too deeply, with a `Warning:` on stderr, and stops with a named error for a manifest that is not an object or has a non-integer version; `export_issues.py` names a file that is not UTF-8 or whose root is not an object. Each was a traceback before.
- Deep Review gate: a finding that cites a pin the analyzer JSON cannot check (a part listed without pins, a PCB-only footprint with a pad on no net, or a pin name on a part listed by number only) is now `evidence_checked: partial` instead of `full`, so more findings may be `partial`. `--datasheets-dir` defaults to `<project-dir>/datasheets` instead of `datasheets` under the current directory; an explicit path keeps its current-directory meaning. The sign of an exponent now counts in quote matching, so `1e-3` no longer verifies against `1e3`.
- Fab release gate: an open board outline now fails the gate, and a missing (or empty) drill file fails it when the PCB has vias or drilled pads (it warns when the PCB analysis carries no hole counts; a board without holes is unaffected). A board at the standard fab tier with DFM error or warning findings (for example via-in-pad, board-edge via, tombstoning or silkscreen-overlap warnings) now gets a WARN instead of a PASS, and `--strict` makes that a FAIL as its help already says. A thermal run that could not score the board is a SKIP instead of "Thermal score None/100" passing. Suppressed findings no longer count as blockers, warnings or findings in `audience_summary`, and the manager text view keeps showing a stage as not ready when its blocker sits outside the `--stage` filter.
- The GitHub Action no longer fails its status for EMC or thermal errors the project suppressed, the PR comment shows how many findings were suppressed in its summary bar, and the verified count in that bar includes the thermal check.
- `edit_properties.py` and `sync_datasheet_urls.py` look for the lock file KiCad really writes (`~name.kicad_sch.lck`), so the warning that the schematic is open in KiCad now appears; they looked for `name.kicad_sch.lck`, which KiCad never creates.
- A distributor's answer (LCSC, DigiKey, element14, Mouser) now gives a SPICE model only when its part number is the one requested, ignoring case, spaces and `-_/,()`; before, LCSC and DigiKey accepted any part sharing the first six characters, so `OPA2335` could take the numbers of `OPA2333AIDR`, and element14 and Mouser checked nothing. A Value such as `LM358`, where the distributor's first hit is `LM358DR`, no longer gets a distributor model and falls to the later tiers or the ideal model. Models cached before are kept.
- OV-001 compares only supply pins with the datasheet's recommended supply range; an enable input tied to ground (the LM2596's ON/OFF) is no longer told to raise GND to 4.5 V.
- A sub-sheet whose file name uses a project text variable (for example `${BLOCK_DIR}/amp.kicad_sch` or `${PROJECTNAME}_sub.kicad_sch`) is read, and project and root discovery follow it, instead of the sheet being dropped without a message. Only the project's text variables and `${PROJECTNAME}` (once a project file is found) are expanded, as KiCad does; an unknown variable or an environment variable stays literal.
- A micro via is held to the micro-via diameter of its own net class (the first class by priority that sets one, else the Default class), as KiCad's DRC does, instead of the Default class's for the whole board.
- PCB DFM judges annular rings against the IPC class the design intent resolves (project config, fab notes or title block) instead of always Class 2.
- Negative regulator outputs use their magnitude where the physics does: the PDN target impedance (a −5 V rail no longer gets PD-001 errors from a negative target), a switching regulator's loss in the power-dissipation estimate and the thermal report, an LDO's dropout in the power budget and the dissipation estimate (−25 V to −15 V drops 10 V, not 40 V), what-if's recomputed dissipation, and capacitor DC-bias derating (including TH-001).
- A fixed-output regulator (voltage in its part number) whose output pin sits on a ground net no longer gets that ground as its output rail, so ground is no longer given the regulator's voltage in `rail_voltages` and its output capacitors are no longer looked for on ground.
- EMC PD-001 labels a transient current taken from the regulator's estimated output current `transient_source: "output_cap_proxy"` instead of `power_budget`: that estimate is sized from the output capacitance, not read from the power budget. The current and the finding are unchanged.
- On a PCB with no ground vias whose analysis lists its vias (`analyze_pcb --full`), RP-001 checks layer transitions when ground copper is filled on two or more layers, and VS-001 counts ground vias (zero) instead of every via; VS-001 is not reported when the board has neither a ground via nor ground fill.
- EMC CK-001 and DP-004 compute the share of a net routed on outer layers from track length, not segment count, so short fanout pieces on an outer layer no longer outweigh a long inner-layer run.
- EMC PD-001 and PD-002 stay `heuristic` under `--spice-enhanced`: the SPICE sweep uses package-estimated ESR and ESL, so a simulated result no longer claims `datasheet-backed` confidence.
- RP-002 on a board whose PCB analysis has plane gaps but no reference-plane coverage (zone fills unavailable) is recorded in `checks_run` as not run, with that reason, instead of as a check that ran and found nothing; a coverage list that is present but empty counts as measured.
- DP-005 measures pair lengths from `net_lengths`, which counts arcs, so an arc-routed pair is not reported as a length mismatch.
- `--compact` EMC output: `summary.active`, `summary.suppressed`, `summary.categories_checked`, `category_summary` and the stderr finding count describe the findings emitted, not the info findings `--compact` drops.
- Gerber analysis no longer counts a comment that mentions `D01` or `D03` as an operation, reports a `.drl` that holds no Excellon data instead of crediting it as the drill file (a BOM `.txt` that merely mentions a tool code is not taken for a drill file at all), ignores `._*` and `.git*` companion files when it picks the job, drill and archive files, and reports a job file whose `Path` or `FileFunction` is not text instead of stopping.
- An op-amp supply net named `+/-15V` is read as a +15 V / −15 V pair in both the legacy and the KiCad 6 and later spelling, and a negative supply pin that reads at or above the positive one is simulated single-supply with a note saying so.
- SP-FAIL and SP-WARN findings show a gain error in dB, not as a percent, and no longer describe a failed check as a convergence failure.
- The I2C VOL check reads the voltage of a supply pull-up rail that `rail_voltages` has no entry for from its name, as the pull-up voltage check beside it does, instead of skipping the rail; the two checks no longer disagree about it.

### Documentation

- Commands and workflows in the docs run as written: the distributor `sync_datasheets_*.py` CLIs take no `--recursive`, the opencode global config block no longer appends a second JSON object, the Action outputs table lists the five outputs `action.yml` declares and what `findings-count` and `has-critical` count, the Deep Review gate and diff commands use `<skill-path>`, `--output` / `--analysis-dir` precedence is documented per analyzer, the extraction steps start with the cached scout (with its `pdf_sha256`), the dead annotations-merge step is removed, and the DigiKey auth note describes the client-credentials flow. (KH-636, KH-329)
- The schematic guide's Zener check uses P = VZ × IZ and gives the series resistor's own dissipation, the anti-alias check uses f_max for alias rejection and f_min for passband loss, and battery current through a switching regulator is V_load × I_load / (V_battery × η). (KH-637)
- The net-tracing guide's pin rotation matches KiCad: a pin at (px, py) lands at (X − py, Y − px) at 90° and (X + py, Y + px) at 270°, its worked examples name the right pins, and it states how `(mirror x)` and `(mirror y)` change the result. (KH-637)
- The manual PCB fallback reads zone fills and the board outline correctly: the zone snippet selects by net name and layer (including KiCad 10's `(net "GND")` and KiCad 5 fills without a layer), and the outline section points at the shared reader with the rules for a hand-written one. (KH-637)
- The IPC-2221 trace-current tables in the PCB layout guide and the standards guide use 1 oz = 35 µm, give widths for 5, 10 and 20 A, point at the `CC-DET` finding's real field names, and state where TW-001's uncited width table is wider and that it stops at 9.0 mm. (KH-637)
- The drill guides decode Excellon by its declared format: units, `,LZ`/`,TZ` zero suppression and the `; FORMAT={i:d/...}` precision come from the header (trailing-zero-suppressed coordinates are padded on the right before dividing), with one hole shown in every KiCad drill format. The false claims that KiCad 6+ writes integer microns, that a decimal point means inches and that Y is always positive are gone, and the analyzer's own `LZ` misread is stated plainly. (KH-637)
- The datasheet extraction guide matches the helpers: the consumer example passes `project_dir` and checks `quality["trusted"]`, lists the four real helpers and their return keys, and drops the nonexistent `get_thermal_params`; quality is described, never a gate (a low-score or stale extraction comes back with `quality.trusted: false`); the v1.3 example uses the keys the helpers read (top-level `topology`, `features.has_pg`/`has_soft_start`, EN thresholds on the pin, `application_circuit`, `extraction_metadata`); only `regulator` is a typed category attribute; nothing re-extracts a stale entry automatically; `verify_v14_extraction` is not in the merge pipeline; the verifier's findings carry a `type` and no rule id; the SPICE row says only legacy `spice_specs` fields are read; plugin-version sunset milestones are gone. (KH-638)
- The datasheets skill labels its legacy references (the schema and rubric guides say they describe v1.3 caches and point at the v1.4 schemas and prompts), states the v1.4 score as 0–100 with its 20 / 25 / 25 / 30 % weights (the 30 % is awarded in full), says a legacy extraction with an old version is returned with `quality.trusted: false` rather than treated as unavailable, tells the extractor to record the **Max** dropout for `electrical_characteristics.dropout_mv`, and lists SPICE as a limited consumer (legacy `spice_specs` fields only). (KH-638)
- The datasheet cache-layout and consumer-API guides describe today's cache: the refresh recipe is the scout, `plan_extraction.py --use-cached-scout`, dispatch and `merge_results.py` sequence (a changed PDF makes the planner delete the previous task results; `--force` re-plans an unchanged PDF), `datasheets/manifest.json` is the distributor download manifest (its `pdfs` section is defined but not populated), `_families/` is reserved with no reader, detectors are described as reading staleness only in the regulator detector, the dict helpers return stale facts with `quality.trusted: false`, and the helper examples pass `project_dir`, show the `quality` key and use `"info"`; the detector section names `ctx.project_dir` and `ctx.cache_dir` instead of the nonexistent `ctx.extract_dir`. (KH-638)
- The base extraction prompt no longer tells the extractor that `compliance` or `pin_relationships` may be null (both are arrays in the schema) and drops its stale "For 3a" clause, and the datasheet verification guide says a v2 extraction is checked for pin voltage limits only and reports `extraction_not_verifiable` for the required-external and decoupling checks, that the verifier reads only the schematic folder's own `datasheets/extracted/`, and that the decoupling check selects supply pins by role and counts only capacitors returned to ground. (KH-638, KH-633)
- The EMC docs use the analyzer's names and score: findings are `error` / `warning` / `info`, the score is `100 - sum(severity weight × confidence weight, worst 3 per rule)` with weights error 12, warning 3, info 0 and heuristic findings at half, it can be fractional, the per-rule severity lines in the rule guide match the code (GP-001, IO-001, DP-002, SU-001 and SH-001 were wrong beyond the names), the README and per-net example scores are what the analyzer's own scoring gives for the findings shown (68.5 and 79), and USB pairs of unknown speed are described with the full-speed skew budget. (KH-639)
- The EMC docs list all 44 rules in 18 categories: the rule guide gains CK-004 (no ground pour near a crystal) and ML-001 (inductor magnetic leakage), the methodology guide gains Category 18 and the CK-004 note, the skill table and `llms.txt` say 44 rules in 18 categories, and the guides no longer list a clock stub-length check the analyzer does not have. (KH-639)
- The thermal rule table in the kicad skill uses the analyzer's severities (TS-001 and TS-002 `error`, TS-003 and TS-004 `warning`, TS-005 `info`, TP-001 `info`, TP-002 `warning`), the diff guide's EMC breaking rule matches the code (a new finding that normalizes to `error`, legacy CRITICAL or HIGH), and the report guide states how its CRITICAL / WARNING / SUGGESTION labels relate to the analyzer's `error` / `warning` / `info`. (KH-639)
- The two archived example reviews carry a banner saying they predate the current analyzer vocabulary, and the lines that describe analyzer output use `error` / `warning` / `info` (the EMC counts and per-category table still sum to 77 and 104, and the score note no longer reads 0 as low risk); the reports' own CRITICAL / WARNING / SUGGESTION labels are unchanged. (KH-639)
- SPICE parasitics are described as the one template that reads them: only the low-pass RC-filter testbench inserts the output net's trace resistance and via inductance, via resistance and coupling capacitance are extracted but not inserted, the example values are recomputed (1.2 mΩ, 28 fF), and the report is no longer said to compare against an ideal run (KH-640).
- The SPICE docs match the code on model sources and counts: the legacy structured-extraction tier is described as reading only `spice_specs` records (it finds nothing from the datasheets cache), the v1.4 typed lookup is no longer listed in the cascade, the part counts are 49 op-amps, 103 table parts, 24 crystal-driver entries and 17 subcircuit types, the `info` status is documented, and the SPICE testing section carries no status counts (KH-640).
- The kicad skill's `display_name` row covers escaped and sheet-qualified keys as well as unnamed-net hints, the Vref source list includes `datasheet`, routing completeness is described as proven only with `--full`, and the VP-001 row states its severity (warning when the pad's mask opening exposes the via or the via is untented, info when tented) (KH-675, KH-364).
- The BOM and distributor skills describe the current caching and retries: the DigiKey token cache location, the manifest staging file name, `bom_manager.py` reading KiCad 5 projects, and `--force` retrying only the failures recorded for that distributor while the others still try the part (KH-497, KH-501, KH-615).
- The kicad references and script docs describe today's behaviour: the bus section of the net-tracing guide documents the narrower-vector and by-name pairing and the `bus_member_mismatch` note (`ambiguous_bus_width` is gone), the file-formats guide names power nets from the hidden pin name before format 20230221 and from the Value after it, treats `(power local)` as sheet-local, and gives the layer ids per version (B.Cu 31 in KiCad 5-8, 2 in KiCad 9-10), routing completeness is described as proven only with `--full`, the GR-002 check is described as copper outside the board outline, `vref_source` lists `datasheet`, and the value tables (now one table in the scripts README, with the capacitor, farad and spaced µ rows) match `parse_value` (KH-364, KH-484, KH-564, KH-516, KH-517, KH-675).
- The `--schema` field descriptions say what each field holds, with no tracker ids or spec pointers: `subcircuits` is one IC neighbourhood per IC (not hierarchical sheets), `display_name` covers escaped keys and `Ref.PinName` hints, `hierarchy_context` is labelled as not produced, and the PCB sections that move into `findings[]` say so instead of "(when triggered)". `output-schema.md` is regenerated and its header says schema versions are separate from the plugin version. No type, required key or field order changed. (KH-641)
- The kicad docs name the JSON keys the analyzers emit: footprints carry `pad_nets`, `sheetname` and `sheetfile`; the envelope keys are `inputs`, `compat`, `assessments` and `diagnostics`; copper presence is read from the CP-001..CP-003 findings (CP-002 leaves out resistors, capacitors, inductors and ferrites) and `copper_presence_summary`, which lists the covered components by net; thermal pad vias are TV-001 findings; `hierarchy_context` is no longer listed. (KH-641)
- The docs stop promising behaviour the code does not have: `diff-base` adds schematic and PCB changes to the PR comment (EMC and SPICE are not re-run on the base); `--config PATH` replaces config discovery and a missing file warns on stderr and runs on defaults; `diff_threshold` accepts `all`, `minor`, `major` and `breaking`; the PCBWay via rows carry a note that they are not one recipe and were not re-checked; the exit-code line, file and rule counts, `--full` impedance estimate, `datasheet_url` JSON shape, Mouser delay, JLCPCB BOM columns and generic SPICE model scope match the code (KH-642).
- The script docstrings, `diff-analysis.md` and the Cursor rules state the Python 3.10 floor the code needs (they said 3.8+), so `export_issues.py --help` prints 3.10+; the Cursor rules also describe the CLI layout and point at VALIDATION.md for the corpus (KH-642).
- The contributor and architecture docs, the review README and design-context prompt, the net-tracing, scripts and SPICE model guides state facts without tracker ids, spec section numbers, commit hashes, refactor-round labels or plugin-version milestones, ARCHITECTURE.md calls its contracts frozen for the 3.x line, and the lookup-detector rows list all six rules (adds TJ-001).
- The Gerber, Deep Review and what-if docs match the code: GR-002 reports copper outside the board outline (not layer-extent alignment); the gate accepts a net by any of its three identities and finds the run folder portably; a missing datasheet is a line in the review text, not a `deep_review.json` finding; the reference table's line counts are current (KH-484).
- The datasheet and distributor docs, extraction schemas and prompts no longer carry phase labels, issue ids or future-release promises; they say what the code does today, and the install guide's pre-release examples use placeholders.
- The file-formats guide and the design-rule code comment say how conditional `.kicad_dru` rules are treated: listed as skipped, and an item is reported only when it breaks the rule whatever the condition, so such a rule can hide a violation but never add one.
- The schematic methodology and manual-parsing guides rank net names as KiCad does (global label, power symbol, local label, hierarchical label, sheet pin), rotate a pin before mirroring it, count a multi-unit part once against `statistics.total_components`, and say that KiCad 5 projects are read with their `.lib` libraries.
- The net-tracing guide finds a placed unit from its `(unit N)`, the schematic guide's worked tolerance example reads 5.25 V, and its datasheet walkthrough uses the current extraction layout (`base.pinout[].numbers`, per-pin and per-domain limits) and the sanitized cache file name.
- The PCB guides describe the output and limits as the code has them: `nets` maps id to name with `net_name_to_id` beside it and no `file` key, decoupling distance is pad to pad, zones join only copper inside the same saved fill, courtyard overlap uses the courtyard shapes, board thickness comes from `(general (thickness))`, and the manual arc-length helper measures arcs longer than a half turn.
- The Gerber methodology and manual guide say KiCad 5.1 and later write X2 aperture and object attributes (as `G04 #@!` comments with X2 off), follow KiCad's pad order (`TO.P`, then `TO.N`, no `TO.C`) in the manual state machine, and describe routed slots as one hole at the plunge point; the job-file link in the Gerber guide's contents works again.
- The report guide's schematic field table names detection-type keys and says how they map to detector strings, lists the fields the detectors emit (`estimated_vout`, `resonant_hz`, divider nets; feedback dividers are voltage-divider findings with `is_feedback`); the config reference says skipped suppressions warn on stderr; the diff guide says an item without an identity is matched by `finding_id` or content.
- The Deep Review guide says what the evidence gate checks and that a finding whose quotes could not be checked, or that cites a computation, is kept as `evidence_checked: partial`.
- The datasheets skill names its scout, plan, result and cache files by the sanitized MPN the scripts use (`LM317/NOPB` → `LM317_NOPB`), shows the scout-then-plan pipeline without the old page selector, and its op-amp example leaves an untabulated thermal resistance null.
- The BOM field catalog marks the names `bom_manager.py` does not read (`PN`, `Vendor Part Number`, other distributors), and the BOM skill says stock and `Validated` carry over only for the same part.
- How-it-works says which paths use the network (`--lifecycle`, SPICE model lookup without `--offline`) and that schematic points join only at KiCad's exact coordinates, with near misses listed in `diagnostics`; the contributor docs give the corpus as 5,857 projects.
- The SPICE integration guide gives the impedance formulas the analyzer uses (effective permittivity on outer layers) and KiCad's inferred default stackup, and the architecture guide says all twelve CLIs exit with `sys.exit(main())`.
- The architecture guide's module tables list every `kicad_core` module, `schematic/erc_pins.py` and `bom_fields.py`, give each module the imports it has (rows that said stdlib or omitted the core now name them), count the twelve names `sync.py` reads from a provider adapter, and say every CLI calls `utf8_stdio()` at start-up, which sets the output encoding to UTF-8 and nothing else.
- The PCB-then-EMC workflows in the kicad and emc skills and in `emc-precompliance.md` pass `--schematic` to `analyze_pcb.py`, which SW-003 needs to grade the pad loop; the PDN text describes the complex-admittance model and its SPICE AC sweep, and the standalone `analyze_emc.py` example uses the full script path.
- The power-rail methodology names the third detection method, rails recognised by their pins (`topology_rail_nets`), with its rule and limits (not in `statistics.power_rails`, no voltage read from the name, not seen by a PCB `--schematic` run), and the PCB methodology says which rail set the PCB analyzer uses: names plus `--power-rails`, else the schematic's `statistics.power_rails`, with pin-guarded signal names excluded.
- `how-it-works.md` and the README state what the analysis data and the corpus do and do not prove: findings should be checked against the analysis JSON (only Deep Review findings are cite-checked), the tool covers what its detectors recognise, misdetection produces wrong data as well as gaps, the corpus gate shows output stability rather than correctness, and KiCad 5 `.sch` files go through a separate legacy reader.
- The EMC rule pages give the thresholds and exemptions the checks apply: GP-001 counts only populated bridging capacitors, GP-002 fires from two copper layers, DC-002 and DC-003 state their distance reference, shared-net condition and skips, SW-002 is ≥ 25 mm², ES-001 and ES-002 measure from footprint centres, SU-001 needs a stackup, and the switching-frequency fallback order and the table to extend are named.
- The KiCad guides match the readers: the manual PCB parsing guide reads each pad and its net from the pad's own block (a pad without `(net ...)` is unconnected), local power symbols are described as joining only their own sheet, Gerber extents count only drawn and flashed points and the axis extremes an arc sweeps (moves are skipped), the suppression examples use rule ids the analyzers emit and the `nets` filter documents sheet-path and escaped-name matching, and Deep Review states that a cited page below 1 or past the end of the PDF quarantines the finding.
- The BOM cleanup commands remove only the downloaded datasheet PDFs and keep `datasheets/extracted/`, which holds extractions that cost a model run to rebuild. The datasheet and harmonic-screen docs use `<datasheets-skill-path>` and `<emc-skill-path>` instead of checkout-only paths and say how to map a plan's `skills/datasheets/` prefix. The typed-API example reads `facts.base.recommended_operating`, and the docs state the rest as the code does: a failed first merge writes only the plan state, the dict helpers read the legacy manifest index before the sanitized file name, `µF` is rejected by the unit enum, recommendation scoring is a deduction, the legacy key and its MD5 suffix, and the example quality score totals 8.3. The pinout prompt says OV-001 range-checks a supply pin's `power_domain` only for a `power_in` pin.
- The JLCPCB skill's BOM translation example says `translate_bom_pnp.py bom` writes the `LCSC Part #` column empty, even when the input BOM has one, so the user fills it before upload.
- CONTRIBUTING describes what CI's refactor-check and windows jobs run (the whole `tools/tests` suite against the pinned harness fixtures, plus the import, tag and install-smoke checks), and SECURITY.md lists 3.0.x as the supported release line.
- The SPICE guides give the op-amp gain measurement point as GBW / (100 x gain) clamped to 1-1000 Hz (a feedback-capacitor pole below it lowers the gain), show `Net-(U3-pin7)` sanitizing to `Net-_U3-pin7_`, and no longer list slew rate among the parameters the generated per-part model sets.

---

## v3.0.0 — 2026-11-03

**Theme: the v3 refactor — the same analyzers, CLIs and rule IDs on a restructured codebase: a stdlib-only shared core (`kicad_core/`), `schematic/` and `pcb/` packages with named pipeline phases, and one datasheet sync driver over four provider adapters. Output is unchanged except for the items under Changed. Python scripts that imported the analyzers' internals need the new import paths listed under Removed.**

### Changed

- Every analyzer envelope and the SPICE report carry a `diagnostics` list: one `{source, exception, message, effect}` record per guarded step that failed, `[]` when nothing degraded. These failures used to be swallowed silently; each one now also prints one `Warning:` line on stderr.
- EMC findings use the same key set and key order as every other analyzer's findings (`make_finding`); the duplicate `title` key is gone and its text is in `summary`. `finding_id` is unchanged. The same applies to `audience_summary.*.top_issues`.
- Findings of 40 detectors carry `schema_era: "v3.0"`: the 18 EMC categories (`emc_board_edge`, `emc_clock_routing`, `emc_crosstalk`, `emc_decoupling`, `emc_diff_pair`, `emc_emi_filter`, `emc_emission_estimate`, `emc_esd_path`, `emc_ground_plane`, `emc_inductor_leakage`, `emc_io_filtering`, `emc_pdn`, `emc_return_path`, `emc_shielding`, `emc_stackup`, `emc_switching_emc`, `emc_thermal_emc`, `emc_via_stitching`) and `analyze_usb_compliance`, `analyze_voltage_derating`, `audit_power_pin_dc_paths`, `audit_rail_sources`, `check_connector_current`, `check_critical_net_routing`, `check_cross_validation`, `check_decoupling_adequacy`, `check_diff_pair_quality`, `check_esd_coverage_gaps`, `check_plane_splits`, `check_return_path_enhanced`, `check_trace_width_power`, `check_via_stitching_density`, `detect_i2c_address_conflicts`, `detect_shorted_two_pin_components`, `format_version_gate`, `validate_can_bus`, `validate_i2c_bus`, `validate_power_sequencing`, `validate_spi_bus`, `validate_usb_bus`.
- `datasheet_verify`, `cross_verify.py` and `summarize_findings` use one severity vocabulary, `error` / `warning` / `info` (`summarize_findings` reports `high` as `error`). Legacy names (`CRITICAL`, `HIGH`, `MEDIUM`, ...) are still accepted on input.
- RS-001 no longer fires on a net whose only `power_in` pins are gate-driver bootstrap pins. (KH-454)
- PP-001 deduplicates on `(ref, pin_number, net_name)`, so a board with duplicate or unannotated references keeps every power pin. (KH-455)
- `.kicad-happy.json` `analysis.retention`, `diff_threshold` and `output_dir` are honoured; they were documented but never read. The `retention` default is 0 (keep every run), which is what every run already did. An invalid value prints a warning and falls back to the default.
- EMC and SPICE write their `analysis/` runs through the same code path as the kicad analyzers; their `--analysis-dir` stderr lines now use the same wording.
- SPICE simulations run inside their work directory and reference their files by bare name; the work directory and the simulator binaries (`NGSPICE_PATH`, `LTSPICE_PATH`, `XYCE_PATH` or a `PATH` hit) resolve to absolute paths. (KH-463)

### Added

- `skills/kicad/scripts/kicad_core/`, a stdlib-only shared core: `sexp`, `fields`, `values`, `classify`, `netnames`, `passives`, `parts`, `project`, `netquery`, `model`, `render`, `cli`, `diagnostics`. `output_io.py` sits beside it and owns the `analysis/` write paths.
- `skills/kicad/scripts/schematic/` and `skills/kicad/scripts/pcb/` packages hold the analyzers, each with named pipeline phases (`schematic.pipeline`, `pcb.pipeline`: read, run analyses, assemble the result). `analyze_schematic.py` and `analyze_pcb.py` are thin CLIs over them.
- `skills/datasheets/distributor_core/` (inputs, manifest, download, verify, and the one `sync` driver) and a `provider_<p>.py` adapter for each of DigiKey, Mouser, LCSC and element14. The eight sync and fetch CLIs keep their names and flags.
- `tools/check_refactor.py`, the refactor checker run in CI: import direction, the literal `detector`/`rule_id`/`schema_era` tag scan, an install smoke from an unrelated directory, determinism, and JSON and text output oracles.
- `ARCHITECTURE.md`: frozen contracts, dependency rules and module ownership.
- `simulate_subcircuits.py --model-cache-dir DIR` keeps cached SPICE part models under `DIR/spice/models/` instead of beside the schematic the analysis JSON names (`file` or `inputs.source_files[0]`), and `--offline` resolves part models from the project cache and the built-in lookup table only, with no distributor or datasheet queries.

### Fixed

- EMC SPICE testbenches run inside their temporary work directory with bare filenames, so a `TMPDIR` containing a space no longer silently skips every EMC SPICE measurement. (KH-472)
- `lifecycle_audit.py` gives a usage error (exit 2), not a traceback, when its input is missing, a directory or not JSON. (KH-464)
- `analyze_gerbers.py` exits 2 with a usage error on a nonexistent directory, instead of a clean report with exit 0. (KH-466)
- Monte-Carlo SPICE trials print each model fallback once instead of once per trial; a fallback seen only in a trial is now also recorded in `diagnostics`. (KH-475)
- The SPICE model cache no longer falls back to one machine-wide temp directory: by default it is `spice/models/` beside the schematic the analysis JSON names (`file` or `inputs.source_files[0]`), only an analysis that names no source file caches under its run's workdir, and the manifest is written atomically, so parallel runs can no longer read a half-written manifest or serve another project's model. (KH-477)
- `run_distributed_pdn_spice` renders its `.meas` lines (it never produced a result before) and removes its temp directory. (KH-478)
- An `analysis/manifest.json` run id or output name can no longer point a write, copy or delete outside the analysis directory; such an entry prints a warning and is ignored.
- The schematic CLI skips a recursive or empty sub-sheet with a diagnostic, and the schematic and PCB CLIs give a usage error for an empty root input and resolve a KiCad 5 `.pro` input to its sibling schematic or board.
- A wrong-typed `.kicad-happy.json` key prints a warning and uses its default, and a string `components` or `nets` suppression is read as one pattern instead of matching every component.
- A read-only current directory no longer fails a run, and `--text` output survives a stdout that cannot encode UTF-8.
- `what_if` recomputes a regulator's `estimated_vout` after a feedback-resistor change, and an impossible `--fix` target now exits 1 with one message; this is a behaviour change, it used to print a header and exit 0.
- `analyze_thermal`, `cross_analysis` and `analyze_emc` give a usage error when their schematic and PCB inputs are swapped or are not analyzer envelopes.
- `analyze_emc --severity` filters correctly; `high` used to return no findings.
- Datasheet downloads never delete an existing PDF, and an outage, a rate limit (429) or an auth failure (401/403) is stored as `error` and retried on the next sync instead of being recorded as `not_found`.
- `bom_manager` reads CSVs that start with a byte-order mark, `edit_properties` keeps backslashes in values, and `translate_bom_pnp` reads cp1252 files and refuses `.xlsx` input.
- SPICE testbenches are written as UTF-8, and simulator logs are read as UTF-8 with replacement, so a non-ASCII part value or a UTF-16 LTspice log no longer crashes a run.
- The GitHub Action report reads the keys the analyzers emit (DFM tier, board dimensions, divider and filter rows), and its `diff-base` run extracts the base revision's sub-sheets and project config instead of only the root schematic.
- `gen_output_schema_md.py --help` no longer rewrites `output-schema.md`.
- KH-454 and KH-455 (see Changed) were found while adjudicating the v2.3.2 corpus gate.
- `capability_mode.json` `schema_versions` is filled in regardless of the current directory; it was `{}` when an analyzer ran from outside the repository root.
- The `emc_formulas.trace_resistance_ohm` equation comment was re-numbered from `EQ-042`, which another formula already used, to `EQ-108`. (KH-445)
- Two refactor regressions were caught in review before any release and are listed for completeness: a non-dict `analysis` value in `.kicad-happy.json` made the schematic CLI exit 1, and PP-001 lost its last-wins handling of duplicate references.

### Removed

Python import paths only; every CLI and flag from 2.3.2 still exists (output changes are under Changed, the two new SPICE flags under Added). A script that imported one of these names imports it from the new owner. Private (`_name`) helpers moved with the public names of the same module.

| Removed | New owner |
|---|---|
| `kicad_utils`: `classify_component`, `classify_connector`, `classify_ic_function`, `classify_jumper_default_state` | `kicad_core.classify` |
| `kicad_utils`: `DIGIKEY_FIELD_ALIASES`, `MPN_FIELD_ALIASES`, `MPN_FIELD_ALIASES_GENERIC`, `MPN_FIELD_ALIASES_PRIMARY`, `get_mpn_property`, `get_property_ci`, `normalize_field_name`, `pick_field`, `pick_mpn` | `kicad_core.fields` |
| `kicad_utils`: `USB_DATA_NET_MARKERS`, `is_ground_name`, `is_power_net_name`, `is_usb_data_net_name`, `parse_voltage_from_net_name` | `kicad_core.netnames` |
| `kicad_utils`: `build_net_id_map`, `get_two_pin_nets` | `kicad_core.netquery` |
| `kicad_utils`: `lookup_regulator_vref`, `lookup_switching_freq`, `match_known_switching` | `kicad_core.parts` |
| `kicad_utils`: `classify_dielectric`, `classify_inductor_shielding`, `estimate_cap_esl`, `estimate_cap_esr`, `estimate_dc_bias_derating`, `extract_cap_package` | `kicad_core.passives` |
| `kicad_utils`: `discover_root_schematic`, `extract_pro_design_rules`, `extract_pro_net_classes`, `extract_pro_text_variables`, `find_project_settings_file`, `is_referenced_as_child`, `load_kicad_dru`, `load_kicad_pro`, `load_lib_tables`, `resolve_project_input` | `kicad_core.project` |
| `kicad_utils`: `COORD_EPSILON`, `E12_DECADE`, `E24_DECADE`, `E96_DECADE`, `format_frequency`, `parse_rated_voltage`, `parse_tolerance`, `parse_value`, `snap_to_e_series`, `snap_to_mil_grid` | `kicad_core.values` |
| `sexp_parser`: `find_all`, `find_deep`, `find_first`, `get_at`, `get_properties`, `get_property`, `get_value`, `get_xy`, `has_flag`, `parse`, `parse_file` | `kicad_core.sexp` |
| `analyze_schematic`: `build_pin_to_net_map` | `kicad_core.netquery` |
| `analyze_schematic`: `analyze_bus_topology`, `analyze_wire_geometry`, `audit_datasheet_coverage`, `audit_dnp_rate`, `audit_property_patterns`, `audit_pwr_flags`, `audit_sourcing_fields`, `audit_sourcing_gate`, `check_annotation_completeness`, `check_generic_transistor_symbols`, `check_instance_consistency`, `check_simulation_readiness`, `classify_ground_domains`, `spatial_clustering`, `summarize_alternate_pins`, `validate_footprint_filters`, `validate_hierarchical_labels`, `validate_label_shapes`, `verify_pin_coverage` | `schematic.audits` |
| `analyze_schematic`: `compute_statistics`, `generate_bom` | `schematic.bom_stats` |
| `analyze_schematic`: `BusGraph`, `build_net_map`, `expand_bus_name`, `get_net_neighbors`, `match_ports` | `schematic.connectivity` |
| `analyze_schematic`: `merge_top_level_sheets`, `parse_all_sheets` | `schematic.hierarchy` |
| `analyze_schematic`: `analyze_ic_pinouts`, `identify_subcircuits` | `schematic.ic_analysis` |
| `analyze_schematic`: `analyze_connectivity`, `analyze_design_rules` | `schematic.net_analysis` |
| `analyze_schematic`: `ANALYZER_SOURCE`, `MAX_TESTED_FORMAT_VERSION`, `analyze_legacy_schematic`, `analyze_signal_paths` | `schematic.pipeline` |
| `analyze_schematic`: `compute_pin_positions`, `detect_sub_sheet`, `extract_bus_elements`, `extract_components`, `extract_junctions`, `extract_labels`, `extract_lib_symbols`, `extract_no_connects`, `extract_power_symbols`, `extract_symbol_instances`, `extract_text_annotations`, `extract_title_block`, `extract_wires`, `parse_single_sheet` | `schematic.reader` |
| `analyze_schematic`: `SLEEP_PULL_MIN_OHM`, `analyze_assembly_complexity`, `analyze_bom_optimization`, `analyze_inrush_current`, `analyze_pdn_impedance`, `analyze_power_budget`, `analyze_power_sequencing`, `analyze_protocol_compliance`, `analyze_sleep_current`, `analyze_test_coverage`, `analyze_usb_compliance`, `analyze_voltage_derating` | `schematic.system_analyses` |
| `bus_resolver`: `BusGraph`, `expand_bus_name`, `match_ports` | `schematic.connectivity` |
| `analyze_pcb`: `parse_file` | `kicad_core.sexp` |
| `analyze_pcb`: `analyze_decoupling_placement`, `analyze_fiducials`, `analyze_keepout_violations`, `analyze_orientation_consistency`, `analyze_placement`, `analyze_silkscreen_pad_overlaps`, `analyze_test_point_coverage`, `analyze_tombstoning_risk` | `pcb.assembly` |
| `analyze_pcb`: `build_connectivity_graph` | `pcb.connectivity` |
| `analyze_pcb`: `analyze_board_edge_via_clearance`, `analyze_copper_presence`, `analyze_thermal_pad_vias`, `analyze_thermal_vias`, `analyze_via_in_pad`, `analyze_vias` | `pcb.copper` |
| `analyze_pcb`: `MIN_REAL_DRILL_MM`, `analyze_design_rule_compliance`, `analyze_dfm` | `pcb.dfm` |
| `analyze_pcb`: `CopperPresence`, `ZoneFills`, `copper_connected` | `pcb.geometry` |
| `analyze_pcb`: `ANALYZER_SOURCE`, `MAX_TESTED_FORMAT_VERSION` | `pcb.pipeline` |
| `analyze_pcb`: `compute_statistics`, `group_components` | `pcb.presentation` |
| `analyze_pcb`: `extract_board_metadata`, `extract_board_outline`, `extract_dimensions`, `extract_footprints`, `extract_groups`, `extract_layers`, `extract_net_classes`, `extract_nets`, `extract_setup`, `extract_silkscreen`, `extract_tracks`, `extract_vias`, `extract_zones` | `pcb.reader` |
| `analyze_pcb`: `analyze_connectivity`, `analyze_current_capacity`, `analyze_ground_domains`, `analyze_layer_transitions`, `analyze_net_lengths`, `analyze_pad_to_pad_distances`, `analyze_power_nets`, `analyze_return_path_continuity`, `analyze_trace_proximity` | `pcb.routing` |
| `pcb_connectivity`: `UnionFind`, `build_connectivity_graph` | `pcb.connectivity` |
| `analyze_schematic._classify_ic_function` | `schematic.ic_analysis.classify_ic_pinout_role` |
| `schematic.pipeline.parse_legacy_schematic` | `schematic.pipeline.analyze_legacy_schematic` |
| `signal_detectors.detect_led_drivers` | `signal_detectors.enrich_transistor_led_drivers` (the emitted `detector` string `detect_led_drivers` is unchanged) |
| `finding_schema.normalize_severity`, `finding_schema._SEVERITY_NORMALIZE` | `kicad_core.render.normalize_severity`, `kicad_core.render.SEVERITY_ALIASES` |
| `output_filters._severity_bucket` | `kicad_core.render.severity_bucket` |
| `project_config._strip_jsonc` | `kicad_core.project._strip_jsonc` |
| `diff_analysis`: `validate_signal_registry`, `diff_assessments`, `classify_severity` | `diff_engine` |
| `make_finding(design_context=...)` keyword | none; drop the argument |
| `AnalysisContext.design_context`, `AnalysisContext.hierarchy_context`, and the index derivation on direct construction | `kicad_types.build_analysis_context(...)` |
| `lookup_helpers.read_design_context` | none |
| `datasheet_lookup`: `lookup`, `cache_path_for`, `sanitize_mpn`, `CacheContext`, `STALE_PDF_HASH_MISMATCH`, `STALE_PDF_MISSING` | `datasheet_types.cache_reader` |
| `sync_datasheets_<p>`: `MANIFEST_FILENAME`, `LEGACY_MANIFEST_FILENAME`, `friendly_filename`, `load_index`, `save_index`, `sanitize_filename` | `distributor_core.manifest` |
| `sync_datasheets_<p>`: `extract_parts`, `load_mpn_list`, `get_analyzer_output`, `is_real_mpn` | `distributor_core.inputs` (`extract_parts` / `load_mpn_list` take `id_keys=provider_<p>.ID_KEYS`) |
| `sync_datasheets_<p>`: `ID_KEYS`, `sync_one_part`; DigiKey also `get_oauth_token`, `search_digikey_with_token` | `provider_<p>` |
| `fetch_datasheet_<p>`: `normalize_url` (DigiKey, Mouser) | `distributor_core.download` |
| `fetch_datasheet_<p>`: `normalize_url` (LCSC, element14) | `provider_<p>` |
| `build_hierarchy_context`, `enrich_from_hierarchy`, `apply_rotation`, `_pick`, `_spec_min`, `_extract_page_text`, `_extract_package`, `_pct_delta`, `DrillTool`, `check_one` | none (dead code); use `pick_field` in place of `_pick` |

### Migration

- GitHub Action: use `uses: aklofas/kicad-happy@v3`. `@v2` stays on v2.3.2.
- Analysis JSON written by earlier versions stays readable by every reader (`diff_analysis`, `what_if`, `summarize_findings`, the Action's report renderer).
- A `.kicad-happy.json` that already sets `analysis.retention: N` has its oldest unpinned runs beyond N deleted on the first 3.0.0 run, because the key is now read.
- `make_finding(design_context=...)`: the keyword is gone. `make_finding` merges unknown keywords into the finding through `**extra`, so a caller that still passes it gets a `design_context` key in its finding; drop the argument.
- `AnalysisContext`: build it with `kicad_types.build_analysis_context(...)`. A directly constructed context no longer derives its indexes, so detectors that need `nq` fail on it, and `known_power_rails=set()` now means the board has no power rails.
- Python scripts that imported the removed paths: follow the Removed table.

---

## v2.3.2 — 2026-10-22

**Theme: backport — six small analyzer fixes from two contributors, landed on the 2.x line while the v3 refactor continues on its own branch. One change is not purely additive: RS-001 drops to `heuristic` confidence on rails it recognises only by name.**

### Fixed

- AM-001 absolute-maximum checks resolve the `<domain>_max` keys that datasheet extractions actually carry (`VIN_max`, `VDD_max`, …) before falling back to the bare domain; the rule had been structurally silent on schema-conformant extractions (an LM2596 with `VIN_max` 45 V on a 50 V rail: no finding before, one after). (#51 — imrcly)
- Every text I/O site in the datasheets scripts reads and writes UTF-8, so unit strings such as `°C` and `Ω` survive a cp1252 Windows locale. No POSIX behaviour change. (#51 — imrcly)
- `cross_analysis.py` exits with an argparse usage error instead of a traceback when `--schematic` or `--pcb` names a directory or a file that is not JSON. (#52 — EldarPolitkin; KH-450)
- PU-001 no longer asks for a pull-up on a pin that carries a no-connect marker and touches nothing else. (#53 — EldarPolitkin; KH-451)
- RS-001 on a rail it recognises only by name (no `power_in` pin on the net) now says so: `confidence` and provenance drop to `heuristic`, the description reads "is named like a power rail (no power_in pin on it)", and `pins` is empty. Rails with a `power_in` pin are unchanged, and `finding_id` is stable either way. (#54 — EldarPolitkin; KH-452)
- PP-001 skips gate-driver bootstrap pins (`BST`, `BOOT`, `BOOTSTRAP`, `CBST`, with `_x` or digit suffixes); the bootstrap capacitor is the intended DC break, not a missing supply path. (#55 — EldarPolitkin; KH-453)

**Validation:** one budgeted corpus gate over the whole range (`6a91aaa` → `4701c26`: 149,629 unit pairs, zero downgrades, zero budget violations — 25,466 RS-001 confidence flips, 4,894 PU-001 and 135 PP-001 disappearances, every one attributed; cross-analysis, EMC, thermal, PCB and Gerber outputs byte-identical), a 300-project `--full` chain A/A, contract suite 707 passed, eleven new harness tests adopted from the PRs.

**Thanks:** imrcly (#51), EldarPolitkin (#52–#55 — four issues, each with a minimal repro sheet and a drop-in test, and PRs #56–#59 that fixed them).

---

## v2.3.1 — 2026-10-06

**Theme: maintenance — one field-recognition gap from the field, six v2.3.0 follow-ups, two regressions the corpus gate caught before the tag, and three defects a fresh-eyes soak found on a real board. Every change gated over the full corpus; the one output change that is not additive is the MPN re-ranking.**

### Added

- Shared part-number field aliases (`kicad_utils.MPN_FIELD_ALIASES` / `DIGIKEY_FIELD_ALIASES`): `Manufacturer P/N`, `Mfr P/N`, `Mfg P/N`, `Manufacturer Part Number`, `Manf#`, `Digikey P/N`, `Digi-Key P/N` are recognised by the schematic analyzer, the PCB analyzer and the BOM manager, case- and whitespace-insensitively. (#46 — reported by jlecoeur; KH-414)
- PCB `vias.via_analysis.degenerate_drills[]` — pad/via drills below 0.05 mm (file artefacts such as `(drill 0.00001)`) are listed here instead of becoming the board minimum. (KH-412)
- Design-rule `min_via_drill` / `.kicad_dru` `hole_size` violations gain `drill_source` (`via` | `pad`) and, for pads, `source_ref`. (KH-412)
- Thermal `skipped_components[].reason` gains `no_pdiss_estimate` for regulators whose dissipation was never estimated upstream. (KH-411)
- Part-number aliases are tiered: manufacturer-specific names (`MPN`, `Manufacturer P/N`, `Mfr Part Number`, …) always outrank generic part-number names (`Part Number`, `Part#`, `PartNo`); file order breaks ties only within a tier, and whitespace-only values never win. The BOM manager's convention-majority field is authoritative among manufacturer-specific names. (KH-418)

### Fixed

- Thermal-via-under-pad counting rotated vias by footprint + pad angle; KiCad pad angles are absolute, so rotated QFNs under-counted their vias. (KH-408)
- CP-003 touch-pad clearance measured from the footprint origin for through-hole touch pads (`*.Cu` layer wildcard was not matched). (KH-413)
- DFM-001 / design-rule drill violations whose minimum came from a footprint pad now say `pad_drill` / `drill_source: "pad"` instead of `via_drill`, and name the pad's reference in `message`/`description` (the `summary` text is unchanged, so `finding_id` stays stable). (KH-412)
- RP-001 on a capacitive-touch net no longer recommends stitching vias inside the intentional void. (KH-410)
- A malformed `capability_mode.json` in the analysis directory (anything that is not a record with a `run_id`) no longer crashes every analyzer at startup; it is warned about on stderr, left untouched, and a fresh in-memory run id is used. (KH-415)
- Altium-flat / hybrid projects: a bus-tapped member wire on a peer sheet now resolves on its own sheet; phantom pinless bus-name nets (`<name>[a..b]`) and false `unlabeled_entry_tap` markers from untagged peer buses disappear, so `statistics.total_nets` may drop. (KH-409)
- MPN pick is deterministic when a symbol carries two alias fields (file order, not hash order). (KH-414)
- A generic `Part#` holding an LCSC code no longer outranks an explicit `MPN` on the same symbol — the corpus gate caught this on El-Luhb's NVMe carriers after the file-order pick landed. (KH-418)
- CP-003 touch-pad sampling on dense boards: `ZoneFills.min_edge_distance` uses a per-fill segment grid (exact, byte-identical output). A 10×12 capacitive-touch keyboard went from 109 s to 8.5 s; v2.3.0 had been 9.8 s. (KH-420)
- CP-003 samples the real outline of circle and oval pads instead of their bounding box — on a Ø15 mm round touch pad the box corners sat 3 mm outside the copper and read an unrelated fill cutout as the clearance (0.45 mm reported, 1.00 mm true). The via-analysis `via_in_pad` list uses the pad outline and the pad's absolute rotation the same way; vias inside 90°/270°-rotated pads were previously missed. (KH-419)
- VM-001 no longer reports a 3.3 V GPIO driving a boost converter's EN pin as a "5.0 V / 3.3 V domain crossing" when a trusted datasheet extraction exists but carries no EN threshold; the regulator-EN heuristic runs whenever the datasheet cannot decide, and the finding's provenance now says `heuristic` like its confidence. (KH-424)
- `diff_analysis.py --text` no longer crashes on EMC diffs whose risk score changed (float delta formatted as an integer). (KH-425)

**Validation:** three budgeted corpus gates over the release range (170,014 units each, zero downgrades, every moved unit attributed), a 300-project `--full` chain A/B per gate, a fresh-eyes soak on a real board (SacMap rev2 run 8), harness unit tree 1,551 passed, contract suite 707 passed.

**Thanks:** jlecoeur (#46 — the `Manufacturer P/N` report with the exact three-list table).

---

## v2.3.0 — 2026-10-04

**Theme: correctness batch — 18 tracker defects fixed at the root plus three community contributions, every one gated over the full corpus. The loudest false-positive class in PCB analysis (CP-003 touch-pad clearance) is measured for real now, decoupling association means what it says, power accounting stops dropping loads, and a new SP-001 rule catches the one wiring mistake ERC cannot see.**

### Added

- **SP-001** — two-pin passive or diode with both pins on one net (the part is shorted out; ERC and DRC pass because the netlist is internally consistent). Jumpers, net ties, 0 Ω links and DNP parts are excluded; five or more hits on one net collapse into a single net-level finding, which on the corpus almost always means the net map merged two rails. (#43 — contributed by danielboston38.)
- `skills/lcsc/scripts/search_lcsc.py` — stdlib-only LCSC/JLCPCB parts search by keyword, MPN or `Cxxxxx`, with `--basic`/`--in-stock`/`--package` filters, `--category` parametric mode, `--details` enriched from LCSC's product-detail endpoint, and `--json`; 21 offline tests wired into CI. (#42 — contributed by AlanRosenthal.)
- Thermal output: `summary.components_skipped` and a `skipped_components[]` list with reasons (`no_load_estimate`, `no_vout`, `below_min_pdiss`) — a regulator that could not be assessed is named instead of silently vanishing from a 97/100 report. (KH-386)
- `power_budget.rails[*].other_loads[]` — LED loads (5 mA each), including LEDs one series-resistor hop from the rail, with the resistor named in `via`. (KH-375)
- PCB `decoupling_placement[].gnd_only_caps` (caps within 10 mm rejected for sharing only ground with the IC); CP-003 findings carry `nets` and `measurement_basis: "filled_polygon"`. (KH-379, KH-373)
- Via facts `min_pad_drill_mm`; DFM min-drill and `.kicad_pro`/`.kicad_dru` design-rule checks now include footprint pad drills (oval drills use the smaller dimension), so a 0.2 mm thermal via under a QFN trips a 0.3 mm project rule. (KH-383)
- EMC PD-001 carries `transient_a`, `transient_source` (`config` / `power_budget` / `default`), `peaks_total`, `peaks_shown` and `out_of_band_peaks`; new `.kicad-happy.json` key `project.pdn_transient_current_a` overrides the transient-current assumption. (KH-377)
- GP-001 reports capacitive-touch-pad nets at INFO with `is_touch_net: true` — the pour clearance under a touch pad is intentional. (KH-378)
- CI determinism guard gains a second schematic fixture (USB connector with two ESD ICs) so the `differential_pairs[].esd_protection` class stays dead. (KH-406)

### Fixed

- **#44** — PP-001 walks through fuses and polyfuses (connector → fuse → decoupled rail → IC no longer reports "no DC path"), and `is_power_net_name` recognises plain `5V`/`12V`, letter-suffixed rails (`5VSB`, `12VIN`, `5VUSB`), descriptive rails (`USB_5V`, `RAW_5V`, `SERVO_VCC`, `USB_VBUS`, `SYS_VOUT`) while keeping control lines (`5VEN`, `PWM_5V`, `ADC_VBUS`) and op-amp outputs (`OPAMP1_VOUT`) as signals. `0V`, `0VA`, `0VANA` are ground; `0V9`/`0V85` stay rails. (Contributed by danielboston38; KH-407.)
- CP-003 touch-pad GND clearance is measured from the pad outline to the nearest filled-polygon edge instead of footprint origin to zone bounding box — the old number was 0.0 mm on 78% of emitting boards and labelled deterministic. Touch pads now need positive evidence (library/value naming touch/capacitive, or a `TOUCH`/`TCH` reference); a bare `TP` prefix no longer qualifies, because 95% of CP-003 findings were test points. Pad sampling uses KiCad's absolute pad orientation. (KH-373)
- DC-001 decoupling distance only associates capacitors that share a non-ground net with the IC, so a ground-only cap nearby no longer fires a spurious DC-001 or suppresses the correct DC-002; boards whose only ICs are ESD parts get their bypass analysis. (KH-379)
- GP-001 via-antipad credit checks that the via physically spans the probed reference layer — a blind via can no longer mask a real plane gap on a layer it does not reach. (KH-397)
- The datasheet-authority gates in PS-001, VM-001, PR-004, the regulator VIN rail estimate and the EMC USB-speed classifier receive the project directory and can find `datasheets/extracted/` — they were permanently inert before. (KH-376)
- Thermal TH-DET assessments from the package table carry heuristic confidence (the finding-level twin was fixed in v2.2.1). (KH-398)
- BE-001 measures distance to circular board-outline edges as a circle instead of a bogus origin-anchored segment. (KH-399)
- `power_budget` evaluates the pin it is iterating instead of the first pin of that component on the net (an IC whose `~{SRCLR}` or EN pin sorted first was dropped from its rail), counts regulator-output rails whose names fail the power-name test, and feeds LDO dissipation from the rail's total load. (KH-375)
- Sleep-current audit consults power-sequencing EN connectivity (a regulator whose EN is tied to its input is always-on, not "disableable"), resolves `+BATT`/`VBAT` voltages from regulator data or a 3.7 V default instead of dropping the battery divider, and ignores sub-100 Ω shunts that read as 740 A "pull-ups". (KH-374)
- PD-001 no longer models feedback-divider feedforward caps as decouplers (the sole cause of one soak board's +5 V error), defaults the transient assumption to 0.5 A instead of a doubled fallback, demotes anti-resonance peaks above 200 MHz to INFO, prints capacitances in engineering units, and reports "showing N of M". (KH-377)
- `cross_analysis.py` no longer crashes on `"bounding_box": null` (VS-002 is skipped with a reason); every producer read tolerates explicit nulls. (KH-401)
- JSONC trailing-comma stripping in `.kicad-happy.json` is string-aware — a value ending in `,}` or `,]` no longer loses its comma. (KH-400)
- lcsc fetch/sync fall through to LCSC's product-detail endpoint when a jlcsearch hit lacks a datasheet URL (jlcsearch dropped its `extra` block); SKILL.md documents the live API shapes. (KH-405)
- Output byte-stability: `differential_pairs[].esd_protection`, RF `component_roles` and EMC CK-001 clock-net order no longer depend on the hash seed. (KH-406, KH-396)
- An `F`-referenced logic IC (a 74LS32 as `F1`) classifies as an IC, not a fuse, so PP-001 does not walk through it; fuse current ratings like `4000mA` still classify as fuses.
- SPICE runner summary tolerates reports without `total_elapsed_s`.
- **#47** — every datasheet sync script (DigiKey, Mouser, LCSC, element14) and the extraction cache wrote `manifest.tmp` then `Path.rename()`d it over the live manifest, which raises `WinError 183` on Windows once the target exists — the second save of any sync run crashed. All six sites use `Path.replace()` (atomic on POSIX, overwrites on Windows). (Reported by dev-nul1, fixed by UfukGuler34 in #48.)

### Changed

- **PD-001 field rename:** `transient_amps` → `transient_a` (the only non-additive output change in this release).
- **CP-003 semantics:** touch pads require positive evidence; expect the finding count to drop by roughly 96% corpus-wide and the survivors to report real clearances.
- `decoupling_placement[].nearby_caps` lists only caps sharing a non-ground net with the IC — DC-001/DC-002/DC-003 move accordingly.
- Bus aliases stay project-wide: a proposed per-file scoping (KH-395) was implemented, refuted against `kicad-cli`'s netlist on a real project (KiCad resolves `{SPI}` with an alias declared in another sheet), and reverted before release.

**Validation:** full budgeted corpus gate over the whole range (170,014 units, zero downgrades, every moved unit attributed), a 300-project `--full` PCB→EMC→thermal chain A/B (0 crashes), three-seed determinism on every analyzer, contract suite 707 passed, harness unit tree 1,453 passed.

**Thanks:** danielboston38 (#43 SP-001 and #44 fuse/power-rail fixes — both reworked within hours and verified with `kicad-cli` ground truth), Alan Rosenthal (#42 `search_lcsc.py`), dev-nul1 (#47 Windows manifest-save diagnosis, down to the line numbers) and UfukGuler34 (#48 the fix).

## v2.2.1 — 2026-09-01

**Theme: maintenance batch — 25 verified analyzer fixes. Field-reported false positives killed at the root, a whole class of output nondeterminism eliminated with a CI guard to keep it dead, and new observability surfaces so skipped or degraded analysis is visible instead of silent.**

### Added

- `power_net_resolution` block on PCB output: which nets classified as power/ground and under which resolution (`cli` / `schematic` / `heuristic`). New `--power-rails` flag; rails auto-read from `--schematic analysis/<run_id>/schematic.json` when provided. (KH-393, #40 — reported by curtisgalloway.)
- `checks_run` manifest on cross-analysis output: every check reports whether it ran, why it was skipped, and how much it examined — no more silently absent checks. (KH-381)
- `connectivity_graph_error` on PCB output when `--full` connectivity-graph construction fails — previously a silent `except: pass`. (audit KHPA-005 subset)
- **FV-001** info finding when a file's format version is newer than the analyzer's tested maximum — analysis proceeds best-effort but says so. (audit KHPA-002)
- `conditional_rules_skipped` note in `design_rule_compliance`: conditional `.kicad_dru` rules are skipped and counted instead of being wrongly applied board-wide. (KH-361)
- Deep-review gate: quotes with `…` elision verify segment-wise, quarantine reasons include a nearest-match snippet, and computation-script paths anchor to the analysis directory regardless of cwd. (KH-384, KH-385)

### Fixed

- **#39** — GP-001 no longer counts a via's own antipad as a reference-plane gap; any via ≥ ~0.7 mm (including KiCad's 0.8 mm default) previously read as a return-path hole. (KH-392 — reported by curtisgalloway)
- **#40** — Schematic-declared power rails are now threaded into all five PCB net-classification sites; per-port rails like `P1_VBUS` no longer silently read as signal in both directions. (KH-393 — reported by curtisgalloway)
- **#41** — No-connect markers no longer create connectivity with wires passing mid-span beneath them; NC'd pins stay on their own net exactly as `kicad-cli` reports, and absorbing nets no longer inherit a false `no_connect` tag. Corpus impact was real: one board had eight I2C pairs falsely shorted. (Contributed by danielboston38.)
- **#33** — ICs whose Description mentions an internal oscillator ("Internal Reference, Oscillator, …") are no longer reclassified as oscillators, and the clock-distribution fallback no longer invents clock outputs from the first non-power pin. (KH-370 — reported by William Leismer)
- **#31** — BE-001 board-edge distance now measures to a `gr_rect` outline's four sides instead of its diagonal. (KH-357 — reported by Erik Norfelt)
- Output byte-stability: eliminated a class of hash-order nondeterminism (RC-DET candidate pick, DO-DET rail lists, power-sequencing EN-net pick, XV-002 ordering, connectivity pad-pair ordering and ~20 sibling sites), and CI now runs every analyzer twice with an unpinned hash seed to keep the class dead. (KH-366, KH-367, KH-382, KH-394)
- VP-001 reads the via `tenting` field actually written by the parser — tented vias-in-pad were always reported untented. (KH-358)
- Duplicate voltage-divider findings sharing one `finding_id` are deduplicated at flatten, with a consumer-side belt in SPICE subcircuit collection. (KH-388)
- PM-002 never renders negative "mm from board edge" distances, and parts placed entirely off-board are classified distinctly at warning severity instead of "overhangs board edge" at error. (KH-389)
- DS-003 datasheet coverage counts unique BOM lines with the same denominator as SS-002, and both summaries name the basis. (KH-390)
- `summarize_findings.py` renders deep-review rows honestly: `dr:<category>` rule labels, no column overflow, deep-review confidence vocabulary in its own bucket. (KH-391)
- JSONC comment stripping in `.kicad-happy.json` is string-aware — config values containing `//` (URLs) or `/*` no longer corrupt the file and silently drop suppression layers. (KH-368)
- `.kicad_pro` / `.kicad_dru` discovery matches by board stem instead of taking the first file in the directory, and `project_settings.source` names the file actually loaded. (KH-362)
- Lifecycle: LC-ACT findings carry `confidence`/`evidence_source` (no more forced-low trust), LCSC-only unknowns report "unknown" instead of "active", and LC-005 single-source accounting distinguishes attempted vs responded sources with `status: None` never counted as active. Validated against live DigiKey/Mouser APIs. (KH-371, KH-372)
- Thermal package-table estimates carry heuristic confidence in `_thermal_confidence`. (KH-387)
- NR-001 critical-net edge routing reads `board_outline.edges` — the check was structurally unable to fire before. (KH-380)
- Net-ID map resets before footprint extraction (latent cross-call state leak). (KH-363)
- `bus_topology.unresolved` reasons are normalized snake_case tokens (documented in `net-tracing.md`), and repeated cluster ambiguity notes are deduplicated. 

### Changed

- **GitHub Action — behavior change:** project auto-detection is now deterministic. Repos with exactly one project auto-select as before; repos with multiple (or zero) KiCad projects **must set the `schematic`/`pcb` inputs explicitly** — the Action fails with a candidate list instead of silently analyzing an arbitrary project. PCB-only invocations (explicit `pcb` input) are unaffected. (KH-369)
- DS-003's `bom_size` field now counts unique BOM lines (was per-component count) — consumers keying on it should note the basis change. (KH-390)
- SKILL.md documents the flatpak-sandboxed `kicad-cli` `/tmp` restriction.

**Validation:** full budgeted corpus regression gate over the entire release range (170,014 units, zero downgrades) plus incremental gates for late folds; contract suite 707 passed; per-analyzer determinism verified with unpinned hash seed; lifecycle fixes validated against live distributor APIs.

**Thanks:** Erik Norfelt (#31), William Leismer (#33), Curtis Galloway (#39, #40 — two exemplary reports with exact line references), and danielboston38 (#41 — fix contributed with `kicad-cli` ground-truth verification).

## v2.2.0 — 2026-08-20

**Theme: schematic connectivity correctness — hierarchical bus resolution, net identity, and provenance honesty. "Brick one" of the correctness-floor direction: analyzer connectivity is validated against KiCad's own netlist export as ground truth.**

### Added

- **#25** — Hierarchical bus connectivity: bus definitions (`D[0..7]`, `{...}` groups, bus aliases) expand into member nets, bus wires and bus entries join the net graph, and hierarchical bus pins connect positionally per sheet instance. New `skills/kicad/scripts/bus_resolver.py` (`expand_bus_name` / `BusGraph` / `match_ports`) bridged into `build_net_map`. Kills the phantom single-pin nets on bus-heavy hierarchical designs. (Reported by Reid-n0rc.)
- Unresolvable bus connections are surfaced honestly in a new `bus_topology.unresolved` list instead of silently guessed.
- Hierarchical and local labels with the same name on the same sheet now join (KiCad-verified behavior; also applies on non-bus boards).
- Antigravity plugin support: root `plugin.json` manifest + `agy plugin install` docs, replacing the deprecated Gemini CLI path. (Contributed by ademuri.)
- OSHWA certification-readiness guidance in the kicad skill. (Contributed by Daniel Gleason.)

### Fixed

- **KH-359** — Same-name local labels on different sheets no longer merge into one net entry. On bare-name collisions the global net keeps the bare key and locals get KiCad-style `/<sheet>/<name>` keys; every net entry now carries a `display_name`.
- **KH-360** — Wire union joins every overlapping wire instead of stopping at the first (order-dependent disconnections at mid-segment junction taps).
- Findings no longer claim datasheet provenance they don't have: thermal TH-DET / TS-001/002/003/005 package-table estimates and lifecycle LC-005/LC-006 API-derived findings now carry `heuristic_rule` / `api_lookup`; LT-001 upgrades genuine extraction-cache data to `datasheet`. `trust_summary.by_evidence_source` shifts accordingly. (Contributed by fl4p.)
- **#38** — Removed the dangling `.agents/skills/kidoc` symlink that broke GitHub Action downloads for all v2 consumers; added the missing `datasheets` symlink. (Reported by orthdron; fix landed via #36.)
- DigiKey FastAdd doc example no longer suggests `&newcart=true`, which silently empties the current cart. (Contributed by fl4p.)

### Changed

- **Suppression matching widened:** bare net-name suppression patterns now also match the tails of hierarchical `/uuid/Name` keys AND the new `/<sheet>/<name>` qualified keys. Existing suppression configs may match more nets than before — review bare net-name patterns on multi-sheet projects.
- Envelope additions (all additive): `NetEntry.display_name`, typed `NetLabel`, `BusTopology.unresolved`.

### Validation

- kicad-cli netlist oracle (ground truth): strict pass on 5 golden boards — 80 / 221 / 1,220 / 486 / 70 nets, including an m68k homebrew computer and a KiCad-6-era design.
- Full budgeted corpus regression gate CLEAN over the entire v2.1.0 → v2.2.0 range (170,014 units); bus-free boards byte-identical by invariant.
- Contract suite: 706 passed / 8 skipped / 4 xfailed.

---

## v2.1.0 — 2026-07-17

**Theme: correctness batch — 17 analyzer fixes from field reports, external reviews, and a fork sweep.**

### Fixed

- **#24** — Inner-layer plane connectivity: through/blind vias now expand across the physical stackup order, so inner-only planes (e.g. an In2.Cu power plane) no longer explode into one island per load. Kills spurious PS-002 / GP-001 / RP-002 findings on 4+ layer boards. (Reported by jo95017.)
- **#28** — VP-001 no longer flags vias in copper-less pads (module pads "disabled" by clearing all copper layers). (Reported by ademuri.)
- **#29** — Courtyard overlap chains CrtYd primitives into true polygons and measures real overlap; QFP corner-notch phantom overlaps are gone. New additive `courtyard_poly` field on footprints. (Reported by ademuri.)
- Three fixes ported from **Anya Sabo's fork** (found in a fork sweep, authorship preserved): a stray no-connect marker on a multi-pin net no longer flips every pin to NO_CONNECT; XV-002 skips never-synced boards whose PCB value is the footprint library name; RS-001 recognizes PWR_FLAG as a rail-source declaration (new additive `has_pwr_flag` field on nets).
- USB compliance check failures now surface as findings — new rule ids **UC-001** (no VBUS decoupling), **UC-002** (no VBUS ESD/TVS), **UC-003** (missing CC pull-down), **UC-004** (undersized VBUS capacitance). ESD arrays (USBLC6-class) now credit VBUS protection even when the VBUS net is unnamed.
- CP-003 touch-pad clearance measures to filled copper instead of the zone outline; the outline fallback is confidence-downgraded and labeled via a new `measurement_basis` field.
- VP-001 via-in-pad uses shape- and rotation-aware hit tests (circle/oval exact) instead of the axis-aligned bounding box.
- DC-003 (decoupling cap far from via) is suppressed on 2-layer boards and for caps tied into a same-layer pour of their own net.
- Sleep-current audit scores divider legs as one V/(R1+R2) path and series-R + shunt-C networks as ~0 instead of worst-case V/R.
- Rail-voltage inference no longer maps USB data lines (USB_DP/USB_DM/D+/D-) to 5.0V.
- PM-002 describes negative clearances as courtyard overhangs instead of advising "move further from board edge".
- `simulate_subcircuits.py` gains `--text`; the lifecycle `--temp-range` docs show the working `=` form.
- Per-pin absolute-max verification reads the first voltage SpecValue instead of `[0]`, preventing false CRITICALs from mixed voltage/current rating lists.
- LCSC-only lifecycle audits state up front that LCSC exposes no lifecycle data instead of emitting per-part "unknown" findings.
- `pwr_flag_warnings` respects PWR_FLAG (the warning's own remedy now silences it) and is byte-stable across runs (ordering was hash-randomized).

### Validation

- Full-corpus regression gate clean over the whole release range (5,829 repos / 170,014 comparison units, budgeted and adjudicated; evidence retained harness-side). Contract suite: 706 passed / 8 skipped / 4 xfailed.

### Upgrade notes

- Expect finding churn vs v2.0.0 — overwhelmingly false positives disappearing: PS-002/GP-001/RP-002 on inner-plane boards, VP-001, courtyard overlaps, DC-003 on 2-layer boards, PWR_FLAG-related rail-source and ERC warnings. New UC-* findings appear on boards with failing USB checks.
- Additive JSON fields (no breaking schema changes): `nets[].has_pwr_flag`, `footprints[].courtyard_poly`, CP-003 `measurement_basis`, lifecycle `capability_note`.

---

## v2.0.0 — 2026-07-12

**Theme: Deep Review — judgment moves to the model, facts stay deterministic.**

First stable release since v1.3.2. Absorbs the v1.4 release-candidate line,
which closes without a standalone final: everything the RCs introduced ships
here except the Layer-2 review pipeline, which is replaced (see below).

### Deep Review (new)

A per-IC review pass that compares how each part is actually wired in the
schematic against its datasheet, producing durable findings in
`analysis/deep_review.json`. Findings only count after passing an evidence
gate (`skills/kicad/review/scripts/deep_review_gate.py`):

- **Schema validation** per finding — invalid findings are quarantined, not fatal.
- **Design anchors** — every cited component/net/pin must exist in the analyzer
  output. Nets can be cited by any of their three identities: schematic
  internal name, the analyzer's `display_name` annotation, or the PCB net name.
- **Evidence sources** — every finding needs a verbatim datasheet quote
  (verified against the PDF text via `pdftotext`; tolerant of case, whitespace,
  punctuation, Unicode variants, and line-wrap hyphenation — but a quote that
  isn't in the PDF fails) and/or a computation script that exists on disk.
- **Visible quarantine** — failures land in `quarantined[]` with a reason,
  never silently dropped. Re-running the gate promotes corrected findings.

Deep Review findings carry no rule IDs — they are free-form, evidence-bound
observations, deliberately outside the deterministic rule registry. The gate
bounds what a review can claim; like any agent-driven pass, what it finds
still varies run to run.

### Fixed: mirrored+rotated symbol pin transform

Pin positions of schematic symbols that are both mirrored and rotated were
computed with the wrong transform order, producing wrong pin-to-net maps.
The fix derives the matrix composition from KiCad's eeschema source and is
validated against a 48-case oracle fixture. It corrected the pin-net mapping
in **1,074 of 5,857 corpus repos (18%)**.

> **Upgrade note:** designs using mirrored+rotated symbols will see finding
> churn coming from v1.3.x — unnamed-net names may change, and pull-up
> (PU-001), LED-resistor (LR-001), power-pin, voltage-mismatch, feedback,
> protocol, and crystal findings may appear or disappear. The previous
> versions of those findings were computed from incorrect pin-net maps.

### Changed: datasheet facts gating

- Feature lookups (`datasheet_features.py`) return facts with a `quality`
  flag instead of returning nothing below a score threshold; the deterministic
  detectors that need a floor re-apply it explicitly (their output is
  byte-identical to before).
- Low-quality extractions surface as `extraction_quality_low` info findings;
  extractions that exist but can't be cross-checked surface as
  `extraction_not_verifiable` — replacing silent no-ops in both cases.

### Removed

- **The v1.4 Layer-2 review pipeline** (severity tuning, merge step, reviewer
  prompt, `analysis/merged/`). Deep Review replaces it. Analyzer JSON remains
  byte-identical with or without any LLM involvement.
- **kidoc skill** (removed in rc.2 — see the v1.4.0-rc.2 entry below for
  salvage notes; source in git history at `v1.3.1`).

### Changed: leaner skill instructions

The main `kicad` skill text was rebuilt from the v1.3 version under a hard
instruction budget. The v1.4 instruction growth measurably degraded model
compliance in side-by-side testing; the rebuild keeps the v1.4-era factual
corrections without the sprawl.

### Carried from the v1.4 RC line (new to stable users)

Schema-driven datasheet extraction with page-anchored evidence and quality
scoring; 11 detectors with datasheet authority (5 upgraded + 6 new);
provenance (`inputs`) and compatibility (`compat`) blocks on every analyzer
envelope; opencode platform support; JLCPCB pick-and-place translator
(`translate_pnp`) in the bom skill; rule IDs LA-004, RS-003, LC-007; the
rc.3-era datasheet-verify crash fixes. See the rc.1/rc.2 entries below.

### Validation

Full-corpus regression gate strict-clean at the release tip (5,857 repos /
170,014 assertion units; zero deltas outside the budgeted mirror correction),
659-test schema contract suite, and an A/B design review of a real board
against the v1.3 baseline before tagging.

---

## v1.4.0-rc.2 — 2026-05-19

**Theme: Removed kidoc skill + cumulative polish over rc.1.**

> Replaces `v1.4.0-rc.1` for opt-in testing:
> ```
> /plugin marketplace add aklofas/kicad-happy#v1.4.0-rc.2
> /plugin install kicad-happy@kicad-happy
> ```

### Removed: kidoc skill

The `kidoc` skill — engineering documentation generation, introduced in
v1.2 as beta — has been removed. Its scope (generate PDF/DOCX/ODT/HTML
reports with custom SVG rendering and LLM-authored prose) conflicted
with the `kicad` skill's focus on structured-JSON analysis output, and
the two created user-facing confusion about which entry point to use
for a given task.

Source remains accessible in git history at the `v1.3.1` tag and earlier.
Three modules were flagged at removal time as candidates for future
resurrection if relevant features return:

- **`kicad_cli.py`** — cross-platform `kicad-cli` detection across 9 install
  methods (PATH, Flatpak, Snap, macOS app bundles, Homebrew, Nix, Windows
  Program Files, Chocolatey, MSYS2) with Flatpak sandbox temp-dir handling.
  Non-trivial to rediscover.
- **`kidoc_tables.py`** — unit formatters (`format_voltage`, `format_frequency`,
  `format_current`, `format_capacitance`, `format_resistance`) and markdown
  table builder. Zero-dep, cleanly liftable.
- **Custom KiCad schematic + PCB SVG renderers** (`figures/renderers/`
  plus `figures/lib/`) — with crop, focus-dim, highlight-nets, and
  pin-net annotation. Reference implementation if "visualize this finding"
  ever returns as a feature; the cheaper rebuild path is
  `kicad-cli sch export svg` plus a small overlay layer (~300 LOC).

### Other polish since rc.1

(Cumulative — see `git log v1.4.0-rc.1..HEAD` on `v1.4-dev` for the full
commit list.)

- opencode platform support via `.opencode/opencode.json`
- MattStarfield JLCPCB translator port: `translate_pnp` (KiCad CPL →
  JLCPCB Pick-and-Place format) + `--bom` filter for orphan-designator
  avoidance, integrated into the bom skill
- Detector-behavior batch: 3 new rule_ids (LA-004, RS-003, LC-007)
- TH-043 schema-vs-emit drift fix across 4 analyzers
- KH-327: `bom/SKILL.md` description trimmed to Codex 1024-char cap + CI
  hardening (SKILL.md char-limit check)
- Track 4 polish + assorted doc and CI fixes

---

## v1.4.0-rc.1 — 2026-05-15

**Theme: Datasheet Extraction v2 + Layer 2 Review** — release candidate;
final `v1.4.0` follows extended manual validation.

> **Installing the RC:** stable users on `/plugin install kicad-happy@kicad-happy`
> stay on v1.3.1 — the rc lives on the `v1.4-dev` branch and won't reach `main`
> until v1.4.0 final. To opt in for testing:
> ```
> /plugin marketplace add aklofas/kicad-happy#v1.4.0-rc.1
> /plugin install kicad-happy@kicad-happy
> ```

v1.3 harmonized analyzer output. v1.4 builds the **datasheet knowledge
layer** detectors consume from. Schema-driven structured extraction
replaces ad-hoc PDF scraping; every value carries page-anchored evidence
and a confidence label; per-detector trust gating lets analyzers
downgrade or suppress findings based on source quality. A separate
Layer 2 LLM review overlay sits on top of Layer 1 analyzer findings —
optional, additive, and provably non-destructive (strip the overlay and
the byte-identical Layer 1 baseline returns).

Validated by **Layer 1 regression gate clean corpus-wide** (5,857 repos
× 6 analyzers, v1.3.1 vs `--only-deterministic` v1.4: 0 disappeared / 0
downgrades / 0 fail / 0 new_unknown) and **462/462 contract tests
green**.

The Track-by-Track sections below cover the foundation (Tracks 1.1–1.5)
and the consumer API (Tracks 2.1–2.6). The full v1.4 story — including
Phase 3 (extraction pipeline thin slice + 5 category extensions) and
Phase 4 (foundation infra, Layer 2 review architecture, 5 upgraded
detectors, 6 new detectors, end-to-end exercise) — is in the
[release-notes.md v1.4 section](release-notes.md#-v14--datasheet-extraction-rc-line--closed-into-v20).

### Other changes

- **`group_findings_legacy` → `group_findings_by_detection_type` rename**
  (was: "compat shim pending v1.4 Priority 0 modernization" in v1.3.0).
  The helper is in fact a legitimate flat-findings → grouped-dict
  adapter — not removable debt. Renamed to reflect its real role and
  kept as first-party API in `finding_schema.py`. Internal consumers
  (`what_if.py`, `diff_analysis.py`) updated to the new name. Old name
  remains importable as a one-line alias for external callers.
- **`voltage_derating` → rich findings (VD-001..004)** — the schematic
  analyzer's `voltage_derating` results dict (legacy pre-v1.3 shape)
  migrated to the rich finding envelope with four rule IDs: VD-001
  (ceramic cap voltage derating), VD-002 (electrolytic cap voltage
  derating), VD-003 (resistor power derating), VD-004 (IC absolute-max
  exceeded). Consumers that previously read the dict shape now read
  `findings[]` filtered by rule_id. `group_findings()` adapter
  preserves the legacy access pattern.
- **`capability_mode.json` atomic-write fix (KH-325)** — first-writer
  race on the canonical `capability_mode.json` record fixed via
  `os.rename` atomic rename pattern. Eliminates a rare TOCTOU window
  observed under parallel analyzer execution.
- **opencode platform support** — ship `.opencode/opencode.json`
  pointing opencode's skill loader at the existing `skills/` tree. All
  12 skills auto-discover; no `AGENTS.md`, no file duplication, no
  symlinks. Mirrors the `.claude-plugin/` / `.codex-plugin/`
  namespacing pattern. Docs added to `install-guidance.md` (project-
  config, global-config, and manual-symlink install paths),
  `README.md` ("Works with" line + Install block + Release candidates
  section), `CONTRIBUTING.md` (skill-author checklist), and
  `github-action.md` (CI integration via `anomalyco/opencode/github`).
- **JLCPCB BOM/CPL translator + PCBA workflow** — new
  `skills/bom/scripts/translate_bom_pnp.py` (stdlib-only, ~280 LOC,
  two subcommands: `bom` and `pnp`) handles KiCad and Altium-format
  BOM/CPL inputs, with header autodetect, DNP/PCB-marker filtering,
  multi-row alt-MPN merging, mil/inch→mm coord normalization, and
  TopLayer/BottomLayer → T/B layer mapping. The `pnp --bom <path>`
  filter mode drops CPL designators absent from the BOM, avoiding
  JLCPCB's silent orphan-designator upload rejection. Documented as
  a 3-step PCBA workflow in `skills/jlcpcb/SKILL.md`. Inspired by
  [MattStarfield/kicad-happy](https://github.com/MattStarfield/kicad-happy)
  fork commits `fe440c8` (translator + workflow) and `8d8d06c`
  (`--bom` filter + consigned-parts step). Clean reimplementation
  under upstream MIT; Matt credited as `Co-Authored-By` on each
  commit. The JLCPCB Open Platform API integration in Matt's fork
  is intentionally deferred — depends on an out-of-tree HMAC signing
  client and a reference SDK without a clear license; revisit in
  v1.5+.

### Known limitations (v1.5 candidates)

- **Layer 2 ships active but uncalibrated** (per spec Q2-B). The
  reviewer subagent produces schema-valid annotations; precision/recall
  calibration against a labeled corpus is deferred to v1.5. Layer 1
  findings remain authoritative; Layer 2 annotations are overlay-only
  and never modify the baseline.
- **`finding_id` partial coverage** — Phase 4a's HI-5 stable-finding-id
  invariant ships for `make_finding`-produced findings only. Many
  raw-dict findings (most schematic detectors + all pcb/thermal/emc)
  gain `finding_id` when migrated to `make_finding` in v1.5.
- **Opamp + MCU datasheet schema deferrals** — opamp
  `noise_voltage_density` / `noise_current_density` / `phase_margin`
  (V/√Hz and degrees unit sprawl), MCU peripheral inventory Tier 2
  (per-instance pin-mux detail), and MCU `core_speed_max` /
  opamp+mcu `TOPR` shape harmonization are all deferred to v1.5.
- **Datasheet field population is uneven across the 6 v1.4 reference
  MPNs.** Per harness data-presence audit (2026-05-03): AM-001 fires
  on 6/6 (block presence) with rail-mapping on 3/6; TJ-001 4/6;
  FT-001/PM-001 fire on STM32-class parts only (alt_functions and
  is_5v_tolerant populated only there); EX-001 fires on LM2596-ADJ
  only. Remaining MPNs ship probe-only — detectors auto-activate as
  extractor prompts populate the missing fields.
- **Hierarchical-project gate parity** — the Layer 1 regression gate
  intentionally passes `--no-hierarchy` to both v1.3.1 and v1.4 to
  isolate the datasheet-layer changes from independent hierarchy work.
  A curated hierarchical-project regression gate is deferred to the
  next harness cycle.
- **`_families/` cache subdirectory reserved but unused** — Tier 2
  family extraction lands in v1.5. The directory layout and
  `lookup()` ignore-rule are documented + locked by test
  (`test_lookup_ignores_families_subdirectory_coexisting_with_cache_files`).

---

### Track 2.6 — Cache Layout Documentation (2026-04-19)

**Theme: Consolidate cache convention knowledge and reserve `_families/` for v1.5.**

New reference doc `skills/datasheets/references/cache-layout.md` describes the v1.4 datasheet cache directory structure in one place:

- Per-MPN cache file naming via `sanitize_mpn` (Track 2.3)
- `datasheets/manifest.json` Tier 1 SHA dedup layout (Track 2.1 schema)
- `_families/` subdirectory reserved for v1.5 Tier 2 family extraction (spec §14)
- Phase 3 orchestration audit files (`<MPN>.plan.json`, `<MPN>.scout.json`) — documented but not yet written by v1.4 code
- Cache invalidation rules (PDF sha256 mismatch, schema major bump, quality threshold, manual `--force`) and which of them `lookup()` v1.4 enforces at read time

No runtime code changes. One new defensive regression test (`test_lookup_ignores_families_subdirectory_coexisting_with_cache_files`) locks the invariant that `lookup()` handles a `_families/` subdirectory co-existing with per-MPN cache files — `lookup()`'s existing `is_file()` check already treats the directory as invisible, and the test ensures a future refactor (e.g. a directory-iteration-based lookup) cannot silently regress the behavior.

Tests: `tests/contract/test_datasheet_lookup.py` — 20 tests total (19 prior + 1 new). Full contract suite: **222 passing**.

#### Breaking changes
None. Pure documentation + one additive test.

#### Unblocks
- **Phase 3 extraction pipeline** — the `datasheets sync` command has a single-source reference for the cache directory convention it must write to.
- **v1.5 Tier 2 planning** — the `_families/` reservation is documented + locked by test, so v1.5 implementers can safely begin writing into that subdirectory without coordinating with existing v1.4 consumers.

---

**Phase 2 — Consumer API — is now fully closed.** All six sub-tracks (2.1 JSON schemas, 2.2 typed Python layer, 2.3 `lookup()` facade, 2.4 trust-gating helpers, 2.5 v1.3 compat wrappers, 2.6 cache-layout docs) shipped. Harness A3 + A4 fully unblocked. Next main-repo milestone: Phase 3 extraction pipeline (scout subagent prompts, `plan_extraction.py` orchestration, 6 category extractor prompts + schemas).

### Track 2.5 — v1.3 Compat Wrappers (2026-04-19)

**Theme: Preserve v1.3 detector API during the v1.3 → v1.4 cache-format transition.**

`skills/datasheets/scripts/datasheet_features.py` — public functions `get_regulator_features`, `get_mcu_features`, `get_pin_function`, `is_extraction_available` keep their exact v1.3 signatures but gain a dual-cache-read path:

1. **v1.4 path first** — try `lookup(mpn, cache_dir=...)` (Track 2.3). If it returns a `DatasheetFacts`, pass through a new `_derive_*_v14` helper to translate v1.4 typed facts into the v1.3-shaped dict.
2. **v1.3 fallback** — if the v1.4 path returns `None` (no v1.4 cache) or returns a non-applicable result (e.g. no regulator category, or mcu category not in v1.4 MVP), fall through to the existing `_load()` + `extraction_version=2` read path.

When both caches exist for the same MPN (mid-migration corpus state), v1.4 wins.

Derivation mapping (v1.4 facts → v1.3 regulator dict):

| v1.3 field | v1.4 source | Notes |
|---|---|---|
| `topology` | `facts.regulator.topology` | Passes through verbatim; v1.4 topology enum is a superset of v1.3 (`ldo` / `buck` / `boost` match). v1.3 detector check `topology in ('boost','buck','ldo')` still gates correctly. |
| `has_pg` | `facts.regulator.power_good_pin is not None` | |
| `en_pin` | `facts.regulator.enable_pin` | |
| `pg_pin` | `facts.regulator.power_good_pin` | |
| `vin_pin` | `facts.base.pinout.find(name="VIN" or "VIN+")?.numbers[0]` | |
| `vout_pin` | `facts.base.pinout.find(name="OUT" or "VOUT" or "VOUT+")?.numbers[0]` | |
| `has_soft_start`, `iss_time_us`, `en_v_ih_max`, `en_v_il_min` | — | Always `None` on v1.4 path (no schema v1.0 equivalent). v1.3 contract explicitly allows `None` for "datasheet didn't specify." |

`get_mcu_features` on a v1.4 cache **always returns None** because v1.4 MVP has no `mcu` category extension (v1.5 adds MCU + opamp + diode + transistor + crystal). Wrapper falls through to v1.3 cache so legacy MCU data keeps working. `_derive_mcu_features_v14` will gain real logic in the v1.5 track that adds the mcu schema.

`get_pin_function` maps pin identifiers → v1.3 function strings by checking regulator pin refs (enable_pin → `"EN"`, power_good_pin → `"PG"`, feedback_pin → `"FB"`) first, then falls back to a name-based map on `base.pinout` (Pin.name `"VIN"` / `"VIN+"` → `"VIN"`; `"OUT"` / `"VOUT"` / `"VOUT+"` → `"VOUT"`; `"GND"` / `"VSS"` / `"AGND"` / `"DGND"` → `"GND"`).

Consumer call-sites in `skills/kicad/scripts/validation_detectors.py` and `skills/emc/scripts/emc_rules.py` use `.get('vin_pin')`, `.get('en_pin')`, `.get('has_pg')`, `.get('has_native_usb_phy')`, `.get('usb_series_r_required')`, `.get('usb_speed')`. All six fields continue to work — derived from v1.4 facts when available, or read from the v1.3 cache when not.

Tests: `tests/contract/test_datasheet_features.py` — 17 contract tests (8 for the `_derive_*_v14` helpers, 9 for the public-wrapper integration with both cache formats). Self-contained via `pytest.tmp_path`.

#### Breaking changes
None. The v1.3 public API is preserved byte-for-byte at the call-site level — same function names, same signatures, same dict shapes, same `None` semantics. Only the internal read path changed.

#### Unblocks
- **Harness A3** — trust-gating tests can now exercise the compat-wrapper path (`get_regulator_features` → derived dict → detector check) alongside the raw `lookup()` + `trusted()` path.
- **Harness A4** — detector integration tests can verify that v1.3 detectors on v1.4 caches still produce the same findings as v1.3 detectors on v1.3 caches, modulo the v1.4-never-populated fields (`has_soft_start`, `iss_time_us`, `en_v_ih_max`, `en_v_il_min`).
- **Phase 3 extraction** — new extractions land as v1.4 cache files and are read via the v1.4 path automatically. No detector migration required for Phase 3 to ship.
- **Phase 4 detector upgrades** — detector rewrites can migrate from `get_regulator_features(mpn).get('en_pin')` to direct `lookup(mpn).regulator.enable_pin` at a pace that matches Phase 4 scope, not blocked on all-or-nothing migration.

**Phase 2 main-repo scope is now complete.** Remaining Phase 2 deliverable (cache layout `datasheets/extracted/`, `datasheets/_families/`) is a small directory-convention follow-up that can ship standalone.

### Track 2.4 — Trust-Gating Helpers (2026-04-19)

**Theme: Per-field tri-state filtering of SpecValue lists by evidence confidence (spec §12).**

New module `skills/datasheets/datasheet_types/trust_gating.py` with three module-level functions:

- `has_data(specs) -> bool` — True when `specs` is a non-empty list. Distinguishes "field not extracted" (`None` or `[]`) from "field populated with values."
- `best(specs, *, min_confidence) -> Optional[SpecValue]` — first `SpecValue` whose `evidence.confidence` meets the gate, or `None`. Preserves extractor-intended ordering (no library-side re-ranking by confidence, method, or any other field).
- `trusted(specs, *, min_confidence) -> list[SpecValue]` — all `SpecValue`s meeting the gate, in input order.

All three accept `Optional[list[SpecValue]]`, so consumers can pass `ds.regulator.vin_range` (nullable) or `ds.base.thermal.get("theta_ja")` (keyed-dict lookup) directly without `None` guards at the call site.

The tri-state signal comes from **combining** `has_data` with `trusted`:
- `has_data=False` → field not extracted
- `has_data=True` and `trusted(specs, ...) == []` → field present but all values below gate
- `has_data=True` and `trusted(specs, ...) == [v1, ...]` → field present and some values pass

Addresses the Gemini-review concern that v1.3's `SpecValue | None` API conflated "missing" with "present-but-below-gate."

`min_confidence` is keyword-only and **required** — detectors must declare their trust level explicitly per spec §12. Invalid values (anything other than `"low" | "medium" | "high"`) raise `ValueError` with a clear message.

Module-level functions (not dataclass methods) work against any `Optional[list[SpecValue]]` without Track 2.2 type changes. Scales automatically to v1.5 category additions (mcu/opamp/diode/transistor/crystal). Slightly more verbose than spec §11's idealized `ds.base.thermal.best(...)` method form — consumers write `best(ds.base.thermal.get("theta_ja"), min_confidence="medium")` — but the functional surface is identical.

`datasheet_types` public API now exports 22 names (19 + `best`, `trusted`, `has_data`). Eager re-export (not lazy `__getattr__`) since `trust_gating.py` is pure Python with no sys.path manipulation or scripts/ coupling.

Tests: `tests/contract/test_trust_gating.py` — 16 contract tests (3 for `has_data`, 6 for `best`, 4 for `trusted`, 2 for ValueError, 1 for the package re-export). Self-contained — no Track 2.2 fixtures or filesystem setup needed.

#### Breaking changes
None. Purely additive — new module, new exports, no existing code modified.

#### Unblocks
- **Harness A3** — trust-gating tests with canned `DatasheetFacts` fixtures can now exercise `best()` / `trusted()` on synthetic-liar fixtures (wrong category, wrong Vref, low-score-correct-value) and assert that the gate correctly suppresses or downgrades them. A3 is now fully unblocked.
- **Phase 4 detector upgrades** — PU-001, LR-001, XT-*, FS-001, VM-001, AM-001, OV-001, TJ-001, FT-001, PM-001, EX-001 detector implementations can now call `best()`/`trusted()` with their module-level `MIN_CONFIDENCE` constant.
- Track 2.5 — v1.3 compat wrappers (`get_regulator_features` et al.) can use `trusted()` internally to apply a baseline trust gate during the v1.3 → v1.4 translation.

### Track 2.3 — Consumer API lookup() Facade (2026-04-19)

**Theme: Read-only MPN → DatasheetFacts entry point per spec §11.**

New module `skills/datasheets/scripts/datasheet_lookup.py`:

- `lookup(mpn: str, *, cache_dir: Path) -> Optional[DatasheetFacts]` — the consumer API entry point. Resolves `cache_dir / <sanitize_mpn(mpn)>.json`, parses the JSON via Track 2.2's codec into a `DatasheetFacts`, attaches a `CacheContext` with staleness metadata, and returns the instance. Returns `None` on cache-dir missing / cache-file missing / malformed JSON / wrong shape. Pure read — never writes, extracts, or triggers LLM calls (spec §11 Rules 1 & 2).
- `sanitize_mpn(mpn)` — MPN → filename component. Allows `[A-Za-z0-9_-]`, replaces everything else with `_`. Simpler than v1.3's sanitizer (no MD5 suffix), matches Track 2.1 fixture naming (`LM2596-ADJ.json`).
- `cache_path_for(mpn, cache_dir)` — composes `cache_dir / f"{sanitize_mpn(mpn)}.json"`.
- `CacheContext` — operational metadata attached to returned `DatasheetFacts`: `cache_path`, `pdf_path`, `is_stale`, `stale_reason` (`STALE_PDF_HASH_MISMATCH` / `STALE_PDF_MISSING` module constants or `None`).

Staleness: `lookup()` hashes the PDF at `cache_dir.parent / source.local_path` (with a fallback to `cache_dir.parent.parent / source.local_path` for v1.3-style `"datasheets/..."` paths) and compares to `source.sha256`. Three outcomes: fresh (hash match), stale with `pdf_hash_mismatch`, stale with `pdf_missing` (file gone or `local_path is None`).

`DatasheetFacts` gains three read-only `@property` methods:
- `quality: Optional[int]` — passthrough to `extraction.quality_score`.
- `stale: bool` — reads `_cache_context.is_stale`, defaults `False` when constructed outside `lookup()`.
- `cache_path: Optional[Path]` — reads `_cache_context.cache_path`, defaults `None`.

Properties are NOT dataclass fields — they don't participate in `from_dict` / `to_dict` / `__eq__`. Track 2.2's round-trip tests continue to pass unchanged.

The `datasheet_types` package re-exports `lookup` lazily via module-level `__getattr__`, so `from datasheet_types import lookup` works alongside `from datasheet_lookup import lookup` without forcing `skills/datasheets/scripts/` onto sys.path at `import datasheet_types` time. `lookup` appears in `datasheet_types.__all__` (now 19 names).

Tests: `tests/contract/test_datasheet_lookup.py` — 18 contract tests covering MPN sanitization (4), cache-path composition (1), cache-miss paths (4), happy path (3, including a full end-to-end happy path with fresh PDF + typed access), PDF staleness (4), cross-package re-export (1), plus 4 integration tests in `test_datasheet_types.py` for the `quality`/`stale`/`cache_path` properties. All tests are self-contained via `pytest.tmp_path` — no committed test cache or PDF files.

#### Breaking changes
None. Purely additive — new module + read-only property additions to `DatasheetFacts`.

#### Unblocks
- **Harness A3** — trust-gating tests with canned `DatasheetFacts` fixtures. A3 can now dispatch `lookup()` against an in-memory cache dir and assert on `.stale`, `.quality`, `.base.pinout.find(...)`, etc. Fixtures stay in-process via `tmp_path`.
- Track 2.4 — trust-gating helpers `best()` / `trusted()` attach to existing dataclass types.
- Track 2.5 — v1.3 compat wrappers (`get_regulator_features`, `get_mcu_features`, `get_pin_function`) can now rewrite over `lookup()` to get typed access + staleness for free.

### Track 2.2 — Typed Python Access Layer (2026-04-19)

**Theme: Ergonomic typed access on top of the Track 2.1 JSON schemas.**

Seven new Python modules under `skills/datasheets/datasheet_types/` mirror the Track 2.1 schema files. Stdlib-only dict ↔ dataclass codec. Package name is `datasheet_types` (not `types`) to avoid shadowing stdlib.

- `spec_value.py` — `SpecValue` + `Evidence` primitives.
- `pinout.py` — `AltFunction` + `Pin` dataclasses + `Pinout` wrapper class (non-dataclass, exposes `.find(pin=...)`, `.find(name=...)`, `.in_domain(rail)`, `__iter__`, `__len__`, `__eq__`). Serializes to/from a bare list matching `pinout.schema.json`'s root-array shape.
- `base_block.py` — `BaseBlock` plus `Package`, `BodyMm`, `MoistureSensitivity`, `ComplianceMark`, `PinRelationship`. Ratings dicts typed as `dict[str, list[SpecValue]]` (keyed-object shape from spec §4).
- `regulator.py` — `Regulator` plus `StabilityConditions` and `Sequencing`. Only `topology` required; all electrical params are `Optional[list[SpecValue]]`.
- `extraction.py` — `DatasheetFacts` top-level envelope + `Source` + `ExtractionMeta` + `SchemaVersion`.
- `codec.py` — stdlib-only `from_dict(cls, data)` / `to_dict(obj)`. Handles nested dataclasses, `Optional[T]`, `list[T]`, `dict[str, T]`, the Pinout wrapper special case, and an `omit_if_none` field-metadata opt-in for category sibling fields so `DatasheetFacts.regulator` serializes as "absent key" (not `null`) when None — preserves the Track 2.1 contract that regulator is "either valid object or absent key."

`skills/datasheets/datasheet_types/__init__.py` re-exports the 18 public names consumers need: `DatasheetFacts`, `SpecValue`, `Evidence`, `Pin`, `AltFunction`, `Pinout`, `BaseBlock`, `Package`, `BodyMm`, `MoistureSensitivity`, `ComplianceMark`, `PinRelationship`, `Regulator`, `StabilityConditions`, `Sequencing`, `Source`, `ExtractionMeta`, `SchemaVersion`.

Tests: `tests/contract/test_datasheet_types.py` — 34 contract tests covering per-type round-trip, canonical-SI value preservation, Pinout lookup helpers, codec type-guards (non-list / non-dict inputs raise TypeError), `omit_if_none` policy, and full end-to-end round-trip of both Track 2.1 fixtures (LM2596-ADJ + minimal) with schema re-validation. `to_dict(from_dict(DatasheetFacts, fixture))` matches each fixture via Python dict equality (key-value-equivalent, order-independent); JSON text byte-equality does not hold for lm2596-adj due to required-first Python dataclass ordering vs schema property order — cache rewrites are semantically idempotent but not text-idempotent.

The JSON schemas remain source of truth. The dataclasses are NOT derived from them — parity is enforced by fixture round-trip tests, not by code generation. Schema constraints richer than dataclass reflection can express (`patternProperties`, closed enums, `x-*` annotations) stay in the JSON.

During implementation, the LM2596-ADJ and minimal fixtures were completed with explicit null/empty values for previously-absent optional fields (`package.pitch_mm`, `package.body_mm`, `base.moisture_sensitivity`, `base.compliance`, `regulator.dropout`, plus an expanded minimal fixture). Each addition is schema-valid + semantically neutral (absent-key ≡ null for optional nullable scalars, absent-key ≡ empty for optional lists). The fixture modifications are captured in the `test_base_block_from_fixture` docstring for future maintainers.

#### Breaking changes
None. This track is purely additive — new package, no changes to existing analyzer or detector code.

#### Unblocks
- Track 2.3 — `lookup(mpn) -> DatasheetFacts | None` facade can now return a typed instance.
- Track 2.4 — trust-gating helpers (`best()`, `trusted()`) attach to existing dataclass types.
- Track 2.5 — v1.3 compat wrappers can build dicts from `DatasheetFacts` instances via `to_dict()`.
- Harness A3 (trust-gating tests with canned `DatasheetFacts` fixtures) — Track 2.2 provides the shape; A3 unblocks fully at Track 2.3 when `lookup()` is in place.

### Track 2.1 — Datasheet v2 JSON Schemas (2026-04-19)

**Theme: Canonical schema infrastructure for datasheet extraction v2.**

Six Draft 2020-12 schemas land under `skills/datasheets/schemas/` — the foundation every downstream Phase 2 sub-track (typed access layer, `lookup()` facade, trust gating, compat wrappers, cache layout) consumes:

- `spec_value.schema.json` 1.0 — atomic primitive for every electrical/physical fact (`{min, typ, max, unit, condition, notes, evidence: {page, section, confidence, method}}`). Always serialized as a one-element list. Canonical SI units only (including `°C/W` and `K/W` for thermal resistance).
- `pinout.schema.json` 1.0 (still-calibrating) — Pin shape with KiCad ERC type vocabulary, optional `alt_functions[]`, per-pin SpecValue arrays. BGA-safe via `numbers: string[]`.
- `base.schema.json` 1.0 — universal per-IC facts: `family`, `package`, `thermal`, `absolute_max`, `recommended_operating`, `esd`, `compliance[]`, `pinout` (ref), `pin_relationships[]`. `absolute_max`/`recommended_operating`/`esd`/`thermal` are objects keyed by parameter name → `SpecValue[]` for consumer-side indexability (spec §4).
- `regulator.schema.json` 0.3 — first category extension. Flat topology enum (spec §7). All electrical params optional `SpecValue[]`. Nested `stability_conditions` + `sequencing` blocks feed SV-001 and ST-001.
- `extraction.schema.json` 1.0 — top-level per-MPN file envelope composing base + categories.
- `manifest.schema.json` 1.0 — `datasheets/manifest.json` shape. New `pdfs` section keys by `sha256:` → `{path, mpns[]}` for Tier 1 dedup. Legacy `extractions` section retained for v1.3 compat.

Alongside the schemas:
- `fixtures/lm2596-adj.example.json`, `fixtures/minimal.example.json`, `fixtures/manifest.example.json` — round-trip fixtures covering realistic and minimal-valid shapes. LM2596-ADJ exercises the full `$ref` chain (extraction → base → pinout + spec_value, extraction → regulator → spec_value).
- `tests/contract/test_datasheet_schemas.py` — validates Draft 2020-12 conformance + fixture → schema round-trip via `referencing.Registry`. 36 tests total.
- `schemas/CHANGELOG.md` — per-schema semver-lite rules (additive within minor, breaking = major, stale-one-section-only).

No runtime code changes. Consumer API (`lookup()`), typed access layer (`DatasheetFacts`, `SpecValue`, `Pin` dataclasses), trust gating helpers (`best()`, `trusted()`), and v1.3 compat wrappers land in sub-tracks 2.2–2.6.

#### Breaking changes
- `requirements-dev.txt` gains explicit `referencing>=0.28` declaration (was implicit via `jsonschema`).
- `datasheets/manifest.json` gains a new `pdfs` section — **additive only**. Legacy `extractions` section stays intact; v1.3 consumers that ignore unknown keys continue to work.

#### Unblocks
- Track 2.2 — typed Python access layer (`skills/datasheets/types/`) can now import from these schemas.
- Track 2.6 — cache layout with SHA dedup: manifest schema landed.
- Harness A3 (trust-gating tests) still blocked on Track 2.3 (lookup + DatasheetFacts).

### Track 1.5 — Contract tiers documentation

**Theme: Explicit tiering of envelope keys.**

`skills/kicad/references/output-schema.md` now opens with a "Contract Tiers" section categorizing every top-level envelope key into Tier 1 (standardized, stable across v1.4), Tier 2 (analyzer-specific body), or Tier 3 (compatibility residue). Tier 3 is empty for v1.4 — the clean break during Tracks 1.1-1.3 removed the prior residue.

Text lives in `gen_output_schema_md.py`'s HEADER template so regeneration preserves it.

### Track 1.4 — Schema compatibility metadata

**Theme: Structured deprecation + experimental-field tracking.**

New shared primitive `CompatBlock` in `analyzer_envelope.py` with three fields: `minimum_consumer_version: str`, `deprecated_fields: list[str]`, `experimental_fields: list[str]`. Every envelope has a new required `compat: CompatBlock` field sibling to `inputs`.

For v1.4, every envelope emits `minimum_consumer_version: "1.4.0"` with both lists empty — the clean break left nothing deprecated and nothing experimental. v1.5 will start populating the lists as fields are scheduled for removal or introduced as best-effort experiments.

New helper: `inputs_builder.build_compat(minimum_consumer_version, deprecated_fields, experimental_fields)` centralizes construction with v1.4-sensible defaults.

#### Breaking changes
- Every envelope gains a required `compat` field. External consumers validating `--schema` output must accept the new top-level key.

#### Unblocks
- Track 2 per-category datasheet schemas can now reference `minimum_consumer_version` when declaring their own shapes.
- v1.5 consumer API can refuse reads of `deprecated_fields` and warn on `experimental_fields` use.

### Track 1.3 — Formal inputs / provenance block

**Theme: Consistent SHA-256 provenance across every analyzer.**

New shared primitives `InputsBlock` and `UpstreamArtifact` in `analyzer_envelope.py`. Every envelope now carries a required `inputs` field: `source_files[]` + `source_hashes{}` + `run_id` + `config_hash` + `upstream_artifacts{}`.

New helpers: `run_id.py` generates sortable IDs like `20260418T123456Z-a1b2c3`. `inputs_builder.py` centralizes SHA computation and upstream-artifact construction.

Derivative analyzers (thermal, EMC, cross_analysis) populate `inputs.upstream_artifacts` with structured metadata (`path`, `sha256`, `schema_version`, `run_id`) about each prior-stage JSON they consume — enabling Track 2 datasheet cache audits and Track 3 Layer 2 review to walk the full provenance chain.

#### Breaking changes
- `schematic.file` and `pcb.file` top-level fields **REMOVED**. Consumers read `inputs.source_files[0]` instead.
- Every analyzer envelope gains a required `inputs` field. External consumers validating `--schema` output must accept the new top-level key.

#### Kept (parsed content, not provenance)
- `kicad_version`, `file_version`, `title_block` stay on schematic / PCB envelopes — they describe parsed design content, not provenance of what we read.

#### Added modules
- `skills/kicad/scripts/run_id.py` — run_id generator
- `skills/kicad/scripts/inputs_builder.py` — `build_inputs()` + `build_upstream_artifact()` helpers

### Track 1.2 — Findings / Assessments separation

**Theme: Distinguish informational measurements from actionable warnings.**

New shared primitive `Assessment` (Finding-shaped minus `severity` and `recommendation`) added to `analyzer_envelope.py`. Every envelope gains a top-level `assessments: list[Assessment]` field alongside `findings: list[Finding]`.

Thermal analyzer TH-DET entries (per-component junction-temperature estimates) migrated from `findings[]` to `assessments[]`. Other analyzers emit `assessments: []` — reserved for future measurement-style records.

#### Breaking changes
- `thermal.findings[]` no longer contains TH-DET entries. `thermal.summary.total_findings` drops correspondingly (counts rule findings only).
- `thermal.trust_summary` rolls up findings only — assessments are not trust-summarized (they are factual measurements, not judgments).
- Consumers that want the union of findings + assessments must read both lists.

#### Consumer updates
- `summarize_findings.py` reports an Assessments section alongside findings (rule_id + count, no severity column).
- `diff_analysis.py` diffs assessments (added / removed / unchanged). Thermal analyzer newly included in the diff dispatch.
- `analyze_thermal.py` result dict: renamed `thermal_assessments` → `assessments`; removed the merge-and-recompute block that previously folded TH-DET into findings.

#### Unblocks
- Track 3 (Layer 2 LLM review) operates on `findings[]` only — the separation gives it a stable interface free of informational clutter.

### Track 1.1 — Typed Analyzer Envelope SOT

**Theme: Single Source of Truth for Analyzer Output** — Python dataclasses replace hand-maintained `_get_schema()` dicts across 6 analyzers. One typed definition now drives `--schema` emission (as real JSON Schema Draft 2020-12), generated reference docs, and contract-test validation of live runtime output.

#### Typed envelope source of truth

Every analyzer's output shape is now declared as a Python dataclass with field metadata for descriptions and JSON name mapping. The same definition:

- Emits real JSON Schema Draft 2020-12 via `--schema`
- Is validated at test time by 51 contract tests against runtime analyzer output
- Generates `skills/kicad/references/output-schema.md` via `gen_output_schema_md.py`
- Runs in CI via the new `schema-contract` job

#### Breaking changes

- **`--schema` output shape** — all six analyzers (schematic, PCB, gerber, thermal, EMC, cross_analysis) now emit JSON Schema Draft 2020-12. Prior format was a descriptive-string dict keyed by field name. Any external consumer parsing `--schema` output as the old dict shape will break.
- **`schema_version` bumped 1.3.0 → 1.4.0** on every analyzer.
- **`trust_summary.by_confidence` aggregate key renamed** `datasheet-backed` → `datasheet_backed` (rollup only; per-finding `confidence` VALUE stays `datasheet-backed` with the hyphen).
- **`trust_summary.provenance_coverage_pct`** relaxed from `float` to `Optional[float]` — runtime has always emitted `null` when `total_findings == 0`; envelope now honestly reflects that. Consumers should accept null.
- **`ThermalSummary`** now declares 6 previously-undeclared board-level fields: `total_board_dissipation_w`, `hottest_component`, and four related board-thermal rollup fields.
- **Schematic envelope optional fields** — `_redirected_from` and `_stale_file_warning` moved to declared optional fields (via `field(metadata={"json_name": ...})`) rather than implicit runtime additions.

#### Closed issues

- **KH-323** — `pin_coverage_warnings` now a declared OPTIONAL field on `SchematicEnvelope`. Harness can remove the `_KNOWN_UNDOCUMENTED['schematic']` allow-list entry.

#### Added modules

- `skills/kicad/scripts/schema_codec.py` — dataclass → JSON Schema Draft 2020-12 converter. Stdlib-only. `dataclass_to_json_schema(cls)` + `emit_schema(cls)` CLI helper. Honors `field(metadata={"description": ..., "const": ..., "json_name": ...})`.
- `skills/kicad/scripts/analyzer_envelope.py` — shared envelope primitives (TrustSummary, Finding, BySeverity, TitleBlock, BomCoverage, ByConfidence, ByEvidenceSource).
- `skills/kicad/scripts/envelopes/*.py` — per-analyzer envelope dataclasses (schematic, pcb, gerber, thermal, cross_analysis).
- `skills/emc/scripts/emc_envelope.py` — EMC envelope dataclass.
- `skills/kicad/scripts/gen_output_schema_md.py` — regenerates `skills/kicad/references/output-schema.md` from dataclass introspection.

#### Test infrastructure

- `tests/contract/` — pytest contract tests validating `--schema` output (Draft 2020-12 conformance) and live analyzer output against its declared schema. Uses `tests/fixtures/simple-project/`.
- `requirements-dev.txt` — dev deps (`pytest`, `jsonschema`).
- `schema-contract` CI job runs `pytest tests/contract/` on every PR.

#### Forward pointer

Track 1.3 (structured provenance block) builds on this typed SOT foundation.

---

## v1.3.1 — 2026-05-11

**Theme: Bug fixes + PCB connectivity rewrite** — a patch release closing
issues reported against v1.3.0 and reworking the PCB copper-connectivity model.

### Fixes

- **`format-report.py` crash on dict-shaped `power_rails`** (#16, #20) — the
  report formatter assumed `power_rails` was a list of strings; it now handles
  the dict form emitted for rails with metadata.
- **KH-147 — LED-driver false positive** — `detect_led_drivers` flagged a
  current resistor as a current-limiting LED resistor even when its value
  string carried an unparseable suffix (e.g. `215k_0402_<MPN>` from importers
  that append package/MPN tags). An unparseable value now means "can't confirm
  the current-limiting role — skip" rather than a false finding.
- **Pad rotation sign** — corrected the rotation sign convention in PCB
  footprint parsing; **analysis-dir resolution** unified across analyzers.

### Changes

- **PCB connectivity rewrite** — `pcb_connectivity.py` reworked to a
  track-as-node model with compound-pad handling and `*.Cu` layer wildcards,
  improving island detection and plane-split accuracy.
- **`.kicad_pro` `top_level_sheets` support** (#19) — flat multi-page projects
  imported from Altium (which list pages in `top_level_sheets` rather than a
  sheet hierarchy) are now analyzed across all pages.
- **Python 3.10 minimum** — the v1.4 floor lands early in this patch; install
  guidance added for Claude Code, Codex, and Gemini.

#### Breaking changes
None.

---

## v1.3.0 — 2026-04-16

**Theme: Harmonized Analysis + Trust Infrastructure** — 168 commits making every analyzer speak the same format, every finding carry its own provenance, and the whole pipeline uniformly queryable, filterable, and auditable.

### Harmonized output across all analyzers

Every analyzer — schematic, PCB, Gerber, thermal, EMC, cross-analysis, SPICE, lifecycle — now produces the same top-level envelope:

```json
{
  "analyzer_type": "schematic",
  "schema_version": "1.3.0",
  "summary": { "by_severity": {...}, ... },
  "findings": [ {detector, rule_id, category, severity, confidence, ...} ],
  "trust_summary": { "total_findings": N, "by_confidence": {...}, ... }
}
```

The `signal_analysis` wrapper is gone. Subcircuit detections live in the same flat `findings[]` stream as validation checks, DFM rules, and audits. One schema to query, filter, and export.

- `finding_schema.py` — `make_finding()` factory, `Det` constants for all 60+ detectors, `get_findings()` / `group_findings()` consumer helpers
- All 75+ existing detectors migrated to the rich finding format
- 25 consumer files updated for the new layout
- `signal_analysis` wrapper removed from schematic output
- `confidence_map` removed — per-finding `confidence` is now canonical

### Trust infrastructure

Every finding carries its own trust metadata:

- **Confidence taxonomy** — `deterministic`, `heuristic`, `datasheet-backed`. Risk scores weight heuristic findings at 0.5x.
- **Evidence source taxonomy** — `parsed_schematic`, `parsed_pcb`, `datasheet_extraction`, `inference`, `heuristic_matching`, etc.
- **Provenance annotations** — `make_provenance()` calls on all 61 detectors (KH-263 Phase 1). Records which field was used, which datasheet was consulted, which inference chain led to the claim.
- **trust_summary** — rollup on every analyzer output: finding counts by confidence, by evidence source, datasheet coverage percentage.

Consumers (reports, what-if, release gate) now surface trust posture alongside findings.

### New detectors (22 total, across validation, domain, and audit families)

**Validation detectors** (`validation_detectors.py`):
- PU-001 pull-up/pull-down resistor presence
- VM-001 cross-domain voltage mismatch
- PR-001..004 protocol electrical validation (I2C, SPI, CAN, USB)
- PS-001 power sequencing dependency graph
- LR-001 LED resistor sizing
- FS-001 feedback network stability pre-check

**Domain detectors** (`domain_detectors.py`):
- WL-001 wireless modules (WiFi/BLE, LoRa, cellular, GPS)
- TF-001 transformer SMPS feedback (optocoupler + TL431)
- IA-001 I2C address conflicts
- SC-001 supercapacitor / energy harvesting
- PL-001 PWM LED dimming topology
- AH-001 audio headphone jack switch

**Audit detectors** (new pattern — banner-level findings that aggregate evidence across many components):
- SS-001 / SS-002 sourcing-gate audits (MPN coverage, BOM-line coverage)
- DS-001 / DS-002 / DS-003 datasheet-coverage audits
- RS-001 / RS-002 rail-source audit (jumper-aware trace from rails to regulators/sources)
- LB-001 label-alias audit (multi-label nets)
- PP-001 power-pin DC-path audit (IC power pin DC continuity to a rail)
- NT-001 unnamed-net annotation

### PCB intelligence

New `pcb_connectivity.py` — union-find copper connectivity graph built from pads, tracks, vias, and zone fills. Produces per-net island map with gap locations, disconnected pad pairs, and a full component graph (`--full` mode).

Six new cross-domain PCB checks consuming the connectivity graph:
- NR-001 critical net routing near board edges
- RP-002 return path continuity (plane gaps under classified signals)
- TW-001 trace width validation vs current (IPC-2152)
- PS-002 power supply island detection
- VS-002 voltage plane split detection (with signal-crossing analysis)
- DP-005 differential pair routing quality (via/layer/length asymmetry)

Seven new assembly/DFM checks:
- FD-001 fiducial presence
- TE-001 test point coverage
- OR-001 orientation consistency
- SK-001 silkscreen-on-pad overlap
- VP-001 via-in-pad tenting (`--full` only)
- BV-001 board-edge via clearance (`--full` only)
- KO-001 keepout violations

### Stage and audience filtering

All analyzers accept `--stage {schematic|layout|pre_fab|bring_up}` and `--audience {designer|reviewer|manager}` flags. Filter findings to what matters for each review phase. Stage readiness (`pass` / `needs_review` / `needs_work`) reported per phase.

### Datasheet pipeline

The datasheet workflow got its own top-level skill (`skills/datasheets/`), promoted from `skills/kicad/scripts/`:

- Structured per-MPN extraction cache in `datasheets/extracted/<MPN>.json`
- Heuristic page selection with TOC detection and keyword scoring
- Five-dimension quality scoring rubric
- Consumer helper API (`datasheet_features.py`) — returns None on cache miss / stale / low-score
- Cross-check extraction vs schematic usage (consistency verification)
- Trust gates on all consumers (thermal, SPICE, verifier) — extractions below score 6.0 are ignored

### Cross-analysis

`cross_analysis.py` — consumes schematic + PCB JSON, runs six cross-domain checks:
- CC-001 connector current capacity vs trace width
- EG-001 ESD coverage gap analysis
- DA-001 decoupling strategy adequacy
- XV-001 / XV-002 / XV-003 schematic/PCB cross-validation

### KiCad 10 format compatibility

- KH-318 PCB via type detection — fixed decade-old bug where `via["type"]` was always None. Now correctly classifies blind/buried/micro (buried added in KiCad 10 file version 20250926).
- KH-319 `(hide yes)` boolean handling — hidden pins on schematics saved by KiCad 9.0+ now correctly detected.

### Schema hardening (Batch 20)

- `schema_version: "1.3.0"` on every analyzer output
- Severity normalization (removed raw `critical/high/medium/low/info` aliases in favor of canonical severities)
- `confidence_map` field removed (replaced by per-finding `confidence`)
- Legacy `group_findings_legacy()` / `DETECTOR_TO_LEGACY_KEY` removed from first-party code
- `--schema` output synced to match real emitted JSON on all 8 analyzer types
- Deterministic `findings[]` ordering + stable `detection_id` (KH-316)

### Tools

- `summarize_findings.py` — cross-run finding summary. Reads the current analysis run, groups findings by rule_id, prints a severity × count table. `--top`, `--severity`, `--json` flags.
- `export_issues.py` — finding-to-GitHub-Issues export. Structured body, label-based dedup, severity/rule-id filters, dry-run by default.
- `--mpn-list FILE` on all four distributor sync scripts (KH-312) — batch datasheet sync without a KiCad project. Filters via `is_real_mpn()`, de-duplicates, skips blank lines and `#` comments.
- `analyze_thermal.py --schema` — rounds out the `--schema` coverage on all analyzers.

### Bugfixes (33+ KH-* issues closed)

Highlights:

- KH-311, KH-313 — EMC detector crashes on edge-case input
- KH-314 — thermal `--schema` support
- KH-315 — hierarchy_context schema drift
- KH-316 — deterministic findings[] ordering
- KH-317 — XT-001 diff-pair suppression path (session-10 regression)
- KH-318 / KH-319 — KiCad 10 format-compat (above)
- KH-312 — `--mpn-list` batch mode (above)
- KH-283, KH-284, KH-285, KH-286 — PCB analyzer crashes (crystal, netclass, pad position, rich-format migration)
- KH-263 Phase 1 — provenance annotation rollout

See the issue tracker (harness ISSUES.md / FIXED.md) for the complete list with root causes.

### Test corpus

- 5,829 repos, 2M+ regression assertions at 99.98% pass
- 972 unit tests, 0 failures
- Smoke cross-section (27 repos, 16,434 runs) green after KH-318/KH-319
- quick_200 cross-section (275 repos, 411,198 assertions) green
- Schema drift regression test covers all 8 analyzers (permanent since session 10)

### Known limitations shipped with v1.3

- `group_findings_legacy()` removed from first-party code but internal consumers (`what_if.py`, `diff_analysis.py`) still use a compat shim pending v1.4 Priority 0 modernization
- EMC and thermal `summary` retain raw `critical/high/medium/low/info` counts alongside `by_severity` for consumer migration
- Schematic and PCB outputs have deterministic top-level `findings[]` ordering, but nested-list ordering inside findings (e.g., `load_caps` under DO-DET) is not yet fully deterministic — v1.4 item
- `fab_release_gate.py` aggregates 4 analyzers (schematic, PCB, thermal, EMC), not cross_analysis — v1.4 enhancement

---

## v1.2.0 — 2026-04-09

**Theme: Trust + Reach** — 102 commits making the engine trustworthy to teams and reachable from both platforms.

### New skill: kidoc (beta)

Professional engineering documentation from KiCad projects. Auto-runs all analyses, renders schematics and PCB layouts, generates publication-quality figures, and produces markdown scaffolds with auto-updating data sections and narrative placeholders. Early skill with rough edges — actively developed.

- 8 report types: Hardware Design Description, CE Technical File, Design Review, Interface Control Document, Manufacturing Transfer, Schematic Review, Power Analysis, EMC Report
- Custom reports via `--spec` JSON files
- Output formats: PDF (ReportLab), DOCX (python-docx), ODT (odfpy), HTML, Markdown
- Schematic SVG renderer with KiCad-parity colors, font scaling, pin text, net annotations, crop/focus/highlight
- PCB layout renderer with 6 layer presets, net highlighting, crop, annotations
- 12 publication-quality figure generators: power tree, architecture, bus topology, connector pinouts, thermal margin, EMC severity, SPICE validation, Monte Carlo distributions
- Datasheet integration: comparison tables, pin audits, spec summaries
- Narrative engine: per-section context builder with writing guidance
- Hash-based figure caching — unchanged data skips re-render

### New detectors (15 domain-specific)

Extracted domain-specific detectors into `domain_detectors.py` (~4,500 LOC) alongside core `signal_detectors.py` (~3,100 LOC). 40+ total schematic detectors (was 25 in v1.0).

| Detector | What it finds |
|----------|---------------|
| ESD protection audit | Cross-references every external connector with TVS/ESD devices; flags unprotected pins |
| USB-C CC validation | Verifies 5.1k pull-downs on CC1/CC2; detects PD controller ICs as alternative |
| Debug interfaces | Detects SWD/JTAG connectors, verifies MCU connections |
| Power path / load switches | Load switch ICs, ideal diode / power MUX, USB PD controllers |
| ADC signal conditioning | Voltage references, anti-alias filters, input scaling |
| Reset / supervisor | Supervisor ICs, watchdog timers, RC reset circuits |
| Clock distribution | PLL / clock generators, oscillator outputs, reference crystal matching |
| Display / touch | Display drivers, backlight drivers, touch controller ICs |
| Sensor fusion | IMU / accelerometer / gyro / magnetometer / barometer ICs, interrupt connections |
| Level shifters | TXB/TXS ICs, discrete BSS138-based, voltage domain verification |
| Audio circuits | Amplifier ICs, codec chips, speaker impedance matching |
| LED driver ICs | PWM / matrix / constant-current drivers |
| RTC circuits | RTC ICs, backup battery detection, crystal pairing |
| LED lighting audit | Chain tracing (5 hops), current limiting resistor verification, multi-pin exclusion |
| Thermocouple / RTD | Thermocouple amplifiers, RTD interfaces, cold junction compensation |
| Power sequencing | Power-good daisy chains, enable chain validation, cross-rail dependencies |
| LVDS interfaces | FPD-Link, DS90, SN65LVDS families with serializer/deserializer classification |

### First-class Codex support

- `.agents/skills/` with symlinks to all 11 skills for auto-discovery
- `.agents/plugins/marketplace.json` for Codex marketplace browsing
- Enriched `.codex-plugin/plugin.json` with full metadata
- Agent-neutral language across all SKILL.md files and references
- README presents Claude Code and Codex as equal install paths
- GitHub Action docs cover both `claude-code-action` and `codex-action`

### Project config and suppressions

- `.kicad-happy.json` project config: compliance target, derating profile, preferred suppliers, board class, rail overrides, BOM conventions
- Per-finding suppressions with reasons: `suppress: [{rule: "DC-001", ref: "C5", reason: "intentional"}]`
- Suppressed findings listed but marked, not hidden; active vs suppressed counts in summary
- Cascading config: project-level merges with user-level `~/.kicad-happy.json`
- Design intent auto-detection (hobby/consumer/industrial/medical/automotive/aerospace)
- IPC class detection from fab notes with class-aware DFM thresholds

### Report improvements

- **Per-finding confidence labels**: deterministic, datasheet-backed, heuristic, AI-inferred
- **Missing information section**: separates "I don't know" from "there's a problem"
- **Top-risk summary**: top 3 respin risks, bring-up blockers, and manufacturing blockers
- **Fabrication release gate**: 8-category "ready for fab?" check (routing, BOM, DFM, documentation, schematic-PCB consistency, Gerbers, thermal, EMC)

### Schematic-to-PCB cross-verification

New `cross_verify.py` with 7 cross-checks:
- Component reference bidirectional matching (orphans, missing, value mismatches, DNP conflicts)
- Differential pair length matching with per-protocol tolerances (USB 2mm, Ethernet 5mm, HDMI 1mm)
- Differential pair intra-pair skew check per protocol
- Power trace width assessment per regulator output rail
- Decoupling cap placement distance cross-check
- Bus routing advisory (signal lengths, SPI clock-to-data skew)
- Thermal via adequacy check

### Protocol electrical parameter checks

Complete coverage across all major protocols:
- **I2C**: Pull-up rise time validation, speed mode assessment, open-drain VOL compatibility, bus current budget
- **SPI**: Chip select conflict detection, device loading advisory, signal integrity (series termination)
- **UART**: TX/RX crossover verification, RS-232 transceiver detection with charge pump cap check
- **USB**: CC resistor validation (5.1k sink, source levels), D+/D- series resistors, VBUS capacitor sizing
- **Ethernet**: Bob Smith termination detection, magnetics/impedance advisory
- **HDMI**: 100ohm TMDS differential termination check
- **CAN**: 120ohm termination detection

### What-if enhancements

- **Sweep tables**: `R5=1k,2.2k,4.7k,10k` (comma list) and `R5=1k..100k:10` (log range) with markdown table output
- **Tolerance analysis**: `R5=4.7k+-5%` worst-case corner analysis (2^N combinations)
- **Fix suggestions**: `--fix voltage_dividers[0] --target 3.3` with E12/E24/E96 snapping
- **EMC impact preview**: `--emc` runs analyze_emc.py on patched JSON, diffs findings
- **PCB parasitic awareness**: `--pcb` with auto-discovery, trace R/L injection, footprint compatibility

### Detection schema

Centralized all per-detection-type metadata into `detection_schema.py`. Eliminated 4 hard-coded consumer-side registries (`_DERIVED_FIELDS`, `_recalc_derived`, `SIGNAL_REGISTRY`, `PRIMARY_METRIC`). Adding a new detection type is now 1 schema entry instead of 4-file edits.

### Diff analysis improvements

- **Cache integration**: `--analysis-dir` / `--run` for diffing runs from analysis cache
- **Multi-run trends**: `--trend N` shows metric evolution across last N runs
- **Change attribution**: "cutoff_hz changed because R5 went from 1k to 4.7k"
- **Regression detection**: flags new ERC warnings, removed protections, SPICE pass-to-fail, EMC score increases
- **Stable detection IDs**: hash-based `detection_id` on every signal detection for ref-renumbering resilience

### Analysis enrichment (complete)

Phase 1-4 enrichment across schematic, PCB, and EMC outputs:
- Bus electrical parameters: I2C speed mode, voltage, pull-up ohms; CAN termination; bus device dicts with controller field
- Power dissipation for switching regulators (buck/boost/buck-boost with efficiency estimates)
- Crystal load cap validation (target, error%, ok/marginal/out_of_spec)
- ESD device details on connector audit entries
- Decoupling proximity matrix in PCB output
- Switching loop area pre-computation in PCB output (via --schematic flag)
- EMC category summary pre-rollup

### Datasheet verification bridge

New `datasheet_verify.py` bridges extracted datasheet data with schematic analysis:
- Pin voltage abs_max violation (CRITICAL) and operating range exceeded (HIGH/MEDIUM)
- Missing required external components per datasheet pin specs
- Per-IC decoupling verification against application circuit recommendations
- Activates automatically when `datasheets/extracted/` cache exists

### Professional quick wins

- Fab notes completeness check (IPC class, surface finish, thickness, copper weight, material)
- Silkscreen completeness audit (revision, board name, ref visibility, connector labels, polarity)
- BOM lock verification (MPN coverage %, missing MPNs, generic values)
- Connector ground pin distribution (flag >4 signal pins per ground)
- Certification requirement identification (FCC/CE/IEC/UL from detected RF, battery, USB, Ethernet, high voltage)

### Analysis cache integration

All analyzers now support `--analysis-dir` for automatic cache management:
- Timestamped run folders with manifest tracking
- Copy-forward of unchanged outputs between runs
- Automatic new-run vs overwrite-current decision based on diff severity
- Pre-analysis datasheet sync prompt in skill workflow

### Sub-sheet detection (KH-228)

Detection rate improved from 34% to 99% using `.kicad_pro` stem matching as primary heuristic. Zero false positives on root schematics.

### Registry trust & CI

- GitHub Actions CI workflow (py_compile on Python 3.8 + 3.12)
- CODE_OF_CONDUCT.md (Contributor Covenant v2.1)
- Dependabot for GitHub Actions version tracking
- SECURITY.md moved to `.github/` for scanner compatibility
- Security architecture documentation in SKILL.md (Snyk W011 mitigation)

### Additional analysis improvements

- **Hierarchical context for sub-sheets**: automatic root schematic discovery and cross-sheet net resolution when analyzing individual sub-sheets
- **Sleep current estimation**: realistic vs worst-case analysis, per-rail breakdown with EN pin detection and GPIO state inference
- **Keepout zone analysis**: surface area calculation, ESD IC decoupling proximity checks, touch pad GND clearance verification
- **Lifecycle audit integration**: wired into analyzer via `--lifecycle` flag, queries 4 distributor APIs
- **Technical debt cleanup**: shared detector helpers (`detector_helpers.py`), hoisted 40+ deferred imports, consolidated duplicate calculations, tightened exception handling
- **`.kicad_pro` / `.kicad_dru` / library table parsing**: net classes, design rules, text variables from project files

### E-series standard values

- E12, E24, E96 decade tables in `kicad_utils.py`
- `snap_to_e_series()` function for component value snapping
- Used by what-if fix suggestions and EMC decoupling recommendations

### Bugfixes (25 issues)

KH-194 through KH-228 — most discovered via automated Layer 3 LLM batch review:

- KH-194: ESD audit "can" word boundary matching "scan"
- KH-195: USBPDSINK01 assertion update for PD controller detection
- KH-196: Bare capacitor values parsed as Farads in inrush/PDN calculations
- KH-197: Key matrix topology false positives (19 boards fixed)
- KH-198: LC filter reference collision in multi-project schematics
- KH-199/200: None rail names crash power_tree and narrative
- KH-204: power_rails uses UUID sheet paths instead of human-readable names
- KH-206: Global labels with different names merged into one net
- KH-207: Legacy KiCad 5 matrix decomposition producing wrong pin positions
- KH-208: Component type classification ignoring lib_id for Connector/Sensor/Motor/CircuitBreaker
- KH-209: Power rails with nnVn naming pattern (3V3, 12V0) classified as signal
- KH-210: SPI chip select detection missing CSN/NCS/SSEL patterns
- KH-211: pin_nets filtering out unnamed nets (hiding sub-sheet connections)
- KH-212: Bare capacitor values <1.0 parsed as Farads instead of microfarads
- KH-213: P-MOSFET detection missing PMOS/P-MOS/P-MOSFET keyword variants
- KH-214: INA2xx power monitors misclassified as opamp circuits
- KH-215: LM2576/LM2596 switching bucks classified as LDO
- KH-216: Multi-unit IC pin_nets showing wrong unit's pins
- KH-217: Crystal frequency parsing case-sensitive (kHZ/MHZ not matched)
- KH-218: Vref heuristic wrong for TPS62912, TPS73601, LM22676
- KH-219: Load switches classified as LDO topology
- KH-220: Active oscillators with custom lib symbols misclassified as connector
- KH-221: Opamp TIA feedback classified as compensator; false voltage dividers
- KH-222: Multi-unit symbol duplication in led_audit/sleep_current/usb_compliance
- KH-223: Power sequencing cascade not resolved (overbar pin name matching)
- KH-224: Multi-unit IC power_domains only showing one unit's rails
- KH-225: Charge pump LM2664 classified as LDO (now charge_pump topology)
- KH-226: NUCLEO dev board module classified as switching regulator
- KH-227: Logic gates misclassified as level_shifter_ic
- KH-228: detect_sub_sheet only identifying 34% of sub-sheets
- AP63357/AP632xx Vref entries added (0.8V)
- EMC IO-001 jumper false positive exclusion

### Validation

- 681,000+ schematic + 517,000+ EMC regression assertions at 100% pass rate
- 5,829 repos, 40+ schematic detectors, 42 EMC rules, 17 SPICE subcircuit types
- 400+ unit tests across 22 test files
- 0 open issues at release
- 102 commits since v1.1.0

---

## v1.1.0 — 2026-04-02

**EMC Pre-Compliance + Analysis Toolkit**

### New skill: EMC pre-compliance

42 rule checks across 17 categories predicting EMC test failures from schematic and PCB data. SPICE-enhanced when ngspice is available. Covers FCC, CISPR, automotive, and military standards.

| Category | Rule IDs |
|----------|----------|
| Ground plane integrity | GP-001, GP-002 |
| Decoupling | DC-001 through DC-005 |
| I/O filtering | IO-001 through IO-003 |
| Switching harmonics | SW-001, SW-002 |
| Clock routing | CK-001 through CK-004 |
| Differential pairs | DP-001, DP-002 |
| PDN impedance | PD-001 through PD-004 |
| ESD paths | ES-001 |
| Via stitching | VS-001 |
| Board edge radiation | BE-001 |
| Thermal-EMC coupling | TE-001 |
| Shielding | SH-001 |
| Crosstalk | XT-001, XT-002 |
| Connector filtering | CF-001 |
| Return path continuity | RP-001 |
| Cavity resonance | CR-001 |
| Component placement | CP-001 |

SPICE enhancements: lumped and distributed PDN impedance sweep, EMI filter insertion loss verification, switching harmonic FFT via Goertzel algorithm, capacitor suggestion verification.

### New analysis tools

- **Monte Carlo tolerance analysis** — `--monte-carlo N` runs N simulations with randomized component values. Reports 3-sigma bounds and per-component sensitivity (Pearson r-squared).
- **Design diff** — compares two analysis JSONs, reports component/signal/EMC/SPICE changes. GitHub Action `diff-base: true` for automatic PR comparison.
- **Thermal hotspot estimation** — junction temperature for LDOs, switching regulators, shunt resistors. Package theta-JA lookup, thermal via correction, proximity warnings. 7 rule IDs (TS-001..005, TP-001..002).
- **What-if parameter sweep** — patches component values, recalculates derived fields, optional SPICE re-simulation.

### Plugin distribution

- Published on official Anthropic Claude Code marketplace
- Install: `/plugin marketplace add aklofas/kicad-happy`

### Code audit (22 fixes)

3 critical, 9 high, 6 medium, 4 low severity fixes discovered during comprehensive code audit:

- **Critical**: Trace inductance formula 25x overestimate, circular board bounding box wrong, inner-layer traces mapped to wrong reference plane
- **High**: PDN target impedance 2x too lenient, Goertzel normalization missing 2x factor, two-digit regulator suffix parser (LM2596-12 read as 1.2V), operator precedence in decoupling shared nets, courtyard shapes silently dropped, GP-002 ignoring 2-layer boards, via stitching counting all vias (not just ground), unknown SMPS skipping EMC checks, Tier 2 functions not using AnalysisContext
- **Medium**: No-connect sheet collision, rail voltage estimation duplication, distributed PDN magnitude addition, PCB --full mode re-parsing, zone fill detection KiCad 9/10, layer alias type guard, ground net name matching, SH-001 INFO noise, DC bias derating

### Validation

- 6,853 EMC analyses across 1,035 repos (zero crashes)
- 96 equations verified against primary sources
- 404,558 regression assertions at 100% pass rate
- 30,646 SPICE simulations

---

## v1.0 — 2026-03-31

**First Stable Release**

The first production-ready release. Every piece of the analysis pipeline — schematic parsing, PCB layout review, Gerber verification, SPICE simulation, datasheet cross-referencing, BOM sourcing, and manufacturing prep — built and tested against 1,035 real-world KiCad projects.

### Schematic analysis

- S-expression parser for KiCad 5-10 `.kicad_sch` and legacy `.sch` files
- 25 subcircuit detectors: regulators (buck/boost/LDO), filters (RC/LC/pi/notch), opamps, H-bridges, rectifier bridges, protection circuits, bus protocols, crystal oscillators, current sense, decoupling, voltage dividers
- Mathematical verification: feedback divider calculations, filter cutoff frequencies, power dissipation, bias current paths
- Voltage derating: ceramic (50%), electrolytic (80%), tantalum capacitors; IC absolute max; resistor power. Commercial, military, and automotive profiles.
- Protocol validation: I2C pull-up value and rise time, SPI chip select counts, UART voltage domain crossing, CAN termination
- Op-amp checks: bias current paths, capacitive output loading, high-impedance feedback, unused channels

### PCB layout analysis

- Footprint parsing, track/via/zone analysis, thermal management, DFM scoring
- Thermal via adequacy per pad
- Impedance calculation from stackup parameters
- Differential pair matching and proximity/crosstalk analysis
- Zone stitching, tombstoning risk, courtyard overlap detection

### SPICE simulation

- Auto-generated testbenches for 17 subcircuit types
- Per-part behavioral models (~100 opamps)
- PCB parasitic injection (trace resistance, via inductance)
- Multi-simulator: ngspice, LTspice, Xyce

### Datasheet infrastructure

- Structured extraction cache with quality scoring (5-dimension rubric)
- Heuristic page selection for large PDFs
- DigiKey API as primary datasheet source (direct PDF URLs)
- SPICE spec integration from extracted data

### Component sourcing

- DigiKey (OAuth 2.0), Mouser (API key), LCSC (jlcsearch, no auth), element14/Newark/Farnell
- Per-supplier order file export, pricing comparison
- Datasheet sync: 96% download success rate across corpus

### Manufacturing

- JLCPCB and PCBWay format export (BOM + CPL)
- Design rule validation per fab house
- Basic vs extended parts classification (JLCPCB)
- Rotation offset tables

### Lifecycle audit

- Component EOL/NRND/obsolescence alerts from 4 distributor APIs
- Temperature grade auditing (commercial/industrial/automotive/military)
- Alternative part suggestions

### Gerber verification

- Layer identification, alignment checks, drill analysis
- Zip archive scanning
- Mixed plating detection, NPTH classification

### GitHub Action

- Automated PR reviews on KiCad file changes
- Two-tier: deterministic analysis (free) + optional AI review via Claude
- Commit status checks with findings summary

### KiCad support

- KiCad 5, 6, 7, 8, 9, 10
- Legacy `.sch` format
- Single-sheet and multi-sheet hierarchical designs
- Integer and string net ID formats (KiCad 10 change)

### Validation

- 1,035 repos, 6,845 schematic files, 3,498 PCB files, 1,050 Gerber directories
- 312,956 components parsed, 531,418 nets traced
- 294,000+ regression assertions at 100% pass rate
- 30,646 SPICE simulations across 17 subcircuit types
