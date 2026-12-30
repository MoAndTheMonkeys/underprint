# Changelog

Each version's section is also the text of its GitHub Release (`tools/release_notes.py`), and what the app shows under What's New (`underprint_app/changelog.py`).

## Unreleased

- **Underprint looks like its logo.** It opens on the logo, large, and every page has it at the top left: press it to go to the Mark page. The page buttons moved from the bottom of the window to the top, beside it.
- **Buttons and selections are now the logo's cream** instead of amber. Amber now always means a warning. To have the old colour back, choose Amber under Preferences > Appearance.
- **You may share your own Windows build.** OpenCV on Windows has a library of Intel's inside whose source is not public. The licence now says plainly that you may pass on Underprint with it.
- **A copy of a key file keeps its evidence.** When a job kept online took newer evidence, the older evidence was removed even while another copy of its key file in the same folder still used it.

## 0.16.3 (29 December 2026)

A new logo, and a fix for jobs made by 0.15 or before. Copies are made and traced as in 0.16.2.

**Coming from 0.16.0 or older?** Read "Before you update" under 0.16.2 first.

- **Underprint has a new logo:** a fingerprint with one eye at its centre.
- **An older job's saved film is kept while it is still needed.** When two copies of one old key file lay in the same folder, making the evidence for the first removed the small film copy both of them used, and the second could then be measured only from the original film. The small copy now stays until every copy of the key file has its evidence.

## 0.16.2 (28 December 2026)

**Before you update:**
- **Does your 0.15 or 0.16 still show a stopped render from before 0.15?** Finish or remove it and open the app once more first. Otherwise this version starts with an empty job list, and you add the key files back as below.
- **Coming from a version before 0.15.0?** It cannot update itself. Note the keys folder in its Preferences, then install this one by hand from the Releases page. It starts with an empty job list and your key files stay where they are: choose **Add from Manifest** on the Jobs page and pick them.

**What is new:** a new licence, and fixes. Copies are made and traced as in 0.16.0.

- **Underprint is now free software,** under the GNU Affero General Public License, version 3. You may use, change and share it. Whoever shares a changed version, or runs one for others over a network, gives them its source under the same licence. 0.16.0 and older keep the licence they came with.
- **An update whose download breaks off says so.** A connection that failed part-way through the installer was reported as an installer that could not start. It now says to check the connection and try again.
- **An update is checked before you see it.** Underprint now checks a new release's signature before it shows the release's notes or a way to its page, not only before it installs it.
- **An update that can't be checked is not called unsigned.** When a release's signed list does not arrive whole or can't be read, it now says it could not be checked, and to try again later.
- **Only a job's own files are ever deleted or sent.** Online, Underprint removes an old small copy of a film only when it opens with the key of the job that names it and the job's evidence there opens too, and a new sign-in takes only an empty bucket. On your computer, new evidence is never written over another file: it takes a free name. Only what opens as the job's evidence goes online.
- **"The mark was read in 28 of those 28 seconds" of a 14-second clip** now says 14.
- **A smaller app, with every licence in it.** Parts of other projects' libraries that Underprint never used are gone, among them a second FFmpeg on the Mac. The licence texts that were missing are in the app, and a build now stops when one is.

0.16.1 was built but never released.

## 0.16.0 (27 December 2026)

You no longer have to keep the film. A trace needs a small evidence file about it, not the film, not a copy, not a small version of either.

**Evidence instead of a film**
- **As a job's copies are made, Underprint measures the film once** and saves the job's evidence beside its key: numbers about the film, no picture and no sound. A trace reads that and never opens the film. For a feature film it is some tens of megabytes, about a tenth of the small encrypted copy 0.15 kept.
- **Only the evidence goes online,** locked on your computer first. Every step that touches a picture or a sound runs in the app, on your computer. Small copies that 0.15 put online are deleted from there once the job's evidence is up.
- **It is as private as the key file.** Without the key it says nothing. With the key, a blurred grey outline of the film's frames can be worked back from it: `SECURITY.md` says exactly what is in it.

**Your earlier jobs**
- A job made by 0.15 or before has no evidence until its film is measured, once: the first trace that finds the film, or the small copy 0.14 and 0.15 kept, does it by itself. **Make Evidence** on the Jobs page (it was Make Reference) does it at once.
- When the evidence is made and proven to open, Underprint removes its own small copy of the film from the keys folder. It never touches your film.
- **Update every computer that shares your online jobs.** 0.15 cannot trace a job that 0.16 put online.

**Tracing**
- Reveal Hidden Mark and the PDF report show the mark found in the file and the mark that person's copy was given, with the film away too. The film's own picture is shown beside the leak while the film is on this computer.
- A trace no longer reads a film from start to end before it looks for a mark in it, and Frames read is gone from Advanced: the evidence settles which frames are read.
- **The price of not keeping the film:** from a clip of a few seconds fewer bits of the code are read than with the film at hand. On the feature film of `docs/DETAILS.md`, 2 seconds of a copy give 165 bits where they gave 256, and 5 seconds 435 where they gave 640. Each still names the right person.
- **What it gives:** a simulated phone recording reads better. 10 seconds of one, from which 0.15 read nothing, now name the right person, with either pattern.
- **A mark in the sound no longer needs the film either.** It is read with the key alone, from one to three minutes of sound; from less, often the picture alone is read. What it lost: a simulated recording of a speaker in a room, which 0.15 could sometimes read against the film, is not read from its sound any more, nor is sound whose speed was changed with the pitch kept. The picture's mark is read in both.

**Fixed**
- Sound that starts later than the picture is read at the right moment.
- A copy whose sound is marked keeps that mark better: its sound is encoded with a setting that adds no made-up noise, and 5.1 sound at 1024 kbit/s, where it was 512. A two-hour film with 5.1 sound grows by about 460 MB a copy.
- Cancel is heard sooner while the sound is read.

**Also**
- An unknown option on the command line of the app is refused. It opened the window.

## 0.15.0 (27 December 2026)

Your jobs can live online, encrypted, in storage of your own: sign in on any computer, see every job you made and trace a leak against all of them, without keeping the copies.

**Jobs online**
- **Online… on the Jobs page.** Give Underprint a private Cloudflare R2 bucket of your own and a passphrase. Each job then goes online by itself after its render: its key, its names, the small encrypted reference of its film and the checks made against it. The copies and the original film are never sent.
- **On another computer,** paste the sign-in code and type the passphrase: every job is in the list, whichever computer made it. A trace searches them all and downloads a film's reference only when the leak may be of that film.
- **Locked before it leaves.** Everything is encrypted on your computer with a key only your passphrase or your recovery key opens. Whoever runs the storage sees how many files there are and how large, not a name, a title or a key. Lose both the passphrase and the recovery key and nobody can open it.
- It is off until you sign in. Signing out removes the jobs that came from online from that computer and changes nothing online.

**Copies you no longer need to keep**
- **Remove Copies** on the Jobs page moves a job's copies to the Recycle Bin or Trash once you have sent them. Underprint first proves that the job can be traced without them (its saved reference opens, and is online if you are signed in), and takes only files that are, byte for byte, the copies it made. A trace never needed the copies: it needs the job's key and its film, or the film's saved reference.

**On the Jobs page**
- A new Online column. A check made on another computer is listed with this one's, by date. In a narrow window the least used tools show their icon alone, where every name was cut short.
