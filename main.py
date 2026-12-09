import base64
import datetime
import json
import os
import re
import textwrap
import time
import icalendar
from nacl import encoding, public
from PIL import Image, ImageDraw, ImageFont
import pytz
import recurring_ical_events
import requests

KST = pytz.timezone("Asia/Seoul")
ICS_URL = (
    "https://github.com/othyn/go-calendar/releases/latest/download/gocal.ics"
)

REST_API_KEY = os.environ["KAKAO_REST_API_KEY"]
REFRESH_TOKEN = os.environ["KAKAO_REFRESH_TOKEN"]
GH_PAT = os.environ["GH_PAT"]
REPO_NAME = os.environ["GITHUB_REPOSITORY"]

POKEMON_DICT = {
    "Latias": "라티아스",
    "Latios": "라티오스",
    "Heatran": "히드런",
    "Cobalion": "코바르온",
    "Terrakion": "테라키온",
    "Virizion": "비리디온",
    "Regieleki": "레지에레키",
    "Regidrago": "레지드래고",
    "Dialga": "디아루가",
    "Shadow Dialga": "그림자 디아루가",
    "Shadow Raids": "그림자 레이드",
    "Mega Gengar": "메가 팬텀",
    "Gengar": "팬텀",
    "Starly": "찌르꼬",
    "Deino": "모노두",
    "Pikachu": "피카츄",
    "Eevee": "이브이",
    "Mewtwo": "뮤츠",
    "Rayquaza": "레쿠쟈",
    "Kyogre": "가이오가",
    "Groudon": "그란돈",
    "Palkia": "펄기아",
    "Giratina": "기라티나",
    "Reshiram": "레시라무",
    "Zekrom": "제크로무",
    "Kyurem": "큐레무",
    "Xerneas": "제르네아스",
    "Yveltal": "이벨타르",
    "Zacian": "자시안",
    "Zamazenta": "자마젠타",
    "Necrozma": "네크로즈마",
    "Raid Hour": "레이드 아워",
    "Spotlight Hour": "스포트라이트 아워",
    "Max Mondays": "맥스 먼데이",
    "Max Monday": "맥스 먼데이",
    "Max Battle Day": "맥스 배틀 데이",
    "Community Day": "커뮤니티 데이",
    "Raid Day": "레이드 데이",
    "Research Day": "리서치 데이",
    "Hatch Day": "부화 데이",
    "GO Battle League": "GO 배틀리그",
    "Great League": "슈퍼리그",
    "Ultra League": "하이퍼리그",
    "Master League": "마스터리그",
    "Mega Edition": "메가 에디션",
    "Mountain Cup": "마운틴 컵",
    "Celebration Event": "기념 이벤트",
    "Timed Research": "시간제한 리서치",
    "GO Pass": "GO 패스",
    "Pokémon": "포켓몬",
    "Pokemon": "포켓몬",
}


def translate_to_korean(raw_summary: str) -> str:
  text = re.sub(r"^\[[A-Z0-9]+\]\s*", "", raw_summary).strip()
  for eng, kor in POKEMON_DICT.items():
    text = re.sub(
        r"\b" + re.escape(eng) + r"\b", kor, text, flags=re.IGNORECASE
    )

  if re.search(r"[a-zA-Z]{2,}", text):
    try:
      res = requests.get(
          "https://translate.googleapis.com/translate_a/single",
          params={
              "client": "gtx",
              "sl": "en",
              "tl": "ko",
              "dt": "t",
              "q": text,
          },
          timeout=8,
      ).json()
      translated = "".join([part[0] for part in res[0] if part[0]])
      if translated:
        text = translated
    except Exception as e:
      print("번역 예외:", e)

  text = re.sub(r"\s+and\s+", ", ", text, flags=re.IGNORECASE)
  return text.strip()


def get_fixed_local_time(raw_summary: str):
  lower = raw_summary.lower()
  if any(
      k in lower
      for k in [
          "raid hour",
          "spotlight hour",
          "max monday",
          "[rh]",
          "[sh]",
          "[mm]",
      ]
  ):
    return "18:00 ~ 19:00"
  if any(
      k in lower
      for k in [
          "community day",
          "max battle day",
          "raid day",
          "research day",
          "hatch day",
          "[cd]",
          "[mb]",
          "[rd]",
      ]
  ):
    return "14:00 ~ 17:00"
  return None


