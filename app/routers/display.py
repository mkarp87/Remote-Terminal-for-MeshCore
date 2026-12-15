"""Read-only feed for wall displays (the MeshCore kiosk).

One request returns everything a screen draws, so a display never needs the
rest of the API. It only reads the database; it never touches the radio.
"""

import time
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.models import Message
from app.repository import (
    AppSettingsRepository,
    ChannelRepository,
    ContactRepository,
    MessageRepository,
)
from app.services.radio_runtime import radio_runtime as radio_manager

router = APIRouter(prefix="/display", tags=["display"])

DEFAULT_WINDOW_MINUTES = 15
# Upper bound on the rows read for the latest messages and recent senders.
SCAN_LIMIT = 500
# Upper bound on the rows counted for channel activity.
ACTIVITY_LIMIT = 20_000


class DisplayMessage(BaseModel):
    id: int
    time: str
    channel: str
    sender: str
    text: str
    path: str


class DisplayActivity(BaseModel):
    channel: str
    count: int


class DisplayFeed(BaseModel):
    time: str
    radio_connected: bool
    messages: list[DisplayMessage]
    activity: list[DisplayActivity]
    heard: list[str]
    window_minutes: int


def _path_label(message: Message) -> str:
    if message.outgoing:
        return "sent"
    if not message.paths:
        return ""
    first = message.paths[0]
    hops = first.path_len if first.path_len is not None else len(first.path) // 2
    if hops == 0:
        return "direct"
    return "1 hop" if hops == 1 else f"{hops} hops"


async def _sender_and_text(message: Message, names: dict[str, str]) -> tuple[str, str]:
    sender = message.sender_name
    text = message.text
    if message.type == "CHAN":
        # Channel text is stored as "Name: message".
        head, separator, rest = text.partition(": ")
        if separator and (sender is None or head == sender):
            sender, text = sender or head, rest
        return sender or ("Me" if message.outgoing else "Unknown"), text

    if message.outgoing:
        return "Me", text
    if sender:
        return sender, text
    key = message.conversation_key
    if key not in names:
        contact = await ContactRepository.get_by_key(key)
        names[key] = (contact.name if contact else None) or key[:8]
    return names[key], text


@router.get("/feed", response_model=DisplayFeed)
async def display_feed(
    limit: int = Query(default=12, ge=1, le=50),
    include_direct: bool = Query(default=True, description="Include direct messages"),
    tz: str | None = Query(default=None, description="IANA time zone, e.g. America/Chicago"),
    window: int = Query(
        default=DEFAULT_WINDOW_MINUTES,
        ge=1,
        le=24 * 60,
        description="Minutes of channel activity to count",
    ),
) -> DisplayFeed:
    """Latest messages, channel activity and recent senders for a display."""
    zone = None
    if tz:
        try:
            zone = ZoneInfo(tz)
        except (ZoneInfoNotFoundError, ValueError) as err:
            raise HTTPException(status_code=422, detail=f"Unknown time zone: {tz}") from err

    def clock(timestamp: float) -> str:
        return datetime.fromtimestamp(timestamp, zone).strftime("%H:%M")

    settings = await AppSettingsRepository.get()
    rows = await MessageRepository.get_all(
        limit=SCAN_LIMIT,
        msg_type=None if include_direct else "CHAN",
        blocked_keys=settings.blocked_keys or None,
        blocked_names=settings.blocked_names or None,
    )
    channels = {c.key.upper(): c.name for c in await ChannelRepository.get_all()}

    def channel_name(message: Message) -> str:
        if message.type != "CHAN":
            return "Direct"
        return channels.get(message.conversation_key.upper(), "Unknown channel")

    now = time.time()
    recent = await MessageRepository.get_all(
        limit=ACTIVITY_LIMIT,
        msg_type=None if include_direct else "CHAN",
        after=int(now) - window * 60,
        after_id=0,
        blocked_keys=settings.blocked_keys or None,
        blocked_names=settings.blocked_names or None,
    )
    counts: dict[str, int] = {}
    for message in recent:
        name = channel_name(message)
        counts[name] = counts.get(name, 0) + 1

    names: dict[str, str] = {}
    messages: list[DisplayMessage] = []
    heard: list[str] = []
    # Rows are newest first.
    for index, message in enumerate(rows):
        if index >= limit and len(heard) >= 5:
            break
        sender, text = await _sender_and_text(message, names)
        if not message.outgoing and sender not in heard and len(heard) < 5:
            heard.append(sender)
        if index < limit:
            messages.append(
                DisplayMessage(
                    id=message.id,
                    time=clock(message.received_at),
                    channel=channel_name(message),
                    sender=sender,
                    text=text,
                    path=_path_label(message),
                )
            )
    messages.reverse()

    return DisplayFeed(
        time=clock(now),
        radio_connected=radio_manager.is_connected,
        messages=messages,
        activity=[
            DisplayActivity(channel=name, count=count)
            for name, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        ],
        heard=heard,
        window_minutes=window,
    )
