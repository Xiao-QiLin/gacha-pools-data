# -*- coding: utf-8 -*-
"""卡池数据抓取与归一化。

对外只暴露 build_payload(config) -> dict。
每个游戏适配器返回统一的 banner 列表：
    [{"title": str, "ver": str, "start": int, "end": int,
      "chars": [{"n": str, "r": 5|4}]}, ...]
"""
import json
import re
import time
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def http_get(url, proxy=None, timeout=20, tries=3):
    """取 URL 原始字节。走代理时偶尔会被对端提前掐断（SSL: UNEXPECTED_EOF），
    这种情况重试即可，不必让整个游戏掉成错误。"""
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "application/json,text/plain,*/*",
        "Accept-Language": "zh-CN,zh;q=0.9",
    })
    if proxy:
        handlers = [urllib.request.ProxyHandler({"http": proxy, "https": proxy})]
    else:
        handlers = [urllib.request.ProxyHandler({})]
    opener = urllib.request.build_opener(*handlers)
    last = None
    for i in range(max(1, tries)):
        try:
            with opener.open(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:
            last = e
            if i + 1 < tries:
                time.sleep(0.8 * (i + 1))
    raise last


def _get_json(url, proxy=None, timeout=20):
    return json.loads(http_get(url, proxy=proxy, timeout=timeout).decode("utf-8", "replace"))


def _rarity(v):
    if isinstance(v, (int, float)):
        return int(v)
    s = str(v or "").strip().upper()
    if s in ("S", "SSR", "5"):
        return 5
    if s in ("A", "SR", "4"):
        return 4
    return 0


_DEFAULT_TITLE = {
    "genshin": "角色活动祈愿",
    "starrail": "角色活动跃迁",
    "zenless": "限时频段",
    "endfield": "特许寻访",
}


def parse_hoyo(data, game_id):
    out = []
    for b in data.get("banners") or []:
        chars = b.get("characters")
        if chars is None:
            chars = b.get("agents")
        if not chars:
            continue
        title = (b.get("name") or "").strip() or _DEFAULT_TITLE.get(game_id, "卡池")
        out.append({
            "title": title,
            "ver": str(b.get("version") or ""),
            "start": int(b.get("start_time") or 0),
            "end": int(b.get("end_time") or 0),
            "chars": [{"n": (c.get("name") or "").strip(), "r": _rarity(c.get("rarity"))}
                      for c in chars if (c.get("name") or "").strip()],
        })
    return out


def fetch_hoyoverse(cfg, proxy):
    return parse_hoyo(_get_json(cfg["url"], proxy=proxy), cfg["id"])


_BH_RE = re.compile(r'self\.__next_f\.push\(\[1,"(.*?)"\]\)', re.S)


def fetch_bannerhistory(cfg, proxy):
    """bannerhistory.app 把全部卡池以 RSC payload 内嵌在 HTML 里，无需再请求接口。

    每条形如
      {"id":"GENSHIN_7.2_P2","phase":2,"start":"2026-11-24","end":"2026-12-15",
       "startAt":1795514400000,"endAt":1797317999000,
       "characters":[{"zhName":"兹白",...}]}
    星铁的 id 是 `hsr-4.7-2`，没有 version 字段，版本号得从 id 里拆。
    phase 1/2 就是版本前半段/后半段，正好对上四格布局。
    """
    html = http_get(cfg["url"], proxy=proxy, timeout=40).decode("utf-8", "replace")
    chunks = _BH_RE.findall(html)
    if not chunks:
        return []
    j = "".join(chunks).replace('\\"', '"').replace('\\n', '\n')
    dec = json.JSONDecoder()
    pat = re.compile(cfg.get("id_pattern") or r'\{"id":"[A-Z]{2,10}_')
    out = []
    for m in pat.finditer(j):
        try:
            obj, _ = dec.raw_decode(j[m.start():])
        except Exception:
            continue
        # 原神/绝区零是 P1~P2，星铁一个版本分 P1~P3（P1 是长期池），都得留下。
        if not isinstance(obj, dict) or obj.get("phase") not in (1, 2, 3, 4):
            continue
        if not obj.get("startAt") or not obj.get("endAt"):
            continue
        ver = str(obj.get("version") or "")
        if not ver:
            mm = re.search(r"-(\d+\.\d+)-", str(obj.get("id") or ""))
            ver = mm.group(1) if mm else ""
        chars = []
        for c in obj.get("characters") or []:
            nm = (c.get("zhName") or c.get("enName") or "").strip()
            if nm:
                chars.append({"n": nm, "r": 5})
        if not chars:
            continue
        out.append({
            "id": str(obj.get("id") or ""),
            "title": _DEFAULT_TITLE.get(cfg["id"], "卡池"),
            "ver": ver,
            "phase": obj["phase"],
            "kind": str(obj.get("kind") or ""),
            "start": int(int(obj["startAt"]) / 1000),
            "end": int(int(obj["endAt"]) / 1000),
            "chars": chars,
        })
    return out


def split_versions(entries, now):
    """把卡池条目摊到「当前版本 / 下个版本」×「前半段 / 后半段」四个槽。

    星铁一个版本有三期（P1 常驻、P2、P3），所以不能直接按 phase 取前后半段，
    而是先滤掉 kind=main 的长期池，再按版本分组、组内按开始时间排序取前两期。
    """
    def vkey(v):
        try:
            return float(v) if v else 0.0
        except (TypeError, ValueError):
            return 0.0

    usable = [e for e in entries if e.get("kind") != "main"]
    if not usable:
        usable = entries
    by_ver = {}
    for e in usable:
        by_ver.setdefault(e["ver"], []).append(e)
    for v in by_ver:
        by_ver[v].sort(key=lambda e: (e["start"], e["phase"]))

    vers = sorted([v for v in by_ver if v], key=vkey)
    cur_ver = None
    for e in usable:
        if e["start"] <= now <= e["end"]:
            cur_ver = e["ver"]
            break
    if cur_ver is None:
        past = sorted([e for e in usable if e["end"] < now], key=lambda e: e["end"])
        cur_ver = past[-1]["ver"] if past else (vers[0] if vers else "")
    # 当前版本两期都过期了就整体滚到下一版，免得首页四格全是「已结束」。
    def _all_over(v):
        lst = by_ver.get(v) or []
        return bool(lst) and all(e["end"] < now for e in lst)

    guard = 0
    while cur_ver and _all_over(cur_ver) and guard < 8:
        try:
            ci = vers.index(cur_ver)
        except ValueError:
            break
        if ci + 1 >= len(vers):
            break
        cur_ver = vers[ci + 1]
        guard += 1

    try:
        i = vers.index(cur_ver)
    except ValueError:
        i = -1
    next_ver = vers[i + 1] if 0 <= i < len(vers) - 1 else None

    # 跨整版本的「大版本 UP 池」（星铁的 kind=main，比如 4.7 的阿哈）不参与
    # 前后半段切分，但它此刻确实开着，单独挂到覆盖到的每一期的 main 字段上。
    mains = [e for e in entries
             if e.get("kind") == "main" and e.get("start") and e.get("end")]

    def attach_main(slot):
        if not slot:
            return slot
        hit = []
        for m in mains:
            if m["start"] <= slot["end"] and m["end"] >= slot["start"]:
                for c in m["chars"]:
                    if c["n"] not in hit:
                        hit.append(c["n"])
        if hit:
            slot["main"] = hit
        return slot

    def slots(ver):
        lst = by_ver.get(ver) or []
        first = lst[0] if len(lst) > 0 else None
        second = lst[1] if len(lst) > 1 else None
        # 两个池同一时刻开（绝区零常见）说明是并行池，不是前后半段，
        # 合成一格并把后半段留空，免得同一个角色在两格里重复出现。
        if first and second and abs(second["start"] - first["start"]) < 7200:
            seen = {c["n"] for c in first["chars"]}
            for c in second["chars"]:
                if c["n"] not in seen:
                    seen.add(c["n"])
                    first["chars"].append(c)
            second = None
        return {"first": attach_main(first), "second": attach_main(second)}

    return {
        "cur_ver_name": cur_ver,
        "next_ver_name": next_ver,
        "cur": slots(cur_ver),
        "next": slots(next_ver),
    }


_EF_HOME = "https://endfield.hypergryph.com/"

# 官网首页把最新公告列表内嵌在 HTML 里，键值被转义成 \" 形式。
_EF_ITEM_RE = re.compile(
    r'\{\\"cid\\":\\"(\d+)\\",\\"tab\\":\\"(\w+)\\",'
    r'.*?\\"title\\":\\"(.*?)\\",'
    r'.*?\\"displayTime\\":(\d+),'
    r'.*?\\"brief\\":\\"(.*?)\\"\}',
    re.S,
)


_HALF = 21 * 86400


def fetch_version_start(cfg, proxy):
    """取本版本更新日，用来判断当前处于版本的哪一半。

    ennead 的 calendar 只给「当前这一期」的起止，原神 7.2 上半（米提亚）和
    下半（兹白 + 莉奈娅）在它那里是同一个时间段，单看它分不出上下半。
    官方公告里的版本公告（「全新内容一览…」）时间就是版本周期，约 42 天，
    起点 + 21 天即上下半分界。
    """
    url = cfg.get("announce_url")
    if not url:
        return 0
    d = None
    for attempt in range(3):
        try:
            d = _get_json(url, proxy=proxy, timeout=20)
            break
        except Exception:
            if attempt == 2:
                return 0
            time.sleep(1)
    if not d:
        return 0
    for grp in (d.get("data") or {}).get("list") or []:
        for it in grp.get("list") or []:
            t = it.get("title") or ""
            if "全新内容一览" not in t and "版本更新说明" not in t:
                continue
            st = it.get("start_time") or ""
            try:
                return int(time.mktime(time.strptime(st, "%Y-%m-%d %H:%M:%S")))
            except Exception:
                continue
    return 0


def _ef_unescape(s):
    return s.replace('\\"', '"').replace('\\\\', '\\')


def _ef_pick(items, pred):
    cands = [i for i in items if pred(i["title"])]
    cands.sort(key=lambda i: -i["time"])
    return cands[0] if cands else None


def _ef_parse_detail(html):
    """从公告详情页抠出结束时间和当期 UP 六星。

    正文里另有一句「全部可能出现的6星干员包括：小刻/明河/祀/…」，
    那是整个版本所有池（含常驻池和已结束的池）的 6 星汇总，不是当期池。
    之前把它当低星行显示，导致已结束的「明河」出现并被标成四星，这里不再取。
    """
    end = 0
    m = re.search(r"开放时间：[^<]{0,80}?-\s*(\d{4})/(\d{1,2})/(\d{1,2})\s+(\d{1,2}):(\d{2})", html)
    if m:
        y, mo, d, h, mi = (int(x) for x in m.groups())
        end = int(time.mktime((y, mo, d, h, mi, 0, 0, 0, -1)))
    up = []
    for mm in re.finditer(r"概率提升的(?:6|六)星干员为【(.+?)】", html):
        for name in re.split(r"[】】]\s*和\s*【|/|、", mm.group(1)):
            name = name.strip("【】 ")
            if name:
                up.append(name)
    others = []
    return end, up


def fetch_endfield(cfg, proxy):
    """终末地：官网公告页没有签名，直接抓。

    zonai.skport.com 需要登录态 + 请求签名，走不通；
    官网首页内嵌了最新公告列表，公告正文里有卡池开放时间和 UP 干员。
    同时最多两个池：新角色的「特许寻访」，复刻的「重构寻访」。
    """
    raw = http_get(_EF_HOME, proxy=proxy, timeout=30).decode("utf-8", "replace")
    items = []
    for m in _EF_ITEM_RE.finditer(raw):
        items.append({
            "cid": m.group(1),
            "tab": m.group(2),
            "title": _ef_unescape(m.group(3)),
            "time": int(m.group(4)),
            "brief": _ef_unescape(m.group(5)),
        })

    slots = [
        _ef_pick(items, lambda t: "特许寻访说明" in t),
        _ef_pick(items, lambda t: "重构寻访" in t and "开放" in t),
    ]

    out = []
    for item in slots:
        if not item:
            continue
        title = (re.search(r"「(.+?)」", item["title"]) or [None, item["title"]])[1]
        if item is slots[1]:
            title = "重构寻访"
        start = item["time"]
        end, up = 0, []
        try:
            detail = http_get(_EF_HOME.rstrip("/") + "/news/" + item["cid"],
                              proxy=proxy, timeout=30).decode("utf-8", "replace")
            end, up = _ef_parse_detail(detail)
        except Exception:
            pass
        if not up:
            # 详情页失败时退回公告摘要里的 UP 信息
            for mm in re.finditer(r"6星干员【(.+?)】", item["brief"]):
                up.append(mm.group(1).strip())
        if not up:
            continue
        if not end:
            end = start + 30 * 86400
        chars = []
        seen = set()
        for n in up[:3]:
            if n not in seen:
                seen.add(n)
                chars.append({"n": n, "r": 5})
        out.append({
            "title": title,
            "ver": "",
            "start": start,
            "end": end,
            "chars": chars,
        })
    return out


def pick(banners, now):
    """当期取数组里第一个已开始的池；与其起止时间完全相同的池视为同期并列，合并星级。

    官方返回的顺序就是主次顺序（原神双池并行、星铁联动池都在后面），
    因此不按时间排序，避免把「长期并行的特殊池」误判成当期。
    """
    live = [b for b in banners if b["start"] <= now <= b["end"]]
    cur = None
    if live:
        head = live[0]
        cur = dict(head, chars=list(head["chars"]))
        seen = {(c["n"], c["r"]) for c in cur["chars"]}
        for b in live[1:]:
            # 同期并列池：起止时间完全相同，且是同名系列（原神「角色活动祈愿」与「- 2」）。
            # 集录/溯光这类多五星混池不算并列，避免把混池角色并进来。
            if b["start"] != head["start"] or b["end"] != head["end"]:
                continue
            if not b["title"].startswith(head["title"]):
                continue
            for c in b["chars"]:
                k = (c["n"], c["r"])
                if k not in seen:
                    seen.add(k)
                    cur["chars"].append(c)
    up = [b for b in banners if b["start"] > now]
    up.sort(key=lambda b: b["start"])
    return cur, (up[0] if up else None)


def _slim(b, now):
    if not b:
        return None
    out = {
        "title": b["title"],
        "ver": b["ver"],
        "start": b["start"],
        "end": b["end"],
        "chars": b["chars"],
        "left": max(0, b["end"] - now),
        "total": max(1, b["end"] - b["start"]),
        "state": "upcoming" if b["start"] > now else ("closed" if b["end"] < now else "open"),
    }
    # 跨整版本的大版本 UP 池（星铁 kind=main），前后半段都要带上
    if b.get("main"):
        out["main"] = b["main"]
    return out


def fetch_game(cfg, proxy):
    kind = cfg.get("kind")
    if kind == "hoyoverse":
        return fetch_hoyoverse(cfg, proxy)
    if kind == "bannerhistory":
        return fetch_bannerhistory(cfg, proxy)
    if kind == "endfield":
        return fetch_endfield(cfg, proxy)
    raise ValueError("未知 kind: %r" % kind)


def build_payload(config):
    proxy = config.get("proxy") or None
    now = int(time.time())
    games = []
    for cfg in config.get("games", []):
        if not cfg.get("enabled", True):
            continue
        entry = {
            "id": cfg["id"],
            "name": cfg["name"],
            "short": cfg.get("short") or cfg["name"],
            "color": cfg.get("color") or "#888888",
            "accent": cfg.get("accent") or cfg.get("color") or "#AAAAAA",
            "ok": False,
            "error": "",
            "cur": None,
            "next": None,
        }
        try:
            bans = fetch_game(cfg, proxy)
            if cfg.get("kind") == "bannerhistory":
                # 这个源直接给出「版本 + 前半段/后半段」，四格全能填满。
                ver = split_versions(bans, now)
                entry["cur_ver_name"] = ver["cur_ver_name"]
                entry["next_ver_name"] = ver["next_ver_name"]
                entry["cur_ver"] = {
                    "first": _slim(ver["cur"]["first"], now),
                    "second": _slim(ver["cur"]["second"], now),
                }
                entry["next_ver"] = {
                    "first": _slim(ver["next"]["first"], now),
                    "second": _slim(ver["next"]["second"], now),
                }
                # 旧字段保底：cur 取「当前在开的那一档」，next 取下个版本前半段。
                entry["cur"] = _slim(ver["cur"]["second"] or ver["cur"]["first"], now)
                entry["next"] = _slim(ver["next"]["first"] or ver["next"]["second"], now)
                entry["half"] = ""
                entry["ok"] = any(entry["cur_ver"].values())
                if not entry["ok"]:
                    entry["error"] = "这一期没有可用的卡池数据"
                games.append(entry)
                continue
            if cfg.get("kind") == "endfield":
                # 终末地除了当期「特许寻访」，还会同时开一个复刻的「重构寻访」。
                # 复刻和档期 UP 是同一期的，不当下期处理，直接并进当期角色里。
                cur, nxt = pick(bans, now)
                if cur:
                    seen = {(c["n"], c["r"]) for c in cur["chars"]}
                    for b in bans:
                        if b is cur or not (b["start"] <= now <= b["end"]):
                            continue
                        for c in b["chars"]:
                            k = (c["n"], c["r"])
                            if k not in seen:
                                seen.add(k)
                                cur["chars"].append(c)
            else:
                cur, nxt = pick(bans, now)
            entry["cur"] = _slim(cur, now)
            entry["next"] = _slim(nxt, now)
            # 终末地没有版本号概念，四格只填当前版本的前半段。
            if cfg.get("kind") == "endfield":
                entry["cur_ver"] = {"first": _slim(cur, now), "second": None}
                entry["next_ver"] = {"first": None, "second": None}
            else:
                vstart = fetch_version_start(cfg, proxy)
                entry["version_start"] = vstart
                half = ("first" if now < vstart + _HALF else "second") if vstart else ""
                entry["half"] = half
                # 界面按「版本 × 前半段/后半段」四格排：
                # 下半时上半那期已经过去，服务端目前不留历史，前半段只能空着。
                if half == "second":
                    entry["cur_ver"] = {"first": None, "second": _slim(cur, now)}
                else:
                    entry["cur_ver"] = {"first": _slim(cur, now), "second": _slim(nxt, now)}
                entry["next_ver"] = {"first": None, "second": None}
            entry["ok"] = bool(cur or nxt)
            if not entry["ok"]:
                entry["error"] = "这一期没有可用的卡池数据"
        except Exception as e:
            entry["error"] = "%s: %s" % (type(e).__name__, e)
        games.append(entry)
    return {"ok": True, "now": now, "updated": now, "games": games}


if __name__ == "__main__":
    import os
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    here = os.path.dirname(os.path.abspath(__file__))
    cfg = json.load(open(os.path.join(here, "config.json"), encoding="utf-8"))
    print(json.dumps(build_payload(cfg), ensure_ascii=False, indent=1))
