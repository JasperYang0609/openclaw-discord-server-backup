#!/usr/bin/env python3
"""Project dated backup reports from V3 Raw into summary Markdown, never vice versa."""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import tempfile
from collections import defaultdict
from datetime import date
from pathlib import Path

UNKNOWN = '未確認'
ID = re.compile(r'[0-9]{15,20}')
HEADER = re.compile(r'^### \d{4}-\d\d-\d\d \d\d:\d\d:\d\d [+-]\d{4} — .*? — id:([0-9]{15,20})$', re.M)
TITLE = re.compile(r'^(?:[【\[]?更正[】\]：: ]*)?(?:Discord\s*)?備份(?:健康|日報|每日健康報告|報告|更正)')
DAY = re.compile(r'(?<!\d)([0-9]{4}[-/][0-9]{1,2}[-/][0-9]{1,2})(?!\d)')
NUMBER = r'(?<![\d,.\-])([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)\s*'
RESULT = r'未完成|未同步|不完整|未成功|尚未通過|未通過|不通過|失敗|異常|錯誤|未確認|尚未驗證|未驗證|需注意|待確認|通過|正常|成功|完整|已同步'
CHECK = r'校驗(?:碼)?|checksum|隔離還原(?:測試)?|還原(?:測試)?|DB\s*開啟|資料庫開啟|列數(?:核對)?|保留政策|retention'
FIELDS = ('總結果', '核心文件', '頻道／討論串', '搜尋索引', '每週完整性驗證', '工作區快照與還原', '排程與告警', '校驗', '隔離還原', '還原測試', 'DB 開啟', '列數核對', '保留政策')
START = '<!-- backup-report:v1 '
END = '<!-- /backup-report:v1 -->'


def result(text):
    matches = re.findall(RESULT, text)
    # Do not let a leading success hide a failed or pending subcheck.
    for value in matches:
        if value not in {'通過', '正常', '成功', '完整', '已同步'}:
            return value
    return matches[0] if matches else UNKNOWN


def count(line, label, unit, correction):
    prefix = label + r'[^，。；、\d\n]{0,36}'
    if correction:
        change = re.search(prefix + NUMBER + unit + r'\s*(?:更正為|應為|改為|→|->)\s*' + NUMBER + unit, line)
        if change:
            return change[2].replace(',', '')
    match = re.search(prefix + NUMBER + unit, line)
    if match:
        return match[1].replace(',', '')
    if re.search(label + r'\s*[:：]?\s*未確認', line):
        return UNKNOWN
    return None


def parse(text):
    # Only a report heading at the start, not an example quoted in conversation.
    if '備份' not in text[:256]:
        return None
    text = re.split(r'(?m)^(?:stderr:|異常說明：|\[附件\]|<!-- discord-component|## |#### )', text)[0]
    text = re.sub(r'(?m)^\[Discord 備份｜每日健康報告\]\s*|^stdout:\s*', '', text.strip())
    lines = [line.strip(' \t#*-`') for line in text.splitlines() if line.strip()]
    if not lines or not TITLE.match(lines[0]):
        return None
    dates = DAY.findall(lines[0])
    if len(dates) != 1:
        return None
    try:
        day = date(*map(int, re.split('[-/]', dates[0]))).isoformat()
    except ValueError:
        return None
    correction = '更正' in lines[0] or any(re.match(r'(?:更正[:：]|(?:搜尋)?索引.*更正為|快照.*更正為)', row) for row in lines[1:])
    values = {}
    heading = lines[0].split(dates[0], 1)[1].strip(' ｜|:：✅❌⚠️')
    if re.match(RESULT, heading):
        values['總結果'] = result(heading)
    for line in lines:
        line = line.replace('**', '')
        if correction:
            line = re.sub(rf'(?:{RESULT})\s*(?:更正為|改為|→|->)\s*(?={RESULT})', '', line)
        for key in FIELDS[1:7]:
            if re.match(re.escape(key) + r'\s*[:：]', line):
                value = re.split('[:：]', line, 1)[1].split('；')[0]
                # Avoid interpreting the label 完整清單 itself as a successful check.
                values[key] = result(value.replace('完整清單', '清單'))
        for key, label, unit in [('索引筆數', r'索引(?:筆數)?', '筆'), ('快照檔數', r'快照(?:檔案數|檔數)?', r'(?:個\s*)?(?:檔案|檔)')]:
            amount = count(line, label, unit, correction)
            if not amount:
                # A number without a unit is safe only under a precise field name.
                field = '索引筆數' if key == '索引筆數' else '快照檔(?:案)?數'
                plain = re.fullmatch(field + r'\s*[:：]\s*' + NUMBER, line)
                amount = plain[1].replace(',', '') if plain else None
            if amount is not None:
                values[key] = amount
        # A shared predicate (校驗與隔離還原通過) applies only to its own group.
        for group in re.finditer(rf'((?:{CHECK})(?:\s*[與和及、/]\s*(?:{CHECK}))*)\s*[:：]?\s*(?:均|皆|已)?({RESULT})', line, re.I):
            for name in re.findall(CHECK, group[1], re.I):
                key = next(k for k, pattern in [('校驗', '校驗|checksum'), ('隔離還原', '隔離'), ('還原測試', '還原'), ('DB 開啟', 'DB|資料庫'), ('列數核對', '列數'), ('保留政策', '保留|retention')] if re.match(pattern, name, re.I))
                values[key] = group[2]
    return day, correction, values


