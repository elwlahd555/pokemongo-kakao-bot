import base64
import datetime
import json
import os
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
REPO_NAME = os.environ["GITHUB_REPOSITORY"]  # 자동 주입됨 (예: username/repo)

# 주요 키워드 한글 변환 매핑
KEYWORD_MAP = {
    "Spotlight Hour": "스포트라이트 아워",
    "Raid Hour": "레이드 아워",
    "Community Day": "커뮤니티 데이",
    "Max Battle Day": "맥스 배틀 데이",
    "Max Mondays": "맥스 먼데이",
    "Raid Day": "레이드 데이",
    "Research Day": "리서치 데이",
    "Hatch Day": "부화 데이",
    "GO Battle League": "GO 배틀리그",
}


def translate_summary(summary: str) -> str:
  for eng, kor in KEYWORD_MAP.items():
    if eng in summary:
      summary = summary.replace(eng, kor)
  return summary


def get_today_events():
  response = requests.get(ICS_URL, timeout=15)
  response.raise_for_status()
  cal = icalendar.Calendar.from_ical(response.content)

  now_kst = datetime.datetime.now(KST)
  start_of_day = now_kst.replace(hour=0, minute=0, second=0, microsecond=0)
  end_of_day = now_kst.replace(hour=23, minute=59, second=59, microsecond=0)

  events = recurring_ical_events.of(cal).between(start_of_day, end_of_day)
  event_list = []

  for event in events:
    raw_summary = str(event.get("SUMMARY", ""))
    summary = translate_summary(raw_summary)
    dtstart = event.get("DTSTART").dt
    dtend = event.get("DTEND").dt

    # GO Calendar 로컬 고정 이벤트(14:00~17:00)가 UTC로 잘못 기록되는 경우 보정
    if any(
        k in raw_summary
        for k in [
            "Max Battle Day",
            "Community Day",
            "Raid Day",
            "Research Day",
            "Hatch Day",
        ]
    ):
      time_info = "14:00 ~ 17:00"
    elif isinstance(dtstart, datetime.datetime):
      start_str = dtstart.astimezone(KST).strftime("%H:%M")
      end_str = dtend.astimezone(KST).strftime("%H:%M")
      time_info = f"{start_str} ~ {end_str}"
    else:
      time_info = "종일"

    event_list.append(f"• [{time_info}] {summary}")

  # 중복 제거 및 정렬
  return sorted(list(set(event_list)))


def update_github_secret(secret_name: str, secret_value: str):
  """새로 발급된 refresh_token을 GitHub Secrets에 암호화하여 덮어씁니다."""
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

  # 만료 임박 시 새 refresh_token이 응답에 포함됨 -> GitHub Secret 자동 갱신
  if "refresh_token" in res:
    update_github_secret("KAKAO_REFRESH_TOKEN", res["refresh_token"])
    print("새로운 refresh_token으로 GitHub Secret 업데이트 완료")

  return res["access_token"]


def send_kakao_message(text: str):
  access_token = refresh_kakao_token()
  url = "https://kapi.kakao.com/v2/api/talk/memo/default/send"
  headers = {"Authorization": f"Bearer {access_token}"}

  # 카카오톡 텍스트 템플릿 최대 200자 제한 대응 (초과 시 말줄임 처리)
  if len(text) > 195:
    text = text[:192] + "..."

  template = {
      "object_type": "text",
      "text": text,
      "link": {
          "web_url": "https://leekduck.com/events/",
          "mobile_web_url": "https://leekduck.com/events/",
      },
      "button_title": "전체 일정 보기",
  }

  data = {"template_object": json.dumps(template, ensure_ascii=False)}
  res = requests.post(url, headers=headers, data=data, timeout=10)
  res.raise_for_status()
  print("카카오톡 전송 성공:", res.json())


if __name__ == "__main__":
  today_str = datetime.datetime.now(KST).strftime("%m/%d(%a)")
  events = get_today_events()

  if events:
    msg = f"📅 {today_str} 포켓몬 GO 일정\n\n" + "\n".join(events)
  else:
    msg = f"📅 {today_str} 포켓몬 GO 일정\n\n오늘은 예정된 주요 이벤트가 없습니다."

  send_kakao_message(msg)
