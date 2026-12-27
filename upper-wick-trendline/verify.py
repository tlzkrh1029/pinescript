"""Checks the anchor rules of upper_wick_trendline.pine against the reference lines. Does NOT execute Pine.

    python upper-wick-trendline/verify.py BARS.json [MORE.json ...]                      # reference table
    python upper-wick-trendline/verify.py BARS.json [MORE.json ...] --scan               # settings that keep the references
    python upper-wick-trendline/verify.py BARS.json [MORE.json ...] --lines SYMBOL TF    # every line of the default rule
    python upper-wick-trendline/verify.py BARS.json [MORE.json ...] --harness OUT.pine   # script + checks for TradingView
    (--tolerance PERCENT and --every-link change the first three; --chart SYMBOL and --only FIRST LAST the last one)

Each file holds daily bars: {"series": {SYMBOL: {"1D": {"t": [...], "h": [...]}}}}, t = bar open time in Unix
seconds (UTC). Together the files must hold every symbol of REFERENCES. If two files hold daily bars of the same
symbol, those of the later file are used: bars are not merged. The bars are not kept in this repository.

Higher timeframes are built from the daily bars the way TradingView builds them: nD bars are counted from
1 January of each year, weeks start on Monday, and nW bars are counted from the first Monday of each year.
chain_lines(), top_line() and swing_lines() mirror chainLine(), topLine() and swingLine() of the script, with the
same tie rules and the same confirmation timing: every result is "as of the close of bar t", and a bar that is
still forming is never used.
"""
import argparse
import bisect
import calendar
import datetime
import json
import re
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / 'upper_wick_trendline.pine'
CHAIN_LEFT, CHAIN_RIGHT, TOLERANCE = 12, 12, 0.05   # the script's defaults: "consecutive swing highs" rule
EVERY_LINK = False                                  # its default: only the first line down from each new high
PEAK = 2                                            # bars on either side that make a bar a peak, as in the script
WINDOW, LEFT, RIGHT, LOOKBACK = 100, 3, 3, 500      # the two tangent rules
MAX_LINES = 250
MOD = 1000003

# Symbol, timeframe and the two anchors as they were written down (dates on which the bars open). One date is
# read differently: the first anchor of the BINANCE:XRPUSD 1D line that ends on 6 May 2021 was written as
# "wed 15 apr 2021". 15 April 2021 was a Thursday and the high is on Wednesday 14 April, so it stands as the 14th.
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
    ('BINANCE:ETHUSD', '4D', '2024-03-09', '2024-05-24'),
    ('BINANCE:XRPUSD', '2W', '2021-04-12', '2023-07-03'),
    ('BINANCE:XRPUSD', '4D', '2021-04-11', '2021-09-06'),
    ('BINANCE:XRPUSD', '4D', '2020-11-24', '2021-01-29'),
    ('BINANCE:XRPUSD', '1D', '2021-04-14', '2021-05-06'),
    ('BINANCE:XRPUSD', '1D', '2021-02-01', '2021-02-22'),
    ('BINANCE:XRPUSD', '1D', '2020-11-24', '2020-12-17'),
    ('BINANCE:XRPUSD', '4D', '2025-01-13', '2025-05-09'),
    ('BINANCE:XRPUSD', '1D', '2025-01-16', '2025-03-02'),
]


# ---- bars
def unix(date):
    y, m, d = (int(x) for x in date.split('-'))
    return calendar.timegm((y, m, d, 0, 0, 0))


def utc(ts):
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc)


def name(ts):
    return utc(ts).strftime('%a %d %b %y')


def first_monday(year):
    january_1 = datetime.date(year, 1, 1)
    return january_1 + datetime.timedelta(days=(7 - january_1.weekday()) % 7)


def week_bar(ts, n):
    """(year, number) of the n-week bar that holds a day: the count restarts on the first Monday of each year, and
    the days of January before that Monday still belong to the last bar of the year before."""
    day = utc(ts).date()
    year = day.year if day >= first_monday(day.year) else day.year - 1
    return year, (day - first_monday(year)).days // 7 // n


