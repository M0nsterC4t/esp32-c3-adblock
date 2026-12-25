# Bộ lọc Bloom làm lớp tiền lọc cho DNS sinkhole trên ESP32-C3: lựa chọn tham số và đánh giá thực nghiệm

## Tóm tắt

Thiết bị chặn quảng cáo ESP32-C3 lưu danh sách chặn dưới dạng bảng băm 40 bit đã sắp xếp trên flash (LittleFS). Mỗi lần tra một tên miền không có trong danh sách phải đọc flash, tốn khoảng 1 ms. Hơn 99% truy vấn DNS thông thường là tên miền "sạch", nên chi phí này lặp lại ở gần như mọi truy vấn. Báo cáo đề xuất đặt thêm một bộ lọc Bloom 64 KiB trong RAM trước bảng tra trên flash. Bộ lọc dùng băm kép (double hashing) dựa trên splitmix64, và số hàm băm *k* được chọn tự động bằng công thức tối ưu cổ điển.

Thực nghiệm dùng một danh sách chặn 148.351 tên miền, đo trên thiết bị thật (5 lần lặp cho mỗi cấu hình) và trên mô phỏng bit-chính-xác với khoảng một triệu tên miền thật (Tranco).

- **Thông lượng:** lớp Bloom tăng số lần tra tên miền sạch từ 989 lên 5.249 lần/s (×5,3).
- **Độ trễ:** thời gian tra trung bình của một truy vấn DNS sạch giảm từ 1.226 µs xuống 238 µs.
- **Đọc flash:** 81% số lần đọc flash được loại bỏ.
- **Không có âm tính giả:** 148.351/148.351 tên miền trong danh sách đều được nhận ra ở mọi cấu hình.
- **Chi phí:** khoảng 70 KB RAM heap.
- **Tỉ lệ dương tính giả (FP) đo trên thiết bị** khớp lý thuyết và mô phỏng ở cả sáu giá trị *k* đã thử (1, 2, 3, 4, 5, 10). Giá trị mô phỏng luôn nằm trong khoảng tin cậy 95% của số đo.
- **Mô hình chi phí** dự đoán thông lượng với sai lệch hệ thống ổn định 3–4%.
- **Lựa chọn tham số:** *k* = 2 cho FP thấp nhất (18,6%) với ít thao tác nhất. *m* = 64 KiB là kích thước lũy thừa của 2 lớn nhất còn vừa bộ nhớ heap liền khối.
- **Nút thắt cổ chai chuyển sang chỗ khác:** sau cải tiến, tra danh sách chỉ còn khoảng 3% thời gian xử lý một truy vấn được phép, so với khoảng 15% trước đó. Phần lớn thời gian còn lại là chờ upstream.

Báo cáo cũng so sánh ESP32-C3 với các giải pháp chặn quảng cáo khác (Pi-hole, AdGuard Home, DNS đám mây, tiện ích trình duyệt). Kết luận: thiết bị phù hợp làm bộ chặn tối giản, chi phí thấp. Bloom filter khắc phục điểm yếu về hiệu năng tra cứu, nhưng không thay đổi các giới hạn về tính năng.

---

## 1. Giới thiệu

### 1.1. Bài toán

Thiết bị hoạt động như một DNS server cục bộ. Với mỗi truy vấn, firmware kiểm tra tên miền và mọi hậu tố của nó đến mức 2 nhãn. Ví dụ, với `a.b.example.com` thiết bị kiểm tra `a.b.example.com`, `b.example.com` và `example.com`. Nếu một trong các tên này nằm trong danh sách chặn, thiết bị trả về địa chỉ sinkhole; nếu không, truy vấn được chuyển tiếp lên upstream.

Danh sách chặn dài hàng trăm nghìn mục nên không vừa RAM của ESP32-C3 (400 KB SRAM, khoảng 125 KB heap trống khi chạy; xem mục 2.1). Vì vậy danh sách được lưu trên flash dưới dạng mảng băm FNV-1a 40 bit đã sắp xếp, và tra cứu bằng một chỉ mục cấp 1 kết hợp tìm kiếm nhị phân. Mỗi lần tra trên flash mất khoảng 973 µs (trung vị).

Tên miền sạch là trường hợp tốn kém nhất: mỗi hậu tố đều phải đọc flash mà không tìm thấy gì. Đây cũng là trường hợp phổ biến nhất trong lưu lượng thực tế.

### 1.2. Đóng góp

1. Một lớp tiền lọc Bloom 64 KiB trong RAM. Bộ lọc trả lời "chắc chắn không có" mà không cần đọc flash, và chọn *k* tự động theo kích thước danh sách.
2. Bộ công cụ đo trên thiết bị: bộ đếm chu kỳ CPU, histogram log-tuyến tính theo từng nhánh tra cứu, và các endpoint `/bench/*`. Kèm theo là các script tái lập trên máy tính.
3. Đánh giá tham số *k* và *m* bằng ba nguồn độc lập: lý thuyết, mô phỏng bit-chính-xác và đo trên phần cứng. Có khoảng tin cậy và kiểm định ý nghĩa thống kê.
4. Một mô hình chi phí đơn giản dự đoán được thông lượng đo thực.

---

## 2. Bối cảnh

### 2.1. Cấu hình phần cứng ESP32-C3

**Bảng 0.** Cấu hình phần cứng theo datasheet [5] và tài nguyên đo được khi chạy firmware.

| Thành phần | Thông số | Ghi chú cho bài toán chặn quảng cáo |
|---|---|---|
| CPU | 1 nhân RISC-V 32 bit, tối đa 160 MHz [5] | Đơn nhân: WiFi stack, máy chủ web và DNS dùng chung một CPU. Firmware chạy ở 160 MHz (ghi lại trong mọi lần đo). |
| SRAM | 400 KB (16 KB dành cho cache), cộng 8 KB SRAM trong RTC; không có PSRAM [5] | Đo được: ~125 KB heap trống khi chạy, khối liền lớn nhất ~106–115 KB |
| ROM | 384 KB [5] | Chứa bootloader và thư viện hệ thống |
| Flash | 4 MB trên các mạch phổ biến | Bảng phân vùng: 2 khe firmware OTA × 1,31 MB và LittleFS 1,31 MB cho danh sách chặn (~250k tên miền với băm 5 byte) |
| Kết nối | WiFi 802.11 b/g/n 2,4 GHz, Bluetooth LE 5 [5]; không có cổng Ethernet | Mọi truy vấn DNS đi qua WiFi |
| Nguồn | USB-C 5 V | Dòng thu WiFi khoảng 84 mA [6], tức khoảng 0,3–0,45 W khi WiFi luôn bật (ước tính, chưa đo). Cấp nguồn được từ cổng USB của router. |
| Giá mạch | khoảng 2–5 USD | README của project ghi ~2 USD cho mạch C3 SuperMini; Tom's Hardware ghi ~5 USD cho thiết bị hoàn chỉnh [18] |

Ghi chú về số đo công suất: datasheet [5] (mục 5.6) có bảng dòng tiêu thụ chính thức theo từng chế độ RF, nhưng nhóm chưa kiểm chứng trực tiếp với bản PDF. Con số 84 mA lấy từ một bản sao của bảng đó do bên thứ ba đăng lại [6]. Công suất ước tính = dòng × điện áp (3,3 V ở chip, 5 V ở cổng USB).

**Ràng buộc chính là RAM, không phải tốc độ CPU hay dung lượng flash.**

- Danh sách 148k tên miền dạng chuỗi cần khoảng 2,5 MB, gấp khoảng 20 lần heap trống. Vì vậy project lưu băm 40 bit trên flash.
- Hệ quả là mỗi lần tra phải đọc flash, tốn khoảng 1 ms.
- Bộ lọc Bloom [1] trong báo cáo này dùng một phần RAM còn trống để tránh phần lớn các lượt đọc flash đó. Đây là một ứng dụng điển hình của Bloom filter: dùng một cấu trúc nhỏ trong bộ nhớ nhanh để tránh truy cập tốn kém vào bộ nhớ chậm [1][3].

### 2.2. So sánh với các giải pháp chặn quảng cáo khác

**Bảng 0b.** Các giải pháp chặn quảng cáo phổ biến cho mạng gia đình. Giá và công suất lấy từ nguồn trích dẫn, làm tròn. Giá có thể đã thay đổi.

