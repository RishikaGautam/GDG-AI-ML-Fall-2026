# How to submit a debate recording

**You don't upload or convert any audio.** You add one row per recording to the shared
sheet, and a teammate runs the scripts that download and convert everything the same way.
(Converting files yourself, for example to MP3, lowers the audio quality and makes clips
inconsistent.)

Our sources:
- YouTube playlist: https://www.youtube.com/playlist?list=PLaj9znEkdfe0D0_INg23lffEecTzSt5dc
- Utah Great Salt Lake Invitational elimination-round archive (2010–2017):
  https://debate.utah.edu/great_salt_lake_invitational/elimination_round_archives.php

## 1. Claim a recording
Check the **sources** tab so you don't pick a recording someone else already has. Pick one round
with clear audio and a single person speaking most of the time.

## 2. Fill in the `sources` tab (one row per video)
| Column | What to write | Example |
|---|---|---|
| `source_id` | Next free number | `SRC014` |
| `source_url` | Link to the video page (YouTube or Kaltura link from the Utah page) | `https://www.youtube.com/watch?v=…` |
| `title` | Short description | `GSL 2016 Finals: Oregon vs. Washburn` |
| `debate_type` | `college`, `high_school` or `political` | `college` |
| `recording_date` | Date or year | `2016` |
| `license_permission` | Leave `permission_pending` unless we have permission (see step 4) | `permission_pending` |
| `access_notes` | Anything odd: bad audio, missing parts, two rounds in one video | `audio drops at 41:00` |
| `tournament`, `round_name` | Where it's from | `Great Salt Lake Invitational 2016`, `Finals` |
| `submitted_by` | Your ID | `A03` |

## 3. Fill in the `debates` tab (one row per round)
| Column | What to write |
|---|---|
| `debate_id` | Next free number, e.g. `D014` |
| `source_id` | The source row above |
| `side_a`, `side_b` | Team names, written the same way as the video (e.g. `Texas Tech`, `Pacific`) |
| `outcome_type` | Where the result comes from: `official_judge_decision`, `official_ballot_score`, `post_debate_audience_vote`, `post_debate_poll` or `unknown` |
| `winner_side` | `side_a`'s or `side_b`'s name, **only if you found an official result** |
| `result_source_url` | Link to the result (tournament results page, tab, ballot) |
| `outcome_confidence` | `verified` if the link shows the winner, otherwise `unknown` |

**Don't guess winners.** A commentator saying "great round", the crowd reaction, or who seemed
better is not a result. If you can't find an official result, put `unknown` and leave
`winner_side` blank. Unknown is fine; a wrong winner ruins the analysis.

## 4. Permission
Being able to watch something online doesn't mean we're allowed to download it. Before a
recording is processed, `license_permission` must say one of:
- `granted`: the owner (channel, tournament, Utah debate program) said yes in writing. Put
  where that permission is (e.g. an email thread) in `access_notes`.
- `official_download`: the owner provides a download button or file.
- `public_license`: the video has a reuse license, such as Creative Commons.

For the Utah archive, one person emails the Utah debate program once for the whole archive.
Don't each email them separately.

Don't write down anyone's race, gender, age or other personal details, and don't guess them.

## 5. After that
A teammate runs `pipeline/ingest.py`, and the round then shows up under **Mark who's
speaking** in the annotation tool.
