import base64
import datetime
import json
import os
import re
from deep_translator import GoogleTranslator
import icalendar
from nacl import encoding, public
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

# 포켓몬/이벤트 고유명사 보정 사전 (번역기 오역 방지용)
CUSTOM_DICT = {
    "Raid Hour": "레이드 아워",
    "Spotlight Hour": "스포트라이트 아워",
    "Max Mondays": "맥스 먼데이",
    "Max Battle Day": "맥스 배틀 데이",
    "Community Day": "커뮤니티 데이",
    "Raid Day": "레이드 데이",
    "Research Day": "리서치 데이",
    "Hatch Day": "부화 데이",
    "GO Battle League": "GO 배틀리그",
    "Pokémon": "포켓몬",
    "Pokemon": "포켓몬",
}


def clean_and_translate(raw_summary: str) -> str:
  # 앞쪽의 [RH], [E], [SH], [MB] 같은 영문 말머리 태그 제거
  text = re.sub(r"^\[[A-Z0-9]+\]\s*", "", raw_summary).strip()

  # 고유명사 1차 치환
  for eng, kor in CUSTOM_DICT.items():
    text = re.sub(re.escape(eng), kor, text, flags=re.IGNORECASE)

  # 구글 번역기로 자연스러운 한국어 변환
  try:
    translated = GoogleTranslator(source="en", target="ko").translate(text)
    return translated if translated else text
  except Exception:
    return text


def get_fixed_local_time(raw_summary: str):
  """GO Calendar에서 UTC로 잘못 기록되는 로컬 고정 시간 이벤트 보정"""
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

    kor_title = clean_and_translate(raw_summary)
    parsed_events.append((time_info, kor_title))

  # 시간순 정렬 (시간 지정 이벤트 우선, 종일 이벤트 후순위)
  parsed_events.sort(key=lambda x: (x[0] == "종일 진행", x[0]))
  return parsed_events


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
    print("새로운 refresh_token으로 GitHub Secret 업데이트 완료")

  return res["access_token"]


def send_kakao_list_message(today_str: str, events: list):
  access_token = refresh_kakao_token()
  url = "https://kapi.kakao.com/v2/api/talk/memo/default/send"
  headers = {"Authorization": f"Bearer {access_token}"}

  # 카카오톡 리스트 템플릿은 최소 2개 ~ 최대 3개(또는 5개) 항목을 깔끔한 카드로 표시
  contents = []
  for time_info, title in events[:5]:
    contents.append({
        "title": title,
        "description": f"⏰ {time_info}",
        "image_url": "https://leekduck.com/assets/img/events/events-default.jpg",
        "image_width": 640,
        "image_height": 640,
        "link": {
            "web_url": "https://leekduck.com/events/",
            "mobile_web_url": "https://leekduck.com/events/",
        },
    })

  # 리스트 템플릿은 최소 2개 아이템이 필수이므로 1개 이하일 경우 안내 아이템 추가
  if len(contents) == 0:
    contents.append({
        "title": "오늘은 예정된 특별 이벤트가 없습니다.",
        "description": "일일 리서치 및 배틀리그 진행",
        "image_url": "https://leekduck.com/assets/img/events/events-default.jpg",
        "link": {
            "web_url": "https://leekduck.com/events/",
            "mobile_web_url": "https://leekduck.com/events/",
        },
    })
  if len(contents) == 1:
    contents.append({
        "title": "전체 주간/월간 일정 확인하기",
        "description": "LeekDuck 이벤트 캘린더 바로가기",
        "image_url": "https://leekduck.com/assets/img/events/events-default.jpg",
        "link": {
            "web_url": "https://leekduck.com/events/",
            "mobile_web_url": "https://leekduck.com/events/",
        },
    })

  header_title = f"📅 {today_str} 포켓몬 GO 일정"
  if len(events) > 5:
    header_title += f" (외 {len(events)-5}건)"

  template = {
      "object_type": "list",
      "header_title": header_title,
      "header_link": {
          "web_url": "https://leekduck.com/events/",
          "mobile_web_url": "https://leekduck.com/events/",
      },
      "contents": contents,
      "button_title": "이벤트 상세 보기",
  }

  data = {"template_object": json.dumps(template, ensure_ascii=False)}
  res = requests.post(url, headers=headers, data=data, timeout=10)
  if res.status_code != 200:
    print("에러 응답:", res.text)
  res.raise_for_status()
  print("카카오톡 리스트 메시지 전송 성공:", res.json())


if __name__ == "__main__":
  weekdays = ["월", "화", "수", "목", "금", "토", "일"]
  now_kst = datetime.datetime.now(KST)
  today_str = f"{now_kst.month}/{now_kst.day}({weekdays[now_kst.weekday()]})"

  events = get_today_events()
  send_kakao_list_message(today_str, events)
