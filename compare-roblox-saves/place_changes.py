"""Compare the scripts in two Roblox XML saves, locally. Python 3.10+, no dependencies."""
import argparse
from collections import defaultdict
from dataclasses import dataclass
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
from xml.parsers import expat

TYPES = {'LocalScript', 'Script', 'ModuleScript'}
FORMATS = {'.rbxlx', '.rbxmx'}
MB = 1024 ** 2
MAX_BYTES = 32 * MB
MAX_ENTRIES = 4096
MAX_SCRIPTS = 5000
DIFF_BUDGET = 4_000_000
MAX_RANGES = 4096
BINARY = {'.rbxl', '.rbxm'}


class SaveError(ValueError):
    """A fixed message that can be shown without disclosing file content."""


def require(condition, message):
    if not condition:
        raise SaveError(message)


def inspect(path):
    info = path.lstat()
    require(not stat.S_ISLNK(info.st_mode) and
            not getattr(info, 'st_file_attributes', 0) & (1024 | 4096 | 0x40000 | 0x400000),
            'Links, junctions and offline placeholders are unsupported.')
    return info


def local(path):
    require(not str(path).replace('\\', '/').startswith('//') and '..' not in path.parts
            and (not path.anchor or path.is_absolute()), 'Use a direct local path.')
    path = path.absolute()
    require(not path.as_posix().startswith('//'), 'Use a direct local path.')
    for part in path.parts[1:]:
        require(':' not in part and (os.name != 'nt' or
                (not Path(part).is_reserved() and part == part.rstrip(' .'))), 'Unsupported path.')
    for parent in reversed(path.parents):
        inspect(parent)
    return path


def checked(path):
    require(path.suffix.lower() in FORMATS, 'Use Roblox XML (.rbxlx or .rbxmx). Binary saves are unsupported.')
    info = inspect(local(path))
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, 'Use an ordinary local file without hard links.')
    require(0 < info.st_size <= MAX_BYTES, 'XML must be nonempty and at most 32 MiB.')
    return info


def stamp(info):
    # Windows can report different creation/change times via lstat and fstat.
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def pair(files):
    require(len(files) <= 2, 'Specify a folder or two filenames in the current folder.')
    if len(files) == 2:
        require(all(p.parent == Path('.') or p.parent == Path.cwd() for p in files),
                'Both files must be directly in the current folder.')
        a, b = map(checked, files)
        require(not os.path.samestat(a, b), 'Both paths refer to the same save.')
        return files
    folder = local(files[0] if files else Path.cwd())
    require(stat.S_ISDIR(inspect(folder).st_mode), 'Expected a folder or two filenames.')
    candidates = []
    with os.scandir(folder) as entries:
        for n, entry in enumerate(entries, 1):
            require(n <= MAX_ENTRIES, 'Too many directory entries. Specify two filenames.')
            path = Path(entry.path)
            require(path.suffix.lower() not in BINARY, 'Binary save present. Specify two XML filenames.')
            if path.suffix.lower() in FORMATS:
                candidates.append((checked(path), path))
                require(len(candidates) <= 2, 'More than two XML saves. Specify two filenames.')
    require(len(candidates) == 2, 'Expected exactly two XML saves in this folder. No subfolders searched.')
    require(not os.path.samestat(candidates[0][0], candidates[1][0]), 'Both paths refer to the same save.')
    return [p for info, p in sorted(candidates, key=lambda item: (item[0].st_mtime_ns, item[1].name))]


def segment(s):
    # Studio can contain both a child named "X/Y" and two nested objects X and Y.
    return s.replace('%', '%25').replace('/', '%2F') or '%empty'


@dataclass
class Script:
    source: str
    settings: dict
    xml_line: int

    def identity(self):
        return tuple(self.settings.items()), hashlib.sha256(self.source.encode()).digest()


