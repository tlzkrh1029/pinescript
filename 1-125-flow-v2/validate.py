"""Static invariants and independent numerical examples. Does NOT execute Pine."""
from pathlib import Path
import hashlib
import math
import re
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SOURCE = (HERE / 'crypto_flow_v2.pine').read_text(encoding='utf-8')
ORIGINALS = {
    '1_10': ('c395a9f4aab7957801a91f45a690df3e784fab46', 8),
    '11_50': ('c4e9fb391cba7847c7687c5e1111537adad39bbe', 32),
    '51_100': ('b4bd0acc48bbc1ba58fce2d2598fa29bda2b11d8', 40),
    '101_125': ('e15a41edea8cffe45445a7d727efb2bb0374fe6a', 22),
}


class SourceContract(unittest.TestCase):
    def test_original_files_are_byte_identical(self):
        for group, (expected, _) in ORIGINALS.items():
            data = (ROOT / '1-125-flow' / f'crypto_ranks_{group}.pine').read_bytes()
            actual = hashlib.sha1(b'blob ' + str(len(data)).encode() + bytes([0]) + data).hexdigest()
            self.assertEqual(actual, expected, group)

    def test_exact_102_symbol_ticker_rank_membership(self):
        old = []
        for group, (_, n) in ORIGINALS.items():
            text = (ROOT / '1-125-flow' / f'crypto_ranks_{group}.pine').read_text(encoding='utf-8')
            rows = re.findall(r'// Original rank (\d+): (\S+)\np\d+ = request.security\("([^"]+)"', text)
            self.assertEqual(len(rows), n)
            old.extend(rows)
        symbol_lines = re.findall(r'symbols := array.from\(([^\n]+)\)', SOURCE)
        tick_lines = re.findall(r'ticks := array.from\(([^\n]+)\)', SOURCE)
        rank_lines = re.findall(r'ranks := array.from\(([^\n]+)\)', SOURCE)
        new = []
        for symbols, ticks, ranks in zip(symbol_lines, tick_lines, rank_lines):
            new.extend(zip(re.findall(r'\d+', ranks), re.findall(r'"([^"]+)"', ticks), re.findall(r'"([^"]+)"', symbols)))
        self.assertEqual(new, old)
        self.assertEqual(len({s for _, _, s in new}), 102)

    def test_bounded_dynamic_requests_and_independent_state(self):
        self.assertEqual(SOURCE.count('request.security('), 1)
        self.assertIn('for i = 0 to count - 1', SOURCE)
        self.assertIn('bases.get(i)', SOURCE)
        self.assertIn('bases.set(i, price)', SOURCE)
        self.assertNotIn('f_compare(', SOURCE)
        self.assertIn('ignore_invalid_symbol=true', SOURCE)
        self.assertIn('lookahead=barmerge.lookahead_off', SOURCE)
        self.assertIn('sourceTime == time_close', SOURCE)
        self.assertEqual(SOURCE.count('time_close - time_close[recentBars] == recentBars * seconds * 1000'), 2)
        self.assertLessEqual(40 * 3, 127)

    def test_rank_filters_and_drawings(self):
        self.assertIn('not late.get(i) and not selfCoin.get(i)', SOURCE)
        self.assertIn('f_rankable(int i)', SOURCE)
        self.assertIn('or not na(recents.get(i))', SOURCE)
        self.assertIn('if f_rankable(i)\n            validOrder.push(i)', SOURCE)
        self.assertIn('trails.push(Trail.new(array.new<chart.point>()))', SOURCE)
        self.assertIn('polyline.delete(path)', SOURCE)
        self.assertIn('xloc=xloc.bar_time', SOURCE)
        self.assertIn('curved=false, closed=false', SOURCE)
        self.assertIn('trace.points.clear()', SOURCE)
        self.assertNotIn('varip ', SOURCE)
        self.assertNotIn('plot(', SOURCE)
        self.assertLessEqual(40, 100)

    def test_table_contract_and_unicode(self):
        self.assertIn('height=rowPct', SOURCE)
        self.assertIn('height=startPct', SOURCE)
        self.assertIn('frame_width=0, border_width=1, border_color=lineInk', SOURCE)
        self.assertIn('순위 구간', SOURCE)
        self.assertNotIn('\ufffd', SOURCE)
        self.assertNotIn('__UNIVERSE__', SOURCE)

    def test_ticker_text_is_bold_pure_black(self):
        self.assertIn('color tickerInk = #000000', SOURCE)
        self.assertIn('text_formatting=bold ? text.format_bold : text.format_none', SOURCE)
        self.assertIn('textcolor=tickerInk, size=tagPt, tooltip=f_tip(i), text_formatting=text.format_bold)', SOURCE)
        palette = re.findall(r'#[0-9A-Fa-f]{6}', re.search(r'palette = array.from\(([^)]*)\)', SOURCE).group(1))
        self.assertEqual(len(palette), 40)

        def linear(value):
            s = value / 255
            return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4

        # The slot colours and the fixed BTC/ETH colours all carry black tag text.
        for colour in palette + ['#F7931A', '#627EEA']:
            r, g, b = (int(colour[i:i + 2], 16) for i in (1, 3, 5))
            luminance = 0.2126 * linear(r) + 0.7152 * linear(g) + 0.0722 * linear(b)
            # WCAG contrast of pure black text on the slot colour.
            self.assertGreaterEqual((luminance + 0.05) / 0.05, 4.5, colour)
    def test_title_row_counts_use_host_wording(self):
        self.assertIn('"호스트 상회 " + str.tostring(beat) + "/" + str.tostring(peers)', SOURCE)
        self.assertIn('" · 최근 호스트 상회 " + str.tostring(recentBeat) + "/" + str.tostring(recentPeers)', SOURCE)
        self.assertIn('"상회 " + str.tostring(beat) + "/" + str.tostring(peers) + (bars ? " " + f_bar(beat, peers) : "")', SOURCE)
        self.assertIn('"최근 " + str.tostring(recentBeat) + "/" + str.tostring(recentPeers) + (bars ? " " + f_bar(recentBeat, recentPeers) : "")', SOURCE)
        self.assertNotIn('"강함', SOURCE)
        self.assertIn('str.format_time(anchorRead, "HH:mm", "Asia/Seoul") + " 이후"', SOURCE)
        self.assertIn('string recentLabel = "최근 "', SOURCE)
        self.assertIn('sinceLabel + " %"', SOURCE)
        self.assertIn('recentLabel + " %"', SOURCE)

    def test_anchor_and_line_times_follow_the_price_moment(self):
        # Both modes take the close of the bar that ends at the anchor moment.
        self.assertIn('bool atAnchor = time_close >= (anchorMode == "시각 고정" ? anchorTime : chart.left_visible_bar_time)', SOURCE)
        self.assertNotIn('time >= chart.left_visible_bar_time', SOURCE)
        # Each price is drawn at the time it was read, and the end labels follow.
        self.assertIn('chart.point.from_time(time_close, y)', SOURCE)
        self.assertIn('time_close >= chart.left_visible_bar_time', SOURCE)
        # Tags start at the line end (other instances' columns and BTC/ETH move further right from there).
        self.assertIn('float yv = values.get(i)', SOURCE)
        self.assertIn('label.new(lx, yy, tagText.get(k),', SOURCE)
        self.assertIn('int lx = col == 0 ? endRead :', SOURCE)
        self.assertIn('baseTimes.set(i, time_close)', SOURCE)
        self.assertIn('baseTimes.get(i) > anchorRead', SOURCE)
        self.assertIn('str.format_time(anchorRead, "HH:mm", "Asia/Seoul") + " 이후"', SOURCE)

    def test_recent_column_names_the_time_it_measured(self):
        self.assertIn('int recentEnd = endLive ? math.min(timenow, endRead) : endRead', SOURCE)
        self.assertIn('math.max(1, int(math.floor((recentEnd - endRecentStart) / 60000.0)))', SOURCE)
        self.assertIn('string recentLabel = "최근 " + str.tostring(recentShown) + "분"', SOURCE)
        self.assertIn('bool recentShort = endLive and dimMinutes > 0 and recentShown < dimMinutes', SOURCE)
        self.assertIn('recentShort ? dimInk : fg', SOURCE)
        self.assertIn('not recentShort ? f_heat(recent, heatRecent) : bg', SOURCE)

    def test_columns_fit_their_text_and_share_one_ruler(self):
        # Text-sized columns (width 0) except the fixed swatch, so a narrower chart never truncates.
        self.assertIn('c % 4 == 0 ? swatchPct : 0', SOURCE)
        self.assertIn('table.new(stacked ? position.top_right : standalonePos, cols, rows + 4,', SOURCE)
        self.assertIn('int rulerRow = rows + 3', SOURCE)
        build = SOURCE[SOURCE.index('if barstate.isfirst and showBoard'):SOURCE.index('if barstate.islast and showBoard')]
        # The ruler is built once, in see-through text, with the widest ticker and recent-column name.
        self.assertIn('j == 1 ? "↓BIANRENSHENG" : j == 3 ? widest : ""', build)
        self.assertIn('text_color=color.new(fg, 100), bgcolor=color.new(bg, 100)', build)
        self.assertIn('height=rulerPct', build)
        tickers = re.findall(r'"([^"]+)"', ''.join(re.findall(r'ticks := array.from\(([^\n]+)\)', SOURCE)))
        self.assertEqual(max(tickers, key=len), 'BIANRENSHENG')
        update = SOURCE[SOURCE.index('if barstate.islast and showBoard'):]
        self.assertNotIn('rulerRow', update)

    def test_btc_eth_colours_and_tags(self):
        self.assertIn('inks.push(t == "BTC" ? #F7931A : t == "ETH" ? #627EEA : t == "TRX" ? #F28E8E : t == "ZEC" ? #D4CC77 : palette.get(i))', SOURCE)
        self.assertEqual(SOURCE.count('palette.get(i)'), 1)
        self.assertEqual(SOURCE.count('bool pin = f_pinned(i)'), 2)
        self.assertIn('str.contains(pins, "," + ticks.get(i) + ",") or (majorsAlways and f_major(i))', SOURCE)
        self.assertIn('int labelPt = input.int(12, "선 라벨 글자 크기: pt"', SOURCE)
        # BTC and ETH take the fifth tag column, 2pt larger, joined to their line ends by dotted leaders.
        self.assertIn('if (majorsAlways and colPct > 0 and f_major(i)) == majors', SOURCE)
        self.assertIn('int col = colPct > 0 ? (majors ? 4 : groupId) : 0', SOURCE)
        self.assertIn('int tagPt = majors ? labelPt + 2 : labelPt', SOURCE)
        self.assertNotIn('asidePct', SOURCE)

        def lab(h):
            rgb = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
            x = (0.4124 * lin[0] + 0.3576 * lin[1] + 0.1805 * lin[2]) / 0.95047
            y = 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]
            z = (0.0193 * lin[0] + 0.1192 * lin[1] + 0.9505 * lin[2]) / 1.08883
            f = lambda t: t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116
            return (116 * f(y) - 16, 500 * (f(x) - f(y)), 200 * (f(y) - f(z)))

        # In the 1-10 table, TRX and ZEC now sit far from BTC orange, ETH blue and the other slots (CIE76 > 25).
        others = {'BTC': '#F7931A', 'ETH': '#627EEA', 'BNB': '#009E73', 'XRP': '#CC79A7', 'SOL': '#F0E442', 'HYPE': '#AAEEAA'}
        for name, colour in (('TRX', '#F28E8E'), ('ZEC', '#D4CC77')):
            for other, ref in others.items():
                self.assertGreater(math.dist(lab(colour), lab(ref)), 25, (name, other))
        self.assertLess(math.dist(lab('#D55E00'), lab('#F7931A')), 25)

    def test_outlier_clipping(self):
        # One common edge in every instance, so a clipped line always sits beyond every unclipped line.
        self.assertIn('float clipPct = input.float(10, "극단값 경계: ±%"', SOURCE)
        self.assertIn('float capHi = edge', SOURCE)
        self.assertIn('float capLo = -edge', SOURCE)
        self.assertIn('clipUp.set(i, clipOutliers and maxR > capHi)', SOURCE)
        self.assertIn('clipDown.set(i, clipOutliers and minR < capLo)', SOURCE)
        self.assertNotIn('percentile', SOURCE)
        # Clipped tags go into the band beyond the edge, by the value they show, on the shared log scale.
        self.assertIn('0.3 * e * math.min(1.0, math.log10(math.max(math.abs(v), e) / e))', SOURCE)
        self.assertIn('yv := hb * (1 + (capHi + f_band(shownR, edge)) / 100)', SOURCE)
        self.assertIn('yv := hb * (1 + (capLo - f_band(shownR, edge)) / 100)', SOURCE)
        self.assertIn('for t in f_ticks(side == 0 ? farUp : farDown, edge)', SOURCE)
        self.assertNotIn('array.from(1.5, 2.0, 3.0, 5.0)', SOURCE)
        self.assertIn('f_clipped(trace.points, ink, width,', SOURCE)
        self.assertIn('line_style=dotted ? line.style_dotted : line.style_solid', SOURCE)
        self.assertIn('mark := "▲"', SOURCE)
        self.assertIn('mark := "▼"', SOURCE)
        # Two edges and up to ten leaders.
        self.assertIn('max_polylines_count=100, max_lines_count=20', SOURCE)
        self.assertIn('force_overlay=true)', SOURCE)

        def band(v, n=10):
            return 0.3 * n * min(1.0, math.log10(max(abs(v), n) / n))

        # The 2026-11-28 screenshot: TRUMP (-12.82%) and WLFI (-45.39%) from different groups.
        trump, wlfi = -10 - band(-12.82), -10 - band(-45.39)
        self.assertAlmostEqual(band(-12.82), 0.32, places=2)
        self.assertAlmostEqual(band(-45.39), 1.97, places=2)
        self.assertGreater(trump, wlfi)
        self.assertEqual(band(-10), 0)
        self.assertEqual(band(150), band(100))
        values = [12, 15, 20, 30, 45, 80]
        self.assertEqual(sorted(values, key=band), values)

        # Mirror of f_clipped: solid inside, dotted along the edge outside, pieces meeting at the crossings.
        def clipped(src, hi, lo):
            out, seg, mode, prev = [], [], 0, None
            def draw(pts, dotted):
                if len(pts) > 1:
                    out.append(('dotted' if dotted else 'solid', [(round(t, 2), round(v, 2)) for t, v in pts]))
            for t, v in src:
                m = 1 if hi is not None and v > hi else -1 if lo is not None and v < lo else 0
                if prev is None:
                    mode = m
                elif m != mode:
                    pt, pv = prev
                    if mode != 0:
                        e = hi if mode == 1 else lo
                        c = (pt + (t - pt) * (e - pv) / (v - pv), e)
                        seg.append(c)
                        draw(seg, True)
                        seg = [c]
                    if m != 0:
                        e = hi if m == 1 else lo
                        c = (pt + (t - pt) * (e - pv) / (v - pv), e)
                        seg.append(c)
                        draw(seg, False)
                        seg = [c]
                    mode = m
                seg.append((t, v) if m == 0 else (t, hi if m == 1 else lo))
                prev = (t, v)
            draw(seg, mode != 0)
            return out

        pieces = clipped([(0, 0), (1, 4), (2, 30), (3, 25)], 10, None)
        self.assertEqual(pieces, [('solid', [(0, 0), (1, 4), (1.23, 10)]), ('dotted', [(1.23, 10), (2, 10), (3, 10)])])
        swing = clipped([(0, 12), (1, 15), (2, 3), (3, -8), (4, -2)], 10, -5)
        self.assertEqual([k for k, _ in swing], ['dotted', 'solid', 'dotted', 'solid'])
        for (_, a), (_, b) in zip(swing, swing[1:]):
            self.assertEqual(a[-1], b[0])

    def test_edge_follows_screen_time(self):
        self.assertIn('string edgeMode = input.string("화면 시간에 맞춤", "극단값 경계 방식", options=["화면 시간에 맞춤", "고정"]', SOURCE)
        self.assertIn('float hours = na(anchorRead) or na(recentEnd) ? na : math.max(0, recentEnd - anchorRead) / 3600000.0', SOURCE)
        self.assertIn('float edgeAuto = na(hours) ? clipPct : math.max(0.3 * clipPct, clipPct * math.sqrt(hours / 12))', SOURCE)
        self.assertIn('float edge = edgeMode == "고정" ? clipPct : edgeAuto', SOURCE)
        self.assertIn('f_ticks(float far, float e) =>', SOURCE)
        self.assertIn('if t > e and t <= math.min(far, 10 * e)', SOURCE)
        self.assertIn('picks.push(fit.get(n <= 4 ? k : int(math.round(k * (n - 1) / 3.0))))', SOURCE)

        def edge(hours, clip=10):
            return max(0.3 * clip, clip * math.sqrt(hours / 12))

        def band(v, e):
            return 0.3 * e * min(1.0, math.log10(max(abs(v), e) / e))

        nice = [1, 1.5, 2, 3, 5, 7.5, 10, 15, 20, 30, 50, 75, 100, 150, 200, 300, 500, 1000]

        def ticks(far, e):
            fit = [t for t in nice if e < t <= min(far, 10 * e)]
            n = len(fit)
            return fit if n <= 4 else [fit[int(math.floor(k * (n - 1) / 3 + 0.5))] for k in range(4)]

        self.assertAlmostEqual(edge(12), 10)
        self.assertAlmostEqual(edge(5), 6.455, places=3)
        self.assertAlmostEqual(edge(24), 14.142, places=3)
        self.assertEqual(edge(0.5), 3)
        # The 2026-12-08 screenshot: 09:00 to 14:26 on a 1h chart, where v2.5.0 opened the axis to +12.1% for one tag.
        e = edge(5 + 26 / 60)
        self.assertAlmostEqual(e, 6.73, places=2)
        strk = e + band(11.74, e)
        self.assertAlmostEqual(strk, 7.22, places=2)
        self.assertEqual(ticks(11.74, e), [7.5, 10])
        self.assertLess(max(e + band(t, e) for t in ticks(11.74, e)), strk)
        self.assertLess(strk, 10 + band(50, 10))
        # Ticks never reach past the farthest tag or the band's end, and there are at most four.
        self.assertEqual(ticks(0, e), [])
        self.assertEqual(ticks(300, edge(5)), [7.5, 15, 20, 50])
        for far in (7, 9.9, 12, 40, 75, 400, 5000):
            picks = ticks(far, e)
            self.assertLessEqual(len(picks), 4)
            self.assertTrue(all(e < t <= min(far, 10 * e) for t in picks), far)
            self.assertEqual(picks, sorted(picks))

    def test_tag_columns_and_spreading(self):
        self.assertIn('float colPct = input.float(22, "라벨 열 간격: 보이는 시간 폭의 %"', SOURCE)
        self.assertIn('float labelGap = input.float(1, "라벨 세로 간격 배율"', SOURCE)
        self.assertIn('int colBars = math.min(125, math.max(1, int(math.round((chart.right_visible_bar_time - chart.left_visible_bar_time) * colPct / 100 / barMs))))', SOURCE)
        self.assertIn('int endSlot = endLive ? endBar : endRead', SOURCE)
        self.assertIn('int lx = col == 0 ? endRead : endSlot + (back ? -1 : 1) * col * colBars * barMs + int(0.4 * barMs)', SOURCE)
        self.assertIn('float viewRange = math.max(1.4 * (viewTop - viewBottom), 1.6 * edgeAuto)', SOURCE)
        self.assertIn('float gapPrice = na(hostBase) ? 0.0 : hostBase * 0.018 * viewRange * labelPt / 12 * labelGap / 100', SOURCE)
        self.assertIn('array<float> placed = f_spread(sortedWant, gap)', SOURCE)
        self.assertIn('guides.push(line.new(endRead, want, lx, yy, xloc=xloc.bar_time, color=c, style=col > 0 ? line.style_dotted : line.style_solid, width=1))', SOURCE)
        self.assertIn('if inRange and time_close > chart.left_visible_bar_time\n    hostTop :=', SOURCE)

        # Mirror of f_spread: pool adjacent violators on (height - rank * gap).
        def spread(want, gap):
            sums, sizes = [], []
            for k, w in enumerate(want):
                sums.append(w - k * gap)
                sizes.append(1)
                while len(sums) > 1 and sums[-2] / sizes[-2] > sums[-1] / sizes[-1]:
                    s, c = sums.pop(), sizes.pop()
                    sums[-1] += s
                    sizes[-1] += c
            placed = []
            for total, size in zip(sums, sizes):
                for _ in range(size):
                    placed.append(total / size + len(placed) * gap)
            return placed

        self.assertEqual(spread([0, 5, 10], 1), [0, 5, 10])
        self.assertEqual(spread([0, 0], 1), [-0.5, 0.5])
        self.assertEqual(spread([0, 0, 0], 1), [-1, 0, 1])
        for got, expected in zip(spread([0, 0.2, 5], 1), [-0.4, 0.6, 5]):
            self.assertAlmostEqual(got, expected)
        seed = 7
        for _ in range(200):
            want = []
            for _ in range(1 + seed % 10):
                seed = (seed * 1103515245 + 12345) % 2 ** 31
                want.append(seed / 2 ** 31 * 3)
            want.sort()
            placed = spread(want, 0.25)
            # Neighbours end up at least one gap apart, in the same order, and the cluster keeps its centre.
            self.assertTrue(all(b - a >= 0.25 - 1e-9 for a, b in zip(placed, placed[1:])))
            self.assertAlmostEqual(sum(placed), sum(want))
            # Tags that were already a gap apart from everything do not move.
            for k, w in enumerate(want):
                if all(abs(w - x) >= 0.25 * (abs(k - j) + 1) for j, x in enumerate(want) if j != k):
                    self.assertAlmostEqual(placed[k], w)

        # The 2026-12-08 screenshot, 51-100: CRV/SEI and XDC/ZRO overlapped; the others were far enough apart.
        gap = 0.018 * max(1.4 * (2.52 + 2.26), 1.6 * 6.73)
        group = [-2.26, -1.63, -1.59, 1.69, 1.83, 2.52]
        placed = spread(group, gap)
        self.assertTrue(all(b - a >= gap - 1e-9 for a, b in zip(placed, placed[1:])))
        self.assertAlmostEqual(placed[0], -2.26)
        self.assertAlmostEqual(placed[-1], 2.52)
        self.assertAlmostEqual(placed[1] + placed[2], -1.63 - 1.59)

        # Future times snap to the bar grid: a time t is drawn in the bar whose (open, close] holds it.
        # In the screenshot the line ends (15:00, the live bar's close) sat on the 14:00 bar and the old
        # BTC/ETH tags (15:30) on the 15:00 bar, so the columns step in whole bars from the live bar.
        hour = 3600 * 1000

        def slot(t, live_open):
            return math.ceil((t - live_open) / hour) - 1

        self.assertEqual(slot(15 * hour, 14 * hour), 0)
        self.assertEqual(slot(15 * hour + hour // 2, 14 * hour), 1)

        def column(col, col_pct, visible, end_read, end_bar, live, back):
            col_bars = min(125, max(1, int(math.floor(visible * col_pct / 100 / hour + 0.5))))
            end_slot = end_bar if live else end_read
            return end_read if col == 0 else end_slot + (-1 if back else 1) * col * col_bars * hour + int(0.4 * hour)

        # Screenshot: 09:00-14:00 visible, live bar 14:00-15:00: one bar per column.
        self.assertEqual([slot(column(c, 22, 5 * hour, 15 * hour, 14 * hour, True, False), 14 * hour) for c in range(5)], [0, 1, 2, 3, 4])
        # 2026-11-28 screenshot: 12 hours visible, so three bars per column.
        self.assertEqual([slot(column(c, 22, 12 * hour, 22 * hour, 21 * hour, True, False), 21 * hour) for c in range(5)], [0, 3, 6, 9, 12])
        # Without the live bar the line ends on the last closed bar's close, which is the live bar's own open
        # (an existing bar, so it is drawn there); the columns still start one bar to its right.
        self.assertEqual(column(0, 22, 5 * hour, 14 * hour, 13 * hour, False, False), 14 * hour)
        self.assertEqual([slot(column(c, 22, 5 * hour, 14 * hour, 13 * hour, False, False), 14 * hour) for c in range(1, 4)], [1, 2, 3])

    def test_merged_cells_are_built_once_and_never_cleared(self):
        build = SOURCE[SOURCE.index('if barstate.isfirst and showBoard'):SOURCE.index('if barstate.islast and showBoard')]
        self.assertIn('board.merge_cells(0, 0, cols - 1, 0)', build)
        self.assertIn('board.merge_cells(0, 1, 1, 1)', build)
        self.assertIn('board.merge_cells(countA, 1, countB - 1, 1)', build)
        self.assertIn('board.merge_cells(countB, 1, cols - 1, 1)', build)
        self.assertEqual(SOURCE.count('merge_cells('), 4)
        self.assertNotIn('board.clear(', SOURCE)
        update = SOURCE[SOURCE.index('if barstate.islast and showBoard'):]
        # Rows 0 and 1 hold the merged cells; the update only uses setters there.
        self.assertNotRegex(update, r'(f_cell|board\.cell)\([^,]+, [01],')
        for setter in ('cell_set_text(countA, 1', 'cell_set_text(countB, 1', 'cell_set_tooltip(0, 1'):
            self.assertIn(setter, update)

    def test_board_design(self):
        # Swatch column in the slot colour, light bold ticker, monospace heat-mapped numbers, header band, centred text.
        self.assertIn('f_cell(c, r, "", fg, ok ? inks.get(i) : color.new(fg, 80), tip)', SOURCE)
        self.assertIn('f_cell(c + 1, r, tick, ok ? fg : muted, bg, tip, true)', SOURCE)
        # Numbers are bold and monospace.
        self.assertIn('f_heat(rel, heatRel) : bg, tip, true, true)', SOURCE)
        self.assertIn('f_heat(recent, heatRecent) : bg, tip, true, true)', SOURCE)
        self.assertIn('int fontPt = input.int(16, "표 글자 크기: pt"', SOURCE)
        self.assertIn('text_font_family=mono ? font.family_monospace : font.family_default', SOURCE)
        self.assertIn('text_halign=text.align_center', SOURCE)
        self.assertIn('color headBg = f_mix(chart.bg_color, fg, 0.12, tableAlpha)', SOURCE)
        self.assertIn('color bg = color.new(chart.bg_color, tableAlpha)', SOURCE)
        self.assertIn('int tableAlpha = input.int(40, "표 바탕 투명도: %"', SOURCE)
        self.assertIn('f_cell(c + 1, 2, "TICKER", fg, headBg', SOURCE)
        self.assertNotIn('"코인"', SOURCE)
        self.assertIn('str.repeat("█", fill) + str.repeat("░", 10 - fill)', SOURCE)
        self.assertIn('2 * k > m ? good : 2 * k < m ? bad : fg', SOURCE)
        self.assertNotIn('widthPct', SOURCE)

    def test_bar_and_mood_examples(self):
        bar = lambda k, m: round(10 * k / m) if m else 0
        self.assertEqual(bar(27, 40), 7)
        self.assertEqual(bar(2, 8), 2)
        self.assertEqual(bar(0, 0), 0)
        mood = lambda k, m: 'good' if 2 * k > m else 'bad' if 2 * k < m else 'fg'
        self.assertEqual([mood(27, 40), mood(2, 8), mood(11, 22)], ['good', 'bad', 'fg'])

class NumericalSpecification(unittest.TestCase):
    def test_ratio_is_not_percentage_point_subtraction(self):
        relative = ((110 / 100) / (90 / 100) - 1) * 100
        self.assertAlmostEqual(relative, 22.2222222222)
        self.assertNotAlmostEqual(relative, 10 - (-10))

    def test_independent_bases_and_host_rebasing(self):
        # Two assets differ 100-fold in nominal price; both should draw identically.
        coin_bases, prices = [10, 1000], [11, 1100]
        host_base, host_price = 80000, 76000
        lines = [host_base * p / b for p, b in zip(prices, coin_bases)]
        relative = [((p / b) / (host_price / host_base) - 1) * 100 for p, b in zip(prices, coin_bases)]
        self.assertEqual(lines, [88000, 88000])
        self.assertAlmostEqual(relative[0], relative[1])
        self.assertAlmostEqual(relative[0], 15.7894736842)

    def test_actual_lookback_minutes(self):
        self.assertEqual(math.ceil(60 / 15), 4)
        self.assertEqual(math.ceil(60 / 60), 1)
        self.assertEqual(math.ceil(60 / 45) * 45, 90)
        # Ten source bars spread across 3h must not be called the host's 150 minutes.
        self.assertNotEqual(3 * 60 * 60, 10 * 15 * 60)

    def test_measured_recent_minutes(self):
        hour = 60 * 60 * 1000
        # 1h chart at 23:20: the window starts at the previous close (23:00).
        start, now = 23 * hour, 23 * hour + 20 * 60 * 1000
        self.assertEqual(max(1, (now - start) // 60000), 20)
        # 15m chart at 23:20: four bars back from the 23:15 bar ends at 22:30.
        start = 22 * hour + 30 * 60 * 1000
        self.assertEqual(max(1, (now - start) // 60000), 50)
        # Just after the hour on a 1h chart the window is at least one minute.
        self.assertEqual(max(1, (23 * hour + 20000 - 23 * hour) // 60000), 1)

    def test_screen_left_anchor_is_the_previous_close(self):
        # 1h bars open at 11:00 and 12:00; the leftmost visible bar opens at 12:00.
        bars = [(11, 12), (12, 13), (13, 14)]
        left = 12
        anchor = next(b for b in bars if b[1] >= left)
        self.assertEqual(anchor, (11, 12))
        # Its close is the price at 12:00, drawn at 12:00.
        self.assertEqual(anchor[1], left)

    def test_fixed_anchor_common_close(self):
        anchor = 12 * 60
        for interval in (15, 60):
            closes = list(range(interval, 24 * 60 + 1, interval))
            self.assertEqual(next(c for c in closes if c >= anchor), anchor)

    def test_layout_every_supported_density(self):
        counts = [8, 32, 40, 22]
        row, line, ruler = 1.65, 0.1, 0.05
        for limit in range(6, 21):
            previous_end = 3.0
            before_rows = before_lines = 0
            for group_index, count in enumerate(counts):
                groups = math.ceil(count / limit)
                rows = math.ceil(count / groups)
                start = 3 + before_rows * row + group_index * ruler + before_lines * line
                self.assertAlmostEqual(start - previous_end, 0 if group_index == 0 else row)
                for k in range(count):
                    c = (k // rows) * 4
                    r = 3 + k % rows
                    self.assertLess(c + 3, 4 * groups)
                    self.assertLess(r, rows + 3)
                # Counts split at a group boundary and never overlap the two-column title cell.
                count_b = 3 if groups == 1 else 4 * math.ceil(groups / 2)
                self.assertGreater(count_b, 2)
                self.assertLess(count_b, 4 * groups)
                h = 2 + rows
                # The ruler row sits under the coin rows and adds its own edge.
                previous_end = start + h * row + ruler + (h + 1) * line
                before_rows += h + 1
                before_lines += h + 1
        heights = [2 + math.ceil(n / math.ceil(n / 12)) for n in counts]
        total_rows = sum(heights) + len(counts) - 1
        self.assertEqual(total_rows, 51)
        self.assertEqual(sum(heights), 48)
        self.assertAlmostEqual(3 + total_rows * row + 4 * ruler + (sum(heights) + 4) * line, 92.55)

if __name__ == '__main__':
    unittest.main(verbosity=2)
