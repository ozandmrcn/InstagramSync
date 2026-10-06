#!/usr/bin/env python3
"""Instagram chat archive sync tool."""

import os
import sys
import json
import hashlib
import zipfile
import shutil
import re
import html as html_mod
import time
from pathlib import Path
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser

BASE_DIR = Path(__file__).resolve().parent
NEW_DATA_DIR = BASE_DIR / "newdata"
SYNCED_DIR = BASE_DIR / "synceddata"
HTML_DIR = SYNCED_DIR / "html"
JSON_DIR = SYNCED_DIR / "json"
MEDIA_DIR = SYNCED_DIR / "media"
BACKUP_DIR = SYNCED_DIR / "backups"
INDEX_HTML = SYNCED_DIR / "index.html"
CHATS_HTML = SYNCED_DIR / "chats.html"
RAW_HTML = SYNCED_DIR / "raw.html"
STATS_HTML = SYNCED_DIR / "stats.html"
SEARCH_HTML = SYNCED_DIR / "search.html"
RAW_DIR = SYNCED_DIR / "raw"
EXTRAS_DIR = SYNCED_DIR / "extras"
SEARCH_INDEX = SYNCED_DIR / "search_index.json"

MONTHS_TR = {"Oca": 1, "\u015eub": 2, "Mar": 3, "Nis": 4, "May": 5, "Haz": 6,
             "Tem": 7, "A\u011fu": 8, "Eyl": 9, "Eki": 10, "Kas": 11, "Ara": 12}
MONTHS_EN = {"Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4, "May": 5, "Jun": 6,
             "Jul": 7, "Aug": 8, "Sep": 9, "Oct": 10, "Nov": 11, "Dec": 12}
ALL_MONTHS = {**MONTHS_TR, **MONTHS_EN}

MEDIA_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".mp4", ".mp3", ".webm", ".ogg", ".webp"}
PAGE_SIZE = 3000

# HTML export'unda sistem mesaji olarak isaretlenen ifadeler (JSON import'ta da ayni kullanilir)
SYSTEM_KEYWORDS = [
    "started a video chat", "started an audio call", "missed a video chat",
    "missed an audio call", "added", "removed", "liked a message",
    "started a group video chat", "started a group audio call",
    "ba\u015flad\u0131", "ka\u00e7\u0131rd\u0131n\u0131z", "ekledi", "kald\u0131rd\u0131", "be\u011fendi",
    "ba\u015flatt\u0131", "mesaj\u0131 be\u011fendi",
]


def safe_print(msg):
    try:
        print(msg)
    except UnicodeEncodeError:
        print(msg.encode("utf-8", errors="replace").decode("utf-8", errors="replace"))


def make_slug(name):
    h = hashlib.md5(name.encode("utf-8")).hexdigest()[:12]
    clean = re.sub(r"[^a-zA-Z0-9_-]", "_", name)[:40]
    return f"{clean}_{h}"


def parse_timestamp(ts_str):
    ts_str = ts_str.strip()
    parts_list = ts_str.split()
    if len(parts_list) < 3:
        return ts_str
    month_str = parts_list[0]
    day_str = parts_list[1].rstrip(",")
    year_str = parts_list[2]
    time_part = parts_list[3] if len(parts_list) > 3 else "12:00 am"
    month_num = ALL_MONTHS.get(month_str, 1)
    try:
        day = int(day_str)
        year = int(year_str)
    except ValueError:
        return ts_str
    tp = time_part.lower().replace(".", "")
    tparts = tp.split()
    hour_min = tparts[0].split(":")
    try:
        hour = int(hour_min[0])
        minute = int(hour_min[1]) if len(hour_min) > 1 else 0
    except ValueError:
        return ts_str
    if "pm" in tp and hour != 12:
        hour += 12
    elif "am" in tp and hour == 12:
        hour = 0
    try:
        dt = datetime(year, month_num, day, hour, minute)
        return dt.strftime("%Y-%m-%d %H:%M")
    except (ValueError, OverflowError):
        return ts_str


def ts_ms_to_stored(ts_ms):
    """JSON export timestamp_ms -> mevcut HTML export'una benzer bicim.

    HTML export zamani sabit UTC-8 ve `parse_timestamp` am/pm token'ini
    atladigi icin saat 12 saat formatinda saklaniyor. JSON import'u da ayni
    donusumden gecirir ki iki format ayni anahtarla eslesip dedup edilebilsin.
    """
    try:
        dt = datetime.fromtimestamp(ts_ms / 1000, timezone.utc) - timedelta(hours=8)
    except (OSError, OverflowError, ValueError, TypeError):
        return ""
    hour12 = dt.hour % 12 or 12
    return f"{dt.year:04d}-{dt.month:02d}-{dt.day:02d} {hour12:02d}:{dt.minute:02d}"


def _fix_json_str(s):
    """Instagram JSON export'i UTF-8 metni latin-1 gibi kodlayabiliyor (mojibake).

    'Toparl\\u00c4\\u00b1' gibi degiskenleri 'Toparli' haline getirir;
    duzgun kodlanmis metin aynen kalir.
    """
    if not isinstance(s, str) or not s:
        return s
    for enc in ("latin-1", "cp1252"):
        try:
            raw = s.encode(enc)
        except UnicodeEncodeError:
            continue
        try:
            out = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
        if out != s:
            return out
    return s


def fix_json_mojibake(obj):
    """JSON nesnesindeki tum stringleri mojibake'den temizler."""
    if isinstance(obj, str):
        return _fix_json_str(obj)
    if isinstance(obj, list):
        return [fix_json_mojibake(x) for x in obj]
    if isinstance(obj, dict):
        return {k: fix_json_mojibake(v) for k, v in obj.items()}
    return obj


def _epoch_display(ts):
    """Epoch saniye -> export tarzi tarih ('Oct 02, 2026 10:21 am'), UTC-8 tabanli."""
    if not isinstance(ts, (int, float)) or isinstance(ts, bool) or ts <= 0:
        return ""
    try:
        dt = datetime.fromtimestamp(ts, timezone.utc) - timedelta(hours=8)
    except (OSError, OverflowError, ValueError):
        return ""
    return format_date_display(dt.strftime("%Y-%m-%d %H:%M"))


