"""Static invariants and numerical examples for Crypto Dominance Flow. Does NOT execute Pine.

The dominance indicator is Flow v2 with other symbols and without the host division, so the Flow v2 checks
that still apply are reused from ../1-125-flow-v2/validate.py against this source.
"""
from pathlib import Path
import difflib
import importlib.util
import re
import sys
import unittest

# Importing the Flow v2 validator must not leave a __pycache__ folder in that directory.
sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SOURCE = (HERE / 'crypto_dominance.pine').read_text(encoding='utf-8')
FLOW = (ROOT / '1-125-flow-v2' / 'crypto_flow_v2.pine').read_text(encoding='utf-8')
GROUPS = {'1-10': 8, '11-50': 32, '51-100': 40, '101-125': 22}

_spec = importlib.util.spec_from_file_location('flow_v2_validate', ROOT / '1-125-flow-v2' / 'validate.py')
flow = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(flow)
# The reused Flow v2 checks read the module-level SOURCE.
flow.SOURCE = SOURCE


def members(text):
    out = []
    for symbols, ticks, ranks in zip(re.findall(r'symbols := array.from\(([^\n]+)\)', text),
                                     re.findall(r'ticks := array.from\(([^\n]+)\)', text),
                                     re.findall(r'ranks := array.from\(([^\n]+)\)', text)):
        out.append(list(zip(re.findall(r'\d+', ranks), re.findall(r'"([^"]+)"', ticks), re.findall(r'"([^"]+)"', symbols))))
    return out


class DominanceContract(unittest.TestCase):
    def test_same_membership_as_flow_v2_as_dominance_indices(self):
        old, new = members(FLOW), members(SOURCE)
        self.assertEqual([len(g) for g in new], list(GROUPS.values()))
        for old_group, new_group in zip(old, new):
            for (rank, tick, symbol), (new_rank, new_tick, new_symbol) in zip(old_group, new_group):
                self.assertEqual((new_rank, new_tick), (rank, tick))
                # CRYPTO:<coin>USD becomes CRYPTOCAP:<coin>.D with the same <coin>.
                base = re.fullmatch(r'CRYPTO:([A-Z0-9]+)USD', symbol).group(1)
                self.assertEqual(new_symbol, f'CRYPTOCAP:{base}.D')
        self.assertEqual(len({s for g in new for _, _, s in g}), 102)
        # Every group stays within the 40 unique request.*() calls of plans below Ultimate.
        self.assertLessEqual(max(GROUPS.values()), 40)

    def test_names_checked_on_tradingview(self):
        # 2026-12-16: the first eight came back from anonymous fetches with 15m data, while CRYPTOCAP:HYPE.D and
        # CRYPTOCAP:TAO.D were invalid symbols. CCCA and GRAM were confirmed by the user on TradingView.
        symbols = {s for g in members(SOURCE) for _, _, s in g}
        for name in ('HYPEH', 'TAOB', 'MEMECORE', 'BIANRENSHENG', 'STABLE3', 'SPX6', 'NIGHTMI', 'PENGUPUD', 'CCCA', 'GRAM'):
            self.assertIn(f'CRYPTOCAP:{name}.D', symbols)
        self.assertNotIn('CRYPTOCAP:HYPE.D', symbols)
        self.assertNotIn('CRYPTOCAP:TAO.D', symbols)

    def test_no_host_division(self):
        self.assertEqual(SOURCE.count('request.security('), 1)
        self.assertIn('float change = not na(base) ? price / base - 1 : na', SOURCE)
        self.assertIn('float relative = change * 100', SOURCE)
        self.assertIn('float recent = valid and recentRatio > 0 ? (recentRatio - 1) * 100 : na', SOURCE)
        self.assertIn('float y = valid and not na(base) ? hostBases.get(i) * (1 + change) : na', SOURCE)
        for gone in ('hostRecentRatio', 'close / hostBases', 'selfCoin', 'f_self', 'syminfo.currency', 'dollars', '호스트 상회', '호스트 대비'):
            self.assertNotIn(gone, SOURCE)
        # The coin's own recent window still has to be whole.
        self.assertEqual(SOURCE.count('time_close - time_close[recentBars] == recentBars * seconds * 1000'), 1)
        self.assertIn('fresh.get(i) and not late.get(i) and not na(rels.get(i))', SOURCE)

    def test_wording_and_levels(self):
        self.assertIn('f_cell(0, 1, "Dom " + groupChoice, fg, bg, "")', SOURCE)
        self.assertIn('"도미넌스 상승 " + str.tostring(beat) + "/" + str.tostring(peers)', SOURCE)
        self.assertIn('"상회 " + str.tostring(beat) + "/" + str.tostring(peers) + (bars ? " " + f_bar(beat, peers) : "")', SOURCE)
        self.assertIn('levels.set(i, valid ? price : na)', SOURCE)
        self.assertIn('str.tostring(value, "0.0000") + "%p"', SOURCE)
        self.assertIn('f_pp(levels.get(i) - bases.get(i))', SOURCE)
        self.assertIn('shareNow += levels.get(i)', SOURCE)
        self.assertIn('shareBase += bases.get(i)', SOURCE)

    def test_only_intended_lines_differ_from_flow_v2(self):
        changed = [line[2:] for line in difflib.ndiff(FLOW.splitlines(), SOURCE.splitlines()) if line.startswith('- ')]
        # Every removed Flow v2 line is about symbols, the host division, the self coin, wording or the header.
        keys = ('symbols := ', 'Crypto Flow', 'Membership', 'indicator(', 'dollars', 'selfCoin', 'f_self', 'string b = syminfo',
                'b == tick', 'syminfo.currency', 'USD·USDT·USDC', '하이킨 아시', 'hostRecentRatio', 'coinReturn',
                'Flow " + groupChoice', '호스트', 'close / hostBases', 'fresh.get(i) and not late.get(i)', 'late.get(i) ? "기준 자료 부족*"')
        for line in changed:
            self.assertTrue(any(k in line for k in keys) or not line.strip(), line)

    def test_standalone_files_differ_only_in_name_and_group(self):
        decl = 'indicator("Crypto Dominance Flow · Group Board", shorttitle="Dom Flow", overlay=true,'
        group = ('string groupLabel = input.string("(1-10)", "순위 구간", options=["(1-10)", "(11-50)", "(51-100)", "(101-125)"], group="1. 비교", display=display.status_line)\n'
                 'string groupChoice = str.replace_all(str.replace_all(groupLabel, "(", ""), ")", "")\n')
        for g in GROUPS:
            text = (HERE / 'standalone' / f'crypto_dominance_{g.replace("-", "_")}.pine').read_text(encoding='utf-8')
            expected = SOURCE.replace(decl, f'indicator(title="Dom Flow ({g})", overlay=true,').replace(group, f'string groupChoice = "{g}"\n')
            self.assertEqual(text, expected, g)


