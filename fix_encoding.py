"""Repair Polish letters damaged by a wrong encoding upstream.

Two kinds of damage are handled:

Mojibake (letters garbled, bytes intact): the export was Windows-1250, was
read as Windows-1252/Latin-1 and saved as UTF-8, so "ŁÓDŹ" became
"£ÓD\x8f" and "Gdańsk" became "Gdañsk". Where two damaged bytes happened
to form valid UTF-8 they show up as one odd character ("KÓŁKO" -> "KӣKO").
Files opened and re-saved on a Mac (e.g. in Excel) can carry a second layer:
the UTF-8 bytes read as Mac Roman ("Łódź" -> "≈Å√≥d≈∫", "£" -> "¬£"). That
layer is undone first, then the Windows-1250 one if present. Every byte survived, so fix_mojibake() decodes it back exactly.

Lost letters (U+FFFD, '�'): the original byte is gone and has to be
reconstructed, see below.

When an export is decoded with the wrong encoding upstream (typically
Windows-1250 read as UTF-8), each Polish letter becomes '�' and the original
byte is lost. It can't be decoded back, but it can be reconstructed:

1. Dictionary: the same word usually appears correctly spelled elsewhere in
   the file ("Ma�gorzata" -> "Małgorzata"). Use the most frequent match.
2. Character model: otherwise pick the letter that best fits its neighbours,
   based on character trigrams from the intact text in the same file.

Writes <name>_fixed<ext> and <name>_fixed_changes.csv (every replacement,
with the method used) so guesses can be reviewed before import.
"""
import argparse
import csv
import math
import os
import re
import sys
from collections import Counter, defaultdict

REPLACEMENT = '�'
CANDIDATES = 'ąćęłńóśźżüöäé'
WORD_RE = re.compile(r'[\w�]*�[\w�]*')
CLEAN_WORD_RE = re.compile(r'\w+')

# Correct Polish letters other than ó/Ó (which is the same byte in both code
# pages). A token containing one of them is already decoded properly.
POLISH_LETTERS = set('ąćęłńśźżĄĆĘŁŃŚŹŻ')
# Runs of text between whitespace and CSV punctuation; decoded independently,
# so correctly encoded values (e.g. the header) next to damaged ones are kept.
TOKEN_RE = re.compile(r'[^\s,;|"\ufeff]+')
# Garbled forms of Polish letters that don't occur in normal text in other
# languages (unlike Ñ, ê, æ, which Spanish, French or Danish names use).
# The file must contain at least one before anything is decoded.
STRONG_MARKERS = set('£³¹¥¿¯ŒœŸ\x8f\x9f\x8c\x9c')

# A dictionary match must be this many times more frequent than the runner-up
# to be accepted; otherwise fall back to the character model.
DOMINANCE = 3


def build_vocab(text):
    vocab = Counter()
    for word in CLEAN_WORD_RE.findall(text):
        if REPLACEMENT not in word:
            vocab[word.lower()] += 1
    by_length = defaultdict(list)
    for word in vocab:
        if any(c in CANDIDATES for c in word):
            by_length[len(word)].append(word)
    return vocab, by_length


def build_trigrams(text):
    trigrams = Counter()
    for word in CLEAN_WORD_RE.findall(text.lower()):
        if REPLACEMENT in word:
            continue
        padded = f'  {word}  '
        for i in range(len(padded) - 2):
            trigrams[padded[i:i + 3]] += 1
    return trigrams


def apply_case(damaged, fixed_lower):
    letters = [c for c in damaged if c != REPLACEMENT and c.isalpha()]
    all_upper = len(letters) >= 2 and all(c.isupper() for c in letters)
    # Data is mostly names and places, so a lost first letter is a capital.
    return ''.join(
        orig if orig != REPLACEMENT else (new.upper() if all_upper or i == 0 else new)
        for i, (orig, new) in enumerate(zip(damaged, fixed_lower))
    )


def dictionary_fix(damaged, vocab, by_length):
    pattern = re.compile(''.join(
        f'[{CANDIDATES}]' if c == REPLACEMENT else re.escape(c.lower())
        for c in damaged
    ))
    matches = sorted(
        (w for w in by_length[len(damaged)] if pattern.fullmatch(w)),
        key=lambda w: -vocab[w],
    )
    if not matches:
        return None
    if len(matches) > 1 and vocab[matches[0]] < DOMINANCE * vocab[matches[1]]:
        return None
    return matches[0]


def model_fix(damaged, trigrams):
    chars = list(f'  {damaged.lower()}  ')
    for i, c in enumerate(chars):
        if c != REPLACEMENT:
            continue

        def score(candidate):
            total = 0.0
            for start in (i - 2, i - 1, i):
                gram = ''.join(candidate if j == i else chars[j] for j in range(start, start + 3))
                if REPLACEMENT in gram:
                    continue  # a neighbour is still unknown
                total += math.log(trigrams[gram] + 0.1)
            return total

        chars[i] = max(CANDIDATES, key=score)
    return ''.join(chars[2:-2])


def _original_bytes(ch):
    if ord(ch) < 0x100:
        return bytes([ord(ch)])  # read as Latin-1
    try:
        return ch.encode('cp1252')  # read as Windows-1252 (Œ, œ, Ÿ, ...)
    except UnicodeEncodeError:
        return ch.encode('utf-8')  # two Windows-1250 bytes that formed valid UTF-8


