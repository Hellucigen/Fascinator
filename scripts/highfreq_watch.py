# highfreq_watch.py — 高强度表达监听（到 08:59 自动还原限流并重启）
import json
import os
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WATCH = os.path.join(ROOT, "data", "_highfreq_watch_20261030.md")
OVERLAY = os.path.join(ROOT, "data", "config_overlay.json")
BASE = "http://127.0.0.1:5000"
END_HM = "0859"
FLAGS = ("我刚在想", "我突然意识到", "现在回想起来", "你说过“", "你提到“",
         "像极了", "像某种", "像在")


def post(url, payload):
    try:
        req = urllib.request.Request(
            BASE + url, data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"})
        return json.load(urllib.request.urlopen(req, timeout=30))
    except Exception as e:
        return {"error": str(e)}


def log(s):
    with open(WATCH, "a", encoding="utf-8") as f:
        f.write(s + "\n")


def snapshot():
    rows = json.load(open(os.path.join(ROOT, "data", "chat_log.json"),
                          encoding="utf-8"))
    return rows


def main():
    log(f"\n## 监听开始 {time.strftime('%H:%M:%S')}（高强度 overlay：cooldown=15, "
        f"max/h=30, threshold=0.55；每 90s 拧一次 催产素0.85/多巴胺0.75）")
    last_n = len(snapshot())
    seen_ids = set()
    cc_cursor = 0
    while True:
        time.sleep(90)
        hm = time.strftime("%H%M")
        # 社交/兴趣驱力维持
        post("/api/internal/lab/dial", {"name": "oxytocin", "value": 0.85,
                                        "kind": "modulator",
                                        "reason": "highfreq-watch"})
        post("/api/internal/lab/dial", {"name": "dopamine", "value": 0.75,
                                        "kind": "modulator",
                                        "reason": "highfreq-watch"})
        rows = snapshot()
        new = [e for e in rows[len(rows)-40:] if str(e.get("time")) not in seen_ids]
        for e in new:
            seen_ids.add(str(e.get("time")))
            tag = "主动" if e.get("proactive") else "答"
            txt = str(e.get("system_response") or "")
            if not txt.strip():
                continue
            flags = [f for f in FLAGS if f in txt]
            log(f"[{time.strftime('%H:%M:%S')}] ({tag}, len={len(txt)}) "
                f"flags={flags or '无'}\n  {txt[:200]}".replace("\n ", "\n  ")
                + "\n")
        # CC 闸门 Census
        try:
            lg = open(os.path.join(ROOT, "data", "_fas_restart.log"),
                      encoding="utf-8", errors="ignore").read()
            tail = lg[cc_cursor:]
            cc_cursor = len(lg)
            for key in ("弃权", "废弃", "预算不足", "主动表达:"):
                c = tail.count(key)
                if c:
                    log(f"  [cc] {key} ×{c}")
        except Exception:
            pass
        if hm >= END_HM:
            break
    # 还原限流
    o = json.load(open(OVERLAY, encoding="utf-8"))
    o.pop("continuous_cognition", None)
    json.dump(o, open(OVERLAY, "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    log(f"\n## 监听结束 {time.strftime('%H:%M:%S')}，overlay 已还原（重启后生效）")
    print("watch done")


if __name__ == "__main__":
    main()
