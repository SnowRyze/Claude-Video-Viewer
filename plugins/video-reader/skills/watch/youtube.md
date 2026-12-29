# YouTube videos

Use a browser tool: the built-in browser (`mcp__Claude_Browser__*`) or, if the user prefers it or the built-in one is missing, Claude in Chrome. With no browser tool, say YouTube links can't be read here and ask for a local file. Do not download the video.

## 1. Open the page

The pane can stay hidden; do not bring it forward unless the user wants to watch.

YouTube plays sound as soon as it opens, so open the link and run this setup in the same batch, with nothing in between:

```js
(() => {
  const video = () => document.querySelector('video');
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const ad = () => !!document.querySelector('.ad-showing');
  const mute = () => { document.getElementById('movie_player')?.mute?.(); if (video()) video().muted = true; };
  const hide = () => { document.getElementById('__frame')?.remove(); document.documentElement.style.overflow = ''; };
  mute();
  window.__watch = {
    hide,
    // Go to a moment and pause there. Never moves the player during an ad.
    async jump(seconds, quality) {
      hide(); mute();
      for (let i = 0; i < 30 && ad(); i++) await wait(500);
      if (ad()) return { ad: true };
      const v = video();
      if (quality) document.getElementById('movie_player')?.setPlaybackQualityRange?.(quality, quality);
      v.scrollIntoView({ block: 'center' });
      v.currentTime = seconds;
      await wait(quality ? 3500 : 1500);
      v.pause(); v.currentTime = seconds;  // a finished video restarts on the first jump
      await wait(1500);
      return { ad: ad(), time: v.currentTime, paused: v.paused, muted: v.muted, ready: v.readyState,
               duration: v.duration, size: [v.videoWidth, v.videoHeight] };
    },
    // Fill the page with the current frame, or a part of it. x, y, part are fractions:
    // show() is all of it; show(0.5, 0, 0.5) is the top right quarter.
    show(x = 0, y = 0, part = 1) {
      hide();
      if (ad()) return { ad: true };
      const v = video(), c = document.createElement('canvas');
      c.id = '__frame';
      c.width = v.videoWidth * part; c.height = v.videoHeight * part;
      c.style.cssText = 'position:fixed;left:0;top:0;width:100vw;height:100vh;object-fit:contain;background:#000;z-index:2147483647';
      c.getContext('2d').drawImage(v, v.videoWidth * x, v.videoHeight * y, c.width, c.height, 0, 0, c.width, c.height);
      document.body.append(c);
      document.documentElement.style.overflow = 'hidden';  // the scrollbar would cover the right edge
      return [c.width, c.height];
    },
  };
  return { muted: video()?.muted, ad: ad() };
})()
```

If `muted` is not true, wait a second and run it again. Run it again after every page load.

Decline optional cookies if asked. Dismiss offers such as YouTube Premium with "No thanks". If the page asks for a sign-in or a check that you are not a robot, stop and tell the user.

One or two ads may play first. Click Skip when the player offers it, or wait. While an ad is showing, the player's time and picture belong to the ad, not the video.

## 2. Read the transcript

Expand the description (the visible "more" or "...more" button under the title; the page also has hidden copies), click "Show transcript", and wait a few seconds. Then run this in the page:

```js
(() => {
  const panel = [...document.querySelectorAll('ytd-engagement-panel-section-list-renderer')]
    .filter(p => /transcript/i.test(p.getAttribute('target-id') || ''))
    .sort((a, b) => b.innerText.length - a.innerText.length)[0];
  const text = (panel ? panel.innerText : '')
    .replace(/\n(?:\d+ (?:hours?|minutes?|seconds?)(?:, )?)+(?=\n)/g, '')
    .replace(/\n\s*(\d+:\d\d(?::\d\d)?)\s*\n/g, '\n[$1] ');
  window.__transcript = text;
  return { length: text.length, lines: (text.match(/\n\[/g) || []).length, start: text.slice(0, 500) };
})()
```

Zero lines means the panel has not loaded or there are no captions. Wait and retry once. Otherwise read it all with `window.__transcript.slice(0, 20000)`, then `(20000, 40000)` and so on, one slice per call. Larger results get cut off.

### No transcript

If the expanded description has no "Show transcript" button, the video has no transcript. (Ignore the player's "captions unavailable" label: it can appear before captions load.) Then:

1. Read the description and chapters: `document.querySelector('ytd-watch-metadata #description')?.innerText`. They are the uploader's claims, so check them against the picture.
2. Look at a moment shortly after each chapter starts, or about 8 to 12 evenly spaced moments if there are no chapters. Then look closer, a few seconds apart, around whatever matters to the question.
3. Tell the user there was no transcript, so anything said aloud and not shown on screen is missing. Never guess at speech or describe how the audio sounds. If the speech is the point of the video, say plainly that the main content is missing, and offer to transcribe it if they have the video file.

## 3. Look at key moments

Choose moments from the transcript, chapters and the question: usually 3 to 8. For each, run `await window.__watch.jump(SECONDS)`, then take a screenshot. Several can go in one batch.

Use the screenshot only if `time` is the moment you asked for, `ad` is false and `ready` is 2 or more. If `ad` is true, deal with the ad and jump again.

### Detail mode

For interfaces, fonts, small text or anything unclear in the small player:

1. In the built-in browser, set the page size to 1280 x 720 with `resize_window`. (Screenshots are never wider than 1280, so larger does not help.)
2. `await window.__watch.jump(SECONDS, 'hd1080')`. Check `size`: it is the real quality. If it is lower, that may be the best the video has.
3. `window.__watch.show()`, then screenshot. The frame fills the page and captions no longer cover it.
4. Still too small? `window.__watch.show(x, y, 0.5)` shows a quarter of the frame at full resolution.
5. When finished, run `window.__watch.hide()` and set the page size back with preset "desktop".

Describe a font's style and suggest likely matches; do not claim an exact font. Colors and measurements are estimates, because the video is compressed.

An all-grey screenshot was hidden by the browser for privacy. Wait and try again. If it stays hidden, tell the user; do not extract the picture another way.

## 4. Answer

- Captions are often automatic: names, numbers and technical words can be wrong. Check important ones against the picture or the page.
- Summarize in your own words. Do not reproduce the transcript; quote at most one short phrase.
- Say which moments you looked at. Say what came from captions or the description instead.