def raw_reports(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError('unsafe raw file')
    text = path.read_text(encoding='utf-8')
    if '備份' not in text:
        return
    parts = HEADER.split(text)
    for mid, body in zip(parts[1::2], parts[2::2]):
        report = parse(body)
        if report:
            yield mid, report


def render(day, reports, entry):
    values = {}
    sources = []
    guild, channel = (str(entry.get(k) or '') for k in ('guildId', 'channelId'))
    for mid, (correction, fields) in sorted(reports.items(), key=lambda row: int(row[0])):
        if sources and not correction:
            continue
        values.update(fields)
        url = f'https://discord.com/channels/{guild}/{channel}/{mid}' if ID.fullmatch(guild) and ID.fullmatch(channel) else UNKNOWN
        sources.append(f"- {'更正' if correction else '原訊息'}：{url}")
    lines = [f'### 備份日報｜{day}', f'- 報告日期：{day}']
    for key, unit in [('索引筆數', ' 筆'), ('快照檔數', ' 個檔案')]:
        count = values.get(key, UNKNOWN)
        lines.append(f'- {key}：{count}' + (unit if count != UNKNOWN else ''))
    lines.extend(f'- {key}：{values.get(key, UNKNOWN)}' for key in FIELDS)
    return '\n'.join(lines + sources) + '\n'


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def update(old, body):
    block = START + digest(body) + ' -->\n' + body + END
    if START not in old and END not in old:
        return old + ('\n\n' if old else '') + block + '\n'
    if old.count(START) != 1 or old.count(END) != 1:
        raise ValueError('ambiguous report markers')
    before, _, rest = old.partition(START)
    saved, _, rest = rest.partition(' -->\n')
    previous, sep, after = rest.partition(END)
    if not sep or digest(previous) != saved:
        raise ValueError('report block was edited; review before replacing')
    return before + block + after


def write_summary(path, old, new):
    path.parent.mkdir(exist_ok=True, mode=0o700)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix='.report-')
    try:
        with os.fdopen(fd, 'wb') as out:
            out.write(new.encode())
            out.flush()
            os.fsync(out.fileno())
        if path.is_symlink() or (path.read_bytes() if path.exists() else b'') != old.encode():
            raise ValueError('summary changed during projection')
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def refresh(root, entry, *, apply=False, days=None):
    root = Path(root).resolve(strict=True)
    rel = Path(entry['relativePath'])
    if not rel.parts or rel.is_absolute() or '..' in rel.parts:
        raise ValueError('unsafe entry path')
    base = root / rel
    raw, summary = base / 'raw', base / 'summary'
    if raw.resolve() != raw or summary.resolve() != summary or not raw.is_dir():
        raise ValueError('unsafe or missing archive directory')
    by_day = defaultdict(dict)
    for path in sorted(raw.glob('????-??-??.md')):
        for mid, (day, correction, fields) in raw_reports(path):
            if days is None or day in days:
                by_day[day][mid] = (correction, fields)
    changed = []
    for day, reports in sorted(by_day.items()):
        path = summary / f'{day}.md'
        if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_nlink != 1)):
            raise ValueError('unsafe summary file')
        old = path.read_bytes().decode() if path.exists() else ''
        new = update(old, render(day, reports, entry))
        if old != new:
            changed.append(day)
            if apply:
                write_summary(path, old, new)
    return {'apply': apply, 'reports': len(by_day), 'changedDates': changed}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--state', type=Path, required=True)
    ap.add_argument('--channel-id', required=True, help='Channel or thread ID in this V3 state')
    ap.add_argument('--apply', action='store_true', help='Write summaries (default: preview only)')
    args = ap.parse_args()
    if not ID.fullmatch(args.channel_id) or args.state.is_symlink() or not args.state.is_file():
        ap.error('expected a V3 state file and Discord channel ID')
    lock = args.state.parent / '.channel_backup.lock'
    with os.fdopen(os.open(lock, os.O_RDONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600), 'rb') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            ap.error('backup lock busy; try later')
        state = json.loads(args.state.read_text(encoding='utf-8'))
        entries = list(state['entries'].values())
        matches = [e for e in entries if str(e.get('channelId')) == args.channel_id]
        if len(matches) != 1:
            ap.error('expected exactly one matching entry')
        entry = matches[0]
        if entry.get('backupExcluded') or entry.get('invalidChannel') or entry.get('syncStatus') == 'excluded':
            ap.error('excluded entry')
        if entry.get('guildId') and state.get('guildId') and str(entry['guildId']) != str(state['guildId']):
            ap.error('guild mismatch')
        if sum(e.get('relativePath') == entry.get('relativePath') for e in entries) != 1:
            ap.error('ambiguous entry path')
        root = Path(state['rootPath']).expanduser()
        if not root.is_absolute() or root.is_symlink():
            ap.error('expected absolute archive root')
        entry = dict(entry, guildId=entry.get('guildId') or state.get('guildId'))
        print(json.dumps(refresh(root, entry, apply=args.apply)))


if __name__ == '__main__':
    main()
