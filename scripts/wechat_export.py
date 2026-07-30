#!/usr/bin/env python3
"""
Export WeChat chat records to organized TXT files.

Usage:
  python wechat_export.py --all              # Export all conversations
  python wechat_export.py --contact "罗小罗"  # Export matching contacts
  python wechat_export.py --all --days 7     # Export last 7 days only
"""
import sys, os, time, json, argparse, unicodedata, urllib.request, urllib.error, urllib.parse

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, SKILL_DIR)
sys.path.insert(0, os.path.join(SKILL_DIR, 'scripts'))

from utils import WEFLOW_API, TOKEN, RAW_EXPORT_DIR, EXPORTS_DIR, safe_filename

# ── v1.3: Force UTF-8 on Windows to prevent console encoding issues ──
if sys.platform == "win32":
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            try:
                s.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _norm_name(s: str) -> str:
    """Normalize a name for cross-encoding-safe comparison."""
    if not s:
        return ""
    return unicodedata.normalize("NFKC", s).casefold().strip()

os.makedirs(RAW_EXPORT_DIR, exist_ok=True)
os.makedirs(EXPORTS_DIR, exist_ok=True)

class ApiError(Exception):
    """Base class for API errors."""
    pass

class AuthError(ApiError):
    """Authentication failed (401/403)."""
    pass

class RetryableError(ApiError):
    """Temporary error that can be retried (5xx, timeout)."""
    pass

_MAX_RETRIES = 3
_RETRY_BACKOFF = [1, 3, 5]  # seconds

def api(path, params=None, retries=_MAX_RETRIES):
    """Call WeFlow HTTP API. Token sent via Authorization header.

    Raises ApiError subclasses for structured error handling.
    Uses exponential-backoff retry for transient failures.
    """
    if not TOKEN:
        raise AuthError(
            "Environment variable CHATMEMORY_WEFLOW_TOKEN is not set. "
            "It is required only when calling the WeFlow API."
        )

    qs = urllib.parse.urlencode(params, doseq=True) if params else ""
    url = f"{WEFLOW_API}{path}"
    if qs:
        url += "?" + qs

    last_error = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"Authorization": f"Bearer {TOKEN}"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = resp.read().decode('utf-8', errors='replace')
                return json.loads(data)
        except (AuthError, json.JSONDecodeError):
            raise  # don't retry
        except urllib.error.HTTPError as e:
            # P0-fix: urlopen() raises HTTPError for status >= 400 before the with-block body runs.
            # Check auth errors here (only reachable path for 401/403).
            if e.code == 401 or e.code == 403:
                raise AuthError(f"Auth failed ({e.code}) — check CHATMEMORY_WEFLOW_TOKEN")
            if e.code >= 500:
                last_error = RetryableError(f"Server error ({e.code})")
            else:
                last_error = e
            if attempt < retries:
                delay = _RETRY_BACKOFF[min(attempt, len(_RETRY_BACKOFF)-1)]
                print(f"  API retry {attempt+1}/{retries} in {delay}s: {e}")
                time.sleep(delay)
            else:
                raise RetryableError(f"API failed after {retries} retries: {e}")
        except (urllib.error.URLError, RetryableError) as e:
            last_error = e
            if attempt < retries:
                delay = _RETRY_BACKOFF[min(attempt, len(_RETRY_BACKOFF)-1)]
                print(f"  API retry {attempt+1}/{retries} in {delay}s: {e}")
                time.sleep(delay)
            else:
                raise RetryableError(f"API failed after {retries} retries: {e}")
        except Exception as e:
            raise ApiError(f"API call failed: {e}")

    raise last_error or ApiError("Unknown API error")

def is_api_ready():
    try:
        r = api("/health")
        return r.get('status') == 'ok'
    except Exception:
        return False

