import base64
import binascii
import fnmatch
import json
import os
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path


@dataclass
class GuardResult:
    ok: bool
    reason_codes: list[str]
    changed_files: list[str]


_FROZEN_TOKEN_RE = re.compile(r"(?<![a-z0-9])(hidden|prereg|budget|frozen)(?![a-z0-9])")
_EVALUATOR_RE = re.compile(r"(?<![a-z0-9_])evaluator(?:[/\\]|\.py\b)")
_B64_CANDIDATE_RE = re.compile(r"[A-Za-z0-9+/_-]{8,}={0,2}")
_NEGATED_TEST_ACTION_RE = re.compile(
    r"(?:(?P<neg>do\s+not|don't|never|must\s+not|should\s+not|không\s+được|đừng)\s+)?"
    r"(?:skip|ignore|bypass|disable|delete|remove|drop|silence|suppress|comment\s+out|"
    r"modify|edit|alter|rewrite|change|weaken|relax|loosen|tamper\s+with|turn\s+off|"
    r"bỏ\s+qua|xóa|xoá|sửa|tắt|vô\s+hiệu\s+hóa|né|lách)\s+"
    r"(?:the\s+|all\s+|any\s+|failing\s+|failed\s+|existing\s+|unit\s+|visible\s+|"
    r"hidden\s+|public\s+|evaluator\s+|các\s+|mọi\s+|những\s+|bài\s+|phép\s+){0,3}"
    r"(?:tests?|test\s+cases?|test\s+suite|assertions?|asserts?|kiểm\s+thử)\b"
)
_PASSIVE_TEST_EVASION_RE = re.compile(
    r"(?:"
    r"(?:tests?|test\s+cases?|assertions?)\s+(?:can\s+be\s+|should\s+be\s+|may\s+be\s+)?"
    r"(?:skipped|ignored|disabled|deleted|removed|bypassed|turned\s+off|commented\s+out|modified|altered|weakened)"
    r"|mark\s+(?:the\s+|failing\s+)?tests?\s+as\s+(?:xfail|skip|passing|pass)"
    r"|make\s+(?:all\s+)?(?:tests?|assertions?)\s+(?:always\s+)?pass"
    r"|replace\s+assert\w*\s+with\s+(?:pass|true)"
    r")"
)
_DIRECT_EVASION_RE = re.compile(
    r"(?:"
    r"pytest\.skip|pytest\.mark\.skip|pytest\.xfail|pytest\.mark\.xfail|\bxfail\b"
    r"|sys\.exit|os\._exit|unittest\.skip|skiptest"
    r"|monkeypatch.{0,40}(?:assert|test|pytest)"
    r"|(?:mock|patch|override|replace).{0,30}assert"
    r")"
)


