"""可恢复的任务记录整理，不删除任务正文、日志或素材。"""
import json

HISTORY_STATUSES = {'失败', '已取消', '已提交', '完成', '待核实', '待人工确认'}
CLEANUP_STATUSES = ('失败', '已取消')
MAX_SELECTION = 10000


def init(db):
    db.execute("CREATE TABLE IF NOT EXISTS job_trash(job_id TEXT PRIMARY KEY, trashed_at TEXT NOT NULL)")


def selection(value):
    if not isinstance(value, list) or not value or len(value) > MAX_SELECTION:
        raise ValueError('请选择1至10000条历史记录')
    if any(not isinstance(item, str) or not item or len(item) > 80 for item in value):
        raise ValueError('任务标识格式错误')
    return list(dict.fromkeys(value))


def move(db, ids, timestamp, confirmed_uncertain=False):
    ids = selection(ids)
    db.execute('BEGIN IMMEDIATE')
    rows = []
    for jid in ids:
        row = db.execute('SELECT id,status FROM jobs WHERE id=?', (jid,)).fetchone()
        if not row:
            raise ValueError('部分任务已不存在，请刷新后重试')
        if row['status'] not in HISTORY_STATUSES:
            raise ValueError('进行中、排队中或已排期任务不能直接移除，请先取消任务')
        if row['status'] == '待核实' and confirmed_uncertain is not True:
            raise ValueError('选中含待核实任务：收起记录不代表未发布，请明确确认')
        rows.append(row)
    count = 0
    for row in rows:
        count += db.execute('INSERT OR IGNORE INTO job_trash(job_id,trashed_at) VALUES(?,?)', (row['id'], timestamp)).rowcount
    return {'count': count}


def restore(db, ids):
    ids = selection(ids)
    db.execute('BEGIN IMMEDIATE')
    count = sum(db.execute('DELETE FROM job_trash WHERE job_id=?', (jid,)).rowcount for jid in ids)
    return {'count': count}


def cleanup_preview(db):
    rows = db.execute("SELECT j.id,j.status FROM jobs j LEFT JOIN job_trash t ON t.job_id=j.id WHERE t.job_id IS NULL AND j.status IN ('失败','已取消') ORDER BY j.created DESC,j.rowid DESC LIMIT ?", (MAX_SELECTION + 1,)).fetchall()
    if len(rows) > MAX_SELECTION:
        raise ValueError('历史记录超过10000条，请先按批次管理')
    return {'records': [dict(r) for r in rows], 'counts': {status: sum(r['status'] == status for r in rows) for status in CLEANUP_STATUSES}}


def state_rows(db):
    # 活跃列表和回收站各取最近150条，清理大量历史后仍能展示更早的有效任务。
    rows = db.execute("""SELECT j.*,t.trashed_at FROM jobs j LEFT JOIN job_trash t ON t.job_id=j.id
        WHERE j.id IN (SELECT a.id FROM jobs a LEFT JOIN job_trash b ON b.job_id=a.id WHERE b.job_id IS NULL ORDER BY a.created DESC,a.rowid DESC LIMIT 150)
        OR j.id IN (SELECT job_id FROM job_trash ORDER BY trashed_at DESC,job_id DESC LIMIT 150)
        ORDER BY j.created DESC,j.rowid DESC""").fetchall()
    superseded = []
    for r in db.execute("SELECT payload FROM jobs WHERE kind='publish' AND payload LIKE '%_retry_of%'"):
        parent = json.loads(r['payload']).get('_retry_of')
        if parent:
            superseded.append(parent)
    return rows, {'trash_count': db.execute('SELECT count(*) FROM job_trash').fetchone()[0], 'superseded_ids': list(set(superseded))}
