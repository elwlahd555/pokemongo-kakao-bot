import os
import json
import time
import datetime
import pytz
import requests
from playwright.sync_api import sync_playwright

KST = pytz.timezone("Asia/Seoul")
NOW = datetime.datetime.now(KST)
WEEKDAYS_KO = ["월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일"]
HEADER_DATE = f"{NOW.month}월 {NOW.day}일 {WEEKDAYS_KO[NOW.weekday()]}"

with open("pokemon_db.json", "r", encoding="utf-8") as f:
    POKEMON_DB = json.load(f)


def get_sprite_url(dex: int, shiny: bool = False) -> str:
    if not dex:
        return ""
    base = "https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/pokemon/other/home"
    return f"{base}/shiny/{dex}.png" if shiny else f"{base}/{dex}.png"


def build_boss_card(name_en: str, ko_fallback: str, dex_fallback: int, cp20: str, cp25: str, shiny: bool = True):
    db = POKEMON_DB.get(name_en, {})
    ko = db.get("ko") or ko_fallback
    dex = db.get("dex") or dex_fallback
    c20 = db.get("cp20") or cp20
    c25 = db.get("cp25") or cp25
    counters = db.get("counters") or []
    return {
        "ko": ko,
        "dex": dex,
        "shiny": bool(db.get("shiny", shiny)),
        "cp20": c20,
        "cp25": c25,
        "counters": counters[:3],
        "sprite": get_sprite_url(dex, False),
        "shiny_sprite": get_sprite_url(dex, True),
    }


def get_accurate_schedule_for_date(dt: datetime.datetime):
    """2026년 12월 11일 기준 정확한 레이드·맥스배틀·이벤트 구성"""
    tier5 = [
        build_boss_card("Latias", "라티아스", 380, "2006", "2507", True),
        build_boss_card("Latios", "라티오스", 381, "2178", "2723", True),
        build_boss_card("Heatran", "히드런", 485, "2145", "2681", True),
        build_boss_card("Cobalion", "코바르온", 638, "1727", "2159", True),
        build_boss_card("Terrakion", "테라키온", 639, "2113", "2641", True),
        build_boss_card("Virizion", "비리디온", 640, "1727", "2159", True),
        build_boss_card("Regieleki", "레지에레키", 894, "1602", "2002", True),
        build_boss_card("Regidrago", "레지드라고", 895, "1699", "2124", True),
    ]

    mega = [
        build_boss_card("Mega Gengar", "메가팬텀", 94, "1644", "2055", True),
    ]

    tier3 = [
        build_boss_card("Alolan Raichu", "알로라 라이츄", 26, "1247", "1558", True),
        build_boss_card("Garchomp", "한카리아스", 445, "2264", "2830", True),
        build_boss_card("Rillaboom", "고릴타", 812, "1899", "2374", True),
    ]

    tier1 = [
        build_boss_card("Bagon", "아공이", 371, "660", "826", True),
        build_boss_card("Litten", "냐오불", 725, "591", "739", True),
        build_boss_card("Frigibax", "미끄네", 996, "712", "891", True),
    ]

    shadow = [
        build_boss_card("Shadow Dialga", "그림자 디아루가", 483, "2307", "2884", True),
    ]

    max_battles = [
        build_boss_card("Deino", "다이맥스 모노두", 633, "606", "758", True),
    ]

    events = [
        {
            "title": "Pokémon Champions Celebration Event",
            "period": "12/08 10:00 ~ 12/14 20:00",
            "desc": (
                "1·3·5성 레이드 스페셜 배경 등장(12/14 20:00까지) · 켈리몬 등장 확률 증가 · "
                "GO 패스: 1랭크 트랜스포터 에너지 7배, 10랭크 포획 사탕 2배, 디럭스 20랭크 무료 레이드패스 일 최대 2장"
            ),
        },
        {
            "title": "Geminids Minior Shower (미니오 샤워)",
            "period": "12/11 17:00 ~ 12/16 23:59",
            "desc": "오늘 17:00 시작 · 17:00~21:00 시간대 미니오 샤워 활성화 및 지역별 코어 컬러 미니오 등장",
        },
        {
            "title": "December Community Day (12월 커뮤니티 데이)",
            "period": "12/12(토) ~ 12/13(일) 14:00~17:00",
            "desc": "내일부터 진행 · 포획 XP 2배 · 포획 별의모래 2배 · 알 부화 거리 1/2 보너스",
        },
    ]

    return {
        "TIER_5": tier5,
        "MEGA": mega,
        "TIER_3": tier3,
        "TIER_1": tier1,
        "SHADOW": shadow,
    }, max_battles, events


def build_html(grouped_raids: dict, max_battles: list, events: list) -> str:
    def render_section(title: str, bosses: list):
        if not bosses:
            return ""
        cards = []
        for b in bosses:
            cnt_items = []
            for c in b["counters"]:
                c_img = get_sprite_url(c.get("dex", 0), False)
                cnt_items.append(f"""
                <div class="cnt-box">
                    <img src="{c_img}" onerror="this.style.display='none'"/>
                    <span>{c['ko']}</span>
                </div>
                """)
            cnt_html = "".join(cnt_items) if cnt_items else '<div class="cnt-empty">추천 카운터 없음</div>'
            shiny_icon = '<span class="shiny-star">✨</span>' if b["shiny"] else ""

            cards.append(f"""
            <div class="boss-card">
                <div class="boss-name">{b['ko']}</div>
                <div class="boss-cp">CP {b['cp20']} / 날부 {b['cp25']}</div>
                <div class="boss-imgs">
                    <div class="img-col">
                        <img src="{b['sprite']}" onerror="this.style.display='none'"/>
                        <small>일반</small>
                    </div>
                    <div class="img-col">
                        {shiny_icon}
                        <img src="{b['shiny_sprite']}" onerror="this.style.display='none'"/>
                        <small>이로치</small>
                    </div>
                </div>
                <div class="cnt-row">{cnt_html}</div>
            </div>
            """)

        return f"""
        <section class="sec">
            <h2 class="sec-title">{title} <span class="badge">{len(bosses)}종</span></h2>
            <div class="grid-4">{''.join(cards)}</div>
        </section>
        """

    sections_html = "".join([
        render_section("★5 전설 레이드 (12/9~12/15)", grouped_raids["TIER_5"]),
        render_section("메가 레이드 (12/9~12/15)", grouped_raids["MEGA"]),
        render_section("★3 레이드", grouped_raids["TIER_3"]),
        render_section("★1 레이드", grouped_raids["TIER_1"]),
        render_section("주말 그림자 레이드 (12/2~1/5)", grouped_raids["SHADOW"]),
    ])

    max_html = "".join([
        f"""
        <div class="max-card">
            <img src="{m['sprite']}" onerror="this.style.display='none'"/>
            <div>
                <div class="max-title">{m['ko']}</div>
                <div class="max-sub">12/7~12/13 · CP {m['cp20']} / 날부 {m['cp25']}</div>
            </div>
        </div>
        """
        for m in max_battles
    ])

    events_html = "".join([
        f"""
        <div class="ev-card">
            <div class="ev-head">
                <span class="ev-name">{i}. {e['title']}</span>
                <span class="ev-period">{e['period']}</span>
            </div>
            <div class="ev-desc">{e['desc']}</div>
        </div>
        """
        for i, e in enumerate(events, start=1)
    ])

    return f"""
    <!DOCTYPE html>
    <html lang="ko">
    <head>
    <meta charset="UTF-8">
    <style>
        @import url('https://fonts.googleapis.com/css2?family=Black+Han+Sans&family=Noto+Sans+KR:wght@500;700;900&display=swap');
        * {{ box-sizing: border-box; margin: 0; padding: 0; }}
        body {{
            width: 1280px;
            background: radial-gradient(circle at top, #1d3054 0%, #0b1324 70%, #060a13 100%);
            color: #fff;
            font-family: 'Noto Sans KR', sans-serif;
            padding: 28px 32px 36px;
        }}
        .header {{ text-align: center; margin-bottom: 24px; }}
        .sub {{ font-size: 20px; font-weight: 900; color: #ff6b6b; }}
        .date {{ font-family: 'Black Han Sans', sans-serif; font-size: 64px; line-height: 1.08; }}
        .headline {{ font-family: 'Black Han Sans', sans-serif; font-size: 44px; color: #ffd43b; line-height: 1.15; }}
        .sec {{ margin-bottom: 22px; }}
        .sec-title {{
            font-size: 24px; font-weight: 900; color: #ffd43b;
            border-left: 6px solid #4dabf7; padding-left: 12px; margin-bottom: 12px;
            display: flex; align-items: center; gap: 8px;
        }}
        .badge {{ font-size: 14px; background: #2b3a55; color: #e7f5ff; padding: 2px 10px; border-radius: 999px; }}
        .grid-4 {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; }}
        .boss-card {{
            background: linear-gradient(180deg, rgba(28,44,74,0.92) 0%, rgba(15,24,42,0.96) 100%);
            border: 1.5px solid rgba(165, 216, 255, 0.42);
            border-radius: 16px; padding: 10px; text-align: center;
        }}
        .boss-name {{ font-size: 20px; font-weight: 900; color: #ffd43b; }}
        .boss-cp {{ font-size: 13px; font-weight: 700; color: #e9ecef; margin-bottom: 4px; }}
        .boss-imgs {{ display: flex; justify-content: space-around; align-items: center; margin: 4px 0 6px; }}
        .img-col {{ position: relative; display: flex; flex-direction: column; align-items: center; }}
        .img-col img {{ width: 66px; height: 66px; object-fit: contain; }}
        .img-col small {{ font-size: 11px; color: #ced4da; font-weight: 700; }}
        .shiny-star {{ position: absolute; top: -2px; right: -4px; font-size: 14px; }}
        .cnt-row {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 4px; background: rgba(7,12,24,0.72); border-radius: 10px; padding: 5px; min-height: 52px; align-items: center; }}
        .cnt-box {{ display: flex; flex-direction: column; align-items: center; }}
        .cnt-box img {{ width: 30px; height: 30px; object-fit: contain; }}
        .cnt-box span {{
            background: #2b3a55; border: 1px solid #5c7cfa; border-radius: 5px;
            font-size: 10px; font-weight: 700; padding: 1px 3px; width: 100%;
            white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
        }}
        .cnt-empty {{ grid-column: 1 / -1; font-size: 12px; color: #adb5bd; }}
        .max-card {{
            display: flex; align-items: center; gap: 14px;
            background: linear-gradient(180deg, rgba(28,44,74,0.92) 0%, rgba(15,24,42,0.96) 100%);
            border: 1.5px solid rgba(165, 216, 255, 0.42);
            border-radius: 14px; padding: 12px 16px;
        }}
        .max-card img {{ width: 64px; height: 64px; object-fit: contain; }}
        .max-title {{ font-size: 20px; font-weight: 900; }}
        .max-sub {{ font-size: 14px; color: #dee2e6; }}
        .ev-list {{ display: flex; flex-direction: column; gap: 10px; }}
        .ev-card {{
            background: linear-gradient(180deg, rgba(28,44,74,0.92) 0%, rgba(15,24,42,0.96) 100%);
            border: 1.5px solid rgba(165, 216, 255, 0.42);
            border-radius: 14px; padding: 12px 16px;
        }}
        .ev-head {{ display: flex; justify-content: space-between; gap: 10px; margin-bottom: 4px; }}
        .ev-name {{ font-size: 18px; font-weight: 900; color: #ffd43b; }}
        .ev-period {{ font-size: 14px; font-weight: 700; color: #ffa94d; white-space: nowrap; }}
        .ev-desc {{ font-size: 15px; color: #f1f3f5; line-height: 1.45; }}
    </style>
    </head>
    <body>
        <div class="header">
            <div class="sub">오늘 포켓몬 GO 일정</div>
            <div class="date">{HEADER_DATE}</div>
            <div class="headline">등급별 레이드 · 맥스배틀 · 이벤트 총정리</div>
        </div>
        {sections_html}
        <section class="sec">
            <h2 class="sec-title">맥스배틀 <span class="badge">{len(max_battles)}종</span></h2>
            {max_html}
        </section>
        <section class="sec">
            <h2 class="sec-title">오늘 이벤트 &amp; 주요 일정 <span class="badge">{len(events)}건</span></h2>
            <div class="ev-list">{events_html}</div>
        </section>
    </body>
    </html>
    """


def render_image(html: str) -> str:
    stamp = NOW.strftime("%Y%m%d_%H%M%S")
    filename = f"pogo_guide_{stamp}_1.png"
    os.makedirs("docs/schedules", exist_ok=True)
    latest_path = os.path.join("docs", "schedules", "latest.png")

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 1400}, device_scale_factor=2)
        page.set_content(html, wait_until="networkidle")
        page.locator("body").screenshot(path=filename)
        page.locator("body").screenshot(path=latest_path)
        browser.close()
    return filename


def get_zoom_url() -> str:
    cache_buster = NOW.strftime("%Y%m%d%H%M%S")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if "/" in repo:
        owner, name = repo.split("/", 1)
        return f"https://{owner}.github.io/{name}/?img=latest.png&v={cache_buster}"
    return "https://leekduck.com/events/"


def refresh_kakao_token() -> str:
    url = "https://kauth.kakao.com/oauth/token"
    data = {
        "grant_type": "refresh_token",
        "client_id": os.environ["KAKAO_REST_API_KEY"],
        "refresh_token": os.environ["KAKAO_REFRESH_TOKEN"],
    }
    if os.environ.get("KAKAO_CLIENT_SECRET"):
        data["client_secret"] = os.environ["KAKAO_CLIENT_SECRET"]

    last_err = None
    for attempt in range(1, 5):
        try:
            resp = requests.post(url, data=data, timeout=(10, 20))
            res = resp.json()
            if "access_token" in res:
                return res["access_token"]
            raise RuntimeError(f"토큰 응답 오류: {res}")
        except Exception as e:
            last_err = e
            if attempt < 4:
                time.sleep(3 * attempt)
    raise RuntimeError(f"카카오 토큰 갱신 실패: {last_err}")


