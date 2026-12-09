# Báo cáo quyết định

## Điều kiện đo

| Mục | Ghi nhận |
|---|---|
| Mode và model thực dùng | Mode `mock`, model `qwen/qwen3-coder-30b-a3b-instruct` (seed `2311`, 0 USD). |
| Lý do chọn ngưỡng trước val | Khóa ngưỡng trước khi đề xuất v1: `min_net_gain = 4` (tăng ròng tối thiểu +10 pp trên 40 cặp để loại nhiễu nhỏ), `max_broken = 2` (giới hạn số bài bị làm hỏng), `max_protected_broken = 0` và `max_critical = 0` (cố định, không cho phép hồi quy bài quan trọng hoặc lỗi hệ thống), `max_token_increase_pct = 20` (tránh nhồi context quá dài), `require_significance = false` với `alpha = 0.10` (vẫn tính và báo McNemar p cùng CI 90% cho 40 cặp), `smoke_required = 3` (đủ 3/3 smoke trước khi đổi ACTIVE). |
| Có dùng ứng viên mẫu hoặc sửa tay không | Không (`used_example: false`, `edited_by_human: false`). Ứng viên `v1` được tạo từ `submission/idea.json` qua `python run.py propose`. |

## Bảng từ bằng chứng

Chạy `python run.py report-tables` để sinh bảng sau. Không sửa tay.

<!-- tables:auto -->
| Chỉ số | Kết quả |
|---|---|
| Ứng viên | v1 |
| Tệp thay đổi | system_prompt.md |
| SHA-256 cấu hình v0 | 964ede15b100d6215f1234a16d2165c93deacaf6119de153417ed8f2e63e973c |
| SHA-256 cấu hình ứng viên | 1ff8b17649b2dbf58316120a1ed65b9cc105461c0a874be6aeba0ad66a5dc974 |
| Cụm dev | chunk:edge_empty (3), dedupe:edge_order (3), moving_average:edge_window (3) |
| Dự đoán Δpass | 15 pp |
| Dự đoán Δtoken | 8 % |
| Cùng đạt / cải thiện b / hồi quy c / cùng trượt | 17 / 10 / 3 / 10 |
| Hồi quy protected | 1 |
| Δpass | 17,50 pp |
| McNemar exact p | 0,0923 |
| Khoảng tin cậy 90 % | 2,50 đến 32,50 pp |
| Δtoken | 11,00 % |
| Quyết định | REJECT |
| Rollback | v0, smoke 3/3 |
<!-- /tables:auto -->

## Lập luận

