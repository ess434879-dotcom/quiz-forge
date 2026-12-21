#!/usr/bin/env python3
"""
sync_server.py — Zero-dependency multi-device cloud sync backend for quiz-forge & quiz-hub.

Uses Python 3 standard library only (http.server + sqlite3 + hashlib + secrets).
Stores sync vaults keyed by SHA-256 hash of a random 12-char sync code (XXXX-XXXX-XXXX)
and performs deterministic field-level smart merges (levels max-star, answers LWW,
wrongs/favs LWW-Element-Set so removals propagate cleanly, history dedup union,
and extra course-specific dicts like `recall` preserved losslessly).

Usage:
  python3 sync_server.py --host 127.0.0.1 --port 8787 --db /var/lib/quiz-sync/sync.db
"""
import argparse
import collections
import hashlib
import json
import pathlib
import re
import secrets
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# Unambiguous uppercase alphabet (no 0/O, 1/I/L)
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_GROUPS = (4, 4, 4)  # XXXX-XXXX-XXXX (31^12 ~= 7.8e17 combinations)

DB_LOCK = threading.Lock()
RATE_LOCK = threading.Lock()
RATE_BUCKETS = collections.defaultdict(collections.deque)


def now_ms() -> int:
    return int(time.time() * 1000)


def generate_sync_code() -> str:
    return "-".join(
        "".join(secrets.choice(CODE_ALPHABET) for _ in range(n))
        for n in CODE_GROUPS
    )


def normalize_code(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]", "", str(raw or "")).upper()
    if len(cleaned) < 8 or len(cleaned) > 24:
        return ""
    return cleaned


def hash_code(norm_code: str) -> str:
    return hashlib.sha256(f"quiz-forge-sync-v1:{norm_code}".encode("utf-8")).hexdigest()


