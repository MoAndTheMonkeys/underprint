<img src="../underprint_app/assets/icons/app-1024.png" alt="" width="96">

# Underprint in detail

**A forensic watermark for film and video screeners, by Mo Hilaly.** Underprint makes one copy of a video for each person you send it to. Every copy shows the person's name on screen (if you want) and carries a hidden mark made not to be seen. If a copy leaks, give Underprint the leaked file: it tells you whose copy it was, and how sure it is.

It is a desktop app for Windows and Apple silicon Macs. Everything happens on your computer. Your films and copies never leave it, and you need not keep them: a trace needs only a small evidence file about the film. If you choose, your jobs (keys, names and evidence, never a film) are kept online too, encrypted, in storage of your own.

![The Mark page: a source film, four people, a copy for each](images/mark.png)

## What it does

- **Mark.** Drop a film, add the people (type, paste a list, or import a CSV), check each person's name card in the viewer (set where it sits, its size, its opacity, and whether it stays on the picture or comes and goes), and press **Render Copies** (the button counts them). You get one MP4 per person, named after them, and a key file for the job.
- **Trace.** Drop a file you found online. Underprint searches every job on your computer by itself: first whether the file is a copy someone was given, byte for byte; then whether it is one of your films at all; then the hidden mark. It names the person, or says plainly why it cannot: not your film, your film but no mark found, too damaged to tell, or which job it could not check.
- **Show the evidence.** The leaked file, and your film while it is on the computer, side by side at the same moment, the hidden mark made visible, where the file sits in the film, and every person against the bar for naming. Export it all as a PDF report.
- **Jobs.** Every job made on this computer: who got a copy, where the copies and the key are, and every trace made against it.

![A trace names the person whose copy leaked](images/trace-answer.png)

![The evidence behind the answer](images/trace-evidence.png)

## Download and install

