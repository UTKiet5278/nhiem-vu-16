"""Xuất bản video và đưa cùng video vào playlist podcast trên YouTube."""

import fcntl
import hashlib
import json
import os
import re
from tempfile import NamedTemporaryFile

SCOPES = ["https://www.googleapis.com/auth/youtube.force-ssl"]


def write_state(path, state):
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as temporary:
        json.dump(state, temporary, ensure_ascii=False, indent=2)
        temporary.write("\n")
    os.replace(temporary.name, path)


def youtube_client(args):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    if args.token.is_file():
        credentials = Credentials.from_authorized_user_file(str(args.token), SCOPES)
        if not credentials.valid:
            if not credentials.refresh_token:
                raise RuntimeError("Token không có quyền làm mới. Cấp quyền lại với đường dẫn token mới.")
            credentials.refresh(Request())
    else:
        if args.oauth is None or not args.oauth.is_file():
            raise RuntimeError("Cần --oauth trỏ tới JSON của OAuth Desktop khi chạy lần đầu.")
        flow = InstalledAppFlow.from_client_secrets_file(str(args.oauth), SCOPES)
        credentials = flow.run_local_server(port=0)
    args.token.parent.mkdir(parents=True, exist_ok=True)
    write_state(args.token, json.loads(credentials.to_json()))
    return build("youtube", "v3", credentials=credentials, cache_discovery=False)


def check_channel(client, expected):
    response = client.channels().list(part="id", mine=True, maxResults=50).execute()
    if expected not in {item["id"] for item in response.get("items", [])}:
        raise RuntimeError("Kênh cho phép không khớp với tài khoản OAuth. Hãy kiểm tra kênh và token.")


def add_to_playlist(client, playlist, video_id):
    existing = client.playlistItems().list(
        part="id", playlistId=playlist, videoId=video_id, maxResults=1
    ).execute()
    if not existing.get("items"):
        client.playlistItems().insert(part="snippet", body={"snippet": {
            "playlistId": playlist, "resourceId": {"kind": "youtube#video", "videoId": video_id},
        }}).execute()


def check_playlist(client, playlist, channel):
    response = client.playlists().list(part="snippet", id=playlist, maxResults=1).execute()
    if not any(item["snippet"]["channelId"] == channel for item in response.get("items", [])):
        raise RuntimeError("Playlist không tồn tại hoặc không thuộc kênh được phép đăng.")


def validate_credentials(args):
    if not re.fullmatch(r"UC[A-Za-z0-9_-]{22}", args.channel_id):
        raise RuntimeError("--channel-id phải là mã kênh bắt đầu bằng UC.")
    if args.playlist_id and not re.fullmatch(r"[A-Za-z0-9_-]+", args.playlist_id):
        raise RuntimeError("--playlist-id phải là mã playlist, không phải URL.")
    if not args.token.is_file() and (args.oauth is None or not args.oauth.is_file()):
        raise RuntimeError("Cần tệp OAuth Desktop qua --oauth hoặc token đã cấp quyền qua --token.")


def prepare_upload(episode):
    video = episode / "ban-tin.mp4"
    podcast = episode / "podcast.mp3"
    for path in (video, podcast):
        if not path.is_file() or not path.stat().st_size:
            raise RuntimeError(f"Không tìm thấy {path.name} hợp lệ trong thư mục bản tin.")
    metadata = json.loads((episode / "bien-tap.json").read_text(encoding="utf-8"))
    description = (episode / "mo-ta-youtube.txt").read_text(encoding="utf-8")
    if len(description.encode("utf-8")) > 5000:
        raise RuntimeError("Mô tả YouTube vượt 5.000 byte. Hãy rút gọn trước khi đăng.")
    title = f"5 tin {metadata['topic']} | {metadata['date']}"[:100]
    return video, podcast, title, description


def dry_run(args):
    video, podcast, title, _ = prepare_upload(args.episode.resolve())
    print(f"Kiểm tra cục bộ thành công: {title}")
    print(f"Video: {video.name} ({video.stat().st_size} byte)")
    print(f"Podcast: {podcast.name} ({podcast.stat().st_size} byte)")
    print(f"Chế độ dự kiến: {args.privacy}. Chưa gửi yêu cầu tới YouTube.")


def send_to_channel(client, args, media_factory):
    episode = args.episode.resolve()
    video, _, title, description = prepare_upload(episode)
    with video.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()

    state_file = episode / "xuat-ban.json"
    settings = {"channel_id": args.channel_id, "requested_privacy": args.privacy, "sha256": digest}
    with (episode / ".youtube.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        check_channel(client, args.channel_id)
        if args.playlist_id:
            check_playlist(client, args.playlist_id, args.channel_id)
        if state_file.exists():
            state = json.loads(state_file.read_text(encoding="utf-8"))
            if any(state.get(key) != value for key, value in settings.items()):
                raise RuntimeError("Bản tin đã có trạng thái cho video, kênh hoặc chế độ hiển thị khác.")
            video_id = state.get("video_id")
            if not video_id:
                raise RuntimeError("Lần đăng trước chưa có kết quả. Kiểm tra YouTube Studio để tránh đăng trùng.")
        else:
            upload = client.videos().insert(
                part="snippet,status",
                body={
                    "snippet": {"title": title, "description": description, "categoryId": "28",
                                "defaultLanguage": "vi", "defaultAudioLanguage": "vi"},
                    "status": {"privacyStatus": args.privacy, "selfDeclaredMadeForKids": False},
                },
                media_body=media_factory(str(video), mimetype="video/mp4", chunksize=4 * 1024 * 1024,
                                         resumable=True),
            )
            state = {**settings, "video_id": None}
            write_state(state_file, state)
            result = None
            while result is None:
                _, result = upload.next_chunk(num_retries=3)
            video_id = result["id"]
            state["video_id"] = video_id
            state["url"] = f"https://www.youtube.com/watch?v={video_id}"
            state["privacy"] = result.get("status", {}).get("privacyStatus", args.privacy)
            write_state(state_file, state)

        if args.playlist_id:
            add_to_playlist(client, args.playlist_id, video_id)
            state["podcast_playlist"] = args.playlist_id
            write_state(state_file, state)
        return state


def publish(args):
    prepare_upload(args.episode.resolve())
    try:
        from google.auth.exceptions import GoogleAuthError
        from googleapiclient.errors import HttpError
        from googleapiclient.http import MediaFileUpload
    except ImportError as exc:
        raise RuntimeError("Cài gói đăng YouTube bằng pip install -r requirements-youtube.txt.") from exc

    try:
        state = send_to_channel(youtube_client(args), args, MediaFileUpload)
    except GoogleAuthError as exc:
        raise RuntimeError("Không xác thực được OAuth. Kiểm tra quyền của ứng dụng và token.") from exc
    except HttpError as exc:
        raise RuntimeError(f"YouTube Data API trả về HTTP {exc.resp.status}. "
                           "Kiểm tra quyền của kênh, playlist và trạng thái xuất bản.") from exc
    print(f"Video trên YouTube: {state['url']} ({state['privacy']})")
    if args.playlist_id:
        print(f"Video đã có trong playlist podcast: {args.playlist_id}")
