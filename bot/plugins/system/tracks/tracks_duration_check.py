"""Startup check for track durations.

Runs once when the bot starts and removes tracks longer than the configured
maximum duration. Notifies users whose tracks were removed.
"""

import asyncio
import logging
from typing import Optional

from aiogram import Bot

from bot.integrations.spotify_client import SpotifyClient
from bot.ui import esc
from core.constants import DEFAULT_MAX_TRACK_DURATION_MS
from core.services import SettingsService, TracksService

_LOG = logging.getLogger("tracks_duration_check")

# Backward-compatible default: 4 minutes 30 seconds = 270000 ms.
MAX_TRACK_DURATION_MS = DEFAULT_MAX_TRACK_DURATION_MS


def _format_duration(ms: int) -> str:
    """Format milliseconds as MM:SS."""
    total_seconds = ms // 1000
    minutes = total_seconds // 60
    seconds = total_seconds % 60
    return f"{minutes}:{seconds:02d}"


async def _resolve_max_duration_ms(
    settings: Optional[SettingsService],
    max_duration_ms: Optional[int],
) -> int:
    if max_duration_ms is not None:
        return int(max_duration_ms)
    if settings is not None:
        try:
            return int(
                await asyncio.to_thread(
                    settings.get_max_track_duration_ms
                )
            )
        except Exception:
            _LOG.exception("Failed to read max track duration setting")
    return int(DEFAULT_MAX_TRACK_DURATION_MS)


async def run_tracks_duration_check_scheduler(
    bot: Bot,
    tracks_repo: TracksService,
    spotify: SpotifyClient,
    *,
    settings: Optional[SettingsService] = None,
    max_duration_ms: Optional[int] = None,
) -> None:
    """Run the duration check once at bot startup."""

    limit_ms = await _resolve_max_duration_ms(settings, max_duration_ms)
    _LOG.info(
        "Tracks duration startup check started (max_duration=%sms)",
        limit_ms,
    )
    try:
        await _check_track_durations(
            bot,
            tracks_repo,
            spotify,
            max_duration_ms=limit_ms,
        )
    except asyncio.CancelledError:
        raise
    except Exception as e:
        _LOG.warning("Tracks duration check error: %s", e)


async def _check_track_durations(
    bot: Bot,
    tracks_repo: TracksService,
    spotify: SpotifyClient,
    *,
    max_duration_ms: Optional[int] = None,
) -> None:
    """Single pass: check all tracks and remove those that are too long."""

    if not spotify.is_configured():
        _LOG.debug("Spotify not configured, skipping duration check")
        return

    limit_ms = int(max_duration_ms or DEFAULT_MAX_TRACK_DURATION_MS)

    try:
        all_tracks = await asyncio.to_thread(tracks_repo.list_all)
    except Exception as e:
        _LOG.warning("Failed to list tracks: %s", e)
        return

    if not all_tracks:
        _LOG.debug("No tracks in database")
        return

    _LOG.debug("Checking %d tracks for duration limits", len(all_tracks))

    removed_count = 0
    for track_record in all_tracks:
        try:
            track_id = int(track_record.id)
            spotify_id = track_record.spotify_id
            track_name = track_record.name or "Unknown"
            track_artist = track_record.artist or "Unknown"
            added_by = int(track_record.added_by)

            if not spotify_id or not track_id or not added_by:
                continue

            try:
                spotify_track = await asyncio.to_thread(
                    spotify.get_track, spotify_id
                )
            except Exception as e:
                _LOG.debug(
                    "Failed to get track info from Spotify for %s: %s",
                    spotify_id,
                    e,
                )
                continue

            duration_ms = spotify_track.duration_ms

            if duration_ms > limit_ms:
                _LOG.info(
                    "Track exceeds duration limit: %s - %s (%s, limit %s), user_id=%s",
                    track_artist,
                    track_name,
                    _format_duration(duration_ms),
                    _format_duration(limit_ms),
                    added_by,
                )

                try:
                    deleted = await asyncio.to_thread(
                        tracks_repo.delete_track_by_id,
                        track_id,
                        spotify_id,
                    )
                except Exception as e:
                    _LOG.warning(
                        "Failed to delete track id=%s: %s", track_id, e
                    )
                    continue
                if not deleted:
                    continue
                _LOG.info(
                    "Deleted track id=%s spotify_id=%s",
                    track_id,
                    spotify_id,
                )

                max_duration_str = _format_duration(limit_ms)
                track_duration_str = _format_duration(duration_ms)

                message_text = (
                    f"⚠️ <b>Трек удалён из списка</b>\n\n"
                    f"Ваш трек <b>{esc(track_artist)}</b> — "
                    f"<b>{esc(track_name)}</b> "
                    f"был удалён, так как его длительность ({track_duration_str}) "
                    f"превышает максимально допустимую ({max_duration_str}).\n\n"
                    f"Пожалуйста, замените его на другой трек с помощью команды /track."
                )

                try:
                    await bot.send_message(added_by, message_text)
                    _LOG.info(
                        "Notified user %s about removed track %s",
                        added_by,
                        spotify_id,
                    )
                except Exception as e:
                    _LOG.warning(
                        "Failed to notify user %s about removed track: %s",
                        added_by,
                        e,
                    )

                removed_count += 1

        except Exception as e:
            _LOG.warning("Error processing track %s: %s", track_record, e)
            continue

    if removed_count > 0:
        _LOG.info("Removed %d tracks exceeding duration limit", removed_count)