| Giải pháp | Phần cứng | Chi phí | Công suất | Phạm vi chặn | Dung lượng danh sách | Tính năng nổi bật |
|---|---|---|---|---|---|---|
| **ESP32-C3 adblock (project này)** | Mạch ESP32-C3, không PSRAM | ~2–5 USD [18] | ~0,3–0,45 W (ước tính, [6]) | Mọi thiết bị trỏ DNS vào nó | ~250k tên miền với phân vùng hiện tại; báo chí ghi nhận tới 537k [18][19] | Không cần hệ điều hành, khởi động trong vài giây, cắm thẳng vào cổng USB của router, OTA, dashboard web |
| ESP32_AdBlocker: lưu danh sách chuỗi trong PSRAM [16] | ESP32-S3 có 8 MB PSRAM, hoặc ESP32 có 4 MB PSRAM | ~8 USD (theo README của project này) | tương đương ESP32 | Mọi thiết bị | Giới hạn bởi PSRAM; bản 4 MB PSRAM có thể phải cắt bớt danh sách [16] | Tra cứu dưới 50 µs (S3) hoặc dưới 100 µs (ESP32) theo tác giả công bố [16]; tải danh sách hằng ngày |
| Pi-hole / AdGuard Home trên Raspberry Pi Zero 2 W | 4 nhân Cortex-A53, 512 MB RAM, thẻ SD | 15 USD cho mạch [12], cộng thẻ SD và nguồn; không bị tăng giá trong năm 2026 [15] | ~0,6 W khi rảnh, ~2,3–2,5 W khi tải đầy [13] | Mọi thiết bị | Hàng triệu tên miền | Pi-hole yêu cầu tối thiểu 512 MB RAM, 2 GB lưu trữ [7]; DHCP, regex, log truy vấn [8]; AdGuard Home có DoH/DoT, DHCP tích hợp [9] |
| Pi-hole / AdGuard Home trên Raspberry Pi 4/5 | 1–16 GB RAM | Từ ~35–60 USD (giá ban đầu); tăng nhiều đợt trong 2026 do thiếu RAM [15] | Pi 4: ~2,6 W khi rảnh, ~6,2 W khi tải nặng [14] | Mọi thiết bị | Hàng triệu | Như trên, chịu tải lớn hơn |
| AdGuard Home trên router OpenWrt | Router tương thích | Tận dụng router sẵn có | Không phát sinh thêm | Mọi thiết bị | Tùy RAM router | Cần tối thiểu ~50 MB RAM trống; router yếu có thể không chạy được [10] |
| DNS chặn quảng cáo trên đám mây (ví dụ NextDNS) | Không cần phần cứng | Miễn phí 300.000 truy vấn/tháng; vượt hạn mức thì ngừng lọc cho tới tháng sau [11] | 0 | Thiết bị được cấu hình | Nhà cung cấp quản lý | DoH/DoT, hoạt động cả ngoài mạng nhà; nhà cung cấp thấy mọi truy vấn |
| Tiện ích trình duyệt (ví dụ uBlock Origin) | Không | Miễn phí | 0 | Chỉ trình duyệt đã cài | Rất lớn, có cả bộ lọc giao diện | Ẩn được phần tử trong trang; không bảo vệ được ứng dụng trên TV thông minh hay thiết bị IoT, nơi thường không cài được trình chặn [17] |

Để so sánh, một hộ gia đình với khoảng 10.000 truy vấn DNS mỗi ngày sẽ dùng khoảng 300.000 truy vấn mỗi tháng, tức gần hết hạn mức miễn phí của NextDNS [11]. Con số 10.000 là giả định minh hoạ, không phải số đo. Các giải pháp tự vận hành (ESP32, Pi-hole) không có hạn mức này.

**Ưu điểm của ESP32-C3 so với các giải pháp trên:**

1. **Chi phí và điện năng thấp nhất** trong nhóm giải pháp phần cứng.
   - Mạch rẻ hơn Pi Zero 2 W khoảng 3–7 lần, chưa tính thẻ SD [12].
   - Công suất ước tính thấp hơn Pi Zero 2 W khi rảnh (khoảng 0,6 W [13]) và thấp hơn Pi 4 khoảng 6–9 lần (khoảng 2,6 W [14]).
   - Không chịu ảnh hưởng của đợt tăng giá do thiếu RAM năm 2026 [15].
2. **Không có hệ điều hành và thẻ SD.** Không cần cập nhật bản vá hệ điều hành, không lo hỏng thẻ SD khi mất điện đột ngột, khởi động lại chỉ mất vài giây.
3. **Bề mặt tấn công nhỏ.** Firmware chỉ chạy một số dịch vụ cố định (DNS, HTTP dashboard có xác thực, OTA có mật khẩu).
4. **Truy vấn DNS ở lại trong mạng nhà** cho đến khi chuyển tiếp lên upstream. Với dịch vụ DNS đám mây, nhà cung cấp thấy toàn bộ lịch sử truy vấn và có hạn mức sử dụng [11].
5. **Bảo vệ được thiết bị không cài được trình chặn**, như TV thông minh và thiết bị IoT [17]. Đây là ưu điểm chung của mọi giải pháp chặn ở tầng DNS so với tiện ích trình duyệt.
6. **Dùng flash hiệu quả, không cần PSRAM.** Băm 40 bit chiếm 5 byte mỗi tên miền, so với khoảng 17 byte khi lưu chuỗi. Xác suất trùng băm gần như bằng 0 ở 141k tên miền và khoảng 1 cặp ở 537k. Trong khi đó, ESP32_AdBlocker cần 8 MB PSRAM để chứa một danh sách cỡ hiện nay [16].

**Nhược điểm và giới hạn:**

1. **Không có cache câu trả lời DNS, và xử lý tuần tự.** Thiết bị chờ upstream trả lời xong mới xử lý truy vấn tiếp theo. Năng lực phục vụ bị chặn trên bởi độ trễ mạng tới upstream, chứ không phải bởi tốc độ tra danh sách.
2. **Chỉ trả lời DNS qua IPv4, không có DoH/DoT.** AdGuard Home và NextDNS đều có [9][11]. Truy vấn từ máy khách tới thiết bị và từ thiết bị lên upstream đều là văn bản rõ.
3. **Dashboard dùng HTTP thường với Basic Auth**, chỉ an toàn trong phạm vi mạng LAN tin cậy.
4. **Không có regex hay wildcard, không có log truy vấn lâu dài, không có DHCP.** Pi-hole có đủ cả ba [8]. Thiết bị chỉ so khớp chính xác tên miền và các hậu tố của nó.
5. **Dung lượng danh sách giới hạn ở khoảng 250k tên miền** với bảng phân vùng hiện tại, ít hơn nhiều so với Pi-hole.
6. **Chỉ kết nối qua WiFi 2,4 GHz**, nên chịu nhiễu và mất gói. Trong thực nghiệm, khoảng 2,6% truy vấn bị mất do đường WiFi, ở cả hai bản firmware.
7. **Xác suất trùng băm khác 0.** Một tên miền sạch có thể bị chặn nhầm nếu băm 40 bit của nó trùng với một tên miền trong danh sách. Xác suất rất nhỏ ở cỡ danh sách hiện tại.
8. **Giới hạn chung của chặn ở tầng DNS:** không chặn được quảng cáo phục vụ từ cùng tên miền với nội dung, chẳng hạn quảng cáo chèn phía máy chủ trong video. Tiện ích trình duyệt xử lý được một phần trường hợp này nhờ bộ lọc giao diện [17].

**Định vị.** ESP32-C3 adblock không thay thế được Pi-hole hay AdGuard Home về tính năng. Nó phù hợp làm **bộ chặn tối giản, gần như không cần bảo trì** cho mạng gia đình, hoặc làm **DNS dự phòng** cho một Pi-hole chính. Bloom filter giải quyết điểm yếu về hiệu năng tra cứu do thiếu RAM gây ra, nhưng không thay đổi các giới hạn về tính năng nêu trên.

### 2.3. Hiện trạng project

**Đã có** (nhánh `main`, commit `e3bd0be`):

- DNS sinkhole với danh sách lưu dạng băm 40 bit đã sắp xếp trên flash, tìm kiếm qua chỉ mục cấp 1 và tìm kiếm nhị phân.
- Danh sách chặn tùy chỉnh và cache quyết định chặn 256 mục.
- Dashboard web: thống kê theo từng máy khách, chặn máy khách, thêm tên miền tùy chỉnh. Các thao tác thay đổi trạng thái yêu cầu Basic Auth và header chống CSRF.
- Cập nhật OTA cả firmware và danh sách chặn, tải danh sách định kỳ. Danh sách mới chỉ thay thế danh sách cũ sau khi kiểm tra hợp lệ.
- Cổng cấu hình WiFi (captive portal), mDNS (`c3adblock.local`), chọn upstream DNS.
- Biên dịch được cho ESP32-C3 (mục tiêu chính), ESP32 thường và ESP8266. Có vỏ hộp thiết kế tham số.