def read_place(path):
    before = checked(path)
    parser = expat.ParserCreate('UTF-8')
    parser.buffer_text = True
    stack, ancestry, entries, capture = [], [], [], []
    count = stored = 0

    def reject(*_):
        raise SaveError('Unsupported XML document type or entity.')

    def start(tag, attrs):
        nonlocal count
        count += 1
        require(count <= 300000 and len(attrs) <= 64, 'Too many XML elements or attributes.')
        if not stack:
            require(tag == 'roblox' and attrs.get('version') == '4', 'Expected Roblox XML version 4.')
        elif tag == 'roblox':
            reject()
        elif stack == ['roblox']:
            require(tag in ('Item', 'External', 'Meta', 'SharedStrings', 'CustomProperties'),
                    'Unrecognized top-level Roblox XML element.')
        elif tag == 'Properties':
            require(stack[-1] == 'Item' and not ancestry[-1].get('properties'), 'Invalid Properties block.')
            ancestry[-1]['properties'] = True
        require(len(stack) < 128 and not capture, 'Nested or excessively deep XML field.')
        if tag == 'Item':
            require(stack and stack[-1] in ('roblox', 'Item'), 'Invalid object tree.')
            kind = attrs.get('class')
            require(kind and len(kind) < 256, 'Invalid object class.')
            ancestry.append({'class': kind, 'line': parser.CurrentLineNumber})
        elif ancestry and stack[-2:] == ['Item', 'Properties']:
            key = attrs.get('name')
            if key == 'Name' or (ancestry[-1]['class'] in TYPES and key in ('Source', 'RunContext', 'Disabled', 'Enabled')):
                require(key not in ancestry[-1], 'Duplicate script property.')
                valid = {'Name': ('string',), 'Source': ('ProtectedString', 'string'),
                         'Enabled': ('bool',), 'Disabled': ('bool',), 'RunContext': ('token',)}
                require(tag in valid[key], 'Unsupported script property encoding.')
                capture.extend([key, [], 0])
        stack.append(tag)

    def data(chunk):
        nonlocal stored
        if stack == ['roblox']:
            require(not chunk.strip(), 'Unexpected text in Roblox XML.')
        if capture:
            size = len(chunk.encode('utf-8'))
            stored += size
            capture[2] += size
            require(stored <= 8 * MB, 'More than 8 MiB of script, name or setting text.')
            require(capture[2] <= (2 * MB if capture[0] == 'Source' else 1024), 'Oversized script or property.')
            capture[1].append(chunk)

    def end(tag):
        if capture:
            key, chunks, _ = capture
            value = ''.join(chunks)
            ancestry[-1][key] = value
            capture.clear()
        if tag == 'Item':
            if ancestry[-1]['class'] in TYPES:
                require(len(entries) < MAX_SCRIPTS, 'Too many scripts.')
                # Delay naming until parent properties have also been parsed.
                entries.append(tuple(ancestry))
            ancestry.pop()
        stack.pop()

    def declaration(version, encoding, standalone):
        require(not encoding or encoding.lower() in ('utf-8', 'utf8'), 'Expected UTF-8 XML.')

    parser.XmlDeclHandler = declaration
    parser.StartDoctypeDeclHandler = parser.EntityDeclHandler = parser.ExternalEntityRefHandler = reject
    parser.StartElementHandler, parser.CharacterDataHandler, parser.EndElementHandler = start, data, end
    # Do not follow a replacement leaf link where the host supports O_NOFOLLOW.
    flags = (os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0)
             | getattr(os, 'O_NONBLOCK', 0))
    with os.fdopen(os.open(path, flags), 'rb') as f:
        info = os.fstat(f.fileno())
        require(stat.S_ISREG(info.st_mode) and stamp(before) == stamp(info) and info.st_nlink == 1,
                'File changed while opening.')
        left = info.st_size
        while left:
            chunk = f.read(min(left, 256 * 1024))
            require(chunk, 'Save changed while reading.')
            require(b'\0' not in chunk, 'Binary or non-UTF-8 input. Use Roblox XML.')
            parser.Parse(chunk, False)
            left -= len(chunk)
            require(info.st_size - left - parser.CurrentByteIndex <= MB, 'Oversized XML token.')
        parser.Parse(b'', True)
    require(stamp(before) == stamp(checked(path)), 'Save changed while reading.')
    found = defaultdict(list)
    total_paths = 0
    for parents in entries:
        obj = parents[-1]
        key = '/'.join(segment(x.get('Name', x['class'])) for x in parents)
        total_paths += len(key.encode('utf-8'))
        require(total_paths <= MB, 'Too much path text.')
        require('Source' in obj, 'A script has no readable Source. Cannot compare these saves reliably.')
        settings = {'class': obj['class']}
        if obj['class'] != 'ModuleScript':
            enabled = obj.get('Enabled', 'true').strip().lower()
            disabled = obj.get('Disabled', 'false').strip().lower()
            require({enabled, disabled} <= {'true', 'false'}, 'Invalid script switch.')
            require('Enabled' not in obj or 'Disabled' not in obj or enabled != disabled, 'Inconsistent script switch.')
            context = obj.get('RunContext', '0').strip()
            require(re.fullmatch(r'[0-9]{1,5}', context), 'Invalid RunContext.')
            settings.update(enabled=(enabled=='true' and disabled!='true'), runContext=str(int(context)))
        found[key].append(Script(obj['Source'], settings, obj['line']))
    return found


