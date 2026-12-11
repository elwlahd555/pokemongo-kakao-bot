import os
import json
import math
import datetime
import pytz
import requests
from dateutil import parser as date_parser
from playwright.sync_api import sync_playwright

KST = pytz.timezone("Asia/Seoul")
NOW = datetime.datetime.now(KST)
TODAY_STR = NOW.strftime("%Y-%m-%d")
WEEKDAYS_KO = ["월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일"]
HEADER_DATE = f"{NOW.month}월 {NOW.day}일 {WEEKDAYS_KO[NOW.weekday()]}"

# LeekDuck 실시간 ScrapedData JSON (ScrapedDuck)
LEEKDUCK_EVENTS_URL = "https://raw.githubusercontent.com/bigfoott/ScrapedDuck/data/events.min.json"
LEEKDUCK_RAIDS_URL = "https://raw.githubusercontent.com/bigfoott/ScrapedDuck/data/raids.min.json"

with open("pokemon_db.json", "r", encoding="utf-8") as f:
    POKEMON_DB = json.load(f)


def get_sprite_url(dex: int, shiny: bool = False) -> str:
    base = "https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/pokemon/other/home"
    return f"{base}/shiny/{dex}.png" if shiny else f"{base}/{dex}.png"


def fetch_today_schedule():
    """LeekDuck 실시간 데이터에서 당일 레이드, 맥스배틀, 이벤트 추출"""
    raids_data = requests.get(LEEKDUCK_RAIDS_URL, timeout=15).json()
    events_data = requests.get(LEEKDUCK_EVENTS_URL, timeout=15).json()

    raids = []
    max_battles = []
    active_events = []

    # 1. 현재 활성화된 레이드 / 맥스배틀 파싱
    for r in raids_data:
        name = r.get("name", "")
        tier = str(r.get("tier", ""))
        info = POKEMON_DB.get(name, {
            "ko": name,
            "dex": 0,
            "shiny": r.get("canBeShiny", False),
            "cp20": r.get("combatPower", {}).get("normal", {}).get("max", "-"),
            "cp25": r.get("combatPower", {}).get("boosted", {}).get("max", "-"),
            "counters": []
        })
        item = {
            "name_en": name,
            "ko": info["ko"],
            "dex": info["dex"],
            "shiny": info["shiny"],
            "cp20": info["cp20"],
            "cp25": info["cp25"],
            "is_mega": info.get("is_mega", "Mega" in name),
            "counters": info.get("counters", []),
            "sprite": r.get("image") if info["dex"] == 0 else get_sprite_url(info["dex"], False),
            "shiny_sprite": r.get("image") if info["dex"] == 0 else get_sprite_url(info["dex"], True),
        }
        if "Max" in tier or "Dynamax" in name or "Gigantamax" in name:
            max_battles.append(item)
        elif tier in ["5", "Mega", "Shadow", "Ultra Beast"] or "Mega" in name:
            raids.append(item)

    # 2. 당일 진행 중인 이벤트 및 보너스 파싱
    for ev in events_data:
        try:
            start = date_parser.parse(ev["start"])
            end = date_parser.parse(ev["end"])
            if start.tzinfo is None:
                start = KST.localize(start)
            if end.tzinfo is None:
                end = KST.localize(end)

            if start <= NOW <= end:
                bonuses = []
                if "extraData" in ev and ev["extraData"]:
                    generic = ev["extraData"].get("generic", {})
                    for b in generic.get("bonuses", []):
                        text = b.get("text", "")
                        if text:
                            bonuses.append(text)
                active_events.append({
                    "title": ev.get("name", ""),
                    "type": ev.get("eventType", ""),
                    "end_str": end.strftime("~%m월 %d일 %H시"),
                    "bonuses": bonuses[:5]
                })
        except Exception:
            continue

    return raids, max_battles, active_events