def get_today_events():
  response = requests.get(ICS_URL, timeout=15)
  response.raise_for_status()
  cal = icalendar.Calendar.from_ical(response.content)

  now_kst = datetime.datetime.now(KST)
  start_of_day = now_kst.replace(hour=0, minute=0, second=0, microsecond=0)
  end_of_day = now_kst.replace(hour=23, minute=59, second=59, microsecond=0)

  events = recurring_ical_events.of(cal).between(start_of_day, end_of_day)
  parsed_events = []
  seen_titles = set()

  for event in events:
    raw_summary = str(event.get("SUMMARY", "")).strip()
    if not raw_summary or raw_summary in seen_titles:
      continue
    seen_titles.add(raw_summary)

    dtstart = event.get("DTSTART").dt
    dtend = event.get("DTEND").dt

    fixed_time = get_fixed_local_time(raw_summary)
    if fixed_time:
      time_info = fixed_time
    elif isinstance(dtstart, datetime.datetime):
      start_str = dtstart.astimezone(KST).strftime("%H:%M")
      end_str = dtend.astimezone(KST).strftime("%H:%M")
      time_info = f"{start_str} ~ {end_str}"
    else:
      time_info = "종일 진행"

    kor_title = translate_to_korean(raw_summary)
    parsed_events.append((time_info, kor_title))

  parsed_events.sort(key=lambda x: (x[0] == "종일 진행", x[0]))
  return parsed_events


