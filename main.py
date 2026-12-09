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
    "Starly": "찌르꼬",
    "Deino": "모노두",
    "Pikachu": "피카츄",
    "Eevee": "이브이",
    "Mewtwo": "뮤츠",
    "Rayquaza": "레쿠쟈",
    "Kyogre": "가이오가",
    "Groudon": "그란돈",
    "Dialga": "디아루가",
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

  # 폰트 로드 (Ubuntu 나눔고딕 볼드/레귤러)
  font_bold_path = "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf"
  font_reg_path = "/usr/share/fonts/truetype/nanum/NanumGothic.ttf"
  font_title = ImageFont.truetype(font_bold_path, 42)
  font_sub = ImageFont.truetype(font_reg_path, 24)
  font_badge = ImageFont.truetype(font_bold_path, 22)
  font_card = ImageFont.truetype(font_bold_path, 27)
  font_footer = ImageFont.truetype(font_reg_path, 20)

  width = 860
  header_h = 175
  footer_h = 65
  card_gap = 22

  # 각 이벤트 텍스트 줄바꿈 미리 계산하여 전체 이미지 높이 동적 결정
  prepared_cards = []
  total_cards_h = 30
  for time_info, title in events:
    wrapped_lines = textwrap.wrap(title, width=26)
    card_h = 80 + len(wrapped_lines) * 38
    prepared_cards.append((time_info, wrapped_lines, card_h))
    total_cards_h += card_h + card_gap

  height = header_h + total_cards_h + footer_h
  img = Image.new("RGB", (width, height), color="#EEF3F8")
  draw = ImageDraw.Draw(img)

  # 1. 상단 네이비 헤더 배너
  draw.rectangle([0, 0, width, header_h], fill="#1B3249")
  draw.rectangle([0, header_h - 6, width, header_h], fill="#D4AF37")
  draw.text(
      (50, 42), "오늘의 포켓몬 GO 일정", font=font_title, fill="#FFFFFF"
  )
  draw.text(
      (52, 106),
      f"{today_str} 데일리 브리핑 (총 {len(events)}건)",
      font=font_sub,
      fill="#F4D06F",
  )

  # 2. 이벤트별 카드 렌더링
  curr_y = header_h + 28
  for time_info, lines, card_h in prepared_cards:
    # 카드 그림자 및 본체
    draw.rounded_rectangle(
        [42, curr_y + 4, width - 38, curr_y + card_h + 4],
        radius=18,
        fill="#D5DEE8",
    )
    draw.rounded_rectangle(
        [40, curr_y, width - 40, curr_y + card_h],
        radius=18,
        fill="#FFFFFF",
        outline="#CBD5E1",
        width=2,
    )

    # 시간 뱃지 (시간 지정은 빨간색, 종일 진행은 남색)
    is_timed = time_info != "종일 진행"
    badge_bg = "#DC2626" if is_timed else "#334155"
    badge_w = 195 if is_timed else 145
    draw.rounded_rectangle(
        [65, curr_y + 20, 65 + badge_w, curr_y + 56], radius=10, fill=badge_bg
    )
    draw.text((80, curr_y + 26), time_info, font=font_badge, fill="#FFFFFF")

    # 이벤트 본문 텍스트
    text_y = curr_y + 72
    for line in lines:
      draw.text((68, text_y), line, font=font_card, fill="#0F172A")
      text_y += 38

    curr_y += card_h + card_gap

  # 3. 하단 푸터
  draw.rectangle([0, height - footer_h, width, height], fill="#1B3249")
  draw.text(
      (50, height - 43),
      "GO Calendar 자동 수집 | 매일 오전 8시 카카오톡 브리핑",
      font=font_footer,
      fill="#CBD5E1",
  )

  img.save(output_path)
  return output_path, width, height


def upload_image_to_github(file_path: str) -> str:
  """생성된 PNG 카드를 저장소에 커밋하고 캐시 우회용 Raw 이미지 URL 반환"""
  with open(file_path, "rb") as f:
    content_b64 = base64.b64encode(f.read()).decode("utf-8")

  api_url = f"https://api.github.com/repos/{REPO_NAME}/contents/daily_card.png"
  headers = {
      "Authorization": f"Bearer {GH_PAT}",
      "Accept": "application/vnd.github+json",
  }

  # 기존 파일 SHA 조회
  get_res = requests.get(api_url, headers=headers, timeout=10)
  sha = get_res.json().get("sha") if get_res.status_code == 200 else None

  payload = {
      "message": "chore: update daily schedule card image",
      "content": content_b64,
  }
  if sha:
    payload["sha"] = sha

  put_res = requests.put(api_url, headers=headers, json=payload, timeout=15)
  put_res.raise_for_status()
  commit_sha = put_res.json()["commit"]["sha"]

  # 커밋 해시 기반 URL을 써야 카카오 서버가 옛날 이미지를 캐시하지 않고 새 이미지를 바로 불러옴
  return f"https://raw.githubusercontent.com/{REPO_NAME}/{commit_sha}/daily_card.png"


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
    today_str: str, image_url: str, img_w: int, img_h: int, event_count: int
):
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
  image_url = upload_image_to_github(img_path)
  time.sleep(2)
  send_kakao_image_card(today_str, image_url, w, h, len(events))
