<script lang="ts">
  import { onMount } from 'svelte';
  import HudStatus from '../lib/components/HudStatus.svelte';
  import PhotoLayer from '../lib/components/PhotoLayer.svelte';
  import SlotWinToast from '../lib/components/SlotWinToast.svelte';
  import SpotifyAuthPanel from '../lib/components/SpotifyAuthPanel.svelte';
  import TrackLayer from '../lib/components/TrackLayer.svelte';
  import { cleanBaseUrl, resolveUrl } from '../lib/utils';
  import { apiUrl, getUserName, headers } from '../lib/overlay/api';
  import { loadOverlayConfig } from '../lib/overlay/config';
  import { createPhotoDisplay, startPhotoPolling } from '../lib/overlay/photos';
  import { createSlotWinQueue, handleSlotWinMessage } from '../lib/overlay/slot_wins';
  import { createSpotifyController, type SpotifyController } from '../lib/overlay/spotify';
  import type { SlotWinNotification } from '../lib/overlay/types';
  import { wsConnect } from '../lib/overlay/ws';

  let status = $state('');
  let trackVisible = $state(false);
  let trackTitle = $state('Idle');
  let trackArtists = $state('');
  let trackAlbum = $state('');
  let trackRequestedBy = $state('');
  let trackCoverUrl = $state('');
  let trackRenderId = $state(0);

  let photoVisible = $state(false);
  let photoUrl = $state('');
  let photoCaption = $state('');
  let photoRenderId = $state(0);

  let spotifyAuthVisible = $state(false);
  let spotifyAuthMessage = $state('Spotify is not connected.');

  let toastVisible = $state(false);
  let toastNotification = $state<SlotWinNotification | null>(null);

  let spotifyController: SpotifyController | null = null;

  function authorizeSpotify() {
    spotifyController?.beginAuth();
  }

  onMount(() => {
    const cfg = loadOverlayConfig();
    const hdrs = () => headers(cfg);
    const setStatus = (text: string) => {
      status = text;
    };
    const originHttp = cleanBaseUrl(window.location.origin);

    const photoDisplay = createPhotoDisplay({
      onShow: (photo) => {
        photoUrl = photo.url;
        photoCaption = photo.caption;
        photoRenderId = photo.renderId;
        photoVisible = true;
      },
      onHide: () => {
        photoVisible = false;
      },
    });

    const slotQueue = createSlotWinQueue({
      onShow: (notification) => {
        toastNotification = notification;
        toastVisible = true;
        console.log('overlay: showing slot win notification', {
          winner: notification.winnerName,
          prize: notification.prizeTitle,
        });
      },
      onHide: () => {
        toastVisible = false;
      },
    });

    const trackUserCache = new Map<string, number>();

    const spotify = createSpotifyController({
      cfg,
      apiUrl,
      headers: hdrs,
      setStatus,
      onAuthPanel: (visible, message) => {
        spotifyAuthVisible = visible;
        if (message) spotifyAuthMessage = message;
      },
      getTrackRequester: (spotifyId) => trackUserCache.get(spotifyId),
      onTrack: (meta, requestedBy) => {
        console.log('overlay: renderTrack', {
          title: meta.title,
          artists: meta.artists,
          coverUrl: meta.coverUrl,
          requestedBy,
        });
        trackTitle = meta.title || 'Ожидание';
        trackArtists = meta.artists || '';
        trackAlbum = '';
        trackRequestedBy = requestedBy ? `Заказано: ${requestedBy}` : '';
        trackCoverUrl = meta.coverUrl || '';
        trackRenderId += 1;
      },
    });
    spotifyController = spotify;
    spotify.start();

    let lastPhotoId = 0;
    let lastStateVersion = 0;

    const ws = wsConnect(cfg, originHttp, {
      setStatus,
      onPhoto: (photo) => {
        if (photo.id > lastPhotoId) {
          lastPhotoId = photo.id;
          void getUserName(String(photo.added_by || ''), apiUrl, hdrs).then((by) => {
            photoDisplay.show(
              resolveUrl(originHttp, photo.url),
              `${photo.name}${by ? ` | by ${by}` : ''}`,
            );
          });
        }
      },
      onState: (msg) => {
        void (async () => {
          try {
            if (!msg || typeof msg !== 'object') return;
            const record = msg as Record<string, unknown>;

            if (record.type === 'slot_win') {
              console.log('overlay: received slot_win message via WS');
              const notification = await handleSlotWinMessage(msg, apiUrl, hdrs);
              if (notification) slotQueue.enqueue(notification);
              return;
            }

            if (record.type === 'state') {
              const version = typeof record.version === 'number' ? record.version : 0;
              if (version && version <= lastStateVersion) {
                return;
              }
              if (version) {
                lastStateVersion = version;
              }

              const playlist = Array.isArray(record.playlist) ? record.playlist : [];
              for (const rawTrack of playlist) {
                if (!rawTrack || typeof rawTrack !== 'object') continue;
                const track = rawTrack as Record<string, unknown>;
                if (track.spotify_id && track.added_by) {
                  trackUserCache.set(String(track.spotify_id), Number(track.added_by));
                }
              }

              trackVisible = record.playing === true;

              console.log('overlay: state from backend', {
                playing: record.playing,
                index: record.index,
                playlistLength: playlist.length,
                version,
              });
            }
          } catch (err) {
            console.error('overlay: state handler error', err);
          }
        })();
      },
    });

    const photoPolling = startPhotoPolling({
      cfg,
      apiUrl,
      headers: hdrs,
      originHttp,
      onPhoto: (url, caption) => photoDisplay.show(url, caption),
    });

    return () => {
      spotify.stop();
      spotifyController = null;
      ws.stop();
      photoPolling.stop();
      photoDisplay.stop();
      slotQueue.stop();
    };
  });
</script>

<div id="root" class="root">
  <div class="stage">
    <div class="bg" id="bg"></div>
    <PhotoLayer
      visible={photoVisible}
      url={photoUrl}
      caption={photoCaption}
      renderId={photoRenderId}
    />
    <TrackLayer
      visible={trackVisible}
      title={trackTitle}
      artists={trackArtists}
      album={trackAlbum}
      requestedBy={trackRequestedBy}
      coverUrl={trackCoverUrl}
      renderId={trackRenderId}
    />
    <HudStatus {status} />
  </div>
</div>

<SpotifyAuthPanel
  visible={spotifyAuthVisible}
  message={spotifyAuthMessage}
  onAuthorize={authorizeSpotify}
/>
<SlotWinToast visible={toastVisible} notification={toastNotification} />