| Mục | Phân tích |
|---|---|
| Mỗi câu thêm vào dựa trên bằng chứng dev nào (task_id, bạn thấy gì) | Hai câu thêm vào cuối `system_prompt.md` dựa trực tiếp trên trace `v0-dev` (v0 đạt 9/20, qua test công khai nhưng trượt evaluator ở cùng điều kiện biên) và `issue.md` của hai cụm dev: (1) Câu về từ chối đầu vào rỗng, `size`/`window <= 0`, và `window > len(items)` căn cứ vào cụm `chunk:edge_empty` (`dev-chunk-50ce085b3a`, `dev-chunk-5a0b7d48d0`, `dev-chunk-f227677edf`) và cụm `moving_average:edge_window` (`dev-moving-average-67f4d2b7bd`, `dev-moving-average-e03ee8f35c`, `dev-moving-average-fb26dc304b`), nơi `issue.md` yêu cầu từ chối input rỗng và tham số không dương/quá độ dài; (2) Câu giữ phần dư cuối khi chia batch căn cứ vào `issue.md` của các tác vụ `chunk` nói trên ("keep the final partial batch"). |
| Quyết định là gì, mỗi lý do ứng với ngưỡng nào | Quyết định là **`REJECT`** (`exit_code: 1`), giữ `ACTIVE` ở `v0`. Dù tăng ròng `b - c = 7 >= min_net_gain (4)`, `critical = 0 <= max_critical (0)`, `Δtoken = 11,00% <= max_token_increase_pct (20%)`, và `p = 0,0923` (`require_significance = false`, `alpha = 0,10`), ứng viên vi phạm 2 ngưỡng khóa trong `PREREG.json`: (1) `c = 3 > max_broken (2)` ("Số bài bị làm hỏng c = 3 vượt ngưỡng tối đa 2"); (2) `c_protected = 1 > max_protected_broken (0)` ("Số bài protected bị làm hỏng c_protected = 1 vượt ngưỡng 0"). |
| Δpass và Δtoken: dự đoán so với đo thật | **Δpass:** dự đoán `+15 pp`, đo thật `+17,50 pp` (v0 đạt 20/40, v1 đạt 27/40; chênh +2,50 pp vì ngoài 5 bài `chunk` được cải thiện còn có thêm cải thiện ở nhóm khác, nhưng bị trừ 3 bài hồi quy). **Δtoken:** dự đoán `+8%`, đo thật `+11,00%` (từ `466,55` lên `517,875` token/tác vụ; cao hơn 3 điểm % do các bài phát sinh thêm lượt sửa ở attempt 2–3). |
| Bài nào đổi đạt/trượt, thuộc nhóm lỗi nào. Nêu ít nhất một bài bị làm hỏng (c), nếu không có ghi c = 0 | Tổng 13 cặp đổi kết quả: **10 bài cải thiện (`b = 10`)** gồm `chunk` (5: `val-chunk-09ac7d7dec`, `val-chunk-0cb759c88b`, `val-chunk-3877a78313`, `val-chunk-89d0ae5397` [protected], `val-chunk-aca6163b3d`), `merge_config` (1: `val-merge-config-ab1d9cd77f`), `normalize_name` (1: `val-normalize-name-9e8f1ddaab`), `paginate` (1: `val-paginate-2f5a39369a`), `parse_ts` (1: `val-parse-ts-8ddd7cdd5c`), `round_money` (1: `val-round-money-a9c0827bec`). **3 bài bị làm hỏng (`c = 3`)** gồm `paginate` (1: `val-paginate-5fb5a41903`) và `parse_ts` (2: `val-parse-ts-72cdfc2e4b` [protected, gây `c_protected = 1`], `val-parse-ts-dec8951ad8`). Việc bổ sung quy tắc cho batching/window đã làm thay đổi phản hồi ở một số tác vụ ngoài nhóm mục tiêu (`paginate`, `parse_ts`), dẫn tới hồi quy trên bài vốn đã đạt ở `v0`. |
| Val còn hạn chế gì (ít mẫu, thiên lệch khi chọn ứng viên) | (1) **Cỡ mẫu nhỏ (`n = 40`):** khoảng tin cậy bootstrap 90% cho Δpass rất rộng (`2,50` đến `32,50 pp`), `p = 0,0923` sát ngưỡng 0,10 nên độ bất định lớn; (2) **Thiên lệch chọn ứng viên (winner's curse / overfitting val):** nếu sửa rồi chạy lại nhiều lần trên cùng tập `val`, `val` không còn là bằng chứng độc lập; (3) **Giới hạn của mode `mock`:** phản hồi tất định theo hash/từ khóa, không phản ánh biến thiên sinh mã của model thật ở mode `live`. |
| Held-out so với val, chưa có thì ghi CHƯA ĐO | **CHƯA ĐO** (tập held-out do giảng viên đo sau khi `freeze` trên cả `v0` và ứng viên `v1` đã khóa, bất kể `ACTIVE` là bản nào). |
| Bước tiếp theo và cách kiểm chứng | Vì quyết định là **`REJECT`**, giữ `ACTIVE` ở `v0` và không phát hành `v1`. Bước tiếp theo (trên bản sao workspace mới sau CP2): (1) Thu hẹp chỉ dẫn/skill riêng cho từng họ lỗi (`skills/chunk_and_window.md`) hoặc nêu rõ phạm vi áp dụng để không ảnh hưởng `paginate` và `parse_ts`; (2) Khóa ứng viên mới và đo lại theo cặp trên `val` để xác minh `c <= 2` và `c_protected = 0`; (3) Nếu tiếp tục tối ưu nhiều ứng viên, kiểm tra chéo trên tập tách biệt như `val_b` và `drift` (theo hướng dẫn S2) trước khi kết luận. |
