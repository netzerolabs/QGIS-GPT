# QGIS-GPT cho ChatGPT

Kết nối riêng qua Secure MCP Tunnel đến tiến trình Python chạy cùng tài khoản với QGIS Desktop. Plugin QGIS Copilot thực thi trên dự án đang mở. Không cần đăng ký CLI khác, mở cổng Internet hoặc đưa khóa vào kho mã.

## 1. Cài trên máy có QGIS

Ví dụ PowerShell cho Windows, dùng Python 3.12 độc lập có Tk, Git và QGIS 3.40. Đóng QGIS trước khi chép. Nếu đã cài QGIS Copilot, kiểm tra phiên bản và sao lưu trước khi cập nhật. Với hồ sơ khác, đổi đường dẫn đích theo thư mục hồ sơ QGIS đang dùng.

```powershell
git clone https://github.com/netzerolabs/QGIS-GPT.git C:\QGIS-GPT
Set-Location C:\QGIS-GPT
$dest = "$env:APPDATA\QGIS\QGIS3\profiles\default\python\plugins\qgis_copilot"
if (Test-Path $dest) { throw "Đã có plugin. Kiểm tra phiên bản trước khi tiếp tục." }
New-Item -ItemType Directory -Force (Split-Path $dest) | Out-Null
Copy-Item -Recurse .\qgis_copilot $dest
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install "mcp==1.29.0"
.\.venv\Scripts\python.exe -m unittest test_chatgpt_adapter
```

Mở một phiên QGIS, vào Plugins → Manage and Install Plugins, bật QGIS Copilot. Mở bản sao dự án. Chạy ở thư mục gốc của repo.

```powershell
.\.venv\Scripts\python.exe chatgpt_mcp.py --check
.\.venv\Scripts\python.exe smoke_chatgpt.py
```

Trên Linux/macOS, chép qgis_copilot vào python/plugins của hồ sơ QGIS. Dùng python3 -m venv .venv và thay đường dẫn Python bằng .venv/bin/python. Bài smoke kiểm tra cả hai cấu hình qua stdio và yêu cầu provider native. Không chạy thay đổi dữ liệu.

## 2. Nối với ChatGPT

Theo [Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels), tạo hoặc chọn tunnel gắn với đúng ChatGPT workspace. Người tạo cần quyền Tunnels Read + Manage. Người dùng và khóa chạy cần Read + Use. Cài [tunnel-client](https://github.com/openai/tunnel-client/releases/latest) cho hệ điều hành phù hợp. Chạy trên cùng máy, cùng người dùng đang mở QGIS. Ví dụ dưới đây giả định có tunnel-client trong PATH và đã nạp CONTROL_PLANE_API_KEY từ kho bí mật cục bộ. Không gửi khóa, endpoint.json hoặc nội dung hồ sơ cho ChatGPT.

```powershell
$cmd = "C:/QGIS-GPT/.venv/Scripts/python.exe C:/QGIS-GPT/chatgpt_mcp.py"
$tunnel = Read-Host "Tunnel ID"
tunnel-client init --sample sample_mcp_stdio_local --profile qgis-read --tunnel-id $tunnel --mcp-command $cmd
tunnel-client doctor --profile qgis-read --explain
tunnel-client run --profile qgis-read
```

Giữ tiến trình chạy. Trong [ChatGPT Plugins](https://chatgpt.com/plugins) chọn **+ → Add custom MCP server → Tunnel**, chọn tunnel, đặt tên **QGIS-GPT**, cấu hình xác thực theo workspace, xem quyền, chọn **Create as a plugin** và cài. Mở cuộc trò chuyện mới. Nếu thiếu tùy chọn, kiểm tra quyền quản trị, Developer mode và liên kết workspace theo [hướng dẫn OpenAI](https://developers.openai.com/plugins/deploy/connect-chatgpt).

Thử câu lệnh “Đọc project_summary, liệt kê các lớp có CRS khác dự án, tra native:buffer bằng processing_catalog và chưa thay đổi dữ liệu.”

## 3. Phân tích, biên tập và xuất bản đồ

Mặc định chỉ có project_summary, qgis_catalog và processing_catalog. Tên lớp, bố cục, phạm vi và thông tin thuật toán có thể chuyển tới ChatGPT. Chỉ dùng với dự án được phép chia sẻ.

Để bật qgis_execute, dừng cấu hình trên bằng Ctrl+C. Chạy lệnh sau trong cùng PowerShell, sau đó cập nhật danh sách công cụ trong ChatGPT hoặc tạo lại kết nối. Dùng riêng cho người vận hành tin cậy, không chia sẻ toàn workspace.

```powershell
tunnel-client init --sample sample_mcp_stdio_local --profile qgis-full --tunnel-id $tunnel --mcp-command "$cmd --full"
tunnel-client doctor --profile qgis-full --explain
tunnel-client run --profile qgis-full
```

Mỗi lệnh thực thi cần duyệt tại máy trong 35 giây. Cửa sổ hiển thị tên và tham số JSON, ký tự Unicode có thể được mã hóa. Từ chối nếu không hiểu lệnh. Công cụ có thể sửa dự án, ghi đè tệp, truy cập mạng, thực thi mã hoặc gửi ảnh và đường dẫn về ChatGPT. Hộp thoại không phải sandbox. Thiếu Tk, không có màn hình, yêu cầu quá dài hoặc hết hạn đều bị từ chối. Dừng tunnel để ngắt kết nối.

| Nhu cầu | Công cụ |
|---|---|
| Kiểm kê | project_summary |
| Tìm công cụ | qgis_catalog với query trống, tăng offset mỗi lần 40, hoặc nhập đúng tên để lấy schema |
| Tra thuật toán | processing_catalog với query hoặc algorithm chính xác |
| Phân tích vector/raster | qgis_execute gọi run_processing theo provider đã cài |
| Xem bản đồ | qgis_execute gọi snapshot_canvas |
| Bố cục in | Tra create_styled_layout, snapshot_layout và export_layout trước khi gọi |

Ví dụ “Kiểm tra lớp điểm trường học. Nếu CRS phù hợp và đơn vị là mét, tạo vùng đệm 500 m bằng native:buffer ra GeoPackage mới, giữ nguyên nguồn, kiểm tra số đối tượng và chụp canvas. Nếu CRS chưa phù hợp hãy dừng và giải thích.”

Chỉ các công cụ plugin đăng ký và provider cài trên máy mới khả dụng. Tệp xuất nằm trên máy QGIS. Giới hạn phản hồi cục bộ 16 MiB, thời gian chờ socket 65 giây. Khi mất kết nối hãy kiểm tra kết quả trước khi thử lại, lệnh có thể vẫn đang chạy. Nếu mất kết nối QGIS, kiểm tra cùng tài khoản, chỉ mở một phiên và chạy lại --check.
