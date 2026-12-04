# D04 — Báo Cáo Độ Phủ & Kiểm Định Dữ Liệu (Coverage & Validation Report)

> **Dự án**: goodNstay STEP 02–03 MVP Synthetic Input Data (20 Hotel, 15 tháng)  
> **Cơ sở chuẩn (Baseline)**: `DEC-AIDA-004` (đã hiệu chỉnh `C01–C10`), `Workbook v4`, xác minh read-only Staging API (`services.stag.goodnstay.com` / `partners.stag.goodnstay.com`), `spec_baseline/BASELINE_CONTRACT.md`, và `config/generation_contract.json` (đã duyệt Gate 1)  
> **Phạm vi bàn giao**: **CHỈ STEP 02 (D02 — BE Logical Export, 6 entity) & STEP 03 (D03 — GA4 Raw Event Stream, 13 tracking groups + 8 supporting events + `observation_windows` mock metadata) + D01 + D04.** **KHÔNG** thực hiện STEP 04–10 (không tính KPI sản xuất, không lưu sẵn outcome/nhóm giá/lý do thua trong raw BE, không migration DB, không gửi fake event lên GA4/STAG/PROD).  
> **Kết quả kiểm định độc lập (`scripts/validate_all.py`)**: **PASS — 42/42 hạng mục đạt (0 lỗi, bao gồm 3 kiểm tra nhân quả vòng đời `BE-CAUSAL-01`, `GA4-CAUSAL-01`, `GA4-POS-01`, thời gian chạy ~7.8s)**.

---

## 1. Tóm Tắt Điều Hành & Các Tệp Bàn Giao D04

Bộ dữ liệu giả lập MVP cho 20 khách sạn (10 Việt Nam, 10 Hàn Quốc) trong cửa sổ 15 tháng UTC (`2025-09-01T00:00:00Z` đến trước `2026-12-01T00:00:00Z`) đã vượt qua toàn bộ **42/42 kiểm tra độc lập (zero-trust)** về schema, chống rò rỉ dữ liệu suy diễn/PII, quy mô, phân bố tháng/quốc gia/khách sạn, toàn vẹn PK/FK, đối chiếu giá/phòng/sức chứa, mốc cutoff, **nhất quán nhân quả vòng đời** (`0` peer `respondAt > booking.createdAt`, `0` GA4 event sau `booking.createdAt`, `0` sai lệch `total_offers_count`/`active_offers_count`/`card_position` theo thời điểm thực), song ánh JSONL↔CSV 1:1, độ phủ 13 nhóm GA4 + thiếu dữ liệu 3 trạng thái, đầy đủ phản ví dụ Mục 4, và 519 case chất lượng dữ liệu có chủ đích (469 Class A trong dữ liệu chính + 50 Class B cô lập).

| Tệp trong `d04_validation_report/` | Mục đích & Nội dung | Quy mô |
| :--- | :--- | :--- |
| [`D04_Coverage_and_Validation_Report.md`](./D04_Coverage_and_Validation_Report.md) | Báo cáo tổng hợp độ phủ, kết quả kiểm định 42 hạng mục, bảng quy mô, danh sách phản ví dụ & case chất lượng, nguồn dữ liệu và hướng dẫn tái tạo. | Báo cáo chính |
| [`validation_results.json`](./validation_results.json) | Kết quả kiểm định máy đọc được đầy đủ từ `scripts/validate_all.py` (42 checks + toàn bộ số liệu tổng hợp). | 42 checks (0 FAIL) |
| [`summary_by_hotel_month.csv`](./summary_by_hotel_month.csv) | Số liệu raw theo từng cặp `(hotel_branch_id, utc_month)` cho 20 khách sạn × 15 tháng (300/300 ô khác 0). | 300 dòng |
| [`summary_by_country_month.csv`](./summary_by_country_month.csv) | Đối chiếu target vs thực tế theo từng `(utc_month, country_code)` (VN/KR), chênh lệch `delta_bids = 0` trên cả 30 ô. | 30 dòng |
| [`scenario_examples_index.csv`](./scenario_examples_index.csv) | Chỉ mục ví dụ cụ thể (`request_id`, `bid_id`, `event_uid`, ghi chú) cho **48** kịch bản Mục 4 & hành trình GA4. | 206 dòng |
| [`quality_cases_registry.csv`](./quality_cases_registry.csv) | Danh bạ đầy đủ từng ID & lý do cho toàn bộ **519** case chất lượng có chủ đích (**469 Class A** + **50 Class B** — 100% PASS). | 519 dòng |
| [`SHA256SUMS.txt`](./SHA256SUMS.txt) | Bảng mã băm SHA-256 toàn bộ gói bàn giao `mvp-step02-03-input-data/` phục vụ kiểm chứng toàn vẹn tệp. | Toàn bộ gói (38 tệp) |

---

## 2. Tổng Hợp Quy Mô Bộ Dữ Liệu (D02 BE + D03 GA4)