**Đóng góp của báo cáo này** (nhánh `bloom-prefilter`, chưa hợp nhất vào `main`):

- Lớp tiền lọc Bloom tách thành module riêng (`src/bloom.*`), với *k* tự động.
- Bộ công cụ đo trên thiết bị (`-DBENCH`, `src/bench.*`, các endpoint `/bench/*`) và các script phân tích.

**Chưa có:**

- Cache câu trả lời DNS và chuyển tiếp không chặn (non-blocking forwarding).
- Định dạng lưu trữ nhỏ hơn: hậu tố 3 byte, chứa thêm khoảng 40% tên miền mỗi MB.
- Vai trò DHCP server để thiết bị tự quảng bá mình làm DNS.
- Trình cài đặt firmware qua trình duyệt (đã có trong `docs/`, cần lưu trữ trên web).

---

## 3. Thiết kế

### 3.1. Thứ tự các lớp tra cứu

```
truy vấn → danh sách tùy chỉnh → cache (256 mục) → Bloom (RAM) → bảng băm trên flash
                                                    │
                                                    └─ "không có" → cho qua, không đọc flash
```

Bloom chỉ được hỏi khi cache không có câu trả lời. Kết quả âm của Bloom (`bloom_neg`) không ghi vào cache vì đã đủ rẻ. Bộ lọc được dựng một lần khi khởi động và mỗi khi danh sách thay đổi. Quá trình dựng đọc tuần tự toàn bộ file băm, mất 388 ms với *k* = 2.

### 3.2. Hàm băm

Đầu vào là băm FNV-1a 40 bit sẵn có của tên miền. Một bước trộn splitmix64 sinh ra hai giá trị 32 bit *a* và *b*; *b* được ép thành số lẻ. Bit thứ *i* là

$$ \text{bit}_i = (a + i \cdot b) \bmod m, \quad i = 0, \dots, k-1 $$

(double hashing của Kirsch–Mitzenmacher [2]). Hai tác giả chứng minh rằng sinh *k* vị trí từ hai giá trị băm như vậy không làm tăng FP tiệm cận so với dùng *k* hàm băm độc lập. Vì *m* là lũy thừa của 2 và *b* lẻ, *k* vị trí luôn khác nhau khi *k* ≤ *m*. Phép mod được thay bằng phép AND.

### 3.3. Chọn tham số

Với *n* phần tử, *m* bit và *k* hàm băm, tỉ lệ dương tính giả lý thuyết là

$$ \text{FP}(k) = \left(1 - e^{-kn/m}\right)^k , \qquad k_\text{opt} = \frac{m}{n}\ln 2 . $$

Công thức này là kết quả kinh điển của Bloom filter [1][3].

Firmware tính $k = \text{round}(k_\text{opt})$ rồi kẹp vào khoảng [1, 8]. Có thể ép *k* cố định khi biên dịch bằng `-DBLOOM_K=<k>`. Cách này chỉ dùng cho thực nghiệm.

Với danh sách thử nghiệm (*n* = 148.351, *m* = 2¹⁹ bit = 64 KiB), ta có *m/n* = 3,53 bit/tên miền và $k_\text{opt}$ = 2,45, nên firmware chọn **k = 2**.

---

## 4. Phương pháp thực nghiệm

### 4.1. Phần cứng và firmware

- **Phần cứng:** ESP32-C3 chạy ở 160 MHz, firmware Arduino/PlatformIO. Thiết bị kết nối WiFi; `WiFi.setSleep(false)` để tắt chế độ tiết kiệm điện.
- **Hai biến thể firmware, chỉ khác nhau ở lớp Bloom** (cùng commit gốc `e3bd0be`):
  - **A (không Bloom):** `c3_bench_nobloom`, biên dịch với `-DBLOOM_BITS=0`.
  - **B (có Bloom):** `c3_bench`, *k* tự động (= 2). Các biến thể B_k1, B_k3, B_k4, B_k5 và B_k10 ép *k* bằng `-DBLOOM_K`.
- **Đo thời gian:** bộ đếm chu kỳ CPU (`ESP.getCycleCount()`), độ phân giải 6,25 ns. Kết quả gom vào histogram log-tuyến tính: 8 ô con cho mỗi bậc lũy thừa 2, sai số lượng tử khoảng ±6%. Chế độ đo (`-DBENCH`) chỉ thêm vài lệnh đọc bộ đếm vào đường tra cứu.

### 4.2. Dữ liệu

| Tập dữ liệu | Nội dung | Nguồn |
|---|---|---|
| Danh sách chặn | 148.351 tên miền, file băm 741.755 B | StevenBlack hosts [20] + Hagezi light [21] |
| `blocked.txt` | 2.000 tên miền lấy mẫu từ danh sách chặn | seed 42 |
| `clean.txt` | 2.000 tên miền phổ biến nhất của Tranco không nằm trong danh sách | Tranco top-1M [4] |
| Tranco đầy đủ (chỉ dùng cho mô phỏng) | 992.597 băm duy nhất sinh từ ~1M tên miền và các hậu tố của chúng | Tranco top-1M |

### 4.3. Các phép đo

| Mã | Phép đo | Mục đích |
|---|---|---|
| **S-neg** | `/bench/run?mode=neg&n=20000&seed=1..5`: băm ngẫu nhiên (xorshift64), gần như chắc chắn không có trong danh sách | FP và thông lượng của trường hợp xấu nhất (tên miền sạch, cache không có) |
| **S-pos** | `mode=pos`: lấy mẫu từ chính danh sách | Kiểm tra Bloom không làm chậm trường hợp bị chặn |
| **ALLPOS** | `mode=allpos`: duyệt toàn bộ 148.351 băm | Chứng minh không có âm tính giả (FN = 0) |
| **DNS** | Gửi tuần tự truy vấn UDP thật từ máy tính qua WiFi với `clean.txt` và `blocked.txt` | Hiệu quả đầu-cuối trong luồng xử lý DNS thật |
| **SIM** | `tools/bloom_analysis.py`: bản numpy của firmware, kiểm tra trùng khớp từng bit với `bloom_sim` khi khởi động | Quét *k* từ 1 đến 12, *m* từ 4 đến 256 KiB, *n* từ 25k đến 370k; FP trên Tranco |

Mỗi cấu hình trên thiết bị chạy **5 lần lặp** với seed cố định từ 1 đến 5. Bảng báo cáo trung vị của 5 lần chạy. Bộ đếm và cache được xoá (`/bench/reset`) trước mỗi lần chạy.

Thứ tự đo là A → B (k = 2) → k = 3 → k = 5 → k = 1 → k = 4 → k = 10 → **B lặp lại → A lặp lại**. Hai lượt lặp lại ở cuối là lượt đối chứng, dùng để phát hiện kết quả trôi theo thời gian (nhiệt độ, phân mảnh heap, mạng).

### 4.4. Thống kê

- **Khoảng tin cậy của FP:** dùng khoảng Wilson 95%, gộp 5 lần chạy thành 100.000 phép thử cho mỗi cấu hình.
- **So sánh hai cấu hình trên thiết bị:** kiểm định z cho hai tỉ lệ. Các phép thử độc lập vì mỗi cấu hình là một bộ lọc riêng.
- **So sánh hai giá trị *k* trên mô phỏng:** kiểm định McNemar ghép cặp, vì cả hai bộ lọc được hỏi cùng một tập tên miền.
- **FP trên Tranco** tính theo **băm duy nhất**. Một số hậu tố như `co.uk` hay `com.br` xuất hiện hàng nghìn lần, nên tính theo từng lượt tra sẽ có các phép thử không độc lập. Tỉ lệ tính theo lượt tra được báo cáo riêng như một tham khảo.

### 4.5. Mô hình chi phí

Thời gian tra một tên miền sạch:

$$ T(k) = t_\text{bloom}(k) + \text{FP}(k)\cdot t_\text{flash} $$

Các hằng số được hiệu chỉnh trên thiết bị:

