# Security

## Your keys

Every job Underprint makes has a **key file** (`<job>.manifest.json`) in your keys folder. It holds the job's secret key and the names of the people who got a copy. Underprint needs it to say whose copy leaked.

- **Keep it private.** Anyone with a key file can read the hidden marks of that job's copies, and sees who got one. Never send it with the copies, never put it in the copies folder (Underprint refuses to), never commit it to a repository.
- **Back it up.** Without the key file a leaked copy cannot be traced, and it cannot be made again: a new render makes new copies with a new key. Copy your keys folder to a safe place (an encrypted drive, a password manager's file vault) after each job.
- **Where it is.** Unless you chose another folder in Preferences > Folders: `%APPDATA%\MoAndTheMonkeys\Underprint\keys` on Windows, `~/Library/Application Support/MoAndTheMonkeys/Underprint/keys` on macOS. Each job's `<job>.checks.jsonl` beside it logs every trace made against the job.

## The evidence file

A trace reads `<job>.evidence`, beside the key file: what was measured of the film once, as its copies were made. It holds no picture and no sound:

- two numbers a frame (how much the picture moves, how its brightness changes);
- four times a second, how the picture goes with the job's own secret patterns, in 64 parts of the picture;
- twice a second, up to 60 landmarks of the picture (where they are, and 64 small numbers about each), to line up a cropped, tilted or filmed copy.

It is encrypted (AES-256-GCM) with a key made from the job's key, wherever it is kept, and opened in memory only. One part is also kept unencrypted, in Underprint's cache on this computer, so that a search need not open every job: the two numbers a frame, under a name made from the film's SHA-256.

**Keep it as private as the key file.** Without the key it says nothing. Someone who has both can work back a blurred grey outline of the frames measured (tried on one film: it went with the real picture at a correlation of about 0.65), and the landmarks give away some of its detail: enough to recognise a scene, not to watch the film.

A job made by 0.14 or 0.15 may still have its small encrypted copy of the film (`<job>.reference`) beside the key. Once its evidence is made and proven to open, Underprint removes that copy from this computer, and from your online storage.

## Jobs kept online

Off until you sign in (Jobs > Online…). Your jobs then go to a bucket of your own, at the address you typed, over HTTPS; Underprint has no server that sees them.

- **What goes there:** each job's key file (its secret key, the recipients' names, the film's name and place on your disk), the job's evidence, the film's activity track (two numbers a frame, used to tell films apart) and the checks made against the job. Never the film, a small version of it, the copies or your passphrase.
- **How it is locked:** the key files, tracks and checks with AES-256-GCM under a random vault key, each bound to its own name, so a file moved, swapped or changed is refused. The evidence is already encrypted with its job's key. The vault key is kept in the bucket locked twice, with your passphrase and with the recovery key (scrypt, N = 131072).
- **What the storage's owner can see:** how many jobs, evidence files and checks there are, their sizes and when they came. Not a name or a title.
- **What stays on a signed-in computer:** the vault key, the storage's access key and the sign-in code, locked to your user account (Windows DPAPI, the macOS login keychain); never the passphrase. The key files of your other computers' jobs are in Underprint's data folder, as readable as the keys folder. **Sign Out** removes both, and the cache of numbers above.
- **The sign-in code** holds the storage's access key, locked with the passphrase. Someone with the code can try passphrases for as long as they like, so choose a long one and do not post the code.
- **If a computer is lost:** withdraw its access key at your storage's own site, and make a new one. Whoever could open that computer's user account may already have the vault key and the jobs' keys, and changing the passphrase does not take them back.
- **With Google Drive** in place of a bucket (only in a build you gave a Google client of your own: `CONTRIBUTING.md`) all of this holds, with these differences. You sign in on Google's own page, in your browser, and the answer comes back to this computer alone (a loopback address, PKCE), so Underprint never sees your Google password. It asks for one permission (`drive.file`): the files it made itself, or that you open with it, which it never asks you to. It cannot list or open any other. This computer keeps Google's sign-in token in place of an access key, and there is no sign-in code. If a computer is lost, withdraw Underprint at [your Google Account's connections](https://myaccount.google.com/connections). Drive has no "only if there is none": when two computers save the same job at once, the first file made counts, and the other computer, told at once or at its next sync, saves its own as a newer one. The files lie in a folder of your own Drive that you could delete: the next sync then sends nothing and says so.
- **What it does not protect against:** someone who can write to the bucket cannot read or forge a job, but can delete files or put an older state back. Keep the keys folder backed up as before.

## What Underprint sends over the network

Besides jobs online, only for updates, and a link you ask it to trace. At most once a day when it opens (Preferences > Updates turns this off) and when you choose Help > Check for Updates, it asks `https://api.github.com` for the latest release of this repository. When you choose **Update Now** (or **Download**, offered where your copy cannot update itself), it downloads that release's `SHA256SUMS.txt`, its signature `SHA256SUMS.txt.sig` and the installer for your computer from the release's own addresses, `https://github.com/MoAndTheMonkeys/underprint/releases/download/<version>/...` (GitHub hands the files out from `release-assets.githubusercontent.com`). Nothing else is sent: no account, no files, no names, no usage data. The requests go only to those addresses over HTTPS, and a redirect anywhere else ends them.

**Release Page** opens the release's page in your browser, and only a release's own page, `https://github.com/MoAndTheMonkeys/underprint/releases/tag/<version>` or `https://github.com/MoAndTheMonkeys/underprint/releases/latest`, never a file to download or any other address; a release that points anywhere else is not offered.

## Updates are signed

Each release's `SHA256SUMS.txt` is signed with Underprint's release key (Ed25519), and the signature is attached to the release as `SHA256SUMS.txt.sig`. The key's secret half is never on GitHub. Its public half is built into the app:

`5f45bb40615e61e4edc3ddec2fbdb9a6d07224e219966b4b92fb46761a920b4c`

**Update Now** installs a release only when `SHA256SUMS.txt.sig` is that key's signature of the release's `SHA256SUMS.txt`, and keeps the downloaded installer only when its SHA-256 is the one that list gives. Anything else is deleted, nothing is installed, and Underprint says why. So someone who took over this repository could publish a release, but not one an installed Underprint would install.

Then Underprint closes and the update is put in place. On Windows the installer runs with a progress window, waits for Underprint to close (if it is still open after a minute, or the installer cannot tell, it installs nothing), installs over it and opens it again. On a Mac, Underprint takes the new app out of the disk image and checks its signature and version; after it closes, a small helper puts the new app beside the old one, swaps the two (or puts the old one back if it cannot) and opens it. Your keys folder, jobs and settings are not in the app and stay as they are. Nothing is installed while a render or a trace runs, or while another Underprint is open, and one update installs at a time: an older Underprint opened while an update installs only says so and closes. Underprint tells the installer (or the helper) to go on only once it has noted the update for its next start; without that, nothing is installed, whenever Underprint closes.

Where your copy cannot update itself (installed where it cannot write, or run from source), **Download** checks the release the same way and saves the installer in your Downloads folder, under a new name if one is already there; you then install it yourself.

A release without that signature is named as not signed, without its notes, and Underprint offers neither its page nor its files. A release whose signature or installer fails the check is not installed, nothing of it is kept, and Underprint says not to install it by hand. A release's notes are not signed: Underprint shows them after its own words, marked as from GitHub.

Versions before 0.15.0 cannot update themselves: install the latest one by hand, after checking it as below.

The release key signs a release only as the release workflow built it, on GitHub's own runners, from no cache, at the commit the person signing names in full (`tools/sign_release.py release`): a file swapped on the draft afterwards, together with its line in `SHA256SUMS.txt`, is not signed.

What Update Now does not protect against:

- **Someone who can already change your files.** A program running as you can change Underprint itself, so it can change its update too. Update Now still downloads into a new folder only you can write to, writes the installer only as a new file, and on Windows keeps it locked from its last check until Setup has started from it; but that does not stop such a program.
- **A release held back.** Underprint installs only releases newer than itself that the release key signed, so nobody can make it install an older or unsigned version. But it learns of new releases from GitHub over HTTPS, and someone who controlled the repository (or GitHub) could keep a newer release from being offered.
- **Someone who controls GitHub's build machines.** The release key signs what the release workflow built; whoever could change GitHub's own runners could change that build.
- **A power cut during the swap on a Mac.** For the moment between its two renames the app is not at its place; the old one is then beside it, hidden as `.Underprint.app.old-<number>` in the same folder, and can be renamed back. A new version that does not start at all is not put back by itself either: the old one waits there in the same way.

## The installers

When you can, let Underprint (0.15.0 or later) get the installer: **Update Now**, or **Download** where it cannot update itself, checks the release key's signature with the key built into your copy. To check a download by hand, check two things before you run it. You need OpenSSL 3 (macOS's own `openssl` is LibreSSL, which cannot check this; Homebrew's `openssl@3` can, and Git for Windows includes OpenSSL 3).

1. **The list is signed with the release key above.** Save the key, as OpenSSL reads it, in a file named `underprint-release.pem`:

   ```
   -----BEGIN PUBLIC KEY-----
   MCowBQYDK2VwAyEAX0W7QGFeYeTtw93sL725ptByJOIZlmtLkvtGdhqSC0w=
   -----END PUBLIC KEY-----
   ```

   In the folder with the release's `SHA256SUMS.txt` and `SHA256SUMS.txt.sig`, turn the signature (written as hex) into bytes, then check it:

   ```
   xxd -r -p SHA256SUMS.txt.sig > SHA256SUMS.txt.sig.bin
   openssl pkeyutl -verify -pubin -inkey underprint-release.pem -rawin -in SHA256SUMS.txt -sigfile SHA256SUMS.txt.sig.bin
   ```

   OpenSSL must say `Signature Verified Successfully`. (`xxd` comes with macOS and with Git for Windows; in PowerShell 7 instead: `[IO.File]::WriteAllBytes("$PWD\SHA256SUMS.txt.sig.bin", [Convert]::FromHexString((Get-Content SHA256SUMS.txt.sig -Raw).Trim()))`.) A release with no `SHA256SUMS.txt.sig`, or whose signature does not check, is not Underprint's: do not install it. This page is on GitHub too: if you think the repository itself was taken over, compare the key with the one you saved when you first installed Underprint, or use Download in Underprint, which checks with the key inside your copy.
2. **The installer is the one the list names.** Windows (PowerShell): `Get-FileHash .\underprint-<version>-win64-setup.exe -Algorithm SHA256`; macOS (Terminal): `shasum -a 256 underprint-<version>-macos-arm64.dmg`. The result must be the line for that file in `SHA256SUMS.txt`, character for character.

The installers are not yet signed with a code-signing certificate (Windows) or an Apple Developer ID (macOS): Windows SmartScreen and macOS Gatekeeper ask you to confirm the first time you install by hand (see `docs/DETAILS.md`). The checksum alone proves only that a file is the one the list names; whoever can change the release can change the list too. The release key's signature of the list is what says it is Underprint's.

## Reporting a vulnerability

Please report it privately, not in a public issue: on this repository's **Security** tab, choose **Report a vulnerability** (GitHub's private vulnerability reporting). Say what you found, how to reproduce it, and which version.