def _demojibake_token(token):
    if token.isascii() or POLISH_LETTERS & set(token):
        return token
    try:
        fixed = b''.join(_original_bytes(c) for c in token).decode('cp1250')
    except UnicodeDecodeError:
        return token
    # Only accept the result if it produced Polish letters, each next to
    # another letter ("£100" is a price, not "Ł100"), and nothing but letters
    # outside ASCII (rules out text that was never Windows-1250).
    if not POLISH_LETTERS & set(fixed):
        return token
    if any(not c.isascii() and not c.isalpha() and c != '\xa0' for c in fixed):
        return token
    for i, c in enumerate(fixed):
        if c in POLISH_LETTERS and not any(
                0 <= j < len(fixed) and fixed[j].isalpha() for j in (i - 1, i + 1)):
            return token
    return fixed


def _undo_mac_roman(token):
    # UTF-8 bytes that were read as Mac Roman. Requiring the bytes to be
    # valid UTF-8 again keeps ordinary text ("Zürich", "≈ 5") unchanged.
    if token.isascii():
        return token
    try:
        return token.encode('mac_roman').decode('utf-8')
    except (UnicodeEncodeError, UnicodeDecodeError):
        return token


def _is_strong(token):
    # Evidence of mojibake: a marker, or a character outside Windows-1252
    # (two Windows-1250 bytes that happened to form valid UTF-8, e.g. 'ӣ').
    return any(c in STRONG_MARKERS or (ord(c) > 0xFF and not _in_cp1252(c)) for c in token)


def _in_cp1252(ch):
    try:
        ch.encode('cp1252')
        return True
    except UnicodeEncodeError:
        return False


def fix_mojibake(text):
    """Undo a Mac Roman misread, then decode Windows-1250 text that was
    misread as Windows-1252/Latin-1.

    Returns (fixed_text, changes) with changes in the write_change_log format;
    the method says which layers were undone. The Windows-1250 step only runs
    if the file has an unambiguous garbled marker.
    """
    tokens = []  # (line_num, original, after Mac Roman step, after cp1250 step)
    for line_num, line in enumerate(text.split('\n'), start=1):
        for match in TOKEN_RE.finditer(line):
            token = match.group(0)
            mac = _undo_mac_roman(token)
            tokens.append((line_num, token, mac, _demojibake_token(mac)))
    use_cp1250 = any(_is_strong(mac) for _, _, mac, cp in tokens if cp != mac)

    fixes = {}
    changes = []
    for line_num, token, mac, cp in tokens:
        fixed = cp if use_cp1250 else mac
        if fixed == token:
            continue
        method = '+'.join(name for name, applied in
                          (('macroman', mac != token), ('cp1250', fixed != mac)) if applied)
        changes.append((line_num, token, fixed, method))
        fixes[token] = fixed
    if not fixes:
        return text, []
    fixed_text = '\n'.join(TOKEN_RE.sub(lambda m: fixes.get(m.group(0), m.group(0)), line)
                            for line in text.split('\n'))
    return fixed_text, changes


def repair_text(text):
    vocab, by_length = build_vocab(text)
    trigrams = build_trigrams(text)
    cache = {}

    def fix(damaged):
        if damaged not in cache:
            fixed = dictionary_fix(damaged, vocab, by_length)
            method = 'dictionary'
            if fixed is None:
                fixed = model_fix(damaged, trigrams)
                method = 'guess'
            cache[damaged] = (apply_case(damaged, fixed), method)
        return cache[damaged]

    changes = []
    fixed_lines = []
    for line_num, line in enumerate(text.split('\n'), start=1):
        def replace(match):
            fixed, method = fix(match.group(0))
            changes.append((line_num, match.group(0), fixed, method))
            return fixed
        fixed_lines.append(WORD_RE.sub(replace, line))
    return '\n'.join(fixed_lines), changes


def write_change_log(changes, log_path):
    with open(log_path, 'w', encoding='utf-8', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['line', 'original', 'fixed', 'method'])
        writer.writerows(changes)


def summarize(changes, fixed_text):
    by_method = Counter(method for *_, method in changes)
    parts = []
    garbled = sum(n for method, n in by_method.items() if method not in ('dictionary', 'guess'))
    if garbled:
        parts.append(f'Decoded {garbled} garbled words '
                     '(e.g. £ódŸ or ≈Å√≥d≈∫ -> Łódź).')
    if by_method['dictionary'] or by_method['guess'] or REPLACEMENT in fixed_text:
        parts.append(_summarize_lost(by_method, fixed_text))
    return ' '.join(parts)


def _summarize_lost(by_method, fixed_text):
    summary = (f'Repaired {by_method["dictionary"] + by_method["guess"]} words with lost characters (�): '
               f'{by_method["dictionary"]} from dictionary, {by_method["guess"]} guessed.')
    leftover = fixed_text.count(REPLACEMENT)
    if leftover:
        summary += f' {leftover} � characters left (not inside a word).'
    return summary


def repair_all(text):
    """Apply every repair. Returns (fixed_text, changes)."""
    text, changes = fix_mojibake(text)
    if REPLACEMENT in text:
        text, lost = repair_text(text)
        changes += lost
    return text, changes


def main():
    parser = argparse.ArgumentParser(description='Repair Polish letters garbled or lost (�) in a text/CSV file')
    parser.add_argument('input_file')
    args = parser.parse_args()

    with open(args.input_file, encoding='utf-8', newline='') as f:
        text = f.read()

    fixed_text, changes = repair_all(text)
    if not changes:
        print('No garbled or lost characters found - nothing to fix.')
        return

    base, ext = os.path.splitext(args.input_file)
    output_path = f'{base}_fixed{ext}'
    log_path = f'{base}_fixed_changes.csv'
    with open(output_path, 'w', encoding='utf-8', newline='') as f:
        f.write(fixed_text)
    write_change_log(changes, log_path)

    print(summarize(changes, fixed_text))
    print(f'Fixed file: {output_path}')
    print(f'Change log: {log_path}')


if __name__ == '__main__':
    sys.exit(main())
