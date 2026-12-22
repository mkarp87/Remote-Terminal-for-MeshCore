#!/usr/bin/env python3
"""Refresh RemoteTerm's global channel catalog.

Sources:
  * the public GitHub list (always)
  * MeshMapper's Channels API, when MESHMAPPER_API_KEY is set (see the .env.example)

If one source fails, the other still updates the catalog; names already in the
catalog are kept, so a bad day never shrinks it.
"""

import gzip
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

GITHUB_URL = (
    "https://raw.githubusercontent.com/marcelverdult/meshcore-channels/main/channels-unique.json"
)
TARGET = Path(
    os.environ.get("CATALOG_PATH")
    or "/home/karpsadmin/Remote-Terminal-for-MeshCore/data/global-channel-catalog.json"
)
STATE = TARGET.with_name("meshmapper-state.json")
LIMIT = 10 * 1024 * 1024

MM_BASE = (os.environ.get("MESHMAPPER_BASE") or "https://meshmapper.net").rstrip("/")
MM_KEY = os.environ.get("MESHMAPPER_API_KEY", "").strip()
MM_COUNTRIES = os.environ.get("MESHMAPPER_COUNTRIES", "ALL").strip()
MM_DAILY_LIMIT = int(os.environ.get("MESHMAPPER_DAILY_LIMIT") or 900)  # the key allows 1000 a day
MM_PACE = float(os.environ.get("MESHMAPPER_PACE") or 2.2)  # the key allows 30 a minute
MM_REDISCOVER_SECONDS = 7 * 24 * 3600

ALL_COUNTRIES = [
    "AD",
    "AE",
    "AF",
    "AG",
    "AI",
    "AL",
    "AM",
    "AO",
    "AQ",
    "AR",
    "AS",
    "AT",
    "AU",
    "AW",
    "AX",
    "AZ",
    "BA",
    "BB",
    "BD",
    "BE",
    "BF",
    "BG",
    "BH",
    "BI",
    "BJ",
    "BL",
    "BM",
    "BN",
    "BO",
    "BQ",
    "BR",
    "BS",
    "BT",
    "BV",
    "BW",
    "BY",
    "BZ",
    "CA",
    "CC",
    "CD",
    "CF",
    "CG",
    "CH",
    "CI",
    "CK",
    "CL",
    "CM",
    "CN",
    "CO",
    "CR",
    "CU",
    "CV",
    "CW",
    "CX",
    "CY",
    "CZ",
    "DE",
    "DJ",
    "DK",
    "DM",
    "DO",
    "DZ",
    "EC",
    "EE",
    "EG",
    "EH",
    "ER",
    "ES",
    "ET",
    "FI",
    "FJ",
    "FK",
    "FM",
    "FO",
    "FR",
    "GA",
    "GB",
    "GD",
    "GE",
    "GF",
    "GG",
    "GH",
    "GI",
    "GL",
    "GM",
    "GN",
    "GP",
    "GQ",
    "GR",
    "GS",
    "GT",
    "GU",
    "GW",
    "GY",
    "HK",
    "HM",
    "HN",
    "HR",
    "HT",
    "HU",
    "ID",
    "IE",
    "IL",
    "IM",
    "IN",
    "IO",
    "IQ",
    "IR",
    "IS",
    "IT",
    "JE",
    "JM",
    "JO",
    "JP",
    "KE",
    "KG",
    "KH",
    "KI",
    "KM",
    "KN",
    "KP",
    "KR",
    "KW",
    "KY",
    "KZ",
    "LA",
    "LB",
    "LC",
    "LI",
    "LK",
    "LR",
    "LS",
    "LT",
    "LU",
    "LV",
    "LY",
    "MA",
    "MC",
    "MD",
    "ME",
    "MF",
    "MG",
    "MH",
    "MK",
    "ML",
    "MM",
    "MN",
    "MO",
    "MP",
    "MQ",
    "MR",
    "MS",
    "MT",
    "MU",
    "MV",
    "MW",
    "MX",
    "MY",
    "MZ",
    "NA",
    "NC",
    "NE",
    "NF",
    "NG",
    "NI",
    "NL",
    "NO",
    "NP",
    "NR",
    "NU",
    "NZ",
    "OM",
    "PA",
    "PE",
    "PF",
    "PG",
    "PH",
    "PK",
    "PL",
    "PM",
    "PN",
    "PR",
    "PS",
    "PT",
    "PW",
    "PY",
    "QA",
    "RE",
    "RO",
    "RS",
    "RU",
    "RW",
    "SA",
    "SB",
    "SC",
    "SD",
    "SE",
    "SG",
    "SH",
    "SI",
    "SJ",
    "SK",
    "SL",
    "SM",
    "SN",
    "SO",
    "SR",
    "SS",
    "ST",
    "SV",
    "SX",
    "SY",
    "SZ",
    "TC",
    "TD",
    "TF",
    "TG",
    "TH",
    "TJ",
    "TK",
    "TL",
    "TM",
    "TN",
    "TO",
    "TR",
    "TT",
    "TV",
    "TW",
    "TZ",
    "UA",
    "UG",
    "UM",
    "US",
    "UY",
    "UZ",
    "VA",
    "VC",
    "VE",
    "VG",
    "VI",
    "VN",
    "VU",
    "WF",
    "WS",
    "YE",
    "YT",
    "ZA",
    "ZM",
    "ZW",
]


