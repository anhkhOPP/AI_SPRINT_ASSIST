# Checklist phân tích insight log work cuối ngày

Bot đọc file này khi chạy insight (18:00 T2-T6 / 12:30 T7).

## 1. Estimate
- **Vượt estimate** (`total_spent > estimate`): nêu task, vượt bao nhiêu giờ. **Đề nghị người đó làm việc với Tech Lead để estimate lại.**
- **Thiếu estimate** (`estimate` null/0): yêu cầu làm việc với Tech Lead để bổ sung estimate.

## 2. Deadline
- **Trễ deadline:** `due_date < hôm nay` mà chưa Done (`percent_done < 100`).
- **Sắp tới deadline:** `due_date` trong 1-2 ngày mà tiến độ thấp.

## 3. Trạng thái
- **Không khớp:** `percent_done=100` nhưng chưa Done, hoặc Done nhưng `percent_done < 100`.

## 4. Definition of Done (cấp User Story)
- CHỈ xét **User Story đã Done** (status = Done/Closed).
- US Done nhưng `additionalInfo` trống → thiếu evidence nghiệm thu → đề nghị bổ sung trước khi đóng.
- KHÔNG xét evidence ở cấp task lẻ.

## 5. Daily vs Logwork
- Đối chiếu cam kết daily ("hôm nay làm X") với task thực tế đã log → nêu nếu lệch rõ.

## 6. WIP
- **Aging:** task in-progress mà `percent_done` không đổi nhiều ngày → nhắc nhúc nhích / tách nhỏ.
- **Quá tải:** 1 người > ngưỡng task in-progress → cảnh báo context-switching.

## 7. Khác
- Log vào task khác sprint hiện tại.
- Tổng giờ ngày bất thường (>12h hoặc quá thấp).
- Task urgent chưa tiến triển.
- **KHÔNG** cảnh báo "activity lệch" (Document/Meeting) — Tech Lead/QA làm nhiều tài liệu là bình thường.

## 8. Tiến độ sprint (burndown)
- Tỉ lệ Done/tổng, so với tiến độ lý tưởng theo ngày còn lại.
- Kết luận: Ahead / On-track / Behind + số task cần done/ngày.
- Cảnh báo khi **sát Sprint Review** mà còn nhiều task chưa done.