| Hạng mục | Yêu cầu `DEC-AIDA-004` | Thực tế bàn giao | Chênh lệch / Ghi chú |
| :--- | :--- | ---: | :--- |
| **Hotel (`hotel_branches`)** | 20 Hotel giả lập (10 VN / 10 KR), đủ dữ liệu cả 15 tháng | **20** (10 VN / 10 KR) | Khớp 100% (`VN-DN: 4`, `VN-HCM: 3`, `VN-HN: 3`; `KR-11: 4`, `KR-26: 3`, `KR-49: 3`); 300/300 ô Hotel×Tháng > 0 |
| **Room Config (`hotel_room_configs`)** | 60–120 cấu hình logic (3–6 / Hotel) | **90** (3–6 / Hotel) | Trong mục tiêu; giữ nguyên lưu ý `oneToOne` của Strapi tại revision `42738a0e` |
| **Customer Request (`customer_requests`)** | Ước lượng ~12.000 (không ép 3 bid/request) | **13.948** | Tự nhiên theo matching cùng điểm đến: `0 bid: 472`, `1 bid: 2.365`, `2 bid: 2.985`, `3 bid: 6.039`, `4 bid: 2.087` |
| **Hotel Bid (`hotel_bids`)** | Mục tiêu 34.800 (17.100 VN + 17.700 KR) | **34.800** (17.100 VN + 17.700 KR) | **Chênh lệch = 0** trên toàn bộ 15 tháng × 2 quốc gia; đã gửi offer: **27.315 (78,49%)**, chưa gửi: **7.485 (21,51%)** |
| **Bid Room Option (`bid_room_options`)** | Theo offer (gồm cả option v1 cũ của case gửi lại) | **32.254** | Gồm option active khớp `hotel_bids.bidRoomOptions[]` + option v1 `isSuperseded=true` của 24 Manual Bid gửi lại |
| **Booking (`accommodation_bookings`)** | Theo award hợp lệ (~65% request) | **9.123** | `productType="accommodation"`, đủ 3 raw status (`CONFIRMED`, `CANCELLED`, `REFUNDED`); tiền tệ chỉ `VND`/`KRW` |
| **GA4 Raw Events (`ga4_raw_events`)** | Ước lượng 100.000–250.000; đủ 13 nhóm | **181.922** (luồng duy nhất) | Giao cả `.jsonl` và `.csv` 15 cột là **2 biểu diễn song ánh 1:1 cùng 181.922 event** (**KHÔNG cộng dồn**) |
| **`observation_windows` (Mock Metadata)** | Request-level & Bid-level, `asOf <= cutoff` | **13.948** req + **34.800** bid | Metadata giả lập theo PDF tr.8 (không phải schema BE/GA4 production) |
| **Class B Fault Fixtures (`quality_test_cases/`)** | Cô lập lỗi kiểm thử, mã `*_qt_*` | **50 ID** (24 BE + 33 GA4 + 1 obs) | Tách riêng hoàn toàn khỏi dữ liệu chính; 50/50 kích hoạt đúng loại lỗi kỳ vọng |

---

## 3. Đối Chiếu Phân Bố Theo Tháng & Quốc Gia (Đếm Theo `hotel_bids.createdAt` UTC)

Toàn bộ 30 ô `(Tháng UTC, Quốc gia)` đạt chính xác **delta = 0** so với bảng mục tiêu Mục 1.2 của `DEC-AIDA-004` (lưu ý: nhãn mùa chỉ là kịch bản mô phỏng của bài tập MVP, không phải số liệu thị trường hay lịch lễ chính thức). Chi tiết từng dòng lưu tại [`summary_by_country_month.csv`](./summary_by_country_month.csv).

| Tháng UTC | Kịch bản mùa giả lập | VN Target | VN Thực tế | KR Target | KR Thực tế | Tổng Target | Tổng Thực tế | Delta | Đã gửi Offer | Award có Booking | GA4 Events trong tháng |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `2025-09` | Bình thường | 900 | 900 | 1.000 | 1.000 | 1.900 | 1.900 | 0 | 1.500 | 529 | 10.384 |
| `2025-10` | Korea Holiday | 800 | 800 | 1.600 | 1.600 | 2.400 | 2.400 | 0 | 1.864 | 629 | 12.489 |
| `2025-11` | Thấp điểm | 800 | 800 | 800 | 800 | 1.600 | 1.600 | 0 | 1.252 | 420 | 8.163 |
| `2025-12` | Holiday cuối năm | 1.400 | 1.400 | 1.400 | 1.400 | 2.800 | 2.800 | 0 | 2.211 | 712 | 14.427 |
| `2026-01` | Đầu năm / mùa đông | 1.000 | 1.000 | 1.000 | 1.000 | 2.000 | 2.000 | 0 | 1.564 | 514 | 10.423 |
| `2026-02` | Lunar New Year | 1.600 | 1.600 | 1.600 | 1.600 | 3.200 | 3.200 | 0 | 2.532 | 803 | 16.737 |
| `2026-03` | Bình thường | 800 | 800 | 800 | 800 | 1.600 | 1.600 | 0 | 1.259 | 400 | 8.048 |
| `2026-04` | Holiday / mùa xuân | 1.200 | 1.200 | 1.100 | 1.100 | 2.300 | 2.300 | 0 | 1.765 | 589 | 11.611 |
| `2026-05` | Cao điểm | 1.200 | 1.200 | 1.200 | 1.200 | 2.400 | 2.400 | 0 | 1.863 | 627 | 12.654 |
| `2026-06` | Mùa hè | 1.400 | 1.400 | 1.000 | 1.000 | 2.400 | 2.400 | 0 | 1.882 | 616 | 12.835 |
| `2026-07` | Cao điểm hè | 1.600 | 1.600 | 1.200 | 1.200 | 2.800 | 2.800 | 0 | 2.214 | 743 | 14.562 |
| `2026-08` | Cao điểm hè | 1.600 | 1.600 | 1.400 | 1.400 | 3.000 | 3.000 | 0 | 2.374 | 836 | 16.254 |
| `2026-09` | Korea Holiday | 1.100 | 1.100 | 1.600 | 1.600 | 2.700 | 2.700 | 0 | 2.110 | 746 | 14.518 |
| `2026-10` | Mùa thu | 900 | 900 | 1.200 | 1.200 | 2.100 | 2.100 | 0 | 1.687 | 589 | 11.179 |
| `2026-11` | Thấp điểm | 800 | 800 | 800 | 800 | 1.600 | 1.600 | 0 | 1.238 | 370 | 7.638 |
| **Tổng** | **15 tháng (YoY T09–T11)** | **17.100** | **17.100** | **17.700** | **17.700** | **34.800** | **34.800** | **0** | **27.315** | **9.123** | **181.922** |

---

## 4. Tổng Hợp 20 Khách Sạn Giả Lập (100% Không Tên Thật / Không PII)

Mỗi khách sạn đều có dữ liệu xuyên suốt cả **15/15 tháng** (`min = 51` đến `max = 228` bids/tháng, hệ số biến thiên giữa các Hotel `CV = 0,1603`, hệ số biến thiên theo ngày trong tháng `min CV = 0,2969`), bao phủ đầy đủ 2–5 sao, có/chưa đánh giá, bật/tắt Auto-Bid trong mọi thành phố, xu hướng tăng/giảm/ổn định (8 tăng / 6 giảm / 6 ổn định theo thị phần tháng), hành vi Holiday tăng/giảm (10 tăng / 10 giảm), và đủ 5 nhóm pattern thử nghiệm. Chi tiết theo từng tháng lưu tại [`summary_by_hotel_month.csv`](./summary_by_hotel_month.csv).

