# Claude-Video-Viewer

`video-reader` is a Claude Code plugin that lets Claude look at videos. Claude can't play a video, so the plugin turns it into timestamped still frames and, where possible, a transcript.

## What it reads

| Source | How | Needs |
|---|---|---|
| YouTube links | In the browser pane of the Claude desktop app, muted. No video file is saved. | The Claude desktop app |
| Video files (.mp4, .mov, .mkv, .webm, .avi) | A local Python script | Python 3.10 or later |
| Direct links to a video file | Streamed by the same script. Claude asks before any download. | Python 3.10 or later |

Other pages with a player, such as Vimeo, are not supported.

## Install

In Claude Code:

```
/plugin marketplace add SnowRyze/Claude-Video-Viewer
/plugin install video-reader@video-reader
```

The first time you use a file or a direct link, Claude asks before downloading the Python packages it needs (a few hundred MB, into `~/.claude/video-reader`). The first speech recognition also downloads a model of about 150 MB. YouTube links need no setup.

## Use

Give Claude a video and a question:

```
/video-reader:watch C:\clips\bug.mp4 what happens right before the error?
```

You can also just paste a YouTube link and ask about it.

## Limits

- Claude sees samples, not every frame, so something brief can be missed. Ask it to look closely at a time range when that matters.
- Transcripts cover speech only, and can contain mistakes.
- Each sheet of frames is a large image and uses tokens. Shorter time ranges cost less.
- For local files, frames and speech are processed on your computer. The frames and transcript Claude reads become part of your conversation with Claude.

## License

[MIT](LICENSE)