def sniff_media_ext(data):
    """Uzantisi olmayan medya dosyasinin bytes'indan uzanti tahmin eder."""
    if data[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if data[:4] == b"OggS":
        return ".ogg"
    if len(data) > 12 and data[4:8] == b"ftyp":
        return ".mp4"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data[:3] == b"ID3":
        return ".mp3"
    return ""


def format_date_display(date_str):
    try:
        dt = datetime.strptime(date_str, "%Y-%m-%d %H:%M")
        months = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun",
                  "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
        month = months[dt.month]
        hour = dt.hour
        ampm = "am" if hour < 12 else "pm"
        h12 = hour % 12 or 12
        return f"{month} {dt.day}, {dt.year} {h12}:{dt.minute:02d} {ampm}"
    except (ValueError, TypeError):
        return date_str


def format_date_tr(date_str):
    try:
        dt = datetime.strptime(date_str, "%Y-%m-%d %H:%M")
        months = ["", "Oca", "\u015eub", "Mar", "Nis", "May", "Haz",
                  "Tem", "A\u011fu", "Eyl", "Eki", "Kas", "Ara"]
        month = months[dt.month]
        hour = dt.hour
        ampm = "am" if hour < 12 else "pm"
        h12 = hour % 12 or 12
        return f"{dt.day} {month} {dt.year} {h12}:{dt.minute:02d} {ampm}"
    except (ValueError, TypeError):
        return date_str


def extract_owner_from_zipname(zip_name):
    m = re.match(r'instagram-([a-zA-Z0-9_.]+)-', zip_name)
    return m.group(1) if m else None


def _parse_message_block(text_content, owner_name):
    msg = {
        "sender": "",
        "sender_display": "",
        "content": "",
        "timestamp": "",
        "media": None,
        "media_type": None,
        "link": None,
        "reactions": [],
        "is_owner": False,
        "is_system": False,
        "is_empty": False,
        "id": "",
    }
    content = text_content.strip()
    if not content:
        msg["is_empty"] = True
        return msg
    lines = [l.strip() for l in content.split("\n") if l.strip()]
    if not lines:
        msg["is_empty"] = True
        return msg
    sender = lines[0]
    msg["sender"] = sender
    msg["sender_display"] = owner_name if sender == "." else sender
    msg["is_owner"] = sender == "."
    ts = lines[-1] if len(lines) > 1 else ""
    msg["timestamp"] = parse_timestamp(ts)
    if len(lines) > 2:
        msg["content"] = "\n".join(lines[1:-1])
    msg["id"] = hashlib.md5(
        f"{msg['timestamp']}:{msg['sender']}:{msg['content'][:80]}".encode()
    ).hexdigest()[:16]
    return msg


def extract_personal_info(zip_file):
    owner_name = None
    for name in zip_file.namelist():
        if name.endswith("personal_information/personal_information.html") or name.endswith("personal_information/personal_information/personal_information.html"):
            try:
                with zip_file.open(name) as f:
                    content = f.read().decode("utf-8", errors="replace")
                m = re.search(r'<div[^>]*>\s*<span[^>]*>([^<]+)</span>', content)
                if m:
                    candidate = m.group(1).strip()
                    if candidate and len(candidate) > 1:
                        owner_name = candidate
                        break
                m2 = re.search(r'Ad<div>\s*<div>([^<]+)</div>', content)
                if m2:
                    candidate = m2.group(1).strip()
                    if candidate and len(candidate) > 1:
                        owner_name = candidate
                        break
            except Exception:
                pass
    return owner_name


def extract_messages_from_html(html_content, owner_name="Sen", owner_username=None):
    messages = []
    pattern = re.compile(
        r'<div\s+class="pam\s+_3-95\s+_2ph-\s+_a6-g\s+uiBoxWhite\s+noborder">(.*?)</div>\s*'
        r'<div\s+class="_3-94\s+_a6-o">(.*?)</div>\s*</div>',
        re.DOTALL
    )
    for match in pattern.finditer(html_content):
        inner = match.group(1)
        timestamp = match.group(2).strip()
        h2_match = re.search(r'<h2[^>]*>([^<]+)</h2>', inner)
        sender = h2_match.group(1).strip() if h2_match else ""
        content_match = re.search(
            r'<div\s+class="_3-95\s+_a6-p"><div><div></div><div>(.*?)</div>',
            inner, re.DOTALL
        )
        content = ""
        if content_match:
            raw = content_match.group(1)
            raw = re.sub(r'<[^>]+>', '', raw)
            raw = html_mod.unescape(raw).strip()
            content = raw
        media = None
        media_type = None
        img_match = re.search(r'<img\s[^>]*class="_a6_o[^"]*"[^>]*src="([^"]+)"', inner)
        if not img_match:
            img_match = re.search(r'<img\s[^>]*src="([^"]+)"[^>]*class="_a6_o[^"]*"', inner)
        if not img_match:
            link_img = re.search(r'<a\s+target="_blank"\s+href="([^"]+\.(?:jpg|jpeg|png|gif|webp))"', inner, re.IGNORECASE)
            if link_img:
                img_match = link_img
        if img_match:
            media = img_match.group(1)
            media_type = "photo"
        video_match = re.search(r'<video[^>]*\ssrc="([^"]+)"', inner)
        if video_match:
            media = video_match.group(1)
            media_type = "video"
        audio_match = re.search(r'<audio[^>]*\ssrc="([^"]+)"', inner)
        if audio_match:
            media = audio_match.group(1)
            media_type = "audio"
        link = None
        link_match = re.search(r'<a\s+target="_blank"\s+href="([^"]+)"', inner)
        if link_match:
            link = link_match.group(1)
        reactions = []
        reaction_matches = re.findall(r'<ul\s+class="_a6-q">(.*?)</ul>', inner, re.DOTALL)
        for rm in reaction_matches:
            for li_match in re.finditer(r'<li><span>([^<]+)</span></li>', rm):
                reactions.append(li_match.group(1).strip())
        is_owner = sender == "." or sender == owner_name or (owner_username and sender.lower() == owner_username.lower())
        is_system = False
        if not content and not media and not link:
            is_system = True
        elif content and any(kw in content for kw in SYSTEM_KEYWORDS):
            is_system = True
        msg_id = hashlib.md5(
            f"{timestamp}:{sender}:{content[:80]}".encode()
        ).hexdigest()[:16]
        messages.append({
            "sender": sender,
            "sender_display": owner_name if is_owner else sender,
            "content": content,
            "timestamp": parse_timestamp(timestamp),
            "media": media,
            "media_type": media_type,
            "link": link,
            "reactions": reactions,
            "is_owner": is_owner,
            "is_system": is_system,
            "is_empty": not content and not media and not link and not is_system,
            "id": msg_id,
        })
    return messages


def extract_participants(html_content):
    participants = []
    for sep in ["Kat\u0131l\u0131mc\u0131lar:", "Participants:"]:
        m = re.search(rf'{sep}\s*([^<]+)', html_content)
        if m:
            plist = m.group(1).strip()
            raw = re.split(r'\s+ve\s+|,\s*', plist)
            participants = [p.strip() for p in raw if p.strip()]
            break
    return participants


def copy_media_files(zip_file, chat_folder_in_zip, chat_name, dest_media_dir):
    media_map = {}
    # Medya global kaydedilir (aynı isimli dosya bir kere)
    global_media_dir = MEDIA_DIR
    if not global_media_dir.exists():
        global_media_dir.mkdir(parents=True, exist_ok=True)
    prefix = chat_folder_in_zip.rstrip("/") + "/"
    for name in zip_file.namelist():
        if name.endswith("/") or not name.startswith(prefix):
            continue
        if not ("/photos/" in name or "/videos/" in name or "/audio/" in name):
            continue
        ext = Path(name).suffix.lower()
        # Uzantili dosyalar MEDYA listesinde olmali; uzantisiz dosyalar (JSON
        # export'u) magic bytes ile taninip uzanti eklenerek kaydedilir.
        if ext and ext not in MEDIA_EXTS:
            continue
        try:
            with zip_file.open(name) as src_f:
                data = src_f.read()
            filename = name.split("/")[-1]
            out_name = filename
            if not ext:
                sniffed = sniff_media_ext(data)
                if sniffed:
                    out_name = filename + sniffed
            out_path = global_media_dir / out_name
            if not out_path.exists():
                with open(out_path, "wb") as dst_f:
                    dst_f.write(data)
            # Anahtar: orijinal dosya adi (HTML img/JSON uri ayni sekilde referans verir)
            media_map[filename] = f"../media/{out_name}"
        except Exception as e:
            safe_print(f"  Media copy error: {e}")
    return media_map


def copy_top_level_media(zip_file, prefix, dest_media_dir):
    shared_map = {}
    if not dest_media_dir.exists():
        dest_media_dir.mkdir(parents=True, exist_ok=True)
    for name in zip_file.namelist():
        if name.endswith("/") or not any(name.lower().endswith(e) for e in MEDIA_EXTS):
            continue
        if f"{prefix}/messages/photos/" in name or f"{prefix}/messages/videos/" in name or f"{prefix}/messages/audio/" in name:
            if "/inbox/" not in name:
                try:
                    with zip_file.open(name) as src_f:
                        data = src_f.read()
                    filename = name.split("/")[-1]
                    out_path = dest_media_dir / filename
                    if not out_path.exists():
                        with open(out_path, "wb") as dst_f:
                            dst_f.write(data)
                    shared_map[name] = f"../media/{filename}"
                except Exception:
                    pass
    return shared_map


def parse_all_message_files(zip_file, chat_folder_in_zip, owner_name, owner_username=None):
    all_messages = []
    participants = set()
    msg_files = []
    for name in zip_file.namelist():
        if (name.startswith(f"{chat_folder_in_zip}/message_") and
                name.endswith(".html") and
                "/" not in name[len(chat_folder_in_zip) + 1:]):
            msg_files.append(name)
    for mf in sorted(msg_files):
        try:
            with zip_file.open(mf) as f:
                content = f.read().decode("utf-8", errors="replace")
            msgs = extract_messages_from_html(content, owner_name, owner_username)
            all_messages.extend(msgs)
            parts = extract_participants(content)
            participants.update(parts)
        except Exception as e:
            safe_print(f"  Parse error {mf}: {e}")
    return all_messages, list(participants)


def parse_json_messages(zip_file, chat_folder_in_zip, owner_name, owner_username=None):
    """JSON format export'tan (message_*.json) mesajlari okur.

    Mesajlar timestamp_ms tam hassasiyetiyle artan sirada siralanir; ayni
    dakika icerigi de boylece kronolojik olur (reverse gerekmez).
    """
    all_messages = []
    participants = set()
    msg_files = []
    base = chat_folder_in_zip.rstrip("/") + "/"
    for name in zip_file.namelist():
        if not name.startswith(base) or not name.endswith(".json"):
            continue
        rest = name[len(base):]
        if "/" in rest:
            continue
        if rest.startswith("message_"):
            msg_files.append(name)
    entries = []
    for mf in msg_files:
        try:
            with zip_file.open(mf) as f:
                data = fix_json_mojibake(json.loads(f.read()))
        except Exception as e:
            safe_print(f"  Parse error {mf}: {e}")
            continue
        for p in (data.get("participants") or []):
            if isinstance(p, dict) and p.get("name"):
                participants.add(p["name"])
        for m in (data.get("messages") or []):
            if isinstance(m, dict):
                entries.append((m.get("timestamp_ms") or 0, m))
    entries.sort(key=lambda e: e[0])
    for ts_ms, m in entries:
        sender = m.get("sender_name", "") or ""
        content = m.get("content", "") or ""
        link = None
        share = m.get("share")
        if isinstance(share, dict) and share.get("link"):
            link = share.get("link")
        media = None
        media_type = None
        vids = m.get("videos") or []
        photos = m.get("photos") or []
        auds = m.get("audio_files") or []
        if vids and isinstance(vids[0], dict) and vids[0].get("uri"):
            media, media_type = vids[0]["uri"], "video"
        elif photos and isinstance(photos[0], dict) and photos[0].get("uri"):
            media, media_type = photos[0]["uri"], "photo"
        elif auds and isinstance(auds[0], dict) and auds[0].get("uri"):
            media, media_type = auds[0]["uri"], "audio"
        reactions = []
        for r in (m.get("reactions") or []):
            if isinstance(r, dict):
                reactions.append((r.get("reaction") or "") + (r.get("actor") or ""))
        timestamp = ts_ms_to_stored(ts_ms)
        is_owner = sender == owner_name or sender == "." or (
            owner_username and sender.lower() == owner_username.lower())
        is_system = False
        if not content and not media and not link:
            is_system = True
        elif content and any(kw in content for kw in SYSTEM_KEYWORDS):
            is_system = True
        msg_id = hashlib.md5(
            f"{timestamp}:{sender}:{content[:80]}".encode()
        ).hexdigest()[:16]
        all_messages.append({
            "sender": sender,
            "sender_display": owner_name if is_owner else sender,
            "content": content,
            "timestamp": timestamp,
            "_ts": ts_ms,
            "media": media,
            "media_type": media_type,
            "link": link,
            "reactions": reactions,
            "is_owner": is_owner,
            "is_system": is_system,
            "is_empty": not content and not media and not link and not is_system,
            "id": msg_id,
        })
    return all_messages, list(participants)


def _msg_key(msg):
    """Dedup anahtari: beyaz bosluk farkliligi (HTML \\n vs JSON \\n) yok sayilir."""
    content = re.sub(r"\s+", " ", msg.get("content", "") or "")[:80].strip()
    return (msg.get("timestamp", ""), msg.get("sender", ""), content)


def merge_messages(messages, fix_order=False):
    """Mesajlari dedup eder.

    fix_order=True sadece HAM export'tan yeni parse edilen mesajlara uygulanir:
    Instagram HTML export'u ayni dakikadaki mesajlari ters sirada verir, bu
    yuzden her zaman-reverse-grubu uygulanir. Kayitli (synced) veri uzerinde
    fix_order=False kullanilir; aksi halde ikinci calismada gruplar tekrar
    tersine doner ve siralama bozulur (idempotent degil).
    """
    seen = {}
    result = []
    for msg in messages:
        key = _msg_key(msg)
        if key in seen:
            old_idx = seen[key]
            if msg.get("media") and not result[old_idx].get("media"):
                result[old_idx] = msg
        else:
            seen[key] = len(result)
            result.append(msg)
    if fix_order:
        # Aynı dakikadaki mesajlar Instagram export'ta ters sıralı gelir.
        # Grupları tespit et ve her grubu ters çevir.
        ts_groups = {}
        for i, msg in enumerate(result):
            ts = msg.get("timestamp", "")
            ts_groups.setdefault(ts, []).append(i)
        for ts, indices in ts_groups.items():
            if len(indices) > 1:
                msgs_in_group = [result[i] for i in indices]
                for j, i in enumerate(indices):
                    result[i] = msgs_in_group[len(msgs_in_group) - 1 - j]
    return result


def resort_chronological(messages, epoch_by_key):
    """Mesajlari GERCEK zamana gore yeniden dizer.

    JSON export'tan gelen mesajlarin timestamp_ms gercek epoch'u bilinir
    (epoch_by_key / mesajin icindeki _ts). Esmeyen mesajlar (HTML'e ozel
    sistem mesajlari vb.) komsularinin epoch'u ile doldurulur; sort stable
    oldugu icin epoch'u belirsiz mesajlar goreli siralarini korur.
    Boylece dedup sirasinda sona eklenen yeni mesajlar kronolojik yerine oturur.
    """
    if not epoch_by_key and not any(m.get("_ts") for m in messages):
        return messages
    filled = []
    last = None
    for m in messages:
        e = m.get("_ts") or epoch_by_key.get(_msg_key(m))
        if e is None:
            e = last
        else:
            last = e
        filled.append(e)
    if all(e is None for e in filled):
        return messages
    first_known = next((e for e in filled if e is not None), None)
    filled = [e if e is not None else first_known for e in filled]
    paired = sorted(zip(filled, messages), key=lambda p: p[0])
    return [m for _, m in paired]


def split_into_pages(messages):
    if not messages:
        return [[]]
    pages = []
    current_page = []
    for msg in messages:
        current_page.append(msg)
        if len(current_page) >= PAGE_SIZE:
            pages.append(current_page)
            current_page = []
    if current_page:
        pages.append(current_page)
    return pages


def slug_from_folder(folder_name):
    parts = folder_name.rsplit("_", 1)
    if len(parts) == 2 and parts[1].isdigit():
        return parts[0]
    return folder_name


def make_group_name(folder_name, participants, owner_name):
    generic = {"instagram kullan\u0131c\u0131s\u0131", "instagram kullan", ".", ""}
    if participants and len(participants) > 1:
        others = [p for p in participants if p != owner_name and p.lower() not in generic]
        if others:
            if len(others) == 1:
                return f"{others[0]} ve {owner_name}"
            elif len(others) == 2:
                return f"{others[0]}, {others[1]} ve {owner_name}"
            else:
                return ", ".join(others) + f" ve {owner_name}"
        return owner_name
    raw = slug_from_folder(folder_name)
    if "and" in raw.lower():
        parts = re.split(r'\s+and\s+|\s*and\s*', raw, flags=re.IGNORECASE)
        parts = [p.strip() for p in parts if p.strip()]
        if len(parts) >= 2:
            return ", ".join(parts[:-1]) + f" ve {parts[-1]}"
    return raw


def detect_group_chat(chat_name, folder_name, participants):
    name_lower = chat_name.lower()
    folder_lower = folder_name.lower()
    if " and " in name_lower:
        return True
    if "and" in folder_lower:
        parts = folder_lower.split("and")
        if len(parts) >= 2 and parts[0] and parts[1]:
            return True
    if len(participants) > 2:
        return True
    usernames_in_name = re.split(r'\s+and\s+|\s*&,?\s*', name_lower)
    if len(usernames_in_name) > 2:
        return True
    return False


# ---------------------------------------------------------------------------
# "Extras": Instagram HTML export'undaki MESAJ DIŞINDAKİ tüm veriler
# ---------------------------------------------------------------------------
PAM_OPEN_RE = re.compile(r'<div[\s>]')
PAM_CLOSE_RE = re.compile(r'</div>')
PAM_ROW_START = re.compile(r'<div class="pam _3-95 _2ph- _a6-g uiBoxWhite noborder">')


def _scan_pam_blocks(content):
    blocks = []
    cpos = 0
    while True:
        m = PAM_ROW_START.search(content, cpos)
        if not m:
            break
        depth = 1
        pos = m.end()
        start = m.start()
        while depth > 0 and pos < len(content):
            o = PAM_OPEN_RE.search(content, pos)
            c = PAM_CLOSE_RE.search(content, pos)
            if not c:
                pos = len(content)
                break
            if o and o.start() < c.start():
                depth += 1
                pos = o.end()
            else:
                depth -= 1
                pos = c.end()
        blocks.append(content[start:pos])
        cpos = pos
    return blocks


def _panel_cell_text(td):
    parts = []
    for href, link_txt in re.findall(r'<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', td, re.DOTALL):
        inner = re.sub(r'<[^>]+>', '', link_txt).strip()
        parts.append((inner + " (" + href + ")").strip())
    body = re.sub(r'<a[^>]*>.*?</a>', '', td, flags=re.DOTALL)
    body = re.sub(r'<[^>]+>', '', body)
    body = html_mod.unescape(body).strip()
    if parts:
        body = (body + " " + " ".join(parts)).strip()
    return body


def _parse_panel_block(block):
    title = ""
    tm = re.search(r'<h2[^>]*>(.*?)</h2>', block, re.DOTALL)
    if tm:
        title = html_mod.unescape(re.sub(r'<[^>]+>', '', tm.group(1))).strip()
    body = re.sub(r'<h2[^>]*>.*?</h2>', '', block, count=1, flags=re.DOTALL)
    rows = []
    for tr in re.findall(r'<tr[^>]*>(.*?)</tr>', body, re.DOTALL):
        cells = [_panel_cell_text(td) for td in re.findall(r'<td[^>]*>(.*?)</td>', tr, re.DOTALL)]
        cells = [c for c in cells if c]
        if cells:
            rows.append(cells)
    if not rows:
        flat = html_mod.unescape(re.sub(r'<[^>]+>', '|', body))
        parts = [p.strip() for p in re.split(r'\|', flat) if p.strip()]
        if parts:
            rows.append(parts)
    links = [u for u in re.findall(r'<a[^>]*href="([^"]+)"', body)]
    return {"title": title, "rows": rows, "links": links}


def extract_panels_from_html(html_content):
    panels = []
    for block in _scan_pam_blocks(html_content):
        p = _parse_panel_block(block)
        if p["title"] or p["rows"]:
            panels.append(p)
    return panels


GROUP_LABELS = {
    "personal_information": "Ki\u015fisel Bilgiler",
    "connections": "Ba\u011flant\u0131lar",
    "logged_information": "Oturum & G\u00fcnl\u00fck Bilgiler",
    "security_and_login_information": "G\u00fcvenlik & Giri\u015f Bilgileri",
    "preferences": "Tercihler",
    "your_instagram_activity": "Instagram Etkinli\u011fin",
    "ads_information": "Reklam Bilgileri",
    "apps_and_websites_off_of_instagram": "Instagram D\u0131\u015f\u0131 Uygulamalar",
}

EXCLUDE_EXTRAS = {
    "start_here.html", "your_instagram_activity/messages", "files",
    "secret_conversations", "no-data",
}

# JSON export kayitlarinda liste cozdugunde "kayit" oldugunu gosteren anahtarlar
_JSON_RECORD_HINTS = ("string_map_data", "string_list_data", "media_map_data",
                      "media_list_data", "label_values", "title")
_JSON_RECORD_KEYS = ("string_map_data", "string_list_data", "media_map_data",
                     "media_list_data", "label_values")
_JSON_NOISE_KEYS = {"media", "fbid", "title", "timestamp", "string_list_data",
                    "string_map_data", "label_values", "media_map_data", "media_list_data"}


def _json_record_panels(rec):
    """Tek bir JSON export kaydini (dict) HTML export'taki panel yapisiyla ayni bicime cevirir."""
    if not isinstance(rec, dict):
        return []
    title = str(rec.get("title") or "").strip()
    rows = []
    links = []
    # string_list_data: followers, following, recent_searches ...
    for item in rec.get("string_list_data") or []:
        if not isinstance(item, dict):
            continue
        val = str(item.get("value") or item.get("href") or "")
        cells = [val] if val else []
        d = _epoch_display(item.get("timestamp"))
        if d:
            cells.append(d)
        if cells:
            rows.append(cells)
        href = str(item.get("href") or "")
        if href.startswith("http"):
            links.append(href)
        if not title and val:
            title = val
    # string_map_data: profil bilgileri, login kayitlari ...
    smd = rec.get("string_map_data")
    if isinstance(smd, dict):
        for k, v in smd.items():
            if isinstance(v, dict):
                cells = [str(k)]
                val = str(v.get("value") or "")
                if val:
                    cells.append(val)
                d = _epoch_display(v.get("timestamp"))
                if d:
                    cells.append(d)
                if len(cells) > 1:
                    rows.append(cells)
                href = str(v.get("href") or "")
                if href.startswith("http"):
                    links.append(href)
            else:
                rows.append([str(k), str(v)])
    # label_values: gonderi/kayit etiketleri (saved, liked, story ...)
    for item in rec.get("label_values") or []:
        if not isinstance(item, dict):
            continue
        label = str(item.get("label") or "")
        val = str(item.get("value") or "")
        cells = []
        if label:
            cells.append(label)
        if val:
            cells.append(val)
        d = _epoch_display(item.get("timestamp_value") or item.get("timestamp"))
        if d:
            cells.append(d)
        if cells:
            rows.append(cells)
        href = str(item.get("href") or "")
        if href.startswith("http"):
            links.append(href)
    # media_map_data: profil fotografi vb.
    mmd = rec.get("media_map_data")
    if isinstance(mmd, dict):
        for k, v in mmd.items():
            if isinstance(v, dict) and v.get("uri"):
                cells = [str(k), str(v["uri"])]
                d = _epoch_display(v.get("creation_timestamp"))
                if d:
                    cells.append(d)
                rows.append(cells)
    # media_list_data: ornek/gif uri'leri
    for item in rec.get("media_list_data") or []:
        uri = item.get("uri") if isinstance(item, dict) else item
        if uri:
            uri = str(uri)
            rows.append(["Media", uri])
            if uri.startswith("http"):
                links.append(uri)
    # Kayit seviyesi zaman damgasi (saved_posts, story_views ...)
    d = _epoch_display(rec.get("timestamp"))
    if d:
        rows.append(["Date", d])
    # Kayit seviyesi diger skaler alanlar
    for k, v in rec.items():
        if k in _JSON_NOISE_KEYS:
            continue
        if isinstance(v, bool):
            continue
        if isinstance(v, (str, int, float)):
            sv = str(v).strip()
            if sv:
                rows.append([str(k), sv])
    if not (title or rows):
        return []
    return [{"title": title, "rows": rows, "links": links}]


def _json_data_to_panels(data):
    """JSON export dosyasini (her yapiya) panel listesine cevirir."""
    if isinstance(data, list):
        records = data
    elif isinstance(data, dict):
        if any(k in data for k in _JSON_RECORD_KEYS):
            # tek kayit: {label_values: [...], timestamp: ...}
            records = [data]
        else:
            # tek anahtarli kapsayici: {"relationships_following": [kayit, ...]}
            hinted = []
            plain = []
            for v in data.values():
                if isinstance(v, list) and v and all(isinstance(x, dict) for x in v):
                    if any(h in v[0] for h in _JSON_RECORD_HINTS):
                        hinted.append(v)
                    else:
                        plain.append(v)
            if hinted:
                records = [r for group in hinted for r in group]
            elif plain:
                records = [r for group in plain for r in group]
            else:
                records = [data]
    else:
        records = []
    panels = []
    for rec in records:
        panels.extend(_json_record_panels(rec))
    return panels


def extract_extra_sections(zip_file, prefix):
    """Arşivdeki tüm (mesaj dışı) HTML/JSON veri dosyalarını paneller halinde toplar."""
    sections = {}
    for name in zip_file.namelist():
        if name.endswith("/"):
            continue
        is_html = name.endswith(".html")
        is_json = name.endswith(".json")
        if not (is_html or is_json):
            continue
        if is_html and any(x in name for x in EXCLUDE_EXTRAS):
            continue
        # Mesaj dosyalari ve medya klasorleri bolum olmaz
        if "/messages/" in name or name.startswith("messages/"):
            continue
        if "/media/" in name or name.startswith("media/"):
            continue
        if prefix and not name.startswith(prefix + "/"):
            continue
        try:
            with zip_file.open(name) as f:
                raw = f.read()
        except Exception:
            continue
        if is_html:
            panels = extract_panels_from_html(raw.decode("utf-8", errors="replace"))
        else:
            try:
                panels = _json_data_to_panels(fix_json_mojibake(json.loads(raw)))
            except Exception:
                continue
        if not panels:
            continue
        rel = name[len(prefix) + 1:] if prefix else name
        # Uzanti anahtardan cikarilir: followers_1.html ve followers_1.json
        # ayni bolumu temsil eder, yeni export eski veriyi ezer.
        rel = rel.rsplit(".", 1)[0]
        basename = name.split("/")[-1]
        title = basename.rsplit(".", 1)[0].replace("_", " ").title()
        sections[rel] = {
            "basename": basename,
            "label": title,
            "groups": name.split("/")[:2],
            "panels": panels,
        }
    return sections


def load_extras_sections(extras_path):
    """Disk'teki eski extras dosyasindan bolumleri okur (uzantilar arindirilmis)."""
    try:
        with open(extras_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        secs = data.get("sections") or {}
        out = {}
        for k, v in secs.items():
            k = str(k)
            for ext in (".html", ".json"):
                if k.endswith(ext):
                    k = k[: -len(ext)]
            out[k] = v
        return out
    except Exception:
        return {}


def preserve_archive(zip_path):
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    out_path = RAW_DIR / zip_path.name
    if out_path.exists():
        return False
    # Medya dosyalarını hariç tut (jpg/mp4/gif vb hariç her şey saklanır)
    media_exts = {".jpg", ".jpeg", ".png", ".mp4", ".gif", ".mp3", ".aac", ".wav", ".webp", ".webm", ".m4a", ".mov", ".avi", ".flv", ".ogg"}
    with zipfile.ZipFile(zip_path, "r") as zin:
        with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.namelist():
                # Klasör mü?
                if item.endswith("/"):
                    zout.writestr(item, "")
                    continue
                ext = Path(item).suffix.lower()
                # Medya dosyası mı? Atla
                if ext in media_exts:
                    continue
                # Dosyayı kopyala
                with zin.open(item) as source:
                    zout.writestr(item, source.read())
    safe_print(f"  Arşiv korundu (medyasız raw): {zip_path.name}")
    return True


def extract_owner_name_modern(zip_file):
    for rel in ["personal_information/personal_information/personal_information.html",
                "personal_information/personal_information/instagram_profile_information.html"]:
        try:
            with zip_file.open(rel) as f:
                content = f.read().decode("utf-8", errors="replace")
        except KeyError:
            continue
        flat = html_mod.unescape(re.sub(r'<[^>]+>', '|', content))
        for key in ["Kullan\u0131c\u0131 ad\u0131", "Kullan\u0131c\u0131 Ad\u0131", "\u0130sim",
                     "Ad", "Name", "Username"]:
            m = re.search(re.escape(key) + r'\s*\|[^|]{0,4}\|?\s*([^|]{2,40})\s*\|', flat)
            if m:
                cand = m.group(1).strip()
                if cand and cand not in {"instagram kullan", "."}:
                    return cand
    return None


def extract_owner_name_json(zip_file):
    """JSON format export'ta hesap sahibinin adini personal_information JSON'dan okur."""
    for rel in ["personal_information/personal_information/personal_information.json",
                "personal_information/personal_information/instagram_profile_information.json"]:
        try:
            with zip_file.open(rel) as f:
                data = fix_json_mojibake(json.loads(f.read()))
        except Exception:
            continue
        for user in (data.get("profile_user") or []):
            if not isinstance(user, dict):
                continue
            smd = user.get("string_map_data") or {}
            for key in ("Name", "\u0130sim", "Ad", "Username"):
                cand = ((smd.get(key) or {}).get("value") or "").strip()
                if cand and len(cand) > 1:
                    return cand
    return None


def process_zip(zip_path):
    safe_print(f"Processing: {zip_path.name}")
    try:
        zip_file = zipfile.ZipFile(zip_path, "r")
    except Exception as e:
        safe_print(f"  Error opening ZIP: {e}")
        return None
    owner_username = extract_owner_from_zipname(zip_path.name)
    owner_name = extract_personal_info(zip_file)
    if not owner_name or len(owner_name.strip()) <= 1 or owner_name == ".":
        owner_name = extract_owner_name_modern(zip_file)
    if not owner_name:
        owner_name = extract_owner_name_json(zip_file)
    if not owner_name:
        owner_name = owner_username or "Sen"
    safe_print(f"  Owner: {owner_name} (username: {owner_username})")
    chat_data = {}
    msg_dirs = set()
    prefix = ""
    for name in zip_file.namelist():
        if "/messages/inbox/" in name:
            parts = name.split("/messages/inbox/")
            if len(parts) > 1:
                folder = parts[1].split("/")[0]
                msg_dirs.add(folder)
                if not prefix:
                    prefix = parts[0].rstrip("/")
    for folder in msg_dirs:
        folder_path = f"{prefix}/messages/inbox/{folder}" if prefix else f"messages/inbox/{folder}"
        chat_name = slug_from_folder(folder)
        user_id = folder.rsplit("_", 1)[-1] if "_" in folder else ""
        safe_print(f"  Chat: {chat_name} (user_id: {user_id})")
        chat_media_dir = MEDIA_DIR / chat_name
        slug = make_slug(folder)
        json_path = JSON_DIR / f"{slug}.json"
        existing_chat = None
        if json_path.exists():
            try:
                with open(json_path, "r", encoding="utf-8") as f:
                    existing_chat = json.load(f)
                    if "messages" in existing_chat:
                        # Kayitli veri sadece dedup edilir; sirasi bozulmaz (fix_order=False)
                        existing_chat["messages"] = merge_messages(existing_chat["messages"])
                        # Eski export'ta sahip mesajlari "." gonderebiliyordu;
                        # JSON import'u sender adiyla eslessin diye sahip adina normalize et
                        for em in existing_chat["messages"]:
                            if em.get("is_owner") or em.get("sender") == ".":
                                em["sender"] = owner_name
                                em["sender_display"] = owner_name
            except Exception:
                pass
        messages, participants = parse_all_message_files(zip_file, folder_path, owner_name, owner_username)
        json_messages, json_participants = parse_json_messages(zip_file, folder_path, owner_name, owner_username)
        if not participants:
            participants = json_participants
        media_map = copy_media_files(zip_file, folder_path, chat_name, chat_media_dir)
        # Ham HTML export ters siralidir -> sadece burada duzelt (fix_order=True).
        # JSON mesajlari timestamp_ms ile artan sırada parse edildiginden gerek yok.
        fresh = merge_messages(messages, fix_order=True) if messages else []
        if json_messages:
            fresh = merge_messages(fresh + json_messages) if fresh else merge_messages(json_messages)
        for fm in fresh:
            if fm.get("sender") == ".":
                fm["sender"] = owner_name
                fm["sender_display"] = owner_name
                fm["is_owner"] = True
        # JSON timestamp_ms = mesajin GERCEK zamani; dedup eslemesi icin sakla.
        # Ayni dakikada tekrar eden anahtarlar icin ilk epoch secilir (dict
        # comprehension "son" degeri tutuyordu ve ayni-dakika sirasini bozuyordu).
        epoch_by_key = {}
        for m in json_messages:
            if m.get("_ts"):
                epoch_by_key.setdefault(_msg_key(m), m["_ts"])
        all_messages = fresh
        if existing_chat and "messages" in existing_chat:
            all_messages = merge_messages(existing_chat["messages"] + fresh)
        if epoch_by_key:
            # Dedup sirasinda sona eklenen yeni mesajlar (Reacted vb.)
            # gercek zamana gore kronolojik yerine oturtulur.
            all_messages = resort_chronological(all_messages, epoch_by_key)
        for m in all_messages:
            m.pop("_ts", None)
        for m in all_messages:
            sender = m.get("sender", "")
            m["is_owner"] = sender == "." or sender == owner_name or (owner_username and sender.lower() == owner_username.lower())
            if m["is_owner"]:
                m["sender_display"] = owner_name
            if m.get("media") and media_map:
                media_filename = m["media"].split("/")[-1]
                if media_filename in media_map:
                    m["media"] = media_map[media_filename]
        all_messages.sort(key=lambda m: m.get("timestamp", ""))
        is_group = detect_group_chat(chat_name, folder, participants)
        if is_group:
            chat_name = make_group_name(folder, participants, owner_name)
        chat_info = {
            "folder": folder,
            "chat_name": chat_name,
            "user_id": user_id,
            "slug": slug,
            "owner_name": owner_name,
            "owner_username": owner_username,
            "participants": participants if participants else [chat_name],
            "messages": all_messages,
            "message_count": len(all_messages),
            "media_map": media_map,
            "name_changed": False,
            "is_group": is_group,
        }
        if existing_chat:
            old_name = existing_chat.get("chat_name", "")
            if old_name and old_name != chat_name:
                if (old_name.startswith("instagramkullanicisi") or
                        old_name.startswith("instagramuser")):
                    chat_info["chat_name"] = old_name
                    chat_info["name_changed"] = True
                elif (chat_name.startswith("instagramkullanicisi") or
                      chat_name.startswith("instagramuser")):
                    chat_info["chat_name"] = old_name
                    chat_info["name_changed"] = True
            old_media = existing_chat.get("media_map", {})
            if old_media:
                merged_media = dict(old_media)
                merged_media.update(media_map)
                chat_info["media_map"] = merged_media
        chat_data[folder] = chat_info
    if prefix:
        shared_map = copy_top_level_media(zip_file, prefix, MEDIA_DIR)
    zip_file.close()
    return chat_data, shared_map if prefix else {}


def _generate_message_html(msg, owner_name):
    sender = msg.get("sender_display", msg.get("sender", ""))
    content = msg.get("content", "")
    timestamp = msg.get("timestamp", "")
    is_owner = msg.get("is_owner", False)
    is_system = msg.get("is_system", False)
    is_empty = msg.get("is_empty", False)
    media = msg.get("media")
    media_type = msg.get("media_type")
    link = msg.get("link")
    reactions = msg.get("reactions", [])
    msg_id = msg.get("id", "")
    e = html_mod.escape
    if is_system:
        return f'<div class="msg-system" id="msg-{msg_id}"><div class="system-text">{e(content)}</div></div>'
    if is_empty or (not content and not media and not link):
        return f'<div class="msg-empty" id="msg-{msg_id}"><div class="empty-text">[mesaj yok / no message]</div></div>'
    direction = "sent" if is_owner else "received"
    sender_attr = f' data-sender="{e(sender)}"' if not is_owner else ""
    initial = sender[0].upper() if sender else "?"
    avatar_html = f'<div class="msg-avatar" data-sender="{e(sender)}">{e(initial)}</div>'
    media_html = ""
    if media:
        if media_type == "photo":
            media_html = f'<div class="msg-media"><img src="{e(media)}" loading="lazy" onclick="openMediaModal(this)" alt="photo"></div>'
        elif media_type == "video":
            media_html = f'<div class="msg-media"><div class="video-placeholder"><video src="{e(media)}" preload="metadata" onclick="openVideoModal(this)"></video></div></div>'
        elif media_type == "audio":
            media_html = f'<div class="msg-media"><div class="audio-placeholder"><span class="audio-icon">\U0001F3B5</span><audio src="{e(media)}" controls preload="metadata"></audio></div></div>'
    link_html = ""
    if link:
        display_link = e(link[:80]) + ("..." if len(link) > 80 else "")
        link_html = f'<div class="msg-link"><a href="{e(link)}" target="_blank" rel="noopener">{display_link}</a></div>'
    content_html = ""
    if content:
        if "doodle" in content.lower() or "çizim" in content.lower():
            content_html = f'<div class="msg-text doodle-msg">\U0001f3a8 Çizim (Instagram export\'a dahil değil)</div>'
        else:
            content_html = f'<div class="msg-text">{e(content)}</div>'
    reactions_html = ""
    if reactions:
        items = "".join(f"<li>{e(r)}</li>" for r in reactions)
        reactions_html = f'<div class="msg-reactions"><ul>{items}</ul></div>'
    date_display = format_date_display(timestamp)
    if is_owner:
        return (
            f'<div class="msg msg-{direction}" id="msg-{msg_id}" data-ts="{e(timestamp)}">'
            f'<div class="msg-bubble">{media_html}{content_html}{link_html}{reactions_html}</div>'
            f'<div class="msg-time">{date_display}</div>'
            f'</div>'
        )
    return (
        f'<div class="msg msg-{direction}" id="msg-{msg_id}" data-ts="{e(timestamp)}"{sender_attr}>'
        f'{avatar_html}'
        f'<div class="msg-body">'
        f'<div class="msg-sender">{e(sender)}</div>'
        f'<div class="msg-bubble">{media_html}{content_html}{link_html}{reactions_html}</div>'
        f'<div class="msg-time">{date_display}</div>'
        f'</div></div>'
    )


CHAT_CSS = """
:root {
  --bg: #141414; --surface: #1a1a1a; --surface-2: #252525;
  --bubble-sent: #5b3cc4; --bubble-received: #2a2a2a;
  --text: #e8e8e8; --text-secondary: #9a9a9a; --border: #333;
  --gradient: linear-gradient(45deg, #f09433, #e6683c, #dc2743, #cc2366, #bc1888);
  --highlight: #dc2743;
}
[data-theme="light"] {
  --bg: #ececec; --surface: #f5f5f5; --surface-2: #e0e0e0;
  --bubble-sent: #5b3cc4; --bubble-received: #d0d5db;
  --text: #1a1a1a; --text-secondary: #555; --border: #ccc;
}
* { margin: 0; padding: 0; box-sizing: border-box; }
body {
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
  background: var(--bg); color: var(--text); min-height: 100vh; transition: background 0.3s, color 0.3s;
}
.header {
  position: sticky; top: 0; z-index: 100; background: var(--surface);
  border-bottom: 1px solid var(--border); padding: 12px 16px;
  display: flex; align-items: center; gap: 12px; backdrop-filter: blur(10px);
}
.header::before {
  content: ''; position: absolute; top: 0; left: 0; right: 0; height: 2px;
  background: var(--gradient);
}
.back-btn {
  background: none; border: none; color: var(--text); font-size: 20px;
  cursor: pointer; padding: 4px 8px; border-radius: 8px;
  text-decoration: none; display: flex; align-items: center;
}
.back-btn:hover { background: var(--surface-2); }
.header-info { flex: 1; min-width: 0; }
.header-info h1 { font-size: 16px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.header-info .participants { font-size: 12px; color: var(--text-secondary); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.header-actions { display: flex; gap: 8px; align-items: center; }
.search-box input {
  background: var(--surface-2); border: 1px solid var(--border); color: var(--text);
  padding: 6px 12px; border-radius: 20px; font-size: 13px; width: 180px;
  outline: none; transition: width 0.3s;
}
.search-box input:focus { width: 240px; }
.search-close {
  background: none; border: none; color: var(--text-secondary); font-size: 18px;
  cursor: pointer; padding: 2px 6px; border-radius: 50%; margin-left: -30px;
  position: relative; z-index: 1; line-height: 1;
}
.search-close:hover { color: var(--text); background: var(--surface-2); }
.search-box { display: flex; align-items: center; position: relative; }
.toggle-btn {
  background: var(--surface-2); border: 1px solid var(--border); color: var(--text);
  padding: 6px 10px; border-radius: 20px; cursor: pointer; font-size: 13px;
}
.toggle-btn:hover { background: var(--border); }
.messages-container { max-width: 800px; margin: 0 auto; padding: 16px; display: flex; flex-direction: column; gap: 12px; }
.date-divider { text-align: center; margin: 16px 0 8px; position: sticky; top: 56px; z-index: 10; background: var(--bg); padding: 6px 0; backdrop-filter: blur(8px); }
.date-divider span {
  background: var(--surface-2); color: var(--text-secondary);
  padding: 4px 12px; border-radius: 12px; font-size: 12px; font-weight: 500;
}
.msg { max-width: 70%; display: flex; flex-direction: column; animation: fadeIn 0.2s ease; margin-bottom: 4px; }
@keyframes fadeIn { from { opacity: 0; transform: translateY(8px); } to { opacity: 1; transform: translateY(0); } }
@keyframes glowHighlight {
  0% { box-shadow: 0 0 0 0 rgba(151,63,247,0); }
  20% { box-shadow: 0 0 0 8px rgba(151,63,247,0.30), 0 0 20px 6px rgba(220,39,67,0.35); }
  45% { box-shadow: 0 0 0 4px rgba(249,188,36,0.40), 0 0 30px 14px rgba(220,39,67,0.55); }
  70% { box-shadow: 0 0 0 1px rgba(151,63,247,0.15), 0 0 16px 5px rgba(220,39,67,0.25); }
  100% { box-shadow: 0 0 0 0 rgba(220,39,67,0); }
}
.msg.highlight-glow { animation: glowHighlight 2.2s ease-out; border-radius: 14px; transition: border-radius 0.2s; }
.msg-sent { align-self: flex-end; align-items: flex-end; }
.msg-received { align-self: flex-start; align-items: flex-start; flex-direction: row; gap: 8px; }
.msg-avatar {
  width: 32px; height: 32px; border-radius: 50%; flex-shrink: 0;
  display: flex; align-items: center; justify-content: center;
  color: white; font-size: 14px; font-weight: 700; margin-top: 20px;
}
.msg-body { display: flex; flex-direction: column; max-width: 70%; }
.msg-system { text-align: center; margin: 8px 0; }
.system-text { color: var(--text-secondary); font-size: 12px; font-style: italic; padding: 4px 12px; }
.msg-empty { text-align: center; margin: 4px 0; }
.empty-text { color: var(--text-secondary); font-size: 12px; font-style: italic; }
.msg-sender { font-size: 12px; color: var(--text-secondary); margin-bottom: 3px; padding: 0 8px; font-weight: 600; }
.msg-received .msg-sender { display: inline-block; padding: 1px 8px; border-radius: 8px; background: var(--surface-2); }
.msg-bubble { padding: 8px 12px; border-radius: 18px; word-wrap: break-word; line-height: 1.4; }
.msg-sent .msg-bubble { background: var(--bubble-sent); color: white !important; border-bottom-right-radius: 4px; }
.msg-received .msg-bubble { background: var(--bubble-received); color: var(--text); border-bottom-left-radius: 4px; border-left: 3px solid var(--sender-color, #555); }
.msg-text { font-size: 14px; white-space: pre-wrap; }
.doodle-msg { opacity: 0.6; font-style: italic; font-size: 13px; }
.empty-msg { font-style: italic; opacity: 0.7; }
.msg-media { margin: 4px 0; }
.msg-media img { max-width: 300px; max-height: 400px; border-radius: 12px; cursor: pointer; transition: transform 0.2s; }
.msg-media img:hover { transform: scale(1.02); }
.msg-media video { max-width: 300px; max-height: 400px; border-radius: 12px; }
.msg-media audio { width: 260px; }
.msg-media .video-placeholder {
  position: relative; display: inline-block; cursor: pointer;
}
.msg-media .video-placeholder::after {
  content: '\\25B6'; position: absolute; top: 50%; left: 50%; transform: translate(-50%, -50%);
  font-size: 40px; color: white; text-shadow: 0 2px 8px rgba(0,0,0,0.5); pointer-events: none;
}
.msg-media .audio-placeholder {
  display: flex; align-items: center; gap: 8px; background: var(--surface-2);
  padding: 12px 16px; border-radius: 12px; min-width: 220px;
}
.msg-media .audio-placeholder .audio-icon { font-size: 24px; }
.gallery-audio-item {
  display: flex; align-items: center; justify-content: center;
  aspect-ratio: 1; background: var(--surface-2); border-radius: 8px;
  font-size: 32px;
}
.msg-link { margin-top: 4px; padding: 6px 10px; background: rgba(255,255,255,0.1); border-radius: 8px; word-break: break-all; }
.msg-link a { color: #a8d8ff; text-decoration: none; font-size: 13px; font-weight: 500; }
.msg-link a:hover { text-decoration: underline; color: #c8e8ff; }
[data-theme="light"] .msg-link a { color: #1a6dd4; }
[data-theme="light"] .msg-link a:hover { color: #0d5bb5; }
[data-theme="light"] .msg-sent .msg-link a { color: #4ee0ee; }
[data-theme="light"] .msg-sent .msg-link a:hover { color: #8af0fa; }
.msg-reactions { margin-top: 4px; }
.msg-reactions ul { list-style: none; display: flex; gap: 4px; flex-wrap: wrap; }
.msg-reactions li { background: var(--surface-2); padding: 2px 6px; border-radius: 10px; font-size: 12px; }
.msg-time { font-size: 11px; color: var(--text-secondary); margin-top: 2px; padding: 0 8px; }
.fab {
  position: fixed; bottom: 24px; right: 24px; background: var(--gradient); color: white;
  border: none; padding: 12px 20px; border-radius: 28px; font-size: 14px; font-weight: 600;
  cursor: pointer; box-shadow: 0 4px 12px rgba(0,0,0,0.3); z-index: 50; transition: transform 0.2s;
}
.fab:hover { transform: scale(1.05); }
.gallery-overlay {
  display: none; position: fixed; inset: 0; background: rgba(0,0,0,0.95);
  z-index: 200; flex-direction: column; padding: 16px;
}
.gallery-overlay.open { display: flex; }
.gallery-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; }
.gallery-header h2 { color: white; font-size: 18px; }
.gallery-close { background: none; border: none; color: white; font-size: 24px; cursor: pointer; padding: 8px; }
.gallery-grid {
  display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
  gap: 8px; overflow-y: auto; flex: 1;
}
.gallery-grid img {
  width: 100%; aspect-ratio: 1; object-fit: cover; border-radius: 8px;
  cursor: pointer; transition: transform 0.2s;
}
.gallery-grid img:hover { transform: scale(1.05); }
.modal-overlay {
  display: none; position: fixed; inset: 0; background: rgba(0,0,0,0.95);
  z-index: 300; flex-direction: column; align-items: center; justify-content: center;
}
.modal-overlay.open { display: flex; }
.modal-content { max-width: 90vw; max-height: 70vh; display: flex; flex-direction: column; align-items: center; }
.modal-content img, .modal-content video { max-width: 100%; max-height: 70vh; border-radius: 8px; }
.modal-close {
  position: absolute; top: 16px; right: 16px; background: rgba(255,255,255,0.2);
  border: none; color: white; font-size: 24px; cursor: pointer; padding: 8px 12px; border-radius: 50%;
  z-index: 10;
}
.modal-nav {
  position: absolute; top: 50%; transform: translateY(-50%);
  background: rgba(255,255,255,0.2); border: none; color: white; font-size: 24px;
  cursor: pointer; padding: 12px 16px; border-radius: 50%; z-index: 10;
}
.modal-nav.prev { left: 16px; }
.modal-nav.next { right: 16px; }
.modal-strip {
  display: flex; gap: 6px; overflow-x: auto; max-width: 90vw; padding: 8px 4px;
  align-items: center; scroll-behavior: smooth;
}
.modal-strip::-webkit-scrollbar { height: 4px; }
.modal-strip::-webkit-scrollbar-track { background: rgba(255,255,255,0.1); border-radius: 2px; }
.modal-strip::-webkit-scrollbar-thumb { background: rgba(255,255,255,0.3); border-radius: 2px; }
.modal-strip-btn {
  flex-shrink: 0; background: rgba(255,255,255,0.15); border: none; color: white;
  width: 32px; height: 32px; border-radius: 50%; cursor: pointer; font-size: 16px;
  display: flex; align-items: center; justify-content: center;
}
.modal-strip-btn:hover { background: rgba(255,255,255,0.3); }
.modal-strip-item {
  flex-shrink: 0; width: 56px; height: 56px; object-fit: cover; border-radius: 6px;
  cursor: pointer; opacity: 0.5; transition: opacity 0.2s, border-color 0.2s;
  border: 2px solid transparent;
}
.modal-strip-item:hover { opacity: 0.8; }
.modal-strip-item.active { opacity: 1; border-color: var(--highlight); }
.goto-btn {
  background: var(--gradient); color: white; border: none; padding: 8px 16px;
  border-radius: 20px; cursor: pointer; font-size: 13px; margin-top: 8px; font-weight: 600;
}
.search-results {
  display: none; position: fixed; top: 60px; right: 16px; width: 380px;
  max-height: 70vh; background: var(--surface); border: 1px solid var(--border);
  border-radius: 12px; overflow-y: auto; z-index: 150; box-shadow: 0 8px 24px rgba(0,0,0,0.3);
}
.search-results.open { display: block; }
.search-result-item { padding: 12px 16px; border-bottom: 1px solid var(--border); cursor: pointer; transition: background 0.2s; }
.search-result-item:hover { background: var(--surface-2); }
.search-result-chat {
  font-size: 12px; font-weight: 600;
  background: var(--gradient); -webkit-background-clip: text; -webkit-text-fill-color: transparent; background-clip: text;
}
.search-result-sender { font-size: 11px; color: var(--text-secondary); }
.search-result-text { font-size: 13px; color: var(--text); margin-top: 2px; }
.search-result-text mark { background: #dc2743; color: white; padding: 0 2px; border-radius: 2px; }
.search-result-date { font-size: 11px; color: var(--text-secondary); margin-top: 2px; }
.search-result-count { padding: 12px 16px; font-size: 12px; color: var(--text-secondary); text-align: center; }
@media (max-width: 600px) {
  .msg { max-width: 85%; }
  .search-box input { width: 120px; }
  .search-box input:focus { width: 160px; }
  .search-results { width: calc(100vw - 32px); right: 16px; left: 16px; }
  .fab { bottom: 16px; right: 16px; padding: 10px 16px; font-size: 13px; }
}
.name-changed { color: #f09433; font-size: 14px; margin-left: 4px; }
.theme-toggle {
  width: 40px; height: 22px; border-radius: 11px; background: var(--surface-2);
  border: 1px solid var(--border); cursor: pointer; position: relative; transition: background 0.3s;
}
.theme-toggle::after {
  content: '\\1F319'; position: absolute; left: 2px; top: 1px; font-size: 14px;
  transition: transform 0.3s; line-height: 18px;
}
[data-theme="light"] .theme-toggle::after {
  content: '\\2600\\FE0F'; transform: translateX(18px);
}
"""

INDEX_CSS = """
:root {
  --bg: #141414; --surface: #1a1a1a; --surface-2: #252525;
  --text: #e8e8e8; --text-secondary: #9a9a9a; --border: #333;
  --gradient: linear-gradient(45deg, #f09433, #e6683c, #dc2743, #cc2366, #bc1888);
}
[data-theme="light"] {
  --bg: #ececec; --surface: #f5f5f5; --surface-2: #e0e0e0;
  --text: #1a1a1a; --text-secondary: #555; --border: #ccc;
}
* { margin: 0; padding: 0; box-sizing: border-box; }
body {
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
  background: var(--bg); color: var(--text); min-height: 100vh; transition: background 0.3s, color 0.3s;
}
.hero { background: var(--gradient); padding: 40px 20px; text-align: center; color: white; position: relative; }
.hero::after {
  content: ''; position: absolute; bottom: 0; left: 0; right: 0; height: 2px;
  background: rgba(255,255,255,0.3);
}
.hero h1 { font-size: 28px; font-weight: 700; margin-bottom: 8px; }
.hero p { font-size: 14px; opacity: 0.9; }
.header-bar {
  display: flex; justify-content: space-between; align-items: center;
  padding: 12px 20px; background: var(--surface); border-bottom: 1px solid var(--border);
  position: sticky; top: 0; z-index: 10;
}
.header-bar h2 { font-size: 16px; }
.toggle-btn {
  background: var(--surface-2); border: 1px solid var(--border); color: var(--text);
  padding: 6px 10px; border-radius: 20px; cursor: pointer; font-size: 13px;
}
.toggle-btn:hover { background: var(--border); }
.owner-section { padding: 20px; max-width: 1200px; margin: 0 auto; }
.owner-header {
  display: flex; align-items: center; gap: 12px; margin-bottom: 16px;
  padding-bottom: 8px; border-bottom: 1px solid var(--border);
}
.owner-avatar {
  width: 40px; height: 40px; border-radius: 50%; background: var(--gradient);
  display: flex; align-items: center; justify-content: center;
  color: white; font-size: 18px; font-weight: 700;
}
.owner-name { font-size: 18px; font-weight: 700; }
.owner-username { font-size: 13px; color: var(--text-secondary); }
.section-title {
  font-size: 14px; font-weight: 600; color: var(--text-secondary);
  margin: 16px 0 8px; text-transform: uppercase; letter-spacing: 0.5px;
}
.chat-grid {
  display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
  gap: 12px;
}
.chat-card {
  display: flex; align-items: center; gap: 12px; padding: 14px 16px;
  background: var(--surface); border: 1px solid var(--border); border-radius: 12px;
  text-decoration: none; color: var(--text); transition: all 0.2s;
}
.chat-card:hover {
  transform: translateY(-2px); box-shadow: 0 4px 12px rgba(0,0,0,0.2);
  border-color: transparent; background: var(--surface-2);
}
.chat-avatar {
  width: 48px; height: 48px; border-radius: 50%; background: var(--gradient);
  display: flex; align-items: center; justify-content: center;
  color: white; font-size: 20px; font-weight: 700; flex-shrink: 0;
}
.chat-info { flex: 1; min-width: 0; }
.chat-name { font-weight: 600; font-size: 15px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.chat-preview {
  font-size: 12px; color: var(--text-secondary); white-space: nowrap;
  overflow: hidden; text-overflow: ellipsis; margin-top: 2px;
}
.chat-meta { display: flex; justify-content: space-between; align-items: center; margin-top: 4px; }
.chat-count { font-size: 12px; color: var(--text-secondary); }
.media-count { font-size: 11px; color: #f09433; font-weight: 600; margin-left: 6px; }
.chat-time { font-size: 11px; color: var(--text-secondary); }
.name-changed { color: #f09433; font-size: 14px; margin-left: 4px; }
.home-link {
  color: var(--text); text-decoration: none; font-size: 12px;
  padding: 4px 12px; border: 1px solid var(--border); border-radius: 20px;
  background: var(--surface-2); white-space: nowrap;
}
.home-link:hover { background: var(--border); }
.profile-bar {
  display: none; padding: 10px 20px; background: var(--surface); border-bottom: 1px solid var(--border);
  font-size: 13px; color: var(--text-secondary);
  position: sticky; top: 52px; z-index: 9;
}
.profile-bar a { text-decoration: underline; }
.theme-toggle {
  width: 40px; height: 22px; border-radius: 11px; background: var(--surface-2);
  border: 1px solid var(--border); cursor: pointer; position: relative; transition: background 0.3s;
}
.theme-toggle::after {
  content: '\\1F319'; position: absolute; left: 2px; top: 1px; font-size: 14px;
  transition: transform 0.3s; line-height: 18px;
}
[data-theme="light"] .theme-toggle::after {
  content: '\\2600\\FE0F'; transform: translateX(18px);
}
@media (max-width: 600px) {
  .chat-grid { grid-template-columns: 1fr; }
  .hero h1 { font-size: 22px; }
}
"""


def generate_chat_page(chat_info, all_chats, chat_slugs_sorted):
    chat_name = chat_info["chat_name"]
    owner_name = chat_info.get("owner_name", "Sen")
    owner_username = chat_info.get("owner_username", "")
    messages = chat_info.get("messages", [])
    participants = chat_info.get("participants", [])
    slug = chat_info["slug"]
    name_changed = chat_info.get("name_changed", False)
    is_group = chat_info.get("is_group", False)
    total_pages = 1

    chat_index_entries = []
    for s, c in all_chats.items():
        c_msgs = []
        for mi, m in enumerate(c.get("messages", [])):
            c_msgs.append({
                "date_str": m.get("timestamp", ""),
                "sender": m.get("sender_display", m.get("sender", "")),
                "content": m.get("content", "")[:150],
                "page": 0,
                "mid": m.get("id") or str(mi),
            })
        chat_index_entries.append({
            "name": c.get("chat_name", s),
            "slug": c.get("slug", s),
            "total_pages": 1,
            "messages": c_msgs,
        })

    msg_html_parts = []
    last_date = ""
    for mi, msg in enumerate(messages):
        msg_date = msg.get("timestamp", "")[:10]
        if msg_date != last_date:
            date_display = msg_date
            try:
                dt = datetime.strptime(msg_date, "%Y-%m-%d")
                months_tr = ["", "Oca", "\u015eub", "Mar", "Nis", "May", "Haz",
                             "Tem", "A\u011fu", "Eyl", "Eki", "Kas", "Ara"]
                date_display = f"{dt.day} {months_tr[dt.month]} {dt.year}"
            except (ValueError, TypeError):
                pass
            msg_html_parts.append(
                f'<div class="date-divider"><span>{html_mod.escape(date_display)}</span></div>'
            )
            last_date = msg_date
        msg_html_parts.append(_generate_message_html(msg, owner_name))
    all_messages_html = "\n".join(msg_html_parts)

    HTML_CHUNK = 80000
    html_chunks = []
    for i in range(0, len(all_messages_html), HTML_CHUNK):
        html_chunks.append(all_messages_html[i:i+HTML_CHUNK])

    display_name = chat_name
    if name_changed:
        display_name = f'{chat_name} <span class="name-changed">\u2726</span>'
    media_items = []
    for msg in messages:
        if msg.get("media"):
            media_items.append({
                "src": msg["media"],
                "type": msg.get("media_type", "photo"),
                "msg_id": msg.get("id", ""),
            })
    if is_group:
        unique_participants = list(set(p for p in participants if p != owner_name))
        participant_count = len(unique_participants) + 1
        header_sub = f"Grup \u00b7 {participant_count} \u00fcye \u00b7 {len(messages)} mesaj"
    else:
        header_sub = f"@{html_mod.escape(owner_username)} \u00b7 {len(messages)} mesaj" if owner_username else f"{len(messages)} mesaj"
    e = html_mod.escape

    chat_index_json = json.dumps(chat_index_entries, ensure_ascii=False)
    media_json = json.dumps(media_items, ensure_ascii=False)

    return f'''<!DOCTYPE html>
<html lang="tr">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{e(chat_name)} - Instagram Chat</title>
<link rel="icon" href="data:,">
<style>{CHAT_CSS}</style>
</head>
<body>
<div class="header">
  <a href="../chats.html" class="back-btn">&larr;</a>
  <div class="header-info">
    <h1>{display_name}</h1>
    <div class="participants">{header_sub}</div>
  </div>
  <div class="header-actions">
    <div class="search-box">
      <input type="text" id="globalSearch" placeholder="T\u00fcm sohbetlerde ara..." oninput="globalSearchFn(this.value)">
      <button class="search-close" id="searchClose" onclick="closeSearch()" style="display:none;">&times;</button>
    </div>
    <div class="theme-toggle" onclick="toggleTheme()" title="Tema de\u011fi\u015ftir"></div>
  </div>
</div>
<div class="messages-container" id="messagesContainer">
  <div id="pageContent"></div>
</div>
<button class="fab" id="fabBtn" onclick="openGallery()">Medya ({len(media_items)})</button>
<div class="search-results" id="searchResults"></div>
<div class="gallery-overlay" id="galleryOverlay">
  <div class="gallery-header">
    <h2>Medya Galerisi</h2>
    <button class="gallery-close" onclick="closeGallery()">&times;</button>
  </div>
  <div class="gallery-grid" id="galleryGrid"></div>
</div>
<div class="modal-overlay" id="mediaModal">
  <button class="modal-close" onclick="closeModal()">&times;</button>
  <button class="modal-nav prev" onclick="prevMedia()">&#8249;</button>
  <button class="modal-nav next" onclick="nextMedia()">&#8250;</button>
  <div class="modal-content" id="modalContent"></div>
  <div style="display:flex;align-items:center;gap:6px;margin-top:8px;max-width:90vw;">
    <button class="modal-strip-btn" onclick="scrollStrip(-1)">&lsaquo;</button>
    <div class="modal-strip" id="modalStrip"></div>
    <button class="modal-strip-btn" onclick="scrollStrip(1)">&rsaquo;</button>
  </div>
  <button class="goto-btn" id="gotoBtn" onclick="gotoMessage()">Mesaja git</button>
</div>
<script>
const _chatIndex = {chat_index_json};
const _chatSlug = "{slug}";
const _chatName = {json.dumps(chat_name)};
const _ownerName = {json.dumps(owner_name)};
const mediaFiles = {media_json};
let currentMediaIdx = 0;
let currentModalMsgId = null;
const _palette = ['#FF6B6B','#4ECDC4','#45B7D1','#96CEB4','#FFEAA7','#DDA0DD','#98D8C8','#F7DC6F','#BB8FCE','#85C1E9','#F0B27A','#82E0AA','#F1948A','#85C1E9','#D7BDE2'];
const _senderColors = {{}};
let _colorIdx = 0;
function getSenderColor(s) {{
  if (!_senderColors[s]) {{ _senderColors[s] = _palette[_colorIdx % _palette.length]; _colorIdx++; }}
  return _senderColors[s];
}}
function assignSenderColors() {{
  document.querySelectorAll(".msg-received[data-sender]").forEach(function(el) {{
    var s = el.getAttribute("data-sender");
    if (s) {{
      var c = getSenderColor(s);
      var b = el.querySelector(".msg-bubble");
      if (b) b.style.setProperty("--sender-color", c);
      var av = el.querySelector(".msg-avatar");
      if (av) av.style.background = c;
    }}
  }});
}}

var _chatHtml = "";
_chatHtml += {json.dumps(html_chunks[0] if html_chunks else "")};
{"".join(f'_chatHtml += {json.dumps(chunk)};' + chr(10) for chunk in html_chunks[1:])}
document.getElementById("pageContent").innerHTML = _chatHtml;
assignSenderColors();
document.getElementById("fabBtn").textContent = "Medya (" + mediaFiles.length + ")";

function toggleTheme() {{
  var isDark = document.body.getAttribute("data-theme") !== "light";
  document.body.setAttribute("data-theme", isDark ? "light" : "dark");
  localStorage.setItem("theme", isDark ? "light" : "dark");
}}
(function() {{
  var saved = localStorage.getItem("theme");
  if (saved) document.body.setAttribute("data-theme", saved);
  else if (window.matchMedia("(prefers-color-scheme: light)").matches) document.body.setAttribute("data-theme", "light");
}})();

function closeSearch() {{
  document.getElementById("globalSearch").value = "";
  document.getElementById("searchResults").classList.remove("open");
  document.getElementById("searchClose").style.display = "none";
}}

function openGallery() {{
  var grid = document.getElementById("galleryGrid");
  grid.innerHTML = "";
  mediaFiles.forEach(function(item, i) {{
    if (item.type === "photo") {{
      var g = document.createElement("img");
      g.src = item.src; g.loading = "lazy";
      g.onclick = function() {{ openModalBySrc(item.src); }};
      grid.appendChild(g);
    }} else if (item.type === "video") {{
      var wrap = document.createElement("div");
      wrap.className = "video-placeholder";
      wrap.style.cssText = "cursor:pointer;";
      var vid = document.createElement("video");
      vid.src = item.src; vid.preload = "metadata"; vid.muted = true;
      vid.style.cssText = "width:100%;aspect-ratio:1;object-fit:cover;border-radius:8px;";
      vid.onclick = function() {{ openModalBySrc(item.src); }};
      wrap.appendChild(vid);
      grid.appendChild(wrap);
    }} else {{
      var aud = document.createElement("div");
      aud.className = "gallery-audio-item";
      aud.innerHTML = "\\u{{1F3B5}}";
      aud.onclick = function() {{ openModalBySrc(item.src); }};
      grid.appendChild(aud);
    }}
  }});
  document.getElementById("galleryOverlay").classList.add("open");
}}
function closeGallery() {{ document.getElementById("galleryOverlay").classList.remove("open"); }}

function buildStrip() {{
  var strip = document.getElementById("modalStrip");
  strip.innerHTML = "";
  var start = Math.max(0, currentMediaIdx - 32);
  var end = Math.min(mediaFiles.length, currentMediaIdx + 32);
  var count = Math.min(64, end - start);
  for (var i = 0; i < count; i++) {{
    var idx = start + i;
    var t;
    if (mediaFiles[idx].type === "video") {{
      t = document.createElement("div");
      t.className = "modal-strip-item";
      var v = document.createElement("video");
      v.muted = true; v.preload = "metadata";
      v.style.cssText = "width:100%;height:100%;object-fit:cover;border-radius:4px;";
      v.src = mediaFiles[idx].src + "#t=0.1";
      var p = document.createElement("div");
      p.innerHTML = "\\u{{25B6}}";
      p.style.cssText = "pointer-events:none;position:absolute;top:50%;left:50%;transform:translate(-50%,-50%);text-shadow:0 1px 3px rgba(0,0,0,0.9);font-size:16px;color:white;";
      t.style.position = "relative";
      t.appendChild(v);
      t.appendChild(p);
    }} else {{
      if (mediaFiles[idx].type === "photo") {{
        t = document.createElement("img");
        t.loading = "lazy";
        t.src = mediaFiles[idx].src;
      }} else {{
        t = document.createElement("div");
        t.style.background = "var(--surface-2)";
        t.style.display = "flex";
        t.style.alignItems = "center";
        t.style.justifyContent = "center";
        t.innerHTML = "\\u{{1F3B5}}";
      }}
    }}
    t.className = "modal-strip-item" + (idx === currentMediaIdx ? " active" : "");
    t.setAttribute("data-idx", idx);
    t.onclick = (function(ii) {{ return function() {{ currentMediaIdx = ii; updateModal(); }}; }})(idx);
    strip.appendChild(t);
  }}
  var activeEl = strip.querySelector(".active");
  if (activeEl) activeEl.scrollIntoView({{ behavior: "smooth", inline: "center", block: "nearest" }});
}}

function scrollStrip(dir) {{
  var strip = document.getElementById("modalStrip");
  strip.scrollBy({{ left: dir * 200, behavior: "smooth" }});
}}

function openModal(idx, msgId) {{
  currentMediaIdx = idx;
  currentModalMsgId = msgId || null;
  updateModal();
  document.getElementById("mediaModal").classList.add("open");
}}

function openModalBySrc(src) {{
  for (var i = 0; i < mediaFiles.length; i++) {{
    if (mediaFiles[i].src === src) {{ openModal(i); return; }}
  }}
}}

function closeModal() {{ document.getElementById("mediaModal").classList.remove("open"); currentModalMsgId = null; }}

function updateModal() {{
  var item = mediaFiles[currentMediaIdx];
  var content = document.getElementById("modalContent");
  if (item.type === "video") {{
    content.innerHTML = '<video src="' + item.src + '" controls autoplay style="max-width:100%;max-height:70vh;border-radius:8px;"></video>';
  }} else if (item.type === "audio") {{
    content.innerHTML = '<div style="text-align:center;"><div style="font-size:64px;margin-bottom:16px;">\\u{{1F3B5}}</div><audio src="' + item.src + '" controls autoplay style="width:300px;"></audio></div>';
  }} else {{
    content.innerHTML = '<img src="' + item.src + '" style="max-width:100%;max-height:70vh;border-radius:8px;">';
  }}
  buildStrip();
  currentModalMsgId = item.msg_id ? "msg-" + item.msg_id : null;
  var gotoBtn = document.getElementById("gotoBtn");
  if (currentModalMsgId) {{
    gotoBtn.style.display = "inline-block";
  }} else {{
    gotoBtn.style.display = "none";
  }}
}}

function prevMedia() {{ currentMediaIdx = (currentMediaIdx - 1 + mediaFiles.length) % mediaFiles.length; updateModal(); }}
function nextMedia() {{ currentMediaIdx = (currentMediaIdx + 1) % mediaFiles.length; updateModal(); }}

document.addEventListener("keydown", function(e) {{
  if (!document.getElementById("mediaModal").classList.contains("open")) return;
  if (e.key === "Escape") closeModal();
  if (e.key === "ArrowLeft") prevMedia();
  if (e.key === "ArrowRight") nextMedia();
}});
document.getElementById("mediaModal").addEventListener("click", function(e) {{
  if (e.target === document.getElementById("mediaModal")) closeModal();
}});
document.getElementById("galleryOverlay").addEventListener("click", function(e) {{
  if (e.target === document.getElementById("galleryOverlay")) closeGallery();
}});

function openMediaModal(el) {{
  var src = el.getAttribute("src") || el.src;
  for (var i = 0; i < mediaFiles.length; i++) {{
    if (mediaFiles[i].src === src) {{
      var msgEl = el.closest(".msg");
      openModal(i, msgEl && msgEl.id ? msgEl.id : null);
      return;
    }}
  }}
}}

function openVideoModal(el) {{
  var video = el.tagName === "VIDEO" ? el : el.querySelector("video");
  if (!video) return;
  var src = video.getAttribute("src") || video.src;
  for (var i = 0; i < mediaFiles.length; i++) {{
    if (mediaFiles[i].src === src) {{
      var msgEl = el.closest(".msg");
      openModal(i, msgEl && msgEl.id ? msgEl.id : null);
      return;
    }}
  }}
}}

function scrollToMsg(mid, retries) {{
  retries = retries || 0;
  var el = document.getElementById(mid);
  if (el) {{
    el.scrollIntoView({{ behavior: "smooth", block: "center" }});
    el.classList.remove("highlight-glow");
    void el.offsetWidth;
    el.classList.add("highlight-glow");
    setTimeout(function() {{ el.classList.remove("highlight-glow"); }}, 3000);
    return true;
  }}
  if (retries < 20) {{
    setTimeout(function() {{ scrollToMsg(mid, retries + 1); }}, 150);
    return false;
  }}
  return false;
}}

function gotoMessage() {{
  if (!currentModalMsgId) return;
  var id = currentModalMsgId;
  closeModal();
  closeGallery();
  scrollToMsg(id);
}}

function _goToSearchResult(slug, page, mid) {{
  if (slug === _chatSlug) {{
    scrollToMsg("msg-" + mid);
    document.getElementById("searchResults").classList.remove("open");
  }} else {{
    window.location.href = slug + ".html?msg=" + mid;
  }}
}}

function globalSearchFn(query) {{
  var results = document.getElementById("searchResults");
  var closeBtn = document.getElementById("searchClose");
  if (!query || query.length < 2) {{ results.classList.remove("open"); closeBtn.style.display = "none"; return; }}
  closeBtn.style.display = "inline-block";
  var q = query.toLowerCase();
  var allResults = [];
  _chatIndex.forEach(function(chat) {{
    chat.messages.forEach(function(m) {{
      var text = (m.content || "").toLowerCase() + " " + (m.sender || "").toLowerCase();
      if (text.includes(q)) {{
        allResults.push({{ chat: chat, msg: m }});
      }}
    }});
  }});
  allResults.sort(function(a, b) {{
    return (b.msg.date_str || "").localeCompare(a.msg.date_str || "");
  }});
  var html = "";
  var count = 0;
  var lastChat = "";
  allResults.forEach(function(r) {{
    count++;
    var escaped = q.replace(/[.*+?^${{}}()|[\\]\\\\]/g, "\\\\$&");
    var highlighted = (r.msg.content || "").replace(new RegExp("(" + escaped + ")", "gi"), "<mark>$1</mark>");
    if (r.chat.name !== lastChat) {{
      var chatTitle = r.chat.name;
      if (count > 1) html += '</div>';
      html += '<div class="search-result-chat" style="padding:8px 16px 4px;font-weight:700;">' + chatTitle + '</div><div>';
      lastChat = r.chat.name;
    }}
    html += '<div class="search-result-item" onclick="_goToSearchResult(\\'' + r.chat.slug + '\\',0,\\'' + r.msg.mid.replace("msg-", "") + '\\')">' +
            '<div class="search-result-sender">' + (r.msg.sender || "") + '</div>' +
            '<div class="search-result-text">' + highlighted + '</div>' +
            '<div class="search-result-date">' + (r.msg.date_str || "") + '</div></div>';
  }});
  if (html) html += '</div>';
  if (!html) html = '<div class="search-result-count">Sonu\u00e7 bulunamad\u0131</div>';
  else html = '<div class="search-result-count">' + count + ' sonu\u00e7 bulundu (t\u00fcm sohbetler)</div>' + html;
  results.innerHTML = html;
  results.classList.add("open");
}}

document.getElementById("globalSearch").addEventListener("keydown", function(e) {{
  if (e.key === "Escape") {{
    closeSearch();
    this.blur();
  }}
}});

(function() {{
  var params = new URLSearchParams(window.location.search);
  var msg = params.get("msg");
  if (msg) {{
    var mid = "msg-" + msg;
    setTimeout(function() {{
      var el = document.getElementById(mid);
      if (el) {{
        el.scrollIntoView({{ behavior: "smooth", block: "center" }});
        el.classList.add("highlight-glow");
        setTimeout(function() {{ el.classList.remove("highlight-glow"); }}, 3000);
      }} else {{
        var parts = msg.split("-");
        var pg = parseInt(parts[0]);
        if (!isNaN(pg) && pg >= 0) {{
          setTimeout(function() {{
            var el2 = document.getElementById(mid);
            if (el2) {{
              el2.scrollIntoView({{ behavior: "smooth", block: "center" }});
              el2.classList.add("highlight-glow");
              setTimeout(function() {{ el2.classList.remove("highlight-glow"); }}, 3000);
            }}
          }}, 300);
        }}
      }}
    }}, 300);
  }} else {{
    window.scrollTo(0, document.body.scrollHeight);
  }}
}})();
</script>
</body>
</html>'''


def generate_index_page(all_chats, all_chats_sorted):
    e = html_mod.escape
    total_msgs = sum(c.get("message_count", 0) for c in all_chats.values())

    owners = {}
    for folder in all_chats_sorted:
        chat = all_chats[folder]
        owner = chat.get("owner_username") or chat.get("owner_name", "unknown")
        if owner not in owners:
            owners[owner] = {"chats": [], "display_name": chat.get("owner_name", owner), "username": owner}
        owners[owner]["chats"].append((folder, chat))

    owner_sections = []
    for owner_key, owner_data in owners.items():
        dm_chats = []
        group_chats = []
        for folder, chat in owner_data["chats"]:
            if chat.get("is_group"):
                group_chats.append((folder, chat))
            else:
                dm_chats.append((folder, chat))

        def build_cards(chat_list):
            cards = []
            for folder, chat in chat_list:
                slug = chat["slug"]
                name = chat["chat_name"]
                count = chat.get("message_count", 0)
                name_changed = chat.get("name_changed", False)
                messages = chat.get("messages", [])
                last_msg = ""
                last_time = ""
                if messages:
                    last_m = messages[-1]
                    last_msg = last_m.get("content", "")
                    if last_m.get("sender_display"):
                        last_msg = f"{last_m['sender_display']}: {last_msg}"
                    last_msg = last_msg[:60] + ("..." if len(last_msg) > 60 else "")
                    last_time = last_m.get("timestamp", "")
                    if last_time:
                        try:
                            dt = datetime.strptime(last_time, "%Y-%m-%d %H:%M")
                            last_time = f"{dt.day:02d}.{dt.month:02d}.{dt.year}"
                        except (ValueError, TypeError):
                            last_time = last_time[:10]
                display = e(name)
                if name_changed:
                    display += ' <span class="name-changed">\u2726</span>'
                initial = e(name[0].upper()) if name else "?"
                media_count = sum(1 for m in chat.get("messages", []) if m.get("media"))
                meta_extra = f'<span class="media-count">{media_count} medya</span>' if media_count > 0 else ''
                cards.append(
                    f'<a href="html/{e(slug)}.html" class="chat-card">'
                    f'<div class="chat-avatar">{initial}</div>'
                    f'<div class="chat-info"><div class="chat-name">{display}</div>'
                    f'<div class="chat-preview">{e(last_msg)}</div>'
                    f'<div class="chat-meta"><span class="chat-count">{count} mesaj</span>'
                    f'{meta_extra}'
                    f'<span class="chat-time">{e(last_time)}</span></div>'
                    f'</div></a>'
                )
            return "\n".join(cards) if cards else ""

        dm_html = build_cards(dm_chats)
        group_html = build_cards(group_chats)

        sections = []
        if dm_html:
            sections.append(f'<div class="section-title">1:1 Sohbetler ({len(dm_chats)})</div><div class="chat-grid">{dm_html}</div>')
        if group_html:
            sections.append(f'<div class="section-title">Gruplar ({len(group_chats)})</div><div class="chat-grid">{group_html}</div>')

        owner_display = e(owner_data["display_name"])
        owner_user = e(owner_data["username"])
        initial = owner_user[0].upper() if owner_user else "?"
        owner_slug = make_slug(owner_key) if owner_key else ""
        owner_sections.append(
            f'<div class="owner-section" data-owner="{e(owner_slug)}">'
            f'<div class="owner-header">'
            f'<div class="owner-avatar">{initial}</div>'
            f'<div><div class="owner-name">{owner_display}</div>'
            f'<div class="owner-username">@{owner_user}</div></div>'
            f'</div>'
            f'{"".join(sections)}'
            f'</div>'
        )

    all_html = "\n".join(owner_sections) if owner_sections else '<div style="text-align:center;color:var(--text-secondary);padding:40px">Sohbet bulunamad\u0131</div>'

    return f'''<!DOCTYPE html>
<html lang="tr">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Instagram Chat Archive</title>
<link rel="icon" href="data:,">
<style>{INDEX_CSS}</style>
</head>
<body>
<div class="hero">
  <h1>Instagram Chat Archive</h1>
  <p>{len(all_chats)} sohbet &bull; {total_msgs} toplam mesaj &bull; {len(owners)} hesap</p>
</div>
<div class="header-bar">
  <a href="index.html" class="home-link">&#8962; Ana Menü</a>
  <h2>Sohbetler</h2>
  <div class="theme-toggle" onclick="toggleTheme()" title="Tema de\u011fi\u015ftir"></div>
</div>
<div id="profile-bar" class="profile-bar" style="display:none;"></div>
{all_html}
<script>
function toggleTheme() {{
  var isDark = document.body.getAttribute("data-theme") !== "light";
  document.body.setAttribute("data-theme", isDark ? "light" : "dark");
  localStorage.setItem("theme", isDark ? "light" : "dark");
}}
(function() {{
  var saved = localStorage.getItem("theme");
  if (saved) document.body.setAttribute("data-theme", saved);
  else if (window.matchMedia("(prefers-color-scheme: light)").matches) document.body.setAttribute("data-theme", "light");
}})();
function clearProfile() {{
  localStorage.removeItem("insta_profile");
  window.location = "chats.html";
}}
// Profile filter from URL
(function() {{
  var params = new URLSearchParams(window.location.search);
  var profile = params.get("profile");
  if (!profile) {{
    profile = localStorage.getItem("insta_profile");
  }}
  if (profile) {{
    var bar = document.getElementById("profile-bar");
    var sections = document.querySelectorAll(".owner-section");
    var found = false;
    sections.forEach(function(s) {{
      if (s.getAttribute("data-owner") === profile) {{
        s.style.display = "";
        found = true;
      }} else {{
        s.style.display = "none";
      }}
    }});
    if (found) {{
      bar.style.display = "block";
      bar.innerHTML = '<span>Filtre: <strong>' + profile + '</strong></span> ' +
        '<a href="#" onclick="clearProfile();return false;" style="margin-left:12px;color:var(--accent);">Tümünü Göster</a>';
    }}
    localStorage.setItem("insta_profile", profile);
  }}
}})();
</script>
</body>
</html>'''


def generate_search_index(all_chats):
    index = []
    for s, chat in all_chats.items():
        messages = chat.get("messages", [])
        pages = split_into_pages(messages)
        total_pages = len(pages)
        chat_msgs = []
        for pi, page_msgs in enumerate(pages):
            for mi, m in enumerate(page_msgs):
                chat_msgs.append({
                    "date_str": m.get("timestamp", ""),
                    "sender": m.get("sender_display", m.get("sender", "")),
                    "content": m.get("content", "")[:150],
                    "page": pi,
                    "mid": m.get("id") or str(mi),
                })
        index.append({
            "name": chat.get("chat_name", s),
            "slug": chat.get("slug", s),
            "total_pages": total_pages,
            "messages": chat_msgs,
        })
    return index


def backup_index():
    for target in [INDEX_HTML, CHATS_HTML]:
        if not target.exists():
            continue
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        stem = target.stem
        backup_path = BACKUP_DIR / f"{stem}_{ts}.html"
        shutil.copy2(target, backup_path)
        backups = sorted(BACKUP_DIR.glob(f"{stem}_*.html"))
        while len(backups) > 5:
            oldest = backups.pop(0)
            oldest.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Ek sayfalar: menü (index), tüm veriler, tipik listeler, raw, istatistik, arama
# ---------------------------------------------------------------------------
DATA_CSS = """
:root {
  --bg: #141414; --surface: #1a1a1a; --surface-2: #252525;
  --text: #e8e8e8; --text-secondary: #9a9a9a; --border: #333;
  --accent: #dc2743;
  --gradient: linear-gradient(45deg, #f09433, #e6683c, #dc2743, #cc2366, #bc1888);
}
[data-theme="light"] {
  --bg: #ececec; --surface: #f5f5f5; --surface-2: #e0e0e0;
  --text: #1a1a1a; --text-secondary: #555; --border: #ccc;
}
* { margin: 0; padding: 0; box-sizing: border-box; }
body {
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
  background: var(--bg); color: var(--text); min-height: 100vh; transition: background 0.3s, color 0.3s;
}
.header {
  position: sticky; top: 0; z-index: 100; background: var(--surface);
  border-bottom: 1px solid var(--border); padding: 12px 16px;
  display: flex; align-items: center; gap: 12px; backdrop-filter: blur(10px);
}
.header::before {
  content: ''; position: absolute; top: 0; left: 0; right: 0; height: 2px;
  background: var(--gradient);
}
.back-btn {
  background: none; border: none; color: var(--text); font-size: 20px;
  cursor: pointer; padding: 4px 8px; border-radius: 8px; text-decoration: none;
  display: flex; align-items: center;
}
.back-btn:hover { background: var(--surface-2); }
.header-info { flex: 1; min-width: 0; }
.header-info h1 { font-size: 16px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.header-info .participants { font-size: 12px; color: var(--text-secondary); }
.header-actions { display: flex; gap: 8px; align-items: center; }
.theme-toggle {
  width: 40px; height: 22px; border-radius: 11px; background: var(--surface-2);
  border: 1px solid var(--border); cursor: pointer; position: relative; transition: background 0.3s; flex-shrink: 0;
}
.theme-toggle::after {
  content: '\\1F319'; position: absolute; left: 2px; top: 1px; font-size: 14px;
  transition: transform 0.3s; line-height: 18px;
}
[data-theme="light"] .theme-toggle::after { content: '\\2600\\FE0F'; transform: translateX(18px); }
.wrap { max-width: 1000px; margin: 0 auto; padding: 20px 16px 60px; }
.acc-header {
  display: flex; align-items: center; gap: 12px; margin: 28px 0 10px;
  padding-bottom: 8px; border-bottom: 1px solid var(--border);
}
.acc-avatar {
  width: 40px; height: 40px; border-radius: 50%; background: var(--gradient);
  display: flex; align-items: center; justify-content: center;
  color: white; font-size: 18px; font-weight: 700; flex-shrink: 0;
}
.acc-name { font-size: 17px; font-weight: 700; }
.acc-user { font-size: 12px; color: var(--text-secondary); }
.section-title {
  font-size: 13px; font-weight: 600; color: var(--text-secondary);
  margin: 18px 0 8px; text-transform: uppercase; letter-spacing: 0.5px;
  display: flex; justify-content: space-between; align-items: center;
}
.group-cards { display: flex; flex-direction: column; gap: 8px; }
details.group {
  background: var(--surface); border: 1px solid var(--border); border-radius: 12px;
  overflow: hidden;
}
details.group > summary {
  padding: 12px 16px; cursor: pointer; font-weight: 600; font-size: 14px;
  list-style: none; display: flex; justify-content: space-between; align-items: center;
}
details.group > summary::-webkit-details-marker { display: none; }
details.group > summary:hover { background: var(--surface-2); }
details.group > summary::after { content: '\\25BC'; font-size: 11px; color: var(--text-secondary); transition: transform 0.2s; }
details.group[open] > summary::after { transform: rotate(180deg); }
.group-body { padding: 4px 12px 12px; }
.files { display: flex; flex-wrap: wrap; gap: 6px; padding: 4px 0; }
.file-chip {
  background: var(--surface-2); border: 1px solid var(--border); border-radius: 16px;
  padding: 4px 10px; font-size: 12px; color: var(--text); cursor: pointer;
}
.file-chip:hover { background: var(--border); }
.panels { display: flex; flex-direction: column; gap: 8px; margin-top: 8px; }
.p-card {
  background: var(--surface-2); border: 1px solid var(--border); border-radius: 10px;
  padding: 10px 12px;
}
.p-title { font-weight: 700; font-size: 14px; margin-bottom: 6px; }
.p-row {
  display: flex; gap: 10px; padding: 2px 0;
  font-size: 13px; line-height: 1.4; word-break: break-word;
  border-bottom: 1px solid rgba(128,128,128,0.15);
}
.p-row:last-child { border-bottom: none; }
.p-key { color: var(--text-secondary); flex: 0 0 150px; font-weight: 600; }
.p-val { flex: 1; }
.p-links { display: flex; flex-direction: column; gap: 2px; padding-top: 4px; }
.p-links a { color: #1a6dd4; font-size: 12px; word-break: break-all; }
[data-theme="light"] .p-links a { color: #1a6dd4; }
.desc { font-size: 13px; color: var(--text-secondary); line-height: 1.6; margin-bottom: 12px; }
.stats-table { width: 100%; border-collapse: collapse; font-size: 13px; }
.stats-table th {
  text-align: left; padding: 8px 10px; color: var(--text-secondary);
  border-bottom: 2px solid var(--border); font-size: 12px; text-transform: uppercase;
}
.stats-table td { padding: 8px 10px; border-bottom: 1px solid var(--border); }
.search-input {
  width: 100%; background: var(--surface-2); border: 1px solid var(--border);
  color: var(--text); padding: 12px 16px; border-radius: 24px; font-size: 14px;
  outline: none;
}
.search-input:focus { border-color: var(--accent); }
.res-item {
  display: block; background: var(--surface); border: 1px solid var(--border);
  border-radius: 10px; padding: 10px 14px; margin-top: 8px; text-decoration: none;
  color: var(--text);
}
.res-item:hover { background: var(--surface-2); }
.res-chat { font-size: 12px; font-weight: 700; color: var(--accent); }
.res-meta { font-size: 11px; color: var(--text-secondary); margin-top: 2px; }
.res-text { font-size: 13px; margin-top: 3px; }
.raw-note {
  background: var(--surface); border: 1px solid var(--border); border-radius: 12px;
  padding: 14px 16px; font-size: 13px; line-height: 1.5; margin-bottom: 14px;
}
"""


MENU_CSS = """
:root {
  --bg: #141414; --surface: #1a1a1a; --surface-2: #252525;
  --text: #e8e8e8; --text-secondary: #9a9a9a; --border: #333;
}
[data-theme="light"] {
  --bg: #ececec; --surface: #f5f5f5; --surface-2: #e0e0e0;
  --text: #1a1a1a; --text-secondary: #555; --border: #ccc;
}
* { margin: 0; padding: 0; box-sizing: border-box; }
body {
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
  background: var(--bg); color: var(--text); min-height: 100vh; transition: background 0.3s, color 0.3s;
}
.hero {
  background: linear-gradient(135deg, #141414, #2a1a3a);
  position: relative; padding: 48px 24px 36px; text-align: center; overflow: hidden;
}
[data-theme="light"] .hero { background: linear-gradient(135deg, #e9e4f5, #fdf2f4); }
.hero::before, .hero::after {
  content: ''; position: absolute; width: 340px; height: 340px; border-radius: 50%;
  filter: blur(80px); opacity: 0.45; pointer-events: none;
}
.hero::before {
  background: linear-gradient(45deg, #f09433, #dc2743, #bc1888);
  top: -160px; left: -100px;
}
.hero::after {
  background: linear-gradient(45deg, #833ab4, #fd1d1d, #fcb045);
  bottom: -180px; right: -120px; opacity: 0.3;
}
.hero-inner { position: relative; z-index: 1; max-width: 1000px; margin: 0 auto; }
.hero-logo {
  width: 66px; height: 66px; border-radius: 18px; margin: 0 auto 16px;
  background: linear-gradient(45deg, #f09433, #e6683c, #dc2743, #cc2366, #bc1888);
  display: flex; align-items: center; justify-content: center;
  font-size: 30px; color: white; box-shadow: 0 8px 30px rgba(220,39,67,0.5);
}
.hero h1 { font-size: 30px; font-weight: 800; color: #fff; margin-bottom: 8px; letter-spacing: -0.5px; }
[data-theme="light"] .hero h1 { color: #1a1a1a; }
.hero p { font-size: 14px; color: #bbb; max-width: 640px; margin: 0 auto; line-height: 1.6; }
[data-theme="light"] .hero p { color: #555; }
.chips { max-width: 1000px; margin: 20px auto 0; padding: 0 20px; display: flex; flex-wrap: wrap; gap: 10px; }
.chip {
  background: var(--surface); border: 1px solid var(--border); border-radius: 40px;
  padding: 8px 14px; display: inline-flex; gap: 8px; align-items: center; font-size: 13px;
}
.chip-label { color: var(--text-secondary); font-weight: 500; }
.chip-val { font-weight: 700; }
.toolbar {
  max-width: 1000px; margin: 28px auto 0; padding: 0 20px;
  display: flex; align-items: center; gap: 10px;
}
.menu-search {
  flex: 1; background: var(--surface); border: 1px solid var(--border); color: var(--text);
  padding: 11px 16px; border-radius: 24px; font-size: 14px; outline: none;
}
.menu-search:focus { border-color: #dc2743; }
.menu-search-btn {
  background: linear-gradient(45deg, #dc2743, #cc2366); color: white; border: none;
  padding: 11px 18px; border-radius: 24px; cursor: pointer; font-size: 14px; font-weight: 600;
}
.theme-toggle {
  width: 40px; height: 22px; border-radius: 11px; background: var(--surface-2);
  border: 1px solid var(--border); cursor: pointer; position: relative; flex-shrink: 0;
}
.theme-toggle::after {
  content: '\\1F319'; position: absolute; left: 2px; top: 1px; font-size: 14px;
  transition: transform 0.3s; line-height: 18px;
}
[data-theme="light"] .theme-toggle::after { content: '\\2600\\FE0F'; transform: translateX(18px); }
.grid { max-width: 1000px; margin: 22px auto 0; padding: 0 20px 60px; display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 16px; }
.tile {
  text-decoration: none; color: #fff; background: var(--surface); border: 1px solid var(--border);
  border-radius: 16px; overflow: hidden; display: flex; flex-direction: column;
  transition: transform 0.15s, box-shadow 0.15s, background 0.2s;
}
.tile:hover { transform: translateY(-3px); box-shadow: 0 10px 24px rgba(0,0,0,0.4); background: var(--surface-2); }
.tile-accent { height: 6px; width: 100%; }
.tile h3 { margin: 12px 14px 4px; font-size: 17px; color: var(--text); }
.tile p { margin: 0 14px 14px; font-size: 13px; color: var(--text-secondary); line-height: 1.45; }
.footer { max-width: 1000px; margin: 0 auto; padding: 0 20px 40px; font-size: 12px; color: var(--text-secondary); text-align: center; line-height: 1.6; }
.profile-selector {
  max-width: 1000px; margin: 20px auto 0; padding: 0 20px;
}
.profile-selector-header {
  font-size: 13px; font-weight: 600; color: var(--text-secondary);
  margin-bottom: 12px; text-transform: uppercase; letter-spacing: 0.5px;
}
.profile-cards {
  display: flex; flex-wrap: wrap; gap: 12px;
}
.profile-card {
  text-decoration: none; color: var(--text); background: var(--surface); border: 1px solid var(--border);
  border-radius: 12px; padding: 12px 16px; min-width: 140px; max-width: 180px;
  display: flex; flex-direction: column; align-items: center; text-align: center;
  transition: transform 0.15s, box-shadow 0.15s, background 0.2s, border-color 0.2s;
}
.profile-card:hover { transform: translateY(-2px); box-shadow: 0 8px 20px rgba(0,0,0,0.3); background: var(--surface-2); }
.profile-card.active { border-color: #dc2743; background: var(--surface-2); box-shadow: 0 0 0 2px #dc2743; }
.profile-notice { text-align: center; color: var(--text-secondary); padding: 16px; font-size: 14px; }
.profile-avatar {
  width: 48px; height: 48px; border-radius: 50%; background: linear-gradient(45deg, #f09433, #dc2743, #bc1888);
  display: flex; align-items: center; justify-content: center; color: white; font-size: 20px; font-weight: 700; margin-bottom: 8px;
}
.profile-name { font-size: 15px; font-weight: 600; margin-bottom: 2px; }
.profile-user { font-size: 12px; color: var(--text-secondary); }
@media (max-width: 600px) {
  .hero h1 { font-size: 24px; }
  .grid { grid-template-columns: 1fr; }
  .profile-cards { justify-content: center; }
}
"""


def _panel_rows_html(rows, e):
    out = []
    for row in rows:
        row = [r for r in row if r]
        if not row:
            continue
        if len(row) == 1:
            out.append(f'<div class="p-row"><span class="p-val">{e(row[0])}</span></div>')
        else:
            out.append(f'<div class="p-row"><span class="p-key">{e(row[0])}</span><span class="p-val">{e(" — ".join(row[1:]))}</span></div>')
    return "".join(out)


def build_panels_html(panels, e):
    cards = []
    for p in panels:
        title = (p.get("title") or "").strip()
        rows_html = _panel_rows_html(p.get("rows", []), e)
        links_html = ""
        if p.get("links"):
            lis = "".join(f'<a href="{e(u)}" target="_blank" rel="noopener">{e(u[:70])}</a>' for u in p["links"])
            links_html = f'<div class="p-links">{lis}</div>'
        body = rows_html + links_html
        if not body:
            continue
        cards.append(f'<div class="p-card"><div class="p-title">{e(title) if title else "—"}</div>{body}</div>')
    return "".join(cards)


def _subpage_shell(title, subtitle, css, body_html, extra_js=""):
    return f'''<!DOCTYPE html>
<html lang="tr">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{html_mod.escape(title)}</title>
<link rel="icon" href="data:,">
<style>{css}</style>
</head>
<body>
<div class="header">
  <a href="index.html" class="back-btn">&larr;</a>
  <div class="header-info"><h1>{html_mod.escape(title)}</h1><div class="participants">{html_mod.escape(subtitle)}</div></div>
  <div class="header-actions">
    <div class="theme-toggle" onclick="toggleTheme()" title="Tema de\u011fi\u015ftir"></div>
  </div>
</div>
<div id="profile-bar" class="profile-bar" style="display:none;"></div>
<div class="wrap">
{body_html}
</div>
<script>
function toggleTheme() {{
  var isDark = document.body.getAttribute("data-theme") !== "light";
  document.body.setAttribute("data-theme", isDark ? "light" : "dark");
  localStorage.setItem("theme", isDark ? "light" : "dark");
}}
(function() {{
  var saved = localStorage.getItem("theme");
  if (saved) document.body.setAttribute("data-theme", saved);
  else if (window.matchMedia("(prefers-color-scheme: light)").matches) document.body.setAttribute("data-theme", "light");
}})();
function clearProfile() {{
  localStorage.removeItem("insta_profile");
  window.location.href = window.location.pathname;
}}
(function() {{
  var params = new URLSearchParams(window.location.search);
  var profile = params.get("profile");
  if (!profile) profile = localStorage.getItem("insta_profile") || "";
  if (profile) {{
    var sections = document.querySelectorAll(".owner-section");
    var found = false;
    sections.forEach(function(s) {{
      if (s.getAttribute("data-owner") === profile) {{ s.style.display = ""; found = true; }} else {{ s.style.display = "none"; }}
    }});
    var bar = document.getElementById("profile-bar");
    if (bar && found) {{
      bar.style.display = "block";
      bar.innerHTML = '<span>Filtre: <strong>' + profile + '</strong></span> ' +
        '<a href="#" onclick="clearProfile();return false;" style="margin-left:12px;color:var(--accent);">Tümünü Göster</a>';
    }}
    localStorage.setItem("insta_profile", profile);
  }} else {{
    localStorage.removeItem("insta_profile");
  }}
}})();
{extra_js}
</script>
</body>
</html>'''


def generate_data_page(account):
    e = html_mod.escape
    user = account.get("username") or account.get("owner") or "?"
    display = account.get("display_name") or user
    initial = e(user[0].upper()) if user else "?"
    sections = account.get("sections", {})
    groups = {}
    for rel, sec in sections.items():
        g = sec.get("groups", ["di\u011fer"])[0]
        if g in GROUP_LABELS:
            g_label = GROUP_LABELS[g]
        else:
            g_label = g.replace("_", " ").title()
        groups.setdefault(g_label, []).append(sec)
    groups_html = []
    for g_label in sorted(groups.keys()):
        files = groups[g_label]
        file_chips = "".join(
            f'<button class="file-chip" onclick="document.getElementById({chr(39)}f_{e(make_slug(sec["basename"] + "_" + str(i)))}{chr(39)}).scrollIntoView({{behavior:"smooth",block:"center"}});">'
            f'{e(sec["label"])}</button>'
            for i, sec in enumerate(files)
        )
        panel_blocks = []
        for i, sec in enumerate(files):
            fid = "f_" + make_slug(sec["basename"] + "_" + str(i))
            count = len(sec.get("panels", []))
            title = sec.get("label", "?")
            panels_html = build_panels_html(sec.get("panels", []), e)
            files_list = ""
            panel_blocks.append(
                f'<details class="group" id="{e(fid)}" style="margin-top:6px;">'
                f'<summary><span>{e(title)}</span><span style="font-weight:500;font-size:12px;color:var(--text-secondary);">{count} kay\u0131t</span></summary>'
                f'<div class="group-body"><div class="panels">{panels_html}</div></div>'
                f'</details>'
            )
        group_html = (
            f'<div class="section-title"><span>{e(g_label)}</span><span style="font-size:11px;">{len(files)} dosya</span></div>'
            f'<div class="group-cards">'
            f'<details class="group"><summary><span>Hepsi \u00f6zet</span><span style="font-size:12px;color:var(--text-secondary);">{len(files)} dosya</span></summary>'
            f'<div class="group-body"><div class="files">{file_chips}</div>{files_list}</div></details>'
            + "".join(panel_blocks) +
            f'</div>'
        )
        groups_html.append(group_html)
    all_groups = "".join(groups_html) if groups_html else '<div class="desc">Bu hesap i\u00e7in mesajlar d\u0131\u015f\u0131nda veri b\u00f6l\u00fcm\u00fc bulunamad\u0131.</div>'
    body = (
        f'<div class="acc-header"><div class="acc-avatar">{initial}</div>'
        f'<div><div class="acc-name">{e(display)}</div><div class="acc-user">@{e(user)}</div></div></div>'
        f'<div class="desc">Instagram ar\u015fivinden \u00e7\u0131kar\u0131lan t\u00fcm b\u00f6l\u00fcmler (sohbetler ayr\u0131ca <a href="chats.html" style="color:var(--accent);">Sohbetler</a> sayfas\u0131ndad\u0131r). Orijinal verilere di\u015f dokunulmaz; bu sayfa yaln\u0131zca g\u00f6r\u00fcnt\u00fclenebilir \u00f6zet \u00fcretir.</div>'
        + all_groups
    )
    slug = make_slug(user or display)
    html = _subpage_shell(f"T\u00fcm Veriler \u00b7 {display}", f"@{user}", DATA_CSS, body)
    out_path = SYNCED_DIR / f"data_{slug}.html"
    out_path.write_text(html, encoding="utf-8")


TYPED_TILES = [
    ("followers", "Takip\u00e7iler", "Takip eden kullan\u0131c\u0131lar", "#B388FF", ["followers_1.html", "followers.html"]),
    ("following", "Takip Edilenler", "Takip edilen profiller", "#66BB6A", ["following.html"]),
    ("saved", "Kaydedilen G\u00f6nderiler", "Kaydetti\u011fin g\u00f6nderiler ve reels", "#FFB300", ["saved_posts.html"]),
    ("liked_posts", "Be\u011fenilen G\u00f6nderiler", "Be\u011fendi\u011fin g\u00f6nderiler", "#FF3B57", ["liked_posts.html"]),
    ("profile_searches", "Profil Aramalar\u0131", "Yak\u0131nlarda arad\u0131\u011f\u0131n profiller", "#29B6F6", ["profile_searches.html", "recent_searches"]),
    ("login_activity", "Giri\u015f Ge\u00e7mi\u015fi", "Giri\u015f yapt\u0131\u011f\u0131n cihaz ve IP kay\u0131tlar\u0131", "#EC407A", ["login_activity.html"]),
    ("devices", "Cihazlar", "Giri\u015f yap\u0131lan cihazlar", "#AB47BC", ["devices.html"]),
    ("signup_details", "Kay\u0131t Bilgileri", "Hesap olu\u015fturma detaylar\u0131", "#26A69A", ["signup_details.html"]),
    ("link_history", "Link Ge\u00e7mi\u015fi", "T\u0131klanan linkler", "#29B6F6", ["link_history.html"]),
    ("story_likes", "Story Be\u011fenileri", "Be\u011fendi\u011fin hikayeler", "#FFA726", ["story_likes.html"]),
    ("ads_viewed", "\u0130zlenen Reklamlar", "Reklam g\u00f6r\u00fcnt\u00fcleme ge\u00e7mi\u015fi", "#8D6E63", ["ads_viewed.html"]),
    ("posts_viewed", "\u0130zlenen G\u00f6nderiler", "G\u00f6r\u00fcnt\u00fclenen g\u00f6nderiler", "#7986CB", ["posts_viewed.html"]),
    ("threads_viewed", "\u0130zlenen Threads", "Threads g\u00f6r\u00fcnt\u00fcleme ge\u00e7mi\u015fi", "#4DB6AC", ["threads_viewed.html"]),
    ("audience_insights", "Kitle Analizi", "Takip\u00e7i ve kitle istatistikleri", "#5C6BC0", ["audience_insights.html"]),
    ("last_known_location", "Son Bilinen Konum", "Son kaydedilen konum", "#1DE9B6", ["last_known_location.html"]),
    ("profile_info", "Profil Bilgilerin", "Profil ve hesap bilgileri", "#7C4DFF", ["personal_information.html", "instagram_profile_information.html"]),
]


def _section_matches(sec, matchers):
    # Uzantilardan arindirilmis, kelime sinirli karsilastirma:
    # followers_1.json == followers_1.html, link_history -> your_link_history_settings
    # ama 'threads_viewed' icinden 'ads_viewed' GECMEZ (tirnaklik yanlis eslesme).
    base = sec.get("basename", "")
    stem = base.rsplit(".", 1)[0] if "." in base else base
    stem = stem.lower()
    for mm in matchers:
        mstem = (mm.rsplit(".", 1)[0] if "." in mm else mm).lower()
        if not mstem:
            continue
        if stem == mstem:
            return True
        if re.search(r"(?:^|[^a-z0-9])" + re.escape(mstem) + r"(?:[^a-z0-9]|$)", stem):
            return True
    return False


def generate_typed_pages(accounts):
    e = html_mod.escape
    pages_meta = []
    for slug, label, desc, color, matchers in TYPED_TILES:
        entries = []
        for acc in accounts:
            section = None
            for rel, sec in acc.get("sections", {}).items():
                # Threads verisi sadece "threads_viewed" kutusunda gorunsun;
                # diger kutular Instagram verisini gostermeli.
                groups = sec.get("groups") or ["", ""]
                if len(groups) > 1 and str(groups[1]).lower() == "threads" and slug != "threads_viewed":
                    continue
                if _section_matches(sec, matchers):
                    section = sec
                    break
            if section and section.get("panels"):
                entries.append({
                    "username": acc.get("username") or acc.get("owner") or "?",
                    "display": acc.get("display_name") or acc.get("username") or "?",
                    "slug": make_slug(acc.get("username") or acc.get("display_name") or ""),
                    "panels": section["panels"],
                })
        if not entries:
            continue
        sections_html = []
        for ent in entries:
            acc_html = (
                f'<div class="acc-header"><div class="acc-avatar">{e(ent["display"][0].upper()) if ent["display"] else "?"}</div>'
                f'<div><div class="acc-name">{e(ent["display"])}</div><div class="acc-user">@{e(ent["username"])}</div></div></div>'
            )
            panels_html = build_panels_html(ent["panels"], e)
            sections_html.append(
                f'<div class="owner-section" data-owner="{e(ent.get("slug", ""))}">'
                + acc_html + f'<div class="panels">{panels_html}</div></div>'
            )
        total = sum(len(e_["panels"]) for e_ in entries)
        body = f'<div class="desc">{e(desc)} \u00b7 toplam {total} kay\u0131t</div>' + "".join(sections_html)
        html = _subpage_shell(label, f"{total} kay\u0131t", DATA_CSS, body)
        (SYNCED_DIR / f"{slug}.html").write_text(html, encoding="utf-8")
        pages_meta.append((slug, {"label": label, "desc": desc, "color": color}))
    return pages_meta


def generate_media_page(all_chats):
    e = html_mod.escape
    items = []
    total_media = 0
    for folder, chat in all_chats.items():
        chat_slug = chat.get("slug", folder)
        chat_name = chat.get("chat_name", folder)
        owner = chat.get("owner_username") or chat.get("owner_name", "?")
        for msg in chat.get("messages", []):
            media_path = msg.get("media")
            media_type = msg.get("media_type") or "dosya"
            if media_path:
                total_media += 1
                msg_id = msg.get("id", "")
                timestamp = msg.get("timestamp", "")
                sender = msg.get("sender_display", msg.get("sender", ""))
                content = msg.get("content", "")
                # Link to media file from media.html (strip ../)
                file_link = media_path.replace("../media/", "media/") if media_path.startswith("../") else media_path
                msg_link = f"html/{e(chat_slug)}.html?msg={e(msg_id)}"
                # Extract just filename for display
                filename = media_path.split("/")[-1] if "/" in media_path else media_path
                items.append({
                    "filename": filename,
                    "media_path": media_path,
                    "file_link": file_link,
                    "media_type": media_type,
                    "chat_name": chat_name,
                    "chat_slug": chat_slug,
                    "msg_id": msg_id,
                    "msg_link": msg_link,
                    "owner": owner,
                    "timestamp": timestamp,
                    "sender": sender,
                    "content": content,
                })
    # Sort by timestamp descending (newest first) if available
    def sort_key(x):
        try:
            dt = datetime.strptime(x["timestamp"], "%Y-%m-%d %H:%M") if x["timestamp"] else datetime.min
            return dt
        except:
            return datetime.min
    items.sort(key=sort_key, reverse=True)
    cards_html = ""
    for item in items:
            mt = item["media_type"] or "dosya"
            if mt.lower() == "audio":
                preview_html = (
                    f'<div class="audio-icon">🎵</div>'
                    f'<div class="media-type">AUDIO</div>'
                )
            elif mt.lower() == "video":
                preview_html = (
                    f'<video src="{e(item["file_link"])}" preload="metadata" muted playsinline></video>'
                    f'<div class="media-type">VIDEO</div>'
                )
            else:
                preview_html = (
                    f'<img src="{e(item["file_link"])}" alt="{e(item["filename"])}" loading="lazy">'
                    f'<div class="media-type">{e(mt).upper()}</div>'
                )
            cards_html += (
                f'<a class="media-card" href="{e(item["msg_link"])}">'
                f'<div class="media-preview">{preview_html}</div>'
            f'<div class="media-info">'
            f'<div class="media-file">{e(item["filename"])}</div>'
            f'<div class="media-source"><b>{e(item["chat_name"])}</b> · @{e(item["owner"])}</div>'
            f'<div class="media-meta">{e(item["sender"])} · {e(item["timestamp"])}</div>'
            f'<div class="media-preview-text">{e(str(item["content"])[:100])}</div>'
            f'<div class="media-actions">'
            f'<a href="{e(item["msg_link"])}" onclick="event.stopPropagation();">Mesaja Git</a> · '
            f'<a href="{e(item["file_link"])}" download onclick="event.stopPropagation();">İndir</a>'
            f'</div></div></a>'
        )
    if not cards_html:
        cards_html = '<div class="desc">Medya dosyası bulunamadı.</div>'
    body = (
        f'<div class="desc">Toplam {total_media} medya dosyası · her medya için mesaja git veya indir</div>'
        + cards_html
    )
    # Add media-specific CSS for preview images
    extra_css = """
    .media-card { display: flex; gap: 14px; padding: 14px 16px; background: var(--surface); border: 1px solid var(--border); border-radius: 12px; text-decoration: none; color: var(--text); margin-bottom: 12px; transition: all 0.2s; }
    .media-card:hover { border-color: transparent; background: var(--surface-2); transform: translateY(-1px); box-shadow: 0 4px 12px rgba(0,0,0,0.15); }
    .media-preview { width: 120px; height: 120px; flex-shrink: 0; background: var(--surface-2); border-radius: 8px; display: flex; align-items: center; justify-content: center; overflow: hidden; position: relative; }
    .media-preview img { max-width: 100%; max-height: 100%; object-fit: contain; border-radius: 8px; }
    .media-preview video { max-width: 100%; max-height: 100%; border-radius: 8px; }
    .audio-icon { font-size: 36px; background: linear-gradient(135deg, #f09433, #dc2743); color: white; width: 80px; height: 80px; border-radius: 50%; display: flex; align-items: center; justify-content: center; box-shadow: 0 4px 12px rgba(240,148,51,0.3); }
    .media-type { position: absolute; top: 6px; left: 6px; background: rgba(0,0,0,0.6); color: white; font-size: 9px; padding: 2px 6px; border-radius: 4px; text-transform: uppercase; font-weight: 700; letter-spacing: 0.3px; }
    .media-info { flex: 1; min-width: 0; }
    .media-file { font-weight: 600; font-size: 15px; word-break: break-all; }
    .media-source { font-size: 13px; color: var(--text-secondary); margin-top: 2px; }
    .media-meta { font-size: 12px; color: var(--text-secondary); margin-top: 4px; }
    .media-preview-text { font-size: 13px; color: var(--text-secondary); margin-top: 6px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .media-actions { margin-top: 8px; }
    .media-actions a { color: #f09433; font-size: 12px; text-decoration: none; font-weight: 600; }
    .media-actions a:hover { text-decoration: underline; }
    """
    html = _subpage_shell("Tüm Medya Dosyaları", f"{total_media} medya · mesaja git veya indir", DATA_CSS + extra_css, body)
    MEDIA_HTML = SYNCED_DIR / "media.html"
    MEDIA_HTML.write_text(html, encoding="utf-8")


def generate_raw_page(zip_files):
    e = html_mod.escape
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    items = []
    for zp in sorted(zip_files):
        out_path = RAW_DIR / zp.name
        if out_path.exists():
            size_mb = out_path.stat().st_size / (1024 * 1024)
            items.append(
                f'<a class="res-item" href="raw/{e(zp.name)}" download>'
                f'<div class="res-chat">{e(zp.name)}</div>'
                f'<div class="res-meta">{size_mb:.1f} MB</div></a>'
            )
    if items:
        list_html = "".join(items)
    else:
        list_html = '<div class="desc">Ham ar\u015fiv dosyas\u0131 yok.</div>'
    body = (
        '<div class="raw-note">\u26a0\ufe0f <b>Veri kayb\u0131 garantisi:</b> Y\u00fckledi\u011fin Instagram veri '
        'ZIP\u2019leri de\u011fi\u015ftirilmeden a\u015fa\u011f\u0131da saklan\u0131r. Sohbet medyas\u0131 ve \u00f6zetler '
        'bunlardan \u00fcretilir; orijinal her zaman buradad\u0131r.</div>' + list_html
    )
    html = _subpage_shell("Ham Ar\u015fiv Dosyalar\u0131", "orijinal Instagram ZIP'leri", DATA_CSS, body)
    RAW_HTML.write_text(html, encoding="utf-8")


def generate_stats_page(all_chats, accounts):
    e = html_mod.escape
    rows = []
    total_chats = 0
    total_msgs = 0
    for acc in accounts:
        user = acc.get("username") or acc.get("owner") or "?"
        acc_chats = acc.get("chats", 0)
        acc_msgs = acc.get("msgs", 0)
        acc_media = acc.get("media_files", 0)
        acc_secs = len(acc.get("sections", {}))
        rows.append(
            f'<tr><td>@{e(user)}</td><td>{acc_chats}</td><td>{acc_msgs}</td>'
            f'<td>{acc_media}</td><td>{acc_secs}</td></tr>'
        )
        total_chats += acc_chats
        total_msgs += acc_msgs
    media_count = sum(1 for _ in MEDIA_DIR.rglob("*") if _.is_file())
    body = (
        f'<div class="desc">Genel \u00f6zet: {len(accounts)} hesap, {total_chats} sohbet, {total_msgs} mesaj, {media_count} medya dosyas\u0131.</div>'
        f'<table class="stats-table"><thead><tr><th>Hesap</th><th>Sohbet</th><th>Mesaj</th><th>Medya Dosya</th><th>Veri B\u00f6l\u00fcm\u00fc</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table>'
    )
    html = _subpage_shell("\u0130statistikler", "hesap ve sohbet \u00f6zetleri", DATA_CSS, body)
    STATS_HTML.write_text(html, encoding="utf-8")


def generate_search_page(chat_index):
    idx_json = json.dumps(chat_index, ensure_ascii=False)
    js = r'''
var IDX = __IDX__;
function go() {
  var q = document.getElementById("q").value.toLowerCase().trim();
  var out = document.getElementById("res");
  if (q.length < 2) { out.innerHTML = '<div class="desc">En az 2 karakter yaz.</div>'; return; }
  var hits = [];
  for (var i = 0; i < IDX.length; i++) {
    var c = IDX[i];
    var cn = c.name.toLowerCase();
    for (var j = 0; j < c.messages.length; j++) {
      var m = c.messages[j];
      if (cn.indexOf(q) >= 0 || (m.sender || "").toLowerCase().indexOf(q) >= 0 || (m.content || "").toLowerCase().indexOf(q) >= 0) {
        hits.push({ chat: c.name, slug: c.slug, sender: m.sender, date: m.date_str, content: m.content, mid: m.mid });
        if (hits.length >= 200) break;
      }
    }
    if (hits.length >= 200) break;
  }
  if (!hits.length) { out.innerHTML = '<div class="desc">Sonuç bulunamadı.</div>'; return; }
  var h = '';
  for (var k = 0; k < hits.length; k++) {
    h += '<a class="res-item" href="html/' + encodeURIComponent(hits[k].slug) + '.html?msg=' + hits[k].mid + '">'
      + '<div class="res-chat">' + escapeHtml(hits[k].chat) + '</div>'
      + '<div class="res-meta">' + escapeHtml(hits[k].date) + ' · ' + escapeHtml(hits[k].sender) + '</div>'
      + '<div class="res-text">' + escapeHtml(hits[k].content) + '</div></a>';
  }
  out.innerHTML = h;
}
function escapeHtml(s) {
  return String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}
document.addEventListener("DOMContentLoaded", function() {
  var q = new URLSearchParams(location.search).get("q") || "";
  if (q) { document.getElementById("q").value = q; go(); }
});
'''
    js = js.replace("__IDX__", idx_json)
    body = (
        '<div style="display:flex;gap:8px;">'
        '<input class="search-input" id="q" placeholder="Tüm sohbetlerde, gönderenlerde ve mesajlarda ara..." '
        'oninput="go()" style="flex:1;">'
        '</div>'
        '<div id="res" style="margin-top:10px;"><div class="desc">Arama kutusuna yaz\u0131n...</div></div>'
    )
    html = _subpage_shell("Global Arama", "t\u00fcm sohbetlerde mesaj ara", DATA_CSS, body, extra_js=js)
    SEARCH_HTML.write_text(html, encoding="utf-8")


def generate_menu_index(all_chats, all_chats_sorted, accounts, typed_pages_meta, zip_files):
    e = html_mod.escape
    total_msgs = sum(c.get("message_count", 0) for c in all_chats.values())
    media_count = sum(1 for _ in MEDIA_DIR.rglob("*") if _.is_file())
    raw_size = sum((RAW_DIR / zp.name).stat().st_size for zp in zip_files if (RAW_DIR / zp.name).exists())
    raw_mb = raw_size / (1024 * 1024)
    total_sections = sum(len(a.get("sections", {})) for a in accounts)
    chips = [
        ("Hesap", str(len(accounts))),
        ("Sohbet", str(len(all_chats))),
        ("Mesaj", f"{total_msgs:,}"),
        ("Medya", f"{media_count:,}"),
        ("Veri B\u00f6l\u00fcm\u00fc", str(total_sections)),
        ("Ham Ar\u015fiv", f"{raw_mb:.1f} MB"),
    ]
    chip_html = "".join(
        f'<span class="chip"><span class="chip-label">{e(l)}</span><span class="chip-val">{e(v)}</span></span>'
        for l, v in chips
    )
    # Per-account stats for filtered tiles
    acc_chats = {}
    acc_msgs = {}
    acc_media = {}
    for c in all_chats.values():
        owner = c.get("owner_username") or c.get("owner_name") or ""
        slug = make_slug(owner) if owner else ""
        if slug:
            acc_chats.setdefault(slug, 0)
            acc_chats[slug] += 1
            acc_msgs.setdefault(slug, 0)
            acc_msgs[slug] += c.get("message_count", 0)
    # Media is global, approximate per account by chat count ratio if needed; keep simple
    profile_cards_html = ""
    for acc in accounts:
        user = acc.get("username") or acc.get("owner") or "?"
        display = acc.get("display_name") or user
        slug = make_slug(user or display)
        initial = e(user[0].upper()) if user else "?"
        profile_cards_html += (
            f'<a class="profile-card" href="#" data-slug="{e(slug)}" '
            f'onclick="selectProfile(\'{e(slug)}\');return false;">'
            f'<div class="profile-avatar">{initial}</div>'
            f'<div class="profile-name">{e(display)}</div>'
            f'<div class="profile-user">@{e(user)}</div></a>'
        )
    tiles = []
    # Each tile gets a data-profile so JS can filter
    for acc in accounts:
        user = acc.get("username") or acc.get("owner") or "?"
        display = acc.get("display_name") or user
        slug = make_slug(user or display)
        # Per-account chats tile
        chat_count = acc_chats.get(slug, 0)
        msg_count = acc_msgs.get(slug, 0)
        tiles.append((
            f'<div class="tile-accent" style="background:linear-gradient(90deg,#f09433,#dc2743,#bc1888)"></div>',
            f"chats.html?profile={e(slug)}", "Sohbetler",
            f"{chat_count} sohbet · {msg_count:,} mesaj",
            slug
        ))
    for slug, meta in typed_pages_meta:
        # Typed pages may belong to all; for now associate with all accounts via JS logic or keep global
        # We'll associate with empty to mean global, or we can skip per-account filtering for aggregates
        tiles.append((
            f'<div class="tile-accent" style="background:{e(meta["color"])}"></div>',
            f"{slug}.html", meta["label"], meta["desc"],
            ""
        ))
    for acc in accounts:
        user = acc.get("username") or acc.get("owner") or "?"
        display = acc.get("display_name") or user
        slug = make_slug(user or display)
        tiles.append((
            f'<div class="tile-accent" style="background:#5b3cc4"></div>',
            f"data_{slug}.html", f"Tüm Veriler · {e(display)}",
            f"@{user} · {len(acc.get('sections', {}))} veri bölümü",
            slug
        ))
    # Global tiles (search, stats, raw) - no profile filter
    tiles.append((
        '<div class="tile-accent" style="background:#29B6F6"></div>',
        "search.html", "Global Arama", "Tüm sohbetlerde mesaj ara", ""
    ))
    tiles.append((
        '<div class="tile-accent" style="background:#5C6BC0"></div>',
        "stats.html", "İstatistikler", "Hesap, sohbet ve mesaj özetleri", ""
    ))
    # Media tile (global)
    tiles.append((
        '<div class="tile-accent" style="background:#E91E63"></div>',
        "media.html", "Tüm Medya Dosyaları", f"Medya dosyalarını görüntüle ve mesaja git",
        ""
    ))
    tiles.append((
        '<div class="tile-accent" style="background:#8D6E63"></div>',
        "raw.html", "Ham Arşiv (ZIP)", "Orijinal Instagram veri dosyaları", ""
    ))
    tiles_html = "\n".join(
        f'<a class="tile" href="{e(href)}" data-profile="{e(profile or '')}">{accent}<h3>{e(title)}</h3><p>{e(sub)}</p></a>'
        for accent, href, title, sub, profile in tiles
    )
    return f'''<!DOCTYPE html>
<html lang="tr">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Instagram Ar\u015fiv \u2014 Ana Men\u00fc</title>
<link rel="icon" href="data:,">
<style>{MENU_CSS}</style>
</head>
<body>
<div class="hero">
  <div class="hero-inner">
    <div class="hero-logo">&#128247;</div>
    <h1>Instagram Ar\u015fiv</h1>
    <p>T\u00fcm Instagram verilerin tek yerden: sohbetler, takip\u00e7iler, kaydedilenler, be\u011feniler ve daha fazlas\u0131 \u2014 hepsi bu cihazda, \u00e7evrimd\u0131\u015f\u0131.</p>
  </div>
</div>
<div class="profile-selector">
  <div class="profile-selector-header">Profil Seç <span style="font-size:11px;color:#777;font-weight:normal;">(filtrelemek için tıkla)</span> <a href="#" onclick="clearProfile();return false;" style="font-size:12px;color:#999;font-weight:normal;margin-left:8px;">Filtreyi Temizle</a></div>
  <div class="profile-cards" id="profileCards">
    {profile_cards_html}
  </div>
</div>
<div id="profileNotice" class="profile-notice">Lütfen bir profil seçin.</div>
<div class="chips" id="chipBox">{chip_html}</div>
<div class="toolbar">
  <input class="menu-search" id="menuQ" placeholder="T\u00fcm sohbetlerde ara..." onkeydown="if(event.key==='Enter')goSearch()">
  <button class="menu-search-btn" onclick="goSearch()">Ara</button>
  <div class="theme-toggle" onclick="toggleTheme()" title="Tema de\u011fi\u015ftir"></div>
</div>
<div class="grid">{tiles_html}</div>
<div class="footer">Bu sayfa <b>sync.py</b> taraf\u0131ndan \u00fcretildi \u00b7 veriler yaln\u0131zca yerel olarak saklan\u0131r \u00b7
<a href="raw.html" style="color:#8D6E63;">ham ar\u015fiv</a> \u00b7 <a href="chats.html" style="color:#dc2743;">sohbetler</a></div>
<script>
function goSearch() {{
  var q = document.getElementById("menuQ").value.trim();
  if (q.length >= 2) window.location = "search.html?q=" + encodeURIComponent(q);
}}
function toggleTheme() {{
  var isDark = document.body.getAttribute("data-theme") !== "light";
  document.body.setAttribute("data-theme", isDark ? "light" : "dark");
  localStorage.setItem("theme", isDark ? "light" : "dark");
}}
function clearProfile() {{
  localStorage.removeItem("insta_profile");
  applyProfileFilter("");
}}
function selectProfile(slug) {{
  localStorage.setItem("insta_profile", slug);
  applyProfileFilter(slug);
}}
function applyProfileFilter(slug) {{
  // Highlight profile card
  document.querySelectorAll(".profile-card").forEach(function(c) {{
    c.classList.toggle("active", c.getAttribute("data-slug") === slug);
  }});
  // Show/hide tiles by profile
  document.querySelectorAll(".tile").forEach(function(t) {{
    var p = t.getAttribute("data-profile");
    if (slug) {{
      // Profil secili: o profile ait + global kutular gorunsun
      t.style.display = (!p || p === slug || p === "") ? "" : "none";
    }} else {{
      // Tumunu Goster / secilmemis: TUM KUTULAR gorunsun (tum profiller)
      t.style.display = "";
    }}
  }});
  // Notice
  var notice = document.getElementById("profileNotice");
  if (notice) notice.style.display = slug ? "none" : "";
}}
(function() {{
  var saved = localStorage.getItem("theme");
  if (saved) document.body.setAttribute("data-theme", saved);
  else if (window.matchMedia("(prefers-color-scheme: light)").matches) document.body.setAttribute("data-theme", "light");
  var profile = localStorage.getItem("insta_profile") || "";
  applyProfileFilter(profile);
}})();
</script>
</body>
</html>'''


def main():
    safe_print("=" * 50)
    safe_print("Instagram Chat Archive Sync Tool")
    safe_print("=" * 50)
    for d in [NEW_DATA_DIR, SYNCED_DIR, HTML_DIR, JSON_DIR, MEDIA_DIR, BACKUP_DIR, RAW_DIR, EXTRAS_DIR]:
        d.mkdir(parents=True, exist_ok=True)
    zip_files = list(NEW_DATA_DIR.glob("*.zip"))
    if not zip_files:
        safe_print("No ZIP files found in newdata/ directory.")
        safe_print("Please place your Instagram data ZIP files there.")
        return
    safe_print(f"Found {len(zip_files)} ZIP file(s)")
    existing_data = {}
    for jf in JSON_DIR.glob("*.json"):
        try:
            with open(jf, "r", encoding="utf-8") as f:
                data = json.load(f)
                if "folder" in data:
                    if "messages" in data:
                        data["messages"] = merge_messages(data["messages"])
                    existing_data[data["folder"]] = data
        except Exception:
            pass
    all_chats = dict(existing_data)
    all_shared = {}
    # Önce mevcut verilerden hesapları çıkar (eski veriler kaybolmasın)
    existing_owners = {}
    for chat in all_chats.values():
        owner = chat.get("owner_username") or chat.get("owner_name", "unknown")
        if owner not in existing_owners:
            existing_owners[owner] = chat.get("owner_name", owner)
    accounts = []
    seen_accounts = set()
    # Mevcut hesapları accounts'a ekle
    for key in existing_owners:
        user = key
        display = existing_owners[key] or user
        slug = make_slug(user or display)
        if slug not in seen_accounts:
            seen_accounts.add(slug)
            accounts.append({
                "username": user,
                "owner": user,
                "display_name": display,
                "slug": slug,
                "sections": load_extras_sections(EXTRAS_DIR / f"extras_{slug}.json"),
                "chats": 0,
                "msgs": 0,
                "media_files": 0,
            })
    for zp in zip_files:
        preserve_archive(zp)
        result, shared = process_zip(zp)
        if result:
            all_chats.update(result)
        all_shared.update(shared)
        try:
            zip_file = zipfile.ZipFile(zp, "r")
        except Exception:
            continue
        owner_username = extract_owner_from_zipname(zp.name)
        owner_name = extract_personal_info(zip_file)
        if not owner_name or len(owner_name.strip()) <= 1 or owner_name == ".":
            owner_name = extract_owner_name_modern(zip_file)
        if not owner_name:
            owner_name = extract_owner_name_json(zip_file)
        if not owner_name:
            owner_name = owner_username or "Sen"
        sections = extract_extra_sections(zip_file, "")
        zip_file.close()
        key = owner_username or owner_name
        slug = make_slug(key or "hesap")
        # Eski export'tan kalan bolumler kaybolmasin: disk'tekilerle birlestir.
        # (Yeni ZIP'in bolum anahtarlari uzantisiz; ayni bolumde yeni veri eskiyi ezer.)
        merged_sections = load_extras_sections(EXTRAS_DIR / f"extras_{slug}.json")
        merged_sections.update(sections)
        sections = merged_sections
        # Hesap mevcut mu? Güncelle, yoksa ekle (merge mantığı)
        existing_acc = None
        for acc in accounts:
            if acc.get("slug") == slug or acc.get("username") == owner_username or acc.get("display_name") == owner_name:
                existing_acc = acc
                break
        media_files = 0
        n_chats = 0
        n_msgs = 0
        for ci in (result or {}).values():
            media_files += len((ci or {}).get("media_map", {}) or {})
            n_msgs += (ci or {}).get("message_count", 0)
        n_chats = len(result or {})
        if existing_acc:
            existing_acc["display_name"] = owner_name or existing_acc.get("display_name", key)
            existing_acc["username"] = owner_username or existing_acc.get("username", key)
            existing_acc["owner"] = owner_name or key
            existing_acc["sections"] = sections
            existing_acc["chats"] = existing_acc.get("chats", 0) + n_chats
            existing_acc["msgs"] = existing_acc.get("msgs", 0) + n_msgs
            existing_acc["media_files"] = existing_acc.get("media_files", 0) + media_files
        else:
            if slug not in seen_accounts:
                seen_accounts.add(slug)
            accounts.append({
                "username": owner_username,
                "owner": owner_name,
                "display_name": owner_name,
                "slug": slug,
                "sections": sections,
                "chats": n_chats,
                "msgs": n_msgs,
                "media_files": media_files,
            })
        extras_path = EXTRAS_DIR / f"extras_{slug}.json"
        with open(extras_path, "w", encoding="utf-8") as f:
            json.dump({"account": key, "sections": sections}, f, ensure_ascii=False, indent=2)
        safe_print(f"  Veri bölümü: {len(sections)} dosya ({key})")
    # ZIP'lerden eksik kalan hesapları all_chats'ten tamamla
    for chat in all_chats.values():
        owner = chat.get("owner_username") or chat.get("owner_name", "unknown")
        if not owner or owner == "unknown":
            continue
        slug_check = make_slug(owner)
        if not any(acc.get("slug") == slug_check or acc.get("username") == owner for acc in accounts):
            user = owner
            display = chat.get("owner_name", owner)
            slug_new = make_slug(user or display)
            accounts.append({
                "username": user,
                "owner": user,
                "display_name": display,
                "slug": slug_new,
                "sections": load_extras_sections(EXTRAS_DIR / f"extras_{slug_new}.json"),
                "chats": 0,
                "msgs": 0,
                "media_files": 0,
            })
    # Hesapların sohbet/sayısını all_chats'ten güncelle
    for acc in accounts:
        slug_acc = acc.get("slug")
        # O hesabın sohbet sayısını hesapla
        chat_count = sum(1 for chat in all_chats.values() if (chat.get("owner_username") == acc.get("username") or chat.get("folder", "").startswith(make_slug(acc.get("username") or "")[:10])))
        # Daha basit: folder'dan eşleştir
        chats_for_acc = [folder for folder, chat in all_chats.items() if (chat.get("owner_username") == acc.get("username") and chat.get("folder", "").startswith(slug_acc[:20]))]
        # Aslında daha basit yöntem: chat_info'deki folder'dan hesap ismine eşleştirme zor. 
        # Ama mevcut hesap sayısını güncelleyelim (en azından yeni ZIP'deki veriler zaten accounts'a eklendi)
    for folder, chat in all_chats.items():
        for m in chat.get("messages", []):
            if m.get("media"):
                media_fn = m["media"].split("/")[-1]
                if media_fn in {v.split("/")[-1]: v for v in all_shared.values()}:
                    for orig_path, new_path in all_shared.items():
                        if orig_path.endswith("/" + media_fn):
                            m["media"] = new_path
                            break

    id_to_name = {}
    for folder, chat in all_chats.items():
        uid = chat.get("user_id", "")
        cname = chat.get("chat_name", "")
        if uid and cname and not cname.startswith("instagramkullanicisi"):
            id_to_name[uid] = cname
    for folder, chat in all_chats.items():
        uid = chat.get("user_id", "")
        cname = chat.get("chat_name", "")
        if uid in id_to_name and cname.startswith("instagramkullanicisi"):
            real_name = id_to_name[uid]
            chat["chat_name"] = real_name
            chat["name_changed"] = True
            for m in chat.get("messages", []):
                if m.get("sender", "") == "." or m.get("is_owner"):
                    continue
                if m.get("sender", "").startswith("instagramkullanicisi"):
                    m["sender_display"] = real_name

    chat_slugs_sorted = sorted(
        all_chats.keys(),
        key=lambda f: all_chats[f].get("messages", [{}])[-1].get("timestamp", "")
            if all_chats[f].get("messages") else "",
        reverse=True
    )

    for folder, chat in all_chats.items():
        slug = chat["slug"]
        json_path = JSON_DIR / f"{slug}.json"
        html_path = HTML_DIR / f"{slug}.html"
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(chat, f, ensure_ascii=False, indent=2)
        page_html = generate_chat_page(chat, all_chats, chat_slugs_sorted)
        with open(html_path, "w", encoding="utf-8") as f:
            f.write(page_html)
        safe_print(f"  Generated: {slug}.html ({chat['message_count']} messages)")

    backup_index()
    chats_html = generate_index_page(all_chats, chat_slugs_sorted)
    CHATS_HTML.write_text(chats_html, encoding="utf-8")

    search_idx = generate_search_index(all_chats)
    SEARCH_INDEX.write_text(json.dumps(search_idx, ensure_ascii=False, indent=2), encoding="utf-8")
    generate_search_page(search_idx)

    generate_media_page(all_chats)
    typed_pages = generate_typed_pages(accounts)
    for acc in accounts:
        generate_data_page(acc)
    generate_raw_page(zip_files)
    generate_stats_page(all_chats, accounts)

    index_html = generate_menu_index(all_chats, chat_slugs_sorted, accounts, typed_pages, zip_files)
    INDEX_HTML.write_text(index_html, encoding="utf-8")

    total_sections = sum(len(a.get("sections", {})) for a in accounts)
    safe_print("=" * 50)
    safe_print(f"Sync complete! {len(all_chats)} chats processed.")
    safe_print(f"Hesaplar: {len(accounts)} \u00b7 Veri b\u00f6l\u00fcm\u00fc dosyas\u0131: {total_sections} \u00b7 Ham ar\u015fiv raw/ olarak korundu.")
    safe_print(f"Ana men\u00fc: {INDEX_HTML}")
    safe_print(f"Output: {SYNCED_DIR}")
    safe_print("=" * 50)


if __name__ == "__main__":
    main()