| Hotel ID | Tên khách sạn giả lập | Quốc gia / Mã điểm đến | Sao | Auto-Bid | Xu hướng / Holiday (profile sinh) | Tổng Bids (min..max/tháng) | Đã gửi Offer | Accepted có Booking | GA4 Bid Events |
| :--- | :--- | :--- | :-: | :-: | :--- | ---: | ---: | ---: | ---: |
| `hb_vn_dn_01` | Sintra Bay Mock Hotel Da Nang | VN (`VN-DN`) | 5 | ON | growing / holiday_up | 2.051 (78..213) | 1.750 | 748 | 11.875 |
| `hb_vn_dn_02` | Coraline Crest Synthetic Hotel Da Nang | VN (`VN-DN`) | 4 | ON | stable / holiday_down | 1.845 (84..175) | 1.450 | 263 | 8.671 |
| `hb_vn_dn_03` | Myra Breeze Demo Hotel Da Nang | VN (`VN-DN`) | 3 | OFF | declining / holiday_down | 1.585 (57..160) | 1.082 | 149 | 6.126 |
| `hb_vn_dn_04` | Vela Sand Sandbox Inn Da Nang | VN (`VN-DN`) | 2 | OFF | growing / holiday_up *(unrated, high unknown)* | 1.333 (51..138) | 917 | 323 | 4.054 |
| `hb_vn_hcm_01` | Aurelia Spire Mock Hotel HCMC | VN (`VN-HCM`) | 5 | ON | stable / holiday_up | 2.078 (95..196) | 1.812 | 964 | 12.652 |
| `hb_vn_hcm_02` | Novera Quarter Synthetic Hotel HCMC | VN (`VN-HCM`) | 4 | ON | growing / holiday_down | 1.803 (69..187) | 1.477 | 292 | 8.536 |
| `hb_vn_hcm_03` | Kestrel Corner Demo Hotel HCMC | VN (`VN-HCM`) | 3 | OFF | declining / holiday_down | 1.494 (53..151) | 982 | 189 | 5.352 |
| `hb_vn_hn_01` | Celeste Veranda Mock Hotel Ha Noi | VN (`VN-HN`) | 5 | ON | declining / holiday_down | 1.863 (66..188) | 1.545 | 838 | 11.025 |
| `hb_vn_hn_02` | Linden Lantern Synthetic Hotel Ha Noi | VN (`VN-HN`) | 3 | ON | growing / holiday_up | 1.772 (68..184) | 1.494 | 529 | 9.784 |
| `hb_vn_hn_03` | Bramble Courtyard Demo Inn Ha Noi | VN (`VN-HN`) | 2 | OFF | stable / holiday_up *(unrated)* | 1.276 (58..120) | 882 | 172 | 4.765 |
| `hb_kr_sel_01` | Maris Tower Mock Hotel Seoul | KR (`KR-11`) | 5 | ON | growing / holiday_up | 2.193 (85..228) | 1.930 | 832 | 13.392 |
| `hb_kr_sel_02` | Soraeon Terrace Synthetic Hotel Seoul | KR (`KR-11`) | 4 | ON | stable / holiday_down | 1.924 (85..179) | 1.530 | 274 | 8.802 |
| `hb_kr_sel_03` | Dalan Urban Demo Hotel Seoul | KR (`KR-11`) | 3 | OFF | declining / holiday_down | 1.629 (55..179) | 1.138 | 129 | 6.715 |
| `hb_kr_sel_04` | Pino Alley Sandbox Inn Seoul | KR (`KR-11`) | 2 | OFF | growing / holiday_up *(unrated, high unknown)* | 1.345 (52..140) | 930 | 360 | 4.424 |
| `hb_kr_pus_01` | Onda Cove Mock Hotel Busan | KR (`KR-26`) | 5 | ON | stable / holiday_up | 2.008 (88..187) | 1.698 | 908 | 11.886 |
| `hb_kr_pus_02` | Boryeon Pier Synthetic Hotel Busan | KR (`KR-26`) | 4 | ON | declining / holiday_down | 1.812 (62..199) | 1.439 | 358 | 8.915 |
| `hb_kr_pus_03` | Mirin Harbor Demo Inn Busan | KR (`KR-26`) | 3 | OFF | growing / holiday_down | 1.597 (62..166) | 1.141 | 248 | 7.049 |
| `hb_kr_cju_01` | Solara Basalt Mock Hotel Jeju | KR (`KR-49`) | 5 | ON | growing / holiday_up | 2.088 (81..218) | 1.806 | 903 | 12.875 |
| `hb_kr_cju_02` | Taroa Ridge Synthetic Hotel Jeju | KR (`KR-49`) | 4 | ON | declining / holiday_down | 1.745 (59..192) | 1.385 | 321 | 8.360 |
| `hb_kr_cju_03` | Nariel Drift Demo Inn Jeju | KR (`KR-49`) | 2 | OFF | stable / holiday_up *(unrated, high unknown)* | 1.359 (60..127) | 927 | 323 | 4.609 |

*(Lưu ý: Tổng GA4 Bid Events = 169.867 + 12.055 sự kiện `offer_listing_view` cấp request = **181.922** tổng GA4 raw events.)*

---

## 5. Phân Bố Raw Status, Độ Phủ 13 Nhóm GA4 & Thiếu Dữ Liệu 3 Trạng Thái

### 5.1 Phân bố Raw Status BE (Không lưu sẵn derived outcome)

