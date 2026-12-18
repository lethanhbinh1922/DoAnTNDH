# KHUNG BÁO CÁO DỰNG LẠI THEO YÊU CẦU ĐỀ TÀI

**Đề tài:** Xây dựng khung Học liên kết có khả năng giải thích dựa trên Mạng nơ-ron đồ thị chú ý cho phát hiện tấn công trong mạng IoT đa miền

Tài liệu này là khung làm việc, chưa phải bản nộp. Báo cáo gốc `BCBV_M10_TNver5.md` được giữ nguyên. Mọi ô `[CHỜ SỐ LIỆU THỰC NGHIỆM: ...]` chỉ được điền bằng số đo lại, không chép từ báo cáo gốc.

## 1. Nguyên tắc dựng lại

- Trục chính của báo cáo là chuỗi: học liên kết, phát hiện tấn công, giải thích tại từng miền, bảo vệ riêng tư, hiển thị trên dashboard, đánh giá chất lượng giải thích.
- Phát hiện tấn công lạ, cô lập nút biên, huấn luyện lại 4 lên 5 lớp và đối chiếu MITRE ATT&CK được gom vào **một mục mở rộng** ở mỗi chương liên quan.
- Phần mô phỏng phải được gọi đúng là mô phỏng.

## 2. Đối chiếu yêu cầu của giảng viên với vị trí trong báo cáo

| Yêu cầu | Mục mới |
| :--- | :--- |
| Kết hợp Federated GAT với GNNExplainer, attention rollout | 1.2, 1.3, 1.4, 2.3 |
| Nguyên lý sinh subgraph giải thích và đo độ tin cậy | 1.4, 2.4 |
| Riêng tư khi giải thích trên dữ liệu phân tán đa miền | 1.5, 2.5, 4.6 |
| Kiến trúc dashboard giám sát thời gian thực trên cloud | 2.6, 3.4 |
| Tiêu chí đánh giá: fidelity, sparsity, thời gian sinh giải thích | 1.4, 4.1 |
| Giả lập nhiều miền IoT làm client Federated GAT | 2.2, 3.1, 4.2 |
| Mỗi client áp GNNExplainer cục bộ để giải thích cảnh báo riêng | 2.4, 3.3, 4.3 |
| Dashboard hiển thị subgraph theo từng miền, cập nhật thời gian thực | 3.4, 4.5 |
| Đánh giá fidelity so với kịch bản tấn công đã biết | 4.3 |
| So sánh thời gian sinh giải thích tại edge và tại cloud | 4.4 |

## 3. Bố cục mới

Các phần bắt buộc theo Quyết định 449/QĐ-HV (phê duyệt, lời cảm ơn, lời cam đoan, mục lục, danh mục, mở đầu, bảng phân công, kết luận, tài liệu tham khảo, phụ lục) giữ nguyên thứ tự.

| Mục mới | Nguồn từ báo cáo gốc | Việc cần làm |
| :--- | :--- | :--- |
| **CHƯƠNG 1. TỔNG QUAN VÀ CƠ SỞ LÝ THUYẾT** | | |
| 1.1. Bài toán phát hiện tấn công trong mạng IoT đa miền | 1.1 | Rút gọn |
| 1.2. Mạng nơ-ron đồ thị chú ý GATv2 | 1.2 | Giữ |
| 1.3. Học liên kết và thuật toán FedAvg | 1.3.1 | Viết thêm |
| 1.4. Giải thích đồ thị: GNNExplainer, attention rollout và tiêu chí đánh giá | 1.4.2 | Mở rộng, kiểm tra lại định nghĩa Fidelity+ và Fidelity− |
| 1.5. Rủi ro riêng tư của lời giải thích trong dữ liệu phân tán | 1.4.3 | Viết thêm |
| **CHƯƠNG 2. PHÂN TÍCH VÀ THIẾT KẾ HỆ THỐNG** | | |
| 2.1. Yêu cầu và kiến trúc tổng thể | 2.1, 2.2 | Rút gọn |
| 2.2. Mô phỏng ba miền IoT | 2.3.1 | Nêu rõ ba miền chia từ một tập dữ liệu |
| 2.3. Mô hình BotnetGAT và quy trình học liên kết | 2.3.2, 2.6.3 | Viết lại |
| 2.4. Quy trình giải thích cục bộ tại mỗi client | 2.5.1 | Viết lại, là mục trọng tâm |
| 2.5. Bảo vệ riêng tư cho subgraph | 2.5.2 | Sửa cách gọi "nhiễu vi phân" |
| 2.6. Kiến trúc dashboard thời gian thực | 2.2.2, 3.5.2 | Viết lại |
| 2.7. Thiết kế mở rộng: tấn công lạ và huấn luyện lại | 1.3.2, 1.4.1, 2.4, 2.6 | Gom và rút gọn |
| **CHƯƠNG 3. XÂY DỰNG HỆ THỐNG** | | |
| 3.1. Chuẩn bị dữ liệu đồ thị cho ba miền | 3.2 | Giữ, sửa nhận định "không rò rỉ" |
| 3.2. Cài đặt học liên kết bằng Flower | 3.4 | Viết thêm |
| 3.3. Cài đặt mô-đun giải thích tại client | Chưa có | **Viết mới** |
| 3.4. Cài đặt dashboard | 3.5 | Tập trung vào trang `/xai` và `/benchmark` |
| 3.5. Cài đặt phần mở rộng | 3.3 | Rút gọn |
| **CHƯƠNG 4. THỰC NGHIỆM VÀ ĐÁNH GIÁ** | | |
| 4.1. Môi trường và tiêu chí đánh giá | 4.1 | Viết lại |
| 4.2. Hiệu quả học liên kết so với học riêng | 4.2 | Đo lại với nhiều seed |
| 4.3. Chất lượng giải thích trên tấn công đã biết | 4.3 | Đo lại |
| 4.4. Thời gian sinh giải thích tại edge và cloud | 4.3 | Đo lại, tách khỏi 4.3 |
| 4.5. Độ trễ cập nhật dashboard | Chưa có | **Viết mới** |
| 4.6. Kiểm tra rò rỉ dữ liệu | 4.5 | Đo lại |
| 4.7. Kịch bản mở rộng | 4.4 | Rút còn một mục |
| 4.8. Hạn chế | 4.6 | Viết lại, xem phần 6 |

