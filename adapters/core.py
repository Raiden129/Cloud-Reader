import importlib, pkgutil
from typing import List
from curl_cffi import requests


class Adapter:
    domains: tuple[str, ...]
    def pages(self, chap_url:str) -> List[str]:
        raise NotImplementedError



SESSION = requests.Session()


def _discover() -> list[Adapter]:
    ads = []
    for m in pkgutil.iter_modules(['adapters']):
        if m.name in ('__init__', 'core'):
            continue
        mod = importlib.import_module(f'adapters.{m.name}')
        for cls in vars(mod).values():
            if isinstance(cls, type) and issubclass(cls, Adapter) and cls is not Adapter:
                ads.append(cls())
    return ads

ALL_ADAPTERS = _discover()


def pick_adapter(url:str) -> Adapter:
    host = url.split('/')[2].lower()
    for ad in ALL_ADAPTERS:
        if any(host.endswith(d) for d in ad.domains):
            return ad
    raise ValueError('site not supported')