| Entity.Field | Giá trị Raw | Số lượng | Tỷ lệ |
| :--- | :--- | ---: | ---: |
| `customer_requests.requestStatus` | `completed` | 9.133 | 65,48% |
| `customer_requests.requestStatus` | `expired` | 2.468 | 17,69% |
| `customer_requests.requestStatus` | `cancelled` | 1.736 | 12,45% |
| `customer_requests.requestStatus` | `cancelledNoMatchedHotel` *(0 bid, 0 booking)* | 472 | 3,38% |
| `customer_requests.requestStatus` | `open` *(gần cutoff `2026-11-30`, 0 booking)* | 139 | 1,00% |
| `hotel_bids.bidStatus` | `rejected` *(gồm cả offer gửi & 5.659 cơ hội chưa gửi)* | 17.406 | 50,02% |
| `hotel_bids.bidStatus` | `accepted` | 9.143 | 26,27% |
| `hotel_bids.bidStatus` | `expired` | 6.947 | 19,96% |
| `hotel_bids.bidStatus` | `cancelledByHotel` | 978 | 2,81% |
| `hotel_bids.bidStatus` | `waiting` | 212 | 0,61% |
| `hotel_bids.bidStatus` | `pending` | 114 | 0,33% |
| `accommodation_bookings.bookingStatus` | `CONFIRMED` | 7.836 | 85,89% |
| `accommodation_bookings.bookingStatus` | `CANCELLED` | 832 | 9,12% |
| `accommodation_bookings.bookingStatus` | `REFUNDED` | 455 | 4,99% |

### 5.2 Phân bố `observation_windows` & Ngữ nghĩa Thiếu Dữ Liệu 3 Trạng Thái

| Nhóm `observation_windows_bids.coverage` | Số bid | % Trên tổng 34.800 | % Trên 27.315 offer đã gửi | Quy tắc kiểm chứng |
| :--- | ---: | ---: | ---: | :--- |
| `FULL` (`measuredEvents=["ALL_13"]`) | 24.025 | 69,04% | 87,96% | Gồm **2.634** offer (10,96% của FULL) có **0 event quan sát được** (Zero hợp lệ) |
| `PARTIAL` *(6 preset đo một phần)* | 1.527 | 4,39% | 5,59% | 100% event phát ra nằm trong `measuredEvents` (0 rò rỉ); đủ cả 6 preset |
| `UNKNOWN` (`measuredEvents=[]`) | 1.763 | 5,07% | 6,45% | 0 event cấp bid trong dữ liệu chính |
| **`UNKNOWN + PARTIAL` (Đã gửi)** | **3.290** | — | **12,04%** | Đạt mục tiêu **10–15%**; nhóm `insufficient_evidence_high_unknown` đạt **34,72%** vs `positive_price_match` **8,11%** |
| `NOT_APPLICABLE` (`measuredEvents=[]`) | 7.485 | 21,51% | N/A | 100% khớp cơ hội chưa gửi (`respondAt=null`), **0** event cấp bid |

### 5.3 Độ Phủ 13 Tracking Groups (`G01–G13`) + 8 Supporting Events (`SUP`)

| Group ID | Nhóm hành vi | Event(s) theo baseline | Số bản ghi |
| :-: | :--- | :--- | ---: |
| `G01` | Exposure | `offer_card_impression` *(dùng chung với G02)* | 31.990 |
| `G02` | Position | `offer_card_impression` (`card_position`, `total_offers_count`) | *(31.990 — dùng chung G01)* |
| `G03` | Card Interaction | `offer_card_photo_slide` (`slide_index` 1-based) | 10.912 |
| `G04` | Room Interest | `offer_room_option_switch` *(CHỈ trên bid `>= 2` option)* | 2.711 |
| `G05` | Detail Interest | `offer_browse_click` (13.189) + `explore_stay_modal_view` (12.672) | 25.861 |
| `G06` | Content Interest | `explore_stay_description_engage` | 8.626 |
| `G07` | Gallery Interest | `explore_stay_gallery_open` (5.479) + `explore_stay_media_click` (12.263) | 17.742 |
| `G08` | Location Interest | `explore_stay_map_interact` | 4.732 |
| `G09` | Review Interest | `explore_stay_review_inspect` | 4.271 |
| `G10` | Price Interest | `explore_stay_ota_compare_click` | 4.468 |
| `G11` | Selection | `offer_card_select_click` (3.711) + `explore_stay_select_click` (5.467) | 9.178 |
| `G12` | Rejection | `offer_reject_confirm` | 1.384 |
| `G13` | Engagement Time | `explore_stay_active_time_summary` *(gồm 320 session checkpoint tích lũy)* | 12.047 |
| `SUP` | 8 Supporting Events | `offer_listing_view` (12.055), `explore_stay_scroll_summary` (10.932), `explore_stay_room_carousel_interact` (7.697), `explore_stay_modal_close` (7.227), `offer_card_ota_expand` (4.065), `explore_stay_gallery_tab_switch` (2.843), `offer_reject_attempt` (2.472), `offer_rejection_feedback_submit` (709) | 48.000 |
| **Tổng** | **1 luồng sự kiện duy nhất** | **23 tên event hợp lệ (0 `payment_*` / post-booking)** | **181.922** |

---

## 6. Kết Quả Kiểm Định Độc Lập (42/42 Checks PASS — `scripts/validate_all.py`)