## 4. Bản thảo mục "Mục đích nghiên cứu"

Đồ án hướng tới năm mục tiêu:

1. Xây dựng mô hình phát hiện tấn công dựa trên mạng nơ-ron đồ thị chú ý, huấn luyện bằng học liên kết trên ba miền IoT mô phỏng: nhà thông minh, nhà máy và bệnh viện.
2. Sinh đồ thị con giải thích cho cảnh báo ngay tại từng client bằng GNNExplainer và attention rollout.
3. Đánh giá độ tin cậy của lời giải thích bằng fidelity và sparsity trên các kịch bản tấn công đã biết.
4. Giảm thông tin nhạy cảm trong đồ thị con trước khi gửi lên cloud và hiển thị kết quả theo từng miền trên dashboard.
5. So sánh thời gian sinh giải thích khi chạy tại edge và tại cloud.

Ngoài năm mục tiêu trên, đồ án thử nghiệm phần mở rộng gồm phát hiện tấn công chưa biết, cô lập nút biên và huấn luyện lại mô hình.

## 5. Khung bảng kết quả Chương 4

**BẢNG 4.A: So sánh học riêng, học liên kết và học tập trung (trung bình ± độ lệch chuẩn, cùng tập kiểm thử)**

| Cách huấn luyện | Accuracy (%) | Macro F1 (%) |
| :--- | :--- | :--- |
| Chỉ client 1 | [CHỜ SỐ LIỆU THỰC NGHIỆM: nhiều seed] | [CHỜ SỐ LIỆU THỰC NGHIỆM: nhiều seed] |
| Chỉ client 2 | [CHỜ SỐ LIỆU THỰC NGHIỆM: nhiều seed] | [CHỜ SỐ LIỆU THỰC NGHIỆM: nhiều seed] |
| Chỉ client 3 | [CHỜ SỐ LIỆU THỰC NGHIỆM: nhiều seed] | [CHỜ SỐ LIỆU THỰC NGHIỆM: nhiều seed] |
| Học liên kết FedAvg | [CHỜ SỐ LIỆU THỰC NGHIỆM: nhiều seed] | [CHỜ SỐ LIỆU THỰC NGHIỆM: nhiều seed] |
| Học tập trung | [CHỜ SỐ LIỆU THỰC NGHIỆM: nhiều seed] | [CHỜ SỐ LIỆU THỰC NGHIỆM: nhiều seed] |

**BẢNG 4.B: Chất lượng giải thích ở cùng mức sparsity, theo từng miền**

| Phương pháp | Fidelity (cần thiết) | Fidelity (đủ) | Sparsity (%) | Tỷ lệ tìm đúng cạnh tấn công (%) |
| :--- | :--- | :--- | :--- | :--- |
| GNNExplainer | [CHỜ SỐ LIỆU THỰC NGHIỆM: 3 miền] | [CHỜ SỐ LIỆU THỰC NGHIỆM: 3 miền] | [CHỜ SỐ LIỆU THỰC NGHIỆM: 3 miền] | [CHỜ SỐ LIỆU THỰC NGHIỆM: 3 miền] |
| Attention rollout | [CHỜ SỐ LIỆU THỰC NGHIỆM: 3 miền] | [CHỜ SỐ LIỆU THỰC NGHIỆM: 3 miền] | [CHỜ SỐ LIỆU THỰC NGHIỆM: 3 miền] | [CHỜ SỐ LIỆU THỰC NGHIỆM: 3 miền] |
| Chọn cạnh ngẫu nhiên (đối chứng) | [CHỜ SỐ LIỆU THỰC NGHIỆM: 3 miền] | [CHỜ SỐ LIỆU THỰC NGHIỆM: 3 miền] | [CHỜ SỐ LIỆU THỰC NGHIỆM: 3 miền] | [CHỜ SỐ LIỆU THỰC NGHIỆM: 3 miền] |

