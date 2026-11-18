"""Repair text where non-ASCII letters were replaced by U+FFFD ('�').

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
    summary = (f'Repaired {len(changes)} words with lost characters (�): '
               f'{by_method["dictionary"]} from dictionary, {by_method["guess"]} guessed.')
    leftover = fixed_text.count(REPLACEMENT)
    if leftover:
        summary += f' {leftover} � characters left (not inside a word).'
    return summary


def main():
    parser = argparse.ArgumentParser(description='Reconstruct letters lost as U+FFFD (�) in a text/CSV file')
    parser.add_argument('input_file')
    args = parser.parse_args()

    with open(args.input_file, encoding='utf-8', newline='') as f:
        text = f.read()

    if REPLACEMENT not in text:
        print('No replacement characters (�) found - nothing to fix.')
        return

    fixed_text, changes = repair_text(text)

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