| Nhóm kiểm định | Mã kiểm tra | Nội dung kiểm chứng độc lập | Kết quả |
| :--- | :--- | :--- | :-: |
| **Files & Contract** | `FILE-01..03` | Đầy đủ tất cả tệp D01, D02, D03, `observation_windows` và Class B đúng đường dẫn `output_paths` trong `generation_contract.json`. | **PASS (3/3)** |
| **Schema & Anti-Leakage** | `BE-SCHEMA-01`, `BE-LEAK-01..02`, `BE-PII-01`, `GA4-LEAK-01`, `GA4-DICT-01` | 0 lỗi cột schema (khớp `BE_data_dictionary.csv` & `GA4_tracking_dictionary.csv`), 0 field/giá trị suy diễn STEP 01/04 (`WIN`/`LOSS_TO_OTHER`/`NO_WINNER`/segment/tier/`updatedAt`), 0 `payment_*`/post-booking event, 0 PII/tên khách sạn thật. | **PASS (6/6)** |
| **Scale & Diversity** | `BE-SCALE-01..04`, `BE-REQ-01`, `BE-OUTCOME-01`, `GA4-SCALE-01` | 20 Hotel (10 VN / 10 KR), 90 room config, 13.948 request (không ép 3 bid/req, `share_3_bids=44,81%`), đúng 34.800 bid (0 delta), 300/300 ô Hotel×Tháng > 0, phân bố không đều (`hotel CV=0,1603`, `day CV>=0,2969`), 181.922 GA4 events. | **PASS (7/7)** |
| **PK/FK & Logical Integrity** | `BE-PK-01`, `BE-FK-01`, `BE-LOGIC-01`, `GA4-FK-01`, `GA4-ENUM-01`, `GA4-XBE-01` | 100% unique PK (`id`, `event_uid`), 0 orphan FK, 0 bid xuyên quốc gia/điểm đến, đối chiếu 100% `totalRooms`/`basePrice`/phí 15%/VAT 10%/sức chứa phòng/Auto-Bid guardrails, `slide_index` 1-based, `offer_room_option_switch` chỉ trên bid `>= 2` option, 0 `reject_confirm` trên winner, 0 `select` sau `booking.createdAt`, 0 sai lệch giá/sao/currency giữa GA4 và BE. | **PASS (6/6)** |
| **Timeline & Cutoff** | `BE-TIME-01`, `GA4-TIME-01`, `GA4-ASOF-01` | 100% timestamp sự kiện/kết quả chính nằm nghiêm ngặt trong `[2025-09-01T00:00:00Z, 2026-12-01T00:00:00Z)`; `observation_windows.asOf <= 2026-12-01T00:00:00Z`; 0 event vượt `asOf`; event v1 trước resubmit nằm đúng `[bid.createdAt, supersededAt)`; 510 request có check-in/out sau cutoff; 139 request mở sát cutoff (`2026-11-30`). | **PASS (3/3)** |
| **Causal Lifecycle (Gate 2 Hard)** | `BE-CAUSAL-01`, `GA4-CAUSAL-01`, `GA4-POS-01` | **0** peer bid có `respondAt > winning_booking.createdAt` trên request đã award; **0** GA4 event (winner, losing peer, `offer_listing_view`) phát sinh sau `winning_booking.createdAt`; **0** vi phạm nhân quả `total_offers_count == avail_at_ts`, `active_offers_count == active_at_ts`, `1 <= card_position <= avail_at_ts`. | **PASS (3/3)** |
| **Dual-Format Parity** | `GA4-PARITY-01..02` | Song ánh lossless 1:1 toàn bộ 181.922 dòng chính và 33 dòng Class B giữa JSONL (`event_params`) và CSV 15 cột (`parameters_json` + 5 cột phẳng). | **PASS (2/2)** |
| **Coverage & Diversity** | `GA4-OBS-01`, `GA4-GROUPS-01`, `GA4-COHORT-01`, `GA4-DIVERSITY-01` | 100% khớp quy tắc `sourceComplete`, đủ 13 nhóm + 8 supporting events, đủ 6 preset `PARTIAL`, 12,04% UNKNOWN/PARTIAL trên submitted, vượt cả 15/15 sàn đa dạng hành trình GA4. | **PASS (4/4)** |
| **Section 4 & Sample Adequacy** | `SEC4-BE-01..02`, `SEC4-GA4-01`, `SAMPLE-ADEQ-01` | Vượt 100% cả 31/31 sàn phản ví dụ BE+GA4, đủ xu hướng 8/6/6 & Holiday up/down 10/10, và đủ cỡ mẫu thô (`>= 30` offer đã gửi) trên mọi lát cắt chính (chỉ đếm mẫu thô, không tính KPI STEP 04). | **PASS (4/4)** |
| **Class A & Class B Quality Cases** | `CLASSA-BE-01`, `CLASSA-GA4-01`, `CLASSB-BE-01`, `CLASSB-GA4-01` | Đủ 469 case Class A (nhận diện chính xác v1 historical & cumulative checkpoint là dữ liệu HỢP LỆ, không phải lỗi) và 50/50 case Class B cô lập kích hoạt đúng loại lỗi kỳ vọng. | **PASS (4/4)** |

---

## 7. Phản Ví Dụ Mục 4, Đa Dạng Hành Trình & Cỡ Mẫu Thô (`>= 30`)

### 7.1 Bảng Đạt Sàn Phản Ví Dụ Kết Hợp BE + GA4 (Mục 4 PDF) & Ví Dụ Truy Vết

*(Danh sách đầy đủ 206 ví dụ cho 48 kịch bản nằm tại [`scenario_examples_index.csv`](./scenario_examples_index.csv).)*

