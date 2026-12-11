import os
import json
import time
import datetime
import pytz
import requests
from dateutil import parser as date_parser
from playwright.sync_api import sync_playwright

KST = pytz.timezone("Asia/Seoul")
NOW = datetime.datetime.now(KST)
WEEKDAYS_KO = ["월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일"]
HEADER_DATE = f"{NOW.month}월 {NOW.day}일 {WEEKDAYS_KO[NOW.weekday()]}"

LEEKDUCK_EVENTS_URL = "https://raw.githubusercontent.com/bigfoott/ScrapedDuck/data/events.min.json"
LEEKDUCK_RAIDS_URL = "https://raw.githubusercontent.com/bigfoott/ScrapedDuck/data/raids.min.json"

with open("pokemon_db.json", "r", encoding="utf-8") as f:
    POKEMON_DB = json.load(f)


def get_sprite_url(dex: int, shiny: bool = False) -> str:
    if not dex:
        return ""
    base = "https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/pokemon/other/home"
    return f"{base}/shiny/{dex}.png" if shiny else f"{base}/{dex}.png"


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


def classify_tier(tier_raw: str, name: str, is_mega: bool) -> str:
    t = str(tier_raw).lower().strip()
    if "shadow" in t or "shadow" in name.lower():
        return "SHADOW"
    if is_mega or "mega" in t or t in ["4", "tier-4", "level 4"]:
        return "MEGA"
    if t in ["5", "tier-5", "level 5", "legendary", "ultra beast"]:
        return "TIER_5"
    if t in ["3", "tier-3", "level 3"]:
        return "TIER_3"
    return "TIER_1"


def make_boss_item(name: str, tier_key: str, raw_raid: dict = None):
    raw_raid = raw_raid or {}
    info = find_pokemon_info(name, raw_raid)
    dex = info.get("dex", 0)
    is_mega = bool(info.get("is_mega") or ("mega" in name.lower()))
    badge_map = {
        "TIER_5": "★5 전설",
        "MEGA": "MEGA",
        "TIER_3": "★3",
        "TIER_1": "★1",
        "SHADOW": "그림자",
        "MAX": "맥스배틀",
    }
    return {
        "name_en": name,
        "ko": info.get("ko", name),
        "dex": dex,
        "shiny": bool(info.get("shiny", raw_raid.get("canBeShiny", False))),
        "cp20": info.get("cp20", "-"),
        "cp25": info.get("cp25", "-"),
        "is_mega": is_mega,
        "tier_key": tier_key,
        "tier_badge": badge_map.get(tier_key, "RAID"),
        "counters": info.get("counters", []),
        "sprite": raw_raid.get("image") if dex == 0 else get_sprite_url(dex, False),
        "shiny_sprite": raw_raid.get("image") if dex == 0 else get_sprite_url(dex, True),
    }


