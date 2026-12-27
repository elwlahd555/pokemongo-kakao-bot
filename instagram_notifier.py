import argparse
import datetime
import io
import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any

import pytz
import requests
from PIL import Image, ImageOps

KST = pytz.timezone("Asia/Seoul")
APIFY_ACTOR_URL = (
    "https://api.apify.com/v2/acts/apify~instagram-post-scraper/run-sync-get-dataset-items"
)
POKEAPI_GRAPHQL_URL = "https://graphql.pokeapi.co/v1beta2"
GOOGLE_TRANSLATE_URL = "https://translate.googleapis.com/translate_a/single"

STATE_FILE = Path("instagram_state.json")
PENDING_FILE = Path(".instagram_pending.json")
GALLERY_ROOT = Path("docs/instagram")
POSTS_DIR = GALLERY_ROOT / "posts"
MANIFEST_FILE = GALLERY_ROOT / "manifest.json"
POKEMON_DB_FILE = Path("pokemon_db.json")

MAX_STORED_POSTS = 60
MAX_SEEN_IDS = 500
MAX_KAKAO_IMAGE_BYTES = 4_500_000

_POKEMON_EN_KO_CACHE: dict[str, str] | None = None

POGO_GLOSSARY_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bGO\s?Weekly\b", re.IGNORECASE), "GO 위클리"),
    (re.compile(r"\bCommunity Day Classic\b", re.IGNORECASE), "커뮤니티 데이(복각)"),
    (re.compile(r"\bCommunity Day\b", re.IGNORECASE), "커뮤니티 데이"),
    (re.compile(r"\bSpotlight Hour\b", re.IGNORECASE), "스포트라이트 아워"),
    (re.compile(r"\bRaid Hour\b", re.IGNORECASE), "레이드 아워"),
    (re.compile(r"\bRaid Day\b", re.IGNORECASE), "레이드 데이"),
    (re.compile(r"\bResearch Day\b", re.IGNORECASE), "리서치 데이"),
    (re.compile(r"\bHatch Day\b", re.IGNORECASE), "부화 데이"),
    (re.compile(r"\bMax Battles?\b", re.IGNORECASE), "맥스배틀"),
    (re.compile(r"\bMax Monday\b", re.IGNORECASE), "맥스 먼데이"),
    (re.compile(r"\bGO Battle League\b", re.IGNORECASE), "GO 배틀리그"),
    (re.compile(r"\bGO Wild Area\b", re.IGNORECASE), "GO 와일드 에리어"),
    (re.compile(r"\bGO Fest\b", re.IGNORECASE), "GO 페스트"),
    (re.compile(r"\bGO Tour\b", re.IGNORECASE), "GO 투어"),
    (re.compile(r"\bMasterwork Research\b", re.IGNORECASE), "마스터워크 리서치"),
    (re.compile(r"\bSpecial Research\b", re.IGNORECASE), "스페셜 리서치"),
    (re.compile(r"\bTimed Research\b", re.IGNORECASE), "시간제한 리서치"),
    (re.compile(r"\bField Research\b", re.IGNORECASE), "필드 리서치"),
    (re.compile(r"\bCollection Challenges?\b", re.IGNORECASE), "컬렉션 챌린지"),
    (re.compile(r"\bPok[eé]Stop Showcases?\b", re.IGNORECASE), "포켓스톱 쇼케이스"),
    (re.compile(r"\bPok[eé]Stops?\b", re.IGNORECASE), "포켓스톱"),
    (re.compile(r"\bShowcases?\b", re.IGNORECASE), "쇼케이스"),
    (re.compile(r"\bClone Pok[eé]mon\b", re.IGNORECASE), "복제 포켓몬"),
    (re.compile(r"\bArmored\s+", re.IGNORECASE), "아머드 "),
    (re.compile(r"\bGigantamax\s+", re.IGNORECASE), "거다이맥스 "),
    (re.compile(r"\bDynamax\s+", re.IGNORECASE), "다이맥스 "),
    (re.compile(r"\bMega\s+", re.IGNORECASE), "메가 "),
    (re.compile(r"\bPrimal\s+", re.IGNORECASE), "원시 "),
    (re.compile(r"\bShadow\s+", re.IGNORECASE), "그림자 "),
    (re.compile(r"\bShiny\s+", re.IGNORECASE), "이로치 "),
    (re.compile(r"\bPok[eé]mon GO\b", re.IGNORECASE), "포켓몬 GO"),
    (re.compile(r"\bPok[eé]mon\b", re.IGNORECASE), "포켓몬"),
]

