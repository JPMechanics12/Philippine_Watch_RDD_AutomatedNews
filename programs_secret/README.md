# Philippines Watch daily Facebook collector

This script downloads **today's Facebook Page content** into a local folder structure.

## What it saves
- Post captions/text
- Images from posts
- Video posts when the Page token can access the direct video source
- Reels from the Page's reels edge
- JSON metadata for every saved item
- One run summary file per day

## Target folders
- Script location:
  - `C:\Users\Mark Bona\OneDrive\Desktop\PhilippineWatch\Automated News\programs_secret`
- Output location:
  - `C:\Users\Mark Bona\OneDrive\Desktop\PhilippineWatch\Automated News\Output files`

## Recommended output structure
```text
C:\Users\Mark Bona\OneDrive\Desktop\PhilippineWatch\Automated News\Output files
└── 2026-03-27
    ├── 083012_post_1234567890123456_SOME_CAPTION
    │   ├── caption.txt
    │   ├── metadata.json
    │   └── media
    │       ├── 01_full_picture.jpg
    │       └── 02_video_123456789.mp4
    ├── 091455_reel_2345678901234567_OTHER_CAPTION
    │   ├── caption.txt
    │   ├── metadata.json
    │   └── media
    │       ├── 01_reel_video.mp4
    │       └── 02_reel_thumb.jpg
    └── run_summary.json
```

## Setup
1. Put these files in:
   - `C:\Users\Mark Bona\OneDrive\Desktop\PhilippineWatch\Automated News\programs_secret`
2. Open Command Prompt in that folder.
3. Install packages:
   - `pip install -r requirements.txt`
4. Copy `.env.example` to `.env`.
5. Put your **Facebook Page access token** in `.env`.
6. Run:
   - `python fetch_facebook_daily.py`

## How to get the token
You need a **Page access token** for the Facebook Page you manage.
A practical setup is:
1. Create a Meta app.
2. Get a user token for an account that manages the Page.
3. Use that to generate a Page access token.
4. Make sure the app has access to the Page content you manage.

## Notes
- The script is designed to be run many times a day.
- It writes into the same date folder for the current day.
- Existing post folders remain in place; repeated runs simply create/update today's capture set.
- If Facebook does not return a direct video source for a specific item, the script still saves the metadata and any thumbnail/image it can get.