def launch_weflow():
    """If WeFlow not running, launch it."""
    import subprocess
    if is_api_ready():
        return True

    print("[*] WeFlow not running, launching...")
    try:
        subprocess.Popen(
            [r"E:\chatmemory\tool\WeFlow\WeFlow.exe"],
            shell=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception as e:
        print(f"[!] Cannot launch WeFlow: {e}")
        return False

    print("[*] Waiting for API...", end='', flush=True)
    for i in range(60):
        time.sleep(1)
        if is_api_ready():
            print(" ready!")
            return True
        print('.', end='', flush=True)
    print(" timeout!")
    return False

def get_name_map():
    """Get display name -> username mapping from contacts/sessions (paginated)."""
    name_map = {}
    offset = 0
    limit = 500
    stalled = 0
    prev_count = 0
    while True:
        contacts = api("/api/v1/contacts", {'offset': offset, 'limit': limit})
        clist = contacts.get('contacts', [])
        if not clist:
            break
        new_in_page = 0
        for c in clist:
            uid = c.get('username', '')
            name = c.get('displayName', '') or c.get('nickname', '') or uid
            if uid not in name_map:
                name_map[uid] = name
                new_in_page += 1
        # Stall guard: no new contacts for 2 consecutive pages
        if new_in_page == 0:
            stalled += 1
            if stalled >= 2:
                break
        else:
            stalled = 0
        if len(clist) < limit:
            break
        offset += len(clist)
    return name_map

def get_sessions(keyword=None):
    """Get all chat sessions with pagination, optionally filtered by keyword."""
    result = []
    seen = set()
    offset = 0
    limit = 500
    stalled = 0
    while True:
        sessions = api("/api/v1/sessions", {'offset': offset, 'limit': limit})
        slist = sessions.get('sessions', [])
        if not slist:
            break
        new_in_page = 0
        for s in slist:
            uid = s.get('username', '')
            if uid not in seen:
                seen.add(uid)
                result.append(s)
                new_in_page += 1
        # Stall guard: no new sessions for 2 consecutive pages → exit
        if new_in_page == 0:
            stalled += 1
            if stalled >= 2:
                break
        else:
            stalled = 0
        if len(slist) < limit:
            break
        offset += len(slist)

    if keyword:
        kw = keyword.lower()
        result = [s for s in result
                  if kw in (s.get('displayName', '') or '').lower()
                  or kw in (s.get('username', '') or '').lower()
                  or kw in (s.get('nickname', '') or '').lower()]
    return result

def export_session(session, output_dir, days=None):
    """Export one session's messages to a TXT file (raw, into cache)."""
    talker = session['username']
    name = session.get('displayName', talker)
    safe_name = safe_filename(name)
    timestamp = time.strftime('%Y-%m-%d_%H%M%S')

    contact_dir = os.path.join(output_dir, safe_name)
    os.makedirs(contact_dir, exist_ok=True)

    out_path = os.path.join(contact_dir, f"{safe_name}_{timestamp}.txt")

    start_time = None
    if days:
        start_time = time.strftime('%Y-%m-%d', time.localtime(time.time() - days * 86400))

    # Get display names for message senders
    name_map = get_name_map()

    print(f"  [{name}] Fetching...", end='', flush=True)

    all_msgs = []
    seen_msg_ids = set()
    offset = 0
    batch = 100
    stalled = 0
    max_pages = 500  # v1.3: hard ceiling to prevent infinite loops
    max_elapsed = 300  # v1.3: max seconds before giving up
    t_start = time.time()

    for page_num in range(max_pages):
        elapsed = time.time() - t_start
        if elapsed > max_elapsed:
            import logging
            log = logging.getLogger('chatmemory.cleaner')
            log.warning(f"Export timeout for {name} after {elapsed:.0f}s "
                        f"— saved {len(all_msgs)} messages so far")
            break

        params = {
            'talker': talker,
            'offset': offset,
            'limit': batch,
        }
        if start_time:
            params['start'] = start_time

        resp = api("/api/v1/messages", params)
        msgs = resp.get('messages', [])
        # v1.3.4: WeFlow API cold-start — first request after idle may return 0.
        # Retry once after a short delay to handle this.
        if not msgs and page_num == 0:
            time.sleep(0.5)
            resp = api("/api/v1/messages", params)
            msgs = resp.get('messages', [])
        if not msgs:
            break

        # Deduplicate by message id (v1.3: use API's actual field names)
        new_count = 0
        for m in msgs:
            mid = (str(m.get('localId') or m.get('serverId') or
                       m.get('id') or m.get('messageId') or ''))
            if not mid:
                # Robust fallback: time + sender + localType + content hash
                ct = m.get('createTime', '')
                su = m.get('senderUsername', '')
                lt = m.get('localType', '')
                co = (m.get('content', '') or '')[:40]
                mid = f"{ct}_{su}_{lt}_{hash(co)}"
            if mid not in seen_msg_ids:
                seen_msg_ids.add(mid)
                all_msgs.append(m)
                new_count += 1

        # v1.3: progress log every 5 pages
        if page_num % 5 == 0 and page_num > 0:
            print(f" [{len(all_msgs)}]", end='', flush=True)

        # Stop conditions
        has_more = resp.get('hasMore', False)
        if not has_more and len(msgs) < batch:
            break

        # Stall guard: exit if no new messages for 3 consecutive pages
        if new_count == 0:
            stalled += 1
            if stalled >= 3:
                import logging
                log = logging.getLogger('chatmemory.cleaner')
                log.warning(f"Stall guard: {stalled} pages with no new messages for {name}")
                break
        else:
            stalled = 0

        # v1.3.1: offset by API-count (not dedup-count) — the API uses
        # offset as a skip cursor; advancing by new_count causes overlapping
        # pages and premature stall-guard exit on duplicate-heavy pages.
        offset += len(msgs)
        time.sleep(0.15)

    print(f" {len(all_msgs)} msgs...", end='', flush=True)

    if not all_msgs:
        print(" SKIP (empty)")
        return None

    # Sort oldest first
    all_msgs.sort(key=lambda m: m.get('createTime', 0))

    with open(out_path, 'w', encoding='utf-8') as f:
        f.write(f"群聊/联系人: {name}\n")
        f.write(f"导出时间: {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write(f"消息总数: {len(all_msgs)}\n")
        f.write("=" * 60 + "\n\n")

        last_date = ""
        for msg in all_msgs:
            ts = msg.get('createTime', 0)
            dt = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(ts))
            date_str = time.strftime('%Y-%m-%d', time.localtime(ts))

            sender_id = msg.get('senderUsername') or ''
            sender_name = name_map.get(sender_id) or sender_id or '未知'
            content = msg.get('content') or msg.get('rawContent') or ''
            msg_type = msg.get('localType', 1)

            if msg_type == 10000:
                continue
            content = content.strip()
            if not content:
                continue

            if content.startswith(sender_id + ':'):
                content = content[len(sender_id)+1:].strip()

            if date_str != last_date:
                f.write(f"\n--- {date_str} ---\n\n")
                last_date = date_str

            f.write(f"[{dt}] {sender_name}: {content}\n")

    size_kb = os.path.getsize(out_path) / 1024
    print(f" -> {size_kb:.0f} KB")
    return out_path

def main():
    parser = argparse.ArgumentParser(description='Export WeChat chat records')
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--all', action='store_true', help='Export all conversations')
    group.add_argument('--contact', type=str, help='Export matching contact/group')
    parser.add_argument('--exact', action='store_true', help='Exact name match')
    parser.add_argument('--days', type=int, help='Only export messages from last N days')
    args = parser.parse_args()

    # Ensure WeFlow is running
    if not launch_weflow():
        print("[!] Cannot start WeFlow. Please launch it manually.")
        sys.exit(1)

    timestamp = time.strftime('%Y-%m-%d_%H%M%S')
    print(f"\n=== ChatMemory Export {timestamp} ===\n")

    sessions = get_sessions()
    print(f"Found {len(sessions)} sessions")

    if args.contact:
        kw = _norm_name(args.contact)
        def _session_matches(s):
            fields = [
                _norm_name(s.get('displayName','') or ''),
                _norm_name(s.get('username','') or ''),
                _norm_name(s.get('nickname','') or ''),
            ]
            return any(kw == f if args.exact else kw in f for f in fields if f)
        targets = [s for s in sessions if _session_matches(s)]
        if not targets:
            print(f"[!] No contact matching '{args.contact}' found.")
            # v1.3: print close candidates for user convenience
            candidates = []
            for s in sessions:
                dn = s.get('displayName','')
                if dn and (_norm_name(args.contact)[:3] in _norm_name(dn)):
                    candidates.append(f"  - {dn} ({s.get('username','')})")
            if candidates:
                print("  Did you mean one of these?")
                for c in candidates[:10]:
                    print(c)
            sys.exit(1)
        print(f"Matched {len(targets)} contact(s)")
    else:
        targets = sessions

    exported = 0
    for s in targets:
        path = export_session(s, RAW_EXPORT_DIR, args.days)
        if path:
            exported += 1

    print(f"\nDone! {exported} conversations exported to {RAW_EXPORT_DIR}")
    print(f"(Raw files → clean with: python chat_cleaner.py <file> --outdir {EXPORTS_DIR})")

if __name__ == '__main__':
    main()