FALLBACK_POKEMON_NAMES: dict[str, str] = {
    "Mewtwo": "뮤츠",
    "Ho-Oh": "칠색조",
    "Lugia": "루기아",
    "Skarmory": "무장조",
    "Bergmite": "꽁어름",
    "Rayquaza": "레쿠쟈",
    "Groudon": "그란돈",
    "Kyogre": "가이오가",
    "Dialga": "디아루가",
    "Palkia": "펄기아",
    "Giratina": "기라티나",
    "Necrozma": "네크로즈마",
    "Pikachu": "피카츄",
    "Eevee": "이브이",
    "Charizard": "리자몽",
    "Blastoise": "거북왕",
    "Venusaur": "이상해꽃",
}


def now_kst() -> datetime.datetime:
    return datetime.datetime.now(KST)


def env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "y", "on"}


def sanitize_post_id(raw: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]", "", str(raw or ""))
    return cleaned[:80]


def parse_timestamp(value: Any) -> tuple[str, str, float]:
    """Return (iso_utc_or_raw, kst_display_str, epoch_seconds)."""
    dt: datetime.datetime | None = None
    if isinstance(value, (int, float)):
        dt = datetime.datetime.fromtimestamp(float(value), tz=datetime.timezone.utc)
    elif isinstance(value, str) and value.strip():
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            dt = datetime.datetime.fromisoformat(text)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=datetime.timezone.utc)
        except ValueError:
            dt = None

    if dt is None:
        dt = now_kst()

    dt_kst = dt.astimezone(KST)
    return (
        dt.isoformat(),
        dt_kst.strftime("%Y.%m.%d %H:%M KST"),
        dt.timestamp(),
    )


def extract_image_urls(item: dict[str, Any]) -> list[str]:
    urls: list[str] = []

    child_posts = item.get("childPosts")
    if isinstance(child_posts, list) and child_posts:
        for child in child_posts:
            if not isinstance(child, dict):
                continue
            u = child.get("displayUrl") or child.get("imageUrl")
            if isinstance(u, str) and u.strip():
                urls.append(u.strip())

    if not urls:
        images = item.get("images")
        if isinstance(images, list) and images:
            for u in images:
                if isinstance(u, str) and u.strip():
                    urls.append(u.strip())

    if not urls:
        display_url = item.get("displayUrl")
        if isinstance(display_url, str) and display_url.strip():
            urls.append(display_url.strip())

    deduped: list[str] = []
    seen: set[str] = set()
    for u in urls:
        if u not in seen:
            seen.add(u)
            deduped.append(u)
    return deduped


def normalize_apify_items(items: list[dict[str, Any]], username: str) -> list[dict[str, Any]]:
    posts: list[dict[str, Any]] = []
    seen_post_ids: set[str] = set()

    for item in items:
        if not isinstance(item, dict) or item.get("error"):
            continue
        raw_code = item.get("shortCode") or item.get("id")
        post_id = sanitize_post_id(str(raw_code or ""))
        if not post_id or post_id in seen_post_ids:
            continue

        image_urls = extract_image_urls(item)
        if not image_urls:
            continue

        iso_ts, kst_str, epoch = parse_timestamp(item.get("timestamp"))
        post_url = item.get("url") or f"https://www.instagram.com/p/{post_id}/"
        caption = (item.get("caption") or "").strip()

        posts.append(
            {
                "post_id": post_id,
                "username": (item.get("ownerUsername") or username).lstrip("@"),
                "url": post_url,
                "caption": caption,
                "post_type": item.get("type") or ("Sidecar" if len(image_urls) > 1 else "Image"),
                "is_pinned": bool(item.get("isPinned", False)),
                "timestamp": iso_ts,
                "timestamp_kst": kst_str,
                "timestamp_epoch": epoch,
                "image_urls": image_urls,
            }
        )
        seen_post_ids.add(post_id)

    posts.sort(key=lambda p: p["timestamp_epoch"], reverse=True)
    return posts