class Bars:
    """Bar open times and highs of one symbol on one timeframe."""

    def __init__(self, daily, timeframe, label=''):
        if not re.fullmatch('[1-9][0-9]*[DW]', timeframe):
            raise SystemExit('timeframe %s is not supported: use nD or nW, such as 1D, 3D, 10D, 1W or 2W' % timeframe)
        n = int(timeframe[:-1])
        if timeframe == '1D':
            key = lambda ts: ts
        elif timeframe.endswith('W'):
            key = lambda ts: week_bar(ts, n)
        else:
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
        self.r = None
        self.label = label

    def close_time(self, i):
        return self.t[i + 1]

    def at(self, date):
        """Index of the bar that opens on a date written as YYYY-MM-DD."""
        if unix(date) not in self.index:
            held = 'run from %s to %s' % (name(self.t[0]), name(self.t[-1])) if self.t else 'are empty'
            raise SystemExit('no %s bar opens on %s: the bars built from the given files %s' % (self.label, date, held))
        return self.index[unix(date)]

    def rounded(self):
        """The highs as a comparison operator sees them (computed once)."""
        if self.r is None:
            self.r = rounded(self.h)
        return self.r


class Data:
    def __init__(self, paths):
        self.series = {}
        for path in paths:
            for symbol, frames in json.loads(Path(path).read_text())['series'].items():
                self.series.setdefault(symbol, {}).update(frames)
        self.cache = {}

    def bars(self, symbol, timeframe):
        if (symbol, timeframe) not in self.cache:
            if '1D' not in self.series.get(symbol, {}):
                daily = sorted(s for s in self.series if '1D' in self.series[s])
                raise SystemExit('no daily bars for %s in the given files (they hold daily bars for: %s)' % (symbol, ', '.join(daily)))
            s = self.series[symbol]['1D']
            self.cache[(symbol, timeframe)] = Bars(list(zip(s['t'], s['h'])), timeframe, '%s %s' % (symbol, timeframe))
        return self.cache[(symbol, timeframe)]


# ---- the three rules
def r9(x):
    """According to the Pine documentation, comparison operators round "float" operands to nine fractional digits.
    Every comparison that the script makes with an operator is made the same way here. pivot_highs() and `peak`
    stay exact: they stand for comparisons made inside ta.pivothigh()."""
    return round(x, 9)


FAR = 1e-8      # two values further apart than this compare the same way with and without the rounding, which
                # moves a value by less than 1e-9: the two inner loops below round only when the values are closer


def rounded(H):
    """The highs as a comparison operator sees them."""
    return [r9(h) for h in H]


def pivot_highs(H, left, right):
    """The bars that ta.pivothigh(high, left, right) reports: >= every bar on the left, > every bar on the right."""
    return [b for b in range(left, len(H) - right) if max(H[b - left:b]) <= H[b] and max(H[b + 1:b + right + 1]) < H[b]]


def swing_highs(H, left, right, tolerance):
    """Swing highs of the "consecutive swing highs" rule (left >= PEAK, right > PEAK).

    They are the bars of pivot_highs(), except where two peaks are within `tolerance` percent of each other: such
    peaks count as equal in height, and the earlier one is not a swing high when the later one is a strong peak
    (see below) among the `right` - PEAK bars after it. A peak is a ta.pivothigh(high, PEAK, PEAK) bar; every other
    bar is compared exactly.
      - The bar is a peak; among the `left` bars before it no ordinary bar is higher and no peak is higher by more
        than the tolerance ("strong" below).
      - Every one of the `right` bars after it is lower, and no strong peak among them comes within the tolerance.
        The last PEAK bars are not known to be peaks yet when the swing high is confirmed, so they are not counted.
    """
    factor = 1 + tolerance / 100
    n = len(H)
    peak = [PEAK <= b < n - PEAK and max(H[b - PEAK:b]) <= H[b] and max(H[b + 1:b + PEAK + 1]) < H[b] for b in range(n)]
    R = rounded(H)
    RF = [r9(h * factor) for h in H]                                 # and raised by the tolerance
    strong = [peak[b] and b >= left and all(R[i] <= (RF[b] if peak[i] else R[b]) for i in range(b - left, b)) for b in range(n)]
    return [b for b in range(left, n - right)
            if strong[b] and max(R[b + 1:b + right + 1]) < R[b]
            and not any(strong[c] and RF[c] >= R[b] for c in range(b + 1, b + right - PEAK + 1))]


