//
// app/static/js/platforms.js
// Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
// SPDX-License-Identifier: MPL-2.0
//

// Generated from app/utils/platform_registry.py. Do not edit; regenerate with:
// python -m app.utils.platform_registry > app/static/js/platforms.js
export const PLATFORMS = Object.freeze([
    {
        "id": "youtube",
        "name": "YouTube",
        "pillLabel": "YT",
        "mediaTypes": [
            "video",
            "audio"
        ],
        "hosts": [
            "m.youtube.com",
            "music.youtube.com",
            "www.youtu.be",
            "www.youtube.com",
            "youtu.be",
            "youtube.com"
        ],
        "hostSuffixes": [],
        "cookies": {
            "siteUrl": "https://www.youtube.com",
            "pasteExample": "curl 'https://www.youtube.com/' -H 'cookie: SID=…; __Secure-3PSID=…'"
        }
    },
    {
        "id": "tiktok",
        "name": "TikTok",
        "pillLabel": "TikTok",
        "mediaTypes": [
            "video",
            "audio"
        ],
        "hosts": [
            "tiktok.com"
        ],
        "hostSuffixes": [
            ".tiktok.com"
        ],
        "cookies": {
            "siteUrl": "https://www.tiktok.com",
            "pasteExample": "curl 'https://www.tiktok.com/' -H 'cookie: sessionid=…; tt_csrf_token=…'"
        }
    },
    {
        "id": "instagram",
        "name": "Instagram",
        "pillLabel": "Insta",
        "mediaTypes": [
            "video",
            "audio"
        ],
        "hosts": [
            "instagr.am",
            "instagram.com",
            "www.instagr.am"
        ],
        "hostSuffixes": [
            ".instagram.com"
        ],
        "cookies": {
            "siteUrl": "https://www.instagram.com",
            "pasteExample": "curl 'https://www.instagram.com/' -H 'cookie: sessionid=…; csrftoken=…'"
        }
    },
    {
        "id": "facebook",
        "name": "Facebook",
        "pillLabel": "FB",
        "mediaTypes": [
            "video",
            "audio"
        ],
        "hosts": [
            "facebook.com",
            "fb.gg",
            "fb.watch",
            "www.fb.gg",
            "www.fb.watch"
        ],
        "hostSuffixes": [
            ".facebook.com"
        ],
        "cookies": {
            "siteUrl": "https://www.facebook.com",
            "pasteExample": "curl 'https://www.facebook.com/' -H 'cookie: c_user=…; xs=…'"
        }
    },
    {
        "id": "soundcloud",
        "name": "SoundCloud",
        "pillLabel": "SC",
        "mediaTypes": [
            "audio"
        ],
        "hosts": [
            "m.soundcloud.com",
            "on.soundcloud.com",
            "soundcloud.com",
            "www.soundcloud.com"
        ],
        "hostSuffixes": [],
        "cookies": null
    },
    {
        "id": "mixcloud",
        "name": "Mixcloud",
        "pillLabel": "MC",
        "mediaTypes": [
            "audio"
        ],
        "hosts": [
            "m.mixcloud.com",
            "mixcloud.com",
            "www.mixcloud.com"
        ],
        "hostSuffixes": [],
        "cookies": null
    },
    {
        "id": "bandcamp",
        "name": "Bandcamp",
        "pillLabel": "BC",
        "mediaTypes": [
            "audio"
        ],
        "hosts": [],
        "hostSuffixes": [
            ".bandcamp.com"
        ],
        "cookies": null
    },
    {
        "id": "applepodcasts",
        "name": "Apple Podcasts",
        "pillLabel": "AP",
        "mediaTypes": [
            "audio"
        ],
        "hosts": [
            "podcasts.apple.com"
        ],
        "hostSuffixes": [],
        "cookies": null
    },
    {
        "id": "vimeo",
        "name": "Vimeo",
        "pillLabel": "VM",
        "mediaTypes": [
            "video",
            "audio"
        ],
        "hosts": [
            "player.vimeo.com",
            "vimeo.com",
            "www.vimeo.com"
        ],
        "hostSuffixes": [],
        "cookies": null
    },
    {
        "id": "dailymotion",
        "name": "Dailymotion",
        "pillLabel": "DM",
        "mediaTypes": [
            "video",
            "audio"
        ],
        "hosts": [
            "dai.ly",
            "dailymotion.com",
            "www.dailymotion.com"
        ],
        "hostSuffixes": [],
        "cookies": null
    },
    {
        "id": "reddit",
        "name": "Reddit",
        "pillLabel": "RD",
        "mediaTypes": [
            "video",
            "audio"
        ],
        "hosts": [
            "old.reddit.com",
            "redd.it",
            "reddit.com",
            "v.redd.it",
            "www.reddit.com"
        ],
        "hostSuffixes": [],
        "cookies": null
    },
    {
        "id": "twitter",
        "name": "X",
        "pillLabel": "X",
        "mediaTypes": [
            "video",
            "audio"
        ],
        "hosts": [
            "mobile.twitter.com",
            "twitter.com",
            "www.twitter.com",
            "www.x.com",
            "x.com"
        ],
        "hostSuffixes": [],
        "cookies": null
    },
    {
        "id": "twitch",
        "name": "Twitch",
        "pillLabel": "TW",
        "mediaTypes": [
            "video",
            "audio"
        ],
        "hosts": [
            "clips.twitch.tv",
            "m.twitch.tv",
            "twitch.tv",
            "www.twitch.tv"
        ],
        "hostSuffixes": [],
        "cookies": null
    }
]);
