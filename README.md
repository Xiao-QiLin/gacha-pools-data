# 卡池速览 · 静态数据源

给[岛仔 Daozai](https://github.com/Renly1994/xiaotang-daozai) 插件「卡池速览」用的公网数据。

GitHub Actions 每 8 小时跑一次，抓取四个游戏的卡池，生成 `pools.json`：

| 游戏 | 来源 |
| --- | --- |
| 原神 / 崩坏：星穹铁道 / 绝区零 | [bannerhistory.app](https://bannerhistory.app)（卡池历史页内嵌的 RSC payload） |
| 明日方舟：终末地 | [官网公告](https://endfield.hypergryph.com/)（特许寻访说明正文） |

## 插件读取地址

```
https://cdn.jsdelivr.net/gh/Xiao-QiLin/gacha-pools-data@main/pools.json
```

备用 CDN：`gcore.jsdelivr.net`、`fastly.jsdelivr.net`，路径相同。

## 输出结构

```json
{
  "ok": true,
  "generated": 1796180400,
  "games": [
    {
      "id": "genshin", "name": "原神", "short": "原神",
      "color": "#7FA8D9", "accent": "#B9D3F0",
      "ok": true, "error": "",
      "cur_ver_name": "7.2", "next_ver_name": "7.3",
      "cur_ver": {
        "first":  { "title": "…", "start": 0, "end": 0, "left": 0, "total": 0,
                    "chars": [{ "n": "米提亚", "r": 5 }], "main": ["…"] },
        "second": null
      },
      "next_ver": { "first": null, "second": null },
      "cur": {}, "next": {}
    }
  ]
}
```

- `left` 为剩余秒数，`0` 表示已结束；`state` 为 `open` / `closed` / `upcoming`。
- `main` 是跨整个版本的大版本 UP 池角色（例如星铁的「星神★阿哈」），叠在对应半期上显示。
- 单游戏抓取失败时该条 `ok:false` 且 `error` 有原因，其余游戏照常输出。

## 本地运行

```bash
cd service
python build.py            # 走 config.json 里的代理
python build.py --no-proxy # 不走代理
```

## 加游戏

改 `service/config.json` 的 `games`，再在 `service/sources.py` 补一个 `fetch_xxx` 分支。

## 许可

数据版权归各游戏官方所有，本仓库只做公开信息的聚合与格式转换。代码 MIT。
