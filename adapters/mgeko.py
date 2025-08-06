import re, html, base64, concurrent.futures
from adapters.core import Adapter, SESSION


class Mgeko(Adapter):
    domains = ("mgeko.cc", "www.mgeko.cc")

    RX_CONTENT_BLOCK  = re.compile(r'<header class="chapter-header.*?>(.*?)<section class="recommends', re.S)
    RX_IMG_TAG        = re.compile(r'<img[^>]+src="([^"]+)"')
    RX_HEADER_INFO    = re.compile(r'<h1><a href="(?P<series_url>[^"]+)".*?>(?P<series_title>[^<]+)</a></h1><h2>(?P<chapter_title>[^<]+)</h2>', re.S)
    RX_NEXT           = re.compile(r'<a[^>]+class="\s*nextchap\s*" href="([^"]+)"')
    RX_PREV           = re.compile(r'<a[^>]+class="\s*prevchap\s*" href="([^"]+)"')
    RX_CHAPTER_LIST   = re.compile(r'<select name="cars".*?>(.*?)</select>', re.S)
    RX_CHAPTER_OPTION = re.compile(r'<option value="([^"]+)"[^>]*>([^<]+)</option>')
    RX_COVER          = re.compile(r'<meta property="og:image" content="([^"]+)"')

    META_URL = "http://127.0.0.1:9000/meta"

    

    @staticmethod
    def _safe_key(s: str) -> str:
        if re.fullmatch(r"[A-Za-z0-9_.-]+", s):
            return s
        return base64.urlsafe_b64encode(s.encode()).decode().rstrip("=")

    @staticmethod
    def _fetch_chunks(img_url: str) -> dict:
        try:
            r = SESSION.get(f"{Mgeko.META_URL}?u={Mgeko._safe_key(img_url)}", timeout=5)
            r.raise_for_status()
            return {"key": img_url, "chunks": r.json().get("chunks", 1)}
        except Exception as e:
            print("Mgeko /meta failed:", img_url, e)
            return {"key": img_url, "chunks": 1}

    
    def pages(self, url: str):
        text = SESSION.get(url, impersonate="chrome110").text

        
        m = self.RX_CONTENT_BLOCK.search(text)
        if not m:
            raise ValueError("main content block not found")
        content = m.group(1)
        raw_urls = self.RX_IMG_TAG.findall(content)
        raw_urls = [u for u in raw_urls if "mgekocdn.com" in u or "imgsrv4.com" in u]
        if not raw_urls:
            raise ValueError("no page images found")

        
        with concurrent.futures.ThreadPoolExecutor(max_workers=16) as ex:
            image_list = list(ex.map(self._fetch_chunks, raw_urls))

        
        base = "https://www.mgeko.cc"
        h = self.RX_HEADER_INFO.search(text)
        if h:
            series_title = html.unescape(h.group("series_title")).strip()
            chap_detail  = html.unescape(h.group("chapter_title")).strip()
            series_url   = f"{base}{h.group('series_url')}"
        else:
            series_title, chap_detail, series_url = "Mgeko Series", "Reader", None

        chapter_title = f"{series_title} - {chap_detail}"
        prev = self.RX_PREV.search(text)
        nxt  = self.RX_NEXT.search(text)
        prev_url = f"{base}{prev.group(1)}" if prev else None
        next_url = f"{base}{nxt.group(1)}"  if nxt  else None

        cover = self.RX_COVER.search(text)
        cover_url = cover.group(1) if cover else image_list[0]["key"]

        chapter_list = []
        lm = self.RX_CHAPTER_LIST.search(text)
        if lm:
            opts = lm.group(1)
            for slug, txt in self.RX_CHAPTER_OPTION.findall(opts):
                chapter_list.append({"text": html.unescape(txt).strip(), "url": f"{base}{slug}"})

        return {
            "series_title": series_title,
            "series_url":   series_url,
            "chapter_title": chapter_title,
            "image_urls":   image_list,
            "next_chapter_url": next_url,
            "prev_chapter_url": prev_url,
            "chapter_list": chapter_list,
            "current_chapter_url": url,
            "cover_url":    cover_url,
        }