def build_html_pages(raids, max_battles, active_events):
    """
    카카오톡에서 이미지가 잘리지 않도록 1페이지당 최대 6개 카드(2행 3열)로 자동 분할 생성.
    - Page 1: 상단 헤더 + 주요 레이드 최대 6종
    - Page 2+: 나머지 레이드 + 하단 맥스배틀 & 이벤트 혜택
    """
    pages_html = []
    chunk_size = 6
    raid_chunks = [raids[i:i + chunk_size] for i in range(0, len(raids), chunk_size)] or [[]]

    for page_idx, chunk in enumerate(raid_chunks):
        is_first = (page_idx == 0)
        is_last = (page_idx == len(raid_chunks) - 1)

        cards_html = ""
        for boss in chunk:
            counters_html = ""
            for c in boss["counters"][:3]:
                c_img = get_sprite_url(c["dex"], False) if c.get("dex") else ""
                counters_html += f"""
                <div class="counter-item">
                    <img src="{c_img}" onerror="this.style.display='none'"/>
                    <span class="counter-name">{c['ko']}</span>
                </div>
                """

            shiny_badge = '<span class="sparkle">✨</span>' if boss["shiny"] else ""
            mega_icon = '<span class="mega-badge">🧬</span>' if boss["is_mega"] else ""

            cards_html += f"""
            <div class="boss-card">
                {mega_icon}
                <div class="boss-title">{boss['ko']}</div>
                <div class="boss-cp">CP {boss['cp20']} / 날씨부스트 {boss['cp25']}</div>
                <div class="sprites-row">
                    <div class="sprite-box">
                        <img src="{boss['sprite']}" />
                        <span class="tag">일반</span>
                    </div>
                    <div class="counter-label">카운터</div>
                    <div class="sprite-box">
                        {shiny_badge}
                        <img src="{boss['shiny_sprite']}" />
                        <span class="tag">이로치</span>
                    </div>
                </div>
                <div class="counters-row">{counters_html}</div>
            </div>
            """

        header_section = f"""
        <div class="header">
            <div class="sub-top">오늘 포켓몬 GO ({page_idx + 1}/{len(raid_chunks)})</div>
            <div class="main-date">{HEADER_DATE}</div>
            <div class="main-headline">오늘의 레이드 &amp; 이벤트 총정리!</div>
            <div class="time-pills">
                <span class="pill"><b class="green">오전 06:00</b> 레이드 갱신</span>
                <span class="pill"><b class="orange">오후 18:00~19:00</b> 스포트라이트/레이드 아워</span>
            </div>
        </div>
        """ if is_first else f"""
        <div class="header compact">
            <div class="sub-top">오늘 포켓몬 GO 이어서 ({page_idx + 1}/{len(raid_chunks)}) · {HEADER_DATE}</div>
        </div>
        """

        bottom_section = ""
        if is_last:
            mb = max_battles[0] if max_battles else None
            mb_html = f"""
            <div class="bottom-box">
                <div class="box-title">맥스배틀</div>
                <div class="mb-name">{mb['ko']}</div>
                <div class="mb-cp">CP {mb['cp20']} / 날씨부스트 {mb['cp25']}</div>
                <div class="sprites-row">
                    <div class="sprite-box"><img src="{mb['sprite']}"/><span class="tag">일반</span></div>
                    <div class="sprite-box"><img src="{mb['shiny_sprite']}"/><span class="tag">이로치</span></div>
                </div>
            </div>
            """ if mb else """
            <div class="bottom-box">
                <div class="box-title">맥스배틀</div>
                <div class="mb-name">파워스폿 맥스배틀 진행 중</div>
                <div class="mb-cp">주변 파워스폿에서 맥스 파티클 수집</div>
            </div>
            """

            ev = active_events[0] if active_events else {"title": "시즌 이벤트 진행 중", "end_str": "", "bonuses": ["일일 리서치 및 레이드 보너스 적용"]}
            bonus_items = "".join([f"<li>• {b}</li>" for b in ev["bonuses"]]) or "<li>• 이벤트 보너스 적용 중</li>"

            ev_html = f"""
            <div class="bottom-box event-box">
                <div class="box-title">이벤트 혜택</div>
                <div class="ev-title">{ev['title']} <span class="ev-end">{ev['end_str']}</span></div>
                <ul class="bonus-list">{bonus_items}</ul>
            </div>
            """

            bottom_section = f'<div class="bottom-grid">{mb_html}{ev_html}</div>'

        full_html = f"""
        <!DOCTYPE html>
        <html lang="ko">
        <head>
        <meta charset="UTF-8">
        <style>
            @import url('https://fonts.googleapis.com/css2?family=Black+Han+Sans&family=Noto+Sans+KR:wght@500;700;900&display=swap');
            * {{ box-sizing: border-box; margin: 0; padding: 0; }}
            body {{
                width: 1080px;
                background: radial-gradient(circle at top, #1b2c4e 0%, #0b1324 70%, #070b14 100%);
                color: #ffffff;
                font-family: 'Noto Sans KR', sans-serif;
                padding: 28px 32px 34px;
            }}
            .header {{ text-align: center; margin-bottom: 20px; }}
            .header.compact {{ margin-bottom: 14px; }}
            .sub-top {{ font-size: 26px; font-weight: 900; color: #ff6b6b; text-shadow: 0 2px 6px #000; }}
            .main-date {{ font-family: 'Black Han Sans', sans-serif; font-size: 74px; letter-spacing: 2px; line-height: 1.1; text-shadow: 0 4px 10px rgba(0,0,0,0.8); }}
            .main-headline {{ font-family: 'Black Han Sans', sans-serif; font-size: 62px; color: #ffd43b; line-height: 1.15; text-shadow: 0 4px 10px rgba(0,0,0,0.8); margin-bottom: 12px; }}
            .time-pills {{ display: flex; justify-content: center; gap: 14px; }}
            .pill {{ background: rgba(10, 18, 34, 0.9); border: 2px solid #4dabf7; border-radius: 999px; padding: 8px 22px; font-size: 20px; font-weight: 700; }}
            .green {{ color: #69db7c; }}
            .orange {{ color: #ffa94d; }}

            .cards-grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 16px; }}
            .boss-card {{
                position: relative;
                background: linear-gradient(180deg, rgba(28,44,74,0.92) 0%, rgba(16,25,44,0.96) 100%);
                border: 2px solid rgba(165, 216, 255, 0.45);
                border-radius: 20px;
                padding: 14px 12px 12px;
                text-align: center;
                box-shadow: 0 8px 18px rgba(0,0,0,0.45);
            }}
            .mega-badge {{ position: absolute; top: 10px; right: 12px; font-size: 22px; }}
            .boss-title {{ font-size: 28px; font-weight: 900; color: #ffd43b; }}
            .boss-cp {{ font-size: 16px; font-weight: 700; color: #e9ecef; margin-bottom: 6px; }}
            .sprites-row {{ display: flex; align-items: center; justify-content: space-around; margin: 4px 0 8px; }}
            .sprite-box {{ position: relative; display: flex; flex-direction: column; align-items: center; }}
            .sprite-box img {{ width: 92px; height: 92px; object-fit: contain; }}
            .sparkle {{ position: absolute; top: 0; right: -4px; font-size: 18px; }}
            .tag {{ font-size: 13px; font-weight: 700; color: #ced4da; }}
            .counter-label {{ font-size: 16px; font-weight: 900; color: #ffffff; align-self: flex-end; margin-bottom: 2px; }}

            .counters-row {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; background: rgba(8,14,26,0.7); border-radius: 12px; padding: 6px; }}
            .counter-item {{ display: flex; flex-direction: column; align-items: center; }}
            .counter-item img {{ width: 44px; height: 44px; object-fit: contain; }}
            .counter-name {{
                background: #2b3a55; border: 1px solid #5c7cfa; border-radius: 6px;
                font-size: 11px; font-weight: 700; padding: 2px 4px; width: 100%;
                white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
            }}

            .bottom-grid {{ display: grid; grid-template-columns: 1fr 1.35fr; gap: 16px; margin-top: 16px; }}
            .bottom-box {{
                background: linear-gradient(180deg, rgba(28,44,74,0.92) 0%, rgba(16,25,44,0.96) 100%);
                border: 2px solid rgba(165, 216, 255, 0.45);
                border-radius: 20px;
                padding: 16px 20px;
                text-align: center;
            }}
            .box-title {{ font-size: 28px; font-weight: 900; color: #ffd43b; margin-bottom: 4px; }}
            .mb-name {{ font-size: 21px; font-weight: 700; }}
            .mb-cp {{ font-size: 16px; color: #dee2e6; margin-bottom: 6px; }}
            .event-box {{ text-align: left; }}
            .event-box .box-title {{ text-align: center; }}
            .ev-title {{ font-size: 19px; font-weight: 900; color: #ffffff; text-align: center; margin-bottom: 8px; }}
            .ev-end {{ color: #ffa94d; font-size: 16px; }}
            .bonus-list {{ list-style: none; font-size: 16px; line-height: 1.55; color: #f1f3f5; font-weight: 700; }}
        </style>
        </head>
        <body>
            {header_section}
            <div class="cards-grid">{cards_html}</div>
            {bottom_section}
        </body>
        </html>
        """
        pages_html.append(full_html)

    return pages_html