Download the installer for your computer from the [Releases page](https://github.com/MoAndTheMonkeys/underprint/releases/latest). Each release lists the SHA-256 of its files in `SHA256SUMS.txt` (see `SECURITY.md` to check one).

### Windows

1. Run `underprint-<version>-win64-setup.exe`. It installs for you only (no administrator rights) and adds Underprint to the Start menu.
2. The installer is not signed with a code-signing certificate yet, so Windows SmartScreen may say "Windows protected your PC". Click **More info**, then **Run anyway**.

### Mac (Apple silicon)

1. Open `underprint-<version>-macos-arm64.dmg` and drag **Underprint** onto **Applications**.
2. The app is not signed with an Apple Developer ID yet, so the first time you open it macOS says it cannot check it. Click **Done** (or **Cancel**), open **System Settings > Privacy & Security**, scroll down to "Underprint was blocked", click **Open Anyway** and confirm. You do this once; after that Underprint opens normally.

ffmpeg is built in: there is nothing else to install.

### System requirements

| | Windows | Mac |
|---|---|---|
| System | Windows 10 or 11, 64-bit (x64) | macOS 15 Sequoia or later, Apple silicon (M1 or later) |
| Disk | About 500 MB for the app | About 270 MB for the app |
| Fast encoding (optional) | An NVIDIA graphics card (NVENC) with driver 610.0 or later | Built in (VideoToolbox) |

If NVIDIA NVENC is missing from the encoder list, or a render with it stops, update the NVIDIA driver to 610.0 or later (FFmpeg 9.1's NVENC needs it) or use x264.

Each copy is about the size of your source at the default quality; the Mark page shows the size and time it expects before it starts. Input: any video ffmpeg can read; output: MP4 (H.264, 8-bit), first audio track kept.

## Updating

Underprint checks for a new version when it opens, at most once a day, and tells you when there is one. **Update Now** downloads it, checks that it is signed with Underprint's release key (see `SECURITY.md`), then closes Underprint, installs it and opens it again; your jobs, keys and settings stay as they are, and nothing is installed while a render or a trace runs. **Release Page** opens the release on GitHub instead. Where Underprint cannot update itself (a Mac copy opened from Downloads rather than Applications, or a folder it cannot write to) the sheet says why and offers **Download**, which checks the release the same way and saves the installer in your Downloads folder; install it as the first time (on Windows run it; on a Mac drag Underprint onto Applications and choose **Replace**). A release that is not signed is named as such and is never installed or offered. Versions before 0.15.0 cannot update themselves: install the latest one by hand, after checking it (`SECURITY.md`). **Help > Check for Updates** checks at any time. To stop the daily check, turn it off in **Preferences > Updates**. The check asks GitHub for the latest release and sends nothing else.

Updating never touches your jobs, keys or settings.

![An update on offer](images/update.png)

## Your keys: keep them private, back them up

Every job has a **key file** in your keys folder: the job's secret key and the list of who got a copy. It is the only way to trace that job's copies, and it cannot be made again.

- **Where:** unless you chose another folder in Preferences > Folders, `%APPDATA%\MoAndTheMonkeys\Underprint\keys` on Windows and `~/Library/Application Support/MoAndTheMonkeys/Underprint/keys` on a Mac.
- **Keep it private:** anyone with it can read that job's hidden marks and sees who got a copy. Never send it with the copies; Underprint will not put it in the copies folder.
- **Back it up** after every job (an encrypted drive or a password manager's file vault). Lose it and a leaked copy of that job can no longer be traced.
- **Or keep your jobs online,** encrypted, in storage of your own, and trace from any computer: see below.

**A job made with a version older than 0.15** is opened from its key file: **Add from Manifest** on the Jobs page, then pick the key file from the keys folder that version kept it in (its Preferences name the folder: note it before you install this one).

## Your jobs on every computer, and no copies to keep

A trace needs neither the copies you sent nor the film. It needs the job's key file and the job's **evidence** beside it: what was measured of the film once, as its copies were made (numbers, no picture and no sound; some tens of megabytes for a feature film). So:

- **Remove Copies** (Jobs page) moves a job's copies to the Recycle Bin or Trash, once Underprint has proven that the job can be traced without them. To send the same person a copy again you would make a new job.
- **Online…** (Jobs page) keeps every job, its evidence and its checks in a private Cloudflare R2 bucket of your own. Sign in on another computer and all your jobs are there to trace against. No film, no copy and no small version of either is ever uploaded. Everything is encrypted on your computer first; Underprint has no server and no account of its own.

To set it up once (a feature film's job takes some tens of megabytes; what Cloudflare charges, and how much is free, is on [its price page](https://developers.cloudflare.com/r2/pricing/)):

1. In the Cloudflare dashboard open **R2** and create a new bucket for Underprint alone. Leave it private.
2. In R2's **API tokens**, create one with **Object Read & Write** on that bucket alone. Copy the Access Key ID, the Secret Access Key and the address (`https://<account>.r2.cloudflarestorage.com`).
3. In Underprint: **Jobs > Online… > Cloudflare R2**, fill these in, choose a passphrase, and save the recovery key it shows you once.
4. On every other computer: **Jobs > Online… > Sign-in code**, with the code from the first (**Copy Sign-in Code**) and your passphrase.

A job made by 0.15 or earlier has no evidence yet. Its film is measured once, by the first trace that finds it or with **Make Evidence** on the Jobs page; after that the film is not needed again. A small encrypted film copy that 0.15 put online may stay in your bucket, under `refs/`. Leave it there: it is harmless, and a job you took off this computer's list may still need it. Keep the evidence as private as the key: `SECURITY.md` says what someone with both could learn of the film.

## What it can and cannot do

Measured with version 0.16.0 on a feature-length 2K film, on an Apple silicon Mac (the film is not in this repository). Two jobs, one with each pattern: two test recipients, copies encoded with VideoToolbox, and every file below cut from one person's copy. **The film was taken away before any file was traced:** each trace had the job's key file and its evidence. A clip is re-encoded 1280 pixels wide with x264 at CRF 26; a simulated phone recording is the picture tilted, blurred, dimmed towards its corners, with noise, at 30 frames a second and 900 kbps. "1 in 10^9" is how often, at most, someone who never had the copy would score as high.

| The file found | Fine pattern (a new job) | Bits read | Classic pattern | Bits read |
|---|---|---|---|---|
| A clip of 2 seconds | Match, the right person (1 in 10^9) | 165 | Not enough evidence, nobody named | 8 |
| A clip of 5 seconds | Match, the right person (1 in 10^24) | 435 | Not enough evidence, nobody named | 20 |
| A clip of 10 seconds | Match, the right person (1 in 10^88) | 890 | Match, the right person (1 in 10^8) | 40 |
| A clip of 20 seconds | Match, the right person (1 in 10^144) | 1,840 | Match, the right person (1 in 10^16) | 80 |
| A clip of 60 seconds | Match, the right person (1 in 10^594) | 5,547 | Match, the right person (1 in 10^48) | 236 |
| A clip of 3 minutes | Match, the right person (1 in 10^1521) | 15,947 | Match, the right person (1 in 10^143) | 684 |
| Simulated phone recording, 10 seconds | Match, the right person (1 in 10^55) | 1,024 | Match, the right person (1 in 10^7) | 36 |
| Simulated phone recording, 20 seconds | Match, the right person (1 in 10^95) | 2,214 | Match, the right person (1 in 10^15) | 76 |
| Simulated phone recording, 60 seconds | Match, the right person (1 in 10^285) | 6,997 | Match, the right person (1 in 10^48) | 232 |
| Simulated phone recording, 3 minutes | Match, the right person (1 in 10^505) | 13,966 | Match, the right person (1 in 10^90) | 468 |
| The whole film, 848 pixels wide at 700 kbps | Match, the right person (surer than any clip) | most of the film's | Match, the right person (surer than any clip) | most of the film's |
| 3 minutes of the unmarked film, re-encoded | Mark not found, nobody named | | Mark not found, nobody named | |

The clips up to a minute took 1 to 8 seconds each to trace, the whole film a few minutes, on a Mac busy with other work.

**What not keeping the film costs, and gives.** 0.14 and 0.15 read the film beside the file, in a job of the same film made the same way. With the fine pattern they read more bits of a clean clip (256 in 2 seconds, 640 in 5 seconds: 1 in 10^12 and 1 in 10^90), so today's version is less sure of the shortest clips, and still names the right person from each. A simulated phone recording is read better now: 10 seconds gave nothing then, and 20 seconds 1 in 10^9.

Measured on the same film with an earlier version: a copy exactly as it was given is an exact copy, the right person, in under a second; the whole film re-encoded was a match, and 3-minute clips re-encoded the way WhatsApp sends video (848 and 640 pixels wide; simulated, not sent through WhatsApp) in 1.5 to 3.5 minutes; the unmarked film re-encoded gave "no mark found", nobody named.

Limits, stated plainly:

- **Phone recordings of a screen: one real recording has been traced; every other test is a simulation.** The simulated phone recordings of the feature film above were named from 10 seconds up, the shortest tried, with either pattern. On the short bench excerpt (Bench results, below), a simulated phone recording was named: a match. A real recording has more in it than the simulation: the screen's own pixels, a moving hand, the phone's processing. The one real recording is half a minute of a short 2K scene, played on a screen and filmed with a phone, from a job with the classic pattern as Standard: it gave a match naming the right person from the job's evidence, with under a quarter of the bits read (at most 1 in 10^17). Traced against another job made from the same scene, it named nobody. No real recording of a copy with the fine pattern has been traced yet.
- **A messaging app's own re-compression has not been tested yet**, only re-encodes made to look like it. One copy sent as a WhatsApp video came back with its picture as it was sent, only re-wrapped, so it was no longer byte for byte the issued file: the hidden mark named the right person with every bit read. Nor has a blind viewing test of the hidden mark been done.
- **A long file is sampled when Underprint decides whether it is one of your films:** a file up to 5 minutes is compared whole, a longer one in 10 stretches of 30 seconds. A part of your film outside those stretches, or shorter than about 6 seconds inside a file of something else, may not be seen; the answer says so.
- **It needs the job's key file and its evidence.** Lose the key and nothing can be traced. Lose only the evidence and the film, if you still have it, can be measured again.
- **A copy keeps the pattern it was made with.** A copy sent out before 0.14 has the classic pattern, unless its job was set to 0.13's pattern every 0.5 s: a clip of a few seconds of a classic copy names nobody (of 0.13's 0.5 s pattern, the bench's 5-second clip was named and its 2-second clip was not). Only copies made from now on, with the fine pattern, were named from a clip of 2 seconds.
- **Answers are careful, not generous.** Underprint names someone only when the chance that a person who never had that copy would score as high is below 1 in a million (you can change this). "No mark found" and "too damaged to tell" never clear anyone.
- **Scope:** screeners and demos for up to about 100 people per job. Not a broadcast or streaming system, no HDR or 10-bit output, no DCPs.
- **The sound can carry a second hidden mark, tested on digital copies only.** With **Also mark the sound** (off as a job comes), the first sound track carries a mark of its own, and a trace adds the bits it reads there to the picture's, where the picture places the file. It is read with the key alone. Its proof (`bench/audio_bench_results.md`: openly licensed music, speech, effects and a quiet passage, 60 s of each, 4 recipients): 60 seconds of the sound alone named the right person, and nobody else, in 26 of 28 digital cases (AAC 128k and 64k, the opus codec at 32k, resampled to 44.1 kHz, mono 16 kHz AAC 32k, played 4 % faster or slower); opus at 32k of the speech and of the quiet passage named nobody. From 30 or 20 seconds music and effects were mostly named, speech never, the quiet passage twice in 14. Two people's copies averaged gave up both, but for speech, which named nobody. An unmarked sound and another job's sound named nobody (one 20-second piece of unmarked speech passed the first test, that a mark is there at all, which names no one). The hardest digital case found: steady noise in a film whose own sound was AAC, the copy encoded again as AAC 128k by ffmpeg 9.1. There the mark was found from 60 seconds with 11 of 12 keys, and from 180 seconds with all 12. **Not read at all:** a simulated recording of a speaker in a room, and a speed changed with the pitch kept. When the sound's mark is not clearly there, the picture alone is read and the answer says so. The marked sound is re-encoded once (AAC 256k, 1024k for 5.1), at least 31 dB under the programme in every second. A file that is only sound is not traced. No real speaker, room, phone or messaging app has been tried.
- **The installers are not code-signed yet** (see Download and install).

## Learn more

- [Quick start](QUICKSTART.md): every page and every answer, step by step.
- [Design decisions](DESIGN.md) and the [app plan and engine contract](APP-PLAN.md).
- [Security](../SECURITY.md): keys, what is sent over the network, reporting a vulnerability.
- [Changelog](../CHANGELOG.md), [third-party notices](../THIRD-PARTY-NOTICES.md), [licence](../LICENSE): Copyright (c) 2026 Mo Hilaly, under the GNU Affero General Public License, version 3. You may use, change and share Underprint; whoever shares a changed version, or runs one for others over a network, gives them its source under the same licence. [One additional permission](../ADDITIONAL-PERMISSION.md) lets you share Windows builds, which have Intel IPP inside.
- [Working on Underprint](../CONTRIBUTING.md): setting up, tests, builds.

## How it works

1. **Signal.** Time is cut into segments and the picture into soft tiles. The app makes a new job with the **fine pattern**: segments of 0.5 s and 8 x 8 tiles. The **classic pattern**, which a job had before 0.14 unless it was set otherwise and which the command line makes unless told otherwise, is segments of 1 s and 2 x 2 tiles. Each segment gets a keyed random low-frequency luma pattern (2 to 14 cycles per picture width). Each tile of each segment carries one bit: the pattern is added (+1) or subtracted (-1) there, so a second of film carries 128 bits of a copy's code with the fine pattern and 4 with the classic one. Strength is about 1.2 luma levels, the same for both, raised in texture and dropped to zero in black, highlights and the visible name cards. Segment edges fade over 3 frames so a sign change never pops; tile edges fade over the same share of a tile whatever its size. All tiles of a segment share one pattern: two colluders whose bits differ in one tile learn that tile's pattern and a little of its neighbour (soft edges); this only weakens their evidence, it can never name an innocent.
2. **Code.** Each recipient's bits are a Tardos fingerprint codeword drawn from the job key (HMAC-SHA256), with per-bit biases on an arcsine law. This is the code that still names a member of a group who mix their copies.
3. **Detect.**
   - Evidence: as the copies are made the film is measured once (`underprint/forensic.py`): its activity track (scene changes, brightness changes, two numbers a frame); for 4 frames a second, how the film's own picture goes with that segment's secret pattern and with 8 patterns never used, in 64 cells of the picture; and for 2 frames a second up to 60 landmarks (SIFT), found on the whole picture and on a halved one in turn. That is all a trace reads of the film.
   - Time: the suspect's activity track is matched to the film's in 20 s and 6 s windows, at playback speeds 1, ±4% and ±10%. A window counts only if its best offset clearly beats every other. Trims, re-cuts, frame-rate and speed changes are lined up. A clip of a few seconds can fit the film's motion at more than one moment (every cut that moves alike): the landmarks are then compared at each, with no key or codeword, and the clip is placed where one picture clearly fits. A still with nothing moving is placed by the job's own segment patterns (sign-free, no codeword), and only moved from the start if it beats each of 4 decoy pattern sets by 2x.
   - Space: every measured frame the suspect holds is read. Its landmarks are matched to the film's and give a homography (crop, scale, rotation, keystone, mirror). A frame that cannot be lined up reuses the last fit only within 2 s on the same unbroken stretch.
   - Signal: in each cell, how the suspect goes with the pattern is how the film goes with it (kept in the evidence), times how much brighter the suspect is there, plus the mark. The brightness is one smooth curve over the picture (six numbers), as a filmed screen is brighter in its middle than at its edges, fitted on four of the patterns never used, so it cannot follow the mark. Cells the film cannot explain (black boxes over the names, burned-in subtitles, a logo) stand out on those same patterns and are left out. What is left gives a soft bit per tile, each cell counted by how much mark it was given and how noisy it is; the other four unused patterns say whether a mark is there at all.
   - Identity: symmetric Tardos score per recipient. The soft bits are fixed before any codeword is looked at, and a codeword of a recipient whose copy was not used is independent of them, so a Chernoff bound on that recipient's score needs no model of the video or the attack. Any value of the Chernoff parameter gives a valid bound, so an imperfect search only makes it looser. Computed in log10, so it never underflows. A recipient is named only when the bound x recipients x tests <= epsilon (1e-6 by default). A file that names nobody is "mark not found" only when no recipient's score stands out either: with one score far past chance (a bound under 1 in 1,000) it holds the mark and is "not enough evidence".

## Compared with commercial systems

| | Underprint | Commercial (NexGuard and similar) |
|---|---|---|
| Recipients | Up to about 100 per job (one encode per copy; one decode feeds 8 encoders) | Millions, via A/B segment switching at the CDN |
| Needs the original to detect | No: a small evidence file measured from it once (some tens of megabytes for a feature film) | Usually no |
| Proof | Mathematical bound on false accusation; open method | Vendor's certified process |
| Phone recording of a screen | One real recording traced (half a minute of a short scene); otherwise simulated: on a feature film, matches from 10 s up | Proven in the field |

Not covered: HDR/10-bit output (copies are 8-bit yuv420p), multi-track audio (first track only), a leak of the sound alone, DCPs, detection without the job's key and evidence. Tested once each in the field (see the limits above): a real phone recording of a screen, and a copy sent as a WhatsApp video, which WhatsApp did not re-compress. Not yet tested: a messaging app's own re-compression; a blind viewing test of the hidden mark.

## Bench results: the 19 cases

On a short 480p film excerpt (not in this repository), 4 test recipients, the classic pattern (1 s segments, 2 x 2 tiles). Invisibility, marked copy vs a plain encode with the same encoder: VMAF 95.7, PSNR 46.7 dB (lowest frame 41.0), SSIM 0.998. A case passes only with the right names and the right verdict. One case has a lower bar, set in `bench/run_bench.py`: three copies averaged passes when at least one of the three is named and nobody else is, because a mix of several copies is only promised to give up one of its makers; the table shows what the run named.

| Attack | Named | z of the right recipient (highest other) |
|---|---|---|
| Re-encode | right one | 23.4 (1.6) |
| 640 px, 350 kbps | right one | 22.7 (0.8) |
| 426 px, 150 kbps | right one | 22.9 (0.6) |
| 22% crop, stretched | right one | 22.6 (0.4) |
| 50 s excerpt | right one | 10.2 (1.0) |
| 20 s excerpt | right one | 8.2 (0.7) |
| 30 fps | right one | 22.8 (0.5) |
| Mirror, 2 degree rotation, rescale | right one | 22.6 (0.5) |
| Simulated phone recording | right one | 12.1 (0.5) |
| Played 10% faster | right one | 22.6 (0.8) |
| 15% crop + 640 px + 25 fps + 500 kbps | right one | 22.8 (0.4) |
| HEVC (x265) re-compress, 640 px | right one | 22.4 (0.5) |
| Visible names and footer blacked out | right one | 23.4 (1.5) |
| Burned-in subtitles | right one | 22.6 (0.6) |
| Logo and social handle stamped on | right one | 22.9 (0.5) |
| Two copies averaged | both | 13.8, 13.8 (0.5) |
| Two copies alternating every 5 s | both | 11.9, 11.6 (0.3) |
| Three copies averaged | all three | 10.6, 10.3, 8.4 (-0.7) |
| Unmarked encode (control) | nobody, "mark not found" | (1.8) |

Mark presence (found above 5): 20 s excerpt 10.8, simulated phone recording 6.1, unmarked encode 0.8.

100 recipients, 60 s 720p synthetic clip (`bench/many_recipients.py`, NVENC, 9.4 min to make the 100 copies): three single leaks at 640 px / 350 kbps each named the right person (log10 bound -26 to -38, bar -8); two copies averaged named both and nobody else (-12.1, -9.3); an unmarked encode gave "mark not found". No innocent came closer than 10^-1.5.

Speed: making copies is bound by the encoders. Ten 1080p 24 fps copies of a 2-minute clip (`bench/copy_speed.py`, a desktop PC with 16 cores and an NVIDIA card, median of 4 runs): NVENC 127 s, x264 128 s. NVENC is at the encoder's own rate: fed unmarked frames, the NVENC encoders alone take 124 s. x264 shares the 32 hardware threads with the marking: alone it takes 94 to 98 s. Projected from these runs on a test-pattern clip, not measured on a film: 20 copies of a 2-hour 1080p film take 4.2 to 4.3 hours with either encoder. Detecting takes 60 to 110 s for the short excerpt; a whole 2K feature film, re-encoded, takes a few minutes on an Apple silicon Mac busy with other work. Measuring that film, once, after its copies are made, took a few minutes there too, and longer with the Mac overloaded.

## Bench results: both patterns, 23 cases

`bench/strength_grid.py` makes four copies at one setting and runs 23 cases on them: the 19 above and four new ones (excerpts of 10 s, 5 s and 2 s, and 20 s of the simulated phone recording), with an unmarked encode as the control; `bench/strength_table.py` prints this table. The same short excerpt, 4 test recipients and the same key for every setting, with a Pre-filter on. The quality figures compare a copy with no visible name against the unmarked x264 CRF 17 encode, so the rows at the lowest Quality include what the encoder itself costs; they were measured with 0.14, and marking has not changed since. z is the right recipient's score; the bound beside it is how often someone who never had the copy would score that high, as a power of ten rounded towards the weaker claim. The phone recording is simulated, not filmed. The x264 and VideoToolbox rows were made and traced on an Apple silicon Mac, the NVENC rows on a PC with an NVIDIA card. Every trace read the job's evidence and never opened the excerpt.

| Hidden mark | Pattern | Encoder, Quality | Name size | Cases passed | VMAF (lowest frame) | PSNR dB | z, re-encode | z, 20 s excerpt | z, 5 s excerpt | z, 2 s excerpt | z, simulated phone recording (bound) | z, 20 s of it |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Lighter (0.8) | Fine: 64 parts, 0.5 s | x264, CRF 17 | 100 % | 23 of 23 | 96.8 (92.7) | 48.4 | 84.3 | 20.0 | 11.4 | 6.7 | 55.0 (10^-714) | 14.3 |
| Standard (1.2) | Fine: 64 parts, 0.5 s | x264, CRF 17 | 100 % | 23 of 23 | 95.9 (91.3) | 47.3 | 91.0 | 22.6 | 12.7 | 7.9 | 70.7 (10^-1262) | 18.8 |
| Stronger (1.8) | Fine: 64 parts, 0.5 s | x264, CRF 17 | 100 % | 23 of 23 | 94.2 (87.4) | 45.6 | 94.5 | 24.7 | 13.0 | 7.9 | 81.7 (10^-1810) | 22.5 |
| Lighter (0.8) | Classic: 4 parts, 1 s | x264, CRF 17 | 100 % | 21 of 23 | 96.7 (93.1) | 48.1 | 21.4 | 6.3 | not named (3.2) | not named (2.6) | 20.3 (10^-150) | 5.3 |
| Standard (1.2) | Classic: 4 parts, 1 s | x264, CRF 17 | 100 % | 21 of 23 | 95.7 (91.4) | 46.7 | 21.8 | 6.6 | not named (3.3) | not named (2.5) | 20.8 (10^-162) | 5.4 |
| Stronger (1.8) | Classic: 4 parts, 1 s | x264, CRF 17 | 100 % | 21 of 23 | 93.8 (87.4) | 44.8 | 22.1 | 6.6 | not named (3.3) | not named (2.5) | 21.1 (10^-165) | 5.6 |
| Lighter (0.8) | 4 parts, 0.5 s | x264, CRF 17 | 100 % | 22 of 23 | 96.8 (92.9) | 48.4 | 31.0 | 9.9 | 5.3 | not named (2.5) | 28.9 (10^-288) | 7.5 |
| Standard (1.2) | 4 parts, 0.5 s | x264, CRF 17 | 100 % | 22 of 23 | 96.0 (91.4) | 47.2 | 31.7 | 10.0 | 5.3 | not named (2.9) | 29.9 (10^-323) | 8.1 |
| Stronger (1.8) | 4 parts, 0.5 s | x264, CRF 17 | 100 % | 22 of 23 | 94.4 (87.8) | 45.5 | 32.1 | 10.1 | 5.4 | not named (2.9) | 30.6 (10^-347) | 8.5 |
| Lighter (0.8) | Fine: 64 parts, 0.5 s | x264, CRF 17 | 200 %, header and footer | 23 of 23 | 96.8 (92.7) | 48.4 | 82.5 | 19.6 | 10.8 | 7.0 | 52.8 (10^-656) | 14.3 |
| Standard (1.2) | Fine: 64 parts, 0.5 s | x264, CRF 17 | 200 %, header and footer | 23 of 23 | 95.9 (91.3) | 47.3 | 89.6 | 22.1 | 12.1 | 7.2 | 66.8 (10^-1114) | 18.6 |
| Lighter (0.8) | Fine: 64 parts, 0.5 s | NVENC, CRF 30 | 100 % | 23 of 23 | 93.2 (85.4) | 45.0 | 76.9 | 19.3 | 11.5 | 5.5 | 45.5 (10^-476) | 12.4 |
| Lighter (0.8) | Fine: 64 parts, 0.5 s | VideoToolbox, CRF 30 | 100 % | 23 of 23 | 90.2 (78.8) | 43.0 | 73.0 | 18.9 | 10.4 | 6.2 | 44.6 (10^-455) | 12.2 |
| Lighter (0.8) | Fine: 64 parts, 0.5 s | x264, CRF 30 | 100 % | 23 of 23 | 88.6 (78.0) | 42.0 | 75.1 | 18.0 | 9.8 | 6.2 | 45.5 (10^-475) | 12.4 |
| Standard (1.2) | Fine: 64 parts, 0.5 s | NVENC, CRF 30 | 100 % | 23 of 23 | 92.6 (84.7) | 44.5 | 85.9 | 21.5 | 11.7 | 7.0 | 61.4 (10^-908) | 16.4 |
| Standard (1.2) | Fine: 64 parts, 0.5 s | VideoToolbox, CRF 17 | 100 % | 23 of 23 | 95.3 (89.5) | 46.4 | 89.9 | 22.2 | 12.5 | 8.2 | 69.2 (10^-1198) | 18.6 |

What it shows:

- **The fine pattern passed all 23 cases with each of the three strengths**, at the Quality a job starts with: also the clips of 5 s and 2 s (z 12.7 and 7.9 as Standard). It passed them too at the lowest Quality (CRF 30) as Lighter with each encoder (x264, NVENC, VideoToolbox) and as Standard with NVENC, as Standard with VideoToolbox at CRF 17, and as Lighter and Standard with the visible name at 200 % with a header and a footer. Stronger was run with x264 at CRF 17 only. No Quality above the one a job starts with (CRF 17; the page goes up to CRF 10) was benched.
- **The classic pattern cannot name anyone from a clip of 5 s or 2 s** (z 2.5 to 3.3: "not enough evidence", nobody named), with any strength; it passed the other 21 cases. Four parts every 0.5 s, which 0.13 offered, named the 5 s clip (z 5.3 and 5.4) and not the 2 s one. The Mark page says so beside either: FAILED A TEST, and which test.
- **The fine pattern costs the picture nothing more:** as Standard, VMAF 95.9 with it and 95.7 with the classic pattern. Strength is what changes the picture (96.8 as Lighter, 94.2 as Stronger).
- **The simulated phone recording reads far better than in 0.13's table below, with either pattern** (classic Standard 20.8, 11.8 there): that is the trace, which since 0.14 follows a brightness that varies over the frame, not the pattern. The fine pattern adds to it (70.7; 47.3 in 0.14). Simulated: the one real recording traced so far is in the limits above.
- **What the evidence costs and gives, beside 0.14, which read the film itself:** a 2 s clip scores lower (7.9, it was 9.2, as Standard) and is still named; the simulated phone recording scores higher (70.7, it was 47.3).
- **Nobody was wrongly named in any case of any setting, on either machine**, and every unmarked control gave "mark not found".

## Bench results of 0.13: 19 cases, with the patterns and strengths no longer offered

Kept for what was not run again: a pattern every 2 s and every 4 s, and the strengths 0.6 and 2.4. Its "0.5 s" and "1 s" patterns both cut the picture into 4 parts; the 1 s one is what this version calls Classic. Its figures are from an engine older than that table's, so its scores are not comparable with the table above.


`bench/strength_grid.py` makes four copies at one setting and runs the 19 cases above on them, with an unmarked encode as the control; `bench/strength_table.py` prints this table. The same short excerpt, 4 test recipients, and the same key for every setting, on the 0.12.2 engine, with a Pre-filter on. The quality figures compare a copy with no visible name against the unmarked x264 CRF 17 encode, so the rows at the lowest Quality include what the encoder itself costs. z is the right recipient's score; the bound beside it is how often someone who never had the copy would score that high, as a power of ten rounded towards the weaker claim. The phone recording is simulated, not filmed.

| Hidden mark | Pattern | Encoder, Quality | Name size | Cases passed | VMAF (lowest frame) | PSNR dB | z, re-encode | z, 20 s excerpt | z, simulated phone recording (bound) |
|---|---|---|---|---|---|---|---|---|---|
| Lighter (0.8) | 0.5 s | x264, CRF 17 | 100 % | 19 of 19 | 96.8 (93.0) | 48.4 | 31.5 | 9.3 | 10.6 (10^-26) |
| Lighter (0.8) | 1 s | x264, CRF 17 | 100 % | 19 of 19 | 96.7 (93.2) | 48.1 | 22.8 | 6.8 | 8.5 (10^-17) |
| Standard (1.2) | 0.5 s | x264, CRF 17 | 100 % | 19 of 19 | 96.0 (91.3) | 47.2 | 32.0 | 9.5 | 14.6 (10^-54) |
| Standard (1.2) | 1 s | x264, CRF 17 | 100 % | 19 of 19 | 95.7 (91.4) | 46.7 | 23.2 | 7.0 | 11.8 (10^-35) |
| Stronger (1.8) | 0.5 s | x264, CRF 17 | 100 % | 19 of 19 | 94.4 (87.5) | 45.5 | 32.4 | 9.5 | 18.4 (10^-100) |
| Stronger (1.8) | 1 s | x264, CRF 17 | 100 % | 19 of 19 | 93.8 (87.6) | 44.8 | 23.5 | 7.0 | 14.7 (10^-62) |
| Stronger (1.8) | 2 s | x264, CRF 17 | 100 % | 19 of 19 | 93.4 (87.4) | 44.5 | 16.8 | 4.8 | 10.8 (10^-34) |
| Stronger (1.8) | 4 s | x264, CRF 17 | 100 % | 18 of 19 | 93.2 (87.4) | 44.3 | 11.9 | not named (3.0) | 8.2 (10^-21) |
| 0.6, not offered | 1 s | x264, CRF 17 | 100 % | 19 of 19 | 97.0 (94.0) | 48.7 | 22.4 | 6.8 | 6.3 (10^-9) |
| 2.4, not offered | 1 s | x264, CRF 17 | 100 % | 19 of 19 | 91.5 (83.2) | 43.1 | 23.6 | 7.1 | 15.8 (10^-78) |
| Lighter (0.8) | 1 s | x264, CRF 17 | 200 %, header and footer | 19 of 19 | 96.7 (93.2) | 48.1 | 22.8 | 6.9 | 8.2 (10^-15) |
| Standard (1.2) | 1 s | x264, CRF 17 | 200 %, header and footer | 19 of 19 | 95.7 (91.4) | 46.7 | 23.2 | 7.0 | 11.5 (10^-33) |
| Lighter (0.8) | 0.5 s | NVENC, CRF 30 | 100 % | 19 of 19 | 93.2 (83.6) | 45.0 | 31.4 | 9.1 | 9.1 (10^-18) |
| Lighter (0.8) | 0.5 s | x264, CRF 30 | 100 % | 19 of 19 | 88.7 (77.8) | 42.0 | 30.8 | 9.0 | 8.9 (10^-18) |
| Lighter (0.8) | 1 s | NVENC, CRF 30 | 100 % | 19 of 19 | 93.0 (83.3) | 44.8 | 22.7 | 6.8 | 7.7 (10^-13) |
| Lighter (0.8) | 1 s | VideoToolbox, CRF 30 | 100 % | 19 of 19 | 90.0 (78.4) | 42.8 | 22.4 | 6.7 | 8.0 (10^-15) |
| Lighter (0.8) | 1 s | x264, CRF 30 | 100 % | 19 of 19 | 88.6 (78.0) | 41.9 | 22.4 | 6.7 | 7.5 (10^-13) |
| Standard (1.2) | 1 s | NVENC, CRF 30 | 100 % | 19 of 19 | 92.2 (82.6) | 44.2 | 23.1 | 7.0 | 11.0 (10^-30) |
| Standard (1.2) | 1 s | VideoToolbox, CRF 17 | 100 % | 19 of 19 | 95.0 (89.8) | 45.9 | 22.9 | 6.9 | 11.5 (10^-33) |

What it shows:

- **Every hidden-mark setting the Mark page offers passed all 19 cases:** Lighter, Standard and Stronger, each with a pattern every 0.5 s and every 1 s, at the Quality a job starts with. The lowest Quality (CRF 30), each encoder and the largest name were tried with the weaker marks (the rows below those), not in every combination: the lowest Quality with both patterns for x264 and NVENC, VideoToolbox and the largest name with the 1 s pattern only. No Quality above the one a job starts with (CRF 17; the page goes up to CRF 10) was benched. The page's TESTED stands for the strength and the pattern. The right people were named, nobody else was, and the unmarked encode gave "mark not found".
- **A shorter pattern reads more clearly, a longer one worse.** As Stronger, the 20 s excerpt scored 9.5, 7.0 and 4.8 with a pattern every 0.5, 1 and 2 s, and with 4 s it could not be named (3.0: "not enough evidence", nobody named). So 2 s and 4 s are not offered.
- **Strength changes the picture more than it changes most answers.** Re-encodes score about the same from 0.6 to 2.4 grey levels. The simulated phone recording is where strength counts: 6.3 at 0.6, 8.5 as Lighter, 11.8 as Standard, 14.7 as Stronger. 0.6 and 2.4 were run to see the margins and are not offered.
- **The lowest Quality and the largest name passed with the weakest mark offered:** Lighter at CRF 30 with x264 and NVENC (each with both patterns) and with VideoToolbox (the 1 s pattern), and Lighter with the visible name at 200 % with a header and a footer, each 19 of 19. So did Standard with NVENC at CRF 30, with VideoToolbox at CRF 17, and with the largest name. The VideoToolbox copies were made on an Apple silicon Mac and benched on the PC.
- **Nobody was wrongly named in any case of any setting**, and every unmarked control gave "mark not found".

## Command line

The engine also runs without the app, from a checkout (see `CONTRIBUTING.md` to set one up).

```powershell
uv run python -m underprint.cli embed "<source.mp4>" --names "Name One" "Name Two" --job Demo `
    --out "<copies folder>" --keys "<private keys folder>" `
    --header "نسخة للمراجعة" --footer "نسخة للمراجعة · {name} · لا تشاركها" `
    [--pre-filter "delogo=x=..:y=..:w=..:h=.."] [--no-visible] [--encoder nvenc|videotoolbox] [--parallel 8] `
    [--card-position 50 20] [--card-one-side] [--card-size 100] [--card-opacity 41] [--card-show 5 30] [--card-fade 0.5]

uv run python -m underprint.cli detect "<keys folder>\Demo.manifest.json" "<leaked file>" [--tests N]
uv run python -m underprint.cli evidence "<keys folder>\Demo.manifest.json"   # a job of 0.15 or earlier: measure its film, once
```

- Copies are named `<job>_r001_<name>.mp4`, so two names never share a file. Nothing is overwritten; one run per job at a time (a lock in the keys folder and one in the copies folder); copies appear only when all of them are encoded, frame-counted and found distinct, and a failed publish removes what that run made. A source that leaves no room for the hidden mark (black, flat or near-white for most of its length: fewer than 8 seconds, or 25%, strong enough) is refused, with names on or off.
- **The manifest holds the secret key and the names.** It goes to `--keys`, which may not be the copies folder: keep it private, never in this repo, never sent with the copies.
- The visible card's look: `--card-position X Y` is the name's centre in percent of the width and height (17.6 51.25 as it comes, with a second name mirrored opposite unless `--card-one-side`); `--card-size` and `--card-opacity` are percent; `--card-show 5 30` shows the card for 5 s at the start of every 30 s, fading over `--card-fade` seconds (without it the card is on all the time). A card that is always on is laid by ffmpeg; one that comes and goes is laid by the engine frame by frame, and the two look the same at full strength (`tests/test_card.py`). The hidden mark is kept out from under the card in both cases.
- The visible card is drawn with Qt from the bundled IBM Plex Sans Arabic (SIL OFL, `underprint/fonts`), so Arabic and Latin names are shaped the same on Windows and macOS (`Settings.font_bold` / `font_regular` take other font files). Same picture on both: card pixels agree within 5/255 at letter edges and the excluded areas within 1e-5.
- Both commands print progress lines; Ctrl+C cancels at the next frame, removes what the run made, and exits 130.
- ffmpeg and ffprobe are taken from `UNDERPRINT_FFMPEG_DIR`, then from beside a packaged app, then from PATH. Encoders: `x264` everywhere, `nvenc` on NVIDIA (driver 610.0 or later), `videotoolbox` on a Mac (q:v mapped from `--crf`; q:v 75 matched x264 crf 17 in PSNR on a 720p test clip).
- `detect` reads the job's evidence and no film. A job without evidence is measured first, once (it is saved for the next trace), from the source its key file names or the one given with `--original`; a source whose SHA-256 differs from the manifest's is refused (`--force` to try anyway).
- Verdicts: **exact copy** (byte-for-byte an issued file), **match** (names the copy or copies used), **no match** (this job's hidden mark is clearly in the file but fits no issued copy), **mark not found** (nobody named, nobody cleared: unmarked, another job, or the mark destroyed), **not enough evidence** (too little survived for even a perfect fit to clear the bar). Mark presence is tested against 8 decoy patterns that were never embedded, without using any recipient's codeword.
- The bound covers one check decided in advance. If you will check several leaked files against the same manifest, say how many with `--tests N` and the error budget is split between them; re-running with new settings spends more of it. Every check is recorded in `<job>.checks.jsonl` beside the manifest (date, file hashes, epsilon, tests, verdict, tool version), and detect warns once the checks outnumber `--tests`.
- The desktop app's Trace asks only for the file and searches every job on the computer: an exact copy by SHA-256, then the same film by motion and picture (`underprint/film.py`), then the hidden mark, the job the file name points to first. A file that is a job's untouched source is said so only when no other job's mark is found in it. For each file it splits epsilon over the jobs it plans to read, the jobs the file could be (`tests` = that number, chosen from the hash, the motion and the picture only, never from a key or codeword), stops at the first job whose mark names someone (a mark that names nobody does not stop it), and records each read in that job's checks log. Its bound is per file: N files traced carry at most N x epsilon in all, and the checks logs count them. Tests: `tests/app/test_search.py`.

Input handling, the same for embed and detect: rotation flags are applied (portrait phone clips stay portrait), interlaced sources are deinterlaced, frame rate is made constant at the average rate, odd sizes are cropped by one pixel, display shape (non-square pixels) and the audio sync offset are kept, audio is copied when MP4 can hold it (else AAC 256k), colour tags are kept.