def spans(a, b, budget):
    # Report positions only. Never copy game code into the agent's context.
    rows, cols = a.count('\n') + 1, b.count('\n') + 1
    cost = rows * cols
    if cost > budget[0] or max(rows, cols) > 10000 or not budget[1]:
        return None
    budget[0] -= cost

    def lines(text):
        # XML normalizes CRLF. Preserve final newlines and count only LF as a line break.
        parts = text.split('\n')
        return [part + '\n' for part in parts[:-1]] + ([parts[-1]] if parts[-1] else [])

    old, new = lines(a), lines(b)

    def interval(i, j):
        return [i + 1, j] if i < j else None

    result = [{'left': interval(i, j), 'right': interval(u, v)}
              for cmd, i, j, u, v in difflib.SequenceMatcher(None, old, new).get_opcodes()
              if cmd != 'equal']
    if len(result) > budget[1]:
        return None
    budget[1] -= len(result)
    return result


def compare(paths):
    before = [checked(p) for p in paths]
    require(len(before) == 2 and not os.path.samestat(*before), 'Expected two distinct saves.')
    left, right = map(read_place, paths)
    require(list(map(stamp, before)) == [stamp(checked(p)) for p in paths], 'Save changed during comparison.')
    budget = [DIFF_BUDGET, MAX_RANGES]
    edits = []
    for name in sorted(left.keys() | right.keys()):
        a, b = left.get(name, []), right.get(name, [])
        if sorted(s.identity() for s in a) == sorted(s.identity() for s in b):
            continue
        entry = {'path': name, 'left_xml': [s.xml_line for s in a], 'right_xml': [s.xml_line for s in b]}
        if len(a) > 1 or len(b) > 1:
            entry['change'] = 'duplicate path, group changed'
        elif not a or not b:
            entry['change'] = 'added' if b else 'removed'
            entry['settings'] = (b or a)[0].settings
        else:
            s, t = a[0], b[0]
            changes = []
            if s.source != t.source:
                changes.append('source')
                entry['ranges'] = spans(s.source, t.source, budget)
            if s.settings != t.settings:
                changes.append('settings')
                entry['settings'] = {'left': s.settings, 'right': t.settings}
            entry['change'] = ' + '.join(changes)
        edits.append(entry)
    return {
        'files': [p.name for p in paths],
        'script_counts': [sum(map(len, m.values())) for m in (left, right)],
        'changes': edits,
        'scope': 'Script sources, paths, classes, enabled state and RunContext only. '
                 'No map, UI property or gameplay comparison.',
    }


def brief(report):
    def label(value):
        return json.dumps(value, ensure_ascii=True)

    def lines(pair):
        if not pair:
            return '-'
        return str(pair[0]) if pair[0] == pair[1] else f'{pair[0]}-{pair[1]}'

    left, right = report['script_counts']
    print('Left', label(report['files'][0]), '-> Right', label(report['files'][1]))
    if 'order' in report:
        print(report['order'])
    count = len(report['changes'])
    print(f"Changed paths {count} | Scripts {left} -> {right}")
    for row in report['changes']:
        print(label(row['path']), row['change'])
        if 'settings' in row:
            print('   Settings', label(row['settings']))
        if 'ranges' in row:
            changes = row['ranges']
            summary = 'omitted for large diff' if changes is None else ', '.join(
                lines(c['left']) + ' -> ' + lines(c['right']) for c in changes)
            print('   Script lines', summary)
        print('   XML items', row['left_xml'], '->', row['right_xml'])
    print(report['scope'])


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, 'Invalid arguments. Use --help for local comparison options.\n')


if __name__ == '__main__':
    ap = Parser(description=__doc__, allow_abbrev=False)
    ap.add_argument('files', nargs='*', type=Path,
                    help='Two filenames here in left-to-right order, or one folder containing two saves.')
    ap.add_argument('--json', action='store_true', help='Print the report as JSON.')
    args = ap.parse_args()
    try:
        result = compare(pair(args.files))
        result['order'] = ('Explicit order, left to right.' if len(args.files) == 2 else
                           'Ordered by modification time, then filename. Check the order before inferring history.')
        if args.json:
            print(json.dumps(result, ensure_ascii=True))
        else:
            brief(result)
    except (ValueError, expat.ExpatError, OSError, LookupError) as e:
        message = str(e) if isinstance(e, SaveError) else 'Cannot read this local Roblox XML file.'
        ap.exit(2, message + '\n')
