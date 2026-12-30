# -*- coding: utf-8 -*-
"""
把写好的复盘正文（纯文本）做成 Word，并用网站同款解析规则自检（只用 Python 标准库）。

  python make_docx.py review.txt --data review_data.json
  → 生成 YYYY.MM.DD.docx（文件名按 review_data.json 的日期）

review.txt 格式：第 1 行是标题（如 12.30市场复盘），之后每个非空行是一段，正好 4 段。
自检不通过会打印原因并以退出码 1 结束，不要上传。
"""
import sys, re, json, zipfile, argparse
from xml.sax.saxutils import escape

CT = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>"""
RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""


def para(text, title=False):
    rpr = ('<w:rPr><w:rFonts w:ascii="Arial" w:eastAsia="楷体" w:hAnsi="Arial"/><w:b/><w:sz w:val="32"/></w:rPr>' if title else
           '<w:rPr><w:rFonts w:ascii="Arial" w:eastAsia="宋体" w:hAnsi="Arial"/><w:sz w:val="24"/></w:rPr>')
    ppr = '<w:pPr><w:spacing w:before="156" w:after="156"/>' + ('' if title else '<w:ind w:firstLine="480"/>') + '</w:pPr>'
    return f'<w:p>{ppr}<w:r>{rpr}<w:t xml:space="preserve">{escape(text)}</w:t></w:r></w:p>'


def build(paras, path):
    body = para(paras[0], True) + "".join(para(p) for p in paras[1:])
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
           + body + '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1800" w:bottom="1440" w:left="1800"/></w:sectPr>'
           '</w:body></w:document>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CT); z.writestr("_rels/.rels", RELS); z.writestr("word/document.xml", doc)


def num(s): return float(s.replace(",", ""))


def check(paras, data):
    """与 market-review/scripts/build.py 的 parse() 相同的正则，外加和 review_data.json 逐项核对。"""
    text = "\n".join(paras); err = []
    if len(paras) != 5: err.append(f"应为 标题+4 段，现在是 {len(paras)} 行")
    if not re.fullmatch(r"\d{1,2}\.\d{1,2}市场复盘", paras[0]): err.append("标题必须是「M.D市场复盘」")
    idx = [(m.group(1), num(m.group(2)), abs(num(m.group(4))) * (1 if m.group(3) == "涨" else -1))
           for m in re.finditer(r"([^；;，,。：:\s]{2,10}?)最新价为([\d,.]+)点[，,]?\s*(涨|跌)幅为(-?[\d.]+)%", text)]
    want = [(i["name"], i["close"], i["chg"]) for i in data["indices"]]
    if [(n, round(c, 2), round(g, 2)) for n, c, g in idx] != [(n, round(c, 2), round(g, 2)) for n, c, g in want]:
        err.append(f"指数解析结果 {idx} 与数据 {want} 不一致")
    g = lambda pat: (lambda m: num(m.group(1)) if m else None)(re.search(pat, text))
    b = data["breadth"]
    for k, pat in (("up", r"(\d+)只个股上涨"), ("down", r"(\d+)只个股下跌"), ("avg", r"平均涨跌幅为([+-]?[\d.]+)%"),
                   ("up_avg", r"上涨个股平均涨幅为(-?[\d.]+)%"), ("down_avg", r"下跌个股平均跌幅为(-?[\d.]+)%")):
        v = g(pat)
        if v is None or abs(v - b[k]) > 0.005: err.append(f"{k} 解析为 {v}，数据是 {b[k]}")
    m = re.search(r"成交额约?([\d.]+)\s*(万亿|亿)元", text)
    to = num(m.group(1)) * (1e4 if m.group(2) == "万亿" else 1) if m else None
    if to is None or abs(to - data["turnover_yi"]) > 60: err.append(f"成交额解析为 {to} 亿，数据是 {data['turnover_yi']} 亿")

    def sectors(label):
        m = re.search(label + r"[^：:]*[：:](.+?)[。\n]", text)
        return [(re.sub(r"^\d+", "", a).strip(), num(c)) for a, c in re.findall(r"([^、，,（(]+)[（(](-?[\d.]+)%[）)]", m.group(1))] if m else []
    for label, key in (("涨幅前五", "top5"), ("跌幅前五", "bottom5")):
        got = sectors(label); exp = [(s["name"], s["chg"]) for s in data[key]]
        if got != exp: err.append(f"{label} 解析为 {got}，数据是 {exp}")
    m = re.search(r"\d+月\d+日[，,](.+?)。", text)
    if not m or not paras[1].startswith(data["md"] + "，"): err.append(f"第 1 段必须以「{data['md']}，」开头并写一句总述")
    if "【" in text or "】" in text: err.append("还有没替换的【占位符】")
    return err


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("txt"); ap.add_argument("--data", default="review_data.json")
    a = ap.parse_args()
    data = json.load(open(a.data, encoding="utf8"))
    paras = [l.strip() for l in open(a.txt, encoding="utf8").read().splitlines() if l.strip()]
    err = check(paras, data)
    if err:
        print("自检不通过，不要上传：\n- " + "\n- ".join(err)); sys.exit(1)
    y, mth, d = data["date"].split("-")
    out = f"{y}.{mth}.{d}.docx"
    build(paras, out)
    print(f"自检通过，已生成 {out}")


if __name__ == "__main__":
    main()
