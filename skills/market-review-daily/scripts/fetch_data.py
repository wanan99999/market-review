# -*- coding: utf-8 -*-
"""
取当天 A 股收盘复盘所需的全部数据（只用 Python 标准库）。

  python fetch_data.py            # 输出到 ./review_data.json，并打印草稿
  python fetch_data.py --out x.json

退出码：0=成功；2=今天不是交易日 / 行情还停在上一交易日；3=还没收盘（15:00 前）；1=其他错误
数据源：
  指数、成交额 —— 新浪 hq.sinajs.cn（上证指数 sh000001、深证成指 sz399001、创业板指 sz399006；
                  成交额 = 上证指数成交额 + 深证综指 sz399106 成交额，与网站历史口径一致）
  涨跌家数       —— 新浪 Market_Center.getHQNodeData node=hs_a（全部 A 股，剔除当天无成交的停牌股）
  申万一级行业   —— 申万宏源研究 swsresearch.com 实时一级行业指数（涨跌幅 = 最新价 / 昨收 - 1）
  上一期成交额   —— 网站 days.json + data/上一期.json（用来判断放量/缩量）
  收评快讯       —— 富途 7x24 快讯（15:00–15:40 之间含 收评/收盘/沪指 的条目，给点评段做素材）
"""
import sys, json, time, argparse, datetime, urllib.request

BJ = datetime.timezone(datetime.timedelta(hours=8))
SITE = "https://wanan99999.github.io/market-review/"
UA = {"User-Agent": "Mozilla/5.0"}


def get(url, headers=None, enc="utf8", tries=3):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={**UA, **(headers or {})})
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.read().decode(enc, "replace")
        except Exception as e:
            last = e; time.sleep(2 + i * 3)
    raise RuntimeError(f"请求失败 {url[:80]}: {last!r}")


SINA = {"Referer": "https://finance.sina.com.cn"}


def indices():
    codes = ["sh000001", "sz399001", "sz399006", "sz399106", "sh000688", "sh000300"]
    t = get("https://hq.sinajs.cn/list=" + ",".join(codes), SINA, "gbk")
    out = {}
    for line in t.strip().splitlines():
        code = line.split("=")[0].replace("var hq_str_", "").strip()
        f = line.split('"')[1].split(",")
        if len(f) < 32: continue
        prev, close = float(f[2]), float(f[3])
        out[code] = dict(name=f[0], close=round(close, 2), chg=round((close / prev - 1) * 100, 2),
                         vol=float(f[8]), amount=float(f[9]), date=f[30], time=f[31])
    return out


def breadth():
    rows, page = [], 1
    while True:
        u = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData"
             f"?page={page}&num=100&sort=symbol&asc=1&node=hs_a&symbol=&_s_r_a=page")
        r = json.loads(get(u, SINA, "gbk") or "[]")
        if not r: break
        rows += r; page += 1
        if page > 120: break
        time.sleep(0.3)
    ups, downs, flat, allchg = [], [], 0, []
    for s in rows:
        if not s.get("volume") or float(s.get("trade") or 0) == 0: continue  # 停牌
        c = float(s["changepercent"])
        allchg.append(c)
        if c > 0: ups.append(c)
        elif c < 0: downs.append(c)
        else: flat += 1
    avg = lambda a: round(sum(a) / len(a), 2) if a else 0.0
    return dict(total=len(rows), traded=len(allchg), up=len(ups), down=len(downs), flat=flat,
                avg=avg(allchg), up_avg=avg(ups), down_avg=avg(downs))


def shenwan():
    u = ("https://www.swsresearch.com/institute-sw/api/index_publish/current/"
         "?page=1&page_size=50&indextype=%E4%B8%80%E7%BA%A7%E8%A1%8C%E4%B8%9A")
    j = json.loads(get(u))
    res = []
    for r in j["data"]["results"]:
        prev, last = float(r["l3"]), float(r["l8"])
        res.append(dict(name=r["swindexname"], chg=round((last / prev - 1) * 100, 2)))
    res.sort(key=lambda x: -x["chg"])
    if len(res) < 31: raise RuntimeError(f"申万一级行业只取到 {len(res)} 个（应为 31 个）")
    return res


def prev_issue(today):
    try:
        days = json.loads(get(SITE + "days.json?t=%d" % time.time()))
        before = [d["date"] for d in days if d["date"] < today]
        if not before: return None
        p = json.loads(get(SITE + f"data/{before[-1]}.json?t=%d" % time.time()))
        return dict(date=p["date"], turnover=p.get("turnover"), already_today=any(d["date"] == today for d in days))
    except Exception as e:
        return dict(error=repr(e)[:120])


def futu_close_flash(today):
    out = []
    try:
        seq = ""
        for _ in range(10):
            j = json.loads(get("https://news.futunn.com/news-site-api/main/get-flash-list?pageSize=50&lang=zh-cn&seqMark=" + seq))
            data = j.get("data", {}).get("data", {})
            items = data.get("news", []) or []
            for it in items:
                ts = datetime.datetime.fromtimestamp(int(it["time"]), BJ)
                if ts.date().isoformat() != today: continue
                txt = (it.get("title") or "") + " " + (it.get("content") or "")
                if (11, 30) <= (ts.hour, ts.minute) <= (15, 40) and any(k in txt for k in ("收评", "收盘", "沪指", "A股", "板块", "ETF", "两市", "创业板")) \
                        and not any(k in txt for k in ("日经", "韩国", "港股", "恒生", "美股")):
                    out.append(dict(time=ts.strftime("%H:%M"), text=txt.strip()[:600]))
            seq = data.get("seqMark", "")
            if not seq or not items: break
            last = datetime.datetime.fromtimestamp(int(items[-1]["time"]), BJ)
            if last.date().isoformat() < today or (last.hour, last.minute) < (11, 30): break
    except Exception as e:
        out.append(dict(error=repr(e)[:120]))
    return out