| Trục phản ví dụ | Kịch bản kiểm chứng | Sàn tối thiểu | Thực tế | Ví dụ truy vết (`request_id` / `bid_id` / `event_uid`) |
| :--- | :--- | ---: | ---: | :--- |
| **Giá / Matching** | Giá thấp thắng (`low_price_wins`) | 500 | **2.524** | `req_202509_kr_00001` / `bid_202509_kr_00001` |
| **Giá / Matching** | Giá thấp hơn winner nhưng vẫn thua (`low_price_loses`) | 300 | **4.106** | `req_202509_kr_00003` / `bid_202509_kr_00007` |
| **Giá / Matching** | Giá cao hơn min nhưng vẫn thắng (`high_price_wins`) | 300 | **4.104** | `req_202509_kr_00003` / `bid_202509_kr_00006` |
| **Giá / Matching** | Matching cao thắng (`high_match_wins`) | 500 | **2.830** | `req_202509_kr_00001` / `bid_202509_kr_00001` |
| **Giá / Matching** | Matching cao vẫn thua (`high_match_loses`) | 300 | **3.787** | `req_202509_kr_00001` / `bid_202509_kr_00002` |
| **Giá / Matching** | Current cao hơn winner nhưng thấp hơn median peer (`current_above_winner_below_peer_median`) | 150 | **536** | `req_202509_kr_00022` / `bid_202509_kr_00057` |
| **Phản hồi / Availability** | Phản hồi nhanh thắng (`fast_response_wins`) | 500 | **6.660** | `req_202509_kr_00001` / `bid_202509_kr_00001` |
| **Phản hồi / Availability** | Phản hồi nhanh vẫn thua (`fast_response_loses`) | 300 | **6.876** | `req_202509_kr_00003` / `bid_202509_kr_00007` |
| **Phản hồi / Availability** | Phản hồi chậm vẫn thắng (`slow_response_wins`) | 200 | **906** | `req_202509_kr_00023` / `bid_202509_kr_00061` |
| **Phản hồi / Availability** | Cơ hội chưa gửi bị raw `rejected` (`unsubmitted_raw_rejected`) | 1.000 | **5.659** | `req_202509_kr_00001` / `bid_202509_kr_00003` |
| **Phản hồi / Availability** | Offer hết hạn trước award (`expired_before_award`) | 300 | **5.365** | `req_202509_kr_00010` / `bid_202509_kr_00025` |
| **Phản hồi / Availability** | Hotel tự rút `cancelledByHotel` (`cancelled_by_hotel_before_award`) | 200 | **978** | `req_202509_kr_00033` / `bid_202509_kr_00085` |
| **Phản hồi / Availability** | Manual Bid gửi lại thay option (`manual_bid_resubmit_option_replaced`) | 24 | **24** | `req_202509_kr_00274` / `bid_202509_kr_00650` / `evt_202509_0007154` |
| **Hành vi GA4** | Nhiều impression vẫn thua (`high_impression_loses`) | 200 | **5.868** | `req_202609_kr_00202` / `bid_202609_kr_00490` / `evt_202609_0004879` |
| **Hành vi GA4** | Xem lâu `>=30s` vẫn thua (`long_dwell_loses`) | 200 | **3.854** | `req_202610_kr_00436` / `bid_202610_kr_01043` / `evt_202610_0009598` |
| **Hành vi GA4** | Ít tương tác vẫn thắng (`low_interaction_wins`) | 200 | **1.874** | `req_202608_vn_00137` / `bid_202608_vn_00324` / `evt_202608_0003233` |
| **Hành vi GA4** | Direct select vẫn thắng (`direct_select_wins`) | 150 | **2.331** | `req_202608_vn_00137` / `bid_202608_vn_00324` / `evt_202608_0003233` |
| **Hành vi GA4** | OTA compare trên Winner / Loser | 300 / 300 | **1.990 / 1.923** | `bid_202512_vn_01060` (`evt_202512_0011139`) / `bid_202509_kr_00823` (`evt_202509_0008634`) |
| **Hành vi GA4** | Map interact trên Winner / Loser | 300 / 300 | **2.132 / 1.918** | `bid_202608_kr_01394` (`evt_202608_0016172`) / `bid_202510_vn_00704` (`evt_202510_0010852`) |
| **Hành vi GA4** | Review inspect trên Winner / Loser | 300 / 300 | **2.033 / 1.708** | `bid_202608_kr_01394` (`evt_202608_0016186`) / `bid_202610_kr_01043` (`evt_202610_0009596`) |
| **Hành vi GA4** | Chọn nhưng chưa award (`selected_without_award`) | 350 | **790** | `req_202509_vn_00027` / `bid_202509_vn_00066` / `evt_202509_0000474` |
| **Cạnh tranh / No Winner** | Một offer thắng (`single_offer_wins`) | 200 | **2.480** | `req_202509_kr_00008` / `bid_202509_kr_00021` |
| **Cạnh tranh / No Winner** | Một offer không chuyển đổi (`single_offer_no_winner`) | 150 | **981** | `req_202509_kr_00031` / `bid_202509_kr_00080` |
| **Cạnh tranh / No Winner** | Nhiều offer không winner — tương tác cao | 200 | **899** | `req_202509_kr_00004` / `bid_202509_kr_00009` / `evt_202509_0000285` |
| **Cạnh tranh / No Winner** | Nhiều offer không winner — tương tác thấp/0 | 200 | **1.003** | `req_202509_kr_00027` / `bid_202509_kr_00071` / `evt_202509_0001104` |
| **Cạnh tranh / No Winner** | Request kết thúc có cơ hội nhưng 0 offer gửi | 150 | **791** | `req_202509_kr_00013` / `bid_202509_kr_00031` |
| **Cạnh tranh / No Winner** | No-match (`cancelledNoMatchedHotel`, 0 bid) | 200 | **472** | `req_202509_kr_00088` *(0 bid, 0 booking)* |
| **Cạnh tranh / No Winner** | Winner không rẻ nhất (`winner_not_cheapest_in_multi_offer`) | 400 | **4.104** | `req_202509_kr_00003` / `bid_202509_kr_00006` |

### 7.2 15 Sàn Đa Dạng Hành Trình GA4 (15/15 PASS)

| Kịch bản hành trình GA4 | Sàn | Thực tế | Ví dụ truy vết |
| :--- | ---: | ---: | :--- |
| Impression chưa đủ điều kiện (`is_qualified_impression=0`) | 500 | **1.472** | `bid_202509_vn_00007` / `evt_202509_0000019` |
| Thay đổi `card_position` giữa các impression *(nhân quả `avail_at_ts`)* | 800 | **4.862** | `bid_202509_vn_00007` / `evt_202509_0000019` |
| Chuyển ảnh thẻ & quay lại ảnh cũ | 400 | **1.635** | `bid_202509_vn_00018` / `evt_202509_0000110` |
| Đổi room option & quay lại option trước | 300 | **639** | `bid_202509_vn_00014` / `evt_202509_0000089` |
| `offer_browse_click` không render `explore_stay_modal_view` | 250 | **517** | `bid_202509_vn_00113` / `evt_202509_0000984` |
| Direct select không có impression trước đó | 250 | **518** | `bid_202610_vn_00069` / `evt_202610_0000660` |
| Media click inline không mở gallery | 400 | **1.596** | `bid_202509_vn_00017` / `evt_202509_0000150` |
| Video media click (`media_type="video"`) | 300 | **2.048** | `bid_202509_vn_00019` / `evt_202509_0000129` |
| Select retry hợp lệ (`>= 2` lần chọn) | 150 | **273** | `bid_202509_vn_00006` / `evt_202509_0000035` |
| Chọn nhưng chưa award (`selected_without_award`) | 350 | **790** | `bid_202509_vn_00066` / `evt_202509_0000474` |
| Mở xác nhận Reject nhưng không xác nhận | 300 | **1.088** | `bid_202509_vn_00054` / `evt_202509_0000420` |
| Reject confirm kèm structured feedback (`reason_code`) | 250 | **709** | `bid_202509_vn_00010` / `evt_202509_0000042` |
| Xem lại trên nhiều `ga_session_id` | 600 | **1.345** | `bid_202509_vn_00019` / `evt_202509_0000114` |
| Phiên modal `FULL` thiếu `explore_stay_active_time_summary` | 400 | **971** | `bid_202509_vn_00001` / `evt_202509_0000007` |
| Phiên `explore_stay_active_time_summary` nhiều checkpoint tích lũy | 60 | **320** | `bid_202509_kr_00009` / `evt_202509_0000320` |

