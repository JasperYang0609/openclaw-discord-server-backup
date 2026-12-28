import fcntl
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).parents[1] / 'skill/openclaw-discord-server-backup/scripts'
spec = importlib.util.spec_from_file_location('report_worker', SCRIPTS / 'run_backlog_worker_v3.py')
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)
reports = worker.reports
ENTRY = {'relativePath': 'thread', 'guildId': '111111111111111111', 'channelId': '222222222222222222'}
URL = 'https://discord.com/channels/111111111111111111/222222222222222222/'
DAY = '2026-12-27'
REPORT = '''[Discord 備份｜每日健康報告]
stdout:
**備份健康｜2026-12-27 ✅ 正常**
- 核心文件：完整
- 頻道／討論串：正常；9 個新訊息項目已排入今晚自動追補
- 搜尋索引：Gemini 已同步（622 筆）
- 快照 48 個檔案、校驗與隔離還原通過
- 每週完整性驗證：完整清單與 Raw 全歷史對帳通過
- 工作區快照與還原：工作區快照、校驗與還原測試通過
- 排程與告警：正常
stderr:
[daily-chain] 索引 999 筆、校驗失敗
'''
CORRECTION = '更正：備份日報｜2026-12-27\n索引更正為 625 筆'


def message(text=REPORT, i=0):
    return {'id': str(333333333333333333+i), 'timestamp': f'2026-12-{27+i}T02:00:00Z',
            'content': text, 'author': {'username': 'example'}}


def summary(root):
    return root / 'thread/summary/2026-12-27.md'


def test_normal_write_replay_and_retry_after_missing_summary(tmp_path):
    m = message()
    assert worker.append_batch(tmp_path, ENTRY, [m, m], 'daily') == 1
    path = summary(tmp_path)
    text = path.read_text()
    for fact in ('報告日期：2026-12-27', '總結果：正常', '622 筆', '48 個檔案', '校驗：通過',
                 '隔離還原：通過', '還原測試：通過', '每週完整性驗證：通過', '核心文件：完整',
                 '搜尋索引：已同步', '排程與告警：正常', '頻道／討論串：正常', URL+m['id']):
        assert fact in text
    assert '999' not in text and 'daily-chain' not in text
    assert worker.append_batch(tmp_path, ENTRY, [m], 'repeat') == 0
    assert text == path.read_text()
    path.unlink()
    assert worker.append_batch(tmp_path, ENTRY, [m], 'retry') == 0
    assert '622 筆' in path.read_text() and path.read_text().count('### 備份日報') == 1


@pytest.mark.parametrize('reverse', [True, False])
def test_partial_cross_day_correction_is_order_independent(tmp_path, reverse):
    items = [message(), message(CORRECTION, 1)]
    for msg in (items[::-1] if reverse else items):
        worker.append_batch(tmp_path, ENTRY, [msg], 'weekly repair')
    text = summary(tmp_path).read_text()
    assert '625 筆' in text and '622 筆' not in text and '48 個檔案' in text
    assert all(URL+m['id'] in text for m in items)
    assert '隔離還原：通過' in text and '625 筆' not in (tmp_path/'thread/summary/2026-12-28.md').read_text()
    assert reports.refresh(tmp_path, ENTRY, apply=True)['changedDates'] == []


def test_no_inferred_success_or_count_and_no_body_copy(tmp_path):
    worker.append_batch(tmp_path, ENTRY, [message('備份健康｜2026-12-27 ⚠️ 需注意\n索引未確認；快照尚未驗證\n校驗失敗，隔離還原未通過\n不應複製的內文')], 'daily')
    text = summary(tmp_path).read_text()
    assert '總結果：需注意' in text and '不應複製' not in text
    assert '索引筆數：未確認' in text and '快照檔數：未確認' in text
    assert '校驗：失敗' in text and '隔離還原：未通過' in text and '還原測試：未確認' in text


@pytest.mark.parametrize('body', ['討論\n'+REPORT, '> 備份日報 2026-12-27 索引 42 筆', '備份健康 2026-02-30 正常', '備份健康 正常', '一般對話'])
def test_skip_examples_and_ambiguous_dates(body):
    assert reports.parse(body) is None