def init_db(db_path: pathlib.Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS vaults (
            code_hash   TEXT PRIMARY KEY,
            revision    INTEGER NOT NULL DEFAULT 1,
            payload     TEXT NOT NULL,
            created_at  INTEGER NOT NULL,
            updated_at  INTEGER NOT NULL
        )
        """
    )
    conn.commit()
    return conn


def _sanitize_ops_map(raw_map) -> dict:
    out = {}
    if not isinstance(raw_map, dict):
        return out
    for k, v in raw_map.items():
        if isinstance(v, dict) and "ts" in v:
            try:
                out[str(k)] = {"on": bool(v.get("on", True)), "ts": int(v.get("ts", 0))}
            except (TypeError, ValueError):
                pass
    return out


def _sanitize_ts_map(raw_map) -> dict:
    out = {}
    if not isinstance(raw_map, dict):
        return out
    for k, v in raw_map.items():
        try:
            out[str(k)] = int(v)
        except (TypeError, ValueError):
            pass
    return out


def _id_to_native(k: str):
    return int(k) if re.fullmatch(r"-?\d+", k) else k


def _merge_lww_set(srv_list, cli_list, srv_ops, cli_ops):
    """Merge wrongs/favs arrays using LWW-Element-Set timestamps so removals propagate."""
    merged_ops = {}

    # Seed legacy items without explicit ops at ts=1 so pre-sync items survive initial merge,
    # while any explicit removal (ts > 1, on=False) cleanly removes them.
    for arr in (srv_list, cli_list):
        if isinstance(arr, list):
            for item in arr:
                ks = str(item)
                if ks not in merged_ops:
                    merged_ops[ks] = {"on": True, "ts": 1}

    for ops in (srv_ops, cli_ops):
        for ks, op in _sanitize_ops_map(ops).items():
            prev = merged_ops.get(ks)
            if prev is None or op["ts"] > prev["ts"] or (op["ts"] == prev["ts"] and op["on"] and not prev["on"]):
                merged_ops[ks] = {"on": op["on"], "ts": op["ts"]}

    # Keep only active entries; preserve deterministic numeric/string ordering
    active_keys = [ks for ks, op in merged_ops.items() if op["on"]]
    active_keys.sort(key=lambda s: (0, int(s)) if re.fullmatch(r"-?\d+", s) else (1, s))
    result_list = [_id_to_native(ks) for ks in active_keys]

    # Prune legacy ts=1 markers from stored ops to keep metadata compact
    compact_ops = {ks: op for ks, op in merged_ops.items() if op["ts"] > 1}
    return result_list, compact_ops


def _merge_answers(srv_ans, cli_ans, srv_ts, cli_ts):
    srv_ans = srv_ans if isinstance(srv_ans, dict) else {}
    cli_ans = cli_ans if isinstance(cli_ans, dict) else {}
    s_ts = _sanitize_ts_map(srv_ts)
    c_ts = _sanitize_ts_map(cli_ts)

    merged = {}
    merged_ts = {}
    all_keys = set(srv_ans.keys()) | set(cli_ans.keys())
    for k in all_keys:
        ks = str(k)
        in_s = ks in srv_ans
        in_c = ks in cli_ans
        if in_s and not in_c:
            merged[ks] = srv_ans[ks]
            if ks in s_ts:
                merged_ts[ks] = s_ts[ks]
        elif in_c and not in_s:
            merged[ks] = cli_ans[ks]
            if ks in c_ts:
                merged_ts[ks] = c_ts[ks]
        else:
            ts_s = s_ts.get(ks, 0)
            ts_c = c_ts.get(ks, 0)
            if ts_c > ts_s:
                merged[ks] = cli_ans[ks]
                merged_ts[ks] = ts_c
            elif ts_s > ts_c:
                merged[ks] = srv_ans[ks]
                merged_ts[ks] = ts_s
            else:
                # Tie-breaker when timestamps are missing: prefer correct answer if one is correct
                sv = srv_ans[ks]
                cv = cli_ans[ks]
                s_ok = isinstance(sv, dict) and bool(sv.get("correct"))
                c_ok = isinstance(cv, dict) and bool(cv.get("correct"))
                merged[ks] = cv if (c_ok and not s_ok) else sv
                if ts_s:
                    merged_ts[ks] = ts_s
    return merged, merged_ts


def _merge_levels(srv_lv, cli_lv):
    srv_lv = srv_lv if isinstance(srv_lv, dict) else {}
    cli_lv = cli_lv if isinstance(cli_lv, dict) else {}
    merged = {}
    for lid in set(srv_lv.keys()) | set(cli_lv.keys()):
        a = srv_lv.get(lid)
        b = cli_lv.get(lid)
        if not isinstance(a, dict):
            merged[lid] = b
        elif not isinstance(b, dict):
            merged[lid] = a
        else:
            rec = dict(a)
            rec.update(b)
            rec["cleared"] = bool(a.get("cleared")) or bool(b.get("cleared"))
            rec["stars"] = max(int(a.get("stars") or 0), int(b.get("stars") or 0))
            if "bestRate" in a or "bestRate" in b:
                rec["bestRate"] = max(int(a.get("bestRate") or 0), int(b.get("bestRate") or 0))
            if "attempts" in a or "attempts" in b:
                rec["attempts"] = max(int(a.get("attempts") or 0), int(b.get("attempts") or 0))
            merged[lid] = rec
    return merged


def _merge_history(srv_hist, cli_hist, limit=120):
    srv_hist = srv_hist if isinstance(srv_hist, list) else []
    cli_hist = cli_hist if isinstance(cli_hist, list) else []
    seen = {}
    for item in srv_hist + cli_hist:
        if not isinstance(item, dict):
            continue
        hid = item.get("id")
        if hid is None:
            hid = f"{item.get('timestamp', 0)}:{item.get('mode', '')}:{item.get('answered', 0)}:{item.get('correct', 0)}"
        key = str(hid)
        if key not in seen:
            seen[key] = item
    out = list(seen.values())
    out.sort(key=lambda x: int(x.get("timestamp") or 0), reverse=True)
    return out[:limit]


def _merge_resume(srv_r, cli_r):
    srv_r = srv_r if isinstance(srv_r, dict) else {}
    cli_r = cli_r if isinstance(cli_r, dict) else {}
    if not srv_r:
        return dict(cli_r)
    if not cli_r:
        return dict(srv_r)

    s_u = int(srv_r.get("updatedAt") or 0)
    c_u = int(cli_r.get("updatedAt") or 0)

    # 1. Merge stageClearedAt tombstones
    cleared = {}
    for src in (srv_r.get("stageClearedAt"), cli_r.get("stageClearedAt")):
        if isinstance(src, dict):
            for lid, ts in src.items():
                try:
                    t = int(ts or 0)
                    if t > cleared.get(str(lid), 0):
                        cleared[str(lid)] = t
                except (TypeError, ValueError):
                    pass

    # 2. Merge per-level stage checkpoints
    s_stages = srv_r.get("stages") if isinstance(srv_r.get("stages"), dict) else {}
    c_stages = cli_r.get("stages") if isinstance(cli_r.get("stages"), dict) else {}
    stages = {}
    for lid in set(s_stages.keys()) | set(c_stages.keys()):
        a = s_stages.get(lid) if isinstance(s_stages.get(lid), dict) else None
        b = c_stages.get(lid) if isinstance(c_stages.get(lid), dict) else None
        chosen = None
        if a and not b:
            chosen = a
        elif b and not a:
            chosen = b
        elif a and b:
            ta, tb = int(a.get("updatedAt") or 0), int(b.get("updatedAt") or 0)
            if tb > ta:
                chosen = b
            elif ta > tb:
                chosen = a
            else:
                chosen = b if len(b.get("answers") or {}) >= len(a.get("answers") or {}) else a
        if chosen:
            ct = int(chosen.get("updatedAt") or 0)
            if cleared.get(str(lid), 0) > ct:
                continue
            stages[str(lid)] = chosen

    latest_stage = ""
    if stages:
        latest_stage = max(stages.keys(), key=lambda k: int(stages[k].get("updatedAt") or 0))

    # 3. Merge exam & wrong checkpoints (LWW; respect newer null clear)
    def pick_session(key):
        a = srv_r.get(key) if isinstance(srv_r.get(key), dict) else None
        b = cli_r.get(key) if isinstance(cli_r.get(key), dict) else None
        if a and b:
            return b if int(b.get("updatedAt") or 0) >= int(a.get("updatedAt") or 0) else a
        if a and not b:
            return None if c_u > int(a.get("updatedAt") or 0) else a
        if b and not a:
            return None if s_u > int(b.get("updatedAt") or 0) else b
        return None

    # 4. Merge positions (prefer newer overall resume timestamp on conflict)
    s_pos = srv_r.get("positions") if isinstance(srv_r.get("positions"), dict) else {}
    c_pos = cli_r.get("positions") if isinstance(cli_r.get("positions"), dict) else {}
    positions = dict(s_pos) if c_u >= s_u else dict(c_pos)
    positions.update(c_pos if c_u >= s_u else s_pos)

    return {
        "stages": stages,
        "stageClearedAt": cleared,
        "lastStageLevelId": latest_stage,
        "exam": pick_session("exam"),
        "wrong": pick_session("wrong"),
        "positions": positions,
        "updatedAt": max(s_u, c_u),
    }


def merge_course_state(srv_state, cli_state, srv_meta, cli_meta):
    srv_state = srv_state if isinstance(srv_state, dict) else {}
    cli_state = cli_state if isinstance(cli_state, dict) else {}
    srv_meta = srv_meta if isinstance(srv_meta, dict) else {}
    cli_meta = cli_meta if isinstance(cli_meta, dict) else {}

    if not srv_state:
        return dict(cli_state), dict(cli_meta)
    if not cli_state:
        return dict(srv_state), dict(srv_meta)

    merged = dict(srv_state)
    # Preserve any extra/custom keys (e.g. `recall` in psychology) via shallow merge
    for k, v in cli_state.items():
        if k in ("answers", "wrongs", "favs", "levels", "history", "xp", "bestStreak", "resume"):
            continue
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            combined = dict(merged[k])
            combined.update(v)
            merged[k] = combined
        elif v is not None:
            merged[k] = v

    ans, ans_ts = _merge_answers(
        srv_state.get("answers"),
        cli_state.get("answers"),
        srv_meta.get("answerTs"),
        cli_meta.get("answerTs"),
    )
    wrongs, wrongs_ops = _merge_lww_set(
        srv_state.get("wrongs"),
        cli_state.get("wrongs"),
        srv_meta.get("wrongsOps"),
        cli_meta.get("wrongsOps"),
    )
    favs, favs_ops = _merge_lww_set(
        srv_state.get("favs"),
        cli_state.get("favs"),
        srv_meta.get("favsOps"),
        cli_meta.get("favsOps"),
    )
    merged["answers"] = ans
    merged["wrongs"] = wrongs
    merged["favs"] = favs
    merged["levels"] = _merge_levels(srv_state.get("levels"), cli_state.get("levels"))
    merged["history"] = _merge_history(srv_state.get("history"), cli_state.get("history"))
    merged["xp"] = max(int(srv_state.get("xp") or 0), int(cli_state.get("xp") or 0))
    merged["bestStreak"] = max(int(srv_state.get("bestStreak") or 0), int(cli_state.get("bestStreak") or 0))
    if "resume" in srv_state or "resume" in cli_state:
        merged["resume"] = _merge_resume(srv_state.get("resume"), cli_state.get("resume"))

    out_meta = {}
    if ans_ts:
        out_meta["answerTs"] = ans_ts
    if wrongs_ops:
        out_meta["wrongsOps"] = wrongs_ops
    if favs_ops:
        out_meta["favsOps"] = favs_ops
    return merged, out_meta


def merge_vault(srv_courses, srv_meta, cli_courses, cli_meta):
    srv_courses = srv_courses if isinstance(srv_courses, dict) else {}
    cli_courses = cli_courses if isinstance(cli_courses, dict) else {}
    srv_meta = srv_meta if isinstance(srv_meta, dict) else {}
    cli_meta = cli_meta if isinstance(cli_meta, dict) else {}

    out_courses = {}
    out_meta = {}
    for skey in sorted(set(srv_courses.keys()) | set(cli_courses.keys())):
        if not isinstance(skey, str) or not skey or len(skey) > 120:
            continue
        mc, mm = merge_course_state(
            srv_courses.get(skey),
            cli_courses.get(skey),
            srv_meta.get(skey),
            cli_meta.get(skey),
        )
        out_courses[skey] = mc
        if mm:
            out_meta[skey] = mm
    return out_courses, out_meta


def check_rate_limit(client_ip: str, limit: int = 90, window_sec: int = 60) -> bool:
    now = time.monotonic()
    with RATE_LOCK:
        dq = RATE_BUCKETS[client_ip]
        while dq and now - dq[0] > window_sec:
            dq.popleft()
        if len(dq) >= limit:
            return False
        dq.append(now)
        return True


def make_handler(conn: sqlite3.Connection, prefix: str, max_bytes: int, cors_origin: str):
    prefix = prefix.rstrip("/")

    class SyncHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            # Clean concise stderr log without leaking sync codes
            sys.stderr.write(f"[quiz-sync] {self.address_string()} - {fmt % args}\n")

        def _client_ip(self) -> str:
            xff = self.headers.get("X-Forwarded-For", "")
            if xff:
                return xff.split(",")[0].strip()
            return self.headers.get("X-Real-IP") or self.client_address[0]

        def _send_json(self, status: int, obj: dict):
            body = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            if cors_origin:
                self.send_header("Access-Control-Allow-Origin", cors_origin)
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self):
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return None, "Invalid Content-Length"
            if length < 0 or length > max_bytes:
                return None, f"Payload too large (max {max_bytes} bytes)"
            raw = self.rfile.read(length) if length else b"{}"
            try:
                data = json.loads(raw.decode("utf-8"))
                if not isinstance(data, dict):
                    return None, "JSON body must be an object"
                return data, None
            except Exception:
                return None, "Malformed JSON body"

        def do_OPTIONS(self):
            self.send_response(204)
            self.send_header("Content-Length", "0")
            if cors_origin:
                self.send_header("Access-Control-Allow-Origin", cors_origin)
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()

        def do_GET(self):
            path = self.path.split("?", 1)[0].rstrip("/")
            if path == f"{prefix}/health":
                self._send_json(200, {"ok": True, "service": "quiz-forge-sync", "version": "1.0"})
                return
            self._send_json(404, {"ok": False, "error": "Not found"})

        def do_POST(self):
            if not check_rate_limit(self._client_ip()):
                self._send_json(429, {"ok": False, "error": "请求过于频繁，请稍后再试"})
                return

            path = self.path.split("?", 1)[0].rstrip("/")
            body, err = self._read_json()
            if err:
                self._send_json(400, {"ok": False, "error": err})
                return

            if path == f"{prefix}/create":
                self._handle_create(body)
            elif path == f"{prefix}/pull":
                self._handle_pull(body)
            elif path == f"{prefix}/push":
                self._handle_push(body)
            else:
                self._send_json(404, {"ok": False, "error": "Not found"})

        def _handle_create(self, body: dict):
            courses = body.get("courses") if isinstance(body.get("courses"), dict) else {}
            meta = body.get("meta") if isinstance(body.get("meta"), dict) else {}
            ts = now_ms()
            payload_str = json.dumps({"courses": courses, "meta": meta}, ensure_ascii=False, separators=(",", ":"))

            with DB_LOCK:
                for _ in range(8):
                    code = generate_sync_code()
                    ch = hash_code(normalize_code(code))
                    cur = conn.execute("SELECT 1 FROM vaults WHERE code_hash = ?", (ch,))
                    if cur.fetchone() is None:
                        conn.execute(
                            "INSERT INTO vaults (code_hash, revision, payload, created_at, updated_at) VALUES (?, 1, ?, ?, ?)",
                            (ch, payload_str, ts, ts),
                        )
                        conn.commit()
                        self._send_json(
                            200,
                            {
                                "ok": True,
                                "code": code,
                                "revision": 1,
                                "updatedAt": ts,
                                "courses": courses,
                                "meta": meta,
                            },
                        )
                        return
            self._send_json(500, {"ok": False, "error": "生成同步码失败，请重试"})

        def _handle_pull(self, body: dict):
            norm = normalize_code(body.get("code", ""))
            if not norm:
                self._send_json(400, {"ok": False, "error": "同步码格式不正确"})
                return
            ch = hash_code(norm)
            with DB_LOCK:
                row = conn.execute(
                    "SELECT revision, payload, updated_at FROM vaults WHERE code_hash = ?", (ch,)
                ).fetchone()
            if not row:
                self._send_json(404, {"ok": False, "error": "未找到该同步码，请检查是否输入正确"})
                return
            rev, payload_str, updated_at = row
            payload = json.loads(payload_str)
            self._send_json(
                200,
                {
                    "ok": True,
                    "revision": rev,
                    "updatedAt": updated_at,
                    "courses": payload.get("courses") or {},
                    "meta": payload.get("meta") or {},
                },
            )

        def _handle_push(self, body: dict):
            norm = normalize_code(body.get("code", ""))
            if not norm:
                self._send_json(400, {"ok": False, "error": "同步码格式不正确"})
                return
            cli_courses = body.get("courses") if isinstance(body.get("courses"), dict) else {}
            cli_meta = body.get("meta") if isinstance(body.get("meta"), dict) else {}
            mode = str(body.get("mode") or "merge").lower()
            if mode not in ("merge", "overwrite"):
                mode = "merge"

            ch = hash_code(norm)
            with DB_LOCK:
                row = conn.execute(
                    "SELECT revision, payload, updated_at FROM vaults WHERE code_hash = ?", (ch,)
                ).fetchone()
                if not row:
                    self._send_json(404, {"ok": False, "error": "未找到该同步码，请重新绑定或生成新码"})
                    return
                rev, old_payload_str, old_updated_at = row
                old_payload = json.loads(old_payload_str)

                if mode == "overwrite":
                    merged_courses = cli_courses
                    merged_meta = cli_meta
                else:
                    merged_courses, merged_meta = merge_vault(
                        old_payload.get("courses") or {},
                        old_payload.get("meta") or {},
                        cli_courses,
                        cli_meta,
                    )

                new_payload_str = json.dumps(
                    {"courses": merged_courses, "meta": merged_meta},
                    ensure_ascii=False,
                    separators=(",", ":"),
                    sort_keys=True,
                )
                canonical_old_str = json.dumps(
                    {"courses": old_payload.get("courses") or {}, "meta": old_payload.get("meta") or {}},
                    ensure_ascii=False,
                    separators=(",", ":"),
                    sort_keys=True,
                )
                changed = (new_payload_str != canonical_old_str) or (mode == "overwrite")
                if changed:
                    rev += 1
                    updated_at = now_ms()
                    conn.execute(
                        "UPDATE vaults SET revision = ?, payload = ?, updated_at = ? WHERE code_hash = ?",
                        (rev, new_payload_str, updated_at, ch),
                    )
                    conn.commit()
                else:
                    updated_at = old_updated_at

            self._send_json(
                200,
                {
                    "ok": True,
                    "revision": rev,
                    "updatedAt": updated_at,
                    "changed": changed,
                    "courses": merged_courses,
                    "meta": merged_meta,
                },
            )

    return SyncHandler


def main():
    parser = argparse.ArgumentParser(description="Quiz Forge lightweight multi-device cloud sync server.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8787, help="Bind port (default: 8787)")
    parser.add_argument("--db", default="./quiz_sync.db", help="SQLite database file path")
    parser.add_argument("--prefix", default="/api/sync", help="API route prefix (default: /api/sync)")
    parser.add_argument("--max-bytes", type=int, default=524288, help="Max JSON payload size in bytes (default: 512KB)")
    parser.add_argument("--cors-origin", default="", help="Optional Access-Control-Allow-Origin header (leave empty behind same-origin Nginx)")
    args = parser.parse_args()

    db_path = pathlib.Path(args.db).resolve()
    conn = init_db(db_path)
    handler = make_handler(conn, args.prefix, args.max_bytes, args.cors_origin)
    server = ThreadingHTTPServer((args.host, args.port), handler)
    print(f"[quiz-sync] Listening on http://{args.host}:{args.port}{args.prefix} (db={db_path})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[quiz-sync] Shutting down...", flush=True)
    finally:
        server.server_close()
        conn.close()


if __name__ == "__main__":
    main()