### 7.3 Kiểm Chứng Đủ Cỡ Mẫu Thô (`>= 30` Offer Đã Gửi — Không Tính KPI STEP 04)

Mọi lát cắt chính đều vượt xa ngưỡng tham chiếu `~30` offer đủ điều kiện để kiểm thử rule ở bước sau (hoàn toàn không ép ngưỡng này thành công thức tạo outcome cho từng ô Hotel×Tháng):
- **Quốc gia**: `VN = 13.391`, `KR = 13.924`
- **Điểm đến**: `VN-DN = 5.199`, `VN-HCM = 4.271`, `VN-HN = 3.921`, `KR-11 = 5.528`, `KR-26 = 4.278`, `KR-49 = 4.118`
- **Cơ chế bid**: `Auto-Bid = 13.972` *(gồm 219 Auto-Bid sub-second hợp lệ có `responseTime=0` + `respondAt=createdAt` + `bidRoomOptions`)*, `Manual Bid = 13.343`
- **Hạng sao**: `2* = 3.656`, `3* = 5.837`, `4* = 7.281`, `5* = 10.541`
- **Mùa giả lập**: `Holiday months = 15.374`, `Normal months = 11.941`
- **Coverage GA4**: `FULL = 24.025`, `PARTIAL = 1.527`, `UNKNOWN = 1.763`

---

## 8. Danh Bạ Case Chất Lượng Dữ Liệu Có Chủ Đích (Class A & Class B)

Toàn bộ **519** ID & lý do chi tiết được liệt kê tại [`quality_cases_registry.csv`](./quality_cases_registry.csv) (519/519 `PASS`).

### 8.1 Class A — Case Đặc Thù Hợp Lệ / Bất Tương Đương / Bẫy Bằng Chứng Trong Dữ Liệu Chính (469 Case)

| Loại Case Class A | Phân loại | Có phải lỗi? | Số lượng | Mô tả & Quy tắc xử lý ở bước sau |
| :--- | :--- | :-: | ---: | :--- |
| `historical_room_option` | `VALID_HISTORICAL_DATA` | **KHÔNG** | **24** bid | Manual Bid gửi lại (v1 `isSuperseded=true`, `supersededAt=v2.respondAt`; v2 active); 24/24 bid có cả GA4 v1 trước `supersededAt` (64 event) và v2 sau `respondAt`. **Dữ liệu lịch sử hợp lệ — KHÔNG loại bỏ mặc định.** |
| `cumulative_checkpoint` | `VALID_CUMULATIVE_DATA` | **KHÔNG** | **320** session | `explore_stay_active_time_summary` có 2–4 checkpoint tích lũy (`is_cumulative=1`, `checkpoint_seq=1..k`, tăng đơn điệu nghiêm ngặt). **Dữ liệu tích lũy hợp lệ — KHÔNG coi là duplicate lỗi.** |
| `non_comparable_currency_usd` | `COMPARABILITY_EXCLUSION` | **KHÔNG** | **12** bid | Offer không thắng dùng `USD` trong request `VND`/`KRW` (trục 1: currency; loại khỏi so sánh giá, không tự đổi tỷ giá). |
| `non_comparable_tax_excluded` | `COMPARABILITY_EXCLUSION` | **KHÔNG** | **12** bid | Offer không thắng có `priceBasis="TAX_EXCLUDED"`, `vat=0` (trục 2: cơ sở thuế/phí). |
| `non_comparable_room_night_scope` | `COMPARABILITY_EXCLUSION` | **KHÔNG** | **12** bid | Offer không thắng có `priceBasis="ROOM_NIGHT_SCOPE_MISMATCH"` báo thiếu phòng/đêm so với request (trục 3: phạm vi phòng/đêm). |
| `non_comparable_ota_basis` | `COMPARABILITY_EXCLUSION` | **KHÔNG** | **24** bid | `pricingCompareOTAs.comparable=false` (khác cơ sở per-night vs total-stay). |
| `missing_award_booking_row` | `INDEPENDENT_MISSING_OR_CONFLICTING_EVIDENCE` | **KHÔNG** | **15** bid | `requestStatus="completed"` + `bidStatus="accepted"` nhưng thiếu bản ghi `accommodation_bookings` (độc lập với nhóm 1% `open`). |
| `missing_booking_fulfillment_snapshot` | `INDEPENDENT_MISSING_OR_CONFLICTING_EVIDENCE` | **KHÔNG** | **10** booking | Booking có `fulfillmentSnapshot=null`. |
| `conflicting_cancelled_request_with_booking` | `INDEPENDENT_MISSING_OR_CONFLICTING_EVIDENCE` | **KHÔNG** | **5** booking | Request `cancelled` nhưng vẫn tồn tại bản ghi booking (mâu thuẫn bằng chứng award). |
| `conflicting_expired_request_with_accepted_bid` | `INDEPENDENT_MISSING_OR_CONFLICTING_EVIDENCE` | **KHÔNG** | **5** bid | Request `expired` nhưng có bid `accepted` không booking (mâu thuẫn bằng chứng award). |
| `ambiguous_trap_unsubmitted_response_time_0` | `CONFLICTING_SUBMISSION_EVIDENCE` | **KHÔNG** | **15** bid | Cơ hội chưa gửi (`respondAt=null`, `bidRoomOptions=[]`, `NOT_APPLICABLE`, 0 GA4) mang `responseTime=0` — đối lập với 219 Auto-Bid sub-second `responseTime=0` hợp lệ. |
| `ambiguous_trap_unsubmitted_rejected_stale_price` | `CONFLICTING_SUBMISSION_EVIDENCE` | **KHÔNG** | **15** bid | Cơ hội chưa gửi raw `rejected` mang `totalPrice` cũ không có `respondAt`/`bidRoomOptions` — chứng minh raw `rejected` & `totalPrice` đơn lẻ không chứng minh offer đã gửi hay khách từ chối. |