def chain_lines(H, left, right, tolerance, every_link=EVERY_LINK):
    """"Consecutive swing highs" rule: [(a, b, bar whose close confirms b)], in order of confirmation.

    A swing high that is lower than the one before it gets a line from that one, but only when that one was not
    itself lower than its predecessor: the first line down from each new high. With every_link=True every lower
    swing high gets its line, so lines follow one another from second point to first point.
    """
    factor = 1 + tolerance / 100
    out, last, last_lower = [], None, False
    for b in swing_highs(H, left, right, tolerance):
        lower = last is not None and r9(H[b] * factor) < r9(H[last])
        if lower and (every_link or not last_lower):
            out.append((last, b, b + right))
        last, last_lower = b, lower
    return out


def top_line(H, R, swings, t, window, right):
    """"Highest high" rule as of the close of bar t: (a, b), with b None while there is no line. R = rounded(H)."""
    a = max(0, t - window + 1)
    for i in range(a + 1, t + 1):
        if R[i] >= R[a]:                                             # high[i] >= high[a]: the most recent bar on ties
            a = i
    flattest, b = None, None
    for s in swings[bisect.bisect_right(swings, a):]:
        if s + right > t:                                            # not confirmed yet
            break
        slope = (H[s] - H[a]) / (s - a)
        d = 1.0 if flattest is None else slope - flattest
        if d > FAR or (d > -FAR and r9(slope) >= r9(flattest)):      # slope >= flattest: the latest swing high on ties
            flattest, b = slope, s
    return a, b


def swing_lines(H, left, right, lookback):
    """"Swing high" rule: [(a, b, bar whose close confirms b)], in order of confirmation."""
    out = []
    for b in pivot_highs(H, left, right):
        steepest, a = 0.0, None
        for i in range(1, min(lookback, b) + 1):
            slope = (H[b] - H[b - i]) / i
            d = slope - steepest
            if d < -FAR or (d < FAR and r9(slope) < r9(steepest)):   # slope < steepest: the nearer bar on ties
                steepest, a = slope, b - i
        if a is not None:
            out.append((a, b, b + right))
    return out


def top_windows(bars, b, window=WINDOW, left=LEFT, right=RIGHT):
    """{first anchor: [bars t on which the "highest high" rule draws a line to b]}"""
    swings = pivot_highs(bars.h, left, right)
    found = {}
    if b in swings:
        R = bars.rounded()
        for t in range(b + right, min(bars.closed, b + 600)):
            a, second = top_line(bars.h, R, swings, t, window, right)
            if second == b:
                found.setdefault(a, []).append(t)
    return found


def swing_window(bars, b):
    """(first anchor, first bar, last bar) while the "swing high" rule's newest line ends at b, or None."""
    lines = swing_lines(bars.h[:bars.closed], LEFT, RIGHT, LOOKBACK)
    for k, (a, second, confirmed) in enumerate(lines):
        if second == b:
            following = lines[k + 1][2] if k + 1 < len(lines) else bars.closed
            return a, confirmed, following - 1
    return None


def verdict(bars, a, wanted):
    return 'exact' if a == wanted else 'first anchor %s (%+d bar)' % (name(bars.t[a]), a - wanted)


