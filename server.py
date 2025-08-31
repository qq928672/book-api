# server.py
from flask import Flask, request, jsonify
from flask_cors import CORS
import requests
from bs4 import BeautifulSoup
import re
import os
import json

app = Flask(__name__)
# 允許所有前端來源（本地開發、GitHub Pages 都可呼叫）
CORS(app, resources={r"/*": {"origins": "*"}})

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    )
}

# ---------- 小工具 ----------

def clean_author_name(s: str) -> str:
    """清理作者字串，去掉 [ 修改 ] 等雜訊與多餘符號"""
    if not s:
        return ""
    s = re.sub(r"\[.*?\]", "", s)   # 去掉 [ 修改 ] 之類
    s = s.replace("\xa0", " ")      # 非斷行空白
    s = s.strip(" \u3000,，、/／|")
    return s.strip()

def split_authors(s: str):
    """以常見分隔符拆多位作者並去重保序"""
    if not s:
        return []
    parts = re.split(r"[、,，/／|]+", s)
    out = []
    for p in parts:
        p = clean_author_name(p)
        if p:
            out.append(p)
    return list(dict.fromkeys(out))

def extract_isbn_from_text(text: str) -> str:
    """先抓 13 碼（978/979），抓不到再抓 10 碼"""
    if not text:
        return ""
    m13 = re.search(r"97[89][-\s]?\d[-\s]?\d{2,}[-\s]?\d{2,}[-\s]?\d", text)
    if m13:
        return re.sub(r"[^\dXx]", "", m13.group(0))
    m10 = re.search(r"\b\d{9}[\dXx]\b", text)
    if m10:
        return m10.group(0)
    return ""

# ---------- 作者解析：多策略 ----------

def authors_from_jsonld(soup: BeautifulSoup):
    names = []
    for tag in soup.find_all("script", {"type": "application/ld+json"}):
        try:
            data = json.loads(tag.string or "")
        except Exception:
            continue

        def collect(obj):
            if isinstance(obj, dict):
                a = obj.get("author")
                if a:
                    if isinstance(a, dict):
                        n = a.get("name")
                        if n: names.append(n)
                    elif isinstance(a, list):
                        for it in a:
                            if isinstance(it, dict) and it.get("name"):
                                names.append(it["name"])
                for v in obj.values():
                    collect(v)
            elif isinstance(obj, list):
                for it in obj:
                    collect(it)
        collect(data)

    names = [clean_author_name(n) for n in names if n]
    return list(dict.fromkeys(names))

def authors_from_og_description(soup: BeautifulSoup):
    """從 og:description 取『作者：xxx』，最乾淨也最穩定"""
    meta = soup.find("meta", {"property": "og:description"})
    if not meta or not meta.get("content"):
        return []
    desc = meta["content"]
    m = re.search(r"作者[：:]\s*([^，,。；;]+)", desc)
    if not m:
        return []
    return split_authors(m.group(1))

def authors_from_links(soup: BeautifulSoup):
    """從頁面作者連結取值（rel=go_author / adv_author）"""
    names = []
    links = soup.select('a[rel="go_author"]')
    names += [a.get_text(strip=True) for a in links if a.get_text(strip=True)]
    links2 = soup.select('a[href*="adv_author"]')
    names += [a.get_text(strip=True) for a in links2 if a.get_text(strip=True)]
    names = [clean_author_name(n) for n in names if n]
    return list(dict.fromkeys(names))

def extract_authors(soup: BeautifulSoup) -> str:
    """
    解析作者名稱（支援多位作者）
    優先順序：JSON-LD → og:description → 連結 → 純文字備援
    """
    names = authors_from_jsonld(soup)
    if not names:
        names = authors_from_og_description(soup)
    if not names:
        names = authors_from_links(soup)
    if not names:
        text = soup.get_text("\n", strip=True)
        m = re.search(r"作者[：:]\s*([^\n]+)", text)
        if m:
            names = split_authors(m.group(1))
    return ", ".join(names)

# ---------- 路由 ----------

@app.route("/")
def home():
    return "✅ Book API is running!"

@app.route("/book")
def get_book():
    url = request.args.get("url")
    if not url:
        return jsonify({"error": "請提供 ?url=博客來連結"}), 400

    try:
        r = requests.get(url, headers=HEADERS, timeout=15)
        r.raise_for_status()
        r.encoding = "utf-8"
    except Exception as e:
        return jsonify({"error": f"抓取失敗: {e}"}), 500

    soup = BeautifulSoup(r.text, "html.parser")

    # 書名：用 og:title
    title = ""
    tmeta = soup.find("meta", {"property": "og:title"})
    if tmeta and tmeta.get("content"):
        title = tmeta["content"].strip()

    # 封面：直接用 og:image（保留 im1 圖床網址）
    cover = ""
    cmeta = soup.find("meta", {"property": "og:image"})
    if cmeta and cmeta.get("content"):
        cover = cmeta["content"].strip()

    # 作者：多策略
    author = extract_authors(soup)

    # ISBN：先 og:description，再全文備援
    isbn = ""
    dmeta = soup.find("meta", {"property": "og:description"})
    if dmeta and dmeta.get("content"):
        isbn = extract_isbn_from_text(dmeta["content"])
    if not isbn:
        isbn = extract_isbn_from_text(soup.get_text("\n", strip=True))

    return jsonify({
        "title": title,
        "author": author,
        "cover": cover,
        "isbn": isbn
    })

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