- $t_\text{flash}$ = 981,7 µs: trung bình nhánh `flash_miss`.
- $t_\text{bloom}(k) \approx 0{,}633 + 0{,}046\,k$ µs: hồi quy trên nhánh `bloom_neg`.

Thông lượng dự đoán là $1/T(k)$.

---

## 5. Kết quả

### 5.1. So sánh A/B trên thiết bị (*k* = 2)

**Bảng 1.** Trung vị của 5 lần chạy, danh sách 148.351 tên miền.

| Chỉ số | A: không Bloom | B: Bloom *k* = 2 | Thay đổi |
|---|---|---|---|
| **Tra tổng hợp, băm ngẫu nhiên (S-neg)** | | | |
| Thông lượng | 989 lần/s | **5.270 lần/s** | ×5,3 |
| Tỉ lệ lượt phải đọc flash | 100% | 18,5% | −81,5 điểm % |
| Nhánh Bloom âm, trung vị | — | 0,73 µs | |
| Nhánh đọc flash, trung vị | 973 µs | 973 µs | không đổi |
| **Tra tổng hợp, tên miền bị chặn (S-pos)** | | | |
| Thông lượng | 1.016 lần/s | 1.015 lần/s | không đổi |
| **Truy vấn DNS sạch (2.000 tên miền × 5)** | | | |
| Thời gian tra, trung bình | 1.226 µs | **238 µs** | −81% |
| Thời gian tra, trung vị | 1.178 µs | **36,8 µs** | −97% |
| Số lần đọc flash | 2.073 | 350 | −83% |
| Xử lý toàn bộ truy vấn được phép, trung vị | 6,96 ms | 5,53 ms | −21% |
| **Truy vấn DNS bị chặn (2.000 tên miền × 5)** | | | |
| Thời gian tra, trung bình | 1.148 µs | 1.155 µs | không đổi |
| **Tài nguyên** | | | |
| Heap trống | 125.576 B | 55.620 B | −69,96 KB |
| Khối heap liền lớn nhất | 106.484 B | 38.900 B | |
| Thời gian dựng Bloom | — | 388 ms | |

![Hình 1. So sánh A/B theo nhánh tra cứu](figures/ab_lookup.svg)

*Hình 1. Thời gian theo từng nhánh tra cứu, A so với B.*

**Nhận xét.**

- **Nhánh bị chặn và nhánh đọc flash không đổi.** Trường hợp bị chặn vẫn phải đọc flash để xác nhận. Bloom chỉ thêm khoảng 0,7 µs, tức khoảng 0,07% của một lượt đọc flash.
- **Lợi ích dồn vào trường hợp tên miền sạch.** Đây là trường hợp phổ biến nhất trong lưu lượng thật.
- **Thời gian khứ hồi phía máy khách (RTT) không đổi**, khoảng 100 ms trung vị ở cả hai bản, mất gói khoảng 2,6% ở cả hai. Thiết bị xử lý mọi truy vấn trong ≤ 33 ms, nên RTT do đường mạng WiFi quyết định chứ không phải do thiết bị. Vì vậy RTT **không** được dùng để đánh giá thuật toán.

### 5.2. FP theo số hàm băm *k*

**Bảng 2.** FP: thiết bị (100.000 phép thử mỗi cấu hình) so với mô phỏng và lý thuyết.

| *k* | Lý thuyết | Mô phỏng: băm ngẫu nhiên | Mô phỏng: Tranco (băm duy nhất) | Thiết bị | KTC 95% (Wilson) | Mô phỏng ∈ KTC |
|---|---|---|---|---|---|---|
| 1 | 24,65% | 24,69% | 24,62% | 24,50% | 24,23–24,77% | ✓ |
| **2** | **18,68%** | **18,69%** | **18,66%** | **18,61%** | 18,37–18,85% | ✓ |
| 3 | 18,73% | 18,84% | 18,77% | 18,72% | 18,48–18,97% | ✓ |
| 4 | 21,08% | 21,24% | 21,12% | 21,20% | 20,95–21,46% | ✓ |
| 5 | 24,86% | 24,99% | 24,85% | 25,05% | 24,79–25,32% | ✓ |
| 6 | 29,72% | 29,86% | 29,69% | — | | |
| 8 | 41,55% | 41,72% | 41,59% | — | | |
| 10 | 54,42% | 54,54% | 54,58% | 54,84% | 54,53–55,15% | ✓ |
| 12 | 66,42% | 66,21% | 66,32% | — | | |

![Hình 2. FP theo k](figures/fp_vs_k.svg)

*Hình 2. FP theo k: lý thuyết, mô phỏng và thiết bị (có khoảng tin cậy 95%).*

**Nhận xét.**

1. **Đường cong hình chữ U, cực tiểu ở *k* = 2–3**, đúng với $k_\text{opt}$ = 2,45.
   - *k* nhỏ: ít bit được đặt cho mỗi phần tử, nên mỗi lần kiểm tra yếu.
   - *k* lớn: bảng bit bị lấp đầy. Ở *k* = 10, 94% số bit đã là 1.
2. **Ba nguồn độc lập khớp nhau.**
   - Lý thuyết, mô phỏng và thiết bị lệch nhau dưới 0,4 điểm phần trăm.
   - Mô phỏng nằm trong khoảng tin cậy 95% của thiết bị ở **6/6** giá trị *k*.
   - Như vậy hàm băm splitmix64 trên tên miền thật không gây lệch so với giả định băm ngẫu nhiên đều.
3. **Tên miền thật cho kết quả như băm ngẫu nhiên.** FP trên Tranco (băm duy nhất) lệch lý thuyết dưới 0,1 điểm phần trăm.

### 5.3. Kiểm định giữa các giá trị *k*

| So sánh | Dữ liệu | FP | Thống kê | p |
|---|---|---|---|---|
| *k* = 2 và *k* = 3 | Thiết bị, 2 × 100.000 | 18,61% / 18,72% | z = −0,64 | 0,52 |
| *k* = 2 và *k* = 3 | Mô phỏng Tranco, 992.597 cặp (McNemar) | 18,66% / 18,77% | z = −2,81 | 0,005 |
| *k* = 2 và *k* = 4 | Mô phỏng Tranco, McNemar | 18,66% / 21,12% | z = −51,5 | < 10⁻¹⁰⁰ |
| *k* = 2 và *k* = 5 | Mô phỏng Tranco, McNemar | 18,66% / 24,85% | z = −118 | < 10⁻¹⁰⁰ |

- **Trên thiết bị, k = 2 và k = 3 không phân biệt được.** Mẫu ~10⁵ chưa đủ để phát hiện chênh lệch 0,1 điểm phần trăm.
- **Trên mô phỏng với ~10⁶ cặp, k = 2 tốt hơn k = 3 có ý nghĩa thống kê** (p = 0,005), nhưng hiệu ứng chỉ 0,11 điểm phần trăm và không có ý nghĩa thực tiễn.
- **k = 4 và k = 5 kém hơn rõ rệt.**

### 5.4. Mô hình chi phí và thông lượng

**Bảng 3.** Thông lượng tra băm ngẫu nhiên (S-neg): đo được và dự đoán.

| Cấu hình | Đo (trung vị ± độ lệch chuẩn) | Mô hình | Sai lệch |
|---|---|---|---|
| A (không Bloom) | 989 ± 1 | 1.019 | −2,9% |
| B, *k* = 1 | 3.994 ± 49 | 4.147 | −3,7% |
| **B, *k* = 2** | **5.249 ± 76** | **5.452** | −3,7% |
| B, *k* = 3 | 5.224 ± 59 | 5.417 | −3,6% |
| B, *k* = 4 | 4.609 ± 67 | 4.787 | −3,7% |
| B, *k* = 5 | 3.916 ± 60 | 4.051 | −3,3% |
| B, *k* = 10 | 1.798 ± 11 | 1.854 | −3,0% |

*(Thông lượng tính bằng số lần tra mỗi giây.)*

![Hình 3. Thông lượng theo k](figures/throughput_vs_k.svg)

*Hình 3. Thông lượng theo k: đo được so với mô hình.*

**Mô hình đúng về hình dạng và thứ hạng của các cấu hình.** Sai lệch luôn cùng dấu và gần như cố định (3–4%). Đây là chi phí vòng lặp đo không nằm trong mô hình: sinh số ngẫu nhiên, ghi histogram và `delay(1)` sau mỗi 20 ms để tránh watchdog. Chi phí này tương đương khoảng 7 µs mỗi lượt tra. Vì sai lệch có tính hệ thống chứ không ngẫu nhiên, mô hình dùng được để so sánh các cấu hình với nhau.

