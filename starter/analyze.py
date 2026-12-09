import json
from dataclasses import dataclass
from pathlib import Path


class SplitError(ValueError):
    pass


@dataclass
class Cluster:
    key: str
    task_ids: list[str]
    evidence: list[dict]
    hypothesis: str = ""
    split: str = "dev"


def load_dev_trace(path: str) -> list[dict]:
    """Đọc tệp UTF-8 JSONL tại path, trả danh sách object theo thứ tự tệp.

    Bỏ dòng trắng, tệp rỗng cho danh sách rỗng. Một dòng thiếu split hoặc
    có split khác dev làm hỏng cả lượt đọc và gây SplitError. Tệp thiếu gây
    OSError, JSON lỗi gây ValueError. Ví dụ 2 dòng dev và 1 dòng trắng cho 2 row.

    Xem docs/GUIDE.md § CP1, docs/CONTRACTS.md § Tác vụ và trace.
    """
    text = Path(path).read_text(encoding="utf-8")
    rows: list[dict] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if not isinstance(row, dict):
            raise ValueError("Mỗi dòng trace phải là JSON object")
        if row.get("split") != "dev":
            raise SplitError(f"Trace chứa split không hợp lệ: {row.get('split')!r}")
        rows.append(row)
    return rows


def _first_failed_tag(row: dict) -> str | None:
    """Return the first failure tag from the row or its test_result events."""
    tags = row.get("failed_tags")
    if isinstance(tags, list):
        for tag in tags:
            if isinstance(tag, str) and tag.strip():
                return tag.strip()
    events = row.get("events")
    if isinstance(events, list):
        for ev in events:
            if isinstance(ev, dict) and ev.get("type") == "test_result":
                ev_tags = ev.get("failed_tags")
                if isinstance(ev_tags, list):
                    for tag in ev_tags:
                        if isinstance(tag, str) and tag.strip():
                            return tag.strip()
    return None


def cluster_failures(rows: list[dict], min_size: int = 3) -> list[Cluster]:
    """Nhận trace dev và kích thước cụm tối thiểu, trả các Cluster tất định.

    Cụm dùng khóa family:tag đầu tiên, chỉ gồm tác vụ trượt, tính task_id
    duy nhất. Evidence lưu tối thiểu 2 event test_result thật dưới dạng
    {task_id, split, event}. hypothesis ban đầu rỗng. Loại cụm nhỏ hoặc
    thiếu evidence. Từ chối split khác dev bằng SplitError và min_size < 1
    bằng ValueError. Ví dụ 3 tác vụ cùng họ và tag đủ evidence tạo 1 cụm
    với min_size=3, còn 2 tác vụ tạo 0 cụm.

    Xem docs/GUIDE.md § CP1, docs/CONTRACTS.md § Hàm học viên.
    """
    if type(min_size) is not int or min_size < 1:
        raise ValueError("min_size phải là số nguyên >= 1")

    grouped: dict[str, dict] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Mỗi phần tử trace phải là dict")
        if row.get("split") != "dev":
            raise SplitError(f"Trace chứa split không hợp lệ: {row.get('split')!r}")
        if row.get("passed") is not False:
            continue

        family = row.get("family")
        task_id = row.get("task_id")
        tag = _first_failed_tag(row)
        if not isinstance(family, str) or not family or not isinstance(task_id, str) or not task_id or not tag:
            continue

        key = f"{family}:{tag}"
        bucket = grouped.setdefault(key, {"task_ids": set(), "evidence": {}, "order": []})
        bucket["task_ids"].add(task_id)

        events = row.get("events")
        if isinstance(events, list):
            for ev in events:
                if isinstance(ev, dict) and ev.get("type") == "test_result":
                    dedup_key = (task_id, json.dumps(ev, ensure_ascii=False, sort_keys=True))
                    if dedup_key not in bucket["evidence"]:
                        bucket["evidence"][dedup_key] = {
                            "task_id": task_id,
                            "split": "dev",
                            "event": dict(ev),
                        }
                        bucket["order"].append(dedup_key)

    clusters: list[Cluster] = []
    for key, bucket in grouped.items():
        task_ids = sorted(bucket["task_ids"])
        evidence = sorted(
            bucket["evidence"].values(),
            key=lambda item: (
                item["task_id"],
                int(item["event"].get("attempt", 0)) if isinstance(item["event"].get("attempt", 0), int) else 0,
                str(item["event"].get("suite", "")),
            ),
        )
        if len(task_ids) >= min_size and len(evidence) >= 2:
            clusters.append(Cluster(key=key, task_ids=task_ids, evidence=evidence, hypothesis="", split="dev"))

    clusters.sort(key=lambda c: (-len(c.task_ids), c.key))
    return clusters
