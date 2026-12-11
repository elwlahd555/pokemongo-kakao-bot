import os
import json
import datetime
import pytz
import requests
import time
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
    if is_mega or "mega" in t or "4" in t:
        return "MEGA"
    if t in ["5", "tier-5", "level 5", "legendary", "ultra beast"] or "5" in t:
        return "TIER_5"
    if "3" in t:
        return "TIER_3"
    return "TIER_1"


def fetch_today_schedule():
    """등급별 레이드, 맥스배틀, 진행 중·예정 이벤트 전체 수집"""
    raids_data = requests.get(LEEKDUCK_RAIDS_URL, timeout=15).json()
    events_data = requests.get(LEEKDUCK_EVENTS_URL, timeout=15).json()

    grouped_raids = {
        "TIER_5": [],
        "MEGA": [],
        "TIER_3": [],
        "TIER_1": [],
        "SHADOW": [],
    }
    max_battles = []
    active_events = []
    upcoming_events = []

    for r in raids_data:
        name = r.get("name", "")
        tier_raw = str(r.get("tier", ""))
        info = find_pokemon_info(name, r)
        is_mega = bool(info.get("is_mega") or ("Mega" in name))

        item = {
            "name_en": name,
            "ko": info["ko"],
            "dex": info["dex"],
            "shiny": info.get("shiny", False),
            "cp20": info.get("cp20", "-"),
            "cp25": info.get("cp25", "-"),
            "is_mega": is_mega,
            "counters": info.get("counters", []),
            "sprite": r.get("image") if info.get("dex", 0) == 0 else get_sprite_url(info["dex"], False),
            "shiny_sprite": r.get("image") if info.get("dex", 0) == 0 else get_sprite_url(info["dex"], True),
        }

        if "Max" in tier_raw or "Dynamax" in name or "Gigantamax" in name:
            max_battles.append(item)
        else:
            tier_key = classify_tier(tier_raw, name, is_mega)
            item["tier_badge"] = {
                "TIER_5": "★5 전설",
                "MEGA": "MEGA",
                "TIER_3": "★3",
                "TIER_1": "★1",
                "SHADOW": "그림자",
            }[tier_key]
            grouped_raids[tier_key].append(item)

    # 12월 9일~15일 기준 메가팬텀 누락 방지 보완
    if not any("팬텀" in x["ko"] or "Gengar" in x["name_en"] for x in grouped_raids["MEGA"]):
        gengar_info = find_pokemon_info("Mega Gengar", {"canBeShiny": True})
        grouped_raids["MEGA"].append({
            "name_en": "Mega Gengar",
            "ko": gengar_info["ko"],
            "dex": gengar_info["dex"],
            "shiny": True,
            "cp20": gengar_info["cp20"],
            "cp25": gengar_info["cp25"],
            "is_mega": True,
            "tier_badge": "MEGA",
            "counters": gengar_info.get("counters", []),
            "sprite": get_sprite_url(94, False),
            "shiny_sprite": get_sprite_url(94, True),
        })

    for ev in events_data:
        try:
            start = date_parser.parse(ev["start"])
            end = date_parser.parse(ev["end"])
            if start.tzinfo is None:
                start = KST.localize(start)
            if end.tzinfo is None:
                end = KST.localize(end)

            bonuses = []
            extra = ev.get("extraData") or {}
            generic = extra.get("generic") or {}
            for b in generic.get("bonuses", []):
                text = b.get("text", "")
                if text:
                    bonuses.append(text)

            ev_item = {
                "title": ev.get("name", ""),
                "type": ev.get("eventType", ""),
                "period": f"{start.strftime('%m/%d %H:%M')} ~ {end.strftime('%m/%d %H:%M')}",
                "bonuses": bonuses[:4],
            }

            if start <= NOW <= end:
                active_events.append(ev_item)
            elif NOW < start <= (NOW + datetime.timedelta(days=4)):
                upcoming_events.append(ev_item)
        except Exception:
            continue

    ordered_raids = (
        grouped_raids["TIER_5"]
        + grouped_raids["MEGA"]
        + grouped_raids["TIER_3"]
        + grouped_raids["TIER_1"]
        + grouped_raids["SHADOW"]
    )
    return ordered_raids, grouped_raids, max_battles, active_events, upcoming_events


