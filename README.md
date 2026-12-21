# FlashCart Orders

Lưu trạng thái đơn hàng và yêu cầu Inventory giữ tồn kho. HTTP request đến Inventory dùng biến `INVENTORY_URL`.

Từ gốc repo, build image bằng Bash.

```bash
docker build -t longppham5/orders:0.1.0 .
```

Deployment và Service của Orders nằm trong `k8s/` và dùng namespace `orders-namespace`. Platform team tạo namespace và chính sách mạng trước khi Argo CD sync. Dữ liệu của service được lưu trên PVC của Platform team.

Khi chạy local, cấu hình `INVENTORY_URL` nếu địa chỉ service phụ thuộc khác với giá trị mặc định trong code.
