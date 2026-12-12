# NV16 – Bot điểm tin, video và podcast

Bot lấy RSS, chọn đúng năm tin theo chủ đề, biên tập bằng Ollama và dựng video MP4 cùng tập âm thanh MP3. Bản tin có phụ đề, ảnh bìa, kịch bản và liên kết tới bài gốc. Chủ đề mẫu là **AI và công nghệ**. Đổi nguồn và từ khóa trong `cau-hinh.json` để chọn chủ đề khác.

## Cài đặt trên macOS

Cần Python 3.11 trở lên, `curl`, Ollama đang chạy và eSpeak NG. Chạy trong thư mục mã nguồn:

```sh
brew install espeak-ng
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
ollama pull qwen3:4b
```

`imageio-ffmpeg` cung cấp FFmpeg khi hệ thống chưa cài. Bot dùng eSpeak NG để tổng hợp tiếng Việt và Arial để hiển thị dấu trên các thẻ tin.

## Tạo bản tin

```sh
python bot.py tao --out ban-tin-moi
python bot.py dang --episode ban-tin-moi --dry-run
```

Lệnh đầu tải RSS qua HTTPS, lọc theo ngày và từ khóa, loại URL và tiêu đề gần trùng. Bot báo rõ nếu còn dưới năm tin sau khi lọc. Lệnh thứ hai kiểm tra hai tệp media và mô tả trên máy. Mỗi lần tạo dùng tên thư mục kết quả mới.

| Tệp | Nội dung |
| --- | --- |
| `ban-tin.mp4` | Video H.264 1280 × 720, thẻ tiêu đề và lời đọc |
| `podcast.mp3` | Tập âm thanh với cùng lời đọc |
| `phu-de.srt` | Phụ đề theo thời lượng từng đoạn lời đọc |
| `bia.jpg` | Ảnh bìa |
| `bien-tap.json` | Danh sách tin, ngày, nguồn, link và lời đọc |
| `mo-ta-youtube.txt` | Mô tả, mốc phát và link nguồn |

Nếu đã lưu RSS, dùng `tao --rss-cache THU_MUC --out ban-tin-kiem-thu`. Trong thư mục cache, đặt `01.xml`, `02.xml`, … theo thứ tự nguồn trong cấu hình. Bộ lọc ngày vẫn áp dụng. Dùng cách này để tái hiện lần chạy hoặc khi nguồn tạm thời không truy cập được.

Kiểm tra các tên, con số, mức độ chắc chắn và bối cảnh trong `bien-tap.json` trước khi phát hành. Nếu sửa kịch bản, dựng lại MP4 và MP3 cùng lúc:

```sh
python bot.py dung-lai --script ban-tin-moi/bien-tap.json --out ban-tin-da-ra-soat
```

## Đăng video và tập podcast lên YouTube

1. Cài phần đăng bằng `python -m pip install -r requirements-youtube.txt`.
2. Bật YouTube Data API v3 trong Google Cloud. Tạo OAuth client loại **Desktop app** và lưu tệp JSON tại `.private/oauth.json`. Nếu ứng dụng OAuth ở chế độ thử nghiệm, thêm tài khoản quản lý kênh vào danh sách người thử nghiệm.
3. Tạo podcast hoặc đặt một playlist làm podcast trong YouTube Studio. Lấy ID kênh và ID của playlist đó. Bot xác minh tài khoản OAuth và playlist thuộc đúng kênh.
4. Chạy lệnh sau với ID của bạn. Lần đầu, trình duyệt mở để bạn chọn tài khoản và cấp quyền; token được ghi cục bộ.

```sh
python bot.py dang --episode ban-tin-da-ra-soat \
  --oauth .private/oauth.json --token .private/token.json \
  --channel-id 'ID_KENH' --playlist-id 'ID_PLAYLIST_PODCAST' \
  --privacy private
```

YouTube biểu diễn tập podcast bằng video trong playlist. Bot tải MP4 một lần rồi thêm chính video đó vào playlist. MP3 là bản âm thanh để nghe hoặc phát hành trên dịch vụ podcast hỗ trợ MP3. Chọn `--privacy unlisted` để chia sẻ bằng link hoặc `--privacy public` để đăng công khai.

Muốn chạy cả quy trình bằng một lệnh sau khi đã cấu hình tài khoản và chọn nguồn phù hợp:

```sh
python bot.py chay --out ban-tin-tu-dong \
  --token .private/token.json --channel-id 'ID_KENH' \
  --playlist-id 'ID_PLAYLIST_PODCAST' --privacy private
```

Khi có mã video, bot lưu `xuat-ban.json`. Nếu bước playlist lỗi, chạy lại `dang` cho cùng thư mục và tùy chọn; bot dùng mã video đã lưu. Nếu lần tải trước bị ngắt trước khi nhận mã video, kiểm tra YouTube Studio trước khi tiếp tục để tránh đăng trùng. Giữ tệp OAuth, token và kết quả chạy bên ngoài repo.

## Kiểm thử

`python3 -m unittest -v` kiểm tra RSS/Atom, chọn đủ năm tin và luồng đăng qua API giả lập, gồm lỗi playlist và tiếp tục mà không tải trùng. `dang --dry-run` kiểm tra các tệp thật trên máy mà không cần OAuth.

- [YouTube Data API – OAuth](https://developers.google.com/youtube/data/guides/authentication)
- [YouTube Data API – Tải video](https://developers.google.com/youtube/data/reference/rest/v3/videos/insert)
- [YouTube Studio – Podcast](https://support.google.com/youtube/answer/12751636)
- [Điều khoản RSS VnExpress](https://vnexpress.net/rss)
