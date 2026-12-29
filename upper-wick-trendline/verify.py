"""Checks the anchor rules of upper_wick_trendline.pine against the reference lines. Does NOT execute Pine.

    python upper-wick-trendline/verify.py BARS.json [MORE.json ...]                      # reference table
    python upper-wick-trendline/verify.py BARS.json [MORE.json ...] --scan               # settings that keep the references
    python upper-wick-trendline/verify.py BARS.json [MORE.json ...] --lines SYMBOL TF    # every line of the default rule
    python upper-wick-trendline/verify.py BARS.json [MORE.json ...] --harness OUT.pine   # script + checks for TradingView
    python upper-wick-trendline/verify.py BARS.json [MORE.json ...] --harness-inputs OUT.pine   # the same for changed inputs
    python upper-wick-trendline/verify.py BARS.json [MORE.json ...] --harness-scaled OUT.pine   # the same for low prices
    python upper-wick-trendline/verify.py BARS.json [MORE.json ...] --harness-look OUT.pine     # the same for the drawings
    (--tolerance PERCENT and --first-only change the first three; --chart SYMBOL the last four; --only FIRST LAST is for --harness)

Each file holds daily bars: {"series": {SYMBOL: {"1D": {"t": [...], "h": [...]}}}}, t = bar open time in Unix
seconds (UTC). For the table and --scan the files must together hold every symbol of REFERENCES, and for --harness
the symbols of the references it requests and the symbol of its chart; the other modes need only the symbol of their
chart. If two files hold daily bars of the same symbol, those of the later file are used: bars are not merged. The
bars are not kept in this repository.

Higher timeframes are built from the daily bars the way TradingView builds them: nD bars are counted from
1 January of each year, weeks start on Monday, and nW bars are counted from the first Monday of each year.
chain_lines(), top_line() and swing_lines() mirror chainLine(), topLine() and swingLine() of the script, with the
same tie rules and the same confirmation timing: every result is "as of the close of bar t", and a bar that is
still forming is never used. dot_row() mirrors dotRow(), the row of dots to the right of a line.
"""
import argparse
import bisect
import calendar
import contextlib
import datetime
import json
import re
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / 'upper_wick_trendline.pine'
CHAIN_LEFT, CHAIN_RIGHT, TOLERANCE = 12, 12, 0.05   # the script's defaults: "consecutive swing highs" rule
EVERY_LINK = True                                   # its default: a line for every swing high lower than the one before it
PEAK = 2                                            # bars on either side that make a bar a peak, as in the script
WINDOW, LEFT, RIGHT, LOOKBACK = 100, 3, 3, 500      # the two tangent rules
MAX_LINES, DOT_BARS = 100, 50                        # lines kept on the chart, bars covered by the dots of a line
MOD = 1000003
# --harness-inputs: the inputs that the run changes. On the default chart the compared values would differ if the
# calculation ended one bar before or after this as-of time, or if one of the eight numbers stayed at its default.
AS_OF, KEPT = '2025-04-05', 5                       # as-of time (00:00 UTC), number of lines kept
CHANGED_CHAIN = 14, 10, 0.5                         # "consecutive swing highs": bars before, bars after, tolerance in %
CHANGED_WINDOW, CHANGED_LEFT, CHANGED_RIGHT, CHANGED_LOOKBACK = 60, 4, 2, 300   # the two tangent rules
# --harness-scaled: the swing lengths, the lookback and the number of lines kept that the run sets as inputs, and
# what the highs are multiplied or divided by (name in the plots, operator, number). Every number is a power of two
# or a few of them added up, so each result is the same "float" value in Pine and here.
SCALED_SWING, SCALED_LOOKBACK, SCALED_KEPT = 12, 100, 7
SCALES = (('p24', '/', 2.0 ** 24), ('p30', '/', 2.0 ** 30), ('p32', '/', 2.0 ** 32), ('p34', '/', 2.0 ** 34), ('x0625', '*', 0.625))
# --harness-look: lines kept and bars covered by the dots in its second run, lines kept in its third and fourth.
LOOK_KEPT, LOOK_DOT_BARS, LOOK_HALF = 5, 300, 7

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
        self.label = label

    def close_time(self, i):
        return self.t[i + 1]

    def at(self, date):
        """Index of the bar that opens on a date written as YYYY-MM-DD."""
        if unix(date) not in self.index:
            held = 'run from %s to %s' % (name(self.t[0]), name(self.t[-1])) if self.t else 'are empty'
            raise SystemExit('no %s bar opens on %s: the bars built from the given files %s' % (self.label, date, held))
        return self.index[unix(date)]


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
# How Pine compares two "float" values, as measured on TradingView on 2026-12-28 with the probes that
# --harness-inputs writes (the documentation describes a rounding to nine fractional digits instead):
#   - to a comparison operator, two values that differ by EPS or less are equal: a < b is true when b - a > EPS,
#     and a <= b when a - b <= EPS. Every comparison that the script makes with an operator is made that way here;
#   - ta.pivothigh() and ta.highest() tell apart two values that differ by 5e-11; nothing smaller was probed. They are
#     taken to compare the values as they are, so pivot_highs(), `peak` and max() stay exact.
# With EPS = 0 every comparison below is an ordinary one.
EPS = 1e-10


def less(a, b):
    """a < b as an operator of the script decides it; b > a is the same comparison."""
    return b - a > EPS


def at_most(a, b):
    """a <= b as an operator of the script decides it; b >= a is the same comparison."""
    return a - b <= EPS


@contextlib.contextmanager
def comparing_exactly():
    """Inside this block the rules compare the values as they are, which is not what TradingView does."""
    global EPS
    kept, EPS = EPS, 0.0
    try:
        yield
    finally:
        EPS = kept


def pivot_highs(H, left, right):
    """The bars that ta.pivothigh(high, left, right) reports: >= every bar on the left, > every bar on the right."""
    return [b for b in range(left, len(H) - right) if max(H[b - left:b]) <= H[b] and max(H[b + 1:b + right + 1]) < H[b]]


def swing_highs(H, left, right, tolerance):
    """Swing highs of the "consecutive swing highs" rule (left >= PEAK, right > PEAK).

    They are the bars of pivot_highs(), except where two peaks are within `tolerance` percent of each other: such
    peaks count as equal in height, and the earlier one is not a swing high when the later one is a strong peak
    (see below) among the `right` - PEAK bars after it. A peak is a ta.pivothigh(high, PEAK, PEAK) bar; the percentage
    is not applied to any other bar.
      - The bar is a peak; among the `left` bars before it no ordinary bar is higher and no peak is higher by more
        than the tolerance ("strong" below).
      - Every one of the `right` bars after it is lower, and no strong peak among them comes within the tolerance.
        The last PEAK bars are not known to be peaks yet when the swing high is confirmed, so they are not counted.
    Only the test for a peak compares the values as they are, as ta.pivothigh() does. The other conditions are operators
    of the script, so highs that differ by EPS or less count as equal: at very low prices the result can differ from
    that of pivot_highs() even where no two peaks are within the percentage, also with a tolerance of 0.
    """
    factor = 1 + tolerance / 100
    n = len(H)
    peak = [PEAK <= b < n - PEAK and max(H[b - PEAK:b]) <= H[b] and max(H[b + 1:b + PEAK + 1]) < H[b] for b in range(n)]
    F = [h * factor for h in H]                                      # the highs raised by the tolerance
    strong = [peak[b] and b >= left and all(at_most(H[i], F[b] if peak[i] else H[b]) for i in range(b - left, b)) for b in range(n)]
    return [b for b in range(left, n - right)
            if strong[b] and less(0.0, H[b])                         # the script's "strong > 0": true for any price above EPS
            and less(max(H[b + 1:b + right + 1]), H[b])
            and not any(strong[c] and at_most(H[b], F[c]) for c in range(b + 1, b + right - PEAK + 1))]


