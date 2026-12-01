"""生成 pools.json：给插件走的公网静态数据。

本地跑（走代理）：
    python build.py
CI 跑（无代理）：
    python build.py --no-proxy
"""
import json
import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import sources  # noqa: E402


def main():
    cfg = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
    if "--no-proxy" in sys.argv:
        cfg["proxy"] = ""

    payload = sources.build_payload(cfg)
    payload["generated"] = int(time.time())

    out = ROOT / "pools.json"
    out.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )

    size = out.stat().st_size
    print(f"wrote {out} {size} bytes")
    for g in payload.get("games", []):
        cv = g.get("cur_ver") or {}
        nv = g.get("next_ver") or {}
        def brief(slot):
            if not slot:
                return "-"
            names = "/".join(c["n"] for c in (slot.get("chars") or [])[:4])
            extra = ("+" + "/".join(slot["main"])) if slot.get("main") else ""
            return f"{names}{extra}"
        print(f"  {g['id']:<10} ok={g.get('ok')} cur={brief(cv.get('first'))} | {brief(cv.get('second'))}"
              f"  next={brief(nv.get('first'))} | {brief(nv.get('second'))}")

    bad = [g["id"] for g in payload.get("games", []) if not g.get("ok")]
    if bad:
        print("WARNING failed games:", ", ".join(bad), file=sys.stderr)
    # 数据全挂时不要提交空文件
    if len(bad) == len(payload.get("games", [])):
        print("ERROR all games failed, aborting", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