**BẢNG 4.C: Thời gian sinh một lời giải thích (ms)**

| Phương pháp | Edge | Cloud, chỉ tính toán | Cloud, gồm truyền mạng | Cách đo mạng |
| :--- | :--- | :--- | :--- | :--- |
| GNNExplainer | [CHỜ SỐ LIỆU THỰC NGHIỆM: ms] | [CHỜ SỐ LIỆU THỰC NGHIỆM: ms] | [CHỜ SỐ LIỆU THỰC NGHIỆM: ms] | Đo thật hoặc ước tính, phải ghi rõ |
| Attention rollout | [CHỜ SỐ LIỆU THỰC NGHIỆM: ms] | [CHỜ SỐ LIỆU THỰC NGHIỆM: ms] | [CHỜ SỐ LIỆU THỰC NGHIỆM: ms] | Đo thật hoặc ước tính, phải ghi rõ |

## 6. Nội dung trong báo cáo gốc phải sửa

| Nhận định gốc | Vấn đề đã xác nhận | Hướng sửa |
| :--- | :--- | :--- |
| `server_base_replay.pt` là tập đối chứng công khai, độc lập | Cả 192 đồ thị train và 96 đồ thị validation đều trùng với đồ thị của client | Tạo tập riêng, hoặc gọi đúng là tập trích từ client |
| Học liên kết đạt 96,25%, hơn học riêng 10 điểm | 96,25% là vòng tốt nhất, chọn bằng chính tập kiểm thử; vòng cuối là 93,75%. Chỉ so với client 1, một lần chạy | Dùng vòng cuối và nhiều seed |
| Giải thích tại edge nhanh hơn cloud 5,25 lần | Trễ mạng là công thức (14 ms cộng thời gian truyền ở 10 Mbps); cloud và edge cùng một máy | Ghi rõ là ước tính, hoặc đo trên hai máy |
| Báo cáo ghi trễ WAN "đo được" | Như trên, giá trị được tính bằng công thức | Đổi thành "ước tính" |
| Bảo vệ bằng nhiễu vi phân (Differential Privacy) | Chỉ cộng nhiễu Gauss, không giới hạn độ nhạy và không tính ε | Gọi là "cộng nhiễu Gauss" |
| Chỉ chạy GNNExplainer khi đóng gói báo cáo sự cố (mục 4.3 gốc) | Báo cáo gốc nêu đúng với mã nguồn, nhưng yêu cầu đề tài là mỗi client dùng GNNExplainer cho cảnh báo của mình | Bổ sung GNNExplainer cho cảnh báo tấn công đã biết, rồi mới cập nhật báo cáo |
| Lưu lượng trực tiếp được mô hình nhận diện | Nhiều đặc trưng do luật trong gateway gán sẵn | Nêu trong hạn chế, hoặc tính đặc trưng từ lưu lượng thật |
| GNNExplainer tìm ra cạnh quan trọng | Kết quả hiện gần với chọn ngẫu nhiên và thay đổi mạnh theo seed (bảng 7.2) | Sửa cài đặt, đo lại, luôn kèm dòng đối chứng ngẫu nhiên |
| Attention rollout phản ánh cơ chế chú ý | 65% điểm là khoảng cách đặc trưng so với một mẫu Normal cố định | Mô tả đúng công thức, thêm thí nghiệm tách thành phần |
| Tên Fidelity+ và Fidelity− | Dùng ngược với cách gọi phổ biến | Dùng tên "cần thiết" và "đủ", kèm công thức |
| Báo cáo sự cố giảm 210 cạnh xuống 36 cạnh (82,86%) | Trong gói tin kiểm tra, sáu đồ thị là một cửa sổ 35 cạnh lặp lại với nhiễu khác nhau | Ghi 35 cạnh xuống 6 cạnh, hoặc thu đủ các cửa sổ khác nhau |
| Mọi gói tin đều được quét IP thô | Chỉ báo cáo sự cố được quét; số byte payload rò rỉ được gán bằng 0 trong mã nguồn | Quét tại một điểm chung cho mọi gói, hoặc thu hẹp nhận định |
| Cloud chỉ nhận mã băm của IP | Bản tin heartbeat gửi IP che một phần; lệnh benchmark gửi đồ thị đầy đủ, không cắt và không cộng nhiễu | Sửa mã nguồn, sau đó đo lại |
| Client đã cập nhật mô hình luôn giữ HTTP 200 | Có khoảng 1 đến 2 giây trả lỗi 503 trước khi chặn; 17/22 lượt client chống được tấn công | Báo cáo tỷ lệ và thời gian đo được |
| Ba client là ba miền IoT khác nhau | Cả ba được chia từ một bộ dữ liệu | Gọi là "miền mô phỏng", hoặc dùng dữ liệu khác nhau cho từng client |

