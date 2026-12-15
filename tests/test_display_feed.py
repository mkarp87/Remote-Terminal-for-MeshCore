import time

import pytest

from app.repository import ChannelRepository, ContactRepository, MessageRepository

CHANNEL = "AA" * 16
CONTACT = "bb" * 32


async def _seed():
    now = int(time.time())
    await ChannelRepository.upsert(key=CHANNEL, name="#test", is_hashtag=True)
    await ContactRepository.upsert({"public_key": CONTACT, "name": "Unit 12", "type": 1})
    await MessageRepository.create(
        msg_type="CHAN",
        text="Unit 7: gate is open",
        conversation_key=CHANNEL,
        received_at=now - 60,
        sender_timestamp=now - 60,
        path="aabb",
        path_len=2,
        sender_name="Unit 7",
    )
    await MessageRepository.create(
        msg_type="PRIV",
        text="heading back",
        conversation_key=CONTACT,
        received_at=now - 30,
        sender_timestamp=now - 30,
        path="",
        path_len=0,
    )


@pytest.mark.asyncio
async def test_feed_shapes_messages(test_db, client):
    await _seed()
    response = await client.get("/api/display/feed?tz=UTC")
    assert response.status_code == 200
    feed = response.json()
    rows = [(m["channel"], m["sender"], m["text"], m["path"]) for m in feed["messages"]]
    assert rows == [
        ("#test", "Unit 7", "gate is open", "2 hops"),
        ("Direct", "Unit 12", "heading back", "direct"),
    ]
    assert feed["heard"] == ["Unit 12", "Unit 7"]
    assert {a["channel"]: a["count"] for a in feed["activity"]} == {"#test": 1, "Direct": 1}


@pytest.mark.asyncio
async def test_feed_can_hide_direct_messages(test_db, client):
    await _seed()
    feed = (await client.get("/api/display/feed?include_direct=false")).json()
    assert [m["channel"] for m in feed["messages"]] == ["#test"]
    assert "Unit 12" not in feed["heard"]


@pytest.mark.asyncio
async def test_feed_rejects_unknown_time_zone(test_db, client):
    response = await client.get("/api/display/feed?tz=Nowhere/City")
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_feed_counts_activity_over_the_chosen_window(test_db, client):
    now = int(time.time())
    for age_minutes in (5, 45, 300):
        await MessageRepository.create(
            msg_type="CHAN",
            text=f"Unit: {age_minutes}",
            received_at=now - age_minutes * 60,
            conversation_key="AB" * 16,
            sender_timestamp=now - age_minutes * 60,
        )

    default = (await client.get("/api/display/feed")).json()
    hour = (await client.get("/api/display/feed?window=60")).json()
    eight = (await client.get("/api/display/feed?window=480")).json()

    assert default["window_minutes"] == 15
    assert [a["count"] for a in default["activity"]] == [1]
    assert [a["count"] for a in hour["activity"]] == [2]
    assert [a["count"] for a in eight["activity"]] == [3]