class Skip(Exception):
    """This one request cannot be used; carry on with the next."""


class Stop(Exception):
    """MeshMapper cannot be used for the rest of this run."""


# ---------------------------------------------------------------- helpers


def clean_names(raw_names):
    out = set()
    for name in raw_names:
        if not isinstance(name, str):
            continue
        name = name.strip().lower()
        if (
            name.startswith("#")
            and 1 < len(name) <= 64
            and not any(c.isspace() or ord(c) < 32 for c in name)
        ):
            out.add(name)
    return out


def read_catalog():
    try:
        data = json.loads(TARGET.read_text(encoding="utf-8"))
        return clean_names(data) if isinstance(data, list) else set()
    except (OSError, ValueError):
        return set()


def write_atomic(path, text, mode=0o644):
    temp = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as f:
            temp = Path(f.name)
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        temp.chmod(mode)
        os.replace(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


# ------------------------------------------------------------ GitHub list


def github_names():
    with urlopen(GITHUB_URL, timeout=30) as response:
        payload = response.read(LIMIT + 1)
    if len(payload) > LIMIT:
        raise ValueError("Download exceeds size limit")
    raw = json.loads(payload)
    if not isinstance(raw, dict) or not isinstance(raw.get("channels"), list):
        raise ValueError("Unexpected catalog structure")
    names = clean_names(e.get("channel") for e in raw["channels"] if isinstance(e, dict))
    if not 1 <= len(names) <= 50000:
        raise ValueError("Unexpected catalog size")
    return names


# -------------------------------------------------------------- MeshMapper


class MeshMapper:
    def __init__(self, key):
        self.key = key
        self.requests = 0
        base = urlsplit(MM_BASE)
        self.scheme, self.host = base.scheme, base.hostname

    def allowed(self, url):
        """Only ever send the key to MeshMapper's own sites."""
        parts = urlsplit(url)
        host = parts.hostname or ""
        return parts.scheme == self.scheme and (host == self.host or host.endswith("." + self.host))

    def get(self, url):
        if not self.allowed(url):
            raise Skip(f"refusing to send the key to {urlsplit(url).hostname}")
        if self.requests >= MM_DAILY_LIMIT:
            raise Stop("daily request budget reached")
        self.requests += 1
        time.sleep(MM_PACE)
        request = Request(
            url,
            headers={
                "X-API-Key": self.key,
                "Accept-Encoding": "gzip",
                "User-Agent": "remoteterm-catalog-refresh",
            },
        )
        try:
            with urlopen(request, timeout=30) as response:
                body = response.read(LIMIT + 1)
                if response.headers.get("Content-Encoding") == "gzip":
                    body = gzip.decompress(body)
        except HTTPError as exc:
            self.fail(exc)
        except (URLError, OSError) as exc:
            raise Skip(f"{urlsplit(url).hostname}: {exc}") from exc
        if len(body) > LIMIT:
            raise Skip("response too large")
        try:
            return json.loads(body)
        except ValueError as exc:
            raise Skip("not valid JSON") from exc

    @staticmethod
    def fail(exc):
        try:
            raw = exc.read(4096).decode("utf-8", "replace")
        except (AttributeError, OSError):
            raw = ""
        code = detail = ""
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        if isinstance(data, dict):
            code = str(data.get("error") or data.get("code") or "")
            detail = str(data.get("message") or data.get("detail") or "")
        elif raw.strip():
            detail = " ".join(raw.split())[:120]
        label = " ".join(p for p in (f"HTTP {exc.code}", code, detail[:120]) if p)
        if exc.code == 401 or code in ("api_not_allowed", "wrong_key_type", "ip_not_allowed"):
            raise Stop(
                f"{label}: check the key, its permissions, and (GLOBAL keys) the registered address"
            )
        if code in ("key_rate_limited", "auth_unavailable") or exc.code == 429:
            raise Stop(
                f"{label}: try again later (Retry-After {exc.headers.get('Retry-After', '?')} s)"
            )
        raise Skip(label)

    def countries(self):
        if MM_COUNTRIES.upper() == "ALL":
            return ALL_COUNTRIES
        return [c.strip().upper() for c in MM_COUNTRIES.split(",") if len(c.strip()) == 2]

    def discover(self):
        """The region and group sites this key can read: [{'url', 'fallback': [urls]}]."""
        sites = {}
        for country in self.countries():
            try:
                data = self.get(f"{MM_BASE}/get_zones.php?country={country}")
            except Skip:
                continue
            zones = [
                z
                for z in data.get("zones") or []
                if isinstance(z, dict) and isinstance(z.get("url"), str)
            ]
            groups = {g.get("code"): g for g in data.get("groups") or [] if isinstance(g, dict)}
            for zone in zones:
                group = groups.get(zone.get("group"))
                if group and isinstance(group.get("url"), str):
                    site = sites.setdefault(group["url"], {"url": group["url"], "fallback": []})
                    if zone["url"] not in site["fallback"]:
                        site["fallback"].append(zone["url"])
                else:
                    sites.setdefault(zone["url"], {"url": zone["url"], "fallback": []})
        return list(sites.values())

    def channels(self, site):
        """Channel names for one site; a group that is not fully readable falls back to its members."""
        for url in [site["url"]] + site["fallback"]:
            try:
                data = self.get(url.rstrip("/") + "/get_channels.php")
            except Skip as exc:
                print(f"  skipped {urlsplit(url).hostname}: {exc}")
                continue
            names = clean_names(
                c.get("name") for c in data.get("channels") or [] if isinstance(c, dict)
            )
            if url == site["url"]:
                return names
            site.setdefault("_partial", set()).update(names)
        return site.get("_partial", set())


def load_state():
    try:
        state = json.loads(STATE.read_text(encoding="utf-8"))
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def meshmapper_names():
    """All channel names MeshMapper knows for this key, keeping old data for sites that fail."""
    mm = MeshMapper(MM_KEY)
    state = load_state()
    cached = state.get("channels") if isinstance(state.get("channels"), dict) else {}
    sites = state.get("sites") if isinstance(state.get("sites"), list) else []
    fresh = (
        sites
        and state.get("countries") == MM_COUNTRIES
        and time.time() - state.get("discovered_at", 0) < MM_REDISCOVER_SECONDS
    )
    stopped = None
    try:
        if not fresh:
            print("MeshMapper: looking up regions")
            found = mm.discover()
            if found:
                sites = found
                state["discovered_at"] = int(time.time())
                state["countries"] = MM_COUNTRIES
            elif not sites:
                raise Stop("this key lists no regions; check MESHMAPPER_COUNTRIES and the key type")
        for site in sites:
            names = mm.channels(site)
            if names:
                cached[site["url"]] = sorted(names)
    except Stop as exc:
        stopped = str(exc)
        print(f"MeshMapper stopped early: {exc}")
    state["sites"] = [{"url": s["url"], "fallback": s.get("fallback", [])} for s in sites]
    state["channels"] = {u: n for u, n in cached.items() if u in {s["url"] for s in sites}}
    write_atomic(STATE, json.dumps(state, ensure_ascii=False) + "\n")
    names = set()
    for listed in state["channels"].values():
        names |= clean_names(listed)
    print(
        f"MeshMapper: {len(names)} channels from {len(state['channels'])} of {len(sites)} sites, {mm.requests} requests"
    )
    if stopped and not names:
        raise RuntimeError(stopped)
    return names


# -------------------------------------------------------------------- main


def main():
    names = set()
    problems = []
    try:
        names |= github_names()
    except (ValueError, OSError) as exc:
        problems.append(f"GitHub list: {exc}")
    if MM_KEY:
        try:
            names |= meshmapper_names()
        except (RuntimeError, ValueError, OSError) as exc:
            problems.append(f"MeshMapper: {exc}")
    else:
        print("MeshMapper: no MESHMAPPER_API_KEY set, skipped")
    if not names:
        raise SystemExit("; ".join(problems) or "nothing downloaded")
    names |= read_catalog()  # never shrink because one source failed today
    if not 1 <= len(names) <= 50000:
        raise SystemExit("Unexpected catalog size")
    write_atomic(TARGET, json.dumps(sorted(names), ensure_ascii=False) + "\n")
    print(f"Updated catalog: {len(names)} channels")
    for problem in problems:
        print(f"Warning: {problem}", file=sys.stderr)


if __name__ == "__main__":
    main()
