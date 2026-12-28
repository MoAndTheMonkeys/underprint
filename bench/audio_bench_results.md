# Audio mark bench

60 s of real sound per kind, 48 kHz stereo; marked for r001..r004 (fixed key); r002's copy traced; engine's Tardos score and bound, epsilon 1e-6 over 4 recipients (named when log10 bound <= -6.60). Each cell: who is named / bit errors against r002's codeword, of the bits read / presence t. Nobody is named when the presence is under 3: the sound then takes no part. The original is never read. Excerpts, rooms and changed tempo with the pitch kept are reported, not promised. ffmpeg: ffmpeg version 8.1.2-full_build-www.gyan.dev; opus: ffmpeg version 8.1.2-full_build-www.gyan.dev.

## Sources

- music: [File:Brahms - Symphony No. 3 in F major, Op. 90 - III. Poco allegretto (Musopen Symphony).flac](https://commons.wikimedia.org/wiki/File:Brahms_-_Symphony_No._3_in_F_major,_Op._90_-_III._Poco_allegretto_(Musopen_Symphony).flac), Public domain, 90 s to 150 s
- speech: [File:LibriVox - Winnie-the-Pooh (1926) 01.mp3](https://commons.wikimedia.org/wiki/File:LibriVox_-_Winnie-the-Pooh_(1926)_01.mp3), Public domain, 60 s to 120 s
- effects: [File:Summer thunderstorm in the woods.ogg](https://commons.wikimedia.org/wiki/File:Summer_thunderstorm_in_the_woods.ogg), CC BY-SA 4.0, 200 s to 260 s
- quiet: [File:Gymnopedie No. 1..ogg](https://commons.wikimedia.org/wiki/File:Gymnopedie_No._1..ogg), CC0, 0 s to 60 s, -20 dB
- room: [A High-Resolution Spatial Room Impulse Response Database (Zenodo 5031335): classroom, omni microphone, loudspeaker C, position 1](https://zenodo.org/records/5031335), CC BY 4.0

## Pass conditions

| Condition | Result | Number |
|---|---|---|
| 60 s of every digital chain names r002 alone, from the sound and the key (music) | PASS | 7 of 7 |
| nobody else is named by any chain or length (music) | PASS | nobody |
| 60 s of every digital chain names r002 alone, from the sound and the key (speech) | FAIL | 6 of 7: opus32: named nobody |
| nobody else is named by any chain or length (speech) | PASS | nobody |
| 60 s of every digital chain names r002 alone, from the sound and the key (effects) | PASS | 7 of 7 |
| nobody else is named by any chain or length (effects) | PASS | nobody |
| 60 s of every digital chain names r002 alone, from the sound and the key (quiet) | FAIL | 6 of 7: opus32: named nobody |
| nobody else is named by any chain or length (quiet) | PASS | nobody |
| control_unmarked_aac128 names nobody, the mark not found (music) | PASS | named nobody, highest presence 2.02 |
| control_other_key_aac128 names nobody, the mark not found (music) | PASS | named nobody, highest presence 1.43 |
| two copies averaged: r002 and/or r003 named, nobody else (music) | PASS | named ['r002', 'r003'] |
| mark at least 24 dB under the programme in every 1 s window (music) | PASS | worst window -31.52 dB |
| true peak not raised above max(-1 dBTP, original) (music) | PASS | original -7.6 dBTP, marked up to -7.6 dBTP |
| integrated loudness changes by under 0.1 LU (music) | PASS | largest change 0.0 LU |
| control_unmarked_aac128 names nobody, the mark not found (speech) | FAIL | named nobody, highest presence 3.2 |
| control_other_key_aac128 names nobody, the mark not found (speech) | PASS | named nobody, highest presence 1.41 |
| two copies averaged: r002 and/or r003 named, nobody else (speech) | FAIL | named nobody |
| mark at least 24 dB under the programme in every 1 s window (speech) | PASS | worst window -32.1 dB |
| true peak not raised above max(-1 dBTP, original) (speech) | PASS | original -11.2 dBTP, marked up to -11.0 dBTP |
| integrated loudness changes by under 0.1 LU (speech) | FAIL | largest change 0.1 LU |
| control_unmarked_aac128 names nobody, the mark not found (effects) | PASS | named nobody, highest presence 1.85 |
| control_other_key_aac128 names nobody, the mark not found (effects) | PASS | named nobody, highest presence 2.21 |
| two copies averaged: r002 and/or r003 named, nobody else (effects) | PASS | named ['r002', 'r003'] |
| mark at least 24 dB under the programme in every 1 s window (effects) | PASS | worst window -42.39 dB |
| true peak not raised above max(-1 dBTP, original) (effects) | PASS | original -13.0 dBTP, marked up to -13.0 dBTP |
| integrated loudness changes by under 0.1 LU (effects) | PASS | largest change 0.0 LU |
| control_unmarked_aac128 names nobody, the mark not found (quiet) | PASS | named nobody, highest presence -0.01 |
| control_other_key_aac128 names nobody, the mark not found (quiet) | PASS | named nobody, highest presence 0.7 |
| two copies averaged: r002 and/or r003 named, nobody else (quiet) | PASS | named ['r002', 'r003'] |
| mark at least 24 dB under the programme in every 1 s window (quiet) | PASS | worst window -31.43 dB |
| true peak not raised above max(-1 dBTP, original) (quiet) | PASS | original -22.8 dBTP, marked up to -22.8 dBTP |
| integrated loudness changes by under 0.1 LU (quiet) | PASS | largest change 0.0 LU |

## Chains

| Chain | read | music | speech | effects | quiet |
|---|---|---|---|---|---|
| aac128 | whole | r002 / 18% of 477 / 13.8 | r002 / 22% of 477 / 5.8 | r002 / 14% of 477 / 13.0 | r002 / 20% of 477 / 8.3 |
| aac128 | 30s | r002 / 16% of 237 / 7.7 | nobody / 24% of 237 / 2.5 | r002 / 14% of 237 / 10.2 | r002 / 18% of 237 / 3.6 |
| aac128 | 20s | r002 / 15% of 157 / 6.2 | nobody / 22% of 157 / 1.9 | r002 / 14% of 157 / 7.1 | nobody / 18% of 157 / 1.0 |
| aac128 | 10s | nobody / 17% of 77 / 4.3 | nobody / 45% of 77 / -0.3 | nobody / 13% of 77 / 3.1 | nobody / 55% of 77 / -1.6 |
| aac64 | whole | r002 / 24% of 477 / 7.5 | r002 / 23% of 477 / 3.6 | r002 / 15% of 477 / 9.1 | r002 / 25% of 477 / 4.0 |
| aac64 | 30s | nobody / 27% of 237 / 2.2 | nobody / 49% of 237 / -0.1 | r002 / 14% of 237 / 6.4 | nobody / 57% of 237 / 1.0 |
| aac64 | 20s | nobody / 28% of 157 / 0.6 | nobody / 51% of 157 / -0.6 | r002 / 12% of 157 / 4.9 | nobody / 57% of 157 / 0.2 |
| aac64 | 10s | nobody / 42% of 77 / -0.0 | nobody / 42% of 77 / -0.5 | nobody / 14% of 77 / 1.7 | nobody / 48% of 77 / -1.3 |
| opus32 | whole | r002 / 22% of 477 / 7.5 | nobody / 23% of 477 / 1.9 | r002 / 20% of 477 / 7.6 | nobody / 24% of 477 / 2.0 |
| opus32 | 30s | nobody / 22% of 237 / 2.0 | nobody / 56% of 237 / -0.4 | r002 / 22% of 237 / 5.2 | nobody / 47% of 237 / -0.5 |
| opus32 | 20s | nobody / 50% of 157 / 0.5 | nobody / 52% of 157 / -0.4 | nobody / 19% of 157 / 2.7 | nobody / 52% of 157 / -0.0 |
| opus32 | 10s | nobody / 47% of 77 / 0.9 | nobody / 51% of 77 / 0.8 | nobody / 44% of 77 / 0.1 | nobody / 40% of 77 / -0.2 |
| resample44k_aac128 | whole | r002 / 16% of 477 / 13.3 | r002 / 22% of 477 / 6.7 | r002 / 19% of 477 / 5.1 | r002 / 20% of 477 / 8.2 |
| resample44k_aac128 | 30s | r002 / 13% of 237 / 7.3 | nobody / 22% of 237 / 2.8 | r002 / 19% of 237 / 4.8 | r002 / 19% of 237 / 3.6 |
| resample44k_aac128 | 20s | r002 / 14% of 157 / 5.8 | nobody / 21% of 157 / 2.4 | r002 / 17% of 157 / 4.5 | nobody / 17% of 157 / 0.5 |
| resample44k_aac128 | 10s | nobody / 14% of 77 / 4.0 | nobody / 48% of 77 / -0.0 | nobody / 56% of 77 / 0.2 | nobody / 42% of 77 / -1.3 |
| mono16k_aac32 | whole | r002 / 20% of 477 / 9.8 | r002 / 24% of 477 / 3.5 | r002 / 16% of 477 / 14.0 | r002 / 23% of 477 / 3.2 |
| mono16k_aac32 | 30s | r002 / 23% of 237 / 4.0 | nobody / 49% of 237 / -0.3 | r002 / 16% of 237 / 10.3 | nobody / 23% of 237 / 1.6 |
| mono16k_aac32 | 20s | r002 / 19% of 157 / 4.0 | nobody / 51% of 157 / -0.2 | r002 / 15% of 157 / 6.6 | nobody / 45% of 157 / -1.0 |
| mono16k_aac32 | 10s | nobody / 19% of 77 / 2.0 | nobody / 42% of 77 / 0.1 | r002 / 16% of 77 / 3.1 | nobody / 47% of 77 / -0.1 |
| speed+4%_aac128 | whole | r002 / 16% of 477 / 14.4 | r002 / 22% of 477 / 5.9 | r002 / 14% of 477 / 13.4 | r002 / 18% of 477 / 6.1 |
| speed+4%_aac128 | 30s | r002 / 14% of 247 / 7.0 | nobody / 22% of 247 / 1.9 | r002 / 16% of 247 / 9.9 | nobody / 19% of 247 / 1.4 |
| speed+4%_aac128 | 20s | r002 / 16% of 164 / 6.1 | nobody / 18% of 164 / 1.2 | r002 / 16% of 164 / 7.8 | nobody / 49% of 164 / -1.0 |
| speed+4%_aac128 | 10s | nobody / 19% of 80 / 4.0 | nobody / 49% of 80 / -0.9 | nobody / 14% of 80 / 3.3 | nobody / 52% of 80 / -0.8 |
| speed-4%_aac128 | whole | r002 / 16% of 474 / 7.9 | r002 / 22% of 474 / 5.0 | r002 / 17% of 474 / 10.0 | r002 / 19% of 474 / 4.3 |
| speed-4%_aac128 | 30s | r002 / 12% of 228 / 8.6 | nobody / 21% of 228 / 1.9 | r002 / 14% of 228 / 10.6 | nobody / 15% of 228 / 2.0 |
| speed-4%_aac128 | 20s | r002 / 11% of 151 / 7.0 | nobody / 50% of 151 / -1.3 | r002 / 13% of 151 / 7.9 | nobody / 51% of 151 / 0.5 |
| speed-4%_aac128 | 10s | r002 / 11% of 74 / 3.4 | nobody / 53% of 74 / 0.4 | nobody / 19% of 74 / 3.5 | nobody / 49% of 74 / -0.5 |
| tempo+4%_pitch_kept_aac128 | whole | nobody / 50% of 477 / -0.6 | nobody / 51% of 477 / -0.5 | nobody / 48% of 477 / 0.2 | nobody / 52% of 477 / 1.0 |
| tempo+4%_pitch_kept_aac128 | 30s | nobody / 50% of 247 / 0.5 | nobody / 46% of 247 / 0.7 | nobody / 51% of 247 / 0.3 | nobody / 52% of 247 / -0.3 |
| tempo+4%_pitch_kept_aac128 | 20s | nobody / 51% of 164 / 1.4 | nobody / 43% of 164 / -0.0 | nobody / 57% of 164 / -1.5 | nobody / 48% of 164 / 0.5 |
| tempo+4%_pitch_kept_aac128 | 10s | nobody / 52% of 80 / -0.3 | nobody / 49% of 80 / -1.7 | nobody / 62% of 80 / 0.1 | nobody / 49% of 80 / -0.7 |
| tempo-4%_pitch_kept_aac128 | whole | nobody / 49% of 474 / 0.1 | nobody / 51% of 474 / 1.7 | nobody / 49% of 474 / 0.8 | nobody / 51% of 474 / -1.2 |
| tempo-4%_pitch_kept_aac128 | 30s | nobody / 49% of 228 / -0.7 | nobody / 49% of 228 / -0.3 | nobody / 46% of 228 / -1.0 | nobody / 50% of 228 / 0.6 |
| tempo-4%_pitch_kept_aac128 | 20s | nobody / 56% of 151 / 0.3 | nobody / 52% of 151 / 0.8 | nobody / 55% of 151 / 1.1 | nobody / 46% of 151 / 0.3 |
| tempo-4%_pitch_kept_aac128 | 10s | nobody / 50% of 74 / 0.7 | nobody / 50% of 74 / 1.3 | nobody / 54% of 74 / -0.3 | nobody / 51% of 74 / -1.3 |
| excerpt20s_aac128 | whole | r002 / 17% of 157 / 4.6 | nobody / 47% of 157 / 0.6 | r002 / 12% of 157 / 9.9 | nobody / 17% of 157 / 1.6 |
| excerpt10s_aac128 | whole | nobody / 12% of 77 / 1.6 | nobody / 42% of 77 / 0.7 | r002 / 8% of 77 / 5.1 | nobody / 48% of 77 / -1.4 |
| room_noise30dB_aac64 | whole | nobody / 50% of 475 / 1.5 | nobody / 51% of 475 / 1.1 | nobody / 50% of 475 / -0.4 | nobody / 52% of 475 / 1.4 |
| room_noise30dB_aac64 | 30s | nobody / 47% of 238 / 0.8 | nobody / 50% of 238 / 0.7 | nobody / 47% of 238 / 0.2 | nobody / 49% of 238 / 1.1 |
| room_noise30dB_aac64 | 20s | nobody / 43% of 158 / 0.3 | nobody / 54% of 158 / 1.0 | nobody / 57% of 158 / 1.8 | nobody / 51% of 158 / 1.3 |
| room_noise30dB_aac64 | 10s | nobody / 45% of 78 / -0.4 | nobody / 40% of 78 / -1.0 | nobody / 50% of 78 / -0.0 | nobody / 51% of 78 / 2.5 |
| room_noise20dB_aac64 | whole | nobody / 52% of 475 / 0.2 | nobody / 49% of 475 / -1.1 | nobody / 48% of 475 / 1.0 | nobody / 49% of 475 / -0.7 |
| room_noise20dB_aac64 | 30s | nobody / 50% of 238 / 0.3 | nobody / 50% of 238 / -1.1 | nobody / 44% of 238 / 1.6 | nobody / 49% of 238 / -0.2 |
| room_noise20dB_aac64 | 20s | nobody / 46% of 158 / -0.8 | nobody / 51% of 158 / -0.1 | nobody / 48% of 158 / -0.5 | nobody / 54% of 158 / -0.1 |
| room_noise20dB_aac64 | 10s | nobody / 37% of 78 / 0.7 | nobody / 51% of 78 / 1.8 | nobody / 55% of 78 / -1.9 | nobody / 51% of 78 / -1.4 |
| room_noise10dB_aac64 | whole | nobody / 46% of 475 / 1.2 | nobody / 48% of 475 / -0.1 | nobody / 51% of 475 / -0.4 | nobody / 49% of 475 / 0.1 |
| room_noise10dB_aac64 | 30s | nobody / 47% of 238 / -0.5 | nobody / 46% of 238 / 1.3 | nobody / 55% of 238 / 0.4 | nobody / 47% of 238 / 0.1 |
| room_noise10dB_aac64 | 20s | nobody / 45% of 158 / 0.3 | nobody / 47% of 158 / 1.1 | nobody / 51% of 158 / 0.1 | nobody / 54% of 158 / 0.6 |
| room_noise10dB_aac64 | 10s | nobody / 45% of 78 / -0.2 | nobody / 53% of 78 / -0.1 | nobody / 55% of 78 / 0.3 | nobody / 53% of 78 / 1.3 |
| control_unmarked_aac128 | whole | nobody / 47% of 477 / -0.4 | nobody / 51% of 477 / 0.4 | nobody / 50% of 477 / 0.8 | nobody / 50% of 477 / -0.0 |
| control_unmarked_aac128 | 30s | nobody / 46% of 237 / 0.9 | nobody / 53% of 237 / 2.1 | nobody / 47% of 237 / 1.7 | nobody / 57% of 237 / -0.7 |
| control_unmarked_aac128 | 20s | nobody / 48% of 157 / -1.6 | nobody / 47% of 157 / 3.2 | nobody / 49% of 157 / 0.2 | nobody / 55% of 157 / -0.2 |
| control_unmarked_aac128 | 10s | nobody / 42% of 77 / 2.0 | nobody / 55% of 77 / -2.2 | nobody / 47% of 77 / 1.9 | nobody / 40% of 77 / -1.8 |
| control_other_key_aac128 | whole | nobody / 47% of 477 / -0.7 | nobody / 51% of 477 / 1.1 | nobody / 49% of 477 / -2.4 | nobody / 49% of 477 / 0.2 |
| control_other_key_aac128 | 30s | nobody / 46% of 237 / 1.4 | nobody / 52% of 237 / 1.4 | nobody / 54% of 237 / 2.2 | nobody / 52% of 237 / 0.2 |
| control_other_key_aac128 | 20s | nobody / 46% of 157 / 1.3 | nobody / 47% of 157 / 0.1 | nobody / 55% of 157 / -1.7 | nobody / 45% of 157 / 0.7 |
| control_other_key_aac128 | 10s | nobody / 42% of 77 / 1.2 | nobody / 49% of 77 / -2.0 | nobody / 45% of 77 / 1.7 | nobody / 52% of 77 / 0.1 |
| mix_r002_r003_aac128 | whole | r002,r003 / 28% of 477 / 6.7 | nobody / 33% of 477 / 2.9 | r002,r003 / 27% of 477 / 5.9 | r002,r003 / 30% of 477 / 4.9 |
| mix_r002_r003_aac128 | 30s | nobody / 23% of 237 / 4.1 | nobody / 53% of 237 / 2.3 | r002,r003 / 26% of 237 / 4.0 | nobody / 29% of 237 / 1.7 |
| mix_r002_r003_aac128 | 20s | nobody / 21% of 157 / 3.4 | nobody / 48% of 157 / 3.0 | nobody / 22% of 157 / 3.0 | nobody / 50% of 157 / 0.3 |
| mix_r002_r003_aac128 | 10s | nobody / 22% of 77 / 2.1 | nobody / 45% of 77 / -0.3 | nobody / 25% of 77 / 1.0 | nobody / 51% of 77 / -2.4 |

## Quality and time

| Kind | worst 1 s window | whole | true peak orig -> marked | loudness change | mark 60 s | read 60 s |
|---|---|---|---|---|---|---|
| music | -31.52 dB | -33.38 dB | -7.6 -> -7.6 dBTP | 0.0 LU | 1.01 s | 9.22 s |
| speech | -32.1 dB | -36.62 dB | -11.2 -> -11.0 dBTP | 0.1 LU | 0.93 s | 6.84 s |
| effects | -42.39 dB | -52.75 dB | -13.0 -> -13.0 dBTP | 0.0 LU | 0.99 s | 8.95 s |
| quiet | -31.43 dB | -34.83 dB | -22.8 -> -22.8 dBTP | 0.0 LU | 0.94 s | 7.47 s |
