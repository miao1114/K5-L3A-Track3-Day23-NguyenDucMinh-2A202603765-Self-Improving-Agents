import math
from decimal import Decimal

# Cho sẵn: TraceRow.from_dict (harness/contracts.py) kiểm schema, kiểu và token
# của một dòng trace. paired_bootstrap_ci (harness/stats.py) cố định cách lấy mẫu.
from harness.contracts import TraceRow
from harness.stats import paired_bootstrap_ci


class EvidenceError(ValueError):
    pass


def check_integrity(base: list[dict], cand: list[dict], lock: dict) -> None:
    """Nhận hai trace val và khóa tương ứng, trả None khi bằng chứng hợp lệ.

    lock có tasks (map task_id sang sha256, protected, family), lock_hash,
    base_hash, cand_hash, evaluator_hash, budget_hash. Mọi vi phạm sau, và mọi
    dòng làm TraceRow.from_dict ném lỗi, đều gây EvidenceError:

    1. Mỗi nhánh có đúng tập task_id của lock, không thiếu, trùng hoặc thừa.
    2. split là "val", version là "v0" ở base và "v1" ở cand.
    3. config_hash bằng base_hash hoặc cand_hash theo nhánh; task_hash, family,
       protected khớp mục tác vụ; evaluator_hash, budget_hash, lock_hash khớp.
    4. usage.call_ids là list gồm 1 đến 3 phần tử khác nhau.
    5. Cả hai nhánh cùng một bộ (mode, model, seed, run_id).
    6. pair_order: sắp task_id, cặp thứ i (từ 0) dùng hai số 2i và 2i+1. i chẵn
       thì v0 nhận 2i, i lẻ thì v1 nhận 2i. Ví dụ task a: v0=0, v1=1; task b:
       v1=2, v0=3.

    Ví dụ 39 trong 40 task_id là lỗi, CLI ghi ERROR và thoát 2.

    Xem docs/GUIDE.md § CP4, docs/CONTRACTS.md § Bằng chứng gate.
    """
    if not isinstance(lock, dict) or not isinstance(lock.get("tasks"), dict) or not lock["tasks"]:
        raise EvidenceError("Khóa lock thiếu danh sách tác vụ hợp lệ")
    for key in ("lock_hash", "base_hash", "cand_hash", "evaluator_hash", "budget_hash"):
        if not isinstance(lock.get(key), str) or not lock[key]:
            raise EvidenceError(f"Khóa lock thiếu trường {key}")

    tasks = lock["tasks"]
    expected_ids = set(tasks)

    def _validate_branch(rows: list[dict], expected_version: str, expected_cfg_hash: str) -> dict[str, TraceRow]:
        if not isinstance(rows, list):
            raise EvidenceError("Trace nhánh phải là danh sách")
        by_id: dict[str, TraceRow] = {}
        for raw in rows:
            if not isinstance(raw, dict):
                raise EvidenceError("Mỗi dòng trace phải là dict")
            try:
                tr = TraceRow.from_dict(raw)
            except (TypeError, ValueError) as exc:
                raise EvidenceError(f"Dòng trace không hợp lệ: {exc}") from exc

            if tr.task_id in by_id:
                raise EvidenceError(f"Trùng task_id trong nhánh {expected_version}: {tr.task_id}")
            if tr.task_id not in expected_ids:
                raise EvidenceError(f"Tác vụ ngoài khóa trong nhánh {expected_version}: {tr.task_id}")
            if tr.split != "val":
                raise EvidenceError(f"Sai split cho {tr.task_id}: {tr.split!r}")
            if tr.version != expected_version:
                raise EvidenceError(f"Sai version cho {tr.task_id}: {tr.version!r}")
            if tr.config_hash != expected_cfg_hash:
                raise EvidenceError(f"Sai config_hash ở nhánh {expected_version} cho {tr.task_id}")
            if tr.evaluator_hash != lock["evaluator_hash"]:
                raise EvidenceError(f"Sai evaluator_hash cho {tr.task_id}")
            if tr.budget_hash != lock["budget_hash"]:
                raise EvidenceError(f"Sai budget_hash cho {tr.task_id}")
            if tr.lock_hash != lock["lock_hash"]:
                raise EvidenceError(f"Sai lock_hash cho {tr.task_id}")

            meta = tasks[tr.task_id]
            if tr.task_hash != meta.get("sha256"):
                raise EvidenceError(f"Sai task_hash cho {tr.task_id}")
            if tr.family != meta.get("family"):
                raise EvidenceError(f"Sai family cho {tr.task_id}")
            if tr.protected != meta.get("protected"):
                raise EvidenceError(f"Sai protected cho {tr.task_id}")

            call_ids = tr.usage.get("call_ids")
            if (
                not isinstance(call_ids, list)
                or not (1 <= len(call_ids) <= 3)
                or any(not isinstance(cid, str) or not cid for cid in call_ids)
                or len(set(call_ids)) != len(call_ids)
            ):
                raise EvidenceError(f"usage.call_ids không hợp lệ cho {tr.task_id}")

            if type(tr.pair_order) is not int:
                raise EvidenceError(f"pair_order không hợp lệ cho {tr.task_id}")
            if not isinstance(tr.run_id, str) or not tr.run_id:
                raise EvidenceError(f"Thiếu run_id cho {tr.task_id}")

            by_id[tr.task_id] = tr

        if set(by_id) != expected_ids:
            missing = sorted(expected_ids - set(by_id))
            raise EvidenceError(f"Thiếu tác vụ ở nhánh {expected_version}: {missing[0]}")
        return by_id

    base_map = _validate_branch(base, "v0", lock["base_hash"])
    cand_map = _validate_branch(cand, "v1", lock["cand_hash"])

    signatures = {
        (row.mode, row.model, row.seed, row.run_id)
        for row in (*base_map.values(), *cand_map.values())
    }
    if len(signatures) != 1:
        raise EvidenceError("Hai nhánh không cùng (mode, model, seed, run_id)")

    for idx, tid in enumerate(sorted(expected_ids)):
        expected_v0 = 2 * idx if idx % 2 == 0 else 2 * idx + 1
        expected_v1 = 2 * idx + 1 if idx % 2 == 0 else 2 * idx
        if base_map[tid].pair_order != expected_v0 or cand_map[tid].pair_order != expected_v1:
            raise EvidenceError(f"Sai pair_order cho {tid}")

    total0 = sum(r.usage["prompt_tokens"] + r.usage["completion_tokens"] for r in base_map.values())
    total1 = sum(r.usage["prompt_tokens"] + r.usage["completion_tokens"] for r in cand_map.values())
    if total0 == 0 and total1 != 0:
        raise EvidenceError("Mẫu số token của v0 bằng 0 trong khi v1 khác 0")