def chain_lines(H, left, right, tolerance, every_link=EVERY_LINK):
    """"Consecutive swing highs" rule: [(a, b, bar whose close confirms b)], in order of confirmation.

    A swing high that is lower than the one before it gets a line from that one, so lines follow one another from
    second point to first point while the swing highs keep falling. With every_link=False the line is drawn only when
    that earlier swing high was not itself lower than its predecessor: the first line down from each new high.
    """
    factor = 1 + tolerance / 100
    out, last, last_lower = [], None, False
    for b in swing_highs(H, left, right, tolerance):
        lower = last is not None and less(H[b] * factor, H[last])
        if lower and (every_link or not last_lower):
            out.append((last, b, b + right))
        last, last_lower = b, lower
    return out


def top_line(H, swings, t, window, right):
    """"Highest high" rule as of the close of bar t: (a, b), with b None while there is no line.

    The first anchor is the first bar of the script's queue (a sliding maximum). A bar leaves that queue when a
    later bar is at least as high to the `<=` operator, so the queue starts at the most recent bar with the highest
    high of the window, or, if a later bar comes within EPS of that high, at whatever the queue keeps from there on.
    """
    start = max(0, t - window + 1)
    top = max(H[start:t + 1])
    a = t - H[t:start - 1 if start else None:-1].index(top)          # the most recent bar with the highest high
    if a < t and top - max(H[a + 1:t + 1]) <= EPS:
        queue = [a]
        for i in range(a + 1, t + 1):
            while queue and H[queue[-1]] - H[i] <= EPS:              # high[queue.last()] <= high
                queue.pop()
            queue.append(i)
        a = queue[0]
    flattest, b = None, None
    for s in swings[bisect.bisect_right(swings, a):]:
        if s + right > t:                                            # not confirmed yet
            break
        slope = (H[s] - H[a]) / (s - a)
        if flattest is None or flattest - slope <= EPS:              # slope >= flattest: the latest swing high on ties
            flattest, b = slope, s
    return a, b


def swing_lines(H, left, right, lookback):
    """"Swing high" rule: [(a, b, bar whose close confirms b)], in order of confirmation."""
    out = []
    for b in pivot_highs(H, left, right):
        steepest, a = 0.0, None
        for i in range(1, min(lookback, b) + 1):
            slope = (H[b] - H[b - i]) / i
            if steepest - slope > EPS:                               # slope < steepest: the nearer bar on ties
                steepest, a = slope, b - i
        if a is not None:
            out.append((a, b, b + right))
    return out


def dot_row(H, a, b, bars):
    """The dots that carry the line a -> b on to the right as [(bar, price)]: dotRow() of the script."""
    points = []
    per_bar = (H[b] - H[a]) / (b - a)
    for k in range(bars + 1 if bars > 0 else 0):
        price = H[b] + per_bar * k
        if less(price / H[b], 0.5):
            break
        points.append((b + k, price))
    return points if len(points) > 1 else []


def dot_rows(H, lines, kept, bars):
    """The rows of dots of the newest `kept` lines: each covers `bars` bars, or fewer when the next line has its second
    point before that."""
    ends = [min(bars, following[1] - line[1]) for line, following in zip(lines, lines[1:])] + [bars]
    return [dot_row(H, line[0], line[1], end) for line, end in list(zip(lines, ends))[-kept:]]


def top_windows(bars, b, window=WINDOW, left=LEFT, right=RIGHT):
    """{first anchor: [bars t on which the "highest high" rule draws a line to b]}"""
    swings = pivot_highs(bars.h, left, right)
    found = {}
    if b in swings:
        for t in range(b + right, min(bars.closed, b + 600)):
            a, second = top_line(bars.h, swings, t, window, right)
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
    rules = {'Drawn': chain_lines(highs, CHAIN_LEFT, CHAIN_RIGHT, TOLERANCE, EVERY_LINK),        # what the script draws by default
             'First': chain_lines(highs, CHAIN_LEFT, CHAIN_RIGHT, TOLERANCE, False),             # with its "every link" input off
             'Swing': swing_lines(highs, LEFT, RIGHT, LOOKBACK)}
    assert EVERY_LINK                                               # the section below asks for the other mode with `false`
    position = {rule: -1 for rule in rules}
    sums = {'Drawn': 0, 'Top': 0, 'Swing': 0, 'First': 0}
    checkpoints = [c for c in (99, 499, 999, 1499, 1999, 2499, 2999, 3999, 4999) if c < bars.closed - 20] + [bars.closed - 29]
    expected = []
    for t in range(bars.closed):
        pairs = {}
        for rule, lines in rules.items():                            # the newest line that bar t has confirmed
            while position[rule] + 1 < len(lines) and lines[position[rule] + 1][2] <= t:
                position[rule] += 1
            pairs[rule] = lines[position[rule]][:2] if position[rule] >= 0 else (-1, -1)
        a, b = top_line(highs, swings, t, WINDOW, RIGHT)
        pairs['Top'] = (-1, -1) if b is None else (a, b)
        for rule, (a, b) in pairs.items():
            sums[rule] = (sums[rule] * 31 + (a + 2) * 1009 + (b + 2)) % MOD
        if t in checkpoints:
            expected.append((t, dict(sums)))
    drawn = min(position['Drawn'] + 1, MAX_LINES)

    # One request per reference: each rule is asked for its newest line at a time when that line ends on the bar
    # written down: an hour after the close at which the "consecutive swing highs" rule draws it, and for the other
    # two rules halfway through the bars on which it is their newest line. The expected first point is the one
    # computed here, which for some references is not the bar written down.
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
        for a, _, confirmed in [line for line in chain_lines(ref_highs, CHAIN_LEFT, CHAIN_RIGHT, TOLERANCE, False) if line[1] == b]:
            assert case['Chain'] == (ref.close_time(confirmed) + 3600, ref.t[a], ref.t[b])       # same line, same bar
            case['First'] = case['Chain']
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
var int csFirst = 0
var int lineCount = 0
[firstA, firstB] = chainLine(%d, %d, %s, false, true)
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
    int gotFA = na(firstA) ? -1 : bar_index - firstA
    int gotFB = na(firstB) ? -1 : bar_index - firstB
    csFirst := (csFirst * 31 + (gotFA + 2) * 1009 + (gotFB + 2)) %% 1000003
    lineCount := trendLines.size()
