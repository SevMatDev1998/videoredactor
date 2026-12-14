# Reel maker: photo + voice + burned-in captions

## Intent

The user makes Instagram Reels from short English clips by different authors. Instead of showing
the original video, the reel shows a photo of the speaker, plays the clip's audio, and shows
animated captions on top. Runs locally for the foreseeable future.

## Goals

- New page (tab "Ролик"): upload one short video and one image, press a button, download an mp4.
- Output: 1080x1920 vertical H.264/AAC mp4, ready for Instagram Reels.
- Audio: the clip's own audio track, untouched.
- Picture: the uploaded photo, fitted inside the frame without cropping; the empty area is filled
  with a blurred, darkened copy of the same photo.
- Captions: English, burned into the picture, Reels style: bold sans-serif, 2-4 words per line,
  the word being spoken is highlighted, placed in the lower-middle part of the frame, inside the
  Instagram safe zone (clear of the bottom UI and the right-hand buttons).

## Non-goals

- Picking the good moments automatically: the user brings an already trimmed clip.
- Armenian, Russian, translation, speaker diarization for this feature.
- Server deployment concerns (GPU, storage cleanup policies beyond deleting temp files).

## Approaches

1. Render on the backend with ffmpeg (chosen). Whisper word timestamps become an ASS subtitle
   file with per-word highlight; ffmpeg composes still image + audio + subtitles. Fast because the
   picture is static; full control over font and style; same result everywhere.
2. Render in the browser (mediabunny + canvas). Offloads the server but needs hand-written text
   layout, highlight animation and encoding; slower, unreliable on phones. Rejected.

Caption rendering options inside approach 1:

- ASS subtitles via libass (chosen): standard karaoke format, word highlight is a few tags,
  needs an ffmpeg built with libass. The installed Homebrew `ffmpeg` 9.1 has no libass and no
  drawtext; `ffmpeg-full` (keg-only, same version) has it. The Docker image's Debian ffmpeg has it.
- Pre-rendered PNG per caption state with Pillow, overlaid by ffmpeg: works with the slim ffmpeg
  but more code and many overlay inputs. Fallback only.

## Decided

- Engine: faster-whisper `turbo`, language forced to `en`, word timestamps (already in place).
- A separate job kind in the existing job queue: same progress polling, same upload limits.
- The rendering ffmpeg binary is configurable (`VT_FFMPEG_RENDER`), defaulting to `ffmpeg`.

## Left to the builder

- Exact font size, colors and highlight color (tune by eye on a phone).
- How words are grouped into lines (by count, pauses and punctuation).

## Addendum: clip from a long video (2026-12-13)

The user asked for a second page: upload a long video, give start and end in seconds, the service
cuts that piece and burns the captions onto the video itself (not onto a photo).

- New tab "Отрывок". The video plays locally in the browser so the user can find the moment and
  set start and end from the current playback position, or type them (`75`, `1:15`, `1:01:15.5`).
- Backend: `POST /api/clips` with `video`, `start`, `end` (seconds). A job of kind `clip` stores
  `clip_start` and `clip_end`. The piece must be at most 180 s (the Reels limit); otherwise 422.
- Worker: extract only the chosen piece of audio, transcribe it in English, then one ffmpeg pass
  cuts the same piece, fits it into 1080x1920 and burns the captions.
- Framing (the user left it to us): the whole video in the middle, the empty area filled with a
  blurred, darkened copy of the same video, nothing cropped. Same look as the photo reel. Cropping
  to fill the screen is the alternative if this looks too small.
- The photo page stays as it is.
