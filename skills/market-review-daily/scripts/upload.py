# -*- coding: utf-8 -*-
"""
把复盘 Word 上传到 wanan99999/market-review 的 inbox/，等 GitHub Actions 发布完成并核对网站（只用标准库）。

  GITHUB_TOKEN=... python upload.py 2026.12.30.docx [--force]

令牌：GitHub 细粒度令牌，仅 wanan99999/market-review 仓库，Contents 读写 + Actions 只读。
      从环境变量 GITHUB_TOKEN 读取，不要写进文件或回复里。
--force：网站上已有当天复盘（比如用户自己传过）时也覆盖；默认不覆盖。
退出码：0=网站已更新；4=当天已有复盘、未上传；1=失败
"""
import os, sys, json, time, base64, argparse, urllib.request, urllib.error

REPO = "wanan99999/market-review"
SITE = "https://wanan99999.github.io/market-review/"
API = "https://api.github.com/repos/" + REPO


def call(method, url, token=None, body=None):
    h = {"User-Agent": "market-review-uploader", "Accept": "application/vnd.github+json"}
    if token: h["Authorization"] = "Bearer " + token
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=30) as r: return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, (e.read() or b"")[:300].decode("utf8", "replace")


def site_has(date):
    try:
        with urllib.request.urlopen(f"{SITE}data/{date}.json?t={int(time.time())}", timeout=20) as r:
            return json.loads(r.read())
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("docx"); ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    token = os.environ.get("GITHUB_TOKEN")
    if not token: print("缺少环境变量 GITHUB_TOKEN"); sys.exit(1)
    name = os.path.basename(a.docx)                     # 2026.12.30.docx
    date = name[:10].replace(".", "-")
    if site_has(date) and not a.force:
        print(f"网站上已有 {date} 的复盘，未上传（需要覆盖请加 --force）"); sys.exit(4)

    path = "inbox/" + name
    st, cur = call("GET", f"{API}/contents/{path}", token)
    body = {"message": f"上传复盘 {name}", "content": base64.b64encode(open(a.docx, "rb").read()).decode(), "branch": "main"}
    if st == 200 and isinstance(cur, dict): body["sha"] = cur["sha"]
    t0 = time.time() - 5
    st, res = call("PUT", f"{API}/contents/{path}", token, body)
    if st not in (200, 201): print(f"上传失败 HTTP {st}: {res}"); sys.exit(1)
    print("已上传到 inbox/，等待 Actions …")

    # 等这次 push 触发的 workflow 跑完（最多 8 分钟）
    run = None
    for _ in range(48):
        time.sleep(10)
        st, r = call("GET", f"{API}/actions/runs?branch=main&event=push&per_page=5", token)
        if st != 200: continue
        cands = [x for x in r["workflow_runs"] if x.get("display_title", "").startswith("上传复盘 " + name)]
        if cands:
            run = cands[0]
            if run["status"] == "completed": break
    if not run: print("没等到 Actions 运行记录，请到仓库 Actions 页查看"); sys.exit(1)
    print(f"Actions 结果：{run['conclusion']}  {run['html_url']}")
    if run["conclusion"] != "success": sys.exit(1)

    # Pages 有缓存，再轮询网站 JSON
    for _ in range(18):
        j = site_has(date)
        if j:
            if j.get("warnings"): print("网站解析警告：" + "；".join(j["warnings"])); sys.exit(1)
            print(f"网站已更新：{SITE}d/{date}.html  上证 {j['indices'][0]['close']}  成交额 {j['turnover']} 亿")
            sys.exit(0)
        time.sleep(10)
    print("Actions 成功但网站 3 分钟内没看到新数据，可能是 Pages 缓存，稍后再看"); sys.exit(1)


if __name__ == "__main__":
    main()