def render_images(pages_html):
    output_files = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1080, "height": 1200}, device_scale_factor=2)
        for idx, html in enumerate(pages_html, start=1):
            filename = f"pogo_guide_{idx}.png"
            page.set_content(html, wait_until="networkidle")
            page.locator("body").screenshot(path=filename)
            output_files.append(filename)
        browser.close()
    return output_files


def refresh_kakao_token():
    """Refresh Token으로 유효한 Access Token 발급"""
    url = "https://kauth.kakao.com/oauth/token"
    data = {
        "grant_type": "refresh_token",
        "client_id": os.environ["KAKAO_REST_API_KEY"],
        "refresh_token": os.environ["KAKAO_REFRESH_TOKEN"],
    }
    if os.environ.get("KAKAO_CLIENT_SECRET"):
        data["client_secret"] = os.environ["KAKAO_CLIENT_SECRET"]

    res = requests.post(url, data=data, timeout=15).json()
    if "access_token" not in res:
        raise RuntimeError(f"카카오 토큰 갱신 실패: {res}")
    return res["access_token"]


def get_zoom_viewer_url(img_filename: str) -> str:
    """확대 보기 뷰어 URL 생성 (캐시 방지용 타임스탬프 포함)"""
    cache_buster = NOW.strftime("%Y%m%d%H%M%S")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if "/" in repo:
        owner, name = repo.split("/", 1)
        return f"https://{owner}.github.io/{name}/?img={img_filename}&v={cache_buster}"
    return "https://leekduck.com/events/"