Mô hình cũng cho thấy **FP quyết định thông lượng**: $t_\text{bloom}$ chỉ khoảng 1 µs, trong khi mỗi FP tốn khoảng 982 µs. Tăng *k* thêm 1 chỉ tốn thêm 0,046 µs. Vì vậy tiêu chí chọn *k* thực chất là cực tiểu hoá FP, và chi phí tính băm không đáng kể.

### 5.5. Tính đúng đắn: không có âm tính giả

**Bảng 4.** Phép đo ALLPOS: duyệt toàn bộ danh sách trên thiết bị.

| Cấu hình | Số băm kiểm tra | Bloom bỏ sót | Bảng tra trên flash bỏ sót | Thời gian |
|---|---|---|---|---|
| A | 148.351 | — | 0 | 19,8 s |
| B, *k* = 1 | 148.351 | 0 | 0 | 20,0 s |
| B, *k* = 2 | 148.351 | 0 | 0 | 19,9 s |
| B, *k* = 4 | 148.351 | 0 | 0 | 20,0 s |
| B, *k* = 10 | 148.351 | 0 | 0 | 20,1 s |

Mô phỏng cũng cho FN = 0 ở mọi *k* từ 1 đến 12. Lớp Bloom **không làm lọt** tên miền nào cần chặn. Kết luận này khớp với tính chất lý thuyết của bộ lọc Bloom (không có âm tính giả), và còn xác nhận rằng bản cài đặt trên thiết bị (dựng bộ lọc, đọc file theo khối, băm) không có lỗi.

### 5.6. Lựa chọn kích thước bộ lọc *m*

**Bảng 5.** Quét *m* trên mô phỏng, *k* tự động, *n* = 148.351.

| *m* | Bit/tên miền | *k* | FP | Tỉ lệ đọc flash tránh được | Thông lượng dự đoán |
|---|---|---|---|---|---|
| 16 KiB | 0,88 | 1 | 67,8% | 32% | 1.501/s |
| 32 KiB | 1,77 | 1 | 43,2% | 57% | 2.353/s |
| **64 KiB** | **3,53** | **2** | **18,7%** | **81%** | **5.429/s** |
| 128 KiB | 7,07 | 5 | 3,35% | 97% | 29.607/s |
| 256 KiB | 14,14 | 8 | 0,12% | 99,9% | 451.631/s |

![Hình 4. FP theo m](figures/fp_vs_m.svg)

*Hình 4. FP theo kích thước bộ lọc m.*

Bộ lọc là một mảng cấp phát liền khối, và *m* phải là lũy thừa của 2 để thay phép mod bằng phép AND. Trên bản A, khối heap liền lớn nhất đo được là 106–115 KB, **nhỏ hơn 131.072 B** mà bộ lọc 128 KiB cần. Vì thế 64 KiB là kích thước lớn nhất khả thi.

Sau khi cấp phát 64 KiB, heap vẫn còn khoảng 55 KB trống, đủ cho các thành phần còn lại: WiFi, máy chủ web, bộ đệm cập nhật danh sách. Muốn đạt FP khoảng 3% cần phần cứng có PSRAM hoặc một danh sách nhỏ hơn.

### 5.7. Độ nhạy theo kích thước danh sách *n*

**Bảng 6.** Mô phỏng với *m* = 64 KiB, 300.000 phép thử mỗi điểm.

| *n* | *k*_opt lý thuyết | *k* tốt nhất đo được | *k* tự động | FP tại *k* tự động | FP nếu cố định *k* = 2 | Thiệt hại của *k* tự động |
|---|---|---|---|---|---|---|
| 25.000 | 14,5 | 11 | 8 (bị kẹp) | 0,01% | 0,82% | 0,006 điểm % |
| 50.000 | 7,3 | 7 | 7 | 0,63% | 3,02% | 0 |
| 75.000 | 4,9 | 5 | 5 | 3,47% | 6,28% | 0 |
| 112.556 | 3,2 | 3 | 3 | 10,7% | 12,2% | 0 |
| **148.351** | 2,45 | 2 | **2** | **18,8%** | 18,8% | 0 |
| 200.000 | 1,8 | 2 | 2 | 28,5% | 28,5% | 0 |
| 250.000 | 1,45 | 2 | 1 | 37,9% | 37,8% | 0,124 điểm % |
| 370.000 | 0,98 | 1 | 1 | 50,6% | 57,3% | 0 |

- **Công thức tự chọn *k* trùng với *k* tối ưu thực nghiệm ở 6/8 điểm.** Hai điểm còn lại chỉ thiệt tối đa 0,12 điểm phần trăm.
- **Cố định *k* = 2 có thể thiệt rất nhiều khi danh sách nhỏ.** Ví dụ, với *n* = 50k, FP là 3,0% thay vì 0,6%, gấp khoảng 5 lần.

Người dùng có thể chọn danh sách lớn hay nhỏ khác nhau, nên **tính *k* tự động lúc chạy là thiết kế đúng**.

### 5.8. Lượt đối chứng (độ lặp lại)

| Chỉ số | Lượt đầu | Lượt lặp lại (cuối buổi) | Chênh lệch |
|---|---|---|---|
| A: thông lượng S-neg | 989/s | 981/s | −0,8% |
| A: thời gian tra truy vấn DNS sạch, trung bình | 1.226 µs | 1.227 µs | +0,1% |
| B: thông lượng S-neg | 5.249/s | 5.257/s | +0,2% |
| B: FP | 18,61% | 18,61% | 0 |

Kết quả không trôi theo thời gian. FP trùng tuyệt đối là điều mong đợi, vì bộ lọc Bloom tất định và hai lượt dùng cùng seed. Thứ tự đo vì vậy không ảnh hưởng đến kết luận.

---

## 6. Thảo luận

### 6.1. Vì sao chọn *k* = 2

1. **Lý thuyết:** $k_\text{opt}$ = 2,45; làm tròn cho 2.
2. **Thực nghiệm:**
   - *k* = 2 cho FP thấp nhất trong mọi giá trị đã thử, cả trên thiết bị lẫn mô phỏng.
   - So với *k* = 3, chênh lệch có ý nghĩa thống kê nhưng không đáng kể (0,11 điểm %).
   - So với *k* ≥ 4, *k* = 2 tốt hơn rõ rệt.
3. **Chi phí:** cần ít phép đọc bit hơn *k* = 3, nên thời gian dựng bộ lọc ngắn hơn (388 ms so với 400 ms) và nhánh Bloom âm nhanh hơn một chút.
4. ***k* không được cố định cứng:** giá trị 2 là kết quả của công thức với danh sách cụ thể này. Mục 5.7 cho thấy công thức vẫn đúng khi kích thước danh sách thay đổi.

### 6.2. Những gì được cải thiện sau khi áp dụng Bloom filter

**Bảng 7.** Tổng hợp trước và sau, theo số đo trên thiết bị (bản A so với bản B, *k* = 2, trung vị của 5 lần chạy).

| Khía cạnh | Trước (A) | Sau (B) | Thay đổi | Nguồn |
|---|---|---|---|---|
| **Cải thiện rõ** | | | | |
| Thông lượng tra tên miền sạch | 989/s | 5.249/s | ×5,3 | Bảng 3 |
| Số lần đọc flash cho mỗi truy vấn sạch | 1,04 | 0,18 | −83% | Bảng 1 |
| Thời gian tra một truy vấn DNS sạch, trung bình | 1.226 µs | 238 µs | −81% | Bảng 1 |
| Thời gian tra một truy vấn DNS sạch, trung vị | 1.178 µs | 36,8 µs | −97% | Bảng 1 |
| Thời gian tra chiếm bao nhiêu trong thời gian xử lý một truy vấn được phép | ~15% | ~3,4% | | 1.226/8.077 so với 238/6.961 µs |
| **Cải thiện vừa phải** | | | | |
| Thời gian xử lý một truy vấn được phép, trung bình | 8,08 ms | 6,96 ms | −14% | `dns_allowed` |
| Thời gian xử lý một truy vấn được phép, trung vị | 6,96 ms | 5,53 ms | −21% | `dns_allowed` |
| Năng lực phục vụ ước tính khi xử lý tuần tự (1 / thời gian xử lý trung bình) | ~124 truy vấn/s | ~144 truy vấn/s | +16% | Suy ra từ dòng trên |
| **Không đổi** | | | | |
| Tên miền bị chặn: thời gian tra / thông lượng | 1.148 µs / 1.016/s | 1.155 µs / 1.015/s | ~0 | Bảng 1 |
| Thời gian khứ hồi phía máy khách (RTT) | ~102 ms | ~103 ms | ~0 | Do mạng WiFi quyết định |
| Tỉ lệ bỏ sót tên miền cần chặn | 0 | 0 | 0 | Bảng 4 |
| **Tệ hơn (chi phí)** | | | | |
| Heap trống | 125.576 B | 55.620 B | −70 KB | Bảng 1 |
| Khối heap liền lớn nhất | 106.484 B | 38.900 B | −67 KB | Bảng 1 |
| Thời gian dựng danh sách khi khởi động hoặc cập nhật | — | +388 ms | | Bảng 1 |