# ---- reports
def report(data, tolerance, every_link=EVERY_LINK):
    """Every line stays on the chart once it is drawn, so the table says when each rule first draws the line."""
    for symbol, timeframe, first, second in REFERENCES:
        bars = data.bars(symbol, timeframe)
        a, b = bars.at(first), bars.at(second)
        print('%s %s  %s -> %s' % (symbol, timeframe, name(bars.t[a]), name(bars.t[b])))
        lines = chain_lines(bars.h[:bars.closed], CHAIN_LEFT, CHAIN_RIGHT, tolerance, every_link)
        hits = [line for line in lines if line[1] == b]
        for anchor, _, confirmed in hits:
            print('    consecutive swing highs: %s, drawn at the close of %s' % (verdict(bars, anchor, a), name(bars.t[confirmed])))
        if not hits:
            near = ['%s -> %s' % (name(bars.t[x]), name(bars.t[y])) for x, y, _ in lines if a in (x, y) or x == b]
            print('    consecutive swing highs: no line to this bar' + ('; instead ' + ', '.join(near) if near else ''))
        found = top_windows(bars, b)
        for anchor in sorted(found, key=lambda x: found[x][0]):
            print('    highest high rule      : %s, drawn at the close of %s, newest line for %d bars'
                  % (verdict(bars, anchor, a), name(bars.t[found[anchor][0]]), len(found[anchor])))
        if not found:
            print('    highest high rule      : never')
        window = swing_window(bars, b)
        if window:
            print('    swing high rule        : %s, drawn at the close of %s, newest line for %d bars'
                  % (verdict(bars, window[0], a), name(bars.t[window[1]]), window[2] - window[1] + 1))
        else:
            print('    swing high rule        : never')


def spans(values):
    out = []
    for v in values:
        if out and v == out[-1][1] + 1:
            out[-1][1] = v
        else:
            out.append([v, v])
    return ', '.join('%d' % lo if lo == hi else '%d-%d' % (lo, hi) for lo, hi in out) or 'never'


def scan(data, tolerance, every_link=EVERY_LINK):
    refs = []
    for symbol, timeframe, first, second in REFERENCES:
        bars = data.bars(symbol, timeframe)
        refs.append((symbol, timeframe, bars, bars.at(first), bars.at(second)))

    def chained(left, right, percent):
        """(references drawn exactly, references drawn with the first anchor on the bar next to the one written down)"""
        exact = near = 0
        for _, _, bars, a, b in refs:
            starts = [x for x, y, _ in chain_lines(bars.h[:bars.closed], left, right, percent, every_link) if y == b]
            exact += a in starts
            near += a not in starts and any(abs(x - a) == 1 for x in starts)
        return exact, near

    print('"consecutive swing highs" rule, tolerance %.2f%%: references drawn exactly + with the first anchor one bar off' % tolerance)
    print('    right     ' + ' '.join('%4d' % r for r in range(6, 17)))
    for left in range(8, 17):
        print('    left %2d   ' % left + ' '.join('%2d+%d' % chained(left, right, tolerance) for right in range(6, 17)))
    print('    tolerance (%%) with swing lengths %d/%d' % (CHAIN_LEFT, CHAIN_RIGHT))
    for percent in (0, 0.01, 0.02, 0.03, 0.04, 0.05, 0.1, 0.2, 0.3, 0.5, 1.0):
        print('    %5.2f      %2d+%d' % ((percent,) + chained(CHAIN_LEFT, CHAIN_RIGHT, percent)))

    print('window lengths (20..400) with which the "highest high" rule draws the reference on at least one bar')
    count = {}
    for symbol, timeframe, bars, a, b in refs:
        good = [w for w in range(20, 401) if a in top_windows(bars, b, window=w)]
        for w in good:
            count[w] = count.get(w, 0) + 1
        print('    %-16s %-3s %s -> %s : %s' % (symbol, timeframe, name(bars.t[a]), name(bars.t[b]), spans(good)))
    for hits in sorted(set(count.values()), reverse=True)[:3]:
        print('    %d references: %s' % (hits, spans([w for w in range(20, 401) if count.get(w) == hits])))
    print('swing lengths with window %d: number of references drawn on at least one bar' % WINDOW)
    print('    right     ' + ' '.join('%2d' % r for r in range(1, 9)))
    for left in range(1, 9):
        row = [sum(1 for _, _, bars, a, b in refs if a in top_windows(bars, b, left=left, right=right)) for right in range(1, 9)]
        print('    left %d    ' % left + ' '.join('%2d' % v for v in row))