class DominanceNumbers(unittest.TestCase):
    def test_change_is_a_ratio_not_percentage_points(self):
        # A small coin: 0.0500% -> 0.0525% of the market is +5%, only +0.0025%p.
        self.assertAlmostEqual((0.0525 / 0.0500 - 1) * 100, 5.0)
        self.assertAlmostEqual(0.0525 - 0.0500, 0.0025)
        # BTC: 58.00% -> 58.29% is +0.5%, but +0.29%p.
        self.assertAlmostEqual((58.29 / 58.00 - 1) * 100, 0.5, places=2)

    def test_dominance_change_is_market_cap_change_over_total(self):
        # D = M / T, so D / D0 = (M / M0) / (T / T0): a coin down 0.5% on a day the market is down 1% gains dominance.
        m0, t0 = 50.0, 1000.0
        m, t = m0 * 0.995, t0 * 0.99
        self.assertAlmostEqual(((m / t) / (m0 / t0) - 1) * 100, 0.50505, places=4)

    def test_line_reads_the_same_change_on_any_host(self):
        # Lines are drawn at H0 * D / D0, so on a percent price scale anchored at H0 they read D / D0 - 1.
        for host_base in (1.0, 87000.0, 58.3):
            y = host_base * (1 + 0.012)
            self.assertAlmostEqual((y / host_base - 1) * 100, 1.2)


# Flow v2 checks that still hold for this source.
REUSED = ('test_table_contract_and_unicode', 'test_ticker_text_is_bold_pure_black', 'test_anchor_and_line_times_follow_the_price_moment',
          'test_recent_column_names_the_time_it_measured', 'test_columns_fit_their_text_and_share_one_ruler', 'test_btc_eth_colours_and_tags',
          'test_outlier_clipping', 'test_edge_follows_screen_time', 'test_tag_columns_and_spreading',
          'test_merged_cells_are_built_once_and_never_cleared', 'test_board_design', 'test_bar_and_mood_examples')
FlowV2Checks = type('FlowV2Checks', (unittest.TestCase,), {name: getattr(flow.SourceContract, name) for name in REUSED})
FlowV2Numbers = type('FlowV2Numbers', (unittest.TestCase,), {
    name: getattr(flow.NumericalSpecification, name)
    for name in ('test_actual_lookback_minutes', 'test_measured_recent_minutes', 'test_screen_left_anchor_is_the_previous_close',
                 'test_fixed_anchor_common_close', 'test_layout_every_supported_density')})

if __name__ == '__main__':
    unittest.main(verbosity=2)