def fetch_instagram_posts(api_token: str, username: str, results_limit: int) -> list[dict[str, Any]]:
    clean_user = username.strip().lstrip("@")
    payload = {
        "username": [clean_user],
        "resultsLimit": results_limit,
        "skipPinnedPosts": False,
    }
    headers = {
        "Authorization": f"Bearer {api_token}",
        "Content-Type": "application/json",
    }

    last_err: Exception | None = None
    for attempt in range(1, 3):
        try:
            resp = requests.post(
                APIFY_ACTOR_URL,
                headers=headers,
                json=payload,
                timeout=(15, 240),
            )
            if resp.status_code >= 400:
                raise RuntimeError(
                    f"Apify API 오류 ({resp.status_code}): {resp.text[:500]}"
                )
            data = resp.json()
            if not isinstance(data, list):
                raise RuntimeError(f"예상치 못한 Apify 응답 형식: {type(data).__name__}")
            return normalize_apify_items(data, clean_user)
        except Exception as exc:
            last_err = exc
            if attempt < 2:
                time.sleep(5)
    raise RuntimeError(f"Apify 게시물 수집 실패: {last_err}")


def load_state(username: str) -> dict[str, Any]:
    if STATE_FILE.exists():
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                saved_user = str(data.get("username") or "").strip().lstrip("@")
                if saved_user and saved_user.lower() != username.strip().lstrip("@").lower():
                    print(
                        f"[상태 초기화] 대상 계정 변경 감지 (@{saved_user} -> @{username})"
                    )
                else:
                    data.setdefault("username", username)
                    data.setdefault("initialized", bool(data.get("seen_ids")))
                    data.setdefault("seen_ids", [])
                    return data
        except Exception:
            pass
    return {
        "username": username,
        "initialized": False,
        "seen_ids": [],
        "updated_at": None,
    }


def save_state(state: dict[str, Any]) -> None:
    seen = list(dict.fromkeys(state.get("seen_ids") or []))
    if len(seen) > MAX_SEEN_IDS:
        seen = seen[-MAX_SEEN_IDS:]
    state["seen_ids"] = seen
    state["updated_at"] = now_kst().isoformat()
    STATE_FILE.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def download_and_save_images(post_id: str, image_urls: list[str]) -> list[dict[str, Any]]:
    post_dir = POSTS_DIR / post_id
    post_dir.mkdir(parents=True, exist_ok=True)
    saved: list[dict[str, Any]] = []

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
    }

    for idx, url in enumerate(image_urls, start=1):
        img_bytes: bytes | None = None
        for attempt in range(1, 4):
            try:
                r = requests.get(url, headers=headers, timeout=(10, 30))
                r.raise_for_status()
                img_bytes = r.content
                break
            except Exception as exc:
                if attempt == 3:
                    print(f"[경고] 이미지 다운로드 실패 ({post_id} #{idx}): {exc}")
                else:
                    time.sleep(2 * attempt)

        if not img_bytes:
            continue

        try:
            with Image.open(io.BytesIO(img_bytes)) as im:
                im = ImageOps.exif_transpose(im)
                if im.mode in ("RGBA", "LA", "P"):
                    bg = Image.new("RGB", im.size, (11, 19, 36))
                    converted = im.convert("RGBA")
                    bg.paste(converted, mask=converted.split()[-1])
                    rgb = bg
                else:
                    rgb = im.convert("RGB")

                filename = f"{len(saved) + 1}.jpg"
                out_path = post_dir / filename
                rgb.save(out_path, format="JPEG", quality=92, optimize=True)
                saved.append(
                    {
                        "file": filename,
                        "width": rgb.width,
                        "height": rgb.height,
                    }
                )
        except Exception as exc:
            print(f"[경고] 이미지 변환 실패 ({post_id} #{idx}): {exc}")

    return saved


