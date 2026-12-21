"""The S-expression tokenizer follows KiCad's lexer (common/dsnlexer.cpp)."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))

from kicad_core.sexp import (find_all, get_properties, get_property, get_value, has_flag,
                              is_net_code, parse, parse_checked, raw_text)


class QuoteInsideAtomTest(unittest.TestCase):
    def test_quote_inside_atom_stays_in_the_atom(self):
        self.assertEqual(parse('(a (b 1.3"-128x64 (c d)))'),
                         ['a', ['b', '1.3"-128x64', ['c', 'd']]])

    def test_trailing_quotes_stay_in_the_atom(self):
        self.assertEqual(parse('(fp_text value FIDUCIAL"" (at 0 0))')[2], 'FIDUCIAL""')

    def test_footprint_after_such_an_atom_survives(self):
        board = parse(
            '(kicad_pcb (module A (layer F.Cu) (fp_text value 0.96"_OLED (at 0 0)))'
            ' (module B (layer F.Cu) (fp_text value 10k (at 1 1))))')
        self.assertEqual(len(find_all(board, "module")), 2)

    def test_nul_is_whitespace(self):
        self.assertEqual(parse('(a 0.1\x00\x00 b)'), ['a', '0.1', 'b'])


class CommentTest(unittest.TestCase):
    def test_hash_comment_only_at_line_start(self):
        self.assertEqual(parse('(a\n  # comment\n (b #x) c)'), ['a', ['b', '#x'], 'c'])

    def test_hash_inside_an_atom(self):
        self.assertEqual(parse('(net 1 /#OVERVOLTAGE)'), ['net', '1', '/#OVERVOLTAGE'])


class EscapeTest(unittest.TestCase):
    def test_c_escapes(self):
        self.assertEqual(parse(r'(a "x\ay\101\x41\q")'), ['a', 'x\x07yAA\\q'])

    def test_hex_escapes_decode_as_utf8_bytes(self):
        self.assertEqual(parse(r'(a "\xC3\xA9")'), ['a', 'é'])

    def test_existing_escapes(self):
        self.assertEqual(parse(r'(a "p\\q\"r\ns")'), ['a', 'p\\q"r\ns'])


class KeywordTest(unittest.TestCase):
    def test_quoted_private_is_a_name(self):
        n = parse('(s (property "private" "v") (property private "Name" "V2"))')
        self.assertEqual(get_property(n, "private"), "v")
        self.assertEqual(get_property(n, "Name"), "V2")
        self.assertEqual(get_properties(n), {"private": "v", "name": "V2"})

    def test_quoted_hide_is_not_a_flag(self):
        self.assertFalse(has_flag(parse('(t x "hide")'), "hide"))
        self.assertTrue(has_flag(parse('(t x hide)'), "hide"))

    def test_hide_without_value_is_hidden(self):
        self.assertTrue(has_flag(parse('(fp_text user x (hide))'), "hide"))
        self.assertFalse(has_flag(parse('(fp_text user x (hide no))'), "hide"))
        self.assertTrue(has_flag(parse('(fp_text user x (hide yes))'), "hide"))


class NetCodeTest(unittest.TestCase):
    """A net reference written as an unquoted integer is a net code; quoted, it is a name."""

    def test_unquoted_integers_are_net_codes(self):
        self.assertTrue(is_net_code(parse('(net 0)')[1]))
        self.assertTrue(is_net_code(parse('(net -12)')[1]))

    def test_quoted_or_named_references_are_not_codes(self):
        for text in ('(net "0")', '(net "+5")', '(net GND)', '(net "GND")'):
            with self.subTest(text=text):
                self.assertFalse(is_net_code(parse(text)[1]))

    def test_marked_token_reads_as_plain_text(self):
        node = parse('(net "0")')
        tok = node[1]
        self.assertIsNot(type(tok), str)  # the quoting is kept ...
        self.assertEqual(tok, "0")        # ... and every reader sees the text
        self.assertEqual(hash(tok), hash("0"))
        self.assertIs(type(str(tok)), str)
        self.assertIs(type(raw_text(tok)), str)
        self.assertIs(type(get_value(["seg", node], "net")), str)
        self.assertEqual(json.dumps(tok), '"0"')

    def test_only_the_token_after_net_is_marked(self):
        self.assertIsNot(type(parse('(net "5")')[1]), str)
        self.assertIs(type(parse('(pad "1")')[1]), str)
        self.assertIs(type(parse('(net 5 "5")')[2]), str)


class UnterminatedQuoteTest(unittest.TestCase):
    """Pins the behaviour before the token-rule change: the open string runs to the end."""

    def test_unterminated_quote_at_end_of_file(self):
        self.assertEqual(parse('(a "xyz'), ['a', 'xyz'])
        self.assertEqual(parse('(a (b "x\\'), ['a', ['b', 'x\\']])
        self.assertEqual(parse('(a "x\\"'), ['a', 'x"'])


class PointCoercionTest(unittest.TestCase):
    """A point item that is not a finite number is read as 0 with one problem line
    (kicad-cli 10.0.8 refuses such a file)."""

    def test_nan_x_is_read_as_zero(self):
        tree, problem = parse_checked('(kicad_sch (symbol (at nan 1 0)))')
        self.assertEqual(tree, ['kicad_sch', ['symbol', ['at', '0', '1', '0']]])
        self.assertTrue(problem.startswith("invalid coordinate (at nan 1 0)"), problem)
        self.assertTrue(problem.endswith("read as 0 (1 point(s))"), problem)

    def test_each_bad_form_is_read_as_zero(self):
        cases = {
            '(a (at inf 1 0))': ['a', ['at', '0', '1', '0']],
            '(a (at -inf 1 0))': ['a', ['at', '0', '1', '0']],
            '(a (at abc 1 0))': ['a', ['at', '0', '1', '0']],
            '(a (pts (xy 1 nan)))': ['a', ['pts', ['xy', '1', '0']]],
            '(a (start nan 2))': ['a', ['start', '0', '2']],
            '(a (at 1 2 nan))': ['a', ['at', '1', '2', '0']],
            '(a (end 1 Infinity) (mid NaN 2) (center 3 -nan))':
                ['a', ['end', '1', '0'], ['mid', '0', '2'], ['center', '3', '0']],
        }
        for text, want in cases.items():
            with self.subTest(text=text):
                tree, problem = parse_checked(text)
                self.assertEqual(tree, want)
                self.assertTrue(problem.startswith("invalid coordinate ("), problem)

    def test_count_names_the_first_point(self):
        _tree, problem = parse_checked('(a (at 1 nan) (xy inf 2) (start 3 4))')
        self.assertEqual(problem, "invalid coordinate (at 1 nan) read as 0 (2 point(s))")

    def test_valid_points_are_left_alone(self):
        for text in ('(a (at 1e3 -2. 90))',
                     '(fp_text reference "R1" (at 0 -1.5 90 unlocked))',
                     '(a (at 0 0 unlocked))',
                     '(model "x.wrl" (at (xyz 0 0 0)))',
                     '((a b) c)',
                     '(a (xy 1e-3 2E5))',
                     '(a (at +1 .5 -0))',
                     '(a (start 1 2 ltcorner))'):
            with self.subTest(text=text):
                tree, problem = parse_checked(text)
                self.assertIsNone(problem)
                self.assertEqual(tree, parse(text))

    def test_text_lists_keep_non_finite_text(self):
        tree, problem = parse_checked('(a (width nan) (property "at" "nan") (at "x" 1))')
        self.assertEqual(tree, ['a', ['width', '0'], ['property', 'at', 'nan'], ['at', '0', '1']])
        self.assertEqual(problem, 'invalid coordinate (at x 1) read as 0 (1 point(s)); '
                                  'invalid number (width nan) read as 0 (1 value(s))')

    def test_overflow_and_two_points_are_read_as_zero(self):
        for text, want in (('(a (xy 1e400 2))', ['a', ['xy', '0', '2']]),
                           ('(a (start 1.2.3 4))', ['a', ['start', '0', '4']]),
                           ('(a (at 1 2 1.2.3))', ['a', ['at', '1', '2', '0']]),
                           ('(a (end --5 1))', ['a', ['end', '0', '1']]),
                           (f'(a (mid 3 {"9" * 400}))', ['a', ['mid', '3', '0']])):
            with self.subTest(text=text[:40]):
                tree, problem = parse_checked(text)
                self.assertEqual(tree, want)
                self.assertTrue(problem.startswith("invalid coordinate ("), problem)

    def test_follows_a_nesting_problem(self):
        _tree, problem = parse_checked('(a (at nan 1) ' + '(' * 300 + ')' * 300 + ')')
        self.assertTrue(problem.startswith("lists nest deeper than"), problem)
        self.assertIn("; invalid coordinate (at nan 1)", problem)

    def test_truncation_wins(self):
        self.assertEqual(parse_checked('(a (at nan 1) (b')[1], "the file ends inside an open list")


class NumberCoercionTest(unittest.TestCase):
    """A size, width, clearance or angle written as a number that is not a finite one is
    read as 0 with one problem line (kicad-cli 10.0.8 refuses such a file); keywords and
    finite numbers are left alone."""

    def test_bad_numbers_are_read_as_zero(self):
        tree, problem = parse_checked('(a (width nan) (size inf 1) (drill oval 1.2.3 1) '
                                      '(min_thickness 1e400) (angle -Infinity))')
        self.assertEqual(tree, ['a', ['width', '0'], ['size', '0', '1'], ['drill', 'oval', '0', '1'],
                                ['min_thickness', '0'], ['angle', '0']])
        self.assertEqual(problem, "invalid number (width nan) read as 0 (5 value(s))")
        for bad in ("+NaN", "--5", "1e", "0x10", "9" * 400, "-", " nan "):
            with self.subTest(bad=bad[:20]):
                tree, problem = parse_checked(f'(a (clearance "{bad}"))')
                self.assertEqual(tree, ['a', ['clearance', '0']])
                self.assertEqual(problem,
                                 f"invalid number (clearance {bad[:20]}) read as 0 (1 value(s))")

    def test_good_numbers_and_words_are_left_alone(self):
        for text in ('(a (width 0.1) (size 1e-3 2E5) (drill oval 1 2) (angle -90.))',
                     '(a (clearance .2) (thickness +1.6) (offset -0 0))',
                     '(a (thickness 0.1 locked) (width default) (drill (offset 0.1 0.2)))',
                     '(a (rev 1.2.3) (date 16.07.2020) (gr_text 2019.02.15) (net nan))'):
            with self.subTest(text=text):
                tree, problem = parse_checked(text)
                self.assertIsNone(problem)
                self.assertEqual(tree, parse(text))
        self.assertEqual(parse('(a (thickness 0.1 locked) (rev 1.2.3))'),
                         ['a', ['thickness', '0.1', 'locked'], ['rev', '1.2.3']])


if __name__ == "__main__":
    unittest.main()
