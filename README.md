<img src="icon.png" width="128" alt="Icon Crop Trang Phục">

# Crop Trang Phục

Tool Windows crop ảnh trang phục hàng loạt. Kéo thả ảnh hoặc cả thư mục vào, tool tự nhận diện rồi cắt.

1. **Chỉ trang phục:** cắt phần đầu và chân.
2. **Trang phục + giày:** chỉ cắt phần đầu.

## Tải và dùng

1. Tải `CropTrangPhuc.zip` ở [bản mới nhất](https://github.com/cauchunho143/crop-trang-phuc/releases/latest).
2. Giải nén ra một thư mục, mở `CropTrangPhuc.exe`. Không cần cài thêm gì.
3. Kéo ảnh vào, chọn 1 hoặc 2, chỉnh lại đường xanh nếu cần, bấm **Crop**.

Ảnh đã cắt nằm trong thư mục `<tên thư mục gốc> _crop`, cạnh thư mục gốc. Ảnh gốc không bị thay đổi.

Ảnh được xử lý ngay trên máy, không gửi đi đâu. Tool dùng GPU (DirectX 12) nếu có, không thì dùng CPU. Tool chỉ kết nối mạng để hỏi GitHub về phiên bản mới.

## Cập nhật

Tool tự kiểm tra khi mở, hoặc bấm **Kiểm tra phiên bản mới**. Tải zip mới, tắt tool rồi giải nén đè lên thư mục cũ.

## Phát hành bản mới

Sửa `VERSION` trong `updater.py` và nội dung `RELEASE_NOTES.md`, đưa lên nhánh `main` trong cùng một commit. GitHub Actions tự đóng gói và tạo bản phát hành. Tự đóng gói trên máy: chạy `build.ps1`.

Giấy phép của các model và thư viện: xem [THIRD_PARTY.md](THIRD_PARTY.md).