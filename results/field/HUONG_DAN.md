# Thử nghiệm thực tế 1–2 tuần: hướng dẫn

Mục tiêu: chạy thiết bị có Bloom (k tự động) làm DNS cho cả nhà trong 1–2 tuần, rồi thống kê hiệu năng trên lưu lượng thật.

Thiết bị **không ghi tên miền, địa chỉ IP hay MAC**. Nó chỉ lưu số đếm và tổng thời gian theo từng giờ. Script lấy dữ liệu cũng loại bỏ IP, MAC và danh sách tên miền tùy chỉnh trước khi ghi ra file.

## 1. Chuẩn bị (một lần)

1. **Nạp firmware đo** (bản có Bloom và tính năng ghi số liệu theo giờ):
   ```
   pio run -e c3_bench -t upload
   ```
   Danh sách chặn đã có trên thiết bị vẫn được giữ, vì nạp firmware không xoá LittleFS.
2. **Kiểm tra** bằng cách mở `http://<ip-thiết-bị>/field.json` trên trình duyệt. Kết quả phải là JSON có trường `"hours"`.
3. **Tắt tự cập nhật danh sách chặn** trong thời gian thử: trên dashboard, xoá URL cập nhật. Như vậy danh sách và *k* giữ nguyên suốt đợt thử. Nếu vẫn để bật, báo cáo sẽ ghi nhận số tên miền thay đổi theo từng giờ.
4. **Cho cả nhà dùng thiết bị làm DNS.** Trên router, trong phần cấu hình DHCP, đặt DNS server là IP của thiết bị. Nên gán IP cố định cho thiết bị (DHCP reservation).
5. **Chặn các đường vòng qua thiết bị:**
   - Tắt quảng bá DNS IPv6 (RDNSS/DHCPv6) trên router.
   - Tắt "DNS bảo mật"/DoH trên trình duyệt hoặc trên router, nếu có.
6. **Báo cho mọi người trong nhà** rằng đang thử bộ chặn quảng cáo. Nếu trang nào bị chặn nhầm, dashboard có nút tạm dừng chặn.
7. Đặt thiết bị gần router và cắm nguồn ổn định.

## 2. Hằng ngày (khoảng 1 phút)

Chạy trên máy tính cùng mạng:
```
python tools/field_pull.py --host <ip-thiết-bị>
```
Mỗi lần chạy lưu một file vào `results/field/raw/`. Thiết bị giữ 72 giờ gần nhất, nên quên 1–2 ngày không mất số liệu.

Script sẽ cảnh báo nếu:
- **thiết bị đã khởi động lại** từ lần lấy trước: các giờ trước lúc khởi động lại mà chưa lấy về sẽ bị mất;
- **đã hơn 70 giờ chưa lấy**: những giờ cũ nhất đã bị ghi đè.

Lưu ý: **không gọi `/bench/reset`** trong thời gian thử, vì lệnh này xoá histogram độ trễ đã tích luỹ.

## 3. Cuối đợt

```
python tools/field_report.py
```

Kết quả nằm trong `results/field/`:

| File | Nội dung |
|---|---|
| `summary.md` | Các con số cho báo cáo: lưu lượng, tỉ lệ chặn, nhánh tra cứu, FP thực tế, so sánh có và không có Bloom, heap, số lần khởi động lại, độ trễ |
| `daily.csv` | Thống kê từng ngày |
| `hourly.csv` | Thống kê từng giờ |
| `hour_of_day.csv` | Lưu lượng trung bình theo giờ trong ngày (giờ cao điểm) |
| `latency.csv` | Phân vị độ trễ theo từng nhánh trên lưu lượng thật |

## So sánh có và không có Bloom trên cùng lưu lượng

Thiết bị chạy bản có Bloom suốt đợt thử, nhưng đồng thời giả lập cache của bản không Bloom. Bản không Bloom cache cả kết quả của tên miền sạch, nên cache của nó khác cache của bản có Bloom.

- `shadow_flash` là **số lần đọc flash chính xác** mà bản không Bloom sẽ phải làm trên đúng lưu lượng đó.
- Thời gian tra của bản không Bloom được ước tính bằng: thời gian tra đo được + (`shadow_flash` − số lần đọc flash thực tế) × thời gian một lần đọc flash. Thời gian một lần đọc flash là trung bình đo trên chính thiết bị.