def fetch_today_schedule():
    """등급별 레이드, 그림자 레이드, 맥스배틀, 이벤트, 스포트라이트 아워, 커뮤니티 데이 수집"""
    grouped_raids = {
        "TIER_5": [],
        "MEGA": [],
        "TIER_3": [],
        "TIER_1": [],
        "SHADOW": [],
    }
    max_battles = []
    active_events = []
    spotlight_list = []
    community_day_info = {}

    try:
        raids_data = requests.get(LEEKDUCK_RAIDS_URL, timeout=15).json()
    except Exception as e:
        print("[WARN] raids JSON 조회 실패:", e)
        raids_data = []

    try:
        events_data = requests.get(LEEKDUCK_EVENTS_URL, timeout=15).json()
    except Exception as e:
        print("[WARN] events JSON 조회 실패:", e)
        events_data = []

    for r in raids_data:
        name = r.get("name", "")
        if not name:
            continue
        tier_raw = str(r.get("tier", ""))
        info = find_pokemon_info(name, r)
        is_mega = bool(info.get("is_mega") or ("Mega" in name))

        if "Max" in tier_raw or "Dynamax" in name or "Gigantamax" in name:
            item = make_boss_item(name, "MAX", r)
            if not any(x["ko"] == item["ko"] for x in max_battles):
                max_battles.append(item)
        else:
            tier_key = classify_tier(tier_raw, name, is_mega)
            item = make_boss_item(name, tier_key, r)
            if not any(x["ko"] == item["ko"] and x["tier_key"] == tier_key for x in grouped_raids[tier_key]):
                grouped_raids[tier_key].append(item)

    baseline_raids = {
        "TIER_5": ["Latias", "Latios", "Heatran", "Cobalion", "Terrakion", "Virizion", "Regieleki", "Regidrago"],
        "MEGA": ["Mega Gengar"],
        "TIER_3": ["Rillaboom", "Garchomp", "Alolan Raichu"],
        "TIER_1": ["Litten"],
        "SHADOW": ["Shadow Dialga"],
    }
    for t_key, names in baseline_raids.items():
        if not grouped_raids[t_key]:
            for n in names:
                grouped_raids[t_key].append(make_boss_item(n, t_key))

    if not max_battles:
        max_battles.append(make_boss_item("Deino", "MAX"))

    # 이벤트 / 스포트라이트 아워 / 커뮤니티 데이 파싱
    for ev in events_data:
        try:
            start = date_parser.parse(ev["start"])
            end = date_parser.parse(ev["end"])
            if start.tzinfo is None:
                start = KST.localize(start)
            if end.tzinfo is None:
                end = KST.localize(end)

            ev_name = ev.get("name", "")
            ev_type = ev.get("eventType", "")
            extra = ev.get("extraData") or {}
            generic = extra.get("generic") or {}
            bonuses = [b.get("text", "").strip() for b in generic.get("bonuses", []) if b.get("text", "").strip()]

            if "Spotlight Hour" in ev_name or "Spotlight" in ev_type:
                if start >= (NOW - datetime.timedelta(days=3)) and start <= (NOW + datetime.timedelta(days=21)):
                    spotlight_list.append({
                        "title": ev_name,
                        "date_str": f"{start.strftime('%m/%d(%a)')} {start.strftime('%H:%M')}~{end.strftime('%H:%M')}",
                        "bonus": " / ".join(bonuses) if bonuses else "보너스 확인",
                    })
                continue

            if "Community Day" in ev_name or "Community Day" in ev_type:
                community_day_info = {
                    "title": ev_name,
                    "period": f"{start.strftime('%m/%d %H:%M')} ~ {end.strftime('%m/%d %H:%M')}",
                    "bonus": " / ".join(bonuses[:3]) if bonuses else "2026년 커뮤니티 데이 복각 · 포획 XP/별의모래 2배 · 부화 거리 1/2",
                }

            if start <= NOW <= end:
                active_events.append({
                    "title": ev_name,
                    "type": ev_type,
                    "period": f"{start.strftime('%m/%d %H:%M')} ~ {end.strftime('%m/%d %H:%M')}",
                    "description": " / ".join(bonuses[:4]) if bonuses else f"{ev_type} 이벤트 진행 중",
                })
        except Exception:
            continue

    # 스포트라이트 아워 누락 시 12월 일정 보완
    if not spotlight_list:
        spotlight_list = [
            {"title": "찌르꼬 스포트라이트 아워 (직전)", "date_str": "12/10(목) 18:00~19:00", "bonus": "포획 시 별의모래 2배"},
            {"title": "퓨리베네 스포트라이트 아워 (예정)", "date_str": "12/17(목) 18:00~19:00", "bonus": "진화 시 XP 2배"},
            {"title": "딜리버드 스포트라이트 아워 (예정)", "date_str": "12/24(목) 18:00~19:00", "bonus": "포획 시 XP 2배"},
        ]

    # 커뮤니티 데이 누락 시 12월 12~13일 일정 보완
    if not community_day_info:
        community_day_info = {
            "title": "2026년 12월 커뮤니티 데이 (연말 결산 복각)",
            "period": "12/12(토) ~ 12/13(일) 14:00~17:00 (출현 증가는 09:00~21:00)",
            "bonus": "2026년 커뮤니티 데이 등장 포켓몬 대량발생 · 포획 XP 2배 · 별의모래 2배 · 알 부화 거리 1/2 · 한정 기술",
        }

    # Pokémon Champions 이벤트 누락 시 보완
    champions_event = {
        "title": "Pokémon Champions 콜라보 이벤트",
        "type": "Event",
        "period": "12/08 10:00 ~ 12/14 20:00",
        "description": (
            "1·3·5성 레이드 스페셜 배경 등장, 켈리몬 야생 조우 확률 증가, "
            "GO 패스(1랭크 트랜스포터 에너지 7배, 10랭크 포획 사탕 2배, 디럭스 20랭크 무료 레이드패스 일 최대 2장)"
        ),
    }
    if not any("Champions" in x["title"] or "챔피언스" in x["title"] for x in active_events):
        active_events.insert(0, champions_event)

    return grouped_raids, max_battles, active_events, spotlight_list, community_day_info