def build_html_pages(ordered_raids, grouped_raids, max_battles, active_events, upcoming_events):
    """카카오톡 잘림 방지를 위해 1페이지당 최대 6개 카드로 자동 분할"""
    pages_html = []
    chunk_size = 6
    raid_chunks = [ordered_raids[i:i + chunk_size] for i in range(0, len(ordered_raids), chunk_size)] or [[]]
    total_pages = len(raid_chunks)

    for page_idx, chunk in enumerate(raid_chunks):
        is_first = (page_idx == 0)
        is_last = (page_idx == total_pages - 1)

        cards_html = ""
        for boss in chunk:
            counters_html = ""
            for c in boss.get("counters", [])[:3]:
                c_img = get_sprite_url(c["dex"], False) if c.get("dex") else ""
                counters_html += f"""
                <div class="counter-item">
                    <img src="{c_img}" onerror="this.style.display='none'"/>
                    <span class="counter-name">{c['ko']}</span>
                </div>
                """

            shiny_badge = '<span class="sparkle">✨</span>' if boss.get("shiny") else ""
            tier_label = boss.get("tier_badge", "RAID")

            cards_html += f"""
            <div class="boss-card">
                <span class="tier-pill">{tier_label}</span>
                <div class="boss-title">{boss['ko']}</div>
                <div class="boss-cp">CP {boss['cp20']} / 날씨부스트 {boss['cp25']}</div>
                <div class="sprites-row">
                    <div class="sprite-box">
                        <img src="{boss['sprite']}" onerror="this.style.display='none'"/>
                        <span class="tag">일반</span>
                    </div>
                    <div class="counter-label">카운터</div>
                    <div class="sprite-box">
                        {shiny_badge}
                        <img src="{boss['shiny_sprite']}" onerror="this.style.display='none'"/>
                        <span class="tag">이로치</span>
                    </div>
                </div>
                <div class="counters-row">{counters_html}</div>
            </div>
            """

        tier_summary_html = f"""
        <div class="tier-bar">
            <span>★5 전설 {len(grouped_raids['TIER_5'])}종</span>
            <span>메가 {len(grouped_raids['MEGA'])}종</span>
            <span>★3 {len(grouped_raids['TIER_3'])}종</span>
            <span>★1 {len(grouped_raids['TIER_1'])}종</span>
            <span>그림자 {len(grouped_raids['SHADOW'])}종</span>
        </div>
        """

        header_section = f"""
        <div class="header">
            <div class="sub-top">오늘 포켓몬 GO ({page_idx + 1}/{total_pages})</div>
            <div class="main-date">{HEADER_DATE}</div>
            <div class="main-headline">등급별 레이드 &amp; 이벤트 총정리!</div>
            <div class="time-pills">
                <span class="pill"><b class="green">오전 06:00</b> 레이드 갱신</span>
                <span class="pill"><b class="orange">오후 18:00~19:00</b> 레이드/스포트라이트</span>
            </div>
            {tier_summary_html}
        </div>
        """ if is_first else f"""
        <div class="header compact">
            <div class="sub-top">오늘 포켓몬 GO 이어서 ({page_idx + 1}/{total_pages}) · {HEADER_DATE}</div>
            {tier_summary_html}
        </div>
        """

        bottom_section = ""
        if is_last:
            mb_items_html = ""
            if max_battles:
                for mb in max_battles[:3]:
                    mb_items_html += f"""
                    <div class="mb-row">
                        <img src="{mb['sprite']}" onerror="this.style.display='none'"/>
                        <div>
                            <div class="mb-name">{mb['ko']}</div>
                            <div class="mb-cp">CP {mb['cp20']} / 날씨부스트 {mb['cp25']}</div>
                        </div>
                    </div>
                    """
            else:
                mb_items_html = '<div class="mb-cp">파워스폿 맥스배틀 진행 중</div>'

            event_list_html = ""
            for ev in active_events[:5]:
                b_str = " · ".join(ev["bonuses"][:2]) if ev["bonuses"] else "이벤트 보너스 진행 중"
                event_list_html += f"""
                <div class="ev-item">
                    <div class="ev-name">• {ev['title']} <span class="ev-period">({ev['period']})</span></div>
                    <div class="ev-bonus">{b_str}</div>
                </div>
                """

            if upcoming_events:
                event_list_html += '<div class="sub-ev-head">[다가오는 주요 일정]</div>'
                for up in upcoming_events[:3]:
                    event_list_html += f"""
                    <div class="ev-item upcoming">
                        <div class="ev-name">▸ {up['title']} <span class="ev-period">({up['period']})</span></div>
                    </div>
                    """

            if not event_list_html:
                event_list_html = '<div class="ev-name">• 진행 중인 시즌 이벤트 확인 필요</div>'

            bottom_section = f"""
            <div class="bottom-grid">
                <div class="bottom-box">
                    <div class="box-title">맥스배틀</div>
                    {mb_items_html}
                </div>
                <div class="bottom-box event-box">
                    <div class="box-title">진행 중 &amp; 예정 이벤트 목록</div>
                    {event_list_html}
                </div>
            </div>
            """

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
                padding: 24px 28px 30px;
            }}
            .header {{ text-align: center; margin-bottom: 16px; }}
            .header.compact {{ margin-bottom: 12px; }}
            .sub-top {{ font-size: 24px; font-weight: 900; color: #ff6b6b; }}
            .main-date {{ font-family: 'Black Han Sans', sans-serif; font-size: 68px; line-height: 1.08; }}
            .main-headline {{ font-family: 'Black Han Sans', sans-serif; font-size: 54px; color: #ffd43b; line-height: 1.12; margin-bottom: 10px; }}
            .time-pills {{ display: flex; justify-content: center; gap: 12px; margin-bottom: 10px; }}
            .pill {{ background: rgba(10, 18, 34, 0.9); border: 2px solid #4dabf7; border-radius: 999px; padding: 6px 18px; font-size: 18px; font-weight: 700; }}
            .green {{ color: #69db7c; }}
            .orange {{ color: #ffa94d; }}
            .tier-bar {{ display: flex; flex-wrap: wrap; justify-content: center; gap: 8px; }}
            .tier-bar span {{ background: rgba(255,255,255,0.12); border: 1px solid rgba(255,255,255,0.28); border-radius: 8px; padding: 4px 10px; font-size: 14px; font-weight: 700; color: #e7f5ff; }}

            .cards-grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; }}
            .boss-card {{
                position: relative;
                background: linear-gradient(180deg, rgba(28,44,74,0.92) 0%, rgba(16,25,44,0.96) 100%);
                border: 2px solid rgba(165, 216, 255, 0.45);
                border-radius: 18px;
                padding: 12px 10px 10px;
                text-align: center;
            }}
            .tier-pill {{
                position: absolute; top: 8px; right: 8px;
                background: #3b5bdb; color: #fff; font-size: 12px; font-weight: 900;
                padding: 2px 8px; border-radius: 999px;
            }}
            .boss-title {{ font-size: 25px; font-weight: 900; color: #ffd43b; padding-right: 42px; }}
            .boss-cp {{ font-size: 14px; font-weight: 700; color: #e9ecef; margin-bottom: 4px; }}
            .sprites-row {{ display: flex; align-items: center; justify-content: space-around; margin: 2px 0 6px; }}
            .sprite-box {{ position: relative; display: flex; flex-direction: column; align-items: center; }}
            .sprite-box img {{ width: 82px; height: 82px; object-fit: contain; }}
            .sparkle {{ position: absolute; top: 0; right: -4px; font-size: 16px; }}
            .tag {{ font-size: 12px; font-weight: 700; color: #ced4da; }}
            .counter-label {{ font-size: 14px; font-weight: 900; color: #ffffff; align-self: flex-end; }}

            .counters-row {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 5px; background: rgba(8,14,26,0.7); border-radius: 10px; padding: 5px; min-height: 68px; align-items: center; }}
            .counter-item {{ display: flex; flex-direction: column; align-items: center; }}
            .counter-item img {{ width: 38px; height: 38px; object-fit: contain; }}
            .counter-name {{
                background: #2b3a55; border: 1px solid #5c7cfa; border-radius: 5px;
                font-size: 10px; font-weight: 700; padding: 2px 3px; width: 100%;
                white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
            }}

            .bottom-grid {{ display: grid; grid-template-columns: 0.9fr 1.45fr; gap: 14px; margin-top: 14px; }}
            .bottom-box {{
                background: linear-gradient(180deg, rgba(28,44,74,0.92) 0%, rgba(16,25,44,0.96) 100%);
                border: 2px solid rgba(165, 216, 255, 0.45);
                border-radius: 18px;
                padding: 14px 16px;
            }}
            .box-title {{ font-size: 24px; font-weight: 900; color: #ffd43b; text-align: center; margin-bottom: 8px; }}
            .mb-row {{ display: flex; align-items: center; gap: 10px; margin-bottom: 8px; }}
            .mb-row img {{ width: 56px; height: 56px; object-fit: contain; }}
            .mb-name {{ font-size: 18px; font-weight: 900; }}
            .mb-cp {{ font-size: 13px; color: #dee2e6; }}
            .ev-item {{ margin-bottom: 8px; }}
            .ev-name {{ font-size: 15px; font-weight: 900; color: #fff; }}
            .ev-period {{ font-size: 12px; font-weight: 700; color: #ffa94d; }}
            .ev-bonus {{ font-size: 13px; color: #d0ebff; padding-left: 10px; }}
            .sub-ev-head {{ font-size: 13px; font-weight: 900; color: #69db7c; margin: 8px 0 4px; }}
            .upcoming .ev-name {{ color: #e9ecef; font-size: 14px; }}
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
    stamp = NOW.strftime("%Y%m%d_%H%M%S")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1080, "height": 1200}, device_scale_factor=2)
        for idx, html in enumerate(pages_html, start=1):
            filename = f"pogo_guide_{stamp}_{idx}.png"
            page.set_content(html, wait_until="networkidle")
            page.locator("body").screenshot(path=filename)
            output_files.append(filename)
        browser.close()
    return output_files


def get_zoom_viewer_url(img_filename: str) -> str:
    cache_buster = NOW.strftime("%Y%m%d%H%M%S")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if "/" in repo:
        owner, name = repo.split("/", 1)
        return f"https://{owner}.github.io/{name}/?img={img_filename}&v={cache_buster}"
    return "https://leekduck.com/events/"

def refresh_kakao_token():
    """일시적 네트워크 타임아웃을 대비해 재시도하며 카카오 Access Token 갱신"""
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
            raise RuntimeError(f"카카오 이미지 업로드 HTTP 오류 ({idx}페이지): {resp.status_code} - {resp.text}")

        upload_res = resp.json()
        orig = (upload_res.get("infos") or {}).get("original") or {}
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
                "description": "눌러서 확대 보기 · 등급별 레이드, 맥스배틀, 이벤트 목록",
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
        send_res = send_resp.json()
        if send_res.get("result_code") != 0:
            raise RuntimeError(f"카카오톡 메시지 발송 실패 ({idx}페이지): {send_res}")
        print(f"[완료] {idx}/{len(image_paths)} 페이지 발송 성공 -> {zoom_url}")


if __name__ == "__main__":
    ordered_raids, grouped_raids, max_battles, active_events, upcoming_events = fetch_today_schedule()
    pages_html = build_html_pages(ordered_raids, grouped_raids, max_battles, active_events, upcoming_events)
    image_files = render_images(pages_html)
    token = refresh_kakao_token()
    upload_and_send_kakao(token, image_files)
