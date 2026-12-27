"""Checks the anchor rules of upper_wick_trendline.pine against the reference lines. Does NOT execute Pine.

    python upper-wick-trendline/verify.py BARS.json                      # reference table
    python upper-wick-trendline/verify.py BARS.json --scan               # which settings keep the references
    python upper-wick-trendline/verify.py BARS.json --harness OUT.pine   # script + checks to run on TradingView

BARS.json holds daily bars: {"series": {SYMBOL: {"1D": {"t": [...], "h": [...]}}}}, t = bar open time in Unix
seconds (UTC), with every symbol of REFERENCES present. The bars are not kept in this repository.

Higher timeframes are built from the daily bars the way TradingView builds them: nD bars are counted from
1 January of each year and weeks start on Monday. top_line() and swing_lines() mirror topLine() and swingLine()
of the script, with the same tie rules and the same confirmation timing: every result is "as of the close of bar t".
"""
import argparse
import bisect
import calendar
import datetime
import json
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / 'upper_wick_trendline.pine'
WINDOW, LEFT, RIGHT, LOOKBACK = 100, 3, 3, 500      # the script's defaults
MOD = 1000003

# Symbol, timeframe and the two anchors as they were written down (dates on which the bars open).
REFERENCES = [
    ('CRYPTO:BTCUSD', '3D', '2024-03-13', '2024-06-05'),
    ('CRYPTO:BTCUSD', '4D', '2024-03-13', '2024-06-05'),
    ('CRYPTO:BTCUSD', '1D', '2024-06-07', '2024-07-29'),
    ('CRYPTO:BTCUSD', '1D', '2024-03-13', '2024-04-08'),
    ('CRYPTO:BTCUSD', '2D', '2024-03-13', '2024-04-08'),
    ('CRYPTO:BTCUSD', '1W', '2021-11-08', '2022-03-28'),
    ('CRYPTO:ETHUSD', '3D', '2021-05-10', '2021-09-01'),
    ('BINANCE:SOLUSDT', '1W', '2021-11-01', '2023-02-20'),
    ('BINANCE:SOLUSDT', '10D', '2021-11-07', '2024-03-11'),
    ('BINANCE:SOLUSDT', '3D', '2025-01-19', '2025-05-22'),
    ('BINANCE:SOLUSDT', '3D', '2024-03-16', '2024-05-21'),
]


# ---- bars
def unix(date):
    y, m, d = (int(x) for x in date.split('-'))
    return calendar.timegm((y, m, d, 0, 0, 0))


def utc(ts):
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc)


def name(ts):
    return utc(ts).strftime('%a %d %b %y')