def test_counts_and_separate_results():
    _, _, fields = reports.parse('備份日報｜2026/12/27\n索引 12,345 筆、快照 0 個檔案、校驗通過、隔離還原失敗、DB 開啟成功')
    assert fields['索引筆數'] == '12345' and fields['快照檔數'] == '0'
    assert fields['校驗'] == '通過' and fields['隔離還原'] == '失敗' and fields['DB 開啟'] == '成功'


def archive(root):
    raw = root/'thread/raw/2026-12-27.md'
    raw.parent.mkdir(parents=True)
    raw.write_text(worker.fmt_raw(message()))
    state = root/'state.json'
    state.write_text(json.dumps({'entries': {'thread': ENTRY}, 'guildId': ENTRY['guildId'], 'rootPath': str(root)}))
    return raw, state


def cli(state, *args):
    return subprocess.run([sys.executable, str(SCRIPTS/'backup_report_summary.py'), '--state', str(state),
                           '--channel-id', ENTRY['channelId'], *args], text=True, capture_output=True)


def test_backfill_dry_run_preserves_raw_cursor_and_notes(tmp_path):
    raw, state = archive(tmp_path)
    saved = (raw.read_bytes(), state.read_bytes())
    path = summary(tmp_path)
    path.parent.mkdir()
    notes = '人工筆記\r\n'.encode()
    path.write_bytes(notes)
    preview = cli(state)
    assert preview.returncode == 0 and json.loads(preview.stdout)['changedDates'] == [DAY]
    assert path.read_bytes() == notes
    assert cli(state, '--apply').returncode == 0
    assert path.read_bytes().startswith(notes) and '622 筆' in path.read_text()
    path.write_bytes(path.read_bytes()+notes)
    before = path.read_bytes()
    assert json.loads(cli(state, '--apply').stdout)['changedDates'] == []
    assert path.read_bytes() == before and saved == (raw.read_bytes(), state.read_bytes())
    path.write_text(path.read_text().replace('622', '621'))
    assert cli(state, '--apply').returncode != 0 and '621' in path.read_text()


def test_lock_exclusion_and_path_safety(tmp_path):
    raw, state = archive(tmp_path)
    with (tmp_path/'.channel_backup.lock').open('a') as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        assert cli(state, '--apply').returncode != 0
    data = json.loads(state.read_text())
    for overrides in ({'backupExcluded': True}, {'guildId': '0'}, {'relativePath': '../thread'}):
        data['entries']['thread'] = dict(ENTRY, **overrides)
        state.write_text(json.dumps(data))
        assert cli(state, '--apply').returncode != 0
    assert not summary(tmp_path).exists()
    summary(tmp_path).parent.mkdir()
    summary(tmp_path).symlink_to(raw)
    with pytest.raises(ValueError):
        reports.refresh(tmp_path, ENTRY, apply=True)
    assert reports.START not in raw.read_text()


def test_explicit_replacement_is_not_the_first_number(tmp_path):
    correction = '備份日報更正｜2026-12-27\n索引 622 筆更正為 625 筆\n校驗通過改為失敗\n快照檔案數：49'
    worker.append_batch(tmp_path, ENTRY, [message(), message(correction, 1)], 'test')
    text = summary(tmp_path).read_text()
    assert '625 筆' in text and '622 筆' not in text and '49 個檔案' in text
    assert '校驗：失敗' in text and '隔離還原：通過' in text


def test_missing_ids_negative_results_and_no_guessed_isolation(tmp_path):
    body = '備份健康｜2026-12-27 ❌ 異常\n核心文件：不完整\n搜尋索引：未同步\n工作區快照與還原：校驗與還原測試通過'
    worker.append_batch(tmp_path, dict(ENTRY, guildId=None), [message(body)], 'test')
    text = summary(tmp_path).read_text()
    assert '原訊息：未確認' in text and '核心文件：不完整' in text and '搜尋索引：未同步' in text
    assert '總結果：異常' in text and '還原測試：通過' in text and '隔離還原：未確認' in text
