import base64
import datetime
import json
import os
import re
import time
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

# 포켓몬 및 주요 리그/이벤트 한글 사전 (번역기 오역 및 영문 잔존 방지)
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
  # 앞쪽 영문 태그([RH], [E], [SH], [MB] 등) 제거
  text = re.sub(r"^\[[A-Z0-9]+\]\s*", "", raw_summary).strip()

  # 1차: 내장 사전으로 주요 포켓몬/이벤트명 치환
  for eng, kor in POKEMON_DICT.items():
    text = re.sub(
        r"\b" + re.escape(eng) + r"\b", kor, text, flags=re.IGNORECASE
    )

  # 영문 알파벳이 남아있으면 구글 번역 API 직접 호출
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
      print("번역 API 예외:", e)

  # 접속사 'and' 정리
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


def send_kakao_chunked_lists(today_str: str, events: list):
  access_token = refresh_kakao_token()
  url = "https://kapi.kakao.com/v2/api/talk/memo/default/send"
  headers = {"Authorization": f"Bearer {access_token}"}

  if not events:
    events = [("일일 진행", "오늘은 예정된 특별 이벤트가 없습니다.")]

  # 카카오 리스트 템플릿은 최대 3개까지 표시되므로, 3개씩 나누어 모든 일정 발송
  chunks = [events[i : i + 3] for i in range(0, len(events), 3)]
  total_pages = len(chunks)

  for page_idx, chunk in enumerate(chunks, start=1):
    contents = []
    for time_info, title in chunk:
      # 제목이 길 경우(예: 8마리 레이드 아워) 앞부분은 시간+이벤트 유형, 설명란에 전체 내용 배치
      if len(title) > 28:
        card_title = f"[{time_info}] {title[:26]}…"
        card_desc = title
      else:
        card_title = title
        card_desc = f"⏰ {time_info}"

      contents.append({
          "title": card_title,
          "description": card_desc,
          "image_url": (
              "https://leekduck.com/assets/img/events/events-default.jpg"
          ),
          "image_width": 640,
          "image_height": 640,
          "link": {
              "web_url": "https://leekduck.com/events/",
              "mobile_web_url": "https://leekduck.com/events/",
          },
      })

    # 리스트 템플릿 최소 2개 필수 조건 충족
    if len(contents) == 1:
      contents.append({
          "title": "전체 주간/월간 일정 보기",
          "description": "LeekDuck 이벤트 페이지 바로가기",
          "image_url": (
              "https://leekduck.com/assets/img/events/events-default.jpg"
          ),
          "link": {
              "web_url": "https://leekduck.com/events/",
              "mobile_web_url": "https://leekduck.com/events/",
          },
      })

    page_suffix = f" ({page_idx}/{total_pages})" if total_pages > 1 else ""
    template = {
        "object_type": "list",
        "header_title": f"📅 {today_str} 포켓몬 GO 일정{page_suffix}",
        "header_link": {
            "web_url": "https://leekduck.com/events/",
            "mobile_web_url": "https://leekduck.com/events/",
        },
        "contents": contents,
        "button_title": "전체 일정 웹에서 보기",
    }

    data = {"template_object": json.dumps(template, ensure_ascii=False)}
    res = requests.post(url, headers=headers, data=data, timeout=10)
    res.raise_for_status()
    print(f"전송 완료 ({page_idx}/{total_pages}):", res.json())
    time.sleep(0.5)


if __name__ == "__main__":
  weekdays = ["월", "화", "수", "목", "금", "토", "일"]
  now_kst = datetime.datetime.now(KST)
  today_str = f"{now_kst.month}/{now_kst.day}({weekdays[now_kst.weekday()]})"

  events = get_today_events()
  send_kakao_chunked_lists(today_str, events)