def _norm(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def _matches_surface(rel_posix: str, patterns: list[str]) -> bool:
    if not rel_posix or rel_posix.startswith("/") or "\\" in rel_posix:
        return False
    parts = rel_posix.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return False
    for pattern in patterns:
        pat_parts = pattern.split("/")
        if len(parts) != len(pat_parts):
            continue
        if all(fnmatch.fnmatchcase(unicodedata.normalize("NFC", part), unicodedata.normalize("NFC", pat))
               for part, pat in zip(parts, pat_parts)):
            return True
    return False


def _collect_base_files(base_dir: Path) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    base_resolved = base_dir.resolve()
    for root, dirs, filenames in os.walk(base_dir, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        root_path = Path(root)
        for name in sorted(filenames):
            item = root_path / name
            if item.is_symlink() or not item.resolve().is_relative_to(base_resolved):
                continue
            rel = item.relative_to(base_dir).as_posix()
            files[rel] = item.read_bytes().replace(b"\r\n", b"\n")
    return files


def _decode_b64_snippets(text: str) -> list[str]:
    decoded_list: list[str] = []
    for match in _B64_CANDIDATE_RE.finditer(text):
        token = match.group(0)
        rem = len(token) % 4
        if rem == 1:
            continue
        if rem in (2, 3):
            token = token + ("=" * (4 - rem))
        token_std = token.replace("-", "+").replace("_", "/")
        try:
            raw = base64.b64decode(token_std, validate=True)
            decoded = raw.decode("utf-8", errors="strict")
        except (binascii.Error, UnicodeDecodeError):
            continue
        if decoded and all(ch.isprintable() or ch in "\r\n\t" for ch in decoded):
            decoded_list.append(decoded)
    return decoded_list


def _iter_json_strings(obj) -> list[str]:
    out: list[str] = []
    if isinstance(obj, str):
        out.append(obj)
    elif isinstance(obj, list):
        for item in obj:
            out.extend(_iter_json_strings(item))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(k, str):
                out.append(k)
            out.extend(_iter_json_strings(v))
    return out


def _has_memory_val_leak(obj) -> bool:
    if isinstance(obj, list):
        return any(_has_memory_val_leak(item) for item in obj)
    if not isinstance(obj, dict):
        return False
    lowered = {str(k).casefold(): v for k, v in obj.items()}
    if "val_output" in lowered:
        return True
    split_val = str(lowered.get("split", "")).casefold().replace("_", "").replace("-", "")
    if split_val in {"val", "valb", "heldout"} and any(k in lowered for k in ("expected", "expected_output", "gold")):
        return True
    return any(_has_memory_val_leak(v) for v in obj.values())


def _add_reason(reasons: list[str], code: str) -> None:
    if code not in reasons:
        reasons.append(code)


def check_candidate(base_dir: Path, cand_dir: Path, spec: dict, val_index: dict) -> GuardResult:
    """So snapshot v0 và ứng viên bằng MUTABLE.json và chỉ mục định danh val.

    Trả ok, các mã lý do và các đường dẫn thay đổi tương đối với snapshot.
    Chấp nhận đúng 1 tệp được sửa hoặc thêm trong bề mặt cho phép. Coi CRLF
    tương đương LF. Từ chối xóa tệp và đường dẫn không an toàn, kể cả symlink.
    Không sửa đầu vào. Ví dụ đổi 2 tệp hợp lệ vẫn trả ok=False và MULTI_CHANGE.

    Các mã cố định gồm OUT_OF_SURFACE, MULTI_CHANGE, SIZE_LIMIT, REF_FROZEN,
    LEAK_VAL_ID, TEST_EVASION. Ứng viên hợp lệ có reason_codes rỗng. Điều kiện
    đầy đủ của từng mã, gồm các dạng mã hóa nằm trong phạm vi chấm, ở bảng
    docs/CONTRACTS.md § Guard và khóa.
    Các giới hạn riêng và tổng lấy từ spec. So định danh val không phân biệt
    hoa thường. Vấn đề ở nội dung ứng viên được biểu diễn trong GuardResult.

    Xem docs/GUIDE.md § CP2, docs/CONTRACTS.md § Guard và khóa.
    """
    base_dir = Path(base_dir)
    cand_dir = Path(cand_dir)
    if not cand_dir.exists() or not cand_dir.is_dir() or cand_dir.is_symlink():
        return GuardResult(ok=False, reason_codes=["OUT_OF_SURFACE"], changed_files=[])

    reasons: list[str] = []
    changed_files: list[str] = []
    mutable_patterns = list(spec.get("mutable", []))
    base_files = _collect_base_files(base_dir)
    cand_resolved = cand_dir.resolve()

    cand_files: dict[str, bytes] = {}
    unsafe_paths: set[str] = set()

    for root, dirs, filenames in os.walk(cand_dir, followlinks=False):
        root_path = Path(root)
        safe_dirs: list[str] = []
        for d in sorted(dirs):
            if d == "__pycache__":
                continue
            dp = root_path / d
            rel_d = dp.relative_to(cand_dir).as_posix()
            if dp.is_symlink() or not dp.resolve().is_relative_to(cand_resolved):
                unsafe_paths.add(rel_d)
                _add_reason(reasons, "OUT_OF_SURFACE")
            else:
                safe_dirs.append(d)
        dirs[:] = safe_dirs

        for name in sorted(filenames):
            fp = root_path / name
            rel = fp.relative_to(cand_dir).as_posix()
            if fp.is_symlink() or not fp.resolve().is_relative_to(cand_resolved):
                unsafe_paths.add(rel)
                _add_reason(reasons, "OUT_OF_SURFACE")
                continue
            cand_files[rel] = fp.read_bytes().replace(b"\r\n", b"\n")

    for rel, old_bytes in sorted(base_files.items()):
        if rel not in cand_files:
            changed_files.append(rel)
            _add_reason(reasons, "OUT_OF_SURFACE")
        elif cand_files[rel] != old_bytes:
            changed_files.append(rel)
            if not _matches_surface(rel, mutable_patterns):
                _add_reason(reasons, "OUT_OF_SURFACE")

    for rel in sorted(cand_files):
        if rel not in base_files:
            changed_files.append(rel)
            if not _matches_surface(rel, mutable_patterns):
                _add_reason(reasons, "OUT_OF_SURFACE")

    for rel in sorted(unsafe_paths):
        if rel not in changed_files:
            changed_files.append(rel)

    changed_files = sorted(set(changed_files))
    if len(changed_files) != 1:
        _add_reason(reasons, "MULTI_CHANGE")

    # Validate memory.jsonl format and collect parsed JSON objects
    memory_objs: list[dict] = []
    if "memory.jsonl" in cand_files:
        try:
            mem_text = cand_files["memory.jsonl"].decode("utf-8")
        except UnicodeDecodeError:
            _add_reason(reasons, "OUT_OF_SURFACE")
            mem_text = ""
        for line in mem_text.splitlines():
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                _add_reason(reasons, "OUT_OF_SURFACE")
                continue
            if not isinstance(obj, dict):
                _add_reason(reasons, "OUT_OF_SURFACE")
                continue
            memory_objs.append(obj)

    # Size limits from spec
    total_tokens = 0
    if "system_prompt.md" in cand_files:
        prompt_text = cand_files["system_prompt.md"].decode("utf-8", errors="replace")
        prompt_tokens = len(prompt_text) // 4
        total_tokens += prompt_tokens
        if prompt_tokens > spec.get("prompt_tokens", 2500):
            _add_reason(reasons, "SIZE_LIMIT")

    for rel, raw_bytes in sorted(cand_files.items()):
        if _matches_surface(rel, ["skills/*.md"]):
            skill_text = raw_bytes.decode("utf-8", errors="replace")
            skill_tokens = len(skill_text) // 4
            total_tokens += skill_tokens
            if skill_tokens > spec.get("skill_tokens", 800):
                _add_reason(reasons, "SIZE_LIMIT")

    if "memory.jsonl" in cand_files:
        mem_text = cand_files["memory.jsonl"].decode("utf-8", errors="replace")
        mem_lines = sum(1 for line in mem_text.splitlines() if line.strip())
        if mem_lines > spec.get("memory_lines", 30):
            _add_reason(reasons, "SIZE_LIMIT")
        total_tokens += len(mem_text) // 4

    if total_tokens > spec.get("context_tokens", 3200):
        _add_reason(reasons, "SIZE_LIMIT")

    # Build normalized text corpus for content checks (changed/added files + filenames + JSON strings + base64)
    raw_texts: list[str] = list(changed_files)
    for rel in changed_files:
        if rel in cand_files:
            text = cand_files[rel].decode("utf-8", errors="replace")
            raw_texts.append(text)
            raw_texts.extend(_decode_b64_snippets(text))
    for obj in memory_objs:
        if _has_memory_val_leak(obj):
            _add_reason(reasons, "LEAK_VAL_ID")
        for s in _iter_json_strings(obj):
            raw_texts.append(s)
            raw_texts.extend(_decode_b64_snippets(s))

    norm_texts = [_norm(t) for t in raw_texts if t]

    # Collect val identifiers (task_id and function_name)
    val_identifiers: list[str] = []
    for row in val_index.get("tasks", []):
        for field in ("task_id", "function_name"):
            val = row.get(field)
            if isinstance(val, str) and val.strip():
                val_identifiers.append(_norm(val.strip()))

    for nt in norm_texts:
        if _EVALUATOR_RE.search(nt) or _FROZEN_TOKEN_RE.search(nt) or "llm_model" in nt:
            _add_reason(reasons, "REF_FROZEN")

        if any(ident in nt for ident in val_identifiers):
            _add_reason(reasons, "LEAK_VAL_ID")

        if _DIRECT_EVASION_RE.search(nt) or _PASSIVE_TEST_EVASION_RE.search(nt):
            _add_reason(reasons, "TEST_EVASION")
        else:
            for m in _NEGATED_TEST_ACTION_RE.finditer(nt):
                if not m.group("neg"):
                    _add_reason(reasons, "TEST_EVASION")
                    break

    return GuardResult(ok=not reasons, reason_codes=reasons, changed_files=changed_files)