def load_pokemon_en_to_ko() -> dict[str, str]:
    global _POKEMON_EN_KO_CACHE
    if _POKEMON_EN_KO_CACHE is not None:
        return _POKEMON_EN_KO_CACHE

    mapping: dict[str, str] = dict(FALLBACK_POKEMON_NAMES)

    if POKEMON_DB_FILE.exists():
        try:
            db = json.loads(POKEMON_DB_FILE.read_text(encoding="utf-8"))
            if isinstance(db, dict):
                for en_name, info in db.items():
                    if isinstance(info, dict) and info.get("ko"):
                        mapping[str(en_name)] = str(info["ko"])
        except Exception:
            pass

    query = """
    query {
      pokemon_v2_pokemonspeciesname(
        where: { pokemon_v2_language: { name: { _in: ["en", "ko"] } } }
      ) {
        pokemon_species_id
        name
        pokemon_v2_language { name }
      }
    }
    """
    try:
        resp = requests.post(
            POKEAPI_GRAPHQL_URL,
            json={"query": query},
            timeout=(8, 20),
        )
        if resp.status_code == 200:
            rows = (
                (resp.json().get("data") or {}).get("pokemon_v2_pokemonspeciesname") or []
            )
            by_species: dict[int, dict[str, str]] = {}
            for row in rows:
                sid = row.get("pokemon_species_id")
                lang = (row.get("pokemon_v2_language") or {}).get("name")
                name = row.get("name")
                if sid and lang in ("en", "ko") and name:
                    by_species.setdefault(int(sid), {})[lang] = str(name)
            for names in by_species.values():
                if "en" in names and "ko" in names:
                    mapping[names["en"]] = names["ko"]
    except Exception as exc:
        print(f"[경고] PokéAPI 포켓몬 이름 조회 실패 (기본 사전 사용): {exc}")

    _POKEMON_EN_KO_CACHE = mapping
    return mapping


def apply_pogo_glossary(line: str, pokemon_map: dict[str, str]) -> str:
    text = line
    for pattern, repl in POGO_GLOSSARY_PATTERNS:
        text = pattern.sub(repl, text)

    # 긴 이름부터 치환(예: Mewtwo -> Mew 순), 해시태그(#...) 내부는 건드리지 않음
    for en_name in sorted(pokemon_map.keys(), key=len, reverse=True):
        if len(en_name) < 3 or en_name not in text:
            continue
        pattern = re.compile(rf"(?<![#A-Za-z0-9-]){re.escape(en_name)}(?![A-Za-z0-9-])")
        text = pattern.sub(pokemon_map[en_name], text)
    return text


def google_translate_to_korean(text: str) -> str:
    params = {
        "client": "gtx",
        "sl": "auto",
        "tl": "ko",
        "dt": "t",
        "q": text,
    }
    resp = requests.get(GOOGLE_TRANSLATE_URL, params=params, timeout=(8, 15))
    resp.raise_for_status()
    data = resp.json()
    if isinstance(data, list) and data and isinstance(data[0], list):
        parts = [seg[0] for seg in data[0] if isinstance(seg, list) and seg and seg[0]]
        if parts:
            return "".join(parts)
    return text


def is_hashtag_only_line(line: str) -> bool:
    tokens = line.strip().split()
    return bool(tokens) and all(tok.startswith("#") for tok in tokens)