def listing(data, symbol, timeframe, tolerance, every_link):
    """Every line of the "consecutive swing highs" rule on the closed bars of one chart."""
    bars = data.bars(symbol, timeframe)
    highs = bars.h[:bars.closed]
    first = {line[:2] for line in chain_lines(highs, CHAIN_LEFT, CHAIN_RIGHT, tolerance, False)}
    recorded = {(bars.at(a), bars.at(b)) for s, tf, a, b in REFERENCES if (s, tf) == (symbol, timeframe)}
    lines = chain_lines(highs, CHAIN_LEFT, CHAIN_RIGHT, tolerance, every_link)
    for a, b, confirmed in lines:
        note = '' if (a, b) in first else '  follows from the line before it'
        if (a, b) in recorded:
            note += '  <- reference'
        elif (a - 1, b) in recorded:
            note += '  <- reference, written with its first point on the bar before'
        elif (a + 1, b) in recorded:
            note += '  <- reference, written with its first point on the next bar'
        print('%s -> %s, drawn at the close of %s%s' % (name(bars.t[a]), name(bars.t[b]), name(bars.t[confirmed]), note))
    print('%d lines on %d closed bars' % (len(lines), bars.closed))


def harness(data, out, chart, only=None):
    """Writes the script followed by a section that compares TradingView's results with the ones computed here.

    `only` = (first, last) keeps the requests of those references alone (numbered from 0 in the order of
    REFERENCES), so that the references can be checked in two runs if one run is too heavy."""
    symbol, timeframe = chart
    bars = data.bars(symbol, timeframe)
    highs = bars.h[:bars.closed]
    swings = pivot_highs(highs, LEFT, RIGHT)
    rounded_highs = rounded(highs)
    rules = {'Drawn': chain_lines(highs, CHAIN_LEFT, CHAIN_RIGHT, TOLERANCE, EVERY_LINK),        # what the script draws by default
             'Every': chain_lines(highs, CHAIN_LEFT, CHAIN_RIGHT, TOLERANCE, True),              # with its "every link" input on
             'Swing': swing_lines(highs, LEFT, RIGHT, LOOKBACK)}
    assert not EVERY_LINK                                           # the section below asks for the other mode with `true`
    position = {rule: -1 for rule in rules}
    sums = {'Drawn': 0, 'Top': 0, 'Swing': 0, 'Every': 0}
    checkpoints = [c for c in (99, 499, 999, 1499, 1999, 2499, 2999, 3999, 4999) if c < bars.closed - 20] + [bars.closed - 29]
    expected = []
    for t in range(bars.closed):
        pairs = {}
        for rule, lines in rules.items():                            # the newest line that bar t has confirmed
            while position[rule] + 1 < len(lines) and lines[position[rule] + 1][2] <= t:
                position[rule] += 1
            pairs[rule] = lines[position[rule]][:2] if position[rule] >= 0 else (-1, -1)
        a, b = top_line(highs, rounded_highs, swings, t, WINDOW, RIGHT)
        pairs['Top'] = (-1, -1) if b is None else (a, b)
        for rule, (a, b) in pairs.items():
            sums[rule] = (sums[rule] * 31 + (a + 2) * 1009 + (b + 2)) % MOD
        if t in checkpoints:
            expected.append((t, dict(sums)))
    drawn = min(position['Drawn'] + 1, MAX_LINES)

    # One request per reference: each rule is asked for its newest line shortly after it first draws the line
    # that ends on the bar written down. The expected first point is the one computed here, which for some
    # references is not the bar written down.
    cases = []
    for number, (ref_symbol, ref_timeframe, first, second) in enumerate(REFERENCES):
        if only and not only[0] <= number <= only[1]:
            continue
        ref = data.bars(ref_symbol, ref_timeframe)
        ref_highs = ref.h[:ref.closed]
        b = ref.at(second)
        case = {}
        for a, _, confirmed in [line for line in chain_lines(ref_highs, CHAIN_LEFT, CHAIN_RIGHT, TOLERANCE, EVERY_LINK) if line[1] == b]:
            case['Chain'] = (ref.close_time(confirmed) + 3600, ref.t[a], ref.t[b])
        for a, _, confirmed in [line for line in chain_lines(ref_highs, CHAIN_LEFT, CHAIN_RIGHT, TOLERANCE, True) if line[1] == b]:
            assert case['Chain'] == (ref.close_time(confirmed) + 3600, ref.t[a], ref.t[b])       # same line, same bar
            case['Every'] = case['Chain']
        found = top_windows(ref, b)
        if found:
            anchor = min(found, key=lambda x: found[x][0])
            case['Top'] = (ref.close_time(found[anchor][len(found[anchor]) // 2]) + 3600, ref.t[anchor], ref.t[b])
        window = swing_window(ref, b)
        if window:
            case['Swing'] = (ref.close_time((window[1] + window[2]) // 2) + 3600, ref.t[window[0]], ref.t[b])
        cases.append((number, ref_symbol, ref_timeframe, case))

    text = SCRIPT.read_text(encoding='utf-8')
    text += """
// ===== verification section: not part of the published script =====
var int csDrawn = 0
var int csTop = 0
var int csSwing = 0
var int csEvery = 0
var int lineCount = 0
[everyA, everyB] = chainLine(%d, %d, %s, true, true)
// Updated up to the last bar that had closed in the local files, so that the values do not depend on the day of the run.
if bar_index <= %d
    int gotDA = na(aIndex) ? -1 : aIndex
    int gotDB = na(bIndex) ? -1 : bIndex
    csDrawn := (csDrawn * 31 + (gotDA + 2) * 1009 + (gotDB + 2)) %% 1000003
    int gotTA = na(topA) ? -1 : bar_index - topA
    int gotTB = na(topB) ? -1 : bar_index - topB
    csTop := (csTop * 31 + (gotTA + 2) * 1009 + (gotTB + 2)) %% 1000003
    int gotSA = na(swingA) ? -1 : bar_index - swingA
    int gotSB = na(swingB) ? -1 : bar_index - swingB
    csSwing := (csSwing * 31 + (gotSA + 2) * 1009 + (gotSB + 2)) %% 1000003
    int gotEA = na(everyA) ? -1 : bar_index - everyA
    int gotEB = na(everyB) ? -1 : bar_index - everyB
    csEvery := (csEvery * 31 + (gotEA + 2) * 1009 + (gotEB + 2)) %% 1000003
    lineCount := trendLines.size()
""" % (CHAIN_LEFT, CHAIN_RIGHT, TOLERANCE, bars.closed - 1)         # the last bar that had closed in the files
    for i, (t, _) in enumerate(expected):
        text += 'var int cpDrawn%d = na\nvar int cpTop%d = na\nvar int cpSwing%d = na\nvar int cpEvery%d = na\nif bar_index == %d\n' % (i, i, i, i, t)
        text += '    cpDrawn%d := csDrawn\n    cpTop%d := csTop\n    cpSwing%d := csSwing\n    cpEvery%d := csEvery\n' % (i, i, i, i)
    text += """
dayOf(int offset) =>
    na(offset) ? na : int(time[nz(offset)] / 86400000)

// Both anchors of a line as one number, first day * 100000 + second day, or na while there is no line. All the
// request.*() calls of a script together may return at most 127 tuple elements, so each request returns 4 values.
bothDays(int aOffset, int bOffset) =>
    dayOf(aOffset) * 100000 + dayOf(bOffset)

refLines(int asOfChain, int asOfTop, int asOfSwing) =>
    var int chainDays = na
    var int topDays = na
    var int swingDays = na
    var int everyDays = na
    bool chainOn = time_close <= asOfChain
    bool topOn   = time_close <= asOfTop
    bool swingOn = time_close <= asOfSwing
    [ca, cb] = chainLine(%d, %d, %s, false, chainOn)
    [ea, eb] = chainLine(%d, %d, %s, true, chainOn)
    [ha, hb] = topLine(%d, %d, %d, topOn)
    [sa, sb] = swingLine(%d, %d, %d, swingOn)
    if chainOn
        chainDays := bothDays(ca, cb)
        everyDays := bothDays(ea, eb)
    if topOn
        topDays := bothDays(ha, hb)
    if swingOn
        swingDays := bothDays(sa, sb)
    [chainDays, topDays, swingDays, everyDays]

int maskChain = 0
int maskTop = 0
int maskSwing = 0
int maskEvery = 0
""" % (CHAIN_LEFT, CHAIN_RIGHT, TOLERANCE, CHAIN_LEFT, CHAIN_RIGHT, TOLERANCE, WINDOW, LEFT, RIGHT, LEFT, RIGHT, LOOKBACK)
    want = {'Chain': 0, 'Top': 0, 'Swing': 0, 'Every': 0}
    for i, ref_symbol, ref_timeframe, case in cases:
        as_of = [case[rule][0] * 1000 if rule in case else 0 for rule in ('Chain', 'Top', 'Swing')]
        text += '[r%dc, r%dh, r%ds, r%de] = request.security("%s", "%s", refLines(%d, %d, %d))\n' % (
            (i,) * 4 + (ref_symbol, ref_timeframe) + tuple(as_of))
        for rule, short in (('Chain', 'c'), ('Top', 'h'), ('Swing', 's'), ('Every', 'e')):
            if rule in case:
                _, a_time, b_time = case[rule]
                text += 'mask%s += (r%d%s == %d) ? %d : 0\n' % (rule, i, short, a_time // 86400 * 100000 + b_time // 86400, 1 << i)
                want[rule] += 1 << i
    text += 'plot(bar_index, "chk_barIndex")\nplot(lineCount, "chk_lineCount")\n'
    text += 'plot(maskChain, "chk_maskChain")\nplot(maskTop, "chk_maskTop")\nplot(maskSwing, "chk_maskSwing")\nplot(maskEvery, "chk_maskEvery")\n'
    text += 'plot(csDrawn, "chk_csDrawn")\nplot(csTop, "chk_csTop")\nplot(csSwing, "chk_csSwing")\nplot(csEvery, "chk_csEvery")\n'
    for i in range(len(expected)):
        text += 'plot(cpDrawn%d, "chk_cpDrawn%d")\nplot(cpTop%d, "chk_cpTop%d")\nplot(cpSwing%d, "chk_cpSwing%d")\nplot(cpEvery%d, "chk_cpEvery%d")\n' % ((i,) * 8)
    text += """
// Probes for two assumptions about the language: what ta.pivothigh() reports for the first bar of the chart, and
// how comparison operators compare "float" values. They are not compared with local results: every value above
// is the same whichever way they fall.
float probeOne   = bar_index >= 0 ? 1.0 : na                         // keeps the comparisons below out of compile time
float probePivot = ta.pivothigh(bar_index == 0 ? 2.0 : 1.0, 2, 2)
var float earlyPivot = 0.0
if bar_index == 2
    earlyPivot := nz(probePivot)
plot(earlyPivot, "chk_earlyPivot")
plot(20.0 * probeOne * 1.0005 < 20.01 * probeOne ? 1 : 0, "chk_exactCompare")
plot(20.0000000001 * probeOne < 20.0000000003 * probeOne ? 1 : 0, "chk_tenthDigit")
plot(20.000000001 * probeOne < 20.000000003 * probeOne ? 1 : 0, "chk_ninthDigit")
"""
    Path(out).write_text(text, encoding='utf-8')

    print('wrote %s: run it on %s %s with the default inputs and compare the chk_* plots of the last bar' % (out, symbol, timeframe))
    for rule in ('Chain', 'Top', 'Swing', 'Every'):
        print('    chk_mask%-5s %d (%d of %d references)' % (rule, want[rule], bin(want[rule]).count('1'), len(cases)))
    for i, (t, at) in enumerate(expected):
        print('    chk_cpDrawn%d %d, chk_cpTop%d %d, chk_cpSwing%d %d, chk_cpEvery%d %d (bar %d)'
              % (i, at['Drawn'], i, at['Top'], i, at['Swing'], i, at['Every'], t))
    print('    chk_csDrawn %d, chk_csTop %d, chk_csSwing %d, chk_csEvery %d, chk_lineCount %d, on bar %d and on every bar after it'
          % (sums['Drawn'], sums['Top'], sums['Swing'], sums['Every'], drawn, bars.closed - 1))
    print('    probes, to be read and not compared:')
    print('      chk_earlyPivot   0 = ta.pivothigh() does not report bar 0, which has no bar on its left (bar 1, which has one of the two, is not probed); 2 = it can report bar 0')
    print('      chk_exactCompare 1 = two values one unit in the last place apart (3.6e-15) are told apart, as an exact comparison does')
    print('          (exact only if the next two read 1 and 1: cutting off at the ninth digit also reads 1 here); 0 = they count as equal')
    print('      chk_tenthDigit and chk_ninthDigit: 0 and 1 = two values 2e-10 apart count as equal and two values 2e-9 apart do not, as with the')
    print('          documented rounding to nine fractional digits that r9() assumes (a comparison tolerance of that size reads the same);')
    print('          1 and 1 = the comparison is exact or finer than that; 0 and 0 = it is coarser')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('bars', nargs='+', help='JSON files with daily bars')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--scan', action='store_true', help='settings that keep the references')
    mode.add_argument('--lines', nargs=2, metavar=('SYMBOL', 'TIMEFRAME'), help='every line of the "consecutive swing highs" rule on one chart')
    mode.add_argument('--harness', metavar='OUT.pine', help='write the script with checks for TradingView')
    parser.add_argument('--chart', default='BINANCE:SOLUSDT', help='daily chart for the bar-by-bar check of --harness')
    parser.add_argument('--only', nargs=2, type=int, metavar=('FIRST', 'LAST'), help='for --harness: request only these references (numbered from 0)')
    parser.add_argument('--tolerance', type=float, default=TOLERANCE, help='percent, for the table, --scan and --lines (default %(default)s)')
    parser.add_argument('--every-link', action='store_true', help='for the table, --scan and --lines: also the lines that follow from the second point of a line')
    args = parser.parse_args()
    if args.only and (not args.harness or not 0 <= args.only[0] <= args.only[1] < len(REFERENCES)):
        parser.error('--only FIRST LAST needs --harness and 0 <= FIRST <= LAST <= %d' % (len(REFERENCES) - 1))
    bar_data = Data(args.bars)
    if args.scan:
        scan(bar_data, args.tolerance, args.every_link)
    elif args.lines:
        listing(bar_data, args.lines[0], args.lines[1], args.tolerance, args.every_link)
    elif args.harness:
        harness(bar_data, args.harness, (args.chart, '1D'), args.only)
    else:
        report(bar_data, args.tolerance, args.every_link)
