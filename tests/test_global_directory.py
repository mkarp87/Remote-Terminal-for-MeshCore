import hashlib
import hmac
import json
import time

import pytest
from Crypto.Cipher import AES

from app.repository import ChannelRepository, RawPacketRepository
from app.routers import channels as channels_router


def _group_text(name: str, sender: str, message: str, ts: int) -> bytes:
    """A flood GROUP_TEXT packet encrypted the way a hashtag channel would send it."""
    key = hashlib.sha256(name.encode()).digest()[:16]
    plain = ts.to_bytes(4, "little") + b"\x00" + f"{sender}: {message}".encode() + b"\x00"
    plain += bytes(-len(plain) % 16)
    cipher = AES.new(key, AES.MODE_ECB).encrypt(plain)
    mac = hmac.new(key + bytes(16), cipher, hashlib.sha256).digest()[:2]
    payload = bytes([hashlib.sha256(key).digest()[0]]) + mac + cipher
    return bytes([0x15, 0x00]) + payload


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(["#alpha", "#bravo", "#charlie"]))
    monkeypatch.setattr(channels_router, "CATALOG_PATH", path)
    return path


async def _store(name: str, sender: str, message: str, ts: int) -> None:
    await RawPacketRepository.create(_group_text(name, sender, message, ts), ts)


@pytest.mark.asyncio
async def test_scan_finds_the_channel_that_decrypts(test_db, client, catalog):
    now = int(time.time())
    await _store("#bravo", "Unit 7", "gate is open", now - 100)
    await _store("#bravo", "Unit 9", "copy", now - 50)
    await _store("#not-in-catalog", "Unit 1", "hello", now - 10)

    browse = (await client.get("/api/channels/global-directory")).json()
    assert {r["packets"] for r in browse["channels"]} == {0}

    scanned = (await client.get("/api/channels/global-directory?scan=true")).json()
    found = {r["name"]: r for r in scanned["channels"] if r["packets"]}
    assert list(found) == ["#bravo"]
    assert found["#bravo"]["packets"] == 2
    assert found["#bravo"]["last_heard"] == now - 50


@pytest.mark.asyncio
async def test_scan_skips_channels_already_added(test_db, client, catalog):
    now = int(time.time())
    await _store("#bravo", "Unit 7", "gate is open", now)
    key = hashlib.sha256(b"#bravo").digest()[:16].hex().upper()
    await ChannelRepository.upsert(key=key, name="#bravo", is_hashtag=True)

    scanned = (await client.get("/api/channels/global-directory?scan=true")).json()
    bravo = next(r for r in scanned["channels"] if r["name"] == "#bravo")
    assert bravo["added"] is True
    assert bravo["packets"] == 0


@pytest.mark.asyncio
async def test_try_a_name_not_in_the_catalog(test_db, client, catalog):
    now = int(time.time())
    await _store("#local-group", "Unit 3", "on my way", now - 5)

    hit = (await client.get("/api/channels/global-directory/try?name=local-group")).json()
    assert hit["name"] == "#local-group"
    assert hit["packets"] == 1
    assert hit["last_heard"] == now - 5
    assert hit["added"] is False

    miss = (await client.get("/api/channels/global-directory/try?name=%23other")).json()
    assert miss["packets"] == 0


@pytest.mark.asyncio
async def test_try_rejects_an_empty_name(test_db, client, catalog):
    assert (await client.get("/api/channels/global-directory/try?name=%23")).status_code == 400


@pytest.mark.asyncio
async def test_missing_catalog_is_a_clear_error(test_db, client, tmp_path, monkeypatch):
    monkeypatch.setattr(channels_router, "CATALOG_PATH", tmp_path / "nope.json")
    response = await client.get("/api/channels/global-directory")
    assert response.status_code == 503