def fmt_pct(x, sign=False):
    return (f"{x:+.2f}%" if sign else f"{x:.2f}%")


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--out", default="review_data.json")
    a = ap.parse_args()
    now = datetime.datetime.now(BJ); today = now.date().isoformat()
    ix = indices(); sh = ix["sh000001"]
    if sh["date"] != today:
        print(f"今天（北京时间 {today}）没有新行情，新浪最新日期是 {sh['date']}：休市或数据未更新，不发复盘。"); sys.exit(2)
    if sh["time"] < "15:00:00":
        print(f"还没收盘（新浪时间 {sh['time']}），15:05 后再跑。"); sys.exit(3)
    br = breadth(); sw = shenwan(); prev = prev_issue(today)
    turnover = round((ix["sh000001"]["amount"] + ix["sz399106"]["amount"]) / 1e8, 0)  # 亿元
    vol, vol_basis = None, None
    try:   # 放量/缩量：今天 vs 上一交易日的成交量（上证指数 + 深证综指）
        tv = pv = 0
        for code in ("sh000001", "sz399106"):
            t = get(f"https://quotes.sina.cn/cn/api/jsonp_v2.php/var=/CN_MarketDataService.getKLineData?symbol={code}&scale=240&ma=no&datalen=5", SINA)
            k = json.loads(t[t.index("(") + 1: t.rindex(")")])
            if k[-1]["day"] == today: tv += float(k[-1]["volume"]); pv += float(k[-2]["volume"])
            else: tv += ix[code]["vol"] * (100 if code.startswith("sh") else 1); pv += float(k[-1]["volume"])  # 新浪实时：沪市单位手、深市单位股
        vol = "放量" if tv > pv else "缩量"; vol_basis = f"成交量 今 {tv/1e8:.0f} 亿股 vs 上一交易日 {pv/1e8:.0f} 亿股"
    except Exception as e:
        if prev and prev.get("turnover"):
            vol = "放量" if turnover > prev["turnover"] else "缩量"; vol_basis = f"成交额 vs 上一期 {prev.get('date')}（K线失败 {e!r:.60}）"
    d = now.date()
    main3 = [ix["sh000001"], ix["sz399001"], ix["sz399006"]]
    res = dict(date=today, md=f"{d.month}月{d.day}日", title=f"{d.month}.{d.day}市场复盘",
               indices=[dict(name=i["name"], close=i["close"], chg=i["chg"]) for i in main3],
               extra_indices=[dict(name=ix[c]["name"], close=ix[c]["close"], chg=ix[c]["chg"]) for c in ("sh000688", "sh000300")],
               breadth=br, turnover_yi=turnover, turnover_text=f"{turnover/1e4:.2f}万亿元" if turnover >= 1e4 else f"{turnover:.0f}亿元",
               prev_issue=prev, volume=vol, volume_basis=vol_basis, top5=sw[:5], bottom5=sorted(sw, key=lambda x: x["chg"])[:5], sw_all=sw,
               futu_close=futu_close_flash(today), fetched_at=now.strftime("%Y-%m-%d %H:%M"))
    json.dump(res, open(a.out, "w", encoding="utf8"), ensure_ascii=False, indent=1)

    # —— 打印一份草稿，方便核对（第 1、3 段的点评句、第 4 段要自己写）
    up_word = lambda c: ("涨幅为" if c >= 0 else "跌幅为") + f"{abs(c):.2f}%"
    p1 = "；".join(f"{i['name']}最新价为{i['close']:.2f}点，{up_word(i['chg'])}" for i in main3)
    print(f"已写入 {a.out}\n")
    print(res["title"])
    print(f"{res['md']}，【一句话总述】。截至{d.year}年{res['md']}15:00的数据显示，{p1}。")
    print(f"A股市场【涨多跌少/跌多涨少】，{br['up']}只个股上涨，{br['down']}只个股下跌，市场整体平均涨跌幅为{fmt_pct(br['avg'], True)}。"
          f"上涨个股平均涨幅为{fmt_pct(br['up_avg'])}，下跌个股平均跌幅为{fmt_pct(br['down_avg'])}，【分化描述】，"
          f"A股成交额约{res['turnover_text']}，较昨日{vol or '【放量/缩量】'}【上涨/下跌】。")
    t5 = "、".join(f"{s['name']}（{s['chg']:.2f}%）" for s in res["top5"])
    b5 = "、".join(f"{s['name']}（{s['chg']:.2f}%）" for s in res["bottom5"])
    print(f"结构上，【行业结构点评】。涨幅前五的申万一级行业为：{t5}。跌幅前五的申万一级行业为：{b5}。")
    print("今日市场行情来看，【根据收评快讯写】")
    print(f"\n涨跌家数：全部 {br['total']} 只，有成交 {br['traded']} 只，平盘 {br['flat']} 只")
    print(f"上一期：{prev}")
    print(f"放量/缩量依据：{vol_basis}")
    print(f"科创50 {ix['sh000688']['chg']:+.2f}%  沪深300 {ix['sh000300']['chg']:+.2f}%")
    print(f"收评快讯 {len(res['futu_close'])} 条，见 JSON 的 futu_close")


if __name__ == "__main__":
    try: main()
    except SystemExit: raise
    except Exception as e:
        print("出错：", e); sys.exit(1)