**Diễn giải.**

1. **Bloom filter loại bỏ gần như toàn bộ chi phí tra danh sách cho tên miền sạch.** Đây chính là điểm yếu mà thiết kế "băm trên flash" tạo ra để đổi lấy việc không cần PSRAM. Sau khi có Bloom, 81% truy vấn sạch được trả lời trong khoảng 1 µs thay vì khoảng 1 ms. Như vậy thiết bị giữ được ưu điểm về RAM của thiết kế băm trên flash mà phần lớn không còn phải trả giá bằng tốc độ.
2. **Nút thắt cổ chai đã chuyển sang chỗ khác.** Trước đây, tra danh sách chiếm khoảng 15% thời gian xử lý một truy vấn được phép; giờ chỉ còn khoảng 3%. Phần còn lại là chờ upstream trả lời và xử lý gói tin qua WiFi. Muốn cải thiện tiếp, cần làm **cache câu trả lời DNS và chuyển tiếp không chặn** (xem mục 2.3), chứ không phải tối ưu thêm bộ lọc.
3. **Tên miền bị chặn không nhanh hơn.** Bloom trả lời "có thể có", nên thiết bị vẫn phải đọc flash để xác nhận. Đây là giới hạn cố hữu của Bloom filter. Trường hợp này vẫn mất khoảng 1,9 ms từ đầu đến cuối và không cần chờ upstream, nên vẫn nhanh hơn trường hợp được phép.
4. **Người dùng khó cảm nhận khác biệt trên từng truy vấn.** RTT khoảng 100 ms do WiFi chi phối, nên mức giảm khoảng 1 ms không nhìn thấy được. Lợi ích nằm ở **năng lực phục vụ và độ ổn định khi tải tăng**: khi nhiều thiết bị cùng truy vấn hoặc một trang web sinh ra hàng chục truy vấn cùng lúc, mỗi truy vấn chiếm CPU ít hơn, nên hàng đợi ngắn hơn. Mức cải thiện khi tải đồng thời chưa được đo trực tiếp (mục 7).
5. **Không đánh đổi về độ chính xác chặn.** Bloom không làm lọt tên miền nào cần chặn (Bảng 4) và không thay đổi kết quả chặn của bất kỳ truy vấn nào.

**Đánh đổi.** Lớp Bloom chiếm khoảng 70 KB heap, tức khoảng một nửa heap trống, và làm khối liền lớn nhất giảm từ 106 KB xuống 39 KB. Đây là chi phí chính, và cũng là ràng buộc giới hạn *m* ở mức 64 KiB. Khoảng 55 KB còn lại vẫn đủ cho các chức năng hiện tại, nhưng sẽ là ràng buộc khi thêm cache câu trả lời DNS. Khi đó cần cân nhắc giảm *m* xuống 32 KiB (FP 43%, vẫn tránh được 57% số lần đọc flash) để nhường RAM.

### 6.3. Vị trí của project sau cải tiến

So với các giải pháp ở mục 2.2, Bloom filter thu hẹp khoảng cách về **hiệu năng tra danh sách** giữa ESP32-C3 và các giải pháp giữ toàn bộ danh sách trong RAM (ESP32 có PSRAM, Pi-hole). Với tên miền sạch, phần lớn truy vấn giờ được trả lời từ RAM, trong khi phần cứng vẫn là mạch khoảng 2–4 USD, khoảng 0,5 W, không cần PSRAM.

So với ESP32_AdBlocker lưu danh sách chuỗi trong PSRAM, tác giả công bố thời gian tra dưới 50 µs trên ESP32-S3 và dưới 100 µs trên ESP32 [16]. Trên ESP32-C3 không có PSRAM, kết quả như sau:

- Trước khi có Bloom, mỗi lần tra tên miền sạch tốn khoảng 973 µs, chậm hơn ESP32_AdBlocker khoảng 10–20 lần.
- Sau khi có Bloom, 81% số lần tra tên miền sạch chỉ mất khoảng 0,7 µs. Thời gian tra trung vị của một truy vấn DNS sạch là 36,8 µs, cùng cỡ với ESP32_AdBlocker.
- Đổi lại, thiết bị không cần 8 MB PSRAM.

Hai bên đo bằng phương pháp khác nhau, nên đây chỉ là so sánh cỡ độ lớn.

Bloom filter **không** thay đổi các giới hạn về tính năng: không DoH/DoT, chỉ IPv4, không regex, không DHCP, không cache câu trả lời DNS. Thiết bị vẫn nên được hiểu là một **bộ chặn tối giản chi phí thấp**, không phải phương án thay thế đầy đủ cho Pi-hole hay AdGuard Home.

---

### 6.4. Mức độ phù hợp với quy mô hộ gia đình

Phần này đối chiếu năng lực đo được của thiết bị (mục 5) với tải điển hình của một mạng gia đình. Số liệu về hộ gia đình lấy từ nguồn ngoài và chỉ mang tính ước lượng. Hiện chưa có nghiên cứu đo đạc quy mô lớn nào về lưu lượng DNS của hộ gia đình.

**Tải DNS điển hình của một hộ gia đình**

| Đại lượng | Giá trị tham khảo | Nguồn |
|---|---|---|
| Số thiết bị kết nối mỗi hộ | trung bình ~22 thiết bị (2025) | Báo cáo của Bitdefender & NETGEAR [22] |
| Số truy vấn DNS mỗi ngày | vài nghìn đến khoảng 10.000; có hộ lên tới ~100.000 do một vài thiết bị truy vấn liên tục | Ước tính của cộng đồng Pi-hole [23] |
| Tỉ lệ truy vấn bị chặn | khoảng 10–30%, thay đổi nhiều theo danh sách chặn | Tài liệu hướng dẫn Pi-hole [24] |
| Tỉ lệ truy vấn sạch (được phép) | khoảng 70–90% | Suy ra từ dòng trên |

**Đối chiếu với năng lực đo được (bản B, *k* = 2)**

| Tiêu chí | Nhu cầu hộ gia đình | Năng lực thiết bị | Đánh giá |
|---|---|---|---|
| Tốc độ truy vấn trung bình | 100.000/ngày ≈ 1,2 truy vấn/s (trường hợp nặng) | ~144 truy vấn được phép/s, ~530 truy vấn bị chặn/s khi xử lý tuần tự (tính từ thời gian xử lý trung bình 6,96 ms và 1,88 ms) | Dư hơn 100 lần |
| Đợt truy vấn dồn dập khi mở một trang web (giả định 50 truy vấn cùng lúc) | phải xử lý xong trong thời gian người dùng không nhận ra | 50 × 6,96 ms ≈ 0,35 s nếu tất cả đều sạch và đi upstream | Chấp nhận được; phần lớn thời gian này là chờ upstream (mục 6.2) |
| Số thiết bị theo dõi trên dashboard | ~22 | `MAX_CLIENTS` = 96 | Đủ |
| Kích thước danh sách chặn | Danh sách phổ biến: StevenBlack + HaGeZi light ≈ 148k tên miền | ~250k tên miền với phân vùng hiện tại | Đủ, còn dư ~40% |
| Thời gian CPU dùng để tra danh sách mỗi ngày (100k truy vấn, 80% sạch) | | Trước: ~121 s/ngày; sau khi có Bloom: ~42 s/ngày (riêng truy vấn sạch: 98 s → 19 s) | Bloom giảm khoảng 3 lần (5 lần với truy vấn sạch) |
| Điện năng tiêu thụ cả năm | | ~0,3–0,45 W × 8.760 h ≈ 3–4 kWh/năm (ước tính) | Không đáng kể; Pi 4 khi rảnh tiêu thụ khoảng 23 kWh/năm [14] |