class Bars:
    """Bar open times and highs of one symbol on one timeframe."""

    def __init__(self, daily, timeframe):
        if timeframe == '1D':
            key = lambda ts: ts
        elif timeframe == '1W':
            key = lambda ts: (ts // 86400 + 3) // 7                  # 1970-01-01 was a Thursday
        else:
            n = int(timeframe[:-1])
            key = lambda ts: (utc(ts).year, (utc(ts).timetuple().tm_yday - 1) // n)
        self.t, self.h = [], []
        last = None
        for ts, high in daily:
            if key(ts) != last:
                last = key(ts)
                self.t.append(ts)
                self.h.append(high)
            else:
                self.h[-1] = max(self.h[-1], high)
        self.index = {ts: i for i, ts in enumerate(self.t)}
        self.closed = len(self.t) - 1                                # the last bar may still be forming

    def close_time(self, i):
        return self.t[i + 1]


class Data:
    def __init__(self, path):
        self.series = json.loads(Path(path).read_text())['series']
        self.cache = {}

    def bars(self, symbol, timeframe):
        if (symbol, timeframe) not in self.cache:
            s = self.series[symbol]['1D']
            self.cache[(symbol, timeframe)] = Bars(list(zip(s['t'], s['h'])), timeframe)
        return self.cache[(symbol, timeframe)]


# ---- the two rules
def swing_highs(H, left, right):
    """Bars that ta.pivothigh(high, left, right) reports: >= every bar on the left, > every bar on the right."""
    return [b for b in range(left, len(H) - right)
            if all(H[b - k] <= H[b] for k in range(1, left + 1)) and all(H[b + k] < H[b] for k in range(1, right + 1))]


def top_line(H, swings, t, window, right):
    """"Highest high" rule as of the close of bar t: (a, b), with b None while there is no line."""
    a = max(0, t - window + 1)
    for i in range(a + 1, t + 1):
        if H[i] >= H[a]:                                             # the most recent bar on ties
            a = i
    flattest, b = None, None
    for s in swings[bisect.bisect_right(swings, a):]:
        if s + right > t:                                            # not confirmed yet
            break
        slope = (H[s] - H[a]) / (s - a)
        if flattest is None or slope >= flattest:                    # the latest swing high on ties
            flattest, b = slope, s
    return a, b


def swing_lines(H, left, right, lookback):
    """"Swing high" rule: [(a, b, bar whose close confirms b)], in order of confirmation."""
    out = []
    for b in swing_highs(H, left, right):
        steepest, a = 0.0, None
        for i in range(1, min(lookback, b) + 1):
            slope = (H[b] - H[b - i]) / i
            if slope < steepest:                                     # the nearer bar on ties
                steepest, a = slope, b - i
        if a is not None:
            out.append((a, b, b + right))
    return out


def top_windows(bars, b, window=WINDOW, left=LEFT, right=RIGHT):
    """{first anchor: [bars t on which the "highest high" rule draws a line to b]}"""
    swings = swing_highs(bars.h, left, right)
    found = {}
    if b in swings:
        for t in range(b + right, min(bars.closed, b + 600)):
            a, second = top_line(bars.h, swings, t, window, right)
            if second == b:
                found.setdefault(a, []).append(t)
    return found


def swing_window(bars, b):
    """(first anchor, first bar, last bar) while the "swing high" rule's newest line ends at b, or None."""
    lines = swing_lines(bars.h, LEFT, RIGHT, LOOKBACK)
    for k, (a, second, confirmed) in enumerate(lines):
        if second == b:
            following = lines[k + 1][2] if k + 1 < len(lines) else bars.closed
            return a, confirmed, following - 1
    return None


def describe(bars, a, wanted, first, last):
    verdict = 'exact' if a == wanted else 'first anchor %s (%+d bar)' % (name(bars.t[a]), a - wanted)
    return '%s on %s .. %s (%d bars)' % (verdict, name(bars.t[first]), name(bars.t[last]), last - first + 1)


# ---- reports
def report(data):
    for symbol, timeframe, first, second in REFERENCES:
        bars = data.bars(symbol, timeframe)
        a, b = bars.index[unix(first)], bars.index[unix(second)]
        print('%s %s  %s -> %s' % (symbol, timeframe, name(bars.t[a]), name(bars.t[b])))
        found = top_windows(bars, b)
        for anchor in sorted(found, key=lambda x: found[x][0]):
            print('    highest high rule: ' + describe(bars, anchor, a, found[anchor][0], found[anchor][-1]))
        if not found:
            print('    highest high rule: never')
        window = swing_window(bars, b)
        print('    swing high rule  : ' + (describe(bars, window[0], a, window[1], window[2]) if window else 'never'))


def spans(values):
    out = []
    for v in values:
        if out and v == out[-1][1] + 1:
            out[-1][1] = v
        else:
            out.append([v, v])
    return ', '.join('%d' % lo if lo == hi else '%d-%d' % (lo, hi) for lo, hi in out) or 'never'


def scan(data):
    refs = []
    for symbol, timeframe, first, second in REFERENCES:
        bars = data.bars(symbol, timeframe)
        refs.append((symbol, timeframe, bars, bars.index[unix(first)], bars.index[unix(second)]))
    print('window lengths (20..400) with which the "highest high" rule shows the reference on at least one bar')
    count = {}
    for symbol, timeframe, bars, a, b in refs:
        good = [w for w in range(20, 401) if a in top_windows(bars, b, window=w)]
        for w in good:
            count[w] = count.get(w, 0) + 1
        print('    %-16s %-3s %s -> %s : %s' % (symbol, timeframe, name(bars.t[a]), name(bars.t[b]), spans(good)))
    for hits in sorted(set(count.values()), reverse=True)[:3]:
        print('    %d references: %s' % (hits, spans([w for w in range(20, 401) if count.get(w) == hits])))
    print('swing lengths with window %d: number of references shown on at least one bar' % WINDOW)
    print('    right     ' + ' '.join('%2d' % r for r in range(1, 9)))
    for left in range(1, 9):
        row = [sum(1 for _, _, bars, a, b in refs if a in top_windows(bars, b, left=left, right=right)) for right in range(1, 9)]
        print('    left %d    ' % left + ' '.join('%2d' % v for v in row))


def harness(data, out, chart):
    """Writes the script followed by a section that compares TradingView's results with the ones computed here."""
    symbol, timeframe = chart
    bars = data.bars(symbol, timeframe)
    swings = swing_highs(bars.h, LEFT, RIGHT)
    lines = swing_lines(bars.h, LEFT, RIGHT, LOOKBACK)
    checkpoints = [c for c in (99, 499, 999, 1499, 1999, 2499, 2999, 3999, 4999) if c < bars.closed - 20] + [bars.closed - 29]
    sum_top = sum_swing = 0
    k = -1
    expected = []
    for t in range(bars.closed):
        a, b = top_line(bars.h, swings, t, WINDOW, RIGHT)
        if b is None:
            a = b = -1
        sum_top = (sum_top * 31 + (a + 2) * 1009 + (b + 2)) % MOD
        while k + 1 < len(lines) and lines[k + 1][2] <= t:
            k += 1
        a, b = lines[k][:2] if k >= 0 else (-1, -1)
        sum_swing = (sum_swing * 31 + (a + 2) * 1009 + (b + 2)) % MOD
        if t in checkpoints:
            expected.append((t, sum_top, sum_swing))

    cases = {'top': [], 'swing': []}
    for ref_symbol, ref_timeframe, first, second in REFERENCES:
        ref = data.bars(ref_symbol, ref_timeframe)
        b = ref.index[unix(second)]
        found = top_windows(ref, b)
        for anchor in sorted(found, key=lambda x: found[x][0]):
            middle = found[anchor][len(found[anchor]) // 2]
            cases['top'].append((ref_symbol, ref_timeframe, ref.close_time(middle) + 3600, ref.t[anchor], ref.t[b]))
        window = swing_window(ref, b)
        if window:
            middle = (window[1] + window[2]) // 2
            cases['swing'].append((ref_symbol, ref_timeframe, ref.close_time(middle) + 3600, ref.t[window[0]], ref.t[b]))

    text = SCRIPT.read_text(encoding='utf-8')
    text += '''
// ===== verification section: not part of the published script =====
var int csTop = 0
var int csSwing = 0
if bar_index < last_bar_index
    int gotTA = na(aIndex) ? -1 : aIndex
    int gotTB = na(bIndex) ? -1 : bIndex
    csTop := (csTop * 31 + (gotTA + 2) * 1009 + (gotTB + 2)) % 1000003
    int gotSA = na(swingA) ? -1 : bar_index - swingA
    int gotSB = na(swingB) ? -1 : bar_index - swingB
    csSwing := (csSwing * 31 + (gotSA + 2) * 1009 + (gotSB + 2)) % 1000003
'''
    for i, (t, _, _) in enumerate(expected):
        text += 'var int cpTop%d = na\nvar int cpSwing%d = na\nif bar_index == %d\n    cpTop%d := csTop\n    cpSwing%d := csSwing\n' % (i, i, t, i, i)
    for rule, function, call in (('Top', 'topLine', '%d, %d, %d, active' % (WINDOW, LEFT, RIGHT)), ('Swing', 'swingLine', '%d, %d, %d, active' % (LEFT, RIGHT, LOOKBACK))):
        text += '''
ref%s(int asOf) =>
    var int aDay = na
    var int bDay = na
    bool active = time_close <= asOf
    [a, b] = %s(%s)
    if active
        aDay := na(a) ? na : int(time[nz(a)] / 86400000)
        bDay := na(b) ? na : int(time[nz(b)] / 86400000)
    [aDay, bDay]
''' % (rule, function, call)
    text += '\nint maskTop = 0\nint maskSwing = 0\n'
    for rule, short in (('Top', 'rt'), ('Swing', 'rs')):
        for i, (ref_symbol, ref_timeframe, as_of, a_time, b_time) in enumerate(cases[rule.lower()]):
            text += '[%s%da, %s%db] = request.security("%s", "%s", ref%s(%d))\n' % (short, i, short, i, ref_symbol, ref_timeframe, rule, as_of * 1000)
            text += 'mask%s += (%s%da == %d and %s%db == %d) ? %d : 0\n' % (rule, short, i, a_time // 86400, short, i, b_time // 86400, 1 << i)
    text += 'plot(bar_index, "chk_barIndex")\nplot(maskTop, "chk_maskTop")\nplot(maskSwing, "chk_maskSwing")\nplot(csTop, "chk_csTop")\nplot(csSwing, "chk_csSwing")\n'
    for i in range(len(expected)):
        text += 'plot(cpTop%d, "chk_cpTop%d")\nplot(cpSwing%d, "chk_cpSwing%d")\n' % (i, i, i, i)
    Path(out).write_text(text, encoding='utf-8')

    print('wrote %s: run it on %s %s with the default inputs and compare the chk_* plots of the last bar' % (out, symbol, timeframe))
    print('    chk_maskTop   %d (%d lines)' % ((1 << len(cases['top'])) - 1, len(cases['top'])))
    print('    chk_maskSwing %d (%d lines)' % ((1 << len(cases['swing'])) - 1, len(cases['swing'])))
    for i, (t, top, swing) in enumerate(expected):
        print('    chk_cpTop%d %d, chk_cpSwing%d %d (bar %d)' % (i, top, i, swing, t))
    print('    chk_csTop %d, chk_csSwing %d, if the last bar of the chart is bar %d' % (sum_top, sum_swing, bars.closed))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('bars', help='JSON file with daily bars')
    parser.add_argument('--scan', action='store_true', help='settings that keep the references')
    parser.add_argument('--harness', metavar='OUT.pine', help='write the script with checks for TradingView')
    parser.add_argument('--chart', default='BINANCE:SOLUSDT', help='daily chart for the bar-by-bar check of --harness')
    args = parser.parse_args()
    bar_data = Data(args.bars)
    if args.scan:
        scan(bar_data)
    elif args.harness:
        harness(bar_data, args.harness, (args.chart, '1D'))
    else:
        report(bar_data)