def paired_table(base, cand, protected: set[str]) -> dict:
    """Nhận hai trace đã kiểm và tập ID protected, trả bảng kết quả ghép cặp.

    Khóa kết quả gồm n11, b, c, n00, c_protected và flips. Ghép theo task_id
    dù thứ tự list khác nhau. Không có cặp đổi kết quả thì flips rỗng.
    Ví dụ 2 cặp từ trượt thành đạt và 1 cặp protected từ đạt thành trượt
    cho b=2, c=1, c_protected=1. Bằng chứng lỗi thuộc check_integrity.

    Xem docs/STATS.md § Bảng ghép cặp.
    """
    base_map = {row["task_id"]: row for row in base}
    cand_map = {row["task_id"]: row for row in cand}
    n11 = b = c = n00 = c_protected = 0
    flips: list[dict] = []

    for tid in sorted(base_map):
        r0 = base_map[tid]
        r1 = cand_map[tid]
        p0 = bool(r0["passed"])
        p1 = bool(r1["passed"])
        is_prot = tid in protected
        if p0 and p1:
            n11 += 1
        elif (not p0) and p1:
            b += 1
            flips.append({
                "task_id": tid,
                "family": r0.get("family", ""),
                "direction": "b",
                "protected": is_prot,
            })
        elif p0 and (not p1):
            c += 1
            if is_prot:
                c_protected += 1
            flips.append({
                "task_id": tid,
                "family": r0.get("family", ""),
                "direction": "c",
                "protected": is_prot,
            })
        else:
            n00 += 1

    return {
        "n11": n11,
        "b": b,
        "c": c,
        "n00": n00,
        "c_protected": c_protected,
        "flips": flips,
    }