### 8.2 Class B — Case Lỗi Tiêm Có Chủ Đích Cô Lập Trong `quality_test_cases/` (50 ID Dự Trữ `*_qt_*`, 50/50 PASS)

| Loại lỗi Class B | Tệp cô lập (`quality_test_cases/`) | Số ID | Các ID dự trữ (`*_qt_*`) | Kết quả kích hoạt |
| :--- | :--- | ---: | :--- | :-: |
| `duplicate_bid_id` | `qt_hotel_bids.jsonl` | 3 (6 dòng) | `bid_qt_dup_01..03` (xuất hiện 2x mỗi ID) | **PASS (3/3)** |
| `duplicate_event_uid` | `ga4_quality_test_events.jsonl` & `.csv` | 5 (10 dòng) | `evt_qt_dup_01..05` (xuất hiện 2x, song ánh JSONL↔CSV) | **PASS (5/5)** |
| `missing_required_field_be` | `qt_customer_requests.jsonl`, `qt_hotel_bids.jsonl`, `qt_accommodation_bookings.jsonl` | 5 | `req_qt_miss_01..02`, `bid_qt_miss_01..02`, `bkg_qt_miss_01` | **PASS (5/5)** |
| `missing_required_field_ga4` | `ga4_quality_test_events.jsonl` & `.csv` | 5 | `evt_qt_miss_01..05` | **PASS (5/5)** |
| `orphan_bid_be` | `qt_hotel_bids.jsonl` | 5 | `bid_qt_orphan_01..05` | **PASS (5/5)** |
| `orphan_bid_ga4` | `ga4_quality_test_events.jsonl` & `.csv` | 5 | `evt_qt_orphan_01..05` | **PASS (5/5)** |
| `request_mismatch_be` | `qt_accommodation_bookings.jsonl` | 3 | `bkg_qt_mismatch_01..03` | **PASS (3/3)** |
| `request_mismatch_ga4` | `ga4_quality_test_events.jsonl` & `.csv` | 5 | `evt_qt_mismatch_01..05` | **PASS (5/5)** |
| `post_cutoff_event_be` | `qt_customer_requests.jsonl`, `qt_hotel_bids.jsonl`, `qt_accommodation_bookings.jsonl` | 5 | `req_qt_postcut_01`, `bid_qt_postcut_01..03`, `bkg_qt_postcut_01` (`>= 2026-12-01T00:00:00Z`) | **PASS (5/5)** |
| `post_cutoff_event_ga4` | `ga4_quality_test_events.jsonl` & `.csv` | 8 | `evt_qt_postcut_01..08` (`>= 1796083200000000` us) | **PASS (8/8)** |
| `post_cutoff_observation_window` | `observation_windows_quality_test.jsonl` | 1 | `obs_qt_postcut_01` (`asOf = 2026-12-01T02:00:00Z > cutoff`) | **PASS (1/1)** |

---

## 9. Tính Trung Thực Nguồn & Khoảng Trống Ghi Nhận (`DEC-AIDA-004` C01–C10)

1. **Nguồn xác minh thành công**: `DEC-AIDA-004` PDF (12 trang), `Workbook v4` (`1JGZfZdZbo1OTmqtkxutl0d5um9KiArtB`), Staging read-only APIs (`services.stag.goodnstay.com`, `partners.stag.goodnstay.com`), `[GNS] Database Schema.xlsx`, Partner Ops Staging QA Audit (`bug_report_acc_ops_27-11-2026`).
2. **Khoảng trống nguồn đã ghi nhận minh bạch (không bịa field production)**:
   - `MISSING-CONF-198967340`: Tài khoản intern không có quyền truy cập trang Confluence STEP 01–03 (`198967340`).
   - `MISSING-DECAIDA003-PACK`: Gói ví dụ dành cho Mentor (`DEC-AIDA-003_Input_Pack.zip`) chưa được đính kèm lên Confluence (theo PDF tr.11).
   - `MISSING-GH-STRAPI`: Repo private `ota-admin-strapi@42738a0e` không truy cập được (`HTTP 404`).
   - Toàn bộ field/catalog chưa xác minh được gắn nhãn tường minh `partially-verified`, `mock-only`, hoặc `unverified-nullable` (`customer_requests.segmentType = null`) trong [`BE_data_dictionary.csv`](../d01_data_dictionary/BE_data_dictionary.csv) và [`GA4_tracking_dictionary.csv`](../d01_data_dictionary/GA4_tracking_dictionary.csv).
3. **Lưu ý cardinality nguồn `hotel-room-config.hotelBranch`**: Tại revision Strapi `42738a0e` (PDF tr.5), quan hệ này khai báo `oneToOne`. Việc tổ chức 3–6 cấu hình phòng logic / Hotel (90 bản ghi) chỉ phục vụ bài tập mock MVP và **không khẳng định cardinality vật lý hay đề xuất migration DB**.

---

## 10. Khả Năng Tái Tạo (Determinism & Reproducibility)

Toàn bộ bộ dữ liệu hoàn toàn tất định (byte-identical SHA-256 khi chạy lại) từ cấu hình khóa tại [`config/generation_contract.json`](../config/generation_contract.json):
- **Seeds**: `master_seed = 20250901`, `be_seed = 20250902`, `ga4_seed = 20250903`, `quality_test_seed = 20250904`.
- **Lệnh tái tạo và kiểm định từ đầu đến cuối** (chạy từ thư mục `mvp-step02-03-input-data/`):
  ```bash
  # 1. Tái tạo D02 BE Synthetic Dataset + Class B BE (~2.4s)
  python3 scripts/generate_be_data.py

  # 2. Tái tạo D03 GA4 Synthetic Raw Dataset (JSONL + 15-col CSV + observation_windows) + Class B GA4 (~12.2s)
  python3 scripts/generate_ga4_data.py

  # 3. Chạy kiểm định độc lập 42/42 checks & cập nhật báo cáo bảng D04 (~7.8s)
  python3 scripts/validate_all.py --write-d04 --strict

  # 4. Đối chiếu toàn vẹn SHA-256 toàn gói bàn giao
  shasum -a 256 -c d04_validation_report/SHA256SUMS.txt
  ```