def upload_and_send_kakao(access_token: str, image_paths: list):
    """분할 생성된 이미지를 카카오에 업로드 후 1장씩 순차 발송 (클릭 시 확대 뷰어 연결)"""
    headers = {"Authorization": f"Bearer {access_token}"}

    if not image_paths:
        raise RuntimeError("발송할 이미지 파일 목록이 비어 있습니다.")

    for idx, img_path in enumerate(image_paths, start=1):
        if not os.path.exists(img_path):
            raise RuntimeError(f"이미지 파일이 존재하지 않습니다: {img_path}")

        with open(img_path, "rb") as f:
            resp = requests.post(
                "https://kapi.kakao.com/v2/api/talk/message/image/upload",
                headers=headers,
                files={"file": f},
                timeout=20,
            )

        if resp.status_code != 200:
            raise RuntimeError(
                f"카카오 이미지 업로드 HTTP 오류 ({idx}페이지): {resp.status_code} - {resp.text}"
            )

        upload_res = resp.json()
        print(f"[DEBUG] {idx}페이지 업로드 응답:", upload_res)

        infos = upload_res.get("infos") or {}
        orig = infos.get("original") or {}
        image_url = orig.get("url")

        if not image_url:
            raise RuntimeError(f"카카오 이미지 업로드 URL 누락 ({idx}페이지): {upload_res}")

        width = int(orig.get("width") or 1080)
        height = int(orig.get("height") or 1200)

        zoom_url = get_zoom_viewer_url(os.path.basename(img_path))

        template = {
            "object_type": "feed",
            "content": {
                "title": f"📅 {HEADER_DATE} 포켓몬 GO 일정 ({idx}/{len(image_paths)})",
                "description": "눌러서 확대 보기 · 오늘의 레이드, 맥스배틀, 이벤트 보너스 안내",
                "image_url": image_url,
                "image_width": width,
                "image_height": height,
                "link": {
                    "web_url": zoom_url,
                    "mobile_web_url": zoom_url,
                },
            },
            "buttons": [
                {
                    "title": "🔍 이미지 확대 보기",
                    "link": {
                        "web_url": zoom_url,
                        "mobile_web_url": zoom_url,
                    },
                }
            ],
        }

        send_resp = requests.post(
            "https://kapi.kakao.com/v2/api/talk/memo/default/send",
            headers=headers,
            data={"template_object": json.dumps(template, ensure_ascii=False)},
            timeout=15,
        )

        if send_resp.status_code != 200:
            raise RuntimeError(
                f"카카오톡 발송 HTTP 오류 ({idx}페이지): {send_resp.status_code} - {send_resp.text}"
            )

        send_res = send_resp.json()
        if send_res.get("result_code") != 0:
            raise RuntimeError(f"카카오톡 메시지 발송 실패 ({idx}페이지): {send_res}")

        print(f"[완료] {idx}/{len(image_paths)} 페이지 발송 성공 -> {zoom_url}")


def find_pokemon_info(name: str, raw_raid: dict):
    if name in POKEMON_DB:
        return POKEMON_DB[name]
    norm = name.lower().replace("-", " ").strip()
    for k, v in POKEMON_DB.items():
        if k.lower().replace("-", " ").strip() == norm:
            return v
    return {
        "ko": name,
        "dex": 0,
        "shiny": raw_raid.get("canBeShiny", False),
        "cp20": raw_raid.get("combatPower", {}).get("normal", {}).get("max", "-"),
        "cp25": raw_raid.get("combatPower", {}).get("boosted", {}).get("max", "-"),
        "is_mega": "mega" in norm,
        "counters": [],
    }


if __name__ == "__main__":
    raids, max_battles, active_events = fetch_today_schedule()
    pages_html = build_html_pages(raids, max_battles, active_events)
    image_files = render_images(pages_html)
    token = refresh_kakao_token()
    upload_and_send_kakao(token, image_files)
