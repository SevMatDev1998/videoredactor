export function seek(media: HTMLMediaElement, seconds: number) {
  media.currentTime = seconds
}

export function holdAt(media: HTMLMediaElement, seconds: number) {
  media.pause()
  seek(media, seconds)
}