Một số dòng trong bảng là phép tính suy ra, cần nói rõ:

- **Năng lực ~144 và ~530 truy vấn/s:** lấy nghịch đảo thời gian xử lý trung bình đo được (`dns_allowed` 6,96 ms, `dns_blocked` 1,88 ms). Con số này giả định thiết bị xử lý tuần tự liên tục; chưa được đo trực tiếp dưới tải đồng thời (mục 7).
- **Thời gian CPU mỗi ngày:** 100.000 truy vấn × 80% sạch × thời gian tra trung bình, tức 1.226 µs trước và 238 µs sau khi có Bloom. Cộng thêm 20% bị chặn × khoảng 1.150 µs ở cả hai bản. Trước khoảng 121 s, sau khoảng 42 s mỗi ngày. Phần riêng cho truy vấn sạch giảm từ 98 s xuống 19 s.

**Kết luận về mức độ phù hợp**

1. **Về hiệu năng, thiết bị dư sức cho một hộ gia đình**, kể cả trước khi có Bloom. Tải trung bình chỉ khoảng 1% năng lực xử lý tuần tự. Bloom không làm thay đổi kết luận "đủ hay không đủ" ở quy mô này. Nó làm tăng khoảng dự phòng khi tải dồn dập và giảm thời gian CPU bận tra danh sách. CPU đơn nhân dùng chung cho WiFi, máy chủ web và DNS, nên giảm thời gian bận cũng giúp dashboard và OTA phản hồi tốt hơn.
2. **Bloom đặc biệt phù hợp với cấu trúc tải của hộ gia đình.** Khoảng 70–90% truy vấn là tên miền sạch [24], đúng trường hợp Bloom tăng tốc. Với các truy vấn bị chặn, Bloom không giúp gì.
3. **Về chi phí vận hành**, thiết bị phù hợp nhất với hộ gia đình:
   - Giá mạch thấp, điện năng không đáng kể, không cần bảo trì hệ điều hành.
   - Cắm được thẳng vào cổng USB của router.
   - Không có hạn mức truy vấn như dịch vụ đám mây miễn phí (300.000 truy vấn/tháng [11]). Một hộ có khoảng 10.000 truy vấn/ngày đã chạm mức đó.
4. **Giới hạn khi mở rộng quy mô.** Thiết bị không phù hợp cho văn phòng hay mạng nhiều VLAN cần:
   - DHCP, chính sách theo nhóm, log truy vấn lâu dài, DoH/DoT;
   - danh sách chặn hàng triệu tên miền;
   - chịu tải đồng thời lớn mà chưa có chuyển tiếp không chặn.
   Trong các trường hợp đó, Pi-hole hoặc AdGuard Home là lựa chọn hợp lý hơn (mục 2.2).
5. **Điều kiện để dùng tốt trong gia đình:**
   - Đặt thiết bị gần router để giảm mất gói WiFi (khoảng 2,6% trong thực nghiệm).
   - Tắt DNS IPv6 quảng bá từ router để thiết bị không bị vòng qua.
   - Tắt DoH trên trình duyệt hoặc router, nếu không truy vấn sẽ không đi qua thiết bị [23].
   - Có thể cấu hình thiết bị làm DNS dự phòng cho một Pi-hole chính.

---

## 7. Hạn chế và các mối đe doạ đến tính hợp lệ

1. **Tải tuần tự.** Mọi phép đo DNS gửi tuần tự từng truy vấn một. Chưa đo trường hợp nhiều máy khách gửi đồng thời; chưa thực hiện đo chịu tải.
2. **Phân bố truy vấn.** Danh sách tên miền sạch là top Tranco, không phải log truy vấn thật của một mạng gia đình. Với log thật, cache sẽ hấp thụ phần lớn các tên miền lặp lại, nên lợi ích đầu-cuối có thể nhỏ hơn con số S-neg. Phép đo S-neg vì vậy nên hiểu là **cận trên** của lợi ích cho tên miền chưa có trong cache. Chưa thực hiện phát lại log thật.
3. **Hậu tố phổ biến.** FP tính theo lượt tra trên Tranco (17,7% ở *k* = 2, 19,7% ở *k* = 3) lệch khỏi FP theo băm duy nhất. Nguyên nhân là một vài hậu tố rất phổ biến tình cờ là dương tính giả ở một giá trị *k* nào đó. Thực tế, các hậu tố này sẽ nằm trong cache sau lần tra đầu tiên.
4. **Một danh sách, một thiết bị.** Mọi số đo trên phần cứng đến từ một mạch ESP32-C3 và một danh sách. Kết quả theo *n* khác chỉ có từ mô phỏng (mục 5.7).
5. **Độ chính xác của histogram.** Các phân vị có sai số lượng tử khoảng ±6%, vì thế nhiều phân vị có cùng giá trị như 972,8 hay 1.177,6 µs. Giá trị trung bình được tính chính xác từ tổng chu kỳ nên không chịu sai số này.
6. **RTT phía máy khách** bị chi phối bởi mạng WiFi (khoảng 100 ms, mất gói ~2,6% ở cả A và B), nên không dùng để kết luận về thuật toán.
7. **Độ ổn định dài hạn** (chạy 12–24 giờ, phân mảnh heap khi danh sách được cập nhật nhiều lần) chưa được kiểm tra.
8. **Hai giá trị FP trùng nhau trong bảng 6.** Ở *n* = 148.351, FP của *k* = 2 và *k* = 3 trùng nhau đến 5 chữ số. Mã nguồn dựng bộ lọc riêng cho từng *k*, và hai giá trị lý thuyết (18,68% và 18,73%) chênh nhau ít hơn sai số lấy mẫu (khoảng 0,07 điểm %, 1σ, với 300k phép thử). Vì vậy đây nhiều khả năng là trùng hợp ngẫu nhiên, nhưng chưa được kiểm chứng bằng cách chạy lại.

---

## 8. Kết luận

Thêm một bộ lọc Bloom 64 KiB với *k* tự động trước bảng tra trên flash:

- tăng thông lượng tra tên miền sạch khoảng **5,3 lần**;
- giảm **81%** số lần đọc flash;
- giảm thời gian tra trung bình của truy vấn DNS sạch từ **1,23 ms xuống 0,24 ms**;
- **không** làm lọt tên miền nào cần chặn;
- **không** làm chậm trường hợp tên miền bị chặn.

Tham số *k* = 2 được chọn bằng công thức $k = \text{round}((m/n)\ln 2)$. Lựa chọn này được xác nhận bởi lý thuyết, bởi mô phỏng trên khoảng một triệu tên miền thật, và bởi số đo trên phần cứng với khoảng tin cậy 95%. Kích thước *m* = 64 KiB là lựa chọn lớn nhất mà bộ nhớ heap liền khối của ESP32-C3 cho phép. Mô hình chi phí $T(k) = t_\text{bloom}(k) + \text{FP}(k)\,t_\text{flash}$ dự đoán được thông lượng với sai lệch hệ thống 3–4%, và cho thấy FP chứ không phải chi phí tính băm là yếu tố quyết định hiệu năng.

Ở quy mô hộ gia đình (khoảng 22 thiết bị, tới khoảng 100.000 truy vấn mỗi ngày), tải trung bình chỉ chiếm khoảng 1% năng lực xử lý tuần tự của thiết bị. Khoảng 70–90% truy vấn là tên miền sạch, đúng trường hợp Bloom tăng tốc. Thiết bị vì vậy phù hợp làm bộ chặn quảng cáo cho hộ gia đình, nhưng không phù hợp với văn phòng hay mạng lớn (mục 6.4).

Sau cải tiến, tra danh sách không còn là nút thắt cổ chai: nó chỉ chiếm khoảng 3% thời gian xử lý một truy vấn được phép. So với các giải pháp khác, project vẫn là bộ chặn tối giản chi phí thấp nhất (khoảng 2–4 USD, khoảng 0,5 W). Bloom filter thu hẹp khoảng cách về hiệu năng tra cứu với các giải pháp giữ danh sách trong RAM, nhưng không bù được các tính năng còn thiếu như DoH/DoT, IPv6 hay cache câu trả lời DNS.

**Hướng tiếp theo:**

- cache câu trả lời DNS và chuyển tiếp không chặn, vì đây là nút thắt cổ chai mới;
- phát lại log truy vấn thật;
- đo tải đồng thời;
- chạy dài 12–24 giờ;
- thử bộ lọc lớn hơn trên phần cứng có PSRAM.