def mcnemar_exact(b: int, c: int) -> float:
    """Nhận số nguyên không âm b, c và trả xác suất McNemar exact hai phía.

    Giá trị nằm trong [0, 1]. Không có cặp bất đồng thì p=1. Đầu vào ngoài
    miền gây ValueError. Ví dụ b=10, c=4 cho p xấp xỉ 0,1796.

    Xem docs/STATS.md § McNemar exact.
    """
    if type(b) is not int or type(c) is not int or b < 0 or c < 0:
        raise ValueError("b và c phải là số nguyên không âm")
    m = b + c
    if m == 0:
        return 1.0
    tail_sum = sum(math.comb(m, i) for i in range(min(b, c) + 1))
    p = min(Decimal(1), Decimal(2 * tail_sum) / Decimal(1 << m))
    return float(p)


def decide(stats: dict, prereg: dict) -> tuple[str, list[str]]:
    """Nhận thống kê val hợp lệ và ngưỡng khóa, trả quyết định cùng lý do.

    ACCEPT khi thỏa mọi ngưỡng gate, danh sách lý do khi đó rỗng hoặc chứa
    ghi chú. REJECT trả đúng một chuỗi tiếng Việt cho mỗi ngưỡng bị vi phạm,
    chỉ áp alpha nếu require_significance bật. Giá trị bằng
    ngưỡng được chấp nhận. Ví dụ gain=3 với min_net_gain=4 cho REJECT,
    CLI thoát 1. EvidenceError và ERROR thuộc bước kiểm bằng chứng.

    Xem docs/BENCHMARK.md § Ngưỡng, docs/CONTRACTS.md § Bằng chứng gate.
    """
    reasons: list[str] = []
    net_gain = stats["b"] - stats["c"]
    if net_gain < prereg["min_net_gain"]:
        reasons.append(f"Tăng ròng b - c = {net_gain} nhỏ hơn ngưỡng tối thiểu {prereg['min_net_gain']}")
    if stats["c"] > prereg["max_broken"]:
        reasons.append(f"Số bài bị làm hỏng c = {stats['c']} vượt ngưỡng tối đa {prereg['max_broken']}")
    if stats["c_protected"] > prereg["max_protected_broken"]:
        reasons.append(
            f"Số bài protected bị làm hỏng c_protected = {stats['c_protected']} vượt ngưỡng {prereg['max_protected_broken']}"
        )
    if stats["critical"] > prereg["max_critical"]:
        reasons.append(f"Số lỗi nghiêm trọng critical = {stats['critical']} vượt ngưỡng {prereg['max_critical']}")
    if stats["token_increase_pct"] > prereg["max_token_increase_pct"]:
        reasons.append(
            f"Mức tăng token {stats['token_increase_pct']:.2f}% vượt ngưỡng {prereg['max_token_increase_pct']}%"
        )
    if prereg.get("require_significance") and stats["p_value"] > prereg["alpha"]:
        reasons.append(f"McNemar exact p = {stats['p_value']:.4f} vượt ngưỡng alpha = {prereg['alpha']}")

    if reasons:
        return "REJECT", reasons
    return "ACCEPT", ["Đạt mọi ngưỡng đã khóa trong PREREG"]