""" % (CHAIN_LEFT, CHAIN_RIGHT, TOLERANCE, bars.closed - 1)         # the last bar that had closed in the files
    for i, (t, _) in enumerate(expected):
        text += 'var int cpDrawn%d = na\nvar int cpTop%d = na\nvar int cpSwing%d = na\nvar int cpFirst%d = na\nif bar_index == %d\n' % (i, i, i, i, t)
        text += '    cpDrawn%d := csDrawn\n    cpTop%d := csTop\n    cpSwing%d := csSwing\n    cpFirst%d := csFirst\n' % (i, i, i, i)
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
    var int firstDays = na
    bool chainOn = time_close <= asOfChain
    bool topOn   = time_close <= asOfTop
    bool swingOn = time_close <= asOfSwing
    [ca, cb] = chainLine(%d, %d, %s, true, chainOn)
    [fa, fb] = chainLine(%d, %d, %s, false, chainOn)
    [ha, hb] = topLine(%d, %d, %d, topOn)
    [sa, sb] = swingLine(%d, %d, %d, swingOn)
    if chainOn
        chainDays := bothDays(ca, cb)
        firstDays := bothDays(fa, fb)
    if topOn
        topDays := bothDays(ha, hb)
    if swingOn
        swingDays := bothDays(sa, sb)
    [chainDays, topDays, swingDays, firstDays]

int maskChain = 0
int maskTop = 0
int maskSwing = 0
int maskFirst = 0
""" % (CHAIN_LEFT, CHAIN_RIGHT, TOLERANCE, CHAIN_LEFT, CHAIN_RIGHT, TOLERANCE, WINDOW, LEFT, RIGHT, LEFT, RIGHT, LOOKBACK)
    want = {'Chain': 0, 'Top': 0, 'Swing': 0, 'First': 0}
    for i, ref_symbol, ref_timeframe, case in cases:
        as_of = [case[rule][0] * 1000 if rule in case else 0 for rule in ('Chain', 'Top', 'Swing')]
        text += '[r%dc, r%dh, r%ds, r%df] = request.security("%s", "%s", refLines(%d, %d, %d))\n' % (
            (i,) * 4 + (ref_symbol, ref_timeframe) + tuple(as_of))
        for rule, short in (('Chain', 'c'), ('Top', 'h'), ('Swing', 's'), ('First', 'f')):
            if rule in case:
                _, a_time, b_time = case[rule]
                text += 'mask%s += (r%d%s == %d) ? %d : 0\n' % (rule, i, short, a_time // 86400 * 100000 + b_time // 86400, 1 << i)
                want[rule] += 1 << i
    text += 'plot(bar_index, "chk_barIndex")\nplot(lineCount, "chk_lineCount")\n'
    text += 'plot(maskChain, "chk_maskChain")\nplot(maskTop, "chk_maskTop")\nplot(maskSwing, "chk_maskSwing")\nplot(maskFirst, "chk_maskFirst")\n'
    text += 'plot(csDrawn, "chk_csDrawn")\nplot(csTop, "chk_csTop")\nplot(csSwing, "chk_csSwing")\nplot(csFirst, "chk_csFirst")\n'
    for i in range(len(expected)):
        text += 'plot(cpDrawn%d, "chk_cpDrawn%d")\nplot(cpTop%d, "chk_cpTop%d")\nplot(cpSwing%d, "chk_cpSwing%d")\nplot(cpFirst%d, "chk_cpFirst%d")\n' % ((i,) * 8)
    # Both behaviours probed below were measured on 2026-12-28 (see EPS). The probes stay in the file, so that every
    # later run shows whether TradingView has changed them.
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
    for rule in ('Chain', 'Top', 'Swing', 'First'):
        print('    chk_mask%-5s %d (%d of %d references)' % (rule, want[rule], bin(want[rule]).count('1'), len(cases)))
    for i, (t, at) in enumerate(expected):
        print('    chk_cpDrawn%d %d, chk_cpTop%d %d, chk_cpSwing%d %d, chk_cpFirst%d %d (bar %d)'
              % (i, at['Drawn'], i, at['Top'], i, at['Swing'], i, at['First'], t))
    print('    chk_csDrawn %d, chk_csTop %d, chk_csSwing %d, chk_csFirst %d, chk_lineCount %d, on bar %d and on every bar after it'
          % (sums['Drawn'], sums['Top'], sums['Swing'], sums['First'], drawn, bars.closed - 1))
    print('    probes, to be read and not compared (in brackets: what TradingView returned on 2026-12-28):')
    print('      chk_earlyPivot [0]: 0 = ta.pivothigh() does not report bar 0, which has no bar on its left; 2 = it can report bar 0')
    print('      chk_exactCompare [0], chk_tenthDigit [1], chk_ninthDigit [1]: 1 = an operator tells apart two values that are 3.6e-15, 2e-10 and 2e-9 apart')
    print('          0, 1, 1 = a tolerance between those sizes, which the probes of --harness-inputs put at 1e-10 (EPS in verify.py);')
    print('          1, 1, 1 would be an exact comparison, and 0, 0, 1 the rounding to nine fractional digits of the documentation')


def newest_by_bar(lines, count):
    """For each of `count` bars, the two points of the newest of `lines` that the bar has confirmed, or (-1, -1)."""
    pairs, position = [], -1
    for t in range(count):
        while position + 1 < len(lines) and lines[position + 1][2] <= t:
            position += 1
        pairs.append(lines[position][:2] if position >= 0 else (-1, -1))
    return pairs


def top_by_bar(highs, window, left, right):
    """For each bar, the two points of the "highest high" rule as of its close, or (-1, -1)."""
    swings = pivot_highs(highs, left, right)
    pairs = [top_line(highs, swings, t, window, right) for t in range(len(highs))]
    return [(-1, -1) if b is None else (a, b) for a, b in pairs]


def checksum(pairs):
    """One number for a sequence of point pairs, built the way the check sections of the harness files build it."""
    total = 0
    for a, b in pairs:
        total = (total * 31 + (a + 2) * 1009 + (b + 2)) % MOD
    return total


PROBES = """
// ===== probes: how "float" values are compared, and what two built-ins report at the start of the chart.
// Not part of the published script. Nothing here is compared with a price: every value is made from literals. =====
float pbOne = bar_index >= 0 ? 1.0 : na                              // keeps the expressions below out of compile time
var array<float> PB_LADDER = array.from(1e-15, 1e-14, 1e-13, 1e-12, 1e-11, 2e-11, 3e-11, 4e-11, 4.9e-11, 5.1e-11, 6e-11, 8e-11, 9e-11, 9.9e-11, 1e-10, 1.01e-10, 1.1e-10, 1.5e-10, 2e-10, 3e-10, 1e-9)

// Bit k is set when a < a + PB_LADDER[k].
pbLadder(float a) =>
    int mask = 0
    int bit = 1
    for d in PB_LADDER
        if a * pbOne < (a + d) * pbOne
            mask += bit
        bit *= 2
    mask

// Twelve results for one pair, bits 0 to 11: x<y, x<=y, x>y, x>=y, x==y, x!=y, y<x, y<=x, y>x, y>=x, y==x, y!=x.
pbPair(float p, float q) =>
    float x = p * pbOne
    float y = q * pbOne
    int mask = 0
    mask += (x < y) ? 1 : 0
    mask += (x <= y) ? 2 : 0
    mask += (x > y) ? 4 : 0
    mask += (x >= y) ? 8 : 0
    mask += (x == y) ? 16 : 0
    mask += (x != y) ? 32 : 0
    mask += (y < x) ? 64 : 0
    mask += (y <= x) ? 128 : 0
    mask += (y > x) ? 256 : 0
    mask += (y >= x) ? 512 : 0
    mask += (y == x) ? 1024 : 0
    mask += (y != x) ? 2048 : 0
    mask

plot(pbLadder(0.0), "pb_lad_zero")
plot(pbLadder(1.0), "pb_lad_one")
plot(pbLadder(1.0 + 3e-11), "pb_lad_one_off")
plot(pbLadder(20.0), "pb_lad_twenty")
plot(pbLadder(0.001), "pb_lad_milli")
plot(pbLadder(1000.0), "pb_lad_thousand")
plot(pbLadder(0.000001), "pb_lad_micro")
plot(pbLadder(0.000000001), "pb_lad_nano")
plot(pbLadder(-1.0), "pb_lad_minus_one")
plot(pbPair(1.0, 1.0), "pb_pair_same")
plot(pbPair(1.0, 1.0 + 5e-11), "pb_pair_inside")
plot(pbPair(1.0, 1.0 + 3e-10), "pb_pair_outside")
plot(pbPair(0.0, 1e-10), "pb_pair_zero_edge")
plot(pbPair(0.0, 5e-11), "pb_pair_zero_inside")

// Built-ins on made-up series: every sixth bar is higher than the others by 5e-11 or by 3e-10.
float pbIn       = bar_index % 6 == 3 ? 1.0 + 5e-11 : 1.0
float pbOut      = bar_index % 6 == 3 ? 1.0 + 3e-10 : 1.0
float pbPivotIn  = ta.pivothigh(pbIn, 2, 2)
float pbPivotOut = ta.pivothigh(pbOut, 2, 2)
float pbHighIn   = ta.highest(pbIn, 6)
float pbHighOut  = ta.highest(pbOut, 6)
var int pbPivotInCount  = 0
var int pbPivotOutCount = 0
var int pbHighBars      = 0
var int pbHighInCount   = 0
if not na(pbPivotIn)
    pbPivotInCount += 1
if not na(pbPivotOut)
    pbPivotOutCount += 1
if not na(pbHighIn)
    pbHighBars += 1
    if (pbHighIn - 1.0) * 1e12 > 25
        pbHighInCount += 1
plot(pbPivotInCount, "pb_pivot_inside_count")
plot(pbPivotOutCount, "pb_pivot_outside_count")
plot(pbHighBars, "pb_highest_bars")
plot(pbHighInCount, "pb_highest_inside_count")
plot((pbHighIn - 1.0) * 1e12, "pb_highest_inside_last")
plot((pbHighOut - 1.0) * 1e12, "pb_highest_outside_last")
plot((math.max(1.0 * pbOne, (1.0 + 5e-11) * pbOne) - 1.0) * 1e12, "pb_max_inside_ab")
plot((math.max((1.0 + 5e-11) * pbOne, 1.0 * pbOne) - 1.0) * 1e12, "pb_max_inside_ba")

// Two equal highs two bars apart: which of them does ta.pivothigh(…, 2, 2) report?
float pbTie      = (bar_index % 8 == 3 or bar_index % 8 == 5) ? 2.0 : 1.0
float pbTiePivot = ta.pivothigh(pbTie, 2, 2)
var int pbTieEarlier = 0
var int pbTieLater   = 0
if not na(pbTiePivot)
    if bar_index % 8 == 5
        pbTieEarlier += 1
    if bar_index % 8 == 7
        pbTieLater += 1
plot(pbTieEarlier, "pb_tie_earlier_count")
plot(pbTieLater, "pb_tie_later_count")

// The start of the chart: bar 1 as a pivot (it has one of the two bars on its left), and ta.highest(…, 5) on bars 2 and 4.
float pbEarlyPivot = ta.pivothigh(bar_index == 1 ? 2.0 : 1.0, 2, 2)
float pbEarlyHigh  = ta.highest(bar_index == 0 ? 7.0 : 3.0, 5)
var float pbPivotBar1 = 0.0
var float pbHighAt2   = 0.0
var float pbHighAt4   = 0.0
if bar_index == 3
    pbPivotBar1 := nz(pbEarlyPivot)
if bar_index == 2
    pbHighAt2 := nz(pbEarlyHigh, -1.0)
if bar_index == 4
    pbHighAt4 := nz(pbEarlyHigh, -1.0)
plot(pbPivotBar1, "pb_pivot_bar1")
plot(pbHighAt2, "pb_highest_at_bar2")
plot(pbHighAt4, "pb_highest_at_bar4")

// Checks of the literals, and the three probes of the first run once more.
plot(((1.0 + 3e-11) * pbOne - 1.0 * pbOne) * 1e15, "pb_literal_3e-11")
plot(1e-10 * pbOne * 1e20, "pb_literal_1e-10")
plot(20.0 * pbOne * 1.0005 < 20.01 * pbOne ? 1 : 0, "pb_old_exactCompare")
plot(20.0000000001 * pbOne < 20.0000000003 * pbOne ? 1 : 0, "pb_old_tenthDigit")
plot(20.000000001 * pbOne < 20.000000003 * pbOne ? 1 : 0, "pb_old_ninthDigit")
"""


def harness_inputs(data, out, chart):
    """Writes the script followed by a second check, for a run with twelve inputs changed: the lengths and the
    tolerance of the three rules (CHANGED_...), only the bars that had closed by AS_OF are used, KEPT lines are kept,
    only the newest line is extended and the markers are on. The section compares the three rules bar by bar, reads the
    lines and markers back, and ends with probes of the language. Expected values are also printed for a second run of
    the same file, with the default inputs except that the "highest high" rule draws and the markers are on."""
    symbol, timeframe = chart
    bars = data.bars(symbol, timeframe)
    highs = bars.h[:bars.closed]
    if not bars.t or bars.t[-1] < unix(AS_OF):                       # the run may have bars in scope that the files lack
        held = 'end on %s' % name(bars.t[-1]) if bars.t else 'are empty'
        raise SystemExit('the daily bars of %s %s: --harness-inputs needs the bars up to %s' % (symbol, held, AS_OF))
    # A daily bar is taken to close 24 hours after it opens: before a weekend the next bar opens later than that.
    in_scope = [t for t in range(bars.closed) if bars.t[t] + 86400 <= unix(AS_OF)]
    rules = {'Drawn': chain_lines(highs, *CHANGED_CHAIN, EVERY_LINK), 'Swing': swing_lines(highs, CHANGED_LEFT, CHANGED_RIGHT, CHANGED_LOOKBACK)}
    drawn = [line for line in rules['Drawn'] if in_scope and line[2] <= in_scope[-1]]
    if not drawn:
        raise SystemExit('the rule draws no line on %s %s until %s: choose another chart' % (symbol, timeframe, AS_OF))
    frozen = [min(t, in_scope[-1]) for t in range(bars.closed)]     # nothing is computed after the as-of time
    by_bar = {rule: newest_by_bar(lines, bars.closed) for rule, lines in rules.items()}
    by_bar['Top'] = top_by_bar(highs, CHANGED_WINDOW, CHANGED_LEFT, CHANGED_RIGHT)
    sums = {rule: checksum(pairs[t] for t in frozen) for rule, pairs in by_bar.items()}
    oldest, newest = drawn[-KEPT:][0], drawn[-1]
    kept = len(drawn[-KEPT:])
    # The same file serves a second run, with the default inputs except the rule and the markers: the "highest high" rule
    # draws. A line is drawn whenever that rule names two points other than those of the newest line, also points it named
    # before.
    top_default = top_by_bar(highs, WINDOW, LEFT, RIGHT)
    swing_default = newest_by_bar(swing_lines(highs, LEFT, RIGHT, LOOKBACK), bars.closed)
    top_drawn = []                                                   # [(a, b, bar at whose close the line is drawn)]
    for t, pair in enumerate(top_default):
        if pair != (-1, -1) and (not top_drawn or pair != top_drawn[-1][:2]):
            top_drawn.append(pair + (t,))
    top_kept = top_drawn[-MAX_LINES:]
    top_sums = {'Drawn': checksum(newest_by_bar(top_drawn, bars.closed)), 'Top': checksum(top_default), 'Swing': checksum(swing_default)}

    text = SCRIPT.read_text(encoding='utf-8')
    text += """
// ===== second check: not part of the published script. For a run with the inputs that verify.py names changed;
// the drawing objects are read back. =====
var int cs2Drawn = 0
var int cs2Top = 0
var int cs2Swing = 0
if bar_index <= %d
    int got2DA = na(aIndex) ? -1 : aIndex
    int got2DB = na(bIndex) ? -1 : bIndex
    cs2Drawn := (cs2Drawn * 31 + (got2DA + 2) * 1009 + (got2DB + 2)) %% 1000003
    int got2TA = na(topA) ? -1 : bar_index - topA
    int got2TB = na(topB) ? -1 : bar_index - topB
    cs2Top := (cs2Top * 31 + (got2TA + 2) * 1009 + (got2TB + 2)) %% 1000003
    int got2SA = na(swingA) ? -1 : bar_index - swingA
    int got2SB = na(swingB) ? -1 : bar_index - swingB
    cs2Swing := (cs2Swing * 31 + (got2SA + 2) * 1009 + (got2SB + 2)) %% 1000003
int firstX1 = na
int firstX2 = na
float firstY1 = na
float firstY2 = na
int lastX1 = na
int lastX2 = na
float lastY1 = na
float lastY2 = na
float lastPrice = na
int firstMarkX = na
float firstMarkY = na
int lastMarkX = na
float lastMarkY = na
if trendLines.size() > 0
    line firstLine = trendLines.first()
    line lastLine = trendLines.last()
    firstX1 := firstLine.get_x1()
    firstX2 := firstLine.get_x2()
    firstY1 := firstLine.get_y1()
    firstY2 := firstLine.get_y2()
    lastX1 := lastLine.get_x1()
    lastX2 := lastLine.get_x2()
    lastY1 := lastLine.get_y1()
    lastY2 := lastLine.get_y2()
    lastPrice := lastLine.get_price(bar_index)
if anchorMarks.size() > 0
    label firstMark = anchorMarks.first()
    label lastMark = anchorMarks.last()
    firstMarkX := firstMark.get_x()
    firstMarkY := firstMark.get_y()
    lastMarkX := lastMark.get_x()
    lastMarkY := lastMark.get_y()
plot(bar_index, "chk2_barIndex")
plot(cs2Drawn, "chk2_csDrawn")
plot(cs2Top, "chk2_csTop")
plot(cs2Swing, "chk2_csSwing")
plot(trendLines.size(), "chk2_lineCount")
plot(label.all.size(), "chk2_markCount")
plot(firstX1, "chk2_firstX1")
plot(firstX2, "chk2_firstX2")
plot(firstY1, "chk2_firstY1")
plot(firstY2, "chk2_firstY2")
plot(lastX1, "chk2_lastX1")
plot(lastX2, "chk2_lastX2")
plot(lastY1, "chk2_lastY1")
plot(lastY2, "chk2_lastY2")
plot(lastPrice, "chk2_lastPrice")
plot(firstMarkX, "chk2_firstMarkX")
plot(firstMarkY, "chk2_firstMarkY")
plot(lastMarkX, "chk2_lastMarkX")
plot(lastMarkY, "chk2_lastMarkY")
""" % (bars.closed - 1)                                              # the last bar that had closed in the files
    Path(out).write_text(text + PROBES, encoding='utf-8')

    print('wrote %s: run it on %s %s with twelve inputs changed and compare the chk2_* plots of the last bar' % (out, symbol, timeframe))
    print('    inputs: "왼쪽 봉 수" %d, "오른쪽 봉 수" %d, "같은 높이로 보는 고가 차이 (%%)" %s,' % CHANGED_CHAIN)
    print('            "구간 최고점 접선: 구간 길이 (봉)" %d, "스윙 고점: 왼쪽 봉 수" %d, "스윙 고점: 오른쪽 봉 수" %d, "스윙 고점 접선: 첫째 점 탐색 구간 (봉)" %d,'
          % (CHANGED_WINDOW, CHANGED_LEFT, CHANGED_RIGHT, CHANGED_LOOKBACK))
    print('            "오른쪽으로 연장할 선" "가장 최근 선만", "남겨 둘 선의 최대 개수" %d, "두 점에 표식 표시" on,' % KEPT)
    print('            "기준 시각까지만 계산" on, "기준 시각" %s 00:00 UTC (%d)' % (AS_OF, unix(AS_OF) * 1000))
    print('    chk2_csDrawn %d, chk2_csTop %d, chk2_csSwing %d, on bar %d and on every bar after it'
          % (sums['Drawn'], sums['Top'], sums['Swing'], bars.closed - 1))
    print('    chk2_lineCount %d, chk2_markCount %d (the rule draws %d lines until the as-of time and %d on all the closed bars)'
          % (kept, 2 * kept, len(drawn), len(rules['Drawn'])))
    for which, (a, b, _), note in (('first', oldest, 'the oldest line that is kept'), ('last', newest, 'the newest line')):
        print('    chk2_%sX1 %d, chk2_%sX2 %d, chk2_%sY1 %s, chk2_%sY2 %s (%s -> %s, %s)'
              % (which, a, which, b, which, highs[a], which, highs[b], name(bars.t[a]), name(bars.t[b]), note))
    print('    chk2_firstMarkX %d, chk2_firstMarkY %s, chk2_lastMarkX %d, chk2_lastMarkY %s (the first point of the oldest line, the second point of the newest)'
          % (oldest[0], highs[oldest[0]], newest[1], highs[newest[1]]))
    print('    chk2_lastPrice = the first plot of the script ("가장 최근 선의 현재 값 (연장점, 일반 눈금의 연장선)") on every bar, up to the last digits of a "float"')
    print('    the plots of the script on bar N: %s and %s as the two highs, N - %d and N - %d as the bars back'
          % (highs[newest[0]], highs[newest[1]], newest[0], newest[1]))
    if top_kept:
        last = bars.closed - 1
        print('    a second run of the same file, with the default inputs except "두 점을 고르는 규칙" "구간 최고점 접선" and "두 점에 표식 표시" on:')
        print('    compare the plots of bar %d, the last bar that had closed in the local files (bars that closed later can add lines)' % last)
        print('      chk2_csDrawn %d, chk2_csTop %d, chk2_csSwing %d' % (top_sums['Drawn'], top_sums['Top'], top_sums['Swing']))
        print('      chk2_lineCount %d, chk2_markCount %d (the rule draws %d lines)' % (len(top_kept), 2 * len(top_kept), len(top_drawn)))
        for which, (a, b, _), note in (('first', top_kept[0], 'the oldest line that is kept'), ('last', top_kept[-1], 'the newest line')):
            print('      chk2_%sX1 %d, chk2_%sX2 %d, chk2_%sY1 %s, chk2_%sY2 %s (%s -> %s, %s)'
                  % (which, a, which, b, which, highs[a], which, highs[b], name(bars.t[a]), name(bars.t[b]), note))
        print('      chk2_firstMarkX %d, chk2_firstMarkY %s, chk2_lastMarkX %d, chk2_lastMarkY %s'
              % (top_kept[0][0], highs[top_kept[0][0]], top_kept[-1][1], highs[top_kept[-1][1]]))
        print('      chk2_lastPrice = the first plot of the script; its plots on bar %d: %s and %s as the two highs, %d and %d as the bars back'
              % (last, highs[top_kept[-1][0]], highs[top_kept[-1][1]], last - top_kept[-1][0], last - top_kept[-1][1]))
    print('    probes of the language, to be read and not compared (in brackets: what TradingView returned on 2026-12-28, on bar 2329):')
    print('      pb_lad_*: bit k is set when x < x + step k, for the steps 1e-15 ... 1e-9 of PB_LADDER (bit 14 is 1e-10)')
    print('          [2080768 = the steps of 1e-10 and more, for x = 1, 1 + 3e-11, 0.001, 1000, 0.000001, 0.000000001 and -1;')
    print('           2064384 = the steps above 1e-10, for x = 0 and 20, where (x + 1e-10) - x is not above 1e-10 in "float" arithmetic]')
    print('          so a < b when b - a > 1e-10, whatever the size of the values: neither a rounding nor a relative tolerance')
    print('      pb_pair_*: twelve comparisons of two values [1690 = equal, for 1 and 1, 1 and 1 + 5e-11, 0 and 1e-10, 0 and 5e-11;')
    print('           2851 = the first is smaller, for 1 and 1 + 3e-10]')
    print('      pb_pivot_inside_count [388, as pb_pivot_outside_count]: ta.pivothigh() reports a bar that is 5e-11 above its neighbours')
    print('      pb_highest_inside_count [2325, as pb_highest_bars], pb_highest_inside_last, pb_max_inside_ab, pb_max_inside_ba [50.000004 each]:')
    print('          ta.highest() and math.max() return a value that is 5e-11 above the others: the tolerance of the operators does not apply to them')
    print('      pb_highest_outside_last [300.000025]: the same reading of ta.highest() for a value that is 3e-10 above the others')
    print('      pb_tie_earlier_count [0], pb_tie_later_count [291]: of two equal highs two bars apart ta.pivothigh() reports the later one')
    print('      pb_pivot_bar1 [0]: ta.pivothigh(..., 2, 2) does not report bar 1, which has one bar on its left')
    print('      pb_highest_at_bar2 [-1 = na], pb_highest_at_bar4 [7]: ta.highest(..., 5) is na until five bars exist')
    print('      pb_literal_3e-11 [30000.00248], pb_literal_1e-10 [10000000000]: the literals keep their digits')
    print('      pb_old_exactCompare [0], pb_old_tenthDigit [1], pb_old_ninthDigit [1]: the three probes of --harness once more')


def with_source(text):
    """The script with the series that its three rule functions read as their first parameter, `src`: the same code,
    which the script calls with `high` and a check can call with other prices."""
    names = r'\b(chainLine|topLine|swingLine)\('
    lines, inside, changed = [], False, 0
    for line in text.split('\n'):
        code, mark, comment = line.partition('//')
        assert code.count('"') % 2 == 0, line                       # no "//" inside a string
        if re.match(names, line):                                    # a definition starts in the first column
            inside = True
            code = code.replace('(', '(float src, ', 1)
        elif inside and line[:1] not in ('', ' '):
            inside = False
        elif inside:
            code, n = re.subn(r'\bhigh\b', 'src', code)
            changed += n
        if not inside:
            code = re.sub(names, r'\1(high, ', code)
        lines.append(code + mark + comment)
    result = '\n'.join(lines)
    assert changed == 10 and result.count('(float src, ') == 3 and len(re.findall(names[2:] + 'high, ', result)) == 3
    return result


def harness_scaled(data, out, chart):
    """Writes a copy of the script whose three rule functions take the series they read, followed by a third check:
    the functions are run on the highs multiplied by small factors, where the comparison tolerance of the language
    decides, and the lines drawn with five inputs changed (the "swing high" rule draws) are read back."""
    symbol, timeframe = chart
    bars = data.bars(symbol, timeframe)
    highs = bars.h[:bars.closed]
    count = bars.closed
    lines = swing_lines(highs, SCALED_SWING, SCALED_SWING, SCALED_LOOKBACK)        # what the script draws in this run
    if not lines:
        raise SystemExit('the "swing high" rule draws no line on %s %s: choose another chart' % (symbol, timeframe))
    main = {'Chain': checksum(newest_by_bar(chain_lines(highs, CHAIN_LEFT, CHAIN_RIGHT, TOLERANCE, EVERY_LINK), count)),
            'Top': checksum(top_by_bar(highs, WINDOW, SCALED_SWING, SCALED_SWING)),
            'Swing': checksum(newest_by_bar(lines, count))}

    def sums(scaled):
        return [checksum(newest_by_bar(chain_lines(scaled, CHAIN_LEFT, CHAIN_RIGHT, TOLERANCE, EVERY_LINK), count)),
                checksum(newest_by_bar(chain_lines(scaled, CHAIN_LEFT, CHAIN_RIGHT, TOLERANCE, False), count)),
                checksum(top_by_bar(scaled, WINDOW, LEFT, RIGHT)),
                checksum(newest_by_bar(swing_lines(scaled, LEFT, RIGHT, LOOKBACK), count))]

    expected = []
    for tag, operator, number in SCALES:
        scaled = [h / number if operator == '/' else h * number for h in highs]
        with comparing_exactly():
            exact = sums(scaled)
        expected.append((tag, operator, number, scaled, sums(scaled), exact))

    text = with_source(SCRIPT.read_text(encoding='utf-8'))
    text += """
// ===== third check: not part of the published script. Above, the three rule functions read the series `src` that
// each call passes to them (the script passes `high`) and nothing else is changed. Below, the lines drawn with
// the inputs of this run are read back, and the functions are run on the highs multiplied by small factors, where
// the comparison tolerance of the language decides. =====
sumOf(int total, int aOffset, int bOffset) =>
    int a = na(aOffset) ? -1 : bar_index - aOffset
    int b = na(bOffset) ? -1 : bar_index - bOffset
    (total * 31 + (a + 2) * 1009 + (b + 2)) %% 1000003

var int cs3Chain = 0
var int cs3Top = 0
var int cs3Swing = 0
var int cs3Drawn = 0
var int lines3 = na
var int marks3 = na
var int first3X1 = na
var int first3X2 = na
var float first3Y1 = na
var float first3Y2 = na
var int last3X1 = na
var int last3X2 = na
var float last3Y1 = na
var float last3Y2 = na
// Updated up to the last bar that had closed in the local files, so that the values do not depend on the day of the run.
if bar_index <= %d
    cs3Chain := sumOf(cs3Chain, chainA, chainB)
    cs3Top := sumOf(cs3Top, topA, topB)
    cs3Swing := sumOf(cs3Swing, swingA, swingB)
    int got3A = na(aIndex) ? -1 : aIndex
    int got3B = na(bIndex) ? -1 : bIndex
    cs3Drawn := (cs3Drawn * 31 + (got3A + 2) * 1009 + (got3B + 2)) %% 1000003
    lines3 := trendLines.size()
    marks3 := label.all.size()
    if trendLines.size() > 0
        line first3 = trendLines.first()
        line last3 = trendLines.last()
        first3X1 := first3.get_x1()
        first3X2 := first3.get_x2()
        first3Y1 := first3.get_y1()
        first3Y2 := first3.get_y2()
        last3X1 := last3.get_x1()
        last3X2 := last3.get_x2()
        last3Y1 := last3.get_y1()
        last3Y2 := last3.get_y2()
plot(bar_index, "chk3_barIndex")
plot(cs3Chain, "chk3_csChain")
plot(cs3Top, "chk3_csTop")
plot(cs3Swing, "chk3_csSwing")
plot(cs3Drawn, "chk3_csDrawn")
plot(lines3, "chk3_lineCount")
plot(marks3, "chk3_markCount")
plot(first3X1, "chk3_firstX1")
plot(first3X2, "chk3_firstX2")
plot(first3Y1, "chk3_firstY1")
plot(first3Y2, "chk3_firstY2")
plot(last3X1, "chk3_lastX1")
plot(last3X2, "chk3_lastX2")
plot(last3Y1, "chk3_lastY1")
plot(last3Y2, "chk3_lastY2")
""" % (count - 1)                                                   # the last bar that had closed in the files
    for tag, operator, number, _, _, _ in expected:
        text += """
float %(t)s = high %(o)s %(n)r
[%(t)sCA, %(t)sCB] = chainLine(%(t)s, %(cl)d, %(cr)d, %(tol)s, true, true)
[%(t)sFA, %(t)sFB] = chainLine(%(t)s, %(cl)d, %(cr)d, %(tol)s, false, true)
[%(t)sTA, %(t)sTB] = topLine(%(t)s, %(w)d, %(l)d, %(r)d, true)
[%(t)sSA, %(t)sSB] = swingLine(%(t)s, %(l)d, %(r)d, %(lb)d, true)
var int %(t)sChain = 0
var int %(t)sFirst = 0
var int %(t)sTop = 0
var int %(t)sSwing = 0
if bar_index <= %(last)d
    %(t)sChain := sumOf(%(t)sChain, %(t)sCA, %(t)sCB)
    %(t)sFirst := sumOf(%(t)sFirst, %(t)sFA, %(t)sFB)
    %(t)sTop := sumOf(%(t)sTop, %(t)sTA, %(t)sTB)
    %(t)sSwing := sumOf(%(t)sSwing, %(t)sSA, %(t)sSB)
plot(%(t)sChain, "chk3_%(t)s_chain")
plot(%(t)sFirst, "chk3_%(t)s_first")
plot(%(t)sTop, "chk3_%(t)s_top")
plot(%(t)sSwing, "chk3_%(t)s_swing")
""" % dict(t=tag, o=operator, n=number, cl=CHAIN_LEFT, cr=CHAIN_RIGHT, tol=TOLERANCE, w=WINDOW, l=LEFT, r=RIGHT, lb=LOOKBACK, last=count - 1)
    Path(out).write_text(text, encoding='utf-8')

    kept = lines[-SCALED_KEPT:]
    print('wrote %s: run it on %s %s with five inputs changed and compare the chk3_* plots of the last bar' % (out, symbol, timeframe))
    print('    inputs: "두 점을 고르는 규칙" "스윙 고점 접선", "스윙 고점: 왼쪽 봉 수" %d, "스윙 고점: 오른쪽 봉 수" %d, "스윙 고점 접선: 첫째 점 탐색 구간 (봉)" %d,'
          % (SCALED_SWING, SCALED_SWING, SCALED_LOOKBACK))
    print('            "남겨 둘 선의 최대 개수" %d' % SCALED_KEPT)
    print('    chk3_csChain %d, chk3_csTop %d, chk3_csSwing %d, chk3_csDrawn %d, on bar %d and on every bar after it'
          % (main['Chain'], main['Top'], main['Swing'], main['Swing'], count - 1))
    print('    chk3_lineCount %d, chk3_markCount 0 (the rule draws %d lines with these inputs)' % (len(kept), len(lines)))
    for which, (a, b, _), note in (('first', kept[0], 'the oldest line that is kept'), ('last', kept[-1], 'the newest line')):
        print('    chk3_%sX1 %d, chk3_%sX2 %d, chk3_%sY1 %s, chk3_%sY2 %s (%s -> %s, %s)'
              % (which, a, which, b, which, highs[a], which, highs[b], name(bars.t[a]), name(bars.t[b]), note))
    print('    the rules on the highs multiplied or divided by a number (the lowest and the highest high in brackets):')
    different = 0
    for tag, operator, number, scaled, tolerant, exact in expected:
        different += sum(x != y for x, y in zip(tolerant, exact))
        marks = ['' if x == y else ' *' for x, y in zip(tolerant, exact)]
        print('      high %s %r (%.3g to %.3g): chk3_%s_chain %d%s, chk3_%s_first %d%s, chk3_%s_top %d%s, chk3_%s_swing %d%s'
              % ((operator, number, min(scaled), max(scaled)) + tuple(x for row in zip((tag,) * 4, tolerant, marks) for x in row)))
    print('    * %d of these %d values would be different if the operators compared the values as they are' % (different, 4 * len(expected)))


def with_row_log(text):
    """A copy of the script whose dotRow() also writes down the points it hands to polyline.new(), because a polyline
    cannot be read back. The two arrays follow `dotRows`: an entry leaves them when its row is deleted."""
    def swap(old, new):
        nonlocal text
        assert text.count(old) == 1, 'the script has changed: %r is there %d times' % (old, text.count(old))
        text = text.replace(old, new)
    swap('//Drawing\n', """// ===== added by verify.py: the points of each row in `dotRows` (how many, and the sum of their bars and prices) =====
var array<int>   lkCounts = array.new<int>()
var array<float> lkSums   = array.new<float>()

//Drawing
""")
    swap('    points.size() < 2 ? na : polyline.new(', """    float lkTotal = 0.0
    for point in points
        lkTotal += point.index + point.price
    lkCounts.push(points.size())
    lkSums.push(lkTotal)
    points.size() < 2 ? na : polyline.new(""")
    swap('            polyline.delete(dotRows.pop())\n', """            polyline.delete(dotRows.pop())
            lkCounts.pop()
            lkSums.pop()
""")
    swap('        polyline.delete(dotRows.shift())\n', """        polyline.delete(dotRows.shift())
        if showSegmentInput
            lkCounts.shift()
            lkSums.shift()
""")
    return text


def harness_look(data, out, chart):
    """Writes the script followed by a check of what it draws, for five runs of the same file: with the default inputs;
    with LOOK_KEPT lines kept, the dots over LOOK_DOT_BARS bars, the newest line extended and the markers on; with
    LOOK_HALF lines kept and only the vertical lines, or only the segments; and with the "tangents to swing highs" rule,
    which has as many rows of dots on the chart as TradingView allows. Lines are read back, objects are counted on the
    chart, and for the dots the section reports the points that the script handed to polyline.new()."""
    symbol, timeframe = chart
    bars = data.bars(symbol, timeframe)
    highs = bars.h[:bars.closed]
    lines = chain_lines(highs, CHAIN_LEFT, CHAIN_RIGHT, TOLERANCE, EVERY_LINK)
    if not lines:
        raise SystemExit('the default rule draws no line on %s %s: choose another chart' % (symbol, timeframe))
    last = bars.closed - 1                                          # the last bar that had closed in the files

    text = with_row_log(SCRIPT.read_text(encoding='utf-8'))
    text += """
// ===== check of the drawings: not part of the published script. The values stand still after the last bar that
// had closed in the local files, so that they do not depend on the day of the run. =====
var int lkDrawn = 0                    // lines drawn so far
var int lkPairs = 0                    // of these, lines whose two vertical lines go from the two highs through the lows
var int lkOldA = na
var int lkOldB = na
var int lkLines = 0                    // objects on the chart: segments and vertical lines, rows of dots, markers
var int lkRows = 0
var int lkMarks = 0
var int lkSum = 0                      // the points of all the segments on the chart as one number, oldest line first
var int lkDots = 0                     // points in all the rows of dots on the chart
var int lkDotSum = 0                   // how many points each row has, as one number, oldest row first
var float lkDotTotal = 0.0             // sum of the bars and prices of all these points
if bar_index <= %d
    if not na(aIndex) and (na(lkOldA) or lkOldA != aIndex or lkOldB != bIndex)
        lkDrawn += 1
        if showPillarsInput
            line p = pillars.get(pillars.size() - 2)
            line q = pillars.last()
            float pLow = low[bar_index - aIndex]
            float qLow = low[bar_index - bIndex]
            bool pGood = p.get_x1() == aIndex and p.get_x2() == aIndex and p.get_y1() == aHigh and p.get_y2() == (pLow < aHigh ? pLow : aHigh * 0.999)
            bool qGood = q.get_x1() == bIndex and q.get_x2() == bIndex and q.get_y1() == bHigh and q.get_y2() == (qLow < bHigh ? qLow : bHigh * 0.999)
            lkPairs += pGood and qGood ? 1 : 0
    lkOldA := aIndex
    lkOldB := bIndex
if bar_index == %d
    lkLines := line.all.size()
    lkRows := polyline.all.size()
    lkMarks := label.all.size()
    if showSegmentInput
        for one in trendLines
            lkSum := (lkSum * 31 + (one.get_x1() + 2) * 1009 + (one.get_x2() + 2)) %% 1000003
    for count in lkCounts
        lkDots += count
        lkDotSum := (lkDotSum * 31 + count) %% 1000003
    if lkSums.size() > 0
        lkDotTotal := lkSums.sum()
plot(bar_index, "look_barIndex")
plot(lkDrawn, "look_drawn")
plot(lkPairs, "look_pairs")
plot(lkLines, "look_lines")
plot(lkRows, "look_rows")
plot(lkMarks, "look_marks")
plot(lkSum, "look_sum")
plot(lkDots, "look_dots")
plot(lkDotSum, "look_dotSum")
plot(lkDotTotal, "look_dotTotal")
""" % (last, last)
    Path(out).write_text(text, encoding='utf-8')

    print('wrote %s: run it on %s %s and compare the look_* plots of the last bar (they stand still from bar %d on)' % (out, symbol, timeframe, last))
    newest = '"오른쪽으로 연장할 선" "가장 최근 선만"'
    tangents = swing_lines(highs, LEFT, RIGHT, LOOKBACK)
    runs = (('the default inputs', lines, MAX_LINES, DOT_BARS, True, True, False),
            ('"남겨 둘 선의 최대 개수" %d, "연장점을 그릴 봉 수" %d, %s, "두 점에 표식 표시" on' % (LOOK_KEPT, LOOK_DOT_BARS, newest),
             lines, LOOK_KEPT, LOOK_DOT_BARS, True, True, True),
            ('"남겨 둘 선의 최대 개수" %d, "선분과 연장점 표시" off, %s' % (LOOK_HALF, newest), lines, LOOK_HALF, 0, True, False, False),
            ('"남겨 둘 선의 최대 개수" %d, "기둥 한 쌍 표시" off, "연장점을 그릴 봉 수" 0, %s' % (LOOK_HALF, newest), lines, LOOK_HALF, 0, False, True, False),
            ('"두 점을 고르는 규칙" "스윙 고점 접선"', tangents, MAX_LINES, DOT_BARS, True, True, False))
    for title, drawn, kept, dot_bars, pillars, segments, marks in runs:
        shown = drawn[-kept:]
        rows = dot_rows(highs, drawn, kept, dot_bars) if segments else []
        counts = 0
        for row in rows:
            counts = (counts * 31 + len(row)) % 1000003
        full = sum(len(row) == dot_bars + 1 for row in rows if row)
        print('    run with %s:' % title)
        print('      look_drawn %d, look_pairs %d, look_lines %d, look_rows %d, look_marks %d, look_sum %d'
              % (len(drawn), len(drawn) if pillars else 0, len(shown) * (2 * pillars + segments), sum(bool(row) for row in rows),
                 2 * len(shown) if marks else 0, checksum((a, b) for a, b, _ in shown) if segments else 0))
        print('      look_dots %d, look_dotSum %d, look_dotTotal %.6f%s'
              % (sum(map(len, rows)), counts, sum(x + y for row in rows for x, y in row),
                 ' (%d rows of full length, %d shorter ones)' % (full, len(rows) - full) if any(rows) else ''))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('bars', nargs='+', help='JSON files with daily bars')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--scan', action='store_true', help='settings that keep the references')
    mode.add_argument('--lines', nargs=2, metavar=('SYMBOL', 'TIMEFRAME'), help='every line of the "consecutive swing highs" rule on one chart')
    mode.add_argument('--harness', metavar='OUT.pine', help='write the script with checks for TradingView')
    mode.add_argument('--harness-inputs', metavar='OUT.pine', help='write the script with checks for a run with twelve inputs changed, and probes of the language')
    mode.add_argument('--harness-scaled', metavar='OUT.pine', help='write a copy of the script with checks of the rules on prices scaled down, for a run with five inputs changed')
    mode.add_argument('--harness-look', metavar='OUT.pine', help='write the script with checks of what it draws, for five runs')
    parser.add_argument('--chart', default='BINANCE:SOLUSDT', help='daily chart for the bar-by-bar check of the harness files; '
                        'the expected values hold only if the run calculates the chart from the first bar of the files (the run tool reports a limit of '
                        '5000 bars, but on 2026-12-29 it calculated all the 6205 daily bars of CRYPTO:BTCUSD), and --harness-inputs takes a '
                        'daily bar to close 24 hours after it opens')
    parser.add_argument('--only', nargs=2, type=int, metavar=('FIRST', 'LAST'), help='for --harness: request only these references (numbered from 0)')
    parser.add_argument('--tolerance', type=float, default=TOLERANCE, help='percent, for the table, --scan and --lines (default %(default)s)')
    parser.add_argument('--first-only', action='store_true', help='for the table, --scan and --lines: only the first line down from each new high, not the lines that follow from the second point of a line')
    args = parser.parse_args()
    if args.only and (not args.harness or not 0 <= args.only[0] <= args.only[1] < len(REFERENCES)):
        parser.error('--only FIRST LAST needs --harness and 0 <= FIRST <= LAST <= %d' % (len(REFERENCES) - 1))
    bar_data = Data(args.bars)
    every_link = EVERY_LINK and not args.first_only
    if args.scan:
        scan(bar_data, args.tolerance, every_link)
    elif args.lines:
        listing(bar_data, args.lines[0], args.lines[1], args.tolerance, every_link)
    elif args.harness:
        harness(bar_data, args.harness, (args.chart, '1D'), args.only)
    elif args.harness_inputs:
        harness_inputs(bar_data, args.harness_inputs, (args.chart, '1D'))
    elif args.harness_scaled:
        harness_scaled(bar_data, args.harness_scaled, (args.chart, '1D'))
    elif args.harness_look:
        harness_look(bar_data, args.harness_look, (args.chart, '1D'))
    else:
        report(bar_data, args.tolerance, every_link)