---

## Tài liệu tham khảo

**Bloom filter và phương pháp**

1. B. H. Bloom, "Space/Time Trade-offs in Hash Coding with Allowable Errors," *Communications of the ACM*, 13(7):422–426, 1970. doi:10.1145/362686.362692. https://dblp.org/rec/journals/cacm/Bloom70
2. A. Kirsch, M. Mitzenmacher, "Less Hashing, Same Performance: Building a Better Bloom Filter," *ESA 2006*, LNCS 4168, doi:10.1007/11841036_42; bản tạp chí trong *Random Structures & Algorithms* 33(2):187–218, 2008. https://www.eecs.harvard.edu/~michaelm/postscripts/rsa2008.pdf
3. A. Broder, M. Mitzenmacher, "Network Applications of Bloom Filters: A Survey," *Internet Mathematics* 1(4):485–509, 2004. doi:10.1080/15427951.2004.10129096. https://www.eecs.harvard.edu/~michaelm/abstracts/aller2002b.html
4. V. Le Pochat, T. Van Goethem, S. Tajalizadehkhoob, M. Korczyński, W. Joosen, "Tranco: A Research-Oriented Top Sites Ranking Hardened Against Manipulation," *NDSS 2019*. https://www.ndss-symposium.org/ndss-paper/tranco-a-research-oriented-top-sites-ranking-hardened-against-manipulation/

**Phần cứng**

5. Espressif Systems, *ESP32-C3 Series Datasheet*. https://documentation.espressif.com/esp32-c3_datasheet_en.html
6. Deneyap Kart, "Power Consumption – ESP32-C3": bảng dòng tiêu thụ trích từ datasheet. Nguồn thứ cấp, chưa đối chiếu với bản gốc. https://deneyapkart.org/en/docs/guc-tuketimi-esp32-c3

**Các giải pháp chặn quảng cáo**

7. Pi-hole Documentation, "Prerequisites." https://docs.pi-hole.net/main/prerequisites/
8. Pi-hole Documentation, "RegEx Blocking" và "FTLDNS." https://docs.pi-hole.net/regex/pi-hole/ ; https://docs.pi-hole.net/ftldns/configfile/
9. AdguardTeam, *AdGuard Home* (GitHub và release notes: DNS-over-HTTPS upstream, DHCP tích hợp). https://github.com/AdguardTeam/AdGuardHome
10. OpenWrt Wiki, "AdGuard Home." https://openwrt.org/docs/guide-user/services/dns/adguard-home
11. NextDNS Help Center, "What happens after 300k queries?" https://help.nextdns.io/t/p8hmvaw/what-happens-after-300k-queries
12. Tom's Hardware, "Raspberry Pi Zero 2 W Review." https://www.tomshardware.com/reviews/raspberry-pi-zero-2-w-review
13. CNX Software, "Raspberry Pi Zero 2 W power consumption," 12/2021; xem thêm J. Geerling, "Disabling cores to reduce the Pi Zero 2 W's power consumption by half." https://www.cnx-software.com/2021/12/09/raspberry-pi-zero-2-w-power-consumption/ ; https://www.jeffgeerling.com/blog/2021/disabling-cores-reduce-pi-zero-2-ws-power-consumption-half/
14. Raspberry Pi Ltd, "Reducing Raspberry Pi's carbon footprint with the right low-power modes." https://www.raspberrypi.com/news/reducing-raspberry-pis-carbon-footprint-with-the-right-low-power-modes/
15. Raspberry Pi Ltd, "More memory-driven price rises," 02/2026; "Price increases." https://www.raspberrypi.com/news/more-memory-driven-price-rises/ ; https://www.raspberrypi.com/news/price-increases/
16. s60sc, *ESP32_AdBlocker* (GitHub). https://github.com/s60sc/ESP32_AdBlocker
17. J. Varmarken, H. Le, A. Shuba, A. Markopoulou, Z. Shafiq, "The TV is Smart and Full of Trackers: Measuring Smart TV Advertising and Tracking," *PoPETs* 2020. arXiv:1911.03447. https://arxiv.org/abs/1911.03447

**Về project**

18. Tom's Hardware, "Clever hacker fits 537,000 domains in a tiny $5 ESP32 ad-blocking dongle." https://www.tomshardware.com/networking/clever-hacker-fits-537-000-domains-in-a-tiny-usd5-esp32-ad-blocking-dongle-firmware-uses-only-around-50kb-of-ram-and-can-answer-blocked-lookups-in-10-milliseconds
19. CNX Software, "Open-source ESP32-C3 DNS ad blocker supports up to over 500,000 domains without PSRAM," 10/2026. https://www.cnx-software.com/2026/10/09/open-source-esp32-c3-dns-ad-blocker-supports-up-to-over-500000-domains-without-psram/

**Dữ liệu**

20. S. Black, *StevenBlack/hosts* (GitHub). https://github.com/StevenBlack/hosts
21. HaGeZi, *DNS Blocklists* (GitHub). https://github.com/hagezi/dns-blocklists

22. Bitdefender & NETGEAR, *2025 IoT Security Landscape Report* (tóm tắt trên iTWire). https://itwire.com/business-it-news/security/new-bitdefender-and-netgear-report-reveals-‘rising-threats-across-the-connected-home-landscape’.html
23. Pi-hole Discourse, "How Much Traffic Can Pi-hole Handle?" (ước tính cộng đồng, không phải nghiên cứu đo đạc); xem thêm "Pi-hole working but low blocking percentage" về DoH làm vòng qua Pi-hole. https://discourse.pi-hole.net/t/how-much-traffic-can-pi-hole-handle/3342 ; https://discourse.pi-hole.net/t/pi-hole-working-but-low-blocking-percentage/72573
24. Little Bird Electronics, *The Pi-hole Book*, "Reading and interpreting statistics" (khoảng tham khảo 10–30%, không kèm dữ liệu gốc). https://littlebirdelectronics.com.au/books/the-pi-hole-book/reading-and-interpreting-statistics

---

## Phụ lục A. Tái lập

```bash
# 1. Dữ liệu (seed 42)
python results/datasets/make_datasets.py

# 2. Nạp firmware (A hoặc B) và danh sách chặn
pio run -e c3_bench_nobloom -t upload        # A
pio run -e c3_bench -t upload                # B, k tự động
PLATFORMIO_BUILD_FLAGS="-DBLOOM_K=3" pio run -e c3_bench -t upload   # ép k
curl -u "$C3_WEB_USER:$C3_WEB_PASS" -H "X-Requested-With: c3-adblock" \
     -F file=@results/datasets/blocklist.bin http://<ip>/upload

# 3. Đo trên thiết bị (thông tin đăng nhập lấy từ biến môi trường C3_WEB_USER / C3_WEB_PASS)
python tools/bench_device.py --host <ip> --label B_bloom all \
       --domains results/datasets/clean.txt --dataset clean
python tools/bench_device.py --host <ip> --label B_bloom allpos

# 4. Phân tích, mô phỏng, biểu đồ
python tools/bench_report.py --md
python tools/bloom_analysis.py results/datasets/blocklist.bin --tranco results/datasets/tranco.zip
python tools/bench_figures.py
```

## Phụ lục B. Danh mục tệp

| Tệp | Nội dung |
|---|---|
| `src/bloom.h`, `src/bloom.cpp` | Bộ lọc Bloom: cấu hình, dựng, truy vấn |
| `src/bench.h`, `src/bench.cpp` | Histogram chu kỳ CPU, macro `BENCH_T0` / `BENCH_ADD` |
| `src/main.cpp` | Tích hợp lớp Bloom; endpoint `/bench.json`, `/bench/reset`, `/bench/run` |
| `platformio.ini` | Môi trường `c3_bench`, `c3_bench_nobloom` |
| `tools/bench_device.py` | Chạy phép đo trên thiết bị, ghi CSV |
| `tools/bench_report.py` | Tổng hợp trung vị theo cấu hình |
| `tools/bloom_analysis.py` | Mô phỏng, quét *k*, *m*, *n*; khoảng tin cậy; kiểm định; mô hình chi phí |
| `tools/bench_figures.py` | Sinh 4 biểu đồ SVG |
| `results/bench.csv`, `results/allpos.csv` | Dữ liệu thô từ thiết bị |
| `results/analysis/*.csv`, `summary.md` | Bảng phân tích |
| `results/figures/*.svg` | Hình 1–4 |
