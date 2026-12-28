# An older job: Make Evidence

A trace reads a job's evidence, measured from its film once as the copies are made and kept beside the key file. A job made by 0.15 or earlier has none. Make Evidence on the Jobs page measures its film once; after that neither the film nor any copy is needed.

## Sub-features

- `older-none`: the Jobs page says "not made" for a job without evidence.
- `older-make`: Make Evidence measures the film once. The page says it was saved, and the key file names the file.
- `older-used`: with the film moved away and every copy deleted, a re-encoded copy still names the right person.
- `older-evidence`: Show Evidence still shows the suspect, the mark found in it and the mark that person's copy was given.

## How to get to it (user POV)

- Jobs page → select the job → `Make Evidence`.
- Move the film somewhere else in the file manager, then drop a copy on the Trace page.
- A trace of such a job does the same by itself while its film is in place.

## Driving it with driver.py

Preconditions:

- The Mark journey has run. `Older Film.mp4` is made from the `mandelbrot` source (deterministic), a film other than the Mark journey's.
- This version cannot make a job without evidence, so the journey renders one and then takes the evidence file and its entry out of the key file, as an older version would have left it. It is the one step no user takes.

- **Older job.** Drop the film, select all names in the table and click the bin (tooltip `Remove the selected names`), type `Name Eight` and `Name Nine`, click `Render 2 Copies`.
- **Make Evidence.** On `JOBS`, select the job: its Evidence cell says `not made`. Click `Make Evidence`. The message says the evidence is saved, the key file names an existing file, and the cell says `saved`.
- **Film and copies gone.** Rename the film into `scratch/moved away/`, delete both copies, then drop `older leak.mp4` (copy 2, started 1 s in, scaled to 480 wide, x264 at 400k). The answer is `match` naming `Name Nine`.
- **Evidence.** Click `Show Evidence`, then `Reveal Hidden Mark`. Both sides show a mark.
- **Proof.** Two screenshots, mid-journey and at the end, and `shown` records the Jobs row, the message, the card and the right title.

## Gotchas

- Choose the film carefully. ffmpeg's `life` source draws a different random film every run, and such noise often leaves too little to read. `mandelbrot` is the same every time.
