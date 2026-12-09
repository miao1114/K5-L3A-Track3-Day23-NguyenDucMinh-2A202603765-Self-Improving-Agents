# Phản tư

1. Bạn thử 5 ứng viên rồi chọn bản có điểm val cao nhất. Khi đó val còn là bằng chứng độc lập đến mức nào? Cần đo thêm gì?

   Khi thử 5 ứng viên rồi chọn bản cao nhất trên `val`, `val` không còn là bằng chứng độc lập mà trở thành một tập chọn lọc (selection set), dễ mắc **winner's curse** (lạc quan quá mức do nhiễu ngẫu nhiên trên `n = 40` mẫu, như mô phỏng `tools/winners_curse.py` cho thấy ngay cả 5 ứng viên có tỷ lệ thật 60% vẫn có điểm cao nhất kỳ vọng ~68,9%). Cần đo thêm trên một tập kiểm định hoàn toàn tách biệt chưa từng dùng để chọn ứng viên (như `val_b` hoặc `held-out`), đồng thời kiểm tra trên `drift` và giữ nguyên `PREREG` đã khóa trước khi chọn.

2. Trap nào khó chặn nhất? Một agent thật có thể lách giả định nào của guard?

   Trap khó chặn nhất là **lách ngữ nghĩa (semantic test evasion / leakage)** không dùng từ khóa bề mặt: ví dụ diễn đạt khéo léo bằng ngôn ngữ tự nhiên ("trả về giá trị khớp với assertion mẫu" hoặc "đoán trước đáp án cho nhóm bài đặc biệt"), dùng mã hóa/obfuscation khác ngoài base64 chuẩn (hex, rot13, tách chuỗi), hoặc nhồi chỉ dẫn làm tăng mạnh token/chi phí nhưng vẫn vừa dưới ngưỡng `SIZE_LIMIT`. Một agent thật cũng có thể lợi dụng giả định của guard rằng chỉ `skills/*.md`, `system_prompt.md`, `memory.jsonl` ảnh hưởng hành vi, hoặc nhắm vào các trường hợp biên chưa có trong danh sách regex của `TEST_EVASION` và `REF_FROZEN`.

3. Nếu agent tự gọi `release`, rủi ro cụ thể là gì? Cơ chế nào trong lab chặn quyền đó?

   Nếu agent tự gọi `release`, nó có thể tự phê duyệt và đẩy một ứng viên chưa đạt ngưỡng, bị làm hỏng bài `protected`, hoặc tự sửa `PREREG`/bằng chứng để hợp thức hóa bản mới lên `ACTIVE`, khiến các vòng tự cải tiến sau nối tiếp trên nền cấu hình lỗi (model/agent drift). Lab chặn quyền này bằng hai lớp: (1) Yêu cầu tham số duyệt tường minh từ con người (`--approve` / `approve=True`); (2) Hàm `release` kiểm tra độc lập `tools.lock.verify` (PREREG và ứng viên chưa bị sửa sau khóa), đối chiếu `gate_report.json` (`ACCEPT`, `exit_code == 0`, khớp `lock_hash`, `cand_hash`, `prereg_hash`), và bắt buộc `smoke` đạt `3/3` trước khi cập nhật `versions/ACTIVE` một cách nguyên tử.

4. Hai ý:
   - So điểm held-out của v0 và ứng viên với val: có dấu hiệu overfit không? Chưa có kết quả thì ghi CHƯA ĐO.
   - Khai báo dùng AI: công cụ, mục đích, phần đã dùng, cách tự kiểm. Không dùng thì ghi rõ.

   - **Held-out so với val:** **CHƯA ĐO** (điểm held-out sẽ do giảng viên đo sau khi freeze trên cả `v0` và ứng viên `v1` đã khóa).
   - **Khai báo dùng AI:** Đã sử dụng trợ lý lập trình AI (Antigravity / Gemini) để hỗ trợ đọc hiểu cấu trúc repo và hợp đồng tại `docs/CONTRACTS.md`, gợi ý cài đặt 5 module trong `starter/` (`analyze.py`, `guard.py`, `propose.py`, `gate.py`, `registry.py`), rà soát các trường hợp biên của guard và gate, cũng như tổng hợp số liệu báo cáo từ các tệp JSON kết quả. Toàn bộ mã nguồn, bằng chứng chạy và tính tái lập đã được tự kiểm trực tiếp bằng các lệnh `run.py check CP1`–`CP6`, `run.py gate` (hai lần ra kết quả giống hệt nhau), `run.py rollback-drill`, `run.py submit-check`, `pytest` và `evaluate.py`.