## 7. Số đo hiện trạng (mã nguồn chưa sửa)

Các số dưới đây dùng làm mốc so sánh trước khi sửa. Không chép sang Chương 4 nếu mã nguồn hoặc dữ liệu đã thay đổi.

**BẢNG 7.1: Độ chính xác trên 240 đồ thị kiểm thử (%, lấy vòng cuối)**

| Cách huấn luyện | Trung bình ± độ lệch chuẩn | Số seed |
| :--- | :--- | :--- |
| Chỉ client 1 | 84,83 ± 1,58 | 5 |
| Chỉ client 2 | 87,17 ± 1,54 | 5 |
| Chỉ client 3 | 87,33 ± 2,84 | 5 |
| Học liên kết FedAvg | 90,25 ± 1,63 | 5 |
| Học tập trung | 93,33 ± 1,36 | 4 |

Ghi chú: FedAvg hơn client 1 và client 2 ở cả 5 seed, hơn client 3 ở 3 trong 5 seed. FedAvg được mô phỏng trong một chương trình. Macro F1 chưa đo.

**BẢNG 7.2: Chất lượng giải thích khi giữ 30% số cạnh (48 đồ thị tấn công)**

| Phương pháp | Độ tin cậy giảm khi bỏ phần được chọn | Độ tin cậy giảm khi chỉ giữ phần được chọn | Tỷ lệ tìm đúng cạnh tấn công (%) |
| :--- | :--- | :--- | :--- |
| GNNExplainer | 0,144 | 0,452 | 21,8 |
| Attention rollout trong đồ án | 0,331 | 0,507 | 55,1 |
| Chỉ khoảng cách đặc trưng | 0,417 | 0,542 | 60,6 |
| Chọn ngẫu nhiên | 0,161 | 0,367 | 31,4 |

Ghi chú: cột thứ hai càng cao càng tốt, cột thứ ba càng thấp càng tốt. Độ tương đồng giữa các seed của GNNExplainer (Spearman) là 0,223.

**BẢNG 7.3: Thời gian sinh một lời giải thích (ms, trung vị, 30 đồ thị lặp 3 lần)**

| Phương pháp | Edge, 1 luồng | Cloud, 12 luồng | Cloud cộng trễ mạng ước tính |
| :--- | :--- | :--- | :--- |
| GNNExplainer | 445,3 | 531,1 | 554,6 |
| Attention rollout | 3,6 | 4,1 | 27,6 |

Ghi chú: cả hai cấu hình chạy trên cùng một máy (AMD Ryzen 5 5500U). Trễ mạng 23,5 ms được tính bằng công thức của đồ án, không phải số đo. Bảng này chưa đủ để kết luận về edge và cloud thật.

**BẢNG 7.4: Kịch bản mở rộng, tấn công Slowloris sau khi huấn luyện lại**

| Cách tấn công hai client đã cập nhật | Số lượt client chống được |
| :--- | :--- |
| Lần lượt từng client | 15/16 |
| Đồng thời cả hai | 2/6 |

Ghi chú: chạy trên một máy, mạng nội bộ, trong lúc máy còn tải khác. Mô hình nhận ra Slowloris khi kết nối bị giữ khoảng 2 giây, nhưng 8/10 mô hình không nhận ra khi giữ 4 giây.

## 8. Trình tự hoàn thiện

1. Sửa các lỗi làm hỏng chức năng: mất phát hiện tấn công lạ sau `recover`, quên lớp mới sau `fl-round`, trạng thái sai sau `reset`, bỏ qua IP `10.0`, đường dẫn cố định trong manifest, phiên bản thư viện.
2. Sửa GNNExplainer, sau đó chạy cho từng cảnh báo và sau mỗi lần cập nhật mô hình toàn cục.
3. Bỏ việc gửi đồ thị đầy đủ và IP che một phần lên cloud; kiểm tra rò rỉ cho mọi gói tin.
4. Tách tập chọn mô hình khỏi tập kiểm định; tạo dữ liệu khác nhau giữa các miền.
5. Đo thời gian giải thích trên hai máy riêng.
6. Chạy lại thực nghiệm và điền các bảng ở phần 5.
7. Viết toàn văn theo phần 3, sau đó xuất Word.