def create_schedule_image(
    today_str: str, events: list, output_path="daily_card.png"
):
  if not events:
    events = [("일일 진행", "오늘은 예정된 특별 이벤트가 없습니다.")]

  font_bold_path = "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf"
  font_reg_path = "/usr/share/fonts/truetype/nanum/NanumGothic.ttf"

  # 1000x1000 정사각형 캔버스 (카톡 말풍선에서 위아래 크롭 없음)
  width, height = 1000, 1000
  img = Image.new("RGB", (width, height), color="#EEF3F8")
  draw = ImageDraw.Draw(img)

  # 1. 상단 헤더 (높이 130px)
  header_h = 130
  draw.rectangle([0, 0, width, header_h], fill="#1B3249")
  draw.rectangle([0, header_h - 6, width, header_h], fill="#D4AF37")

  font_title = ImageFont.truetype(font_bold_path, 38)
  font_sub = ImageFont.truetype(font_reg_path, 22)
  draw.text(
      (40, 26),
      f"오늘의 포켓몬 GO 일정  |  {today_str}",
      font=font_title,
      fill="#FFFFFF",
  )
  draw.text(
      (42, 78),
      f"총 {len(events)}건의 이벤트 진행 중 (매일 오전 8시 자동 브리핑)",
      font=font_sub,
      fill="#F4D06F",
  )

  # 2. 2열 그리드 카드 배치 (최대 10~12건까지 한 화면에 수용)
  footer_h = 46
  usable_h = height - header_h - footer_h - 30
  cols = 2
  rows = (len(events) + 1) // 2
  rows = max(rows, 3)

  gap_x, gap_y = 20, 14
  margin_x = 32
  card_w = (width - margin_x * 2 - gap_x) // cols
  card_h = min(155, (usable_h - gap_y * (rows - 1)) // rows)

  # 카드 높이에 맞춰 폰트 크기 자동 조절
  text_size = 21 if card_h >= 135 else 18
  badge_size = 17 if card_h >= 135 else 15
  wrap_chars = 21 if card_h >= 135 else 24

  font_badge = ImageFont.truetype(font_bold_path, badge_size)
  font_card = ImageFont.truetype(font_bold_path, text_size)

  start_y = header_h + 18
  for idx, (time_info, title) in enumerate(events[:12]):
    r = idx // cols
    c = idx % cols
    x1 = margin_x + c * (card_w + gap_x)
    y1 = start_y + r * (card_h + gap_y)
    x2 = x1 + card_w
    y2 = y1 + card_h

    # 카드 배경
    draw.rounded_rectangle(
        [x1 + 2, y1 + 3, x2 + 2, y2 + 3], radius=14, fill="#D5DEE8"
    )
    draw.rounded_rectangle(
        [x1, y1, x2, y2],
        radius=14,
        fill="#FFFFFF",
        outline="#CBD5E1",
        width=2,
    )

    # 시간 뱃지
    is_timed = time_info != "종일 진행"
    badge_bg = "#DC2626" if is_timed else "#334155"
    badge_w = 148 if is_timed else 108
    badge_h = 28 if card_h >= 135 else 24
    draw.rounded_rectangle(
        [x1 + 16, y1 + 12, x1 + 16 + badge_w, y1 + 12 + badge_h],
        radius=8,
        fill=badge_bg,
    )
    draw.text(
        (x1 + 26, y1 + 16), time_info, font=font_badge, fill="#FFFFFF"
    )

    # 이벤트명 (최대 3줄까지 표시)
    lines = textwrap.wrap(title, width=wrap_chars)[:3]
    text_y = y1 + 16 + badge_h + 8
    line_step = text_size + 6
    for line in lines:
      draw.text((x1 + 18, text_y), line, font=font_card, fill="#0F172A")
      text_y += line_step

  # 3. 하단 푸터
  font_footer = ImageFont.truetype(font_reg_path, 18)
  draw.rectangle([0, height - footer_h, width, height], fill="#1B3249")
  draw.text(
      (40, height - 33),
      "자료 출처: LeekDuck Calendar | 이미지를 터치하면 원본 크기로 열립니다",
      font=font_footer,
      fill="#CBD5E1",
  )

  img.save(output_path)
  return output_path, width, height

def upload_image_to_kakao(access_token: str, file_path: str) -> str:
  """카카오톡 공식 서버에 이미지를 직접 업로드하고 CDN URL 반환"""
  url = "https://kapi.kakao.com/v2/api/talk/message/image/upload"
  headers = {"Authorization": f"Bearer {access_token}"}
  with open(file_path, "rb") as f:
    res = requests.post(url, headers=headers, files={"file": f}, timeout=15)
  res.raise_for_status()
  return res.json()["infos"]["original"]["url"]


def update_github_secret(secret_name: str, secret_value: str):
  headers = {
      "Authorization": f"Bearer {GH_PAT}",
      "Accept": "application/vnd.github+json",
  }
  pub_key_url = (
      f"https://api.github.com/repos/{REPO_NAME}/actions/secrets/public-key"
  )
  pub_res = requests.get(pub_key_url, headers=headers, timeout=10).json()

  public_key = public.PublicKey(
      pub_res["key"].encode("utf-8"), encoding.Base64Encoder()
  )
  sealed_box = public.SealedBox(public_key)
  encrypted = base64.b64encode(
      sealed_box.encrypt(secret_value.encode("utf-8"))
  ).decode("utf-8")

  secret_url = (
      f"https://api.github.com/repos/{REPO_NAME}/actions/secrets/{secret_name}"
  )
  payload = {"encrypted_value": encrypted, "key_id": pub_res["key_id"]}
  requests.put(secret_url, headers=headers, json=payload, timeout=10)


def refresh_kakao_token() -> str:
  url = "https://kauth.kakao.com/oauth/token"
  data = {
      "grant_type": "refresh_token",
      "client_id": REST_API_KEY,
      "refresh_token": REFRESH_TOKEN,
  }
  res = requests.post(url, data=data, timeout=10).json()

  if "access_token" not in res:
    raise RuntimeError(f"토큰 갱신 실패: {res}")

  if "refresh_token" in res:
    update_github_secret("KAKAO_REFRESH_TOKEN", res["refresh_token"])

  return res["access_token"]


def send_kakao_image_card(
    access_token: str,
    today_str: str,
    image_url: str,
    img_w: int,
    img_h: int,
    event_count: int,
):
  url = "https://kapi.kakao.com/v2/api/talk/memo/default/send"
  headers = {"Authorization": f"Bearer {access_token}"}
  # (아래 template 내용은 기존과 동일)
  access_token = refresh_kakao_token()
  url = "https://kapi.kakao.com/v2/api/talk/memo/default/send"
  headers = {"Authorization": f"Bearer {access_token}"}

  template = {
      "object_type": "feed",
      "content": {
          "title": f"📅 {today_str} 포켓몬 GO 일정 (총 {event_count}건)",
          "description": "위 이미지를 누르면 전체 일정을 크게 볼 수 있습니다.",
          "image_url": image_url,
          "image_width": img_w,
          "image_height": img_h,
          "link": {
              "web_url": image_url,
              "mobile_web_url": image_url,
          },
      },
      "buttons": [
          {
              "title": "이미지 크게 보기",
              "link": {
                  "web_url": image_url,
                  "mobile_web_url": image_url,
              },
          },
          {
              "title": "LeekDuck 웹 보기",
              "link": {
                  "web_url": "https://leekduck.com/events/",
                  "mobile_web_url": "https://leekduck.com/events/",
              },
          },
      ],
  }

  data = {"template_object": json.dumps(template, ensure_ascii=False)}
  res = requests.post(url, headers=headers, data=data, timeout=10)
  res.raise_for_status()
  print("카카오톡 이미지 카드 전송 성공:", res.json())


if __name__ == "__main__":
  weekdays = ["월", "화", "수", "목", "금", "토", "일"]
  now_kst = datetime.datetime.now(KST)
  today_str = (
      f"{now_kst.month}월 {now_kst.day}일 ({weekdays[now_kst.weekday()]})"
  )

  events = get_today_events()
  img_path, w, h = create_schedule_image(today_str, events)
  access_token = refresh_kakao_token()
  image_url = upload_image_to_kakao(access_token, img_path)
  send_kakao_image_card(access_token, today_str, image_url, w, h, len(events))
