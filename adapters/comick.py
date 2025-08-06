import re, json, base64, concurrent.futures, functools
from adapters.core import Adapter, SESSION

class Comick(Adapter):
    domains = ('comick.io',)
    RX_JSON = re.compile(r'<script id="__NEXT_DATA__" type="application/json">(.+?)</script>', re.S)
    META_URL = "http://127.0.0.1:9000/meta"

    @staticmethod
    def _key(s: str) -> str:
        if re.fullmatch(r"[A-Za-z0-9_.-]+", s):
            return s
        return base64.urlsafe_b64encode(s.encode()).decode().rstrip('=')

    
    @staticmethod
    def _fetch_chunks(img_key: str) -> dict:
        try:
            r = SESSION.get(f"{Comick.META_URL}?u={Comick._key(img_key)}", timeout=5)
            r.raise_for_status()
            return {"key": img_key, "chunks": r.json().get("chunks", 1)}
        except Exception as e:
            print("META fail", img_key, e)
            return {"key": img_key, "chunks": 1}

    
    def pages(self, url: str):
        html = SESSION.get(url, impersonate="chrome110").text
        m = self.RX_JSON.search(html)
        if not m:
            raise ValueError("__NEXT_DATA__ not found")

        data = json.loads(m.group(1))
        pp   = data['props']['pageProps']
        chap = pp['chapter']
        comic= chap['md_comics']
        base = "https://comick.io"

        
        img_keys = [img['b2key'] for img in chap['md_images'] if 'b2key' in img]

        with concurrent.futures.ThreadPoolExecutor(max_workers=16) as ex:
            img_list = list(ex.map(self._fetch_chunks, img_keys))

        
        ch_title = f"Ch. {chap.get('chap')} - {chap.get('title','')}".strip(" -")
        nxt = f"{base}{pp['next']['href']}" if pp.get('next') else None
        prv = f"{base}{pp['prev']['href']}" if pp.get('prev') else None
        slug = comic.get('slug')
        series_url   = f"{base}/comic/{slug}" if slug else None
        series_title = comic.get('title', 'Comic')

        cover_b2 = comic.get('md_covers',[{}])[0].get('b2key')
        cover_url = f"https://meo.comick.pictures/{cover_b2}" if cover_b2 else None

        chapter_list = []
        for c in pp.get("chapters", []):
            href = f"/comic/{slug}/{c['hid']}-chapter-{c['chap']}-{c['lang']}"
            chapter_list.append({"text": f"Chapter {c['chap']}", "url": f"{base}{href}"})

        return {
            "series_title": series_title,
            "series_url":   series_url,
            "chapter_title": ch_title,
            "image_urls":   img_list,
            "next_chapter_url": nxt,
            "prev_chapter_url": prv,
            "chapter_list": chapter_list,
            "current_chapter_url": url,
            "cover_url": cover_url
        }