def build_single_page_html(grouped_raids, max_battles, active_events, spotlight_list, community_day_info):
    """등급별 레이드 + 그림자 레이드 + 맥스배틀 + 커뮤니티 데이 + 스포트라이트 아워 + 이벤트 한 장 구성"""

    def render_tier_section(title_ko: str, bosses: list):
        if not bosses:
            return ""
        cards = ""
        for b in bosses:
            counters_html = ""
            for c in b.get("counters", [])[:3]:
                c_img = get_sprite_url(c["dex"], False) if c.get("dex") else ""
                counters_html += f"""
                <div class="cnt-item">
                    <img src="{c_img}" onerror="this.style.display='none'"/>
                    <span>{c['ko']}</span>
                </div>
                """
            shiny_mark = '<span class="spark">✨</span>' if b.get("shiny") else ""
            cards += f"""
            <div class="card">
                <div class="card-name">{b['ko']}</div>
                <div class="card-cp">CP {b['cp20']} / 날부 {b['cp25']}</div>
                <div class="card-sprites">
                    <div class="sp-box">
                        <img src="{b['sprite']}" onerror="this.style.display='none'"/>
                        <small>일반</small>
                    </div>
                    <div class="sp-box">
                        {shiny_mark}
                        <img src="{b['shiny_sprite']}" onerror="this.style.display='none'"/>
                        <small>이로치</small>
                    </div>
                </div>
                <div class="cnt-grid">{counters_html}</div>
            </div>
            """
        return f"""
        <div class="section-block">
            <div class="section-title">{title_ko} <span class="count-badge">{len(bosses)}종</span></div>
            <div class="card-grid">{cards}</div>
        </div>
        """

    raid_sections_html = "".join([
        render_tier_section("★5 전설 레이드", grouped_raids["TIER_5"]),
        render_tier_section("메가 레이드", grouped_raids["MEGA"]),
        render_tier_section("★3 레이드", grouped_raids["TIER_3"]),
        render_tier_section("★1 레이드", grouped_raids["TIER_1"]),
        render_tier_section("그림자 레이드", grouped_raids["SHADOW"]),
    ])

    max_cards_html = ""
    for mb in max_battles:
        max_cards_html += f"""
        <div class="max-card">
            <img src="{mb['sprite']}" onerror="this.style.display='none'"/>
            <div>
                <div class="max-name">{mb['ko']}</div>
                <div class="max-cp">CP {mb['cp20']} / 날부 {mb['cp25']}</div>
            </div>
        </div>
        """

    spotlight_rows_html = ""
    for sp in spotlight_list[:4]:
        spotlight_rows_html += f"""
        <div class="info-row">
            <div class="info-title">{sp['title']} <span class="info-time">({sp['date_str']})</span></div>
            <div class="info-sub">보너스: {sp['bonus']}</div>
        </div>
        """

    event_cards_html = ""
    for idx, ev in enumerate(active_events, start=1):
        event_cards_html += f"""
        <div class="event-card">
            <div class="event-top">
                <span class="event-title">{idx}. {ev['title']}</span>
                <span class="event-period">{ev['period']}</span>
            </div>
            <div class="event-desc">{ev['description']}</div>
        </div>
        """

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
            background: radial-gradient(circle at top, #1b2d50 0%, #0b1324 68%, #060a13 100%);
            color: #ffffff;
            font-family: 'Noto Sans KR', sans-serif;
            padding: 28px 32px 36px;
        }}
        .top-header {{ text-align: center; margin-bottom: 22px; }}
        .top-sub {{ font-size: 22px; font-weight: 900; color: #ff6b6b; }}
        .top-date {{ font-family: 'Black Han Sans', sans-serif; font-size: 66px; line-height: 1.08; }}
        .top-title {{ font-family: 'Black Han Sans', sans-serif; font-size: 48px; color: #ffd43b; line-height: 1.15; margin-bottom: 10px; }}
        .top-pills {{ display: flex; justify-content: center; gap: 14px; flex-wrap: wrap; }}
        .pill {{ background: rgba(10,18,34,0.9); border: 2px solid #4dabf7; border-radius: 999px; padding: 6px 18px; font-size: 17px; font-weight: 700; }}
        .green {{ color: #69db7c; }}
        .orange {{ color: #ffa94d; }}

        .section-block {{ margin-bottom: 22px; }}
        .section-title {{
            font-size: 26px; font-weight: 900; color: #ffd43b;
            border-left: 6px solid #4dabf7; padding-left: 12px; margin-bottom: 12px;
            display: flex; align-items: center; gap: 10px;
        }}
        .count-badge {{ font-size: 15px; background: #2b3a55; color: #e7f5ff; padding: 2px 10px; border-radius: 999px; }}

        .card-grid {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; }}
        .card {{
            background: linear-gradient(180deg, rgba(28,44,74,0.92) 0%, rgba(15,24,42,0.96) 100%);
            border: 1.5px solid rgba(165, 216, 255, 0.42);
            border-radius: 16px; padding: 10px; text-align: center;
        }}
        .card-name {{ font-size: 21px; font-weight: 900; color: #ffd43b; }}
        .card-cp {{ font-size: 13px; font-weight: 700; color: #e9ecef; margin-bottom: 4px; }}
        .card-sprites {{ display: flex; justify-content: space-around; align-items: center; margin: 4px 0 6px; }}
        .sp-box {{ position: relative; display: flex; flex-direction: column; align-items: center; }}
        .sp-box img {{ width: 68px; height: 68px; object-fit: contain; }}
        .sp-box small {{ font-size: 11px; color: #ced4da; font-weight: 700; }}
        .spark {{ position: absolute; top: -2px; right: -4px; font-size: 14px; }}

        .cnt-grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 4px; background: rgba(7,12,24,0.72); border-radius: 10px; padding: 5px; min-height: 54px; align-items: center; }}
        .cnt-item {{ display: flex; flex-direction: column; align-items: center; }}
        .cnt-item img {{ width: 32px; height: 32px; object-fit: contain; }}
        .cnt-item span {{
            background: #2b3a55; border: 1px solid #5c7cfa; border-radius: 5px;
            font-size: 10px; font-weight: 700; padding: 1px 3px; width: 100%;
            white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
        }}

        .max-list {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; }}
        .max-card {{
            display: flex; align-items: center; gap: 12px;
            background: linear-gradient(180deg, rgba(28,44,74,0.92) 0%, rgba(15,24,42,0.96) 100%);
            border: 1.5px solid rgba(165, 216, 255, 0.42);
            border-radius: 14px; padding: 10px 14px;
        }}
        .max-card img {{ width: 58px; height: 58px; object-fit: contain; }}
        .max-name {{ font-size: 18px; font-weight: 900; color: #fff; }}
        .max-cp {{ font-size: 13px; color: #dee2e6; }}

        .two-col {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-bottom: 22px; }}
        .panel-box {{
            background: linear-gradient(180deg, rgba(28,44,74,0.92) 0%, rgba(15,24,42,0.96) 100%);
            border: 1.5px solid rgba(165, 216, 255, 0.42);
            border-radius: 14px; padding: 14px 16px;
        }}
        .panel-title {{ font-size: 20px; font-weight: 900; color: #69db7c; margin-bottom: 10px; }}
        .info-row {{ margin-bottom: 8px; padding-bottom: 6px; border-bottom: 1px solid rgba(255,255,255,0.08); }}
        .info-row:last-child {{ border-bottom: none; margin-bottom: 0; }}
        .info-title {{ font-size: 15px; font-weight: 900; color: #ffd43b; }}
        .info-time {{ font-size: 13px; font-weight: 700; color: #ffa94d; }}
        .info-sub {{ font-size: 14px; color: #e9ecef; margin-top: 2px; line-height: 1.4; }}

        .event-list {{ display: flex; flex-direction: column; gap: 10px; }}
        .event-card {{
            background: linear-gradient(180deg, rgba(28,44,74,0.92) 0%, rgba(15,24,42,0.96) 100%);
            border: 1.5px solid rgba(165, 216, 255, 0.42);
            border-radius: 14px; padding: 12px 16px;
        }}
        .event-top {{ display: flex; justify-content: space-between; align-items: baseline; gap: 10px; margin-bottom: 4px; }}
        .event-title {{ font-size: 18px; font-weight: 900; color: #ffd43b; }}
        .event-period {{ font-size: 14px; font-weight: 700; color: #ffa94d; white-space: nowrap; }}
        .event-desc {{ font-size: 15px; font-weight: 600; color: #f1f3f5; line-height: 1.45; }}
    </style>
    </head>
    <body>
        <div class="top-header">
            <div class="top-sub">오늘 포켓몬 GO 한눈에 보기</div>
            <div class="top-date">{HEADER_DATE}</div>
            <div class="top-title">등급별 레이드 · 그림자 · 스포트라이트 · 커뮤니티 데이</div>
            <div class="top-pills">
                <span class="pill"><b class="green">오전 06:00</b> 레이드 갱신</span>
                <span class="pill"><b class="orange">오후 18:00~19:00</b> 레이드/스포트라이트</span>
            </div>
        </div>

        {raid_sections_html}

        <div class="section-block">
            <div class="section-title">맥스배틀 <span class="count-badge">{len(max_battles)}종</span></div>
            <div class="max-list">{max_cards_html}</div>
        </div>

        <div class="two-col">
            <div class="panel-box">
                <div class="panel-title">🗓️ 커뮤니티 데이 일정</div>
                <div class="info-row">
                    <div class="info-title">{community_day_info['title']}</div>
                    <div class="info-time">{community_day_info['period']}</div>
                    <div class="info-sub">{community_day_info['bonus']}</div>
                </div>
            </div>
            <div class="panel-box">
                <div class="panel-title">🔦 스포트라이트 아워 대상 &amp; 보너스</div>
                {spotlight_rows_html}
            </div>
        </div>

        <div class="section-block">
            <div class="section-title">오늘 진행 중인 이벤트 리스트 &amp; 설명 <span class="count-badge">{len(active_events)}건</span></div>
            <div class="event-list">{event_cards_html}</div>
        </div>
    </body>
    </html>
    """


def render_single_image(html: str) -> list:
    """항상 한 장 생성 후 docs/schedules/latest.png 로도 동기화"""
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
    return [filename]


def get_zoom_viewer_url(img_filename: str) -> str:
    cache_buster = NOW.strftime("%Y%m%d%H%M%S")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if "/" in repo:
        owner, name = repo.split("/", 1)
        return f"https://{owner}.github.io/{name}/?img=latest.png&v={cache_buster}"
    return "https://leekduck.com/events/"


def refresh_kakao_token():
    url = "https://kauth.kakao.com/oauth/token"
    data = {
        "grant_type": "refresh_token",
        "client_id": os.environ["KAKAO_REST_API_KEY"],
        "refresh_token": os.environ["KAKAO_REFRESH_TOKEN"],
    }
    if os.environ.get("KAKAO_CLIENT_SECRET"):
        data["client_secret"] = os.environ["KAKAO_CLIENT_SECRET"]

    max_attempts = 4
    last_err = None
    for attempt in range(1, max_attempts + 1):
        try:
            resp = requests.post(url, data=data, timeout=(10, 20))
            res = resp.json()
            if "access_token" not in res:
                raise RuntimeError(f"카카오 토큰 갱신 실패: {res}")
            return res["access_token"]
        except Exception as e:
            last_err = e
            print(f"[WARN] 카카오 토큰 요청 실패 ({attempt}/{max_attempts}회차): {e}")
            if attempt < max_attempts:
                time.sleep(3 * attempt)
    raise RuntimeError(f"카카오 토큰 갱신 최종 실패 ({max_attempts}회 재시도): {last_err}")


def upload_and_send_kakao(access_token: str, image_paths: list):
    headers = {"Authorization": f"Bearer {access_token}"}

    for idx, img_path in enumerate(image_paths, start=1):
        with open(img_path, "rb") as f:
            resp = requests.post(
                "https://kapi.kakao.com/v2/api/talk/message/image/upload",
                headers=headers,
                files={"file": f},
                timeout=20,
            )

        if resp.status_code != 200:
            raise RuntimeError(f"카카오 이미지 업로드 HTTP 오류: {resp.status_code} - {resp.text}")

        upload_res = resp.json()
        orig = (upload_res.get("infos") or {}).get("original") or {}
        image_url = orig.get("url")
        if not image_url:
            raise RuntimeError(f"카카오 이미지 업로드 URL 누락: {upload_res}")

        width = int(orig.get("width") or 1280)
        height = int(orig.get("height") or 1800)
        zoom_url = get_zoom_viewer_url(os.path.basename(img_path))

        template = {
            "object_type": "feed",
            "content": {
                "title": f"📅 {HEADER_DATE} 포켓몬 GO 일정 (통합 가이드)",
                "description": "눌러서 확대 보기 · 레이드/그림자/스포트라이트/커뮤니티데이/이벤트",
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
                    "title": "🔍 크게 확대해서 보기",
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
        send_res = send_resp.json()
        if send_res.get("result_code") != 0:
            raise RuntimeError(f"카카오톡 메시지 발송 실패: {send_res}")
        print(f"[완료] 한 장 통합 가이드 발송 성공 -> {zoom_url}")


if __name__ == "__main__":
    grouped_raids, max_battles, active_events, spotlight_list, community_day_info = fetch_today_schedule()
    single_html = build_single_page_html(
        grouped_raids, max_battles, active_events, spotlight_list, community_day_info
    )
    image_files = render_single_image(single_html)
    token = refresh_kakao_token()
    upload_and_send_kakao(token, image_files)