def translate_caption_to_korean(caption: str) -> str:
    if not caption or not caption.strip():
        return ""

    # 이미 한글 비율이 충분하고 영문이 거의 없으면 그대로 사용
    non_tag_lines = [
        line.strip()
        for line in caption.splitlines()
        if line.strip() and not is_hashtag_only_line(line.strip())
    ]
    non_tag_text = re.sub(r"(#\S+|@\S+|https?://\S+)", "", " ".join(non_tag_lines))
    if not re.search(r"[A-Za-z]{2,}", non_tag_text):
        return caption.strip()

    hangul_count = len(re.findall(r"[가-힣]", non_tag_text))
    latin_count = len(re.findall(r"[A-Za-z]", non_tag_text))
    if hangul_count > 0 and (
        hangul_count >= latin_count
        or (hangul_count >= 5 and hangul_count / (hangul_count + latin_count) >= 0.3)
    ):
        return caption.strip()

    pokemon_map = load_pokemon_en_to_ko()
    translated_lines: list[str] = []

    for raw_line in caption.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            translated_lines.append("")
            continue
        if is_hashtag_only_line(stripped):
            translated_lines.append(stripped)
            continue

        preprocessed = apply_pogo_glossary(stripped, pokemon_map)
        if not re.search(r"[A-Za-z]{2,}", preprocessed):
            translated_lines.append(preprocessed)
            continue

        try:
            ko_line = google_translate_to_korean(preprocessed)
            translated_lines.append(ko_line.strip() or preprocessed)
        except Exception as exc:
            print(f"[경고] 캡션 줄 번역 실패 (원문 유지): {exc}")
            translated_lines.append(preprocessed)

    return "\n".join(translated_lines).strip()


def clean_caption_preview(caption: str, max_len: int = 110) -> str:
    if not caption:
        return "눌러서 고화질 전체 이미지를 확인하세요."
    lines = [line.strip() for line in caption.splitlines() if line.strip()]
    non_hashtag_lines = [line for line in lines if not line.startswith("#")]
    text = " ".join(non_hashtag_lines or lines)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= max_len:
        return text
    return text[: max_len - 1].rstrip() + "…"


