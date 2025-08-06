import re, html, json, base64, concurrent.futures
from adapters.core import Adapter, SESSION


class Batoto(Adapter):
    domains = ("bato.to",)

    RX_IMAGES       = re.compile(r'const\s+imgHttps\s*=\s*(\[[^\]]+\])', re.S)
    RX_PREV         = re.compile(r'<a class="btn btn-outline-primary" href="(/chapter/\d+)">.*?Prev', re.S)
    RX_NEXT         = re.compile(r'<a class="btn btn-outline-primary" href="(/chapter/\d+)">.*?Next', re.S)
    RX_TITLE        = re.compile(r'<h3 class="nav-title">\s*<a href="(/series/\d+)">([^<]+)</a>', re.S)
    RX_CHAPTER_LIST = re.compile(r'<option value="(\d+)">([^<]+)</option>')
    RX_COVER_OG     = re.compile(r'<meta property="og:image" content="([^"]+)"')

    META_URL = "http://127.0.0.1:9000/meta"

    

    @staticmethod
    def _safe_key(s: str) -> str:
        if re.fullmatch(r"[A-Za-z0-9_.-]+", s):
            return s
        return base64.urlsafe_b64encode(s.encode()).decode().rstrip("=")

    @staticmethod
    def _fetch_chunks(img_url: str) -> dict:
        try:
            r = SESSION.get(f"{Batoto.META_URL}?u={Batoto._safe_key(img_url)}", timeout=5)
            r.raise_for_status()
            return {"key": img_url, "chunks": r.json().get("chunks", 1)}
        except Exception as e:
            print("Batoto /meta failed:", img_url, e)
            return {"key": img_url, "chunks": 1}

    

    def pages(self, url: str):
        text = SESSION.get(url, impersonate="chrome110").text

        m = self.RX_IMAGES.search(text)
        if not m:
            raise ValueError("Could not find imgHttps variable (layout change?)")
        image_urls = json.loads(m.group(1))
        if not image_urls:
            raise ValueError("Image list is empty")

        
        with concurrent.futures.ThreadPoolExecutor(max_workers=16) as ex:
            final_image_list = list(ex.map(self._fetch_chunks, image_urls))

        
        title_m = self.RX_TITLE.search(text)
        series_title = "Bato.to Series"
        series_url_slug = None
        if title_m:
            series_url_slug, series_title = title_m.group(1), html.unescape(title_m.group(2)).strip()

        cur_id = re.search(r"/chapter/(\d+)", url)
        cur_id = cur_id.group(1) if cur_id else ""

        chapter_title = "Chapter"
        for chap_id, chap_txt in self.RX_CHAPTER_LIST.findall(text):
            if chap_id == cur_id:
                chapter_title = html.unescape(chap_txt).strip()
                break

        base = "https://bato.to"
        prev = self.RX_PREV.search(text)
        nxt  = self.RX_NEXT.search(text)
        prev_url = f"{base}{prev.group(1)}" if prev else None
        next_url = f"{base}{nxt.group(1)}"  if nxt  else None
        series_url = f"{base}{series_url_slug}" if series_url_slug else None

        cover = self.RX_COVER_OG.search(text)
        cover_url = cover.group(1) if cover else (image_urls[0] if image_urls else None)

        chapter_list = [
            {"text": html.unescape(t).strip(), "url": f"{base}/chapter/{cid}"}
            for cid, t in self.RX_CHAPTER_LIST.findall(text)
        ]

        return {
            "series_title":  series_title,
            "series_url":    series_url,
            "chapter_title": chapter_title,
            "image_urls":    final_image_list,
            "next_chapter_url": next_url,
            "prev_chapter_url": prev_url,
            "chapter_list":  chapter_list,
            "current_chapter_url": url,
            "cover_url":     cover_url,
        }