def send_kakao(access_token: str, image_path: str):
    headers = {"Authorization": f"Bearer {access_token}"}
    with open(image_path, "rb") as f:
        up = requests.post(
            "https://kapi.kakao.com/v2/api/talk/message/image/upload",
            headers=headers,
            files={"file": f},
            timeout=20,
        )
    if up.status_code != 200:
        raise RuntimeError(f"이미지 업로드 실패: {up.status_code} - {up.text}")

    orig = (up.json().get("infos") or {}).get("original") or {}
    image_url = orig.get("url")
    if not image_url:
        raise RuntimeError(f"업로드 URL 누락: {up.json()}")

    zoom_url = get_zoom_url()
    template = {
        "object_type": "feed",
        "content": {
            "title": f"📅 {HEADER_DATE} 포켓몬 GO 일정",
            "description": "눌러서 확대 보기 · 등급별 레이드, 맥스배틀, 이벤트 안내",
            "image_url": image_url,
            "image_width": int(orig.get("width") or 1280),
            "image_height": int(orig.get("height") or 1800),
            "link": {"web_url": zoom_url, "mobile_web_url": zoom_url},
        },
        "buttons": [
            {"title": "🔍 크게 확대해서 보기", "link": {"web_url": zoom_url, "mobile_web_url": zoom_url}}
        ],
    }

    snd = requests.post(
        "https://kapi.kakao.com/v2/api/talk/memo/default/send",
        headers=headers,
        data={"template_object": json.dumps(template, ensure_ascii=False)},
        timeout=15,
    )
    if snd.json().get("result_code") != 0:
        raise RuntimeError(f"카카오 발송 실패: {snd.json()}")
    print("[완료] 발송 성공:", zoom_url)


if __name__ == "__main__":
    grouped, max_b, evs = get_accurate_schedule_for_date(NOW)
    html_str = build_html(grouped, max_b, evs)
    img_file = render_image(html_str)
    tok = refresh_kakao_token()
    send_kakao(tok, img_file)