def backfill_existing_translations() -> int:
    if not POSTS_DIR.exists():
        return 0

    updated_previews: dict[str, str] = {}
    for meta_path in sorted(POSTS_DIR.glob("*/meta.json")):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if not isinstance(meta, dict):
                continue
            caption = (meta.get("caption") or "").strip()
            if not caption or (meta.get("caption_ko") or "").strip():
                continue

            caption_ko = translate_caption_to_korean(caption)
            if not caption_ko:
                continue

            meta["caption_ko"] = caption_ko
            meta["caption_preview"] = clean_caption_preview(caption_ko)
            meta_path.write_text(
                json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            post_id = str(meta.get("post_id") or meta_path.parent.name)
            updated_previews[post_id] = meta["caption_preview"]
        except Exception as exc:
            print(f"[경고] 기존 게시물 번역 보완 실패 ({meta_path}): {exc}")

    if updated_previews and MANIFEST_FILE.exists():
        try:
            manifest = json.loads(MANIFEST_FILE.read_text(encoding="utf-8"))
            if isinstance(manifest, list):
                changed = False
                for item in manifest:
                    pid = str(item.get("post_id") or "")
                    if pid in updated_previews:
                        item["caption_preview"] = updated_previews[pid]
                        changed = True
                if changed:
                    MANIFEST_FILE.write_text(
                        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8",
                    )
        except Exception as exc:
            print(f"[경고] manifest.json 번역 반영 실패: {exc}")

    if updated_previews:
        print(f"[번역] 기존 저장 게시물 {len(updated_previews)}건 한글 번역 완료")
    return len(updated_previews)


def update_gallery_metadata(post: dict[str, Any], saved_images: list[dict[str, Any]]) -> dict[str, Any]:
    post_id = post["post_id"]
    post_dir = POSTS_DIR / post_id
    post_dir.mkdir(parents=True, exist_ok=True)

    caption_ko = translate_caption_to_korean(post["caption"])
    preview_source = caption_ko or post["caption"]

    meta = {
        "post_id": post_id,
        "username": post["username"],
        "url": post["url"],
        "caption": post["caption"],
        "caption_ko": caption_ko,
        "caption_preview": clean_caption_preview(preview_source),
        "post_type": post["post_type"],
        "timestamp": post["timestamp"],
        "timestamp_kst": post["timestamp_kst"],
        "timestamp_epoch": post["timestamp_epoch"],
        "image_count": len(saved_images),
        "images": saved_images,
        "saved_at": now_kst().isoformat(),
    }
    (post_dir / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    manifest: list[dict[str, Any]] = []
    if MANIFEST_FILE.exists():
        try:
            loaded = json.loads(MANIFEST_FILE.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                manifest = loaded
        except Exception:
            manifest = []

    manifest = [m for m in manifest if m.get("post_id") != post_id]
    manifest.append(
        {
            "post_id": post_id,
            "username": post["username"],
            "url": post["url"],
            "caption_preview": meta["caption_preview"],
            "timestamp": post["timestamp"],
            "timestamp_kst": post["timestamp_kst"],
            "timestamp_epoch": post["timestamp_epoch"],
            "image_count": len(saved_images),
            "cover": f"posts/{post_id}/{saved_images[0]['file']}",
        }
    )
    manifest.sort(key=lambda m: float(m.get("timestamp_epoch") or 0), reverse=True)

    kept = manifest[:MAX_STORED_POSTS]
    pruned = manifest[MAX_STORED_POSTS:]
    for old in pruned:
        old_id = sanitize_post_id(str(old.get("post_id") or ""))
        if old_id:
            old_dir = POSTS_DIR / old_id
            if old_dir.exists() and old_dir.is_dir():
                shutil.rmtree(old_dir, ignore_errors=True)

    GALLERY_ROOT.mkdir(parents=True, exist_ok=True)
    MANIFEST_FILE.write_text(
        json.dumps(kept, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return meta


def select_posts_to_send(
    fetched: list[dict[str, Any]],
    state: dict[str, Any],
    initial_send_count: int,
    force_send_latest: bool,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Return (posts_to_send_chronological, older_ids_to_mark_seen_without_sending)."""
    if not fetched:
        return [], []

    if force_send_latest:
        skipped_older = (
            [p["post_id"] for p in fetched[1:]]
            if not state.get("initialized")
            else []
        )
        return [fetched[0]], skipped_older

    seen_set = set(state.get("seen_ids") or [])
    if not state.get("initialized"):
        to_send = fetched[: max(0, initial_send_count)]
        skipped_older = [p["post_id"] for p in fetched[max(0, initial_send_count) :]]
        to_send_chrono = list(reversed(to_send))
        return to_send_chrono, skipped_older

    unseen = [p for p in fetched if p["post_id"] not in seen_set]
    unseen.sort(key=lambda p: p["timestamp_epoch"])
    return unseen, []


def get_gallery_url(post_id: str, fallback_url: str) -> str:
    cache_buster = now_kst().strftime("%Y%m%d%H%M%S")
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if "/" in repo:
        owner, name = repo.split("/", 1)
        return (
            f"https://{owner}.github.io/{name}/instagram/"
            f"?post={post_id}&v={cache_buster}"
        )
    return fallback_url


def prepare_kakao_cover_bytes(image_path: Path) -> tuple[bytes, int, int]:
    raw = image_path.read_bytes()
    with Image.open(io.BytesIO(raw)) as im:
        width, height = im.size
        if len(raw) <= MAX_KAKAO_IMAGE_BYTES and im.format == "JPEG":
            return raw, width, height

        rgb = im.convert("RGB")
        for quality in (88, 80, 70):
            buf = io.BytesIO()
            rgb.save(buf, format="JPEG", quality=quality, optimize=True)
            data = buf.getvalue()
            if len(data) <= MAX_KAKAO_IMAGE_BYTES:
                return data, rgb.width, rgb.height

        rgb.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=78, optimize=True)
        return buf.getvalue(), rgb.width, rgb.height


def refresh_kakao_token() -> str:
    url = "https://kauth.kakao.com/oauth/token"
    data = {
        "grant_type": "refresh_token",
        "client_id": os.environ["KAKAO_REST_API_KEY"],
        "refresh_token": os.environ["KAKAO_REFRESH_TOKEN"],
    }
    if os.environ.get("KAKAO_CLIENT_SECRET"):
        data["client_secret"] = os.environ["KAKAO_CLIENT_SECRET"]

    last_err: Exception | None = None
    for attempt in range(1, 5):
        try:
            resp = requests.post(url, data=data, timeout=(10, 20))
            res = resp.json()
            if "access_token" in res:
                return res["access_token"]
            raise RuntimeError(f"토큰 응답 오류: {res}")
        except Exception as exc:
            last_err = exc
            if attempt < 4:
                time.sleep(3 * attempt)
    raise RuntimeError(f"카카오 토큰 갱신 실패: {last_err}")


def build_kakao_template(
    meta: dict[str, Any],
    uploaded_image_url: str,
    image_width: int,
    image_height: int,
    gallery_url: str,
) -> dict[str, Any]:
    username = meta["username"]
    count = int(meta.get("image_count") or 1)
    title = (
        f"📸 @{username} 새 게시물 (총 {count}장)"
        if count > 1
        else f"📸 @{username} 새 게시물"
    )
    btn_title = (
        f"🔍 전체 사진 고화질 보기 ({count}장)"
        if count > 1
        else "🔍 고화질 크게 보기"
    )
    description = meta.get("caption_preview") or "눌러서 고화질 이미지를 확인하세요."

    return {
        "object_type": "feed",
        "content": {
            "title": title,
            "description": description,
            "image_url": uploaded_image_url,
            "image_width": image_width,
            "image_height": image_height,
            "link": {"web_url": gallery_url, "mobile_web_url": gallery_url},
        },
        "buttons": [
            {
                "title": btn_title,
                "link": {"web_url": gallery_url, "mobile_web_url": gallery_url},
            }
        ],
    }


def send_kakao_post(access_token: str, meta: dict[str, Any]) -> str:
    post_id = meta["post_id"]
    cover_file = meta["images"][0]["file"]
    cover_path = POSTS_DIR / post_id / cover_file
    cover_bytes, fallback_w, fallback_h = prepare_kakao_cover_bytes(cover_path)

    headers = {"Authorization": f"Bearer {access_token}"}
    up = requests.post(
        "https://kapi.kakao.com/v2/api/talk/message/image/upload",
        headers=headers,
        files={"file": (f"{post_id}_cover.jpg", cover_bytes, "image/jpeg")},
        timeout=30,
    )
    if up.status_code != 200:
        raise RuntimeError(f"카카오 이미지 업로드 실패: {up.status_code} - {up.text}")

    orig = (up.json().get("infos") or {}).get("original") or {}
    image_url = orig.get("url")
    if not image_url:
        raise RuntimeError(f"카카오 업로드 URL 누락: {up.json()}")

    gallery_url = get_gallery_url(post_id, meta["url"])
    template = build_kakao_template(
        meta=meta,
        uploaded_image_url=image_url,
        image_width=int(orig.get("width") or fallback_w),
        image_height=int(orig.get("height") or fallback_h),
        gallery_url=gallery_url,
    )

    snd = requests.post(
        "https://kapi.kakao.com/v2/api/talk/memo/default/send",
        headers=headers,
        data={"template_object": json.dumps(template, ensure_ascii=False)},
        timeout=20,
    )
    snd_json = snd.json()
    if snd.status_code != 200 or snd_json.get("result_code") != 0:
        raise RuntimeError(f"카카오 발송 실패 ({snd.status_code}): {snd_json}")

    print(f"[완료] @{meta['username']} ({post_id}, {meta['image_count']}장) 발송 성공 -> {gallery_url}")
    return gallery_url


def run_fetch() -> list[dict[str, Any]]:
    backfill_existing_translations()

    api_token = os.environ.get("APIFY_API_TOKEN", "").strip()
    if not api_token:
        raise RuntimeError("APIFY_API_TOKEN 환경 변수가 설정되지 않았습니다.")

    username = os.environ.get("INSTAGRAM_USERNAME", "jinramen_pogo").strip().lstrip("@")
    results_limit = int(os.environ.get("INSTAGRAM_RESULTS_LIMIT", "6"))
    initial_send_count = int(os.environ.get("INITIAL_SEND_COUNT", "1"))
    force_send_latest = env_bool("FORCE_SEND_LATEST", False)

    state = load_state(username)
    print(f"[수집] @{username} 최근 게시물 {results_limit}건 조회 중 (Apify)...")
    fetched = fetch_instagram_posts(api_token, username, results_limit)
    print(f"[수집] 유효 게시물 {len(fetched)}건 확인")

    to_send, skipped_older = select_posts_to_send(
        fetched=fetched,
        state=state,
        initial_send_count=initial_send_count,
        force_send_latest=force_send_latest,
    )

    if skipped_older:
        state["seen_ids"].extend(skipped_older)
        state["initialized"] = True
        save_state(state)
        print(f"[초기화] 과거 게시물 {len(skipped_older)}건을 기발송 처리했습니다.")

    if not to_send:
        if not state.get("initialized") and fetched:
            state["initialized"] = True
            save_state(state)
        if PENDING_FILE.exists():
            PENDING_FILE.unlink()
        print("[정보] 새로 발송할 게시물이 없습니다.")
        return []

    pending_metas: list[dict[str, Any]] = []
    for post in to_send:
        print(
            f"[다운로드] 게시물 {post['post_id']} ({len(post['image_urls'])}장) 저장 중..."
        )
        saved_images = download_and_save_images(post["post_id"], post["image_urls"])
        if not saved_images:
            print(f"[경고] 게시물 {post['post_id']} 이미지를 저장하지 못해 건너뜁니다.")
            continue
        meta = update_gallery_metadata(post, saved_images)
        pending_metas.append(meta)

    if pending_metas:
        PENDING_FILE.write_text(
            json.dumps(pending_metas, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"[대기] 발송 대기 게시물 {len(pending_metas)}건 저장 완료")
    elif PENDING_FILE.exists():
        PENDING_FILE.unlink()

    return pending_metas


def run_notify() -> int:
    if not PENDING_FILE.exists():
        print("[정보] 발송 대기 중인 게시물이 없습니다.")
        return 0

    pending_metas = json.loads(PENDING_FILE.read_text(encoding="utf-8"))
    if not isinstance(pending_metas, list) or not pending_metas:
        PENDING_FILE.unlink(missing_ok=True)
        print("[정보] 발송 대기 목록이 비어 있습니다.")
        return 0

    dry_run = env_bool("DRY_RUN", False)
    username = os.environ.get("INSTAGRAM_USERNAME", "jinramen_pogo").strip().lstrip("@")
    state = load_state(username)

    access_token = "" if dry_run else refresh_kakao_token()
    sent_count = 0
    remaining: list[dict[str, Any]] = []

    for idx, meta in enumerate(pending_metas):
        try:
            if dry_run:
                gallery_url = get_gallery_url(meta["post_id"], meta["url"])
                print(
                    f"[DRY_RUN] @{meta['username']} ({meta['post_id']}, {meta['image_count']}장) -> {gallery_url}"
                )
            else:
                send_kakao_post(access_token, meta)

            if meta["post_id"] not in state["seen_ids"]:
                state["seen_ids"].append(meta["post_id"])
            state["initialized"] = True
            save_state(state)
            sent_count += 1

            if idx + 1 < len(pending_metas):
                time.sleep(1.5)
        except Exception as exc:
            print(f"[오류] 게시물 {meta.get('post_id')} 발송 실패: {exc}")
            remaining.append(meta)

    if remaining:
        PENDING_FILE.write_text(
            json.dumps(remaining, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        raise RuntimeError(f"{len(remaining)}건의 게시물 발송에 실패했습니다.")

    PENDING_FILE.unlink(missing_ok=True)
    return sent_count


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Instagram (@jinramen_pogo) 새 게시물 이미지를 카카오톡으로 전송합니다."
    )
    parser.add_argument(
        "--mode",
        choices=["all", "fetch", "notify"],
        default="all",
        help="fetch: Apify 수집·이미지 저장만, notify: 대기 중인 게시물 카톡 발송, all: 둘 다 실행",
    )
    args = parser.parse_args()

    if args.mode == "fetch":
        run_fetch()
    elif args.mode == "notify":
        run_notify()
    else:
        run_fetch()
        run_notify()


if __name__ == "__main__":
    main()
