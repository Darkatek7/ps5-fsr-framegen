# Worker command stream measurement

The upscaler records into one of four observed worker contexts. The flip hook sees a separate context. The CPU
observations so far leave open how the workers' command chunks reach the GPU and when their commands execute
relative to later writes to the motion-vector texture.

## Run m2 in SDR

1. Use the same game and render settings as m1, with console HDR off. Set `preset=3`, `modo=fsrteste`,
   `frame_gen=1`, `res_pct=60` and `lista_ib=0` in `/data/lpz/config.txt`. Clear any leftover
   `/data/lpz/modo_em_teste` and `/data/lpz/fsr_stream`. With the game closed, stop the old LPZ residents and
   send `lpz_framegen_fsrtest_m2.elf`, then start the game.
2. Load into gameplay, close the LPZ menu, and wait for `mode guard: mode 10 ok` in `/data/lpz/mihawk.txt`.
   The first line should be `fsr: hook variant FSR_HOOK=measure (m2)` and the hook should report
   `582 bytes` and `installed`.
3. While standing still, create the empty file `/data/lpz/fsr_stream`. The trigger is consumed automatically.
   The same request learns raw TLS addresses for one second, verifies and publishes up to eight workers,
   then samples for another second and dumps PM4. Wait for the next new `fsr: stream: done` line before
   triggering again. Allow several seconds for polling, the two windows, and log output.
4. Repeat while turning right, then while turning left. Start the turn just before creating the trigger and
   hold it through the measurement window. Wait for `done` after each request. Up to three distinct workers
   get PM4 dumps per request. Later requests prioritize workers without a previous dump.
5. Send the full `mihawk.txt` from this run. Keep the startup lines and all three blocks, including
   `flip context`, `discovery`, verified or refused TLS addresses, `worker ring`, `flip IB scan`,
   `measurement`, the before/after call rows, the raw dwords and PM4 decode, and each `done` line. If the
   game exits early, send the available log and the kernel log for that window.

Each trigger rebuilds the verified set from its own discovery window. A candidate needs readable context fields,
the flip's expected grow routine, its own address as the grow argument, and ordered, aligned command-buffer
pointers with room for its reserved dwords. The first eight that pass are published. Additional candidates
are logged as refused. A worker first seen in the measurement window can be learned by the next trigger. Outside
measurement the hook records only raw TLS for the command stream. Verification assumes the context pages remain
mapped and readable during the one-second window.

Each sampled call reports the span in dwords when the before and after cursors are comparable. A kick or chunk
change can make the count unknown. The injector samples the ring header and one chunk entry for one worker.
It scans at most 128 KiB from the live flip chunk's bottom toward its `up` at the next observed CPU flip
after a worker sample. The log shows both CPU flip counters, how far the packet walk got, and whether a direct
INDIRECT_BUFFER target falls in the recorded worker chunk or covers the apply span. The live chunk can change
during the read or already belong to another frame by the time it is sampled. This scan does not walk nested
IBs, drain the worker ring, follow submission queues, or establish GPU execution order.

## Step 2 — Prove execution with a marker (`FSR_HOOK=marker`, k1)

### What the variant does

Unarmed (or with the kill switch set) the routine is the default's: it publishes the input block and jumps to
apply. Armed, it calls apply, and after apply has returned, on the same thread, it reads the context apply has just
used (`[fs:0 - 0x28]`; before the call it only compares the slot's raw value and never follows it) and appends 24
dwords to that context's command buffer at `up`: three RELEASE_MEM packets in the form the game itself writes in
this stream (`c0064900`, `00000528`: BOTTOM_OF_PIPE_TS, end of pipe, no cache actions). When apply's dispatches are
done, the GPU writes its clock and then a tag into slot `n % 32` of the marker area, and the tag once more as the
newest. The tag is `"MK" << 48 | (LPZ's hist & 0xffff) << 32 | n`. The marker area is the FSR sequence's mark page
from +0x400 (CPU records +0x000, GPU slots +0x400, newest tag +0x600, flip records +0x640; `uphook.h`); LPZ's lists
and the injector use only +0, +0x40, +0x100 and +0x200..0x217 of that page. In this variant LPZ's flip list (FSR
sequence only, `lsfg_build.h`) begins, right after its barrier, by copying the newest tag into its own record
(list `k * 3 + h`) and writing the clock beside it. A marker that ran before the list began is in that record.
The first list to hold marker n, and LPZ's `hist` at the append, give the order. The two clocks give the time
between them.

What is checked before anything is written, all after the call: the slot holds the same context as before the
call; its command buffer is recording (grow routine 0x5399a0, grow argument the context itself, flags bit 0;
a kicked buffer has 0x6546c0 and zero pointers); `bottom <= up <= down <= top`, `up` aligned; free dwords between
`up` and `down` at least 24 + 1024 + the buffer's reserved words (+0x30); LPZ is in stage 5, no stop request,
`pipe_kind` 10 (the FSR test), and its allocation is the one the injector armed for; arming not used up meanwhile
(compare-and-swap). The packets are written, then `up` is advanced by 96 bytes in one store, then the record.
The routine never calls the grow routine. What the game does with `up` afterwards includes the packets: the
kick at 0x15f7180 writes its tail at `up` and records `{bottom, (up - bottom) / 4}` (0x15f73f5..0x15f742f), and the
dispatch writer appends at `up` after checking space itself.

Build: `FSR_SEQ=fg FSR_HOOK=marker tools/fsr/build-test.sh` (a routine of 978 bytes in the 1024 at 0x936B800).
Host test: `tools/fsr/test-mkhook.c` (header comment).

### Console procedure (SDR)

1. Console HDR off. In `/data/lpz/config.txt`: `preset=3`, `modo=fsrteste`, `frame_gen=1`, `res_pct=60`,
   `lista_ib=0`. Delete `/data/lpz/modo_em_teste` and any leftover `/data/lpz/fsr_marker*`. With the game closed,
   kill the old LPZ residents, send `lpz_framegen_fsrtest_k1.elf`, start the game. Restart the game first if an
   earlier build's hook was in it this session (the hook areas must be zero or this build's).
2. Load into gameplay, close LPZ's menu, wait for `mode guard: mode 10 ok` in `/data/lpz/mihawk.txt`. Expected
   before that: first line `fsr: hook variant FSR_HOOK=marker (k1)`, and `fsr: upscaler hook: 978 bytes at
   0x936b800, entry rc=0, now 0x936b800: installed`. Take a screenshot: the picture as with `fg2`.
3. Standing still: create the empty file `/data/lpz/fsr_marker1`. The injector looks once a second, arms one
   append and watches for 3 s. Wait for `fsr: marker: done (disarmed)`. Screenshot.
4. Turning (right stick held): `/data/lpz/fsr_marker10`. 4 s. Wait for `done (disarmed)`. Screenshot.
5. `/data/lpz/fsr_marker_run`: armed without limit, watched for 10 s, then stays armed. Play on for a minute
   or two (screenshots now and then; fast turns), then `/data/lpz/fsr_marker_run` again: another 10 s window
   on the same arming.
6. `/data/lpz/fsr_marker_off`: the kill switch. Expected: `fsr: marker: kill switch set (requested)` and
   `fsr: marker: off: kill 1, armed 0, appends N -> N in the second after`. After that every request is
   refused until the payload is sent again. Closing the game or LPZ's end sets it too (`(LPZ ends)`).
7. Send the whole `mihawk.txt`. If the game dies, the kernel log in 10-second slices from the arming on.

One request at a time: a second one while armed is refused (`still armed`), except `fsr_marker_run` on a running
continuous arming, which only watches. Do not switch LPZ modes while armed (the routine refuses, `STATE`, but the
request's statistics then mean little).

### The log

Per request:

    fsr: marker: armed 1 at CPU flip F; appends so far N; area A (LPZ va V, mark page +0x400)
    fsr: marker: 3000 ms, P polls (0 failed), 90 CPU flips; appends n N+1..N+1 (1); 90 flip list records
    fsr: marker n=..: context C, packets at dword D of the chunk, flags 0x8001, hist H, CPU flip F at the append
    fsr: marker n=..:   executed (GPU clock T), once; seen at CPU flip F2 (+k after the append)
    fsr: marker n=..:   x ms after the start of the flip list before it (list i, which had n=..)
    fsr: marker n=..:   first flip list to have it: list i (k, h), y ms after the marker: the list of the next flip after the append
    fsr: marker: flip list i (k, h) began at GPU clock T with n=.. (CPU flip ..)       (the first 12 records)
    fsr: marker: summary: 1 appended, 1 executed once, 0 more than once, 0 not seen; first list to have it: next flip 1, ...
    fsr: marker: apply returns to 0x... in the game (what its caller does next with the buffer)
    fsr: marker: done (disarmed)

The expectation from the m2 measurement: packets at dword 199 of the chunk (102 before apply plus its 97), flags
0x8001. "First list to have it" compares the list's `h` with `hist % 3` at the append: `next flip` means the
marker ran before the list of the first flip after the append, `one later` that it did not. A lag of three or
more flips would alias to these; the GPU time printed beside it tells. `CLOCK ORDER DISAGREES` means a list held
the tag although its clock is older than the marker's: the marker ran again later (or the clocks are not
comparable). `MORE THAN ONCE` means the slot's clock was rewritten with the same tag: the buffer ran again.

Armed calls that appended nothing are counted per reason:

- `the thread's context slot changed during apply or holds no plausible address`: the slot differed after the
  call; nothing was read through it.
- `the context's command buffer is not recording (...)`: grow routine or argument not the recording ones, flags
  bit 0 clear, or pointers out of order or unaligned. A kick inside apply shows here.
- `too little free space between up and down`: fewer than 24 + 1024 + reserved dwords left; the game's grow was
  not called.
- `LPZ's FSR sequence is not live at the published address (...)`: stage not 5, a stop request, another mode,
  or another allocation than the armed one.
- `disarmed by another call while this one checked`: two workers raced for the last allowed append.

`appends n` stuck while armed with no refusal counted means apply was not called (menu, loading).

### What it shows and what it does not

It shows whether the game takes the insert (it runs on, the picture is unchanged), whether each marker is
executed and exactly once, its GPU time after the list before and before the list that first has it, and
whether that list belongs to the next flip after the append. It does not show that the vector texture still
holds this frame's vectors when the marker runs (step 2b), nor that a copy dispatch there would see the right
inputs (step 3). The frame relation is CPU order: "the next flip after the append" is taken to present the
appended frame.

If anything here is in doubt, read-only dumps that settle it (`tools/recon/peek.c`): the caller of apply from the
logged return address (0x100 before, 0x200 after), the grow routine at 0x5399a0 and the closed state's 0x6546c0
(0x400 each), the kick's other paths at 0x15f7ba2 and 0x15f7bc6, and the library's dispatch writer that
0x9368f30 jumps to (0x80058a370, 0x200).

### Step 2b — the vectors at the marker (not built)

Next to the marker, a DMA_DATA of a few KiB of the vector texture's memory (base from the descriptor apply
receives, read by the routine before the call) into the marker area, and the same read again by the flip list.
In SDR both should be equal; in HDR the second should differ (the memory is reused by then) and the first should
be equal to an SDR-like vector block. The raw memory is tiled and compressed, so it compares bytes, not vectors.
Left out of k1: it needs the vector address in the routine, a larger area, and an L2-coherent read, and it is
not needed to answer step 2.

## Step 3 — Copy the vectors right after the upscaler call (`FSR_HOOK=copy`, c1)

Build: `FSR_SEQ=fg FSR_HOOK=copy tools/fsr/build-test.sh` (c3; c1 and c2 were earlier forms of the same). The routine is 1178 bytes at 0x936B750 (right behind LPZ's
4425-byte routine, up to 0x936BC00 where boot3's routine starts; `upinject.h` asserts both ends), so it does not fit
where the other variants sit. Host test: `tools/fsr/test-cphook.c` (header comment). Check: `tools/fsr/check-copy.py`.

### Design, and the evidence for it

**Where the work lives.** The injector prepares the complete insert (one block per copy image, up to 1024 dwords) in
the control area, an image of the FT sequence in LPZ's allocation. After apply has returned, the routine copies the
block of slot `n % 2` into the worker's chunk at `up`, writes `n` into four prepared positions (two of a sync value,
two of the tag), moves `up` past it in one store, and keeps a record. No INDIRECT_BUFFER: the marker run shows that
words placed at that point run once, in order, before the next flip's list; it does not show at which IB level the
worker's chunk runs (the kick chains chunks with IB `chain`, and how the chunks reach the GPU, through the packet ring at
ctx + 0x12130, is not read). A nested IB inside an IB2 would hang the GPU. Inline words depend on nothing more than the
marker proved, cost a 1.7 KiB copy per frame on the game's thread, and need `nwords + 1024 + reserved` free dwords
(the m2 worker had about 29 000). The routine reads nothing from its own pages: the block, its length and the patch
positions are in LPZ's allocation and the routine's control block.

**State.** A dispatch of LPZ's changes 25 compute SH registers (as `lp_emit` and the list prologue in `lsfg_build.h`):
START_X..Z, NUM_THREAD_X..Z, PGM_LO/HI, PGM_RSRC1/2/3, RESOURCE_LIMITS, STATIC_THREAD_MGMT_SE0..3, USER_ACCUM_0..3,
USER_DATA_0..4. The game relies on such registers persisting across packets it does not repeat: in m2's dump apply's
second dispatch sets only USER_DATA_2..3 and uses 0..1 from the first, and its dispatch routine (0xd20b80) writes only
state it marks dirty (notes on `[ctx+0x20]`, `[ctx+0x123b0]`, the callback at `[ctx+0x121a0]`). So the game keeps a CPU
shadow of what the GPU holds, and the insert must leave every register exactly as it found it; then that shadow is
still right and nothing needs to be marked dirty. The block saves all 25 and TMPRING_SIZE with COPY_DATA register ->
memory (LPZ's own TMPRING save, `lsfg_build.h`), sets the copy's values with SET_SH_REG, dispatches, waits for it
(CS_PARTIAL_FLUSH), waits for its own sync value (RELEASE_MEM end of pipe + WAIT_REG_MEM, as LPZ's barrier, in the
control area, never LPZ's mark page) and PFP_SYNC_ME, then puts the saved values back with LOAD_SH_REG_INDEX and saves
them once more (S3). The restore reads a table of (register offset, value) pairs, index 0, format 1: the packet and table
form the game itself uses before every dispatch. The block fills the table's value words with a second save of the
game's registers (COPY_DATA register -> memory) before it writes any register; the injector writes the offsets. One
LOAD_SH_REG_INDEX per register with a count of 2 (whether the count is in dwords or in pairs is not known; either way
every register gets its own value back: `fsr_cp_restore`). c2 used LOAD_SH_REG and S3 came back wrong: that packet
loads from address + 4 * register offset, and it makes the address the base of the CP's register shadow, so from then
on every SH register the game set was written into the control area (seen with `peek.c`). Not restored, because no packet relies on them: COMPUTE_DISPATCH_INITIATOR and
COMPUTE_DIM_X..Z, which every DISPATCH_* writes itself. TMPRING is saved but not written (rawmvf needs no scratch).
PFP_SYNC_ME is a graphics-queue packet: the worker's buffers belong to the same command buffer class as the flip's
(grow routine 0x5399a0), and the library that writes into it also emits draws and SET_CONTEXT_REG (0x69, 0x2d, 0x27 in
`p_80058a000_6000.dis`), so it is taken to be a graphics queue. Stage s runs it before any register is written.
What the game's LOAD_SH_REG_INDEX (0x63, offset-and-data pairs, 10 dwords) loads before each dispatch is not known
from the dumps; stage s reads the pairs from the game's memory and logs them.

**Cache and order.** Before the copy: CS_PARTIAL_FLUSH (apply's dispatches, which read the vectors, are done) and
ACQUIRE_MEM invalidating K$, L0 and GL1 (LPZ's form). After it: CS_PARTIAL_FLUSH, so nothing of the game that follows
(in HDR: whatever reuses the texture's memory) can start before the copy has read it. The tag is written by a
RELEASE_MEM at end of pipe with LPZ's barrier event and GL2 write-back, after the copy and the saves, so a tag in memory
means the image is in memory. LPZ's flip list copies both images' tags into its record when it begins (after its own
barrier, before its ACQUIRE_MEM), so a list knows which copy was done before it started; the capture section does the
same into a record of its own. The marker run's order (worker words before the next flip's list) is CPU order and
one queue; that the copy's writes are visible to the flip list rests on that order plus the write-back, and is what
the capture checks.

**Destination.** Two copy images (2304x1296, the RG16F bits in RGBA8 like rawmvf's captures, kept 8-bit in HDR) and
the control area: +22.9 MiB. With `FSR_CAP=dilate,gfield` (the copy build's default) the sequence stays 222 MiB, a
256 MiB cut. Append n writes image `n % 2`, tag `"CP" << 48 | slot << 32 | n`. In steady state the copy of frame k
runs before the list of flip k and copy k + 1 writes the other image, so the image list k reads is not written under
it. After arming, a copy can come two flips late; a dropped frame means a list finds an older tag. A consumer could
take the newest tag at its list's start, use that image, and skip FSR when the tag is not newer than the one the list
before used; c4 (step 4) does not: it has one image, which FSR reads every frame (what that gives up is said there).

**Verification.** Capture in SDR, where the flip still sees the vectors: `fsr_copy_cap` arms one copy that also asks
LPZ for a capture, so the capture section runs in the list of the next flip after the append; it reads the game's
texture through the scan's descriptor (`game_vectors`) while the copy read it through the descriptor apply was handed.
`check-copy.py` compares the two texel by texel and judges the early copy as a vector field (check-mv.py's tests on the
captured frame windows). Legitimate differences: the game writing the texture again between the upscaler and the flip
(nothing does in SDR as far as the two reads at the flip showed: equal in every texel), or the copy not being of the
frame the capture read (the capture record then shows an older tag, and the log says so).

**GPU time.** The copy reads 11.9 MB through the texture unit (DCC decompressed) and writes 11.9 MB: at the PS5's
448 GB/s about 0.05 ms, realistically 0.1 to 0.2 ms; with the waits (apply's dispatches, ours), 52 confirmed register
saves and one L2 write-back, 0.2 to 0.5 ms are expected. The block clocks itself before the S1 saves and after the
dispatch's wait ("GPU time between the clocks"); the game's frame time and LPZ's "GPU our list" show the rest.

### The stages

| request file (`/data/lpz/`) | stage | appends | needs | words per block |
|---|---|---|---|---|
| `fsr_copy_s1`, `fsr_copy_s10` | s: save registers, sync, PFP_SYNC_ME, tag; nothing written to a register | 1, 10 | -, s1 | 209 |
| `fsr_copy_r1`, `fsr_copy_r10` | r: s + the restore's table, set the copy's registers, save (S2), restore, save (S3); no dispatch | 1, 10 | s10, r1 | 841 |
| `fsr_copy_c1`, `fsr_copy_c10` | c: the copy (S1, the table, set, dispatch, wait, restore, S3) | 1, 10 | r10, c1 | 690 |
| `fsr_copy_cap` | c, one append, and LPZ's capture in the next flip's list; files to `/data/lpz/fsr/` | 1 | c1 | 690 |
| `fsr_copy_run` | c, continuous (a second request only watches) | all | c10 | 690 |
| `fsr_copy_auto` | s1, s10, r1, r10, c1, c10, run in turn, each after the one before passed (below) | | - | |
| `fsr_copy_off` | kill switch | | | |

A request is refused until the one before it in the ladder has passed in this injector's life. A request that fails a
check sets the kill switch (`kill switch set (a check failed)`); from then on the routine is the pass-through jump and
every request is refused until the payload is sent again. A request with fewer appends than asked for and nothing
wrong (no call of apply: menu, loading) is INCOMPLETE and changes nothing.

`fsr_copy_auto` runs the ladder and then `run` in one request: a stage already passed in this injector's life is skipped
(`fsr: copy: auto: s1 passed before, skipped`), an incomplete one (or one that saw no call of the upscaler) is asked again
after 2 s, up to five times, a failed one ends it with the kill switch as above, a refused one ends it too. Every stage
writes its own lines (`fsr: copy: auto: s1`, its block, `done (s1 passed)`), and the request ends with
`fsr: copy: done (auto passed; still armed: fsr_copy_off ends it)` or `fsr: copy: done (auto stopped at <stage>:
incomplete|FAILED|refused)`. It takes about 35 s, in which the injector's main loop does nothing else.

The watch arms the routine itself, after its first read and right before its first poll, and writes nothing to the log
while it polls (the log is unbuffered, and a chunk is the game's again a few flips after an append: c1 armed first and
logged, its first poll came 100 ms and more after the append and read the words from a reused chunk). The words at `up`
are read only in a poll at most one CPU flip after the append; later is "not read", which fails nothing. Every request first watches the upscaler
for 500 ms, checks that its motion vector texture is 2304x1296 format 29, rebuilds LPZ's tables so that the copy pass'
table holds that descriptor, compares the table in memory with the one built, and writes and reads back the blocks.
The routine refuses an append when apply was handed another descriptor.

Checks per append: the inserted words read back from the chunk as built (with n); the tag seen exactly once (the
second clock rewritten means it ran again; counted only when the same new second clock is seen in two polls while the
slot's tag and sync are still n. Run 34's continuous request counted two appends as run twice: append n + 2 writes the
same slot two frames later, c0 and c1 first and its tag last, and a poll between them saw tag n with a new clock. Such an
append finishes within microseconds and its sync and tag end the comparison; `test-cphook.c` pauses a block there);
with continuous arming the last three appends of the window are not judged (they may not have run or been seen yet;
the summary says how many were left out); s: S1 logged, against the registers the 128 words before the first insert
set (USER_DATA from apply's SET_SH_REG; the LOAD_SH_REG_INDEX pairs read from the game); r: S2 equal to the copy's
values in all 25 registers (the reads see what was written) and S3 equal to S1 (the restore works); c: S3 equal to S1.

### Console procedure (SDR)

1. Console HDR off. In `/data/lpz/config.txt`: `preset=3`, `modo=fsrteste`, `frame_gen=1`, `res_pct=60`, `lista_ib=0`.
   Delete `/data/lpz/modo_em_teste`, any leftover `/data/lpz/fsr_copy*`, and `/data/lpz/fsr/`. With the game closed,
   kill the old LPZ residents, send `lpz_framegen_fsrtest_c3.elf`, start the game. **Restart the game first if another
   build's hook was in it this session**: the copy routine needs 0x936B750..0x936BC00 zero (otherwise `fsr: the code
   area at 0x936b750 is not free` and no hook).
2. Gameplay, LPZ's menu closed, wait for `mode guard: mode 10 ok`. Expected before: first line `fsr: hook variant
   FSR_HOOK=copy (c3)`, then `fsr: upscaler hook: 1178 bytes at 0x936b750, entry rc=0, now 0x936b750: installed`.
   Screenshot: the picture as with `fg2`.
3. Standing still: `fsr_copy_s1`. Wait for `fsr: copy: done (s1 passed)` (about 4 s). Then `fsr_copy_s10`.
   Screenshot after each.
4. `fsr_copy_r1`, then `fsr_copy_r10` while turning (right stick held). Screenshot after each: an r request writes
   registers and puts them back; a wrong value would show as a broken picture or a crash.
5. `fsr_copy_c1`, then `fsr_copy_c10` while turning. Screenshot.
6. Turning: `fsr_copy_cap`. Wait for `fsr: copy: cap: files written` and `done (cap passed)`. Download
   `/data/lpz/fsr/` and run `tools/fsr/check-copy.py <folder> c3-manifest.json` in the `ps5fg-shaders` image. Twice
   more, once standing still. Delete the files on the console afterwards.
7. `fsr_copy_run`, play a minute or two with fast turns (screenshots now and then), `fsr_copy_run` again (another
   10 s watch), then `fsr_copy_off`: `fsr: copy: off: kill 1, armed 0, appends N -> N in the second after`.
8. Send the whole `mihawk.txt`. If the game dies: the kernel log in 10-second slices from the request on, and which
   request it was.

### The log

    fsr: copy: s1 armed: stage s, 209 words a block (patched at 189 196 206), one append at CPU flip F; appends so far N; control area A, images I0 I1   (c4: I0 twice)
    fsr: copy: the 128 dwords before the first insert, packets from dword D (opcode and length): 49(8) 79(4) 3c(7) ... 76(4) 15(5)    (s only)
    fsr: copy:   LOAD_SH_REG_INDEX at dword D: index 0, from 0x..., format 1, offset 0, 10 dwords: ...                          (s only)
    fsr: copy: registers the game set or loaded in these words that S1 holds: 4 equal, 0 different                               (s only)
    fsr: copy: 3000 ms, P polls (0 failed), 90 CPU flips; appends n N+1..N+1 (1); 90 flip list records
    fsr: copy n=..: context C, words at dword 199 of the chunk (read back as built), flags 0x8001, hist H, CPU flip F
    fsr: copy n=..:   executed once, T ms from the first clock to the second; S1 against the first append's: k different[; S2 against the copy's values: 0 different][; S3 against S1: 0 different]
    fsr: copy n=..:   first flip list to have it: list i, x ms after its second clock: the list of the next flip after the append
    fsr: copy: registers of n=.. (S1 the game's after apply, ...):      one line per register: 0xb810 START_X  S1 ...  [S2 ... (set ...)]  [S3 ...]
    fsr: copy: summary: 1 appended, 1 executed once, 0 more than once, 0 not seen; words read back as built 1, not as built 0; appends with a register check failed 0; first list to have it: next flip 1, ...; GPU time between the clocks a / b / c ms (min / mean / max); ...: PASS
    fsr: copy: apply returns to 0x3c4295e in the game
    fsr: copy: done (s1 passed)

Expected: words at dword 199 (as the marker's), S1 equal to what apply's SET_SH_REG set (USER_DATA_0..3: 0x07f39790,
0x10, a pointer, 0x10 in m2's dump), S1 differing between appends only in registers that hold per-frame pointers (and
possibly not at all), r: `S2 ... 0 different; S3 ... 0 different`. A register listed `DIFFERENT` in r's S2 column does
not read back what was written (a masked field, or a register the CP does not read through COPY_DATA): the request
fails and the kill switch is set; send the log. For `cap`: `fsr: copy: cap: copy n=.. in image s; the capture section
found the copies n=..: the copy ran before the capture read the texture`.

Armed calls that appended nothing are counted per reason, as the marker's: `context slot changed`, `not recording`,
`too little free space`, `LPZ's FSR sequence is not live (... or block)`, `apply was handed another motion vector
descriptor than the one the copy's table holds` (the game switched textures: resolution, a menu with its own view),
`disarmed by another call`.

### What the run will and will not show

It shows whether the game takes an insert that writes and restores 25 compute registers and dispatches a kernel of
ours in its worker's command buffer (it runs on, the picture is unchanged, every register reads back as it was), what
the copy costs on the GPU, and, in SDR, whether the copy equals the texture as the flip reads it. It does not show that
the copy holds valid vectors in HDR (step 4), that the restore is right for state the CP keeps outside the registers
read here, that nothing in the game reads COMPUTE_DIM or the initiator after apply, or anything about the frames in
between the requests. A crash in r or c with S3 equal to S1 in the requests before would point at state outside the 25
registers.

## Step 4 — FSR reads the copy (`FSR_MV=copy`, c4), then HDR

Build: `FSR_SEQ=fg FSR_HOOK=copy FSR_MV=copy tools/fsr/build-test.sh`. The routine in the game is c3's, byte for byte
(1178 bytes at 0x936B750); the injector is c3's with the watcher of step 3 and `fsr_copy_auto`. Host test:
`tools/fsr/test-cphook.c` built with `-DTEST_FEED` as well. Checks: `tools/fsr/check-copy.py`, `tools/fsr/check-fg.py`.

### What changes in the sequence (`tools/fsr/sequence.py`)

- **One copy image.** Every append writes copy image 0 through the one copy pass and its table (`fsr_copy.h` has
  `FSR_CP_IMG1 == FSR_CP_IMG0`, `FSR_CP_PASS1 == FSR_CP_PASS0` and `FSR_CP_FEED 1`). The records, the tags, the clocks and
  the saved registers stay per slot `n % 2`, so the watcher and its checks are step 3's.
- **FSR reads it as RG16F.** rawmvf stores the bits of the RG16F texels into an RGBA8 linear image (8-bit in HDR too: it
  is a capture image in LPZ's sense). A second image entry describes the same memory as what it holds: same offset,
  linear, format 16_16_FLOAT (29), no size of its own (`FSR_CP_ALIAS`, the manifest's `early_vectors.0.rg16f`), with
  `lp_image_desc`'s channel selects X, Y, 0, 1 for 16_16 formats. FSR's `game_vectors` is that alias in place of the scan's
  texture (-20). Every FSR pass that read -20 (`fi_reconstruct_and_dilate`) reads the alias.
- **Zero at upload.** `lsfg_upload` (main.c, `FSR_CP_FEED` only) writes zeros into image 0 (`upload fsr copy image (zeros)`),
  so FSR interpolates without game motion until the first copy.
- **Capture.** `game_vectors` is rawmvf reading the alias in the capture section: the copy as FSR's passes read it, which
  `check-fg.py` feeds to its stages. `flip_vectors` (new) is rawmvf reading the scan's texture (-20) at the flip, for
  `check-copy.py` only. Both are bit containers (8-bit in HDR). The capture record (`fsr_cp_tags`) tells which copy the
  section found. The section also copies the record its own list wrote at its start (`FSR_CP_CAPLIST`; the six list
  records are overwritten long before the injector writes the files), and `check-copy.py` compares the two: a copy that
  landed between the list's start, where FSR's passes read the image, and the capture section fails the capture.
- Size: 222 MiB, as c3 (one copy image less, `flip_vectors` more), a 256 MiB cut.

### What it gives up (not built around)

- **One image is written while it may be read.** Step 3 kept two images so that the image list k reads is never written
  under it. Here copy k + 1 writes the image the FSR passes of flip k read. That is harmless only if the worker's words of
  frame k + 1 run after LPZ's list of flip k ends. The marker run showed CPU order and one queue (worker words before the
  next flip's list, 1.3 to 3.7 ms ahead of it), not that the worker's buffer cannot run while LPZ's list runs. The capture
  shows a copy that landed while FSR's passes ran: `check-copy.py` says `a copy LANDED while FSR's passes ran` and fails.
- **Stale vectors.** FSR reads whatever image 0 holds: zeros until the first copy; after `c1`, `c10` or `cap` the last
  copy's vectors until `run` arms the copy again; after `fsr_copy_off`, the kill switch, LPZ's end, or while the game does
  not call its upscaler (menus), the last copy's. Expect wrong motion on screen in those times. A consumer that skips FSR
  when the newest tag is not newer than the last one (step 3, "Destination") is not built.
- The colour is still the stored signal read as if it were sRGB (transfer function 0), in HDR too.

### Console procedure, SDR first

1. Console HDR off. In `/data/lpz/config.txt`: `preset=3`, `modo=fsrteste`, `frame_gen=1`, `res_pct=60`, `lista_ib=0`.
   Delete `/data/lpz/modo_em_teste`, any leftover `/data/lpz/fsr_copy*`, and `/data/lpz/fsr/`. With the game closed, kill
   the old LPZ residents, send `lpz_framegen_fsrtest_c4.elf`, start the game. Restart the game first if another build's
   hook was in it this session.
2. Gameplay, LPZ's menu closed, wait for `mode guard: mode 10 ok`. Expected before: first line `fsr: hook variant
   FSR_HOOK=copy (c4, FSR reads the copy)`, `upload fsr copy image (zeros) 11993088 bytes -> ... rc=0`, and `fsr: upscaler
   hook: 1178 bytes at 0x936b750, entry rc=0, now 0x936b750: installed`. Screenshot: without a copy FSR has no game motion
   (more double contours in motion than with `fg2`; still no blocks or holes).
3. `/data/lpz/fsr_copy_auto`, turning (right stick held) for most of it. Wait for `fsr: copy: done (auto passed; still
   armed: fsr_copy_off ends it)` (about 35 s). Every stage's `summary: ... : PASS`; `run`'s summary ends with `the last 3
   appends of the window not judged`. Screenshots while turning: the picture as with `fg2` (FSR now has the game's motion).
4. Turning: create `/data/lpz/capturar` (with `run` armed; `fsr_copy_cap` is refused while armed). Download
   `/data/lpz/fsr/`, then in the `ps5fg-shaders` image:
   - `tools/fsr/check-copy.py <folder> c4-manifest.json`: `RESULT: PASS: the early copy equals the texture as read at the
     flip in every texel; early copy is a vector field; flip read is a vector field`. The alias read equals the flip read
     in every texel: this also proves the RG16F alias descriptor. The flip list's line must say `the same copy FSR's passes
     read`; the dumped image holds a later copy (the control).
   - `tools/fsr/check-fg.py <folder> c4-manifest.json`: `FSR_MV=copy: ...`, then `dilate ok`, `gfield ok`.
   Twice more, once standing still (then "inconclusive" and "NOT judged a vector field" are expected). Delete the files on
   the console afterwards.
5. `fsr_copy_run` again (a 10 s watch), then `fsr_copy_off`.

### Then HDR

6. Close the game, kill the residents, switch the console's HDR on (`hdr=0` must not be in the config), send the same
   payload, start the game, wait for `mode guard: mode 10 ok` (same first lines as in 2). No screenshots in HDR.
7. `fsr_copy_auto` as in 3; the same lines are expected (the copy does not depend on the display's format).
8. Turning: `/data/lpz/capturar`, then
   - `tools/fsr/check-copy.py --hdr <folder> c4-manifest.json`: `RESULT: PASS (HDR): early copy is a vector field, flip
     read is not: the expected HDR outcome`. If it says the flip read is a vector field too, the console was not in HDR.
   - `tools/fsr/check-fg.py --hdr <folder> c4-manifest.json` (the frames are 10-bit there: without `--hdr` it stops and
     says so): `dilate ok`; `gfield` ok, or inconclusive with `the field passes only by gfield_model, whose console filter
     was fitted to an 8-bit capture: not validated on 10-bit frames`.
   Twice more. Look at the screen while turning: FSR's picture should no longer show the garbage of the flip-time vectors.
9. `fsr_copy_off`, then send the whole `mihawk.txt`. If the game dies: the kernel log in 10-second slices from the request
   on, and which request it was.

## Step 5 — the HUD (`FSR_HUD=layer`, c5)

Build: `FSR_SEQ=fg FSR_HOOK=copy FSR_MV=copy FSR_HUD=layer tools/fsr/build-test.sh`. Everything of step 4 stays (the
routine in the game is c3's, byte for byte); what changes is two of FSR's kernels, one binding, the capture and two
injector lines behind `-DFSR_HUD_LAYER`. Checks: `tools/fsr/check-hud.py`.

### Why

FSR's interpolation moves every pixel by the game's vectors. The HUD is in the final frames but not in the vectors (they
are the scene's under it), so on a camera turn the HUD's pixels are carried along with the scene, and the pixels next to
it take colour from the HUD of the previous or the current frame: the money display doubled and displaced, as seen on
the screen. FSR's own remedy needs a HUD-less colour in the display's format, which this game does not offer in HDR. It
does have a HUD layer: a 3840x2160 RGBA8 texture, black and transparent away from the HUD, LPZ's `-22` (the injector's
first "scene without HUD" candidate, which LPZ's Guard reads with the same test).

### Design (`tools/fsr/ffx-hud.patch`, build.py groups `fih` and `fihm`)

`IsHudPixel(p)`: the layer's texel at the display pixel p, clamped to the display, has a channel above 0.02. The current
frame's layer stands for both frames: the HUD is assumed not to move between them.

- **`fi_interpolate`** (console: `fi_interpolate_atlas_hud`, 14 bindings): an output pixel on the HUD is the current
  frame's pixel with inpainting weight 0, so `fi_inpainting` leaves it as it is. Elsewhere, every bilinear tap of a warped
  sample (`SampleTextureBilinear`, the game-vector and the optical-flow samples of both frames) that lies on the HUD is
  left out like a tap outside the picture. A frame whose every tap is gone that way counts as rejected by the
  disocclusion mask for that frame (`fDisocclusionFactor.x` or `.y` 0): the pixel comes from the other frame, and from
  inpainting when both are gone. When both flow-compensated samples are gone, the flow's colour (black) gets no weight.
- **`fi_compute_inpainting_pyramid`** (console: `..._atlas_hud`, 8 bindings): a HUD pixel of the output gives the
  pyramid no weight, so inpainting does not spread the HUD into the holes beside it.
- Cost: one fetch of the layer per output pixel and one per bilinear tap (16), so up to 17 fetches a pixel more in the
  interpolation (fewer on the HUD, which returns early), one per source texel in the pyramid. Not measured.
- Without a layer (`g_ext_addr[2] == 0`) the injector binds the zero image there, as for every missing game texture, and
  with `-DFSR_HUD_LAYER` (c5 only) with every channel select 0: reads 0, "no HUD". Then the HUD variant is the stock
  pass: on the PC it gives the stock picture bit for bit with an empty layer.

What is left that can still carry HUD colour: the optical flow sees the HUD in both frames (a static HUD pulls the flow
near it towards zero; its samples on the HUD are left out, but the flow's vectors next to it are worse); the
priorities of the game and optical-flow vector fields compare colours sampled from the frames, HUD included (they rank
vectors, they carry no colour); the layer's soft edge below 0.02, which the frames show faintly; a HUD that moves or
changes between the frames (the previous frame's HUD is assumed to be where the current one is); and a HUD drawn in the
frames but not in the layer.

### On the PC (2026-12-01)

`tools/fsr/check-hud.py --pc` on the SDR `in` capture of 2026-11-30 (a camera turn; 8 render pixels of motion in the
median at the top right), with a synthetic HUD (two rows of glyph blocks with holes, round icons, a black half-transparent
shadow, soft edges) drawn into both frames and into a layer, the whole chain on lavapipe, judged on the console's window:

| | stock passes | HUD variant |
|---|---|---|
| mask pixels equal to the current frame | 15.96% | 100.00% |
| excess next to the HUD where the warp lands on it (8-bit codes) | 98.08 | 10.72 |
| the same in the control area | 14.68 | 14.68 |
| ghost | 6.68 (doubled HUD) | 0.73 |

The pictures show the doubled glyphs and icons of the stock pass and none with the variant. Against the stock picture the
variant changes pixels on the HUD and within 32 pixels of it only (none farther away by more than 4 codes). With an
empty layer it gives the stock picture bit for bit, and the console's kernels (`*_atlas_hud`) give what the PC's
(`*_hud`) give on the same inputs, bit for bit (the interpolation, and every level of the colour pyramid). The
self-test's synthetic window: ghost 4.5 for the modelled stock pass, 1.0 for the variant's rule (3.6 and 1.0 at 122
pixels a frame).

### The capture (`FSR_CAP=hud`, the default with `FSR_HUD=layer`)

A window flush with the display's top right (where the money display is), 1536 wide and as high as the 220 MiB allow
(1024): the previous and the current frame and the generated frame as written (after inpainting), copies of display
buffers (10-bit words in HDR), and the HUD layer through `hud_window` (`tools/fsr/hud_window.comp`, group `hc`: the
game's descriptor, alpha included, into a capture image: RGBA8 in HDR too). Plus the game's vectors as FSR read them (the
copy, through its alias) and the depth, whole. No `flip_vectors` and no stage of `fgcap.py`: `check-copy.py` and
`check-fg.py` do not judge a c5 capture. 222 MiB, a 256 MiB cut.

`FSR_CAP=screen` (2026-12-01, s1; with `FSR_HUD=layer`) takes the whole screen instead, at every second pixel: texel
(2x, 2y) of the previous, current and generated frame and of the HUD layer, 1920x1080 each, read by `screen_step`
(`tools/fsr/screen_step.comp`, group `hc`: `texelFetch`, no filter; the frames through the display buffers'
descriptors into images that are not capture images, so in HDR each stored word is the display's own), and the game's
vectors as FSR read them; no depth (no room). Manifest: `capture: screen`, each picture with `step: 2`. The release list
plus that: 220 MiB, a 256 MiB cut, 2325 words. `tools/fsr/check-screen.py [--hdr] <folder> <manifest> [--png <dir>]`
lists every region of the layer's coverage (output equal to current, to previous, neither; previous against current),
static content with contrast the layer does not cover where the vectors move, and a per-tile trouble map (a hint).
The kernel equals `src[2y, 2x]` on lavapipe for RGBA8 and 2:10:10:10; not run on the console yet.

### Console procedure

As step 4, with `lpz_framegen_fsrtest_c5.elf`:
1. Delete `modo_em_teste`, `fsr_copy*` and `/data/lpz/fsr/`; send c5 with the game closed; start the game; first line
   `fsr: hook variant FSR_HOOK=copy (c5, FSR reads the copy, HUD layer)`. The injector's scan line `scene without
   HUD? candidate 0: ... format 56` names the layer; without it FSR runs as c4.
2. `/data/lpz/fsr_copy_auto`, turning, until `fsr: copy: done`.
3. Turning with the money display on screen: `/data/lpz/capturar`, download `/data/lpz/fsr/`, then in the `ps5fg-shaders`
   image `tools/fsr/check-hud.py [--hdr] <folder> c5-manifest.json --png <dir>`. Expected: `layer: ... -> a HUD`, `inside:
   ... -> the current frame`, `ghost ... -> no more HUD colour next to the HUD than elsewhere`. "empty" or "not a HUD"
   means the layer does not hold the HUD when LPZ's list runs: then the variant changes nothing (or the wrong pixels).
4. Twice more, then the same in HDR. Look at the screen while turning. Delete the files on the console.

## Step 6 — c6: armed without a trigger file, the copy cleared after use, a profile, the edge line

c5 plus four things, all behind `LPZ_FSR` and the copy variant's defines. Build:
`FSR_SEQ=fg FSR_HOOK=copy FSR_MV=copy FSR_HUD=layer FSR_EDGE=1 tools/fsr/build-test.sh` (and `FSR_PROF=1` for the
profiling build). The upscaler hook is the c5 routine, byte for byte (1178 bytes at 0x936B750).

**c6 stopped the GPU on the console** (runs 39 and 40, below in "Step 6b"); its pieces now come apart with build
options, and the procedure at the end of this step is superseded by step 6b's.

### Armed automatically (`fsr_copy_tick`, `tools/fsr/upinject.h`)

The injector's main loop calls it once a second. It does nothing until both hold:
- LPZ's mode guard has passed (`modo_em_teste` gone, the mode's 15 s over);
- the upscaler is called steadily: for `FSR_CA_STEADY` (3) seconds in a row at least `FSR_CA_RATE` (20) calls a
  second, and apply's motion vector descriptor is 2304x1296, format 29 (RG16F), the same as the second before. While
  it waits it logs the calls and the descriptor every 30 s. "No calls" (menus, a pause, loading) means waiting, never
  the kill switch.

Then it runs the ladder s1, s10, r1, r10, c1, c10 and the continuous window, one stage per tick, so the main loop goes
on between them (c4's `fsr_copy_auto` blocked it for about 100 s); a stage itself still holds the loop for its window,
1.5 to 3 s. Before the first block it creates
`/data/lpz/fsr_copy_em_teste`; once armed and healthy for 20 s with at least 300 appends it removes it. Every stage and
the arming are logged:

```
fsr: copy: auto: waiting for LPZ's mode guard and 3 s of steady calls of the upscaler (20 a second, one descriptor of 2304x1296)
fsr: copy: auto: /data/lpz/fsr_copy_em_teste created
fsr: copy: auto: s1 (t=..)            ... fsr: copy: auto: s1 passed
...
fsr: copy: auto: ARMED (continuous) at t=..; /data/lpz/fsr_copy_em_teste goes when it has run healthy for 20 s
fsr: copy: auto: armed and healthy for 20 s (.. appends since)
fsr: copy: auto: /data/lpz/fsr_copy_em_teste removed
```

- A stage whose window ends with appends that did not run in it (the game paused, or left the upscaler) is
  "incomplete, not failed": asked again after 3 s of steady calls. Only a check that fails sets the kill switch
  (`FAILED: off, the kill switch is set; ... kept`); the guard file then stays, so the next start does not arm.
- A refused stage (the injector's own checks before any write) is asked again in 10 s, five times at most.
- Found at the start, the guard file stops the arming: `NOT arming: /data/lpz/fsr_copy_em_teste exists (an attempt
  before did not finish: a crash inside the ladder?)`.
- `/data/lpz/fsr_copy_off` ends it (the kill switch, as before). `/data/lpz/fsr_copy_auto` forces a new attempt and
  removes the guard file; it is refused while the kill switch is set (send the payload again). With
  `/data/lpz/fsr_copy_noauto` present at the start the trigger files work as in c5 and nothing arms by itself.
- Once armed, a pause changes nothing: the copy goes on when the calls come back. If apply is handed another
  descriptor (a refusal counted by the routine), the tables are rebuilt and the copy armed again, or it goes off.

### The copy image cleared after its last reader; the fresh count

A `vg_clear` pass at the end of every list zeroes copy image 0 (the one FSR reads through its alias), after the
capture passes too. A list that runs before the next copy lands reads zero vectors, not the vectors of a frame before:
FSR then takes the scene as standing (the flow still runs). Around it the list copies, with COPY_DATA, the copy's tags:
at its start into a record of its own (`FSR_CP_FRESH`, six records: two list slots times three history variants), and
right after the clear into `FSR_CP_CLEARED`, which the next list carries into its record. The injector reads the
records 100 times a second; a list read is *fresh* when the newest tag at its start is newer than the newest tag at
the previous list's clear. Every 10 s:

```
fsr: copy: in F flips L lists seen: a with a fresh copy, b without (zero vectors), c before any copy; d flips not seen
```

How exact: the count is of lists seen, and a record is reused every few flips, so a list whose record is written
again before the next read (more than 10 ms of the loop's sleep) is missed; `d` is the flips not seen. A copy that
lands while a list runs, after its start, is wiped by that list's clear: the next list counts as "without" unless
another copy lands before it, which is what FSR then reads.

### The profile (`FSR_PROF=1`)

The list writes the GPU clock (RELEASE_MEM, 100 MHz) after every pass of the FT sequence outside the capture section,
at the pass's index: mark page + 0x400 + 8 i (LPZ uses up to +0x217; at most 384 passes). Creating `/data/lpz/fsr_prof`
starts a profile; after 200 lists read whole (their start and end clocks new and consistent) the injector writes
`/data/lpz/fsr_prof.txt`:

```
# FSR_PROF: 200 lists; GPU clock at 100 MHz; per pass index of the FT sequence: lists it ran in, mean ms, max ms
pass <index> <lists> <mean ms> <max ms>
...
total <lists> <mean ms> <max ms>
sum_of_passes_per_list <ms>
```

and logs `fsr: prof: /data/lpz/fsr_prof.txt: 200 lists, list X ms mean (Y max), the passes' share Z ms`. A pass's
time is its clock less the latest clock before it in the same list. The manifest has every pass (`passes`: index,
kernel, mode, capture, groups); `tools/fsr/check-prof.py <fsr_prof.txt> <manifest>` labels the indices and sums them
by group. The clocks add one RELEASE_MEM per pass; the profiling build is for measuring, c6 has none of it. It cannot
be built with `FSR_HOOK=marker` (the same mark page).

### The edge line (`FSR_EDGE=1`, `tools/fsr/ffx-edge.patch`)

The thin line about half the motion inside the edge the picture comes in from is FSR's own behaviour on these frames:
PPSA38500's frames are darker in their two outermost rows and columns (15 to 18% in the outermost, 8 to 9% in the
second), and `fi_interpolate` samples the previous frame at p + v/2 for a game-field entry: where that sample falls
on the last two columns, the dark border is pulled inwards by half the motion. The first stage with the line is
`fi_interpolate` (the game field differs from a border-free run only in priorities, the mask not at all). The patch
treats a band of `FFX_FRAMEINTERPOLATION_EDGE_TEXELS` (2) texels at the colour rect's edge as outside: bilinear taps
there are dropped, a reprojection landing there counts as outside the screen (so the disocclusion and the flow decide
as for any off-screen sample), a side whose taps were all dropped is disoccluded, and the band itself is the current
frame's pixel. On the PC (lavapipe, SDR `in` captures with a camera turn): the line's pixels against the same frame
with repaired borders 2.2 off on average (10.1 with the stock pass), and 1.9 against 10.3 on a second capture; outside
a 40-pixel strip at the edges no pixel changes by more than one code. The console's kernel equals the PC's:
`check-hud.py --pc --edge` (every run with the edge interpolation) gives `fi_interpolate_atlas_hud_edge equals
fi_interpolate_hud_edge: bit for bit`, the HUD variant with an empty layer the stock edge picture bit for bit, and the
HUD judged as in step 5 (inside 100.00% the current frame, ghost 0.78). Not run on the console. `check-hud.py` now
prints an `edge line` measure for a capture: in the band where the line is expected (a quarter to three quarters of
the median horizontal motion inside the right edge) the darkest column of the generated frame and the share of its
rows darker than four pixels to each side, against the current frame's darkest column there. On the c5 captures of
step 5 (stock): 40% against 9%, 83% against 13% (the line at 228 pixels), 4% against 2% (no motion to the right),
42% against 35% (a scene edge in the band). The displaced fragments
(a wire drawn twice) appear with and without the optical flow on the PC: they come from the game-vector path; their
cause is not found and nothing is changed for them.

### What the host test shows (`tools/fsr/test-cphook.c`, `-DTEST_FEED`)

On the PM4 interpreter, with the c6 routine: the guard file blocks the arming and is named in the log until
`fsr_copy_auto`, which removes it; nothing happens before the mode guard; menus (no calls) wait; s1 creates the guard
file; a stage interrupted by a pause is incomplete, asked again, and passes; the ladder arms; healthy after 20 s and 300
appends, the guard file removed; a five-second pause changes nothing and the copy goes on; the fresh count gives
exactly the lists with and without a copy and the flips not seen; `fsr_copy_off` ends it and `fsr_copy_auto` is then
refused; a failed r1 sets the kill switch and keeps the guard file; `fsr_copy_noauto` gives the old behaviour. The
profile's reader on clocks written by hand at its layout: a pass of another history variant (an older clock) not
counted, a list read twice counted once, a torn list not counted, the file's lines exact; `check-prof.py` labels that
file. The interpreter does not run the list's clear or the fresh records' COPY_DATA on a GPU, nor any clock of a real
list.

### Not run on the console

None of step 6. In particular: that the clear runs after FSR's last read and before the next copy (the captures of
step 4 say the copy lands 1.3 to 7 ms before the next list), the fresh count against the flips, the profile's numbers,
the edge kernel on the console (`fi_interpolate_atlas_hud_edge`), and the arming against a real game's menus and
loading screens.

### Console procedure

1. Delete `/data/lpz/modo_em_teste`, `/data/lpz/fsr_copy*`, `/data/lpz/fsr_prof*` and `/data/lpz/fsr/`. Send
   `lpz_framegen_fsrtest_c6prof.elf` with the game closed, start the game. First line: `fsr: hook variant
   FSR_HOOK=copy (c6, FSR reads the copy, armed automatically, the copy image cleared after use, HUD layer,
   FSR_EDGE=1, FSR_PROF=1)`. Note the list's words from the log (`LSFG lists: ... words`): c5 had 2309; c6 adds the
   clear and the fresh records, c6prof one RELEASE_MEM a pass (a list's slot holds 8192).
2. Play, create no trigger file. Expected: `waiting ...`, after the mode guard and 3 s of gameplay
   `fsr_copy_em_teste created`, the stages one by one, `ARMED`, 20 s later `removed`. Open the game's menu once
   during the ladder: the stage is incomplete and asked again, nothing fails. Closing the game before `removed`
   leaves the guard file, and the next start says `NOT arming`: expected; `fsr_copy_auto` clears it.
3. Every 10 s the fresh line: nearly all lists fresh while playing, "without" in menus and pauses.
4. Turning: create `/data/lpz/fsr_prof`, wait for `fsr: prof:`, download `fsr_prof.txt`, then
   `tools/fsr/check-prof.py fsr_prof.txt c6prof-manifest.json`. Again in the heavy scene (the house at night).
5. Turning fast so that the picture comes in from the right, with the money display on screen: `/data/lpz/capturar`,
   download `/data/lpz/fsr/`, `tools/fsr/check-hud.py [--hdr] <folder> c6prof-manifest.json`. Expected: the HUD as in
   step 5, and on the `edge line` the generated frame's share near the current frame's (c5: 40% and 83% against 9% and
   13%). Three captures.
6. Close the game, kill the residents, send `lpz_framegen_fsrtest_c6.elf` (no profile) and repeat 1 to 3 and 5 with
   `c6-manifest.json`. Then once more: after step 1's delete and before sending, create `/data/lpz/fsr_copy_noauto`:
   nothing arms by itself (`off (...noauto): the trigger files only`), `fsr_copy_auto` works as in c5.
7. Then HDR (the console's setting "On When Supported"): 1 to 5. Afterwards restore the console's HDR setting as it
   was, and delete the files on the console.

## Step 6b — runs 39 and 40: c6 stops the GPU; c7 takes it apart

### What happened (2026-12-01, HDR, both the first run of their build)

Both builds turned frame generation on at t=5 in the game's start-up screens, as c5 does (run 37), with the hook
installed and nothing armed: no block was ever appended (the ladder waits for LPZ's mode guard, and the upscaler was
not being called). Two lists were appended (`generated=2`), then:

- **c6prof** (list 2739 words), run 39: one second later a GPU page fault, `client:TCP(8) access:Read`, "Unmapped page
  access", `addr(VA): 0x20000`, exception `0xa0d0c005` (GPU_FAULT_PAGE_FAULT_ASYNC); TA, SPI, CP, CPF, CPG busy,
  CPC idle. The game died at t=6.
- **c6** (list 2363 words), run 40: no fault but a GPU hang: flips stop (`1 calls and 0 flips in 700 ms` at t=20),
  the system kills its UI (`HP3D has timed out`), SPI, CP, CPF, CPG busy and the rest idle, `gs1.gui_active not idle`,
  a GPU reset, the game dead 30 s later. LPZ's mode guard had passed at t=15 (the guard counts seconds, not flips).
- Both logs end with `fsr: copy: auto: the kill switch is set` right before `game closed`. Nothing in the injector had
  set it (no `kill switch set` line): it is what a read of the dying game's memory returned. `fsr_copy_tick` now
  believes the kill switch only from a block the routine still owns (`fsr_up_read`'s magic) while LPZ's state is
  readable, and says nothing otherwise.

A TCP read is a shader's vector load (an image or buffer access); a hang with SPI busy and the texture units idle is
a wave that never finishes or never launches. Both point at a shader of the list or at the memory one reads.

### What the PC shows (`tools/fsr/listlint.py`)

`listlint.c` builds the eight lists and all tables of a build with the injector's own code (`lsfg_build.h`, and
`tdesc`, `sh`, `barrier` taken out of `main.c` at run time), with the run logs' addresses as stand-ins (allocation
0x202200000, third buffer 0x200200000, the game's vector and depth descriptors as the log prints them);
`listlint.py` checks them (its header lists the checks: framing, every address a packet touches, every dispatch's
code, registers, table and groups, every descriptor of every table against the sequence's images, the display
buffers and the game's descriptors, the bindings against the kernels' json). `--selftest` injects each fault that
was suspected (a count one dword short or long, a list one word short, an unknown opcode, a RELEASE_MEM outside the
allocation, a COPY_DATA source without the allocation's base, another pass' table, other group counts, another
kernel, an image descriptor at 0x20000, a descriptor of another size, bindings that are not the kernel's, the capture
section one word long, the overlay words off their payload): every one is caught. `build-test.sh` runs the lint on
every test build after generating the sequence; a finding stops the build.

- **c6 and c6prof as built pass the lint**, as do c5's inputs and every other sequence (of, fi, luma, raw, mv, in,
  fg, FSR_HOOK=marker, c3, c4). The generated FT code is byte for byte the code inside the payloads that ran
  (searched in the ELFs), and the sequences' manifests are the ones of those builds.
- The diff of c5's list (2277 words) against c6's (2363) is exactly the intended 86 words: at the list's start the
  fresh record (two COPY_DATA of `FSR_CP_CLEARED`, two of the slots' tags, one RELEASE_MEM clock: 32 words into the
  control image at +0x6040..+0x6060), the `vg_clear` of copy image 0 after the capture section (42 words: 512 x 5856
  words, exactly the image's 11993088 bytes, through its own buffer descriptor), and at the end two COPY_DATA of the
  tags into `FSR_CP_CLEARED` (12); every other difference is a code or table offset moved by the edge kernel (0x500
  bytes) or the one more pass. c6prof adds one 8-word RELEASE_MEM clock after each of the 47 passes of a list
  (mark page +0x400 + 8 i). All addresses lie in the control image's records or the mark page.
- `fi_interpolate_atlas_hud_edge` against `fi_interpolate_atlas_hud` (RADV's dumps): the same bindings in the same
  order, the same table offsets loaded (`s_load` at 0x0..0x2a0), the same user SGPRs, RSRC1/RSRC2 (48 VGPRs, no
  scratch, no LDS), wave32, no instruction or encoding form the stock kernel lacks. Its one backward branch is the
  inpainting walk, also in the stock kernel: a scalar counter `s23` from 0, `s_cmp_lt_i32 s23, 11`, every lane leaves
  when it reaches 11, so it ends after at most 11 rounds whatever the data. The bilinear taps are unrolled.
- The copy image's clear writes only inside its buffer (the descriptor's range is the image's size; out-of-range
  stores are dropped), `vg_clear` is the kernel the list already runs four times, the COPY_DATA and RELEASE_MEM forms
  are those c5 runs every frame.

So none of the suspected list faults is there: no count off by one, no unrelocated address, no descriptor at
0x20000, no binding table that differs from the kernel. **The cause is not proven on the PC.** What c6 changes on the
GPU is the edge kernel (never run on the console), the clear and the records (packet forms and kernel proven, new
addresses), and in c6prof the clocks; the injector's own additions read only until LPZ's mode guard has passed (run
39 died before it). An intermittent fault that c5 could have had too is not excluded (c5 ran without it in runs 35
to 38).

### The options (c7)

The new pieces come apart, each named in the first log line:

| option | default | what it leaves out |
|---|---|---|
| `FSR_EDGE=1` | 0 | `fi_interpolate`'s edge variant (`ffx-edge.patch`) |
| `FSR_CLEAR=0` | 1 | the `vg_clear` of the copy image and the fresh records in the list (`FSR_CP_CLEAR`); the 10-second count says "fresh copies not counted" |
| `FSR_AUTO=0` | 1 | the automatic arming (`FSR_CP_SELFARM`, `fsr_copy_tick`): trigger files as in c5 |
| `FSR_PROF=1` | 0 | a clock after every pass |

`fsr: hook variant FSR_HOOK=copy (c7: FSR reads the copy, armed automatically (FSR_AUTO=1), no clear of the copy image
(FSR_CLEAR=0), HUD layer, FSR_EDGE=0)` is c7b's first line. The four builds:

| build | options | list | what it is |
|---|---|---|---|
| c7b | `FSR_CLEAR=0` | 2277 | c5's sequence, kernels, hook and list builder (equal to c5's payload: the FT arrays, the code, the hook and LPZ's routine byte for byte, `lp_build_stream`, `lp_build_table`, `lp_image_desc`, `lsfg_rebuild` instruction for instruction), plus the automatic arming |
| c7a | `FSR_CLEAR=0 FSR_EDGE=1` | 2277 | c7b with the edge kernel |
| c7prof | `FSR_EDGE=1 FSR_PROF=1` | 2739 | c6prof's GPU work (data and list builder equal to c6prof's) |
| c7 | `FSR_EDGE=1` | 2363 | c6's GPU work (equal to c6's) |

All four: `FSR_SEQ=fg FSR_HOOK=copy FSR_MV=copy FSR_HUD=layer` plus the options.

### Console procedure

One build per game start, in this order, each started like c5 (delete `/data/lpz/modo_em_teste` and
`/data/lpz/fsr_copy*` first; HDR as in runs 39 and 40):

1. **c7b**. Expected as c5 at t=5: `LSFG lists: 2277 ...`, `t=5 game vectors ready: frame gen on`, then
   `GPU our list: mean ...` lines every 10 s, `mode guard: mode 10 ok`, `fsr: copy: fresh copies not counted`, and
   once in gameplay the ladder and `ARMED`. A failure in the first 20 s (`game closed after` a few seconds, no `GPU
   our list`, or `fsr: upscaler hook: 1 calls and 0 flips`) would put the cause outside c6's GPU work: in the
   automatic arming's reads, or in something c5 had as well.
2. **c7a** (the edge kernel). The same expected; a fault here and not in c7b names the edge kernel.
3. **c7** (with the clear). A fault here and not in c7a names the clear and the records.
4. c7prof only once c7 runs.

### What the console said (run 41, 2026-12-01, HDR)

One start per build, plus a fifth build, c7c: c7b with the clear and the records and without the edge kernel
(`FSR_SEQ=fg FSR_HOOK=copy FSR_MV=copy FSR_HUD=layer`, 2363 words).

| build | result |
|---|---|
| c7b | runs; the copy armed by itself at t=39 |
| c7a | dead 6 s after its start, two generated frames in: GPU page fault, texture pipe, read at 0x24000 |
| c7c | runs; armed by itself in three starts of three |
| c7 | not sent: it holds the edge kernel |

So the fault follows the edge kernel alone, and neither the list lint nor the comparison of RADV's dumps sees why.
`FSR_EDGE=1` stays an option for the PC; `build-test.sh` warns. c7c then ran 25 minutes: no failed check, every
10-second count in play all fresh, a pause menu all "without" and fresh again afterwards by itself, the game closed
and started again with LPZ's residents kept and mode and copy up again by themselves. `check-hud.py --hdr` on three
captures at 230 to 380 pixels of motion a frame: "HUD left alone".

Run 42, the same build with `FSR_PROF=1` (2739 words): five profiles of 205 to 228 lists, the passes' sum equal to
the list's total. The list is 8.1 ms turning fast outdoors, 7.7 standing, 7.0 in the pause menu; the optical flow's
search on level 0 is 2.0 to 2.1 ms of it and `fi_interpolate` 1.5 to 2.1 (`check-prof.py`).

## The edge line by constants (`FSR_INSET=2`, c8)

c7c with FSR's letterbox rects inset by two texels on every side: `colorRectBase` and `interpolationRectBase` (2, 2),
`colorRectSize` and `interpolationRectSize` (3836, 2156), set together as the SDK sets them (`ffx_frameinterpolation.cpp`
:1037-1044 takes both from the one `interpolationRect`). Every kernel, the pass list and every other constant are c7c's.
Build: `FSR_SEQ=fg FSR_HOOK=copy FSR_MV=copy FSR_HUD=layer FSR_INSET=2 tools/fsr/build-test.sh`
(`fichain.GAME['rect_inset']`, so the manifest's `game` and `constants` carry it and the check tools follow).

### What the inset does in FSR's passes (SDK v2.4.0 with this repository's patches)

- `fi_interpolate` (stock, `_atlas`, `_hud`): a bilinear tap outside `ColorRect` is dropped and the others
  renormalized. `bPosOutside` and `bNegOutside` come from `IsUvInside` on the field's uv, which is
  `(p - base + 0.5) / size`: relative to the colour rect, not to the display. So a game-vector sample counts as inside
  only when it lies within (2, W - 2) display pixels, and one whose four taps all lie in the band is rejected as
  outside, like a sample beyond the picture in stock FSR: no sample is accepted with weight 0 and compared as black
  (on run 38's `in6`: 0 of 8.26 million samples accepted with no tap in the rect, the closest accepted one exactly
  2.000 px from the edge; of 194 pixels where the two readings give different outputs, the kernel's output follows
  the rect-relative one in 194). A pixel outside `InterpolationRect` (the band itself) is the current frame's pixel,
  without inpainting: the game's own dark border, as every real frame has it.
- The game's render-size images are mapped onto the colour rect as a letterbox: `fi_game_motion_vector_field` puts
  render texel uv at `base + uv * size` on the display and scales vectors by `size / display`, and `fi_interpolate`
  looks the field and the disocclusion mask up at `(p - base + 0.5) / size`. So vectors, depth and the mask sit up to
  2 display pixels (1.2 render pixels) off their place near the edges, 0 at the centre, and vectors are 0.1% short.
  No constant undoes this: the render images have no base of their own, and the shift is not whole render texels.
- `fi_optical_flow_vector_field`: velocity, and with it the high priority, measured with `ColorRectSize` (0.1% less).
- `fi_compute_inpainting_pyramid` (stock, `_atlas`, `_hud`): band texels give no colour to the pyramid.
- Unchanged: the optical flow (its own block has no rect), the reconstruct and dilate passes, the disocclusion mask,
  setup, `fi_inpainting`, the HUD rule of ffx-hud.patch (display coordinates), and the atlas layout of ffx-atlas.patch
  (display size). On a capture with the inset constants, `fi_interpolate_atlas_hud` equals `fi_interpolate_hud`, and
  `fi_compute_inpainting_pyramid_atlas_hud` equals the mip-chain pass, bit for bit, as with c7c's constants. The HUD
  variants with an empty layer equal the stock kernels bit for bit with the inset too.

### On the PC (2026-12-01, lavapipe, the six HDR `in` captures of run 38, frames as captured in 8 bits)

`fichain.py` with the stock mip-chain kernels, the optical flow shared by every run of a capture. The console's
variants were checked on all six captures with the inset constants: the HUD kernels with an empty layer give the stock
picture bit for bit, and the atlas kernels equal the mip-chain ones bit for bit. The reference is the same chain on the frames with their two outermost rows and columns repaired
(copied from the third). "Line" is the mean difference from that reference over the pixels of the line's band (a
quarter to three quarters of the median horizontal motion inside the edge the picture comes in from) where the stock
picture differs from it by 4 codes or more. "Share" is check-hud's `edge line` measure on its window (the right edge).
"Far" counts the pixels more than 40 from an edge that differ from the stock picture by more than one code
(3840x2160 = 8.3 M).

| capture | motion | line: stock / edge patch / inset | share: stock / patch / inset (current) | far > 1: patch / inset | far > 4: inset |
|---|---|---|---|---|---|
| in1 | 239 → | 7.9 / 6.9 / 7.4 | 26 / 20 / 20% (26%) | 6980 / 618679 | 254751 |
| in2 | 241 → | 12.3 / 3.4 / 3.4 | 72 / 6 / 6% (13%) | 28980 / 299676 | 133991 |
| in3 | 237 ← | 10.3 / 5.3 / 5.4 | right edge: not the side | 10685 / 378348 | 179556 |
| in4 | 10 | none | not judged | 0 / 173225 | 79404 |
| in5 | 0 | none | not judged | 0 / 179153 | 99039 |
| in6 | 214 → | 7.5 / 6.5 / 6.0 | 33 / 25 / 21% (22%) | 9209 / 568707 | 246965 |

- **The line goes as with ffx-edge.patch.** Where the stock picture has a line (in2: 72% of the rows of one column,
  against 13% in the current frame), the inset leaves the same as the patch. Run on the repaired frames, the inset gives
  the same picture as on the real ones to 0.01 to 0.1 codes in the line's pixels: the band no longer reaches the
  picture at all. In the band, stock is one-sided (in2: 2449 pixels darker than the reference by more than 4 codes, 1
  lighter); the inset is two-sided (3839 darker, 2720 lighter): it is the change below, not a line.
- **The band holds the current frame's own pixels** (100% equal in every capture): the game's darker border, as it is
  in the current frame. Stock interpolates the band (0.3 to 21% equal).
- **The inset fails the patch's second measure.** 170 to 620 thousand pixels more than 40 from an edge change by more
  than one code (the patch: none more than 200 from an edge), 80 to 250 thousand by more than 4. The scenes with no
  motion change too. The share of pixels changed by more than 4 codes grows from 0.2 to 1.3% where the letterbox
  shifts the render grid by under a quarter pixel to 0.9 to 5.4% where it shifts it by 1.5 to 2 pixels: mostly the
  registration shift, plus the chaos of the vector field's integer priorities and of inpainting.
- **Not visibly worse in what was looked at:** 1:1 crops of the 4 tiles with the most change (in1, in2, in5) show
  foliage and inpainted disocclusions re-shuffled, no doubling or halos. Against an estimate (both frames warped
  half-way with the game's vectors, used only where the two warps agree and the vectors are smooth), stock and inset
  are equally far overall: 1.251 / 1.250 codes on in1, 1.849 / 1.861 on in5. On the changed pixels alone, the one
  number that discriminates leans against the inset: in5, 21021 pixels changed by more than 4 codes where the estimate
  is valid, 11.9 codes from it with stock, 15.5 with the inset; in1, 6538 such pixels, 17.5 / 17.7. That estimate is
  blind to a 2-pixel registration error, by its selection. Some inset pixels come out darker than 8 where the reference
  is above 32 (100 on in6, 82 of them more than 40 from an edge, in three clusters). The one crop looked at shows dark
  scene content there, not holes, but it may have missed the clusters; not settled.
- `check-hud.py --pc` on in2 with the inset (a synthetic HUD layer drawn into both frames): inside the HUD 100.00% the
  current frame, ghost 2.50 (2.49 without the inset; the capture's own HUD is baked into its frames, hence "doubled
  HUD" in both), and the atlas kernels equal the mip-chain ones bit for bit.
- For comparison, not built: the HUD kernels of c7c with a layer that is the 2-texel frame (no rect change) give the
  best line numbers (2.8 / 3.7 / 4.8 on in2 / in3 / in6) and change nothing more than 200 from an edge. On the console
  that needs a layer image composed of the game's layer and the frame: a new pass, not constants.

### What c8 is, as built

Against c7c, rebuilt from this tree, which is still c7c's payload byte for byte (sha256 83b2dbaf…; the default
`FSR_SEQ=fg` test build is still e61e2765…): the generated `lsfg_pipe_ft.h` differs in `FT_CONSTS` alone, in the
32 bytes of the four rect members of cbFI (slot 8, +32, +112, +120, +176). `FT_CODE` (the kernels), the kernel, image
and pass tables and `FT_HIPATCH` are equal, and each lies byte for byte in both payloads. The list is 2363 words, 102
passes, and the list lint passes. `fsr_copy.h` adds `FSR_SEQ_INSET`, and the first log line then ends `..., HUD layer,
FSR_EDGE=0, FSR_INSET=2)`. That string is 16 bytes longer, which moves the injector's `.rodata`, so the payloads
differ widely byte for byte. A control build that sets the same constants without the define
(`... FSR_GAME='{"rect_inset": 2}' tools/fsr/build-test.sh`) differs from c7c's payload in 10 bytes, all of them
in those four members of `FT_CONSTS`; c8 is that build plus the longer log line. The manifests differ in `inset`, `game.rect_inset` and the four `constants`.
`check-fg.py --selftest` passes with `FG_GAME='{"rect_inset": 2}'` (SDR and HDR). Its game-vector-field model follows
the base: 100% of the cells agree, 67% if it assumed the stock rects.

### Not run on the console yet

What a run has to show, HDR, as c7c (step 6b's procedure, `c8-manifest.json`):
1. First line `fsr: hook variant FSR_HOOK=copy (c7: ..., HUD layer, FSR_EDGE=0, FSR_INSET=2)` (the inset is named
   only in that line, which only `FSR_HOOK=copy FSR_MV=copy` builds print), `LSFG lists: 2363`,
   the copy armed by itself, the game unharmed for minutes. Nothing new runs on the GPU, so a fault here would be news.
2. Captures at a fast turn with the picture coming in from the right: `check-hud.py --hdr` with "HUD left alone", and on
   the `edge line` (tagged `FSR_INSET=2` from the manifest) the generated frame's share near the current frame's (c5/c7c stock: 40% and 83% against 9% and 13%).
3. Optional, to judge the letterboxed game field on the console's kernels: a build of its own with `FSR_CAP=dilate,gfield`
   on top (another capture section, so another list), then `check-fg.py --hdr`; its constants line must say "equal".
4. Watching the picture while turning: the line gone, and nothing new near the edges or at moving silhouettes.

## The disocclusion mask's off-screen test (`FSR_DM=1`, c9 and c10)

### The finding (PC only, 2026-12-01)

At fast camera turns the generated frame shows displaced fragments (a wire drawn twice, wood-coloured dashes in a
railing's gaps) in a strip from |v|/2 to |v| inside the edge the picture comes in from, |v| the game's full vector
there. The first stage that is wrong is `fi_disocclusion_mask`, and it is stock FSR behaviour (SDK v2.4.0), not the
port: the PC chain with stock mip-chain kernels, no HUD or atlas patch and the optical flow zeroed gives the console's
picture there within one code. The game vector field holds the half vector (interpolated frame to the previous one),
and `fi_interpolate` samples the previous frame at uv + v and the current one at uv - v. The mask's exemption "avoid
false disocclusion if the vector points off screen" (`ffx_frameinterpolation_disocclusion_mask.h:135`,
`gameMv.fMotionVector * 2.0f`) tests uv + 2 v. So wherever uv + 2 v leaves the screen, the previous frame counts as
visible although its depth test rejected it: its sample at uv + v, still on screen, lands on the occluder, and that
colour is blended in. The same holds mirrored for the current frame at the other edge. `fi_interpolate`'s own outside
test (`bPosOutside`) uses the half vector, so the factor 2 disagrees with FSR's other pass. At 400 display pixels a
frame the strip is 200 pixels wide; at ordinary speeds it is a few pixels.

`tools/fsr/ffx-dm.patch` tests the half vector, behind `FFX_FRAMEINTERPOLATION_DISOCCLUSION_HALF_VECTOR` (without it the
shaders preprocess to the same text: every kernel of the other groups is byte for byte what it was). Only the mask
changes; no constant does the same. A synthetic turn with its true mid frame (400 pixels a frame, wires and a slatted
railing in front of a background with parallax) had 41042 pixels off by more than 24 codes in the two strips with
stock, 21585 with the patch, and the rest of the picture within 0.4% (158678 / 158071). Nothing cheap was found for the
other kind of dashes, along silhouettes parallel to the motion away from the edge (`fi_inpainting` fills them from the
pyramid; near, field of view, pre-dilation and leaving inpainting out do not help or make it worse).

### The option

`FSR_SEQ=fg ... FSR_DM=1 tools/fsr/build-test.sh` runs `fi_disocclusion_mask_atlas_dm` (build.py's group `fiadm`) in
place of `fi_disocclusion_mask_atlas`. The mask has no HUD variant, so the one kernel serves `FSR_HUD=layer` too.
`fichain.py` and `fgcap.py` take `dm=` (the PC kernel `fi_disocclusion_mask_dm`, group `fidm`; the pass label stays
`fi_disocclusion_mask`), the manifest has `"dm": 1`, `fsr_copy.h` defines `FSR_SEQ_DM`, and the injector's first line
then ends `..., HUD layer, FSR_EDGE=0, FSR_DM=1)` (named only when set, like `FSR_INSET`; c7c's line is unchanged).
It combines with `FSR_HUD=layer` and `FSR_INSET=2`; with `FSR_EDGE=1` build-test.sh and sequence.py refuse.

- c9: `FSR_SEQ=fg FSR_HOOK=copy FSR_MV=copy FSR_HUD=layer FSR_DM=1` (c7c + the mask)
- c10: the same with `FSR_INSET=2` (c8 + the mask)
- c9m: c9 with `FSR_CAP=disocc FSR_WIN=2304x560`, for judging the mask on the console (below). A capture of the mask over
  the whole frame does not fit: 258 MiB of images against the 220 that a 256 MiB cut holds. The window is the whole
  width and the middle 560 of 1296 render rows, so it holds both side strips of a horizontal turn. 222 MiB, 2545 words a list.

### What changes, as built

Against c7c (sha256 83b2dbaf…, rebuilt from this tree; c8 30ea64b3… and the default `FSR_SEQ=fg` e61e2765… are
unchanged, and so are the three normal payloads), c9's `lsfg_pipe_ft.h` differs in the code of that one kernel and in two
comments naming it. `FT_CODE` keeps its 73300 bytes: the kernel shrinks from 4744 to 4696 bytes in a slot that is
aligned to 256 bytes, so it stays at 0xa000 and the next one at 0xb300. Its RSRC1 and RSRC2 words, the image and pass
tables, the constants and the list (2363 words, 102 passes, the lint passes) are c7c's. c10 against c8 is the same.
The manifests differ in the kernel's name (two passes) and `dm`. The payloads also differ in the longer log line.

In the code, 8 of the 36 `v_fma_f32` become 4 more `v_add_f32` (1015 instructions, now 1011). Every instruction
form of the new kernel also occurs in c7c's stock mask kernel, which runs in every `FSR_SEQ=fg` build since the first (run 27's capture judged it).

### On the PC (2026-12-01, lavapipe, the HDR `in` captures of run 38, frames as captured in 8 bits)

The console's kernels: the chain with the HUD variants of `fi_interpolate` and `fi_compute_inpainting_pyramid` and an
empty layer (which equal the stock kernels bit for bit, check-hud.py), stock mask against `_dm`, the optical flow
computed once per capture and shared. On every capture `fi_disocclusion_mask_atlas_dm` equals `fi_disocclusion_mask_dm`
bit for bit on the chain's inputs (and the stock atlas kernel the stock one); check-atlas.py also checks that pair.
"Strip" is the predicted strip from the game's vectors at each display pixel; "near" means within 4 display pixels of
a mask texel where uv + 2 v (or uv - 2 v) is off the screen and uv + v (uv - v) is on it.

| capture | motion (median, 99th pct) | mask texels changed (prev / cur) | of them in their strip | pixels changed > 4 codes (> 16) | in the strip | near |
|---|---|---|---|---|---|---|
| in1 | 240, 396 | 6846 / 1842 | 99.3 / 84.9% | 24690 (10891) | 89.6% | 99.1% |
| in2 | 242, 409 | 2418 / 2821 | 97.4 / 92.3% | 13940 (5396) | 68.5% | 84.9% |
| in3 | 238, 409 | 5311 / 5776 | 99.5 / 99.9% | 28192 (21389) | 70.4% | 94.0% |
| in6 | 215, 352 | 9517 / 5975 | 99.9 / 96.0% | 40492 (22431) | 73.8% | 99.7% |
| in4 | 10, 16 | 107 / 16 | 89.7 / 68.8% | 233 (80) | 94.8% | 100% |
| in5 | 0, 3 | 0 / 0 | | 0 | | |

The counts of changed pixels are the analysis' with the stock mip-chain kernels: the HUD variants with an empty layer change
nothing. The camera at rest (in5) changes no pixel; at 10 pixels a frame (in4) 233 pixels change, all near the edge.
Outside the strip, looked at on in2 only: of the 2099 changed pixels not near a strip texel, 99.8% (stock) and 100%
(patched) have a nonzero inpainting mask, against 2.7% of all pixels, so inpainting carries the change further. The
pixels near but outside the strip are most likely those whose mask is read bilinearly across a changed texel (not
tested). Of the mask texels changed outside their strip (62 previous, 218 current), 82% and 26% lie on cells without
a valid field entry, where the kernel reads the inpainted vector, not the one the strip test uses. The remaining
current-channel ones are not explained (the analysis suspected int truncation against floor at the edge). These are differences, not errors: the PC has
no true mid frame of a game capture. That the patched picture is better there rests on the synthetic turn and on the
doubled wire of run41-cap1 being gone (the analysis, stock mip-chain kernels).

### The checks

`check-fg.py` reads `dm` from the manifest and runs the mask stage with `fi_disocclusion_mask_dm` (`FG_DM=1` for its
self-test). Its `unorm` rule cannot tell the two kernels apart: they differ only in the strip, and on the self-test's
synthetic scene in 2 texels. On the full 4K frame of run38-in6 a capture of either kernel judged as the other still
had 99.486% of the mask equal against a limit of 99.5%. So the stage now also runs the other kernel (`mask_variant`):
where the two differ in at least 100 determined texels, the console must equal the manifest's kernel in 90% of them.
On run38-in6 (15349 such texels) each kernel's capture equals its own in 100.00% and the other in 0.00%, and is judged
FAIL against the other's manifest. With fewer texels it says "not told apart" and passes on the rule alone. The
self-tests pass with and without `FG_DM=1`, in SDR and HDR, and with `FG_GAME='{"rect_inset": 2}'`, every fault failing
its stage (the mask's fault the mask). `check-hud.py --selftest` (SDR, HDR) passes; `check-hud.py --pc --dm` runs the
chain with the mask's variant and checks its atlas kernel.

### Not run on the console yet

What a run of c9 (or c10) has to show, HDR, as c7c (step 6b's procedure):
1. The game survives the first minute after frame generation comes on. An earlier patched kernel (`FSR_EDGE=1`, c6, c6prof
   and c7a) killed it two generated frames in for a reason not found, although nothing on the PC told it apart from the
   stock kernel either. Here the new kernel has the stock kernel's registers and bindings and only instruction forms
   that already run, but so did that one.
2. First line `fsr: hook variant FSR_HOOK=copy (c7: ..., HUD layer, FSR_EDGE=0, FSR_DM=1)`, `LSFG listas: 2363`, the
   copy armed by itself, the fresh count all fresh in play.
3. With c9m, captures at a fast horizontal turn: `check-fg.py --hdr <capture> fsrtest_c9m_manifest.json` with the mask
   stage `ok` and its `kernel variant` line naming `fi_disocclusion_mask_dm` at 90% or more of at least 100 texels (a
   slow turn says "not told apart"). The kernels must be the c9 build's (`LSFG_FSR_DIR`). On the PC, `check-fg.py
   --selftest --hdr` of run38-in6 through c9m's manifest gives 8140 such texels, the own kernel 100%, the other 0%
   (and 8201 with the manifest's `dm` set to 0: the stock kernel 100%).
4. With c9 (its HUD capture), captures at a fast turn: `check-hud.py --hdr` still "HUD left alone", and in the window
   the fragments' strip, half the motion to the full motion inside the edge the picture comes in from, without a
   doubled object. Watching the picture while turning: no fragments in that strip. The dashes along silhouettes away
   from the edge stay; they are the other mechanism.

## The frame's border repaired (`FSR_BORDER=repair`, b1 and b2)

### What it is

The edge line comes from the frames, not from FSR: PPSA38500's final frames are darker in their two outermost rows and
columns (15 to 26% in the outermost, 8 to 15% in the second on the run 38 captures), and `fi_interpolate` drags that
border half the motion inwards. `FSR_EDGE=1` patched the interpolation (and killed the game on the console);
`FSR_INSET=2` moved FSR's rects (and remapped vectors, depth and mask by up to 2 pixels everywhere near the edges:
13 to 25% more error than stock in the rest of the frame against a true mid frame: a synthetic camera turn, scratch work of 2026-12-01
that is not in the repository). This option repairs the input instead: `tools/fsr/border_repair.comp` overwrites the outer two rows and
columns of the game's frames with the third (rows 0 and 1 take row 2, rows h-2 and h-1 take h-3, the same for columns,
the corners the texel (2, 2) and its mirrors), in the display buffers themselves, before any pass reads them. Every FSR
pass then runs as it is, stock, on frames without the border, and the real frames on screen lose the border too, so
real and generated frames agree at the edge. With stock FSR they do not while the camera moves: the generated frame's
edge is interpolated from texels further in (run 38: its outer rows and columns 0 to 2.6% darker than the third, the
current frame's 18 to 26%), so the edge alternates between dark and light; at a still camera both keep the border
(the same synthetic test).

Build: `FSR_SEQ=fg FSR_HOOK=copy FSR_MV=copy FSR_HUD=layer FSR_BORDER=repair tools/fsr/build-test.sh` (b1: c7c plus
the repair), the same with `FSR_DM=1` (b2: c9 plus the repair). It combines with `FSR_PROF=1` and the capture options;
with `FSR_EDGE=1` or `FSR_INSET=2` build-test.sh and sequence.py refuse (they are alternatives to it). The manifest has
`"border": {"mode": "repair", "passes": [2, 3], "rows": 2}` (absent without the option), `fsr_copy.h` defines
`FSR_SEQ_BORDER`, and the injector's first line then ends `..., FSR_EDGE=0, FSR_BORDER=repair)` (named only when set).

### Design

- **Which buffers, when.** Two passes at the start of every list (after the two copies that restore the previous frame
  under LPZ's counter and menu boxes, which lie 48 pixels and more from every edge: no texel in common), the first on
  the current game frame (-2), the second on the previous one (-1). Both in every list: the previous frame was repaired
  as the current one of the list before only if that list was a frame generation list, not after a "game only" list
  (frame generation off, LPZ's menu) or at the first list after frame generation comes on; repairing a repaired frame
  changes nothing (the kernel is idempotent). So no list depends on another for its frames. Not repaired: the "game
  only" lists (mode 4) leave the frames as the game drew them: with frame generation off, LPZ's menu open or the game
  loading, the real frames show the dark border again (LPZ's double list for late frames is MihawkGen's only). The optical flow's "previous" luma pyramid is made by
  the list before from its current frame, repaired by that list; after a "game only" stretch it is as stale as without
  the repair.
- **Writing a game display buffer is not new.** Every FT list already writes the game's buffers through storage image
  descriptors: boxcopy restores the counter and menu boxes into the previous frame (the list's first two passes), and
  LPZ's overlay and menu kernels read and write the current and the previous frame in place (imageLoad, then imageStore
  on one binding: a read-modify-write, the same as here). All of them get `lp_image_desc` for -1 and -2: the game's
  buffer address, 3840x2160, swizzle mode 27 and `g_disp_fmt`, which is 8_8_8_8 (56) in SDR and 2_10_10_10 (50) in HDR.
  The kernel declares `rgba8` like boxcopy; the hardware converts by the descriptor's format, so in HDR a 10-bit code k
  is loaded as k/1023 and stored back as k, and the 2-bit alpha likewise (boxcopy's restore in HDR relies on the same).
  `HIPATCH` is unrelated (the high address dword of `s_movk_i32 0x8000`, two more entries for the new kernel). What is
  new: a kernel that writes the buffers' outermost rows and columns (the overlay and menu boxes are inside), and the
  previous frame written while it may still be on screen (the overlay already redraws it there).
- **The kernel.** GLSL, 64x1 threads a group, one thread a column (its two top and two bottom texels) or a row (its two
  left and two right texels): w + h = 6000 threads, 94 groups, per frame. Every texel written takes the texel at
  (clamp(x, 2, w-3), clamp(y, 2, h-3)), which no thread writes, so the threads need no order and a corner written by two
  threads gets one value. One storage image binding (no sampler), two push dwords (w, h = 3840, 2160: the injector
  passes a two-dword push as it is when the binding is no game texture, as for `rawmvf` on -44); no `imageSize`.
  build.py's group `hc`: 328 bytes, RSRC1 0x602c0001, RSRC2 0x8a (5 user SGPRs: 0, 0, table, push), no scratch, no
  `TG_SIZE`, no LDS, 32 lanes; mklsfg's and the list lint's checks pass. Instructions: `image_load` and `image_store`
  (dmask 0xf, 2D, unorm; plain and NSA address forms), `s_load_dwordx8`, `s_movk_i32`, `s_add_u32`, `s_mov_b32`,
  `s_andn2_b32`, `s_cbranch_execz`, `s_clause`, `s_waitcnt`, `s_endpgm`, `v_lshl_add_u32`, `v_cmpx_gt_i32_e32`,
  `v_max_i32_e32`, `v_min_i32_e32`, `v_mov_b32_e32`, `v_subrev_nc_u32_e32`. Each of these occurs in a kernel of c7c's
  list; the one combination that does not is `image_store` in the NSA form with dmask 0xf without `glc` (c7c's pyramid
  kernels have it with `glc`, and without `glc` in the plain address form). New in the registers and the dispatch:
  RSRC2 0x8a (the workgroup id in x only, the thread id in x only; c7c's 64x1x1 search kernel has 0x20186, its 8x8
  kernels with two push dwords 0x98a) and a dispatch of one group row (94x1; every other pass has more than one).

### What changes, as built

Against c7c rebuilt from this tree (the default and the other test builds are unchanged byte for byte, below), b1's
`lsfg_pipe_ft.h`: one kernel more (23), `FT_CODE` 73300 -> 73812 bytes (the new kernel, 328 bytes in a 512-byte slot,
is the second in first use, so the kernels after it move by 0x200; every kernel's code and registers are byte for byte
c7c's), `FT_HIPATCH` 22 -> 24 entries, two passes more (104; at 2 and 3, `{2, 1, 0, 94, 1, "I", {-2 | -1}, {3840,
2160}}`), every other pass, image and constant as c7c's. The lists are 2447 words (2363 + 2 x 42), "game only" 223; the
list lint passes. The manifest differs in `border`, two `chain` entries, the pass indices (+2: the copy pass 84,
`clear_pass` 91) and nothing else. b2 against c9 is the same.

### On the PC (2026-12-01, lavapipe)

- **The kernel** (`check-border.py --selftest`): on random RGBA8 frames and random 2:10:10:10 words (all alpha values)
  at 3840x2160, 101x37 and 5x5, the result equals numpy's replication in every texel, changes 23984 texels at 4K (the
  border, nothing inside it), and a second run changes nothing.
- **The chain** (`check-border.py --pc`, fichain with `border=True`; run 38's HDR `in` captures with the frames as
  captured in 8 bits): the repair run equals stock FSR on frames repaired by numpy beforehand, bit for bit, in every
  image every one of the 34 passes wrote (in1, in2, in6; in2 also with `--dm`). Against stock on the frames as they are:

| capture | edge line share: stock / repair (current) | current frame's border: stock (repair) | > 4 codes: 0..1 / 2..39 / 40..199 / 200.. px from an edge | > 4, 200.. px, stock's flow given |
|---|---|---|---|---|
| in1 | 26 / 22% (26%) | 19.1 / 11.0% darker top, 17.6 / 10.3% right (0%, all equal) | 635 / 6807 / 17455 / 6560 | 0 |
| in2 | 72 / 6% (13%) | 23.2 / 13.6%, 21.8 / 12.7% (0%) | 734 / 9449 / 19620 / 788 | 0 |
| in6 | 33 / 26% (22%) | 18.3 / 10.8%, 25.9 / 14.9% (0%) | 791 / 11559 / 9547 / 5951 | 0 |

  The line goes as with the edge patch and the inset (in2: 72% to 6%, the patch and the inset 6%), and the picture is
  by construction the reference of "The edge line by constants" (the chain on repaired frames), so its line value there
  is 0. Changes more than 200 pixels from an edge all come through the optical flow, whose luma pyramid sees the border:
  with the stock run's flow given to the repair run, none. The generated frame's outer rows and columns are as light
  as the third with and without the repair.
- **Against a true mid frame** (the synthetic turn of that scratch test, copied, not changed: three layers with
  parallax, both frames with the game's border x0.83 / x0.915, scored against the exact border-free mid frame; zero
  flow unless "on"). Max over RGB of |out - mid| in 8-bit codes; MAE, and > 8 counts. "stocknb" is stock on frames
  without any border (the ideal); the repair is stock on frames whose border is replaced by the third row, so its outer
  two rows are a stretch, not the scene.

| motion | rest > 8: stock / repair / stocknb | line MAE (> 8) | line > 24 | tight > 24 | outer 2 MAE | all but outer 2 MAE |
|---|---|---|---|---|---|---|
| H+400 | 406894 / 406843 / 406856 | 2.82 (7005) / 2.43 (5518) / 2.17 (5122) | 1485 / 1505 / 1321 | 2102 / 1947 / 1819 | 15.8 / 8.07 / 4.51 | 3.640 / 3.634 / 3.631 |
| V+150 | 156128 / 156120 / 156126 | 2.81 (6267) / 2.01 (2922) / 1.48 (2420) | 1149 / 1175 / 861 | 1649 / 1633 / 1158 | 11.2 / 6.91 / 4.62 | 1.163 / 1.152 / 1.145 |
| V-150 | 151700 / 151690 / 151695 | 2.60 (6131) / 1.70 (2465) / 1.21 (2068) | 853 / 809 / 519 | 4685 / 4784 / 3842 | 10.7 / 6.46 / 4.28 | 1.285 / 1.273 / 1.265 |
| +180+80 | 245831 / 245830 / 245830 | 3.70 (11162) / 2.64 (6035) / 2.19 (5238) | 2269 / 2067 / 1711 | 4591 / 3660 / 2934 | 8.46 / 8.47 / 8.46 | 1.911 / 1.892 / 1.882 |
| H+400 on | 407034 / 406988 / 407000 | 2.90 (6895) / 2.43 (5529) / 2.28 (5171) | 1546 / 1503 / 1372 | 2127 / 1951 / 1844 | 15.8 / 8.06 / 4.50 | 3.571 / 3.562 / 3.560 |

  In every motion the repair equals stock on pre-repaired frames bit for bit; "rest" is stock's to a few dozen pixels
  (the inset added 13 to 25% there); in the line's region MAE and > 8 fall from stock's to near the ideal, while > 24
  barely moves (two motions a little above stock, H+400 1485 -> 1505, V+150 1149 -> 1175; the ideal is lower in every
  motion): the large errors there are the stretched rows' wrong content, not the dark border; the outer
  two rows are much nearer the border-free truth (and therefore 2.3 times further from the bordered one, which is what
  the repaired real frames show too). Against stocknb the repair differs in 6000 to 9000 pixels by more than 4 codes,
  all in the outer two rows, the line's bands and the "tight" rows (the samples whose taps fall in the stretched rows),
  at most 26 elsewhere with the flow zero; with the flow on 1304 more in the strip, where the two runs' flows differ. The top-row streaks of the report's finding 2 (topband) are untouched: stock behaviour.

### The checks

`check-hud.py` prints, for the captured current and generated frame, the border at the window's two display edges
(top rows 0, 1 against row 2, right columns -1, -2 against -3): how much darker, and the share of texels exactly equal
to the third. A b1 capture must say `border of the current frame (FSR_BORDER=repair): repaired` (100% equal, 0%
darker); a stock capture `dark border` (about 15 to 25% darker). Its self-test has the three cases (dark, repaired,
another change). The edge-line measure is tagged `FSR_BORDER=repair` and still judges (its band starts 8 pixels inside
the window, clear of the repaired texels). The capture copies of the frames (the HUD capture's and fgcap's
`previous` and `current`) are taken after the repair: they are what the passes read, and `check-fg.py` says so for a
manifest with `border`. `check-prof.py` labels the passes "border repair". `fichain.Chain(..., border=True)` and
`ref.run(..., push=[...])` (fsrref's new `push` statement) run it on the PC.

### Not run on the console yet

What a run of b1 (or b2) has to show, HDR, as c7c (step 6b's procedure):
1. The game survives the first minutes after frame generation comes on. The new kernel writes the game's own display
   buffers at their edges, the previous one possibly while it is on screen; nothing on the PC can show that this is
   harmless (a page fault here would point at the descriptor or the tiling at the buffer's last 64 KiB blocks).
2. First line `fsr: hook variant FSR_HOOK=copy (c7: ..., HUD layer, FSR_EDGE=0, FSR_BORDER=repair)` (b2: `..., FSR_DM=1,
   FSR_BORDER=repair)`), `LSFG lists: 2447 2447 2447 / 2447 2447 2447  game only 223 223 words`, the copy armed by itself, the fresh count all fresh in play, no failed check.
3. The picture's border, standing and turning: no dark frame at the screen's edges, on real and generated frames alike.
   A screenshot (a 1920x1080 JPEG) cannot show two 4K rows exactly; the capture's border line below can.
4. Captures at a fast turn with the picture coming in from the right: `check-hud.py --hdr` with "HUD left alone",
   `border of the current frame (FSR_BORDER=repair): repaired` (a stock capture: `dark border`), and the `edge line`
   share of the generated frame near the current frame's (c5/c7c stock: 40% and 83% against 9% and 13%).

## The optical flow's cost (`FSR_OF=lite` and `FSR_OF=off`, p1 and p2)

### Why

The c7c profile (step 6, `FSR_PROF=1`, HDR) has the list at 7.0 to 8.1 ms, of which the optical flow takes 3.3 to 3.5 ms
and its search on pyramid level 0 alone 2.0 to 2.1 ms (level 1: 0.53; the other 20 flow passes 0.8 together). On this
game FSR's interpolation leans on the game's vectors: `fi_interpolate` mixes the flow's colour in only by
`1 - gameSimilarity / flowSimilarity`, where the flow's two samples match better than the game vectors' two. So the
flow is the first place to cut.

### The option

`FSR_SEQ=fg ... FSR_OF=lite|off tools/fsr/build-test.sh`: the pass list only. Every kernel is the full build's, byte for
byte (code and register words compared kernel by kernel in `lsfg_pipe_ft.h`); no shader patch, no constant changes.

- **`lite`** stops the pyramid descent after level 1. Level 1's scale pass (`of_scale_optical_flow_advanced_v5`) writes
  FSR's shared optical flow vector, the image `fi_optical_flow_vector_field` reads, in place of level 0's search
  image; level 0's search and filter do not run. What that image then holds, from the shader
  (`ffx_opticalflow_scale_optical_flow_advanced_v5.h`): per 8x8 block of level 0, the best of the four nearest filtered
  level-1 vectors by a 4x4 luma match on level 1, times 2. A level-l vector is in level-l pixels (the search adds its
  offsets to the block position on level l's luma), so the doubled one is in level-0 pixels, display pixels, on level
  0's 480x270 grid, as 16_16_SINT: units, grid and format are those of level 0's filter output, which is what the
  host code (`ffx_opticalflow.cpp` :869-917: the filter of level 0 writes the shared vector, the scale pass of level l
  writes level l - 1 of the pair) hands the interpolation. Every later pass and constant stays as it is. What is lost:
  level 0's ±8-pixel refinement (lite's vectors are even, and have level 1's precision), its "not moving is as good"
  zeroing, and its filter. Level 0 of the luma pyramids cannot go: `of_compute_luminance_pyramid` makes levels 1 to 6
  from it, and making level 1 directly would need a kernel change. Two level-0 flow images (`F1[0]`, `F2[0]`) are
  then unused and still allocated (`F2[0]` is unused in the full list too). FSR's own knob,
  `advancedAlgorithmIterations` (:647), would drop the coarsest levels, not the finest.
  Scored on the PC as well and not built: lite with level 0's filter kept (it filters the scale output into the
  shared vector, the same bindings): no measurable difference to lite (below).
- **`off`** runs no optical flow pass (prepare luma, luminance pyramid, the 7 searches, 7 filters, 6 scales) and no
  `fi_optical_flow_vector_field`. The flow's field (two r32ui images) stays as the list's clear leaves it, 0. That is
  what `fi_optical_flow_vector_field` leaves on a zero flow, by its source
  (`ffx_frameinterpolation_optical_flow_vector_field.h`): with every vector 0 every weight's `len_factor` is 0, the
  mean is 0 or NaN, and `fVelocity > 1.0` is false for both, so the high priority is 0 and nothing is stored. On the
  PC (lavapipe, the six captures below) the chain with the pass dropped and the chain with the pass run on a zero flow
  give the same picture bit for bit, before and after inpainting, and the field is 0 after the pass. The clears stay:
  the pool's memory is not zero. `fi_interpolate` still reads the field: with no entry its flow sample is the zero
  vector, so the flow's colour is the plain blend at the pixel, mixed in where that matches better than the game
  vectors' samples. That is "the interpolation with a flow of zero", not "without the flow path". The optical flow's
  constant slots stay, so cbFI and the counters keep their slots.
- `fichain.py` and `fgcap.py` take `of=`, the manifest has `"of": "lite"` or `"off"` (no key for full, so the default
  manifest is unchanged), `fsr_copy.h` defines `FSR_SEQ_OF_LITE` or `FSR_SEQ_OF_OFF`, and the injector's first line
  then ends `..., FSR_DM=1, FSR_OF=lite)` (named only when not full, like `FSR_DM`; that line exists only in
  `FSR_HOOK=copy FSR_MV=copy` builds, as for `FSR_INSET` and `FSR_DM`). `FSR_OF=off` refuses
  `FSR_CAP=ofield` (there is no such pass), and its default capture has no `ofield` stage. `FSR_SEQ=of FSR_OF=lite`
  builds the optical flow's own capture for `check-of.py`.

### What it does to the list

Built 2026-12-01, the rest as c10 (`FSR_SEQ=fg FSR_HOOK=copy FSR_MV=copy FSR_HUD=layer FSR_DM=1 FSR_INSET=2`).

| | passes a list runs | list words (lint) | kernels | sequence | pool cut |
|---|---|---|---|---|---|
| c10, full | 53 | 2363 | 22, 73300 bytes | 222 MiB (173.1 images + 46.9 HUD capture) | 256 MiB |
| p1, lite | 51 (no level-0 search, no level-0 filter) | 2283 | the same 22 | 222 MiB (the same images) | 256 MiB |
| p2, off | 30 (none of the flow's 22, no `fi_optical_flow_vector_field`) | 1443 | 16 of them, 51540 bytes | 184 MiB (133.4 + 46.9) | **224 MiB** |

The list lint passes for each (all six lists of a build). From the generated `lsfg_pipe_ft.h` against c10's: p1 drops
exactly the level-0 search (240x135 groups) and filter (30x68) of each history variant, and its level-1 scale passes
write image 38, the image level 0's filters wrote in c10 and `fi_optical_flow_vector_field` reads; images and
constants are c10's. p2 drops the 22 flow passes of each variant and `fi_optical_flow_vector_field`, adds none, and
keeps c10's constants. With the capture options: `FSR_OF=off FSR_CAP=interp` (166 MiB, 1803 words) and
`FSR_OF=lite FSR_CAP=ofield` (196 MiB, 2333 words) build and lint; `FSR_OF=off FSR_CAP=ofield` is refused. p2 cuts 32 MiB less from the game's pool than every
`fg` build run so far: a second difference to c10, in the direction of LPZ's own 128 MiB.

GPU time, estimated from c7c's per-pass profile: lite saves the level-0 search, 2.0 to 2.1 ms, and the level-0 filter
(not profiled on its own; it is one of the "other 20" flow passes of 0.8 ms together and works on 480x270 blocks):
about 2.1 ms, so 8.1 ms turning becomes about 6.0, 7.7 standing about 5.6. off saves the flow's 3.3 to 3.5 ms and
`fi_optical_flow_vector_field` (under 0.25 ms): about 3.5 to 3.7 ms, so about 4.4 to 4.6 ms turning. Measured on the
console by p1prof and p2prof (`FSR_PROF=1` on top), not yet.

### What it costs in picture (PC, lavapipe, 2026-12-01)

The console's kernels: the HUD variants of `fi_interpolate` and the colour pyramid with an empty layer, the mask's
`_dm` variant, the inset constants; the search is check-of.py's model. Each mode's chain runs from the frames; lite's
flow equals the full run's level-1 scale output in every block (all captures, both scenes).

**Real frames**: the six HDR `in` captures of run 38 (frames as captured in 8 bits; in1, in2, in3, in6 fast turns, in4
slow, in5 still). Pixels of the generated frame (3840x2160 = 8.29 M) that differ from the full run's by more than 4 and
16 codes (largest channel), in all and outside the money display (the only HUD in these frames, baked in: the box
x >= 3200, y < 400 is left out of the second figure; on the console the HUD layer leaves it alone). "Flow mattered":
pixels where `fi_interpolate`'s picture before inpainting differs between full and off at all (where full's flow
changed the pixel against a flow of zero; a lower bound for "the flow's colour had weight"); "entries": cells of the
480x270 flow field with an entry in the full run.

| capture | motion (median, 99th pct, px) | lite > 4 / > 16 (outside HUD) | off > 4 / > 16 (outside HUD) | flow mattered | entries |
|---|---|---|---|---|---|
| in1 | 240, 396 | 32299 / 10913 (11072 / 833) | 118470 / 37416 (80920 / 16610) | 545828 (6.6%) | 96% |
| in2 | 242, 409 | 6125 / 2069 (4378 / 946) | 44374 / 8199 (37541 / 6863) | 305481 (3.7%) | 94% |
| in3 | 238, 409 | 11666 / 2885 (9201 / 1200) | 57752 / 12368 (56461 / 11497) | 349307 (4.2%) | 94% |
| in4 | 10, 16 | 3393 / 1625 (206 / 18) | 19279 / 6597 (9844 / 1583) | 147811 (1.8%) | 70% |
| in5 | 0, 3 | 339 / 60 | 389 / 94 | 2717 (0.03%) | 1% |
| in6 | 215, 352 | 17140 / 1446 (14060 / 815) | 122600 / 29152 (113841 / 27633) | 548466 (6.6%) | 96% |

Lite with level 0's filter kept: outside the HUD 10108 / 767 (in1), 3727 / 708 (in2), 8865 / 1031 (in3), 14073 / 774
(in6): 5 to 15% fewer than lite's. Lite's and full's flows differ in 90% of the blocks and by more than 2 pixels in 39 to 48%
(fast turns), yet the picture barely moves: the flow wins only where the game vectors' samples disagree.

Crops (1:1, 256x256, previous | current | full | lite | off) of the three 128x128 tiles with the most pixels off by more
than 16 codes, per mode: with the HUD in, lite's and off's largest clusters are on the money display, carried along at
half the motion in all three modes. Outside it, lite's largest (in2: the arm in front of the railing; in3: the fence)
show the same disocclusion smear as full, shaped slightly differently, neither better; off's largest (in1, in6:
foliage against the sky; in3: the shirt's silhouette) show foliage detail rearranged and the same silhouette line as
full. No hole, block or doubled object in either that full does not have; nothing tells which is right without a true
mid frame.

**Ground truth** (`synth.py` of the fragment analysis, extended): a camera turn at 4K with its true mid frame, the
background at depth 0 and wires and a railing in front (K 0.9), plus what the game's vectors do not describe, all
carrying the vector of the surface underneath: a soft shadow moving over the background, a band of water whose texture
scrolls over its surface, and semi-transparent smoke drifting across the screen ("vector-less": 3.2 to 3.4 M pixels).
Pixels off the true mid frame by more than 8 and 24 codes, and the mean absolute error:

| turn (px a frame) | | all: > 8 / > 24 / MAE | vector-less: > 8 / > 24 / MAE | rest: > 8 / > 24 / MAE |
|---|---|---|---|---|
| 400 | blend | 6569040 / 3998428 / 23.30 | 2560298 / 1316329 / 20.06 | 4008742 / 2682099 / 25.58 |
| | full | 1266794 / 321787 / 3.213 | 931688 / 172796 / 5.528 | 335106 / 148991 / 1.588 |
| | lite | 1267536 / 321405 / 3.214 | 932110 / 171900 / 5.527 | 335426 / 149505 / 1.589 |
| | lite + filter | 1266705 / 321232 / 3.214 | 931318 / 171552 / 5.527 | 335387 / 149680 / 1.591 |
| | off | 1311706 / 327966 / 3.284 | 980599 / 179790 / 5.715 | 331107 / 148176 / 1.578 |
| 120 | blend | 5563036 / 1352490 / 14.17 | 2126037 / 607549 / 13.74 | 3436999 / 744941 / 14.45 |
| | full | 585454 / 57901 / 1.400 | 552582 / 46555 / 3.155 | 32872 / 11346 / 0.299 |
| | lite | 585910 / 58216 / 1.402 | 553054 / 46884 / 3.158 | 32856 / 11332 / 0.300 |
| | lite + filter | 586264 / 58231 / 1.403 | 553389 / 46889 / 3.160 | 32875 / 11342 / 0.300 |
| | off | 636351 / 75318 / 1.506 | 601860 / 62261 / 3.395 | 34491 / 13057 / 0.321 |

**Verdict.** Lite is indistinguishable from full: against the true mid frame its counts are within 0.7% of full's either
way and its mean error within 0.003 codes; on the real frames 0.004 to 0.4% of the pixels change by more than 4 codes,
with no change in kind. Level 0 buys nothing measurable here. Off is slightly worse, mostly where the vectors are
wrong: in the vector-less content 5 to 9% more pixels off by more than 8 codes and 4% (400 px a frame) to 34% (120)
more off by more than 24, the mean error 3 to 8% higher; outside it equal at 400 and a little worse at 120 (15% more
beyond 24 codes, mean error 0.32 against 0.30). On the real frames off changes up to 1.5% of the pixels by more than 4
codes (0.5 to 1.5% in the fast turns), mostly in foliage, with no visible defect of its own. The flow mattered for at
most 6.6% of the pixels of a fast turn.

### The checks

- `check-of.py` reads `of` from an `FSR_SEQ=of` manifest: with lite it judges levels 6 to 1 as before, then the capture
  `scaled_0` (level 1's scale output, FSR's flow) against the scale model of the console's level-1 filter output, that
  every vector is even, and the whole lite chain from the two level-0 pictures. Its self-test runs both chains (the
  lite one finds the odd move within a pixel in every inner block, all vectors even). A capture written from the model
  through the lite manifest passes; one block made odd fails three lines.
- `check-fg.py` reads `of`: the ofield stage is judged as before from the captured flow (it does not care how the flow
  was made); a result `flow` says, for lite, whether every captured vector is even (inconclusive below 200 moving
  blocks), and for off whether the flow's field is 0 wherever captured. Which flow the console computed is check-of.py's
  to judge. Self-test faults: `ofodd` (lite: one pixel more in x for 3% of the blocks) and `ofnonzero` (off: entries in
  3% of the field's cells), each failing `flow` and only that. The self-tests pass for full, lite and off, in SDR, and in
  HDR with `FG_DM=1 FG_GAME='{"rect_inset": 2}'` (`FG_OF=lite|off`).
- Unchanged by the option's default: the three normal payloads, `FSR_SEQ=fg`, c7c, c8, c9 and c10 build to the same
  bytes as at 1955bae (payloads, manifests and `lsfg_pipe_ft.h` compared by sha256, before and after). `FSR_SEQ=of`
  was compared with the old and the new `sequence.py` in the new tree: the same payload and manifest.
- The self-tests through the real manifests: `check-fg.py --selftest --hdr` on run38-in6 with the manifests of
  `FSR_OF=off FSR_CAP=interp` (fault `ofnonzero`) and `FSR_OF=lite FSR_CAP=ofield` (`ofodd`, `ofield`) pass. `check-hud.py
  --selftest` (SDR, HDR) passes after the change, and `check-prof.py` labels a made-up profile through the p1prof and
  p2prof manifests (p2prof: no optical flow group).

### Not run on the console yet

What a run has to show, HDR, as c10 (step 6b's procedure):
1. p1 (lite): first line `fsr: hook variant FSR_HOOK=copy (c7: ..., HUD layer, FSR_EDGE=0, FSR_INSET=2, FSR_DM=1,
   FSR_OF=lite)`, `LSFG lists: 2283`, the copy armed by itself, the game unharmed. Nothing new runs on the GPU: the same
   kernels on the same images, two passes fewer, the scale pass of level 1 storing into an image level 0's filter
   stored into before.
2. p2 (off): `..., FSR_OF=off)`, `LSFG lists: 1443`, the pool cut 224 MiB, the same otherwise.
3. p1prof and p2prof: `/data/lpz/fsr_prof`, then `check-prof.py fsr_prof.txt <its manifest>`, at the deck house turning
   and standing: the list's time against c7c's 8.1 / 7.7 ms (expected about 6.0 / 5.6 and 4.5 / 4.2), and the game's
   frame time and late share in the heavy scene, which is the point.
4. The picture while turning: lite like c10; off like c10 except possibly smoke, shadows and water.
5. Neither HUD build captures the flow. On the console the lite flow is proven by an `FSR_SEQ=of FSR_OF=lite` build
   (`check-of.py`, a moving picture); the off field by a build with `FSR_CAP=interp` on top (`check-fg.py --hdr`, its
   `flow` line).

## The HUD of the previous frame (`FSR_HUDPREV=1`, h2)

### The defect

`FSR_HUD=layer` decides "HUD" from the game's HUD layer of the current frame only (ffx-hud.patch: "the HUD is assumed
not to move between them"). This game's HUD moves: the minimap's blips and edge icons slide along its border while the
camera turns, the minimap turns, elements fade in and out, the weapon wheel and prompts come and go. Where the previous
frame had a HUD texel that the current layer does not cover, FSR took that texel for scene and reprojected it with the
scene's motion: in a whole-screen capture of a fast turn, a piece of the anchor icon about 16 display pixels below the
minimap's edge, where the previous frame had the icon. Inside the current layer's coverage all 18 captures are right.

### The option

`FSR_HUDPREV=1`, only with `FSR_SEQ=fg FSR_HUD=layer` (not with `FSR_EDGE=1`):
- **One image**: `hud_previous`, linear R8, half the display's size (1920x1080 used, 2048 stored: a linear image's rows
  are 256-byte multiples; 2.1 MiB). Texel q is HUD when any of the layer's texels 2q + (0..1, 0..1) passes
  ffx-hud.patch's test (`max(r, g, b, a) > 0.02`): conservative by up to one display pixel. No history variants: the
  passes of flip k read it while it holds flip k-1's coverage. Zero at upload.
- **One pass**: `tools/fsr/hud_keep.comp` writes flip k's coverage after FSR's last pass and after the capture section,
  before the copy image's clear (which stays the list's last pass). It reads the layer through the game's own
  descriptor (-22), as `hud_window` does, six push dwords for the same reason; it stores 1 or 0, no read.
- **The capture**: the injector dumps every linear image, but the ones that are not written by capture passes some
  400 ms after the capture frame (`cap_once` waits, then watches the upscaler hook for 200 ms): the kept image in the
  dump is a later frame's (h1's capture had that fault; h2 replaces it). So in the capture frame `tools/fsr/hud_pair.comp`
  (a capture pass, before `hud_keep`) stores both coverages of the frame, its own (hud_keep's rule, the same
  arithmetic) and the one its `fi_interpolate` read (the kept image), two bits a texel in a linear 512x1080 R8UI image
  (480 bytes a row used, 0.5 MiB): `hud_previous_pairs`.
- **One kernel swapped**: `fi_interpolate_atlas_hudprev` (`ffx-hudprev.patch` on top of `ffx-hud.patch`, build.py
  groups `fihp`, and `fihmp` for the PC; 15 bindings). A tap of the PREVIOUS frame is left out where that frame's kept
  coverage says HUD, exactly as ffx-hud.patch leaves out a tap on the current layer (the weight goes to
  `fHudWeightSum`; a frame whose every tap is gone is rejected like a disoccluded one). Chosen per frame, not the union
  for both frames: the current frame's taps are tested against the current layer only, because the current frame is
  scene where only the previous one had HUD. The previous frame's taps stay tested against the current layer as well
  (union for that frame), so an empty or stale kept image falls back to ffx-hud.patch exactly. The output rule and the
  colour pyramid are unchanged (ffx-hud.patch's kernel): an output pixel where only the previous frame had HUD is
  interpolated scene, not the current frame's pixel, which there is the scene of the wrong moment (half the motion
  off: an icon-shaped patch of displaced scene at a fast turn).
- Memory: the release list's images grow from 173.1 to 175.2 MiB. `FSR_CAP=hud` sizes its window to what is left, as
  it always did: 1536x896 (f1: 1536x1024), 219.7 MiB of 220; `FSR_CAP=screen` fits as it is (219.0 MiB of 220).
- The log's first line ends in `, FSR_HUDPREV=1`.

### On the PC (2026-12-01, lavapipe)

`tools/fsr/check-hudprev.py --selftest`: synthetic frames at 1920x1080 (render 1152x648), a textured scene panning 24
pixels a frame, the game's vectors exact, a static HUD frame in both layers and a red icon (radius 22) composited from
each frame's layer; the whole chain with `FSR_DM`'s mask and the lite flow, `fi_interpolate_hud` (as released) against
`fi_interpolate_hudprev` with the coverage `hud_keep` keeps. "Fragments" are pixels more than 2 pixels from the current
layer where the previous frame's icon changes the output by more than 16 of 255 (each run against its twin on frames
without that icon):

| case | released (`_hud`) | `_hudprev` | `_hudprev` against `_hud` |
|---|---|---|---|
| icon moved 16 px down | 572 fragment pixels (icon 1597), up to 137 off | 0 (the icon changes nothing) | 641 pixels, all within 14 px of the previous coverage |
| icon faded out | 1559, up to 139 off | 0 | 1612, all within 14 px |
| icon appeared | 0 | 0 | 0 |

- On the current layer the output is the current frame in 100% of the pixels in every run.
- What leaving the previous frame's taps out costs where they are scene: against the run on frames without the icon,
  22 (moved) and 20 (faded) pixels differ by more than 16 of 255, up to 46, all on the rim of the old coverage: those
  pixels come from the current frame alone or from a remaining tap of small weight beside the coverage, renormalized
  (as the SDK does at the picture's edge; on this scene of 4-pixel blocks a one-pixel step is a large one).
- An all-zero kept image gives `fi_interpolate_hud`'s output bit for bit; the current layer's own coverage kept (a HUD
  that does not move) changes 29 pixels, all next to the HUD (the 2x2 coverage is up to a pixel wider than the layer).
- `fi_interpolate_atlas_hudprev` (the console's) equals `fi_interpolate_hudprev` bit for bit on the same inputs.
- `hud_keep.comp` and `hud_pair.comp` on lavapipe equal `fichain.keep_hud` and `fichain.hud_pairs` (numpy) on a layer
  of random discs with texels just under and just over the threshold and a kept image of random coverage; hud_keep
  overwrites every used texel and leaves the padding columns 1920 to 2047 alone.

### The checks

- `check-screen.py` with a manifest that has `hud.previous` reads `hud_previous_pairs`: (a) the frame's own coverage
  against the captured layer (texel (2x, 2y) of the layer must be kept where it is HUD; kept beside it is allowed and
  counted), (b) the coverage read where the current layer has none (4 display pixels or more from it): how much, and
  the output there against both frames; `prevhud.png`. Self-test cases: the pairs as hud_pair makes them (consistent,
  HUD only in the previous frame found) and one texel off (not consistent). Through the real h2s manifest on a made-up
  capture: loads and judges.
- `check-hud.py` with such a manifest (`FSR_CAP=hud`): the frame's own coverage in the window against `keep_hud` on the
  captured layer, texel for texel (information line); through the real h2 manifest on a made-up capture likewise.
- Unchanged without the option: the release payload `05e0270a...`, with `FSR_CAP=screen` `5b09236c...`, the normal
  payloads (`097ef177...`, `a47e9215...`, `2f2c94fc...`), the release and s1 manifests, and every existing kernel's
  `.bin` and `.spv` (the HUD, edge and atlas variants compared with the main checkout's).
- The list lint passes on h2 (2459 words a list, 100 passes) and h2s (2417, 99).

### Expected cost

`hud_keep`: 1920x1080 threads, four RGBA8 fetches of the 4K layer (33 MB read), one byte written: about 0.1 ms.
`hud_pair` runs in the capture frame only. `fi_interpolate`: up to eight more R8 fetches a pixel (the previous frame's game and flow taps) from a 2 MiB image,
mostly cache hits; code 6048 -> 6544 bytes: 0.1 to 0.2 ms more on its 1.5 to 2.1. In all 0.15 to 0.35 ms a list.

### On the console (h4s, 2026-12-01, HDR, one run)

h4s is the release configuration plus `FSR_HUDPREV=1` and `FSR_CAP=screen`, built after the fix of "The folded padding"
(the builds before it, h1s and h2s, hung the GPU: see there). The first line names the option, the copy armed itself at
t=39, all 36 ten-second lines in play fresh, no failed check, the game unharmed. List 5.8 to 6.2 ms (f1: 5.4 to 6.0),
game 33.3 to 33.6 ms a frame, 7.5 to 23% late. 17 whole-screen captures (turns to both sides with the HUD shown, a
slow turn, walking, strafing, the HUD fading out, the weapon wheel coming, a turn without HUD), `check-screen.py --hdr`:

- (a) the frame's own coverage against the captured layer: consistent in all 17, 0 HUD texels not kept.
- (b) HUD only in the previous frame, 4 display pixels or more from the current layer: 1000 to 2856 display pixels in
  the six turning and strafing captures with the HUD shown (the minimap's edge icons, which slide along its border), 196
  and 1528 in two of the fade-out captures, none in the others. There the output equals the previous frame in 0.0% of the
  pixels (the fragment would be the previous frame's icon) and is far from both frames in 1.0 to 2.0%, 9.9% and 12.3% in
  two captures (interpolated scene; the 12.3% patch of the fade-out shows nothing by eye).
- Every region the current layer covers is still the current frame in 100% of the pixels.
- By eye, the minimap's corner cut out of the captures (previous, current, output and the differences): in f1's capture
  of a turn (run 51) a piece of the anchor icon stands below the minimap where the previous frame had it; in h4s's
  captures of the same turn to both sides there is none.
- Not caught: a HUD element in the middle of fading (only the first frame of a fade-out), the weapon wheel going.

Found in the same crops, in the build without the option as well, so not this option's: the strip of scene between
the screen's left edge and the minimap (about 64 display pixels wide) is flat, without the ground's texture, in the
generated frame of a turn, over the minimap's height. Probably one frame's sample off the screen and the other's on the
HUD, both rejected and inpainted from nearly nothing; not traced yet.

## The folded padding (2026-12-01)

h1s and h2s (`FSR_HUDPREV=1` with a `hud_keep.comp` that had two loops) hung the console's GPU two generated frames
after frame generation came on, four launches of four; so did a build with the released kernels plus that pass alone
("keep only"), while the changed `fi_interpolate` without the pass ran ("read only"), and so did the whole option once
`hud_keep.comp` had four fixed fetches in place of its loops (h3s). The loop was not the fault; the way its code was
cut out of RADV's listing was:

- RADV's disassembly folds an instruction that occurs several times in a row: it prints it once and then
  `(then repeated N times)`. ACO pads the code in front of a loop header with `s_nop`, so every kernel with a loop
  that needs the padding has such a line. `lpz/source/shaders/disasm2bin.py` took the hex words of the listed lines
  only, and `mklsfg.py` counted words the same way, so the two agreed and no check failed: the kernel was N words short.
- Every branch across that place then lands N instructions off. In the looped `hud_keep` the outer loop's back edge
  landed one word early, on the instruction that clears the loop counter: an endless loop. A forward branch lands N
  instructions late: in `fi_interpolate`'s edge variants (`FSR_EDGE=1`, five words folded) it skips the `s_movk_i32`
  that completes a descriptor table's address, and the texture unit reads a descriptor from the table's offset alone:
  the page faults at 0x20000 and 0x24000 of c6, c6prof and c7a (0x20000 is where the sequence's tables begin). That
  crash is explained by this; the edge build has not been run again.
- RADV's pipeline cache holds the code as it is: 2 `s_nop` where the looped `hud_keep.bin` had 1, runs of 5 and 7 in
  `of_compute_optical_flow_advanced_v5` where its `.bin` had none.

**The released optical flow search kernel was 10 words short** (two folds, 4 and 6). Two forward branches cross them
(`s_cbranch_execz` and `s_branch` to the kernel's last block: a wave with no thread inside the image, and one early
exit). Every capture compared with the model was equal in every texel, so those paths did not run in them; nothing
says they never do.

The fix: `disasm2bin.py` takes a third argument `repeats` and then writes the folded copies too; `build.py` passes it
for every kernel it builds, and rejects a kernel whose cut code is not found, byte for byte, in RADV's own pipeline
cache (all 40-odd kernels of `tools/fsr` pass). `mklsfg.py` counts the folded words when the code's length says they
are there. Without the argument `disasm2bin.py` cuts as before: **the kernels checked in under `lpz/` were cut without
the folded words** (`final`, five `conv_*`: one fold each, 2 to 10 words, with branches across it, backward ones among
them) and are reproduced byte for byte only that way; they are upstream's, they run, and they are left as they are.
Changed by the fix: `of_compute_optical_flow_advanced_v5` (8136 to 8176 bytes), the three edge variants of
`fi_interpolate`, `fi_debug_view_atlas`, `hud_pair`. Every FSR test build from here on has another hash than before;
the normal payloads are unchanged.

**The whole search kernel on the console** (o1, `FSR_SEQ=of` built after the fix, HDR, one run of five minutes, four
captures; `check-of.py`): every stage equal to the model in every texel in all four (both pyramids, the search and the
filter on levels 6 to 0, the flow from the two level-0 pictures alone: 0 of 126616 blocks differ inside, 0 of 2984 at
the edge), with 18%, 90%, 99.2% and 99.6% of the blocks moving and vectors to 346 pixels. The list 3.5 to 3.8 ms, as
before the fix. So the kernel with its 10 words back computes what the short one computed wherever both were compared;
the paths the missing words broke stay unobserved in both.
## The contour line beside a near object (`FSR_SIL=1`, sil1)

### What the owner saw, and where it comes from

While walking and strafing (10 to 150 display pixels a frame, the character large in the middle, the background sliding
behind it) the generated frames show thin contour lines running parallel to the character's outline, a few to some tens
of pixels away from it (console capture run51-strafe, HDR: the face's profile repeated about 35 px in front of the face,
over a fence, with the background at 70 px a frame). PC analysis on the SDR `in` captures of run52 (strafe-l, strafe-r,
strafe-r2, walk, walk2, walkturn, run, turnslow) and on a synthetic third-person scene with a true mid frame (a static
textured character with soft edges, a thin strap and arm gaps, a fence and foliage sliding behind it at 20.7, 61.3 and
119.6 px, diagonally, and scaling away from a point; fractional vectors, the character moving 2.7 px), 2026-12-01.

- **Where:** at the outer end of the band, |v|/2 wide, on the side where the background moves under the object (the
  side the previous frame alone shows). One or two render texels wide (2 to 4 display pixels), following the object's
  outline at half the motion's distance from it.
- **What writes it:** `fi_interpolate` rejects both frames there (`fDisocclusionFactor` 0, 0): it blends 50/50 (the
  current frame's sample lies on the object's edge) and sets the inpainting weight to 1; `fi_inpainting` smears it but
  leaves a fainter line. Both frames rejected although the previous one is visible.
- **Why:** `fi_disocclusion_mask` compares each frame's depth taps with `reconstructed_depth_interpolated_frame`, the
  current frame's depth scattered half-way along its vectors (`fi_reconstruct_previous_depth`). In that band no
  current-frame pixel lands, so the estimate keeps its clear value 0, which `ConvertFromDeviceDepthToViewSpace` makes
  4.2e5 m. The previous frame's depth (`reconstructed_depth_previous_frame`, also made from the current frame) is a hole
  there too, so inside the band the test sees no nearer tap and accepts the previous frame. At the band's outer end the
  previous sample's bilinear taps reach a real background texel, which is "nearer than 4.2e5 m": `ComputeDepthClip`
  counts it as an occluder and rejects the previous frame as well. Traced texel by texel on the synthetic arm
  (`reconstructed_depth_interpolated_frame` 0 and the mask (0, 0) at exactly the texel whose taps straddle hole and
  background) and on the real strafe-l shirt (the same pattern).
- Not this: a line beside the head in strafe-l that is a car door's seam about to be covered (real content, in the right
  place). Mechanism A of "the displaced fragments" (`FSR_DM`) is another strip (near the screen edge).

### The change

`tools/fsr/ffx-sil.patch` (on top of `ffx-dm.patch`; its own hunk, in `computeDisocclusionMask` before the two
`ComputeDepthClip` calls; no other function or file): where the estimate is still the clear value and the field entry is
a real one (not inpainted), the estimate for the previous frame's test becomes the depth the entry's high priority
encodes; the current frame's test keeps the clear value (since sil2, below: where the occluder moves faster than the
background the entry is the occluder's own, and with its depth the current frame's sample beside the occluder was
accepted). The game field pass sets
that priority from the writer's view depth (`getPriorityFactorFromViewSpaceDepth`, P = 1023 / (1 + z^0.33), rounded
down; a secondary vector's is stored reversed and unpacked back), and in such a band beside a static or slower object
the entry is the background's own secondary vector. The nearer end of the bucket (P + 1) is taken, so the background's own taps never count as nearer than
it; the object's taps (1.7 m against 4 m and more here) still do. Behind `FFX_FRAMEINTERPOLATION_SILHOUETTE`, inert
without it. Kernels `fi_disocclusion_mask_dm_sil` (PC, 4044 bytes) and `fi_disocclusion_mask_atlas_dm_sil` (console;
4892 bytes against 4696, 10 bindings, 32 lanes, accepted; the first version's were 4848), build.py groups `fisil` and `fiasil`; `FSR_SIL=1` (needs `FSR_DM=1`) in
`sequence.py` and `build-test.sh`, `"sil": 1` in the manifest, `FSR_SEQ_SIL` in `fsr_copy.h`, the injector's first line
names `FSR_SIL=1`; fichain's `sil=True`, fgcap's and check-fg's kernel names follow. Cost: the added code runs only for
texels with no estimate (one pow and a few operations) in a pass of 0.23 to 0.42 ms; estimated well under 0.01 ms, not
measured.

### Numbers (PC, lavapipe; the released chain: DM, border repair, flow lite)

These are of the first version (both tests took the entry's depth), on the synthetic scene as it was then: with the
foliage moving (nearly) with the fence. `K0=1.0` in today's `tp.py` reproduces the released chain's counts within 10%
(whole picture 28768 against 30270), the default `K0=0.7` (foliage at 0.7 of the fence's motion) gives 178455. The
second pass below uses the default. Its numbers replace these where they differ.

Synthetic, pixels off the true mid frame by more than 24 codes, released chain -> with `FSR_SIL`:

| motion | outer end of the band | whole picture |
|---|---|---|
| 20.7 px | 2412 -> 696 | 30270 -> 27434 |
| 61.3 px | 1688 -> 746 | 30409 -> 28079 |
| 119.6 px | 847 -> 387 | 47947 -> 47475 |
| diagonal (43, 32) | 952 -> 549 | 21472 -> 21012 |
| walking (scale 3%) | 266 -> 42 | 16470 -> 15512 |
| near picket fence, 20.7 px | 12431 -> 4096 | 61897 -> 53043 |
| near picket fence, 36.3 / 61.3 px | unchanged | unchanged |

No region of any run is worse by more than 6 pixels. On the fast-turn scene of "the edge line" (synth2, three layers,
flow zero, DM against DM + SIL) the whole picture's count falls 2 to 9% (H+400, V+150, V-150, 180/80), the strip inside the
incoming edge 5 to 83%; the one rise is the edge line's own band at H+400, 1227 -> 1261.

Real captures, display pixels where `fi_interpolate` rejects both frames within 96 px of the character, released ->
`FSR_SIL`: strafe-l 8884 -> 2021, strafe-r 5442 -> 686, strafe-r2 3769 -> 934, walk 18221 -> 7644, walk2 2990 -> 1797,
walkturn 12989 -> 4645, run 2761 -> 1229, turnslow 412 -> 412. Pixels changed by more than 4 codes near / elsewhere:
4277 / 6748 (strafe-l), 7922 / 5216 (walk), 17264 / 23592 (walkturn, a near picket fence in front). In the crops the
line beside the shirt (strafe-l) and the dark fragments under the forearm (walk) are gone, and so is the vertical step at
x = W - |v|/2 in one crop of strafe-l's right edge; the walkturn fence gaps change without a clear better or worse.
The real captures have no true mid frame: the "both rejected" counts restate the mechanism (they must fall when the mask
accepts more), and the pixels changed elsewhere are the only view there of whether the rest of the picture suffers,
without a measure of better or worse. That the picture improves is shown by the synthetic scenes and the crops; the
synth2 scene, made before this change for the edge line, is the evidence not fitted to it. "Near the character" is a
depth threshold (the 90th percentile of the middle third's depth), which can also take in other near content.

### The switches on this content (each one change against the released chain)

- Near (0.15) and field of view (0.46, 0.86): no pixel changes on the synthetic scenes (a few on the diagonal), 0 to
  2753 pixels by more than 4 codes on the real ones. Not a lever.
- `FSR_DM` off: nothing on the synthetic scenes, up to 4519 pixels on the real ones, in the strip near the screen edge
  it was made for.
- Flow full against lite: within 2% on the synthetic scenes, at most 3165 pixels on the real ones (walk). Lite stays.
  Flow off: on the synthetic scenes it changes the fence gaps (foliage seen through them) both ways (whole picture
  -57%, +65%, -29%, +16%, -9% across the five motions), so the scene cannot decide it; on the real ones it changes 1000
  to 20000 pixels. Not decided here.

### Second pass: where the change acts away from the character, and sil2 (2026-12-01)

The first version changed many pixels away from the character on the real captures (walkturn 23592 by more than 4 codes,
strafe-l 6748, walk 5216) without a judgement. `cls.py` (PC tooling, not in the repository) runs the released chain and
the variant on a capture and marks the render texels whose mask changed ("sites"); every changed display pixel lies
within 8 texels of a site (none is carried further by the inpainting pyramid). Every site is an estimate hole. Sites by
place: the character (within 58 texels of the near object), the screen's outer 48 texels, sky (the current frame's depth
0), other depth edges.

- **What the first version did wrong.** Its sites were mostly secondary field entries (walkturn: 7642 of 7651 near the
  character, 5592 of 5636 elsewhere), and at 6831 of the near ones and 5148 of the others it newly accepted the CURRENT
  frame. Traced on walkturn's picket fence (a slat at 0.0276 moving 8.8 render px a frame, the ground behind at 0.0134
  moving 1.3): the hole beside the slat holds the slat's own secondary vector (the trail it writes from its mid position
  towards its current one), not the background's. The first version made the estimate the slat's depth, the current
  frame's sample taken with the slat's vector lies on the ground beside it, is farther than the estimate and so was
  accepted: a blend of two differently displaced ground samples. A static third-person character writes no secondary
  vectors, which is why the first synthetic scene never showed it: there the entry is the background's own.
- **The synthetic analogue with a true mid frame:** tp.py with `OCC=fence` (a near picket fence) and the fence moving
  faster than the layers behind it (`CM`). Pixels off by more than 24 codes, released / first version / sil2:
  fence at 60 px, background 20: 224574 / 262968 / 224573; at 40 and 20: 152288 / 157980 / 152284; at 30, background
  still: 128854 / 152576 / 128854; the fence against the background (-40 and 20): 410480 / 354514 / 336213. The first
  version was mixed there, not plainly worse: mean error and pixels off by more than 8 fell (nfp60 3.69 -> 3.56), pixels
  off by more than 24 rose by 4 to 18%.
- **sil2** (commit f48bf1c): the entry's depth goes to the previous frame's test only. Its sites: no frame newly
  rejected anywhere, the previous frame newly accepted (walkturn 2060 near, 2109 edge, 1962 other, 32 sky). Pixels
  changed by more than 4 codes on the real captures, first version -> sil2, near / edge / other / sky: walkturn 17271 /
  5256 / 18297 / 32 -> 8135 / 4353 / 10118 / 26; strafe-l 4283 / 2704 / 3988 / 50 -> 4281 / 2652 / 3479 / 35; strafe-r
  4460 / 2746 / 8424 / 9 -> 4127 / 2747 / 4471 / 6; walk 7922 / 4187 / 1023 / 6 -> 5715 / 4183 / 1001 / 6.
  A third variant (the current frame's test also takes the entry's depth when the entry is primary) won nothing back and
  is not kept.

Synthetic scenes (today's tp.py, `K0=0.7`), pixels off the true mid frame by more than 24 codes, released / first
version / sil2, per region (fringe: background whose coverage is soft in one frame, the band's outer end; silband: the
character's edge and the bands beside it; fenceedge: fence gaps and slat edges away from the character):

| scene | fringe | silband | fenceedge | whole picture |
|---|---|---|---|---|
| 20.7 px | 2342 / 999 / 1044 | 12489 / 10714 / 10317 | 157744 / 79117 / 73733 | 178455 / 93303 / 87549 |
| 61.3 px | 4788 / 4141 / 4468 | 35603 / 34649 / 35177 | 369483 / 336191 / 348972 | 430367 / 394675 / 407360 |
| 119.6 px | 5879 / 5422 / 5668 | 63981 / 61559 / 62640 | 423262 / 414021 / 400035 | 530182 / 516212 / 503009 |
| diagonal (43, 32) | 3519 / 3268 / 3295 | 26948 / 26542 / 25995 | 227093 / 231685 / 226783 | 268807 / 273052 / 267450 |
| walking (3%) | 229 / 80 / 84 | 4948 / 4018 / 3943 | 185550 / 168758 / 162348 | 191715 / 173825 / 167365 |
| near picket fence, 20.7 px | 14642 / 7234 / 7466 | 57430 / 51900 / 49029 | 103290 / 38898 / 37889 | 179574 / 100173 / 96339 |
| near picket fence, 36.3 px | 19424 / 19058 / 19236 | 155105 / 156565 / 154737 | 117611 / 110137 / 117526 | 288272 / 281345 / 287812 |

By this count sil2 is worse than released in no region of these scenes. Over every synthetic run of this pass and every
region the exceptions are: one pixel (119.6 px, background neither frame shows), 3 and 4 pixels with the near fence
moving against the background (`CM=-40`, region "only one frame shows it", 5200 pixels): there the mean error rises from
82 to 111 and 2400 of the 5200 pixels are worse by more than 8 codes, none better: released smears the gap between two
pickets by inpainting, sil2 accepts the previous frame and draws its (wrong) content sharp (the first version did the
same); with the far layer at depth 0, the fence gaps away from the character 330585 -> 331424 (61.3 px), 231622 ->
231685 (diagonal), 66049 -> 66129 (`CM=-40`), with lower or equal mean error. The trade against the first version:
at 61 and 120 px it keeps about half the first version's gain at the band's outer end and in the fence gaps (the first
version accepted the current frame there and was right, see "class 4" below), and on the fast near fence it does not
lose what the first version lost.

Per class (verdicts on sil2):

- **The character** (the target): better. The strafe-l shirt's line (the "none" texels at the band's outer end) and
  the dark fragments under walk's forearm are gone as with the first version (crops
  `res3/crop_strafe-l_s2_near_1700_1200.png`, `res3/z_walk_s2_1250_1380.png`; PC files, not in the repository), the
  synthetic fringe counts above.
- **Other depth edges** (fence slats, posts): better where the band is a background moving under a slower or static
  occluder: walkturn's post loses its doubled edge (`res3/far_walkturn_s2_other_264_1272.png`). Worse in gaps between
  near pickets moving against the background (synthetic, above). Undecided in gaps narrower than the parallax (walkturn's fence gaps: both outputs wrong, differently;
  `res3/far_walkturn_s2_near_2184_1752.png`). Better on the synthetic fence gaps (fenceedge column).
- **Screen edge** (cur only -> both: the previous frame now also accepted in the band at the edge): better on the
  fast-turn scene of "the edge line" (synth2, flow zero, DM against DM + sil2; first version in brackets): pixels off by
  more than 24, whole picture H+400 362139 -> 354137 (356340), V+150 88441 -> 81273 (81066), V-150 101851 -> 97661
  (97427), 180/80 184578 -> 168660 (168660); the edge line's own band at H+400 1227 -> 1213 (1261, the first version's
  one rise); the band at the edge unchanged in every motion. On the real captures undecided: no truth, and the proxy
  below leans either way (walkturn 24.9 -> 26.4, strafe-l 10.3 -> 4.9).
- **Sky** (current depth 0): better, and the arithmetic of the first pass was wrong to say nothing changes. The sites
  are not sky beside the character but texels of thin objects against the sky (wires, a pole, foliage edges: 300 sites
  in run and turnslow, about 20 to 50 elsewhere), estimate holes whose field entry is the thin object's own primary
  entry (20 to 265 m). Released shows isolated light blocks beside the wires there (both frames rejected), sil2 does not
  (`res3/crop_turnslow_s2_sky_1872_624.png`). Synthetic, the far layer at depth 0 (sky with texture moving behind the
  character and the fence; `SKYDEPTH=0`): fringe 1784 -> 933 (20.7 px), 4396 -> 4077 (61.3 px), near fence 11031 ->
  6698; whole picture 151546 -> 93073, 389030 -> 389374 (+0.1%; mean error 2.944 -> 2.909), 273530 -> 272815
  (diagonal). The far layer at a tiny non-zero depth (1e-8: about 4e5 m, between the bucket's end and the sky; 1e-6:
  45 km): the same numbers as at 6 m within 0.1%.
- **The proxy on the real captures** (`bgproxy.py`: the previous frame sampled with the vector of the farthest current
  texel within 16 render texels): with sil2 the flipped pixels ARE previous-frame samples, so "closer" is largely by
  construction and not a quality number. Its "farther" clusters were looked at (the two crops above): one is a removed
  doubled edge, one a gap both get wrong.

Class 4, both frames rejected on the side being uncovered: in today's default scene at 61.3 px there are 3972 such
display pixels in the silband (of 21136 both-rejected there, 14551 of them background that neither frame shows), but
most of them sit where the fence's and the foliage's parallax crosses the character's (the classification counts only
the character's coverage). With the foliage moving with the fence (`K0=1.0`) 546 are left. Traced at one of those
(render row 604, the torso's left edge, background moving 36.8 render px): the five texels before the character's
dilated edge hold a primary field entry with vector 0 and the character's priority, so both frames are sampled with the
character's (static) vector over the moving background and both are rejected. The entry comes from the character one to
five rows above (the strap's end: character depth at those columns in rows 598 to 602): the depth dilation (3x3) and the
field's four-tap write carry its static vector one or two texels past its edge, onto the moving background. A cure would
change the dilation or the field's write for every pixel; not built. The first pass's "about 3000" were a count of
another kind (old `res/h61.json`: decision "none" in the region "only one frame shows it", 3308 with a secondary entry
and 805 with a primary one, both sides of the character). The first version accepted the current frame on part of this (h61: 465 of the 748 fringe
pixels where it beats sil2 are "none -> current only"), which is the share of its gain sil2 gives up.

How slow the motion can be (synthetic, 20.7 px family, released / sil2, fringe pixels off by more than 24): 2 and 4 px a
frame: no fringe region at all and not one pixel changed by the fix; 7 px: 670 / 1 (the line is there without the fix),
10 px: 145 / 41, 15 px: 645 / 266 (not monotonic: where the line falls depends on the sub-texel phase of the motion).
Pixels better / worse by more than 8 codes with sil2: 6044 / 143 (7 px), 871 / 132 (10 px), 990 / 179 (15 px); the near
picket fence at 10 px 4339 / 1699 (4 px: nothing changes). The 1699 were looked at: a one-pixel light line at a picket's
edge, which released has as well at another place (`res3/rcrop_nfslow10_all_66_1461.png`); the 143 and 132 were not.
Between 4 and 7 px a frame the line appears (inferred from those two runs; 5 and 6 px not run).

The selftest: `FG_DM=1 FG_SIL=1` failed because the cure left the 640x360 scene almost nothing to inpaint. Its block now
has a slit of 32 px (commit d3bdec0): background seen through it is visible in neither frame, so inpainting acts with
and without the fix (weakest fault 1015 texels where it acts with `FG_SIL=1`, limit 200; a slit of 16 px gave 194). Every
variant passes: default, `FG_DM=1`, `FG_DM=1 FG_OF=off`, `FG_DM=1 FG_SIL=1` with flow full, lite and off,
`FG_GAME={"rect_inset":2}`, `--hdr` default and `--hdr FG_DM=1 FG_SIL=1 FG_OF=lite`. `check-atlas.py`: the sil2 atlas
kernel equals the mip-chain one bit for bit, all checks hold.

### Builds h5m, h5s, h5 (sil2, 2026-12-01, not run on the console)

The release options plus `FSR_HUDPREV=1 FSR_SIL=1`: h5m with `FSR_CAP=disocc FSR_WIN=2304x512 FSR_PROF=1` (560 rows,
c9m's window, needs 221.7 MiB of images: over the limit of 220), h5s with `FSR_CAP=screen`, h5 with the default HUD
capture. Images 219.0 / 219.0 / 219.7 MiB, sequence 222 MiB, pool cut 256 MiB, lists 3025 / 2417 / 2459 words, the list
lint ok for each. On the PC, `check-fg.py --selftest --hdr` of run38-in6 through h5m's manifest: the clean capture
passes, the mask's kernel variant test has 2989 texels where the two kernels differ, the sil kernel 100%, the dm kernel
0%. With the option off nothing changed: `... FSR_HUDPREV=1 FSR_CAP=screen` without `FSR_SIL` gives dee16566...,
`tools/docker-build.sh` 097ef177..., a47e9215..., 2f2c94fc....

### On the console (run 61, h10m, HDR, 2026-12-01; `out/keep/check-fg-run61-sil-*.txt`)

h10m is the release configuration plus `FSR_HUDPREV=1 FSR_HUDFALL=1 FSR_SIL=1` with `FSR_CAP=disocc FSR_WIN=2304x512
FSR_PROF=1` (the window is the picture's middle band). The accept rule was set before the run: the variant line names
the patched kernel in 90% or more of at least 100 differing texels in two captures, and the mask pass stays under
0.50 ms.

- **The console runs the patched kernel.** Four captures at night at a filling station, the character, pillars and
  pumps in the band (two turns right, one left, one strafe): `disocc ok` in each, the mask equal to the PC's in
  99.9987 to 99.9999% of 1.14 to 1.17 million texels, and where `dm_sil` and `dm` differ (665 to 1978 determined
  texels a capture) the console equals `dm_sil` in 100.00% and `dm` in 0.00%.
- **Cost:** the mask pass 0.333 ms standing and 0.417 ms turning (227 lists each; 0.23 to 0.42 ms without the patch
  in c7c's profiles, other scenes). `fi_interpolate` with `FSR_HUDPREV` and `FSR_HUDFALL` 2.31 and 2.37 ms; the sum
  of the passes 6.11 and 6.46 ms with the profile's clocks and the capture section in the list.
- The run: no failed check, armed at t=36, every 10-second line in play all fresh except while the console's Create
  menu was open (below); the list 5.86 to 6.46 ms, the game 33.3 to 33.7 ms a frame, 0.8 to 22.6% late (the most
  while walking among trees, with a list maximum of 8.27 ms).
- What this does not show: the picture. The quality case is the PC's (above); nobody has seen the moving picture
  with the option.

### Not checked

- sil1 (the first version) was never run on the console and must not be.
- HDR: all PC numbers are on SDR captures and synthetic 8-bit frames; the mask is depth-only, colour enters only
  through fi_interpolate's choices.
- A cure for class 4 (the dilated static entry) and for gaps narrower than the parallax (inherent to two frames).
- The edge class on the real captures has no truth (see above).
- A static sky (pure strafing with the far layer not moving, `K0=0`) was not run; the sky runs move it at 0.7.
- The first pass's synthetic table (above) is of the first version and an older scene; it is kept for the record, the
  second pass's numbers replace it.

## The strip beside the minimap (`FSR_HUDFALL=1`, h6s)

### What the owner saw

While the camera turns, the scene between the screen's left edge and the minimap (about 64 display pixels wide, the
minimap's whole height) is flat and smeared in the generated frame, without the asphalt's grain, while the same columns
above the minimap are textured. With real and generated frames alternating, that is a 30 Hz flicker of the strip. It is
there with and without `FSR_HUDPREV` (run51-turnleft, build s1; run56-turn-hud2 and run56-turnleft-hud2, build h4s).

### The cause, as found

At a turn of v display pixels a frame, `fi_interpolate` samples the previous frame at p + v/2 and the current frame at
p - v/2. For a pixel in the strip one of the two lies off screen (the off-screen test rejects that frame) and the other
lies on the minimap with every bilinear tap (ffx-hud.patch rejects that frame like a disoccluded one). Both are rejected,
the pixel is black with inpainting weight 1, and `fi_inpainting` fills it from the colour pyramid. That pyramid has
nothing of the scene nearby: HUD pixels and the strip itself give it no weight. Read stage by stage on a synthetic turn
(1920x1080, 100 px a frame to the left, a translucent panel 32 px from the left edge; the released chain with DM, border
repair, flow lite and `fi_interpolate_hudprev`), in the strip:
- `fi_disocclusion_mask`: (1, 1), both frames visible. The rejection is not the mask's.
- `fi_interpolate`: black in 100% of the pixels, inpainting weight 1 in 100%.
- The colour pyramid's alpha there by level (level 0 = half size): 0, 0, 0, 0, 0.20, 0.33, 0.50, 1, 1, 1. The fill comes
  from 32-pixel blocks and coarser: flat. The output's texture against the true mid frame is 0.01.
- The same frames with an empty HUD layer: not inpainted, textured from the current frame alone (the mask unchanged).
  So the HUD test is the second rejection.

The same mechanism makes every gap between a HUD element and a screen edge, and between two elements, at fast motion:
the hypothesis holds. Seen on the captures through `check-screen.py`'s new "pockets" section, which predicts these pixels
from the game's vectors and measures the output's texture against the two frames' (1 = as much).

### Before: the console captures (`check-screen.py --hdr`, pockets)

| capture | pocket pixels | ratio in the pockets (elsewhere) | left of / below the minimap | top-left and top-right elements |
|---|---|---|---|---|
| run51-turn (s1) | 43280 | 0.24 (0.91) | 24676 px, 0.12 flat | 10 areas, 0.04 to 0.39 flat, one 0.90 |
| run51-turnleft (s1) | 51416 | 0.27 (0.92) | 31104 px, 0.20 flat | 0.11 to 0.39 flat, two 0.56 and 0.71 |
| run51-strafe (s1) | 28964 | 0.31 (0.91) | 13772 px, 0.30 flat | 0.17 and 0.48 flat |
| run51-diag (s1) | 61704 | 0.49 (0.83) | below the map 26576 px, 0.73 (see below) | 9836 px above the top-left element 0.20; 0.16 to 0.43 flat |
| run51-run (s1) | 1560 | 0.31 | - | 1552 px, 0.31 flat |
| run56-turn-hud1 (h4s) | 47672 | 0.14 (0.92) | 30156 px, 0.12 flat | 0.09 to 0.37, all flat |
| run56-turn-hud2 (h4s) | 50144 | 0.19 (0.93) | 33024 px, 0.06 flat | 0.11 to 0.54; two small dark ones above 1 |
| run56-turn-hud3 (h4s) | 45332 | 0.18 (0.90) | 28216 px, 0.10 flat | 0.05 to 0.48 flat, three small ones 0.67 to 1.05 |
| run56-turnleft-hud1 (h4s) | 57448 | 0.20 (0.92) | 37204 px, 0.14 flat | 0.19 to 0.40 flat, one 0.71 |
| run56-turnleft-hud2 (h4s) | 53840 | 0.17 (0.92) | 35016 px, 0.14 flat | 0.24 to 0.46, all flat |
| run56-strafe-hud (h4s) | 31092 | 0.31 (0.94) | 14548 px, 0.57 | 0.13 and 0.46 flat |

In the pocket areas the output equals the current frame in 0 to 8% of the pixels (mostly under 2%). Captures with slow motion (walk,
the fades, the wheel, turnslow) have no pocket or a few hundred pixels; the HUD fade captures have small ones beside
the top-right icons (0.08 to 0.87). "Texture" is the mean neighbour difference of the summed channels; areas whose
frames have under one 8-bit code of it are not judged (the listed areas have 0.7 to 12 in run51, 1.2 to 21 in run56). The
pocket below the minimap in run51-diag is predicted but not flat: its output is close to the current frame's pixel (16
of 1023 against 29 to the previous). The band is 24 pixels deep with 117 px of vertical motion, and FSR's scattered
field there evidently differs from the game's vector at the pixel, which the prediction uses. That is inferred, not
traced.

### The change

`tools/fsr/ffx-hudfall.patch` (on top of ffx-hudprev.patch, behind `FFX_FRAMEINTERPOLATION_HUD_FALLBACK`): in
`fi_interpolate`, when one frame is rejected by the HUD test alone and the other frame's game-vector sample lies off
screen, the output is the current frame's pixel with inpainting weight 0, as on the HUD itself. "Rejected by the HUD
test alone" means accepted by the mask and on screen, with every tap on the HUD (the previous frame's kept coverage
included). So the rule acts only within half the motion of a screen edge. As before, and inpainted, stay:
- a frame on the HUD whose partner the disocclusion mask rejects on screen;
- a pixel whose two samples both lie on the HUD: gaps inside text and icons, or between two elements.
- Kernels `fi_interpolate_hudfall` (PC, 5808 bytes) and `fi_interpolate_atlas_hudfall` (console, 6608 bytes against
  `_atlas_hudprev`'s 6544; 15 bindings, 32 lanes, accepted). No new binding, image or pass.
- Wiring: build.py groups `fihf` and `fihmf`; `FSR_HUDFALL=1` (needs `FSR_HUDPREV=1`) in sequence.py and build-test.sh,
  `"fallback": 1` under the manifest's `hud`, `FSR_SEQ_HUDFALL` in `fsr_copy.h`; the injector's first line ends
  `, FSR_HUDPREV=1, FSR_HUDFALL=1`. fichain's `hud_fall=`, fgcap's `hudfall=`.
- The patch applies after ffx-edge.patch, ffx-dm.patch and ffx-sil.patch (build-test.sh's order) and without them;
  ffx-edge.patch does not apply on top of it. `FSR_HUDPREV` already excludes `FSR_EDGE`.

### Candidates, and what the numbers say

Synthetic scenes on lavapipe, against a true mid frame (the scripts and full tables are kept outside the repository, in
the main checkout's out/hudfall/):
- A pan past the minimap's panel (translucent, 32 px from the left edge), a panel 31 px from the right edge and two
  top-left elements with a 24 px gap. Nine motions: -48, -100, -160, +100 and +160 horizontal, (-100, -60) and (100, 60)
  diagonal, +-120 vertical.
- An occluder variant: a near static object 74 px right of the panel, at +-60, +-120 and (100, -40).
- Two textures: 4-pixel random blocks, and a "structured" scene (large-scale shading, hard diagonal lines every 160 px,
  2-pixel grain).

Candidates (each one kernel define, built for lavapipe):
1. the current frame's pixel wherever both frames are rejected and one of them by the HUD test alone;
2. as 1, but the other frame's own sample where it has one (its mask rejected it on screen);
3. as 1, but only where the other frame's sample is off screen, or on the HUD as well;
4. as 2, and the off-screen frame's sample clamped onto the screen (the nearest valid sample);
5. as 3 without "on the HUD as well": only where the other sample is off screen (**chosen**, the patch as committed).

3 was chosen first. Its clause "on the HUD as well" fires in every gap of a text-like element from 8 px a frame on
(glyphs with 2 to 6 px gaps; 2352 to 5188 changed pixels at 8 to 48 px a frame), where it puts 3 to 5 times as many
pixels more than 24 codes off the true mid frame (347 -> 1053 at 8 px). The confirmed defect does not need the clause,
so it was dropped (5). With 5 the text case changes no pixel at 8, 16, 24 or 48 px a frame. Between two HUD elements
(the 24 px gap at the top left) the scene therefore stays inpainted (flat) at fast motion, as before.

**The result: every candidate brings the texture back, and every one is further from the true mid frame per pixel than
stock FSR's flat fill, except on a few motions.** Where neither frame shows the scene, a flat average is the
error-minimising guess. The current pixel has the right texture at the wrong place, half the motion off.

Structured scene, stock (`_hudprev`) -> 5. "Pocket" here = the pixels where 5 changes `fi_interpolate`'s inpainting mask
(all within |v|/2 + 2 of the HUD in every run). ">24" = pixels more than 24 codes off the true mid frame. "Texture" =
the output's neighbour differences against the true mid frame's. "Low-pass" = mean error after a 25 px box filter.

| motion | pocket | >24 in the pocket | >24 whole picture | texture | low-pass |
|---|---|---|---|---|---|
| -48 | 4254 | 445 -> 1646 | 2352 -> 3558 | 0.11 -> 1.01 | 3.5 -> 8.8 |
| -100 | 10954 | 4106 -> 5150 | 5729 -> 6773 | 0.04 -> 0.95 | 17.1 -> 20.5 |
| -160 | 11014 | 3332 -> 6699 | 4975 -> 8342 | 0.03 -> 0.93 | 13.0 -> 24.0 |
| +100 | 10854 | 1915 -> 4032 | 3693 -> 5810 | 0.02 -> 1.03 | 8.0 -> 14.1 |
| +160 | 10854 | 3404 -> 5256 | 5166 -> 7018 | 0.03 -> 0.95 | 13.6 -> 23.2 |
| (-100, -60) | 28362 | 9119 -> 22375 | 9699 -> 23131 | 0.07 -> 0.95 | 13.0 -> 27.1 |
| (100, 60) | 28308 | 9700 -> 25362 | 10662 -> 26111 | 0.07 -> 1.03 | 18.0 -> 35.4 |
| +120 vertical | 22547 | 12409 -> 13297 | 13170 -> 14058 | 0.03 -> 0.96 | 36.2 -> 24.7 |
| -120 vertical | 22505 | 15588 -> 11352 | 16298 -> 12062 | 0.03 -> 1.00 | 33.3 -> 20.0 |
| occluder +60 | 8586 | 997 -> 2814 | 3146 -> 4963 | 0.08 -> 0.99 | 5.7 -> 10.8 |
| occluder +120 | 10854 | 3547 -> 4791 | 10365 -> 11618 | 0.03 -> 0.96 | 15.4 -> 18.5 |
| occluder -60 | 8720 | 654 -> 3362 | 3077 -> 5785 | 0.06 -> 1.00 | 5.1 -> 12.3 |
| occluder -120 | 10974 | 5283 -> 6991 | 9423 -> 11130 | 0.04 -> 0.93 | 18.7 -> 24.3 |
| occluder (100, -40) | 14650 | 6813 -> 5941 | 10219 -> 9327 | 0.07 -> 1.01 | 21.8 -> 14.4 |

On the block scene the ">24" count is saturated: 93 to 98% of the pocket either way. The pocket's mean error rises from
63 to 66 codes to 90 to 93, and the texture goes from 0.02 to 0.20 to 0.94 to 1.06.

So by the measure this task set (pixels more than 24 codes off the true mid frame, in the strip and in the whole
picture), **the cure is worse in 12 of 14 structured runs and better in 2**: the -120 vertical pan and the diagonal
occluder. The +120 vertical pan is better only by low-pass and mean error. The cure is chosen anyway for what the owner
sees: texture in the strip in every frame (ratio 0.93 to 1.03, against 0.02 to 0.11) instead of a flat smear in every
second frame. That is a judgement about visibility, not a measured improvement, and the console run decides it by eye.
What the cure shows instead: in the generated frame the strip is the current frame's, half a frame's motion off. The
strip stutters at 30 Hz instead of going flat.

The bound on the game's content: in the captures' strip left of the minimap, the current and the previous frame differ
by more than 24 codes in 0 to 28% of the pixels in the turns (76% in run56-strafe-hud). Their low-pass difference is
3.6 to 14 codes (8-bit), against 13 to 36 on the structured scene. That bounds the change over the full motion, and the
cure is off by half of it. It is a bound, not an error against a true mid frame.

Why not the others. These numbers come from the draft kernels; the pocket there is where 1 changes the mask:
- 1 against 3: equal in every pan. With the occluder, 1 also replaces "one frame on the HUD, the other rejected by the
  mask" (about 40% of 1's pocket at 120 px). There it has more ">24" pixels than 3: 11007 against 10170 at +120, 12878
  against 9690 at -120, 8167 against 7511 at (100, -40). That case cannot be seen on the captures (no depth). With 3 and
  5 it stays stock, with texture 0.57 to 0.79 over 1's pocket.
- 2: in that same case the other frame's sample is the occluder: mean error 57 and 50, against 29 with 3, at +-120.
- 4: streaks along the motion (texture 0.44 to 0.64) and the highest mean error on the block scene.
- 3: see above (text gaps).

Nothing worse farther away: `fi_interpolate`'s output and mask equal `_hudprev`'s at every pixel more than |v|/2 + 2 from
the HUD, in all 28 runs. The final frame changes there only through the colour pyramid, which now takes the fallback
pixels with full weight, so inpainted pixels elsewhere change. By the ">24" test that is 0 to 255 pixels on the
structured scene: (-100, -60) 198 worse and 22 better, (100, 60) 21 worse and 234 better. On the block scene it is at
most 42 (35 worse), and no change there exceeds 4 codes.

### The proofs (PC)

- `check-hudprev.py --selftest`, new "fallback" checks:
  - A 100 px pan past the two panels and a near object: `fi_interpolate` differs from `_hudprev` in 8054 pixels, all
    within 52 px of the left or right edge.
  - The 4860 pixels between the panel and the object (one sample on the panel, the other on the object) are inpainted
    by both kernels alike.
  - Both strips equal the current frame in 100% of their pixels, with texture 0.85 and 0.95 against 0.01 and 0.03.
  - With an empty layer and kept image, the generated frame and the mask equal `_hudprev`'s bit for bit.
  - `fi_interpolate_atlas_hudfall` equals `fi_interpolate_hudfall` bit for bit.
  - Text with 2 to 6 px gaps at 16 px a frame: the output equals `_hudprev`'s (candidate 3 would change 3864 pixels in
    a like case).
  - The earlier cases pass unchanged; 27 checks in all.
- `check-screen.py --selftest` (SDR and `--hdr`): two new pocket cases. A strip inpainted flat is found and judged
  "flat"; the current frame there is found and judged "textured", out=cur 100%. The other cases are unchanged. Through
  the h6s manifest on a real capture it loads and prints the `FSR_HUDFALL` line.
- In the synthetic runs, the pocket pixels that differ from the current frame (2 to 6% of the pocket) all lie in the
  outer two rows and columns that the border repair rewrites (28 runs of 28): the frame compared with is the unrepaired
  one. In a capture the frames are the repaired ones.
- The list lint passes on h6s: 2417 words a list, 99 passes, as h4s.
- Option off: the h4s configuration still gives `dee16566...`, and the normal payloads `097ef177...`, `a47e9215...`,
  `2f2c94fc...`. All 88 earlier `.bin` and `.spv` in `out/fsr`, and the h4s manifest, are byte for byte as before.
- h6s: `a87d5e556fe9d8bfceb0cf30d70d859d4237583a6a158c2b18a7aa9f2d184f35`. Its manifest differs from h4s's only in the kernel name (two passes) and `hud.fallback`.

### Cost (estimate)

A few comparisons a pixel, and one more load where the fallback fires; the code grows by 64 bytes. Well under 0.02 ms on
a `fi_interpolate` of 1.5 to 2.1 ms. Not measured.

### On the console (run 60, h9s, HDR, 2026-12-01; `out/keep/check-screen-run60-*.txt`)

h9s is the release configuration plus `FSR_HUDPREV=1 FSR_HUDFALL=1 FSR_CAP=screen`, with the injector's loop log
buffered. One run of 660 s: no crash, every ladder stage passed, the list 5.64 to 6.08 ms in play, the game 33.2 to
35.0 ms a frame. Eleven whole-screen captures, seven of them with pockets (fast turns right and left, one diagonal):

- **The kernel does what the patch says.** The strip left of the minimap (25752 to 28164 display pixels) is "textured"
  with output = current in 98.4 and 98.8% (right turns) and 91.1 and 91.7% (left turns); the strip below the minimap
  92.8%. The small areas beside the top elements are lower, 46.6 to 96.7%: there the prediction (the game's vector at
  the pixel) and FSR's scattered field disagree more. The covered regions are the current frame in 100% as before and
  `FSR_HUDPREV`'s coverage is consistent in every capture.
- **"Both on the HUD" stays flat**, as designed: one area of 536 to 1100 display pixels between two elements in three
  captures.
- **By eye it is a trade, not a cure.** Crops of the generated frame: the strip beside the minimap holds the scene's
  texture where h4s and f1 had a flat fill. But it is a patch of the current frame inside an interpolated picture: in
  a left turn its upper end is a hard horizontal step at the minimap's top row, running to the screen's edge, and at
  the top right a fast turn leaves islands of the current frame beside the icons (a piece of a roof edge at the
  current frame's place, a dark blob). The PC's score had said as much (worse than the flat fill against a true mid
  frame in 12 of 14 synthetic runs). Whether a strip that stands still every other frame is less visible than one
  that goes flat every other frame is a question for the moving picture, and no capture answers it.
- The slow-turn and strafe captures (four, retakes included) have no pockets and say nothing: they landed in the
  camera's ramp-up (0.8 to 4.6 px a frame).
- The menu: 16 of 17 open/close cycles came through with the loop's log buffered ("writing the lines 0" in every
  stage's line; a stage holds the loop 2.1 to 2.6 s). The "second clock to that list" means were 121 and 100 ms in
  c10 and the continuous watch (about 4 ms in the other stages); both passed, cause unknown.

So a candidate without the option is kept beside the ones with it (h8: `FSR_HUDPREV=1` alone).

### Not checked

- Whether the strip's stutter is less visible than the flat flicker. That was the reason for the choice, and it is a
  guess until seen in a recording.
- The prediction in `check-screen.py` uses the game's vector at the pixel, not FSR's scattered field (see run51-diag's
  band below the minimap). It cannot see the "partner rejected by the mask" case: the capture has no depth.
- The pockets between two HUD elements (both samples on the HUD) stay flat at fast motion: 600 to 1100 display pixels
  each in the turn captures.
- Unblending the translucent minimap would give the true content under the HUD, since the scene is partly visible
  through it. The game's blend in HDR is not known, so it was not tried.
- The atlas kernel was compared on lavapipe only. `FSR_CAP=hud` with the option was not built.

## The menu in the first minute, an FSR 3 preset, a mode change (m1 to m3, 2026-12-01)

### What the owner saw

LPZ's menu did not react right after the game's start (the combination needs a hold of 400 ms; "switching the fps
counter off does not work"). The injector's main loop reads the controller 100 times a second and then does its
once-a-second work; whatever blocks in that work leaves the menu deaf, and a press that begins and ends inside is lost.

### Where the time went

- m1 ticked the menu inside the two watches (`fsr_up_watch`, `fsr_cp_watch`): not enough. Run 58: of five open/close
  cycles sent during the ladder two opened and one closed; the 10-second lines showed 870 of 1170 flips not seen, about
  10 s of standing loop a stage, where the watches are 2 to 3.5 s.
- m3 measured a stage (`... held the loop for N ms: tables, blocks, watch, its report, writing the lines`), wrote the
  stage's lines through a second, fully buffered handle on the log, and rebuilt LPZ's tables only when the descriptors
  changed. Run 59b, both starts alike: a stage holds the loop for 2.0 to 3.6 s, of that 0.5 s looking for calls of the
  upscaler and 1.5 to 3.0 s the watch (both tick the menu), 0.04 to 0.1 s the blocks, 0 to 4 ms the report and the
  lines; the first stage's rebuild of the tables is 0.06 s. So the 6 s a stage that went were the 90 lines on the
  unbuffered handle: **a line on the unbuffered log is a write of its own, tens of milliseconds each.**
- Since then the whole main loop logs through the buffered handle, written out once a second (the reports every 10 s
  were a few such lines in a row, enough to lose a short press in normal operation); the texture scan (7 s at t = 35
  and 125 after the vectors are ready) ticks the menu too.

### What m3 does (all behind `LPZ_FSR`; the normal payloads byte for byte the same)

- `fsr_menu_idle` (upinject.h): the menu's tick every 10 ms from the watches' poll loops and from the scan. A poll of
  the copy's watch must not come a flip late (an append whose tag is overwritten unseen counts as not executed: the kill
  switch), so in such a tick `menu_logic.h` puts off the settings file and the toast (`g_menu_defer`) and the tick
  writes no log line; `fsr_menu_pay` does it after the watch's last poll and logs `menu: used while a watch held the
  loop: ...`.
- **An FSR 3 preset and mode entry.** The menu could leave the FSR mode (Preset, or Advanced > Mode) but had no way
  back: the mode was reachable only through the config. "FSR 3" is now preset 4 (behind "Custom", so LPZ's preset
  numbers stay) and the last entry of the modes; `preset=3 modo=fsrteste`, the first release's config, reads as it.
  A render resolution other than 60% says "FSR 3 needs 60%" (the copy refuses any other size). Since 2026-12-03 the
  FSR build's menu has no preset, mode, sharpness or resolution entry at all, and the load pins `modo=fsrteste`,
  `preset=4`, `res_pct=60` and `lista_ib=0` (`fsr_cfg_pin` in `menu_logic.h`): `preset=3` now logs a correction once
  and the file is written again with 4.
- **The copy is disarmed before a mode change** (`fsr_copy_leave`, before `pipe_switch` frees the sequence's memory):
  a block of the copy names the control area and the copy image in that memory, and until now the routine went on
  appending blocks after the mode was gone. Disarm, 300 ms for the blocks already appended, back to waiting, the guard
  file removed (a change inside the ladder is not a crash; before, the file stayed and the next start did not arm).
  When the mode comes back the stages that passed are skipped and `run` arms it again. The revert of a failed switch
  goes back to the FSR mode (it went to mode 1).

### On the console (run 59b, m3, HDR; `out/keep/mihawk-run59-m3*.txt`)

- The ladder passed in both starts (seven stages, ARMED, armed and healthy; no incomplete, failed or refused stage),
  with menu cycles sent into it in the second start. Wall time from s1 to ARMED 47 to 60 s, the scan and the cycles
  included (the log's `t=` stands still while the loop is held: "armed at t=39" was never 39 s).
- Open/close cycles (the combination 700 ms, Circle 80 ms), one a tool call: during the ladder 7 of 8 fully effective,
  three of them with their event inside a watch (the log's `menu: used while a watch ...` line); the one without any
  event fell, by order and clock, on the texture scan, the only sample of the scan's tick. After arming 10 of 10.
- Leaving and coming back, armed and healthy: `the mode changes (armed and healthy): disarmed (armed now 0, appends
  4576)`, the switch to MihawkGen + Guard ok, the game on for 70 s; back to FSR 3: `mode guard: mode 10 ok`, six stages
  `passed before, skipped`, `run` passed, ARMED, armed and healthy after 20 s (638 appends), every 10-second line
  fresh; the config then `preset=4 modo=fsrteste`. In that `run` the menu was open (frame generation paused): no flip
  list had the copies (`none 18`), which the verdict does not need.
- One d-pad press of 120 ms was lost in normal operation (in MihawkGen + Guard, whose list takes 10 ms): the buffered
  loop log came after this run.
- A capture at 289 px a frame: HUD left alone, the border repaired, the kept coverage equal to the rule.
- **The start before (run 59) took the console down while the payload was being sent**, before the game was started
  (no heartbeat of the shell, `orbis_audiod` with ACM_FATAL_ERROR_ASYNC; `out/keep/klog-run59-send.txt`). The injector
  does not run before the game does; the same payload was sent again afterwards (run 59b) without anything. Cause unknown; the
  console had been up for 2.6 hours of test runs.
- After a fresh jailbreak the virtual controller belonged to no user: presses reached neither the game nor LPZ until
  `ps5_detach` and a press of PS.

## The car's rear on the road (`FSR_STILL=1`, g1)

### What the owner saw

In the owner's session with v0.2.0 (h10, HDR, 2026-12-02, recordings `out/keep/rec/owner-a/`), while driving in the
chase camera: every generated frame shows a half-transparent copy of the car's rear (bumper, licence plate, exhaust
pipes) on the road just below the car, displaced downwards by about half the road's motion per frame (a1 at 8 s, a4 at
28 to 34 s, a bridge in daylight), and the car's shadow is unsteady: its front edge is drawn twice, one edge where the
game's frames have it and one about 20 display pixels further down, with a half-dark band between them.

### The cause, as found (PC, lavapipe, the six SDR `in` captures of run 62 taken while driving)

The PC chain in v0.2.0's configuration (DM, SIL, border repair, flow lite; the HUD options do nothing away from the HUD
and an `in` capture has no HUD layer, so they were left out) shows the copy on every capture: on run62-drive-2 a full,
sharp copy of the plate and bumper some 140 display pixels below the car.

- **The measure.** The ghost zone is every display pixel whose previous-frame sample (p + h, h the half vector of the
  game field entry at p, as `fi_interpolate` samples) lands on content that stands still on screen and is near (game
  vector under 6 render pixels, view depth under 12 m) while p itself moves. There the previous frame shows the car, so
  the right pixel is the current frame's sample (p - h). Counted: display pixels off that by more than 24 codes. Zones
  of 118000 to 196000 display pixels; v0.2.0 has 5004, 56786, 67828, 47650, 39484 and 48476 such pixels on drive-1 to
  -6 (mean error 7.7 to 31.3 codes; drive-1 is slow, leaving a driveway). An oracle (v0.2.0's mask with the previous
  frame rejected in the zone, given to the rest of the chain) gives 286, 259, 721, 5621, 85 and 57 (mean 0.3 to 1.8):
  the floor of any change to the mask.
- **Not the mask's patches, not the constants.** Stock FSR, `FSR_DM` (v0.1.0's mask) and `FSR_DM` + `FSR_SIL` give the
  same mask in the zone on five captures (on drive-4 `FSR_SIL` accepts the previous frame at 2689 texels more of the
  car's lower rim, where the current frame left no depth estimate; v0.1.0 rejects both frames there): v0.1.0 has the
  ghost too. The field of view as logged while driving (0.94 rad, vertical or horizontal, against the sequence's 0.73)
  and the optical flow (full or off against lite) change the zone's count by at most 0.8% on drive-2 to -6 and by up to
  5% on the slow drive-1 (5004 -> 5203 / 4872 with the field of view, 4945 / 4762 with the flow full / off); drive-6's
  field of view was not run. Near and far are the on-foot values in the hook's log while driving.
- **Traced** (drive-2, the road just below the bumper, about 4 m from the camera): at p (render 1170, 1128) the field's half vector is 82.6 render
  pixels up, the previous-frame sample at (1170, 1045) is on the car (current dilated depth 4.40 m, the car's own vector
  2.4 px). The mask compares the depth estimate at p, 4.00 m, with the reconstructed previous depth at the sample, also
  4.00 m: the road itself. `fi_reconstruct_and_dilate` scatters every current-frame pixel along its full vector with its
  current depth and keeps the nearest; the road comes towards the camera by the car's travel each frame, so the road
  pixels from below land in front of the car (4.00 against 4.40 m) and the car is not in that image there. So the test
  compares the road with itself and accepts the previous frame. The same holds at every probed texel (4.14 against
  4.43 m, 3.81 against 4.39 m, 4.24 against 4.44 m). Over the whole zone (texels with a depth estimate, drive-1 to -6):
  the reconstructed previous depth at the sample is within 1% of the estimate at p in 69 to 88% of them, and the car
  at the sample is FARTHER than the estimate in 58 to 86% (median ratio 1.01 to 1.10). The test only rejects a
  previous-frame tap that is nearer than the estimate, so where the car is farther no separation constant and no
  correct reconstruction of the road could reject it: the road's estimate at the interpolated frame is itself too near
  (its current depth). Inferred, not measured: the road's true previous depth (about the car's travel farther) would
  put it behind the car, by a margin near the separation the test demands at 4 m (about 0.17 m). So it is neither "the
  test is not made" (the patches change nothing there) nor "the gap is under the threshold": the depths the test
  compares are the moving surface's current ones, and the occluder is not nearer than those.

### The change

`tools/fsr/ffx-still.patch` (on top of `ffx-dm.patch`, with or without `ffx-sil.patch` and `ffx-atlas.patch`; its own hunk
at the end of `computeDisocclusionMask` and one define in the pass's binding list): where the field entry at p is a real
one, the current frame's dilated vector at the previous frame's sample position s = p + h is read. If it is shorter than
0.15 of h, differs from h by more than 4 render texels, and the thing at s is not clearly farther (its dilated view depth
at most 1.25 times the depth that the entry's high priority encodes, P = 1023 / (1 + z^0.33) as in `FSR_SIL`), the
previous frame is rejected. Something that stands still on screen at s and is visible now was at s in the previous frame
too, in front of the surface that moves there. The kernel binds `r_dilated_motion_vectors` (binding 7, an image the
chain has anyway). Behind `FFX_FRAMEINTERPOLATION_STILL_OCCLUDER`, inert without it. Kernels
`fi_disocclusion_mask_dm_still` and `_dm_sil_still` (PC, 4196 and 4316 bytes), `_atlas_dm_still` and `_atlas_dm_sil_still`
(console, 5044 and 5164 bytes against 4892 for h10's; 11 bindings, 32 lanes, accepted); build.py groups `fistill`,
`fiastill`, `fisilstill`, `fiasilstill`; `FSR_STILL=1` (needs `FSR_DM=1`) in `sequence.py` and `build-test.sh`,
`"still": 1` in the manifest, `FSR_SEQ_STILL` in `fsr_copy.h`, the injector's first line names `FSR_STILL=1`; fichain's
`still=True`, fgcap's `stage_table(still)` (the mask stage then also reads the dilated vectors) and `record(still=)`,
check-fg's kernel variant line compares against the kernel without `_still`, `FG_STILL=1` for its selftest.
`FSR_WINY` places the capture window's top at a render row (default centred as before).

### How the rule was found (numpy on v0.2.0's mask, the rest of the chain on lavapipe)

- The field entry at s as "the thing that stands still" (the first form): misses drive-1, where the car moves 4 to 5
  render pixels a frame (an absolute limit of 2 px), and the car's lower rim, where the road arriving from below wins the
  field entry (drive-4: 2715 texels of the zone kept the previous frame, the exhaust pipes copied).
- The current frame's dilated vector at s, relative limit: reaches the oracle in the zone, but with the depth test
  against the estimate at p it also fired on thin objects in front of the sky and made an inpainted blot beside a road
  sign on drive-2 (there p's entry is the sign's own secondary vector, the background at s is far behind the sign).
  With the depth the entry encodes (the surface the vector belongs to), the blot is gone and the sky is never an
  occluder.
- The game's own (not dilated) vectors at s: no better in the zone, four to seven times the changes elsewhere. Not kept.

### Numbers (PC, the kernel; the same as the numpy rule to 4 texels of 69012)

Ghost zone, display pixels off the current frame's sample by more than 24 codes (mean error), v0.2.0 -> `FSR_STILL=1`,
and display pixels outside the zone changed by more than 4 codes:

| capture | zone | v0.2.0 | with `FSR_STILL` | oracle | changed outside |
|---|---|---|---|---|---|
| drive-1 (driveway, slow) | 125037 | 5004 (7.68) | 286 (0.39) | 286 (0.39) | 12763 |
| drive-2 (straight road) | 189914 | 56786 (27.11) | 744 (0.51) | 259 (0.34) | 7159 |
| drive-3 (straight road) | 165331 | 67828 (31.32) | 721 (0.52) | 721 (0.52) | 7490 |
| drive-4 (bridge) | 195954 | 47650 (20.28) | 5561 (1.80) | 5621 (1.84) | 16307 |
| drive-5 (curve) | 117996 | 39484 (27.13) | 83 (0.29) | 85 (0.29) | 4014 |
| drive-6 (curve) | 133747 | 48476 (28.45) | 57 (0.27) | 57 (0.27) | 5581 |

In the crops the copy of the bumper, the plate and the exhaust pipes is gone (`out/ghost/g_d2_*`, `g_d4_*`; PC files, not
in the repository). The changes outside the zone are beside the car's sides, its mirrors and aerials (where the
previous sample also lands on the car); on drive-4's fire map of the vector rule with the sky left out, nothing fires
away from the car but a few texels of wires. Without `FSR_SIL`
(v0.1.0's mask plus the option) the zone is the same except drive-4 (4663, mean 1.58), but outside the zone 16000 to
108000 pixels change against v0.2.0, the `FSR_SIL` difference itself.

Regression, the same kernel against v0.2.0, display pixels changed by more than 4 (24) codes:

- On foot, the SDR `in` captures of run 52 and run38-in6: strafe-l 20 (0), strafe-r 0, strafe-r2 2 (0), walk 95 (0),
  walk2 0, walkturn 0, run 14 (1), turnslow 0, run38-in6 1736 (359). The mask changes at 61, 0, 4, 51, 0, 0, 4, 0 and
  892 render texels (the previous frame newly rejected, nothing newly accepted, the current frame's test untouched;
  while driving 35431 to 65741). run38-in6's changes lie along the character's forearm, where the background moves
  under it; the crops (`out/ghost/g_run38-in6_*`) show no visible difference beyond a slightly cleaner edge.
- The synthetic third-person scenes of "The contour line" (tp.py, the released chain with sil2 against the same plus
  `FSR_STILL`): the same counts in every region (pixels off the true mid frame by more than 8 and 24 codes, mean error)
  at 7, 20.7, 61.3 and 119.6 px, diagonal, walking, the near picket fence at 20.7 and 36.3 px, the fence moving at 20
  over a background at 20 (`CM=40`) and against it (`CM=-40`), at 60 over 20 and at 30 over a still background (the
  second pass's cases, its numbers reproduced). There the static character is 1.7 m and the background 4.2 m and more
  away: the band is rejected by depth already, or the thing at the sample is far behind the moving surface, so the
  rule does not change the mask; these scenes show no loss and cannot show a gain.
- The same scene with the character 4.0 m away, just in front of the fence at 4.2 m (`D2=0.0125` in a scratch copy of
  tp.py: the car's case, a still object barely nearer than the surface sliding under it): pixels off by more than 24
  codes 99151 -> 87385 at 20.7 px and 428962 -> 406796 at 61.3 px, the silband 22021 -> 10185 and 56971 -> 34681,
  the region "only one frame shows it" 2828 -> 31 and 23580 -> 8782, no region worse by more than 70 pixels. With the
  character at 4.35 m, BEHIND the fence's depth but drawn in front of it (an inconsistent scene, run by mistake), the
  character's own pixels get worse (29244 -> 64559): there the field entry over the character is the fence's (nearer by
  depth) and the 1.25 slack lets the rule reject the character's previous frame. The slack is for the car, which is
  farther than the road's (too near) estimate; content whose depth order contradicts its drawing order (decals,
  overlays, transparent surfaces drawn over a nearer depth) could meet the same.
- The fast-turn scene (synth2) was not run: a pure camera turn has nothing that stands still on screen. A camera that
  stands while things move past was not run either.

### What is left below the car (not cured)

- **The car's lower rim.** The exhaust pipes and the plate's lower edge are drawn as road in the generated frame, in every
  variant (stock FSR included): `fi_game_motion_vector_field` scatters the road from below half-way up with its
  current depth, which is nearer than the car's rim, so the road's entry wins the field there and both frames are sampled
  with the road's vector. The same depth-along-the-vector assumption as above, in another pass; not built.
- **drive-4's rim texels without a depth estimate** (3171): with the option both frames are rejected there (as v0.1.0
  does) and inpainting draws light blurred blocks where the exhaust pipes are; v0.2.0 drew the pipes' copy instead.
- **A stepped band at the zone's lower end** (drive-1 most): where the dilated vectors of the car's lowest row are the
  road's (the 3x3 depth dilation picks the nearer road), the rule does not fire and the previous frame's shadow is
  blended in; the step is the field's block structure.

### The shadow

The car's shadow lies on the road and moves with the car; the game's vectors there are the road's. So the previous
frame's sample (p + h) draws the shadow edge half the road's motion too far up, the current frame's (p - h) half the
motion too far down, and where both are accepted the 50/50 blend shows two half-dark edges: the doubled front edge the
owner saw. With `FSR_STILL` the zone takes the current frame alone, so below the car the shadow is drawn once, displaced
by half the motion (crops of drive-1, -2, -4). In a box from the car's bumper to 300 display rows below the zone the
mask with `FSR_STILL` takes both frames at 67 to 81% of the render texels, the current frame alone at 16 to 28%, the
previous alone at 2 to 4%, neither at 0.1 to 1.2%: the shadow's pixels are written by the game-vector path, not by
inpainting. The optical flow does not change it: in a box from the car's bumper to 300
display rows below the zone, full against lite changes 0.01 to 0.12% of the pixels by more than 8 codes, off against lite
0.05 to 0.56%; inpainting writes 0.3 to 1.5% of that box. **Inherent to the game-vector path** on this input: nothing
in the vectors or the depth says that the shadow does not move with the road.

An idea from the review, a zero-motion hypothesis in `fi_interpolate` (where prev(p) and cur(p) agree but the two
vector samples do not, take the blend of prev(p) and cur(p)), tried as a post-process on drive-2: per pixel it fires on
5.2% of the picture and on the sunlit road it fires at random (the road's grain moves under a static shadow edge, so
single-pixel differences are as large as the edge), which makes speckle; with the luminance boxed over 5x5 or 9x9
display pixels it fires on 4.8 and 4.6% and still speckles. Not built. A cure would need a decision per region rather than per pixel, which is what the optical flow is for, and
the flow does not change these pixels (above).

### The proofs (PC)

- `check-fg.py --selftest` passes for the default, `FG_DM=1`, `FG_DM=1 FG_SIL=1 FG_OF=lite`, `FG_DM=1 FG_STILL=1`,
  `FG_DM=1 FG_SIL=1 FG_STILL=1` with flow lite and off, and `--hdr FG_DM=1 FG_SIL=1 FG_STILL=1 FG_OF=lite` (the synthetic
  scene has nothing still on screen: the variant line there says "not told apart").
- `check-fg.py --selftest --hdr` of run62-drive-2 through g1m's manifest: the disocc stage equal in 100% of 549569 texels,
  and where `_dm_sil_still` and `_dm_sil` differ (55734 determined texels) the capture equals the former in 100.00% and
  the latter in 0.00%. The other direction (a capture of `_dm_sil` judged through g1m's manifest fails the line) follows
  from those two numbers; it was not run.
- `listlint.py` in every build; its `--selftest` on g1's lists catches every injected fault. On g1m's (a disocc capture
  with `FSR_PROF`) the selftest cannot place one of its faults (no capture pass of the kind it looks for); not
  investigated, the build's own lint passed; the same selftest stops the same way on h10m's lists (rebuilt to its hash
  061ee851...), so it predates this change.
- `check-atlas.py`: the still kernels' atlas variants equal the mip-chain ones bit for bit (`_dm_still`,
  `_dm_sil_still`), and each differs from the kernel without it where the current frame stands still (88020 texels at
  4K), so the branch runs on lavapipe in the console's form too.
- Without the option nothing changed: the v0.2.0 command gives 76679332b9b98868..., `tools/docker-build.sh` 097ef177...,
  a47e9215..., 2f2c94fc..., before and after.

### Cost (estimate)

One more texture fetch (the dilated vector at s) for every texel with a real field entry, and a depth fetch and a pow
where the vector tests pass (the zone and its edges): a few hundredths of a millisecond in a pass of 0.33 to 0.42 ms,
not measured. No new image (219.7 MiB as h10), the list as long as h10's (2459 words).

### On the console (run 64, g1m, 2026-12-02; `out/keep/check-fg-run64-foot-*.txt`, `check-prof-run64-*.txt`)

g1m in HDR for about 40 minutes of play, then again in SDR for six: the first log line holds `FSR_STILL=1`, the
ladder passed, armed at t=54 and t=36, no failed check.

- **The console runs the kernel.** Two captures at a fast turn on foot, both `disocc ok`. One tells the kernels
  apart: where `_dm_sil_still` and `_dm_sil` differ (232 determined texels) the console equals `_dm_sil_still` in
  100.00% and `_dm_sil` in 0.00%; the mask equals the PC's in 99.9999% of 702767 texels. The other has 31 such
  texels ("not told apart").
- **Cost:** the mask pass 0.364 ms standing and 0.456 ms turning, 0.03 to 0.04 ms over h10m's 0.333 and 0.417;
  `fi_interpolate` 2.31 and 2.42; the sum of the passes 6.07 and 6.45 ms (6.11 and 6.46 in h10m).
- **Endurance:** LPZ's menu three times, a pause of 20 s, the preset to "Balanced" and back to "FSR 3" (disarmed,
  armed again), the game's map, a respawn, the console's control center: 175 of 206 ten-second lines all fresh, the
  others in those interruptions and the start, fresh again by itself each time. The list 3.8 to 6.9 ms (median
  6.0), the game 33.2 to 37.4 ms a frame.
- **Not shown: the picture while driving.** The agent could not get a car onto a straight road through the virtual
  controller in HDR or SDR (a car reversed into a canal, a failed carjack, cars stuck in a hedge), so there is no
  driving capture, profile or recording of this build. The character died once and was arrested once on the way
  (the game takes money for both). Driving tests need the owner at the controller.

### Builds g1m and g1 (2026-12-02)

v0.2.0 plus `FSR_STILL=1`: g1m with `FSR_CAP=disocc FSR_WIN=2304x320 FSR_WINY=944 FSR_PROF=1` (render rows 944 to 1263,
where the car's rear is; 211.8 MiB, 3071 words), g1 with the default HUD capture (219.7 MiB, 2459 words). What each run
must show: `out/fsrtest_g1_READY.txt`.

### Not checked

- The console: whether it runs the kernel (g1m) and its cost, and the picture while driving (g1).
- HDR: every PC number is on SDR captures; the rule reads vectors and depth only.
- The on-foot gain or loss has no truth on the real captures (changes are few and were looked at, not scored).
- Other vehicles' cameras (first person, the hood camera), other vehicles that drive beside the player's at its speed
  (they also stand still on screen and would reject the previous frame behind them), motorbikes and boats.
- The thresholds (0.15, 4 texels, 1.25) are set on these six captures; the "changed outside" counts are not judged
  pixel by pixel.
- Content drawn in front of a nearer depth (see the inconsistent synthetic scene above).

## The car's shadow (`FSR_SHADOW=1`, g2)

### What is wrong

In the chase camera the car's shadow lies on the road and moves with the car: it stands still on screen while the
game's vectors there are the road's, 50 to 140 display pixels a frame on the run 62 captures. `fi_interpolate` samples
the previous frame half a vector one way and the current frame half a vector the other way. Both samples then land
beside the shadow, and the generated frame shows its edge twice or the whole shadow displaced. With `FSR_STILL` the zone
below the car takes the current frame alone, so the shadow is drawn once but displaced ("The shadow" above). Below the
shadow, where the current frame's sample is off the screen and the previous frame's is in the shadow, there is a dark
band at the bottom of the frame. Nothing in the vectors or the depth tells that the shadow does not move with the road,
and FSR's own similarity test does not help. `NormalizedDot3` divides by the longer colour, so it is sensitive to
brightness. A zero flow leaves no entry in the optical flow's field. And `fDisoccludedFactor` forces the game path's
similarity to 1 wherever one frame is rejected, which is the case in that zone.

### The measure (PC, lavapipe, the six SDR `in` captures of run 62 taken while driving)

The shadow zone is every display pixel where three things hold:

- the low-pass content (luma boxed over 17 x 17 pixels) is the same in both frames (difference under 6 of 255);
- the field moves (|2h| at least 16 display pixels);
- at least one game-path sample on the screen, previous at p + h or current at p - h, differs from that still content
  by more than 20.

The zone is opened by a 15 x 15 square, so only large regions count, and the minimap's rectangle is left out. There the
truth is taken as Z, the mean of the two frames' low-pass luma at p. The error is |box17(luma(out)) - Z|, scored at
least 9 pixels inside the zone so that the box reads nothing outside it. An oracle that writes the zero-motion blend in
the zone has a mean error of 0.25 by construction: the floor. "Far" counts the pixels more than 64 pixels from the zone
that the change moves by more than 4 and 24 codes (largest channel).

### The change

- **`tools/fsr/shadow_decide.comp`** (one wave of 8 x 4 blocks a group, 5028 bytes, 6 bindings, 32 lanes, accepted;
  build.py group `hc`; image sizes from its push constants, not from the descriptors). It decides per block of 16 x 16 display pixels, on the optical flow's luma pyramids. Level 4
  (240 x 135) is the decision grid and level 3 a finer check. Luma is compared as 16 log2(luma + 8): illumination is a
  factor, and in HDR the pyramid holds the PQ signal, which is close to logarithmic already. The terms for a block q,
  with v the dilated vector at its centre in display pixels and h = v / 2:
  - e0 = |Lp(q) - Lc(q)|;
  - D, the largest distance of the on-screen game samples Lp(q + h) and Lc(q - h) from their mean z;
  - rg, the mean of |Lc(q) - Lp(q + v)| and |Lp(q) - Lc(q - v)| (the game's vector does not explain the frames at q).

  Score = ramp(rg over max(4, 2 e0)) x ramp(D over the same) x ramp(|v| over 16), ramps of 4 (8 for |v|) units. The
  score is 0 in three cases: e0 > 6; a level-3 texel of the block differs by more than 8; or one of five dilated vectors
  in the block is shorter than half of v. The last is something that stands still in the block itself (a character's
  edge, the car), which FSR's own path and `FSR_STILL` handle. The weight is w = sat(2.5 m - 0.75), with m the 3 x 3
  mean of the score. Output: one word a block, R = 255 w and G and B the two frames' level-4 luma, in a buffer whose
  rows are the grid's width rounded up to 64 words.
- **`tools/fsr/ffx-shadow.patch`** (on top of every other patch; behind `FFX_FRAMEINTERPOLATION_STILL_SHADOW`, inert
  without it). In `fi_interpolate`, after the optical flow's mix, it filters the decision bilinearly at the pixel. Where
  w > 0 it compares each accepted, on-screen game sample's level-4 luma (at p + h and p - h) with Z, the pixel's mean
  of the two. If the better one is within 3 units, it takes that sample's colour (`fRaw`). Otherwise it takes the
  blend of the two frames at the pixel. The result is mixed in by w, and the inpainting weight is multiplied by 1 - w.
  The buffer is binding 11 of the pass, a structured buffer, because a texture would not fit
  `fi_interpolate_atlas_hudfall`'s descriptor table (752 bytes of 768). Kernels:
  - `fi_interpolate_atlas_hudfall_shadow`, the console's: 7792 bytes, 16 bindings, accepted;
  - `fi_interpolate_hudfall_shadow` and `fi_interpolate_shadow`, for the PC.

  build.py groups `fihfs`, `fihmfs`, `fis`; they must come last in a build command.
- **Plumbing.**
  - `sequence.py` and `build-test.sh`: `FSR_SHADOW=1`. It needs `FSR_HUDFALL=1`, whose kernel it is built on, and the
    optical flow (not `FSR_OF=off`).
  - The decision is a linear R32UI image of 256 x 135, bound raw ('B'). `shadow_decide` runs once per history variant
    (mode 5 + h) on that variant's pyramid and the one before, right before `fi_interpolate`: three passes, of which a
    list runs one.
  - Manifest `"shadow": 1`; `FSR_SEQ_SHADOW` in `fsr_copy.h`; the injector's first line names `FSR_SHADOW=1`.
  - fichain `shadow=True`; fgcap's stage `shadow` (inputs: levels 3 and 4 of both luma pyramids and the dilated
    vectors; output: `still_shadow`), and the interp stage then also reads the decision.
  - check-fg's rule "shadow": G and B equal and R within one code in 99.5% of the determined blocks; how many blocks
    fired is printed. `FG_SHADOW=1`, with the faults `shadow` (the buffer as nothing wrote it) and `shadowr` (5% of the
    weights 3 codes off).
- **A fix to the capture, found by the `shadowr` fault.** Stock `fi_inpainting` stores alpha 1 into the inpainting mask
  wherever it inpaints (`StoreFrameinterpolationOutput`), so the frame's mask at its end is not the one the colour
  pyramid and `fi_inpainting` read where it lay between 0 and 1. The capture now copies the mask after its second run of
  `fi_interpolate`. Inferred, not checked: the masks in earlier captures were 0 or 1 where it mattered, since no check
  failed by it. It changes only builds that capture the mask, none of those named below.

### How the rule was found (numpy on the PC chain's images, then the kernel)

- **Per pixel:** fires on 5% of the picture and speckles on the sunlit road (the earlier section).
- **On level 3** (480 x 270): worse on the synthetic fence (sh61).
- **Linear luma:** fires on railings and fences whose texture differs only a little in brightness. The log domain
  separates them by a threshold of 4: railings differ by 0.6 to 2 units, a car's shadow by about 34 in SDR. In HDR it
  is about 13 (PQ codes on run57-of-walk: lit ground 120, the character's shadow 62 to 69). Inferred, not measured on a
  driving capture in HDR.
- **Illumination transfer** (the moving texture times the shadow's ratio, or plus its difference): halos at the shadow's
  edges, worse numbers.
- **The zero-motion blend alone:** blurs the moving texture under the shadow. Taking the game sample that matches the
  still content keeps it sharp.
- **A stronger vote (gain 3, offset 1.5):** loses too much of the shadow.
- **Both vector directions unexplained** (rg as the minimum, not the mean), tried against the synthetic losses below:
  - the synthetic shadow scenes keep `FSR_STILL`'s error (sh61 7.50, sh120 9.50, shv60 6.28);
  - the drives get worse (drive-4 mean 4.89 -> 6.61, drive-6 5.86 -> 9.84).

  Not used.

### Numbers (PC, the kernel)

Shadow zone, display pixels off by more than 8 and 16 (mean error), v0.2.0 + `FSR_STILL` against the same plus
`FSR_SHADOW`; v0.2.0's mean; far changes against `FSR_STILL`, more than 4 and 24 codes:

| capture | zone (scored) | v0.2.0 mean | `FSR_STILL` | with `FSR_SHADOW` | far >4 / >24 | blocks fired (w = 1) |
|---|---|---|---|---|---|---|
| drive-1 (driveway, slow) | 139636 (66260) | 17.93 | 52659 / 41117 (16.17) | 2894 / 1146 (1.59) | 10334 / 2725 | 1004 (497) |
| drive-2 (straight road) | 259730 (141650) | 37.09 | 127765 / 90185 (59.97) | 30870 / 12947 (8.55) | 19452 / 19427 | 1566 (1018) |
| drive-3 (straight road) | 192828 (87937) | 55.99 | 84449 / 83709 (97.44) | 13268 / 7610 (6.38) | 346 / 284 | 1316 (767) |
| drive-4 (bridge) | 128186 (50381) | 79.21 | 49689 / 46061 (90.01) | 8743 / 3579 (4.89) | 1942 / 1366 | 1097 (520) |
| drive-5 (curve) | 144061 (80960) | 50.63 | 77815 / 73400 (78.76) | 4028 / 1965 (2.28) | 2781 / 732 | 1210 (790) |
| drive-6 (curve) | 118049 (37041) | 66.75 | 36458 / 35259 (110.03) | 8251 / 4503 (5.86) | 4769 / 1831 | 869 (438) |

The floor is 0.25. The kernel fires in 2.7 to 4.8% of the 32400 blocks (w above 0; in brackets, w = 1). `FSR_STILL` alone is worse than v0.2.0
here: v0.2.0's 50/50 blend of two displaced shadows is closer to the still shadow's low-pass than one displaced
shadow.

What the far changes are:

- **drive-2:** mostly the frame's bottom strip below the shadow, where `FSR_STILL` left the dark band. That is an
  improvement, but the measure counts it as a change.
- **drive-1:** small spots.
- **drive-6:** small light blobs on the posts of the bridge's left railing and near a waypoint marker. These are false
  fires on periodic posts (e0 about 0.4, D about 30, rg about 23: a post lands on the next post), visible in the crops.

The earlier ghost measure on drive-2 (the zone outside the shadow zone, more than 24 codes off) rises from 465 to 7704
pixels. They lie at the shadow's left edge and where a moving lane dash crosses the shadow. There the measure's truth
(the current frame's sample) is itself wrong at the still edge, and the lane dash under the shadow is partly doubled or
in the wrong place. Below the shadow on drive-2 there is a blurred dark rectangle with two pipe-like squares, where both
frames are rejected, inpainting fills, and the rule did not fire. `FSR_STILL` had a dark band there; this is no new kind
of fault.

Regression:

- **On foot**, the SDR `in` captures of run 52 and run38-in6, far changes against `FSR_STILL`, more than 4 / 24
  codes:

  | capture | far >4 / >24 | blocks fired (numpy rule) |
  |---|---|---|
  | strafe-l | 61 / 0 | 13 |
  | strafe-r, strafe-r2, walk2, walkturn, run, turnslow | 0 / 0 | 0 |
  | walk | 1218 / 0 | 21 |
  | run38-in6 | 30700 / 10776 | 339 (1.05%) |

  run38-in6 fires around the arm, the umbrella's edge, the glass door and the HUD's money display. The money display
  is left alone on the console by the HUD layer (see "The HUD" below). Its own shadow-measure zone improves from 51.39 to 20.29. The arm's crop shows no obvious
  harm. There is no truth to score these changes against.
- **The synthetic shadow scenes** (a still shadow of a rounded box, 420 x 200 plus 60 px rounding, on a textured
  background moving at 20, 61 and 120 px and diagonally at 60). Against the true mid frame, pixels off by more than 8
  and 24 codes (mean), shadow region / the rest, `FSR_STILL` -> `FSR_SHADOW`:
  - sh20: 31394 / 18414 (2.88) -> 30873 / 17571 (2.61); rest unchanged.
  - sh61: 118960 / 52498 (7.51) -> 100314 / 48349 (6.83); rest 476716 / 331023 (2.89) -> 484650 / 339140 (3.02), a
    loss.
  - sh120: 196637 / 83785 (9.51) -> 151342 / 61191 (7.09); rest 3.77 -> 3.76.
  - shv60: 122867 / 49289 (6.28) -> 64219 / 19834 (2.80); rest unchanged.

  The periodic fence of sh61 (period 70 px at 61 px of motion) is the adversarial case.
- **The synthetic third-person scenes** of "The contour line" (tp.py, `FSR_STILL` against the same plus `FSR_SHADOW`).
  - Unchanged in every region: h7, h20, walk, nf20, nfp60, nfn40, nfp30v, near20.
  - Changed, beside the near object where the background slides by a still character or fence and has little
    texture at level 4:
    - h61: all 3.18 -> 3.28; the band beside the character "near" 7869 -> 11892 pixels over 24 codes (mean 5.65 ->
      10.89).
    - nf36: all 2.85 -> 3.05; "only one frame shows it" 62303 -> 76025 over 24.
    - d43: all 2.21 -> 2.22.
  - Better: h120, all 4.19 -> 4.18, "neither" 14608 -> 11605.

  So the rule can fire where a smooth background passes behind a still object. The 3 x 3 vote limits that, and the
  still-in-block test catches only blocks the object itself covers.

### The HUD

All numbers above are from the kernels without the HUD (an `in` capture has no HUD layer); the console runs the
HUD-fallback variant. On drive-2, with a HUD layer over the minimap's place (640 x 376, 64 pixels from the left and
bottom edges, opaque) and the previous coverage and the fallback as in v0.2.0, `FSR_STILL` against the same plus
`FSR_SHADOW`:

- the rule fires in 6 blocks over the layer's place, where the frames have the minimap drawn in;
- 0 pixels change by more than 4 codes inside the layer, in a 32-pixel ring around it, and in the strips between it
  and the screen's edges;
- 354271 pixels change in the whole picture.

`check-atlas.py` also requires the HUD texels to be equal with and without the branch. Over the layer that follows
from `ffx-hud.patch`, which writes the current frame's pixel there after the branch. Why the ring stays unchanged
on this frame was not looked into (the weight there is 0, or the branch picks what FSR drew). The layer's shape is a rectangle, not the
real minimap's, and the frames' HUD is the game's own.

### The secondary items (not changed; the reasons inferred, not measured)

- **The car's lower rim** (the exhaust pipes and the plate's lower edge drawn as road) is decided by the game vector
  field, before `fi_interpolate`. The rule should not reach it: its still-in-block test leaves the car's blocks to FSR.
- **drive-4's light blurred blocks** where the exhaust pipes are come from inpainting where both frames are rejected
  (the earlier section). The rule fires only where a block's luma is the same in both frames, which the pipes' blocks
  should not be.

### The proofs (PC)

- `check-fg.py --selftest` passes:
  - with `FG_DM=1 FG_SIL=1 FG_STILL=1 FG_SHADOW=1 FG_OF=lite`, the synthetic scene: every fault fails its stage and only
    that, `shadow` and `shadowr` the shadow stage. The scene has no still shadow, so it fired in 0 blocks;
  - with the default options;
  - through g2m's manifest on run62-drive-2, in SDR and `--hdr`: the stage equal in 99.996% of the 25807 blocks the
    window determines (one block differs between two lavapipe runs with different fills), G and B in 100%; it fired in
    907 of them; the faults fail it;
  - and, after the change to the capture's mask: `--hdr`, `FG_DM=1`, `FG_DM=1 FG_SIL=1 FG_OF=lite`,
    `FG_DM=1 FG_STILL=1`, `FG_DM=1 FG_SIL=1 FG_STILL=1` with flow lite and off, the same with `--hdr`, and both with
    `FG_SHADOW=1` (SDR and `--hdr`).
- `check-atlas.py`, all checks hold:
  - `fi_interpolate_atlas_hudfall_shadow` equals `fi_interpolate_hudfall_shadow` bit for bit on a decision buffer of
    random weights and lumas, and reads pyramid levels 0 to 9;
  - its HUD texels equal `fi_interpolate_hudfall`'s;
  - it differs from `fi_interpolate_hudfall` where a weight is above 0 (8806677 texels at 4K): the branch runs in the
    console's form.
- `listlint.py` passes in every build. Its `--selftest` on g2's lists is in `out/fsrtest_g2_READY.txt`; on g2m's (a
  capture with `FSR_PROF`) it stops as it does on g1m's and h10m's.
- Without the option nothing changed, before and after:
  - the v0.2.0 command: 76679332b9b98868...;
  - the same plus `FSR_STILL=1`: 88cfb943f2d64d8b...;
  - `tools/docker-build.sh`: 097ef177..., a47e9215..., 2f2c94fc....

### Cost (estimate, not measured)

- **`shadow_decide`:** 4320 groups of one wave. Each group scores 60 blocks for its 32 (the 3 x 3 vote's border) with
  about 30 fetches a block from small images: about 2 million fetches, a few hundredths of a millisecond.
- **`fi_interpolate`:** four buffer loads per pixel everywhere (the bilinear filter of the decision; the buffer is
  138 KB, in cache) and eight more loads and four log2 where w > 0 (2 to 5% of the picture while driving). That is
  roughly a tenth of a millisecond on a pass of 1.8 to 2.1 ms.
- **Memory and list:** +0.19 MiB of images; g2's list is 2505 words against g1's 2459. With `FSR_PROF=1`, g2m measures
  both (`fsr_prof.txt`).

### Builds g2m and g2 (2026-12-02, not run on the console)

v0.2.0 plus `FSR_STILL=1 FSR_SHADOW=1`:

- g2m: with `FSR_CAP=shadow FSR_WIN=2304x320 FSR_WINY=944 FSR_PROF=1` (the decision whole, the luma levels, the
  dilated vectors over render rows 944 to 1263);
- g2: with the default HUD capture.

What each run must show: `out/fsrtest_g2_READY.txt`.

### Not checked

- **The console:** whether it runs `shadow_decide` and the patched `fi_interpolate`, at what cost, and the picture while
  driving.
- **New on the console:** a pass with 16 bindings whose descriptor table is exactly 768 bytes, and a structured buffer
  read through LPZ's raw binding of an image. If g2m fails, look at these first.
- **The interp stage on a console capture:** check-fg cannot judge it in a build with the HUD layer (as before); what
  shows the patched interpolation ran on the console is the picture. The shadow stage shows the decision ran.
- **HDR:** every number is on SDR captures. The thresholds in the log domain were set on SDR, and HDR luma is PQ codes,
  whose shadow contrast is smaller (about 13 against 34 units). The rule may fire less in HDR.
- **The on-foot changes** have no truth on the real captures. The synthetic losses (h61, nf36, sh61's rest) are real
  and small; no variant tried removed them without losing the shadow.
- **Other content that stands still on screen while the vectors move:** the shadows of other vehicles driving alongside,
  the shadow of a character the camera follows, clouds' shadows, screen-space effects.
- **The thresholds** (4, 6, 8 units, the vote 2.5 / 0.75, the pick tolerance 3) were set on these captures.

### On the console (run 65, g2i, 2026-12-02; `out/keep/check-fg-run65-*.txt`, `analyse-run65-*.txt`, `zeroctl-run65-*.txt`)

g2i is g2 with `FSR_CAP=shadow,interp FSR_WIN=2304x208 FSR_WINY=944 FSR_PROF=1` (a 320-row window with both stages
needs 231 MiB of images; 208 rows 218.4; list 3533 words). One session of 26.6 minutes in HDR, on foot, 51115
generated frames, one close.

- **It runs.** The first log line names `FSR_SHADOW=1`, the ladder passed, armed at t=51 (g1m in run 64: t=54; the
  profile build's loop is slower), every 10-second line in play all fresh, no failed check, no mode-guard fallback.
  LPZ's menu three times, a pause of 25 s, Balanced for 30 s and back to FSR 3 (armed again by itself): all recovered.
  So a pass with 16 bindings and a 768-byte descriptor table, and a structured buffer over LPZ's raw image binding,
  work as the sequence builder emits them.
- **Cost** (`check-prof-run65-*.txt`, standing / turning; g1m in run 64 behind the slash): the list 6.13 / 6.42 ms
  (6.07 / 6.45), `shadow_decide` 0.057 / 0.063 ms, `fi_interpolate` 2.340 / 2.436 ms (2.306 / 2.420).
- **The decision equals the PC's where the PC can compute it.** The build captures the dilated vectors for the window
  only, and check-fg compared blocks whose vector taps lie outside it: every mismatch outside block rows 100 to 117
  is one-sided (the console fired, the PC 0), and one capture of eleven failed the stage by that alone (rule 99.03%).
  Inside those rows console and PC agree in ten captures; in the eleventh five blocks of one cluster differ by 3 to 4
  codes of the weight, both sides fired. "luma" 100% in every capture. The check's stage has to learn the window.
- **`fi_interpolate` reads the decision.** With the decision's weight zeroed on the PC and the stage run again, the
  two PC pictures differ by more than 4 codes in 37 to 26192 pixels a capture (six captures); there the console is
  within 2 codes of the picture with the decision in 100% (99.98% once) and never within 2 of the other.
- **`interp` could not be judged strictly:** `previous` is a capture image in this build, which the injector keeps
  RGBA8 in HDR (the fallback named under "Open: the interpolation's flow vector field in HDR" in CLAUDE.md), and
  check-fg stops on it. With the frame widened to ten bits again: within one code in 95.8 to 99.8% of the pixels,
  within two in 99.97% and more; rounding the current frame as well takes within-one from 97.7 to 84.7% on one
  capture, so the rounding is of that size. In fired blocks the worst difference is 2 to 3 codes.
- **Where the rule fired: never on a shadow, and it does harm where it did.** Overcast for most of the session; while
  running the ground moves 15 to 18 display pixels a frame, at the rule's 16-pixel gate. It fired at a fast turn on
  the deck (190 to 200 px a frame; 157 and 468 blocks, 12 and 158 of them in the window) in the gaps of a railing and
  beside its posts, on the character's shirt hem and shorts while running (87 blocks at 40 px a frame), on a bollard
  and on crates. Seen in crops of the console's picture against the PC's with the decision zeroed
  (`out/keep/run65-scripts/crops.py`): a faint smudged copy of a post in a gap of the railing, and light blobs on the
  shorts and at the shirt's edge. On the PC the six on-foot captures were "unchanged": they had no fast turn at a
  railing and no close view of the running character's hip in them.
- **So g2 is not a candidate as it is**: it adds faults on foot, where v0.2.0 and g1 have none of that kind, for a
  cure nobody has seen on the console. g1 stays the build in the Payload Manager.
- The close: the game shut down normally, the launcher sent boot3 again as always (both killed), the console answered.

### Fewer false fires (g3)

The console run of g2i (run 65, eleven HDR captures on foot at the deck house) showed the rule firing where nothing
stands still: at the railing over the water (captures 1 and 2; in capture 2 a light smudge beside the posts), and at
crates, a bollard and a shirt hem (captures 3, 5, 6, 9). Found on the PC with a numpy model of `shadow_decide`, which
equals the console's decision on run65-2's determined blocks except five (below).

**Cause 1, the larger: the previous frame's luma was another frame.** `shadow_decide` read the previous frame's levels
from the optical flow's pyramid of the history variant before (sequence.py's `PYR[(h + 2) % 3]`). In every capture
`luma_cur_*` is the current frame (made again from the captured frame: equal). `luma_prev_*` is the captured previous
frame only in captures 1, 3 and 7. In the other eight it is an older frame: the game's vectors explain it best at 1.75
to 2.75 times their length, while the captured previous display frame fits them at 1. FSR's own optical flow field in
the same captures reads 2.0 to 2.7 times the game vectors in 5, 6, 8, 9 and 11 (1 times in 1, 3, 7): **FSR's optical
flow pairs the same stale frames.** The binding is the one the `of` build used, whose run 57 showed "previous is
previous" in 4 of 4 captures, so this is something at run time (which list runs for which game frame), not the
sequence's text. The cause is open. Ruled out: lists skipped for want of space or a wait (`mh_live` in
`lpz/source/mihawk/blob.c` advances `hist` only when it emits a list, so a game frame without a list would leave the next
list's pyramid two frames old): every skip counter in run 65's log is 0, and the copy's log lines show `hist` one up
per CPU flip. Not looked at: whether a flip without a new game frame can come between two that have one (then
`GAME_PREV` and the variant's pyramid would disagree the other way round), and the order in which the GPU runs the
lists. A rule fed two frames the vectors do not connect sees
"the vector does not explain the frames" everywhere there is texture, and fired on the crates and the bollard
(captures 5, 6, 9). Capture 3 was paired right: its fires are at the edge of the character's patterned shirt.

The change: `tools/fsr/shadow_luma.comp` makes levels 3 and 4 of the previous frame's luma from the previous display
buffer in every list, with FSR's arithmetic (prepare luma's tf0 and the pyramid's floor of the mean). On lavapipe it
equals FSR's own previous pyramid bit for bit, and the chain's output with it equals g2's on drive-2 bit for bit. One
wave a group (8 x 4 level-3 texels, a barrier inside the wave, no `TG_SIZE`), three bindings. Its two R8 images are
size-0 entries over `F2[0]`, level 0's second flow image, which no list uses (the levels live only inside one list); as
images of their own they took the default HUD capture's build to 220.2 MiB. `listlint.py` accepts such an alias
anywhere inside its image when the descriptor points at the alias's own address.

**Cause 2: the railing.** With the right previous frame the railing of capture 2 still fires (105 blocks in the
window's rows). The terms there: rgp (the forward check) is near 0, the vector explains that direction, while rgc is
high; their mean rg passes, and e0 is near 0 on flat water between the posts. A shadow's bands can have the same
one-sided signature, so rg cannot be tightened. What separates them is whether the content where the game samples land
(q + h, q - h) stands still too: eh = max |Lp(q + h) - Lc(q + h)|, |Lc(q - h) - Lp(q - h)|. In the drives' shadow
zones eh is 0.9 to 2.4 (medians) and eh / D 0.03 to 0.15. At the railing eh is 9.6 and eh / D 0.98: a post lands on
the next post, which moved. The score gains a factor sat(1 - (eh - D / 2) / 8): full up to eh = D / 2, none at
D / 2 + 8. A hard gate on eh alone (eh < max(4, 2 e0) + 4) lost too much of the shadow (drive-1 3.39, drive-2 12.01).
The kernel equals the numpy model in every block on drive-2 and drive-4.

### Acceptance (PC)

Blocks fired (w > 0) in the window's block rows 101 to 116 of run 65. "Right previous" is g2's rule with the captured
previous frame's levels, which is what g3's `shadow_luma` supplies:

| capture | what fired on the console | console (g2) | g2, right previous | g3 |
|---|---|---|---|---|
| 1 | railing | 8 | 8 | 3 |
| 2 | railing | 150 | 105 | 28 |
| 3 | edge of the character's shirt | 6 | 6 | 6 (w 0.04 to 0.05) |
| 5 | crates | 7 | 0 | 0 |
| 6 | crates, bollard | 19 | 0 | 0 |
| 9 | crates | 73 | 3 | 0 |

What the fires do to the picture: the capture's `fi_interpolate` run on the PC (lavapipe, the console's other inputs)
with a decision, against the same with the decision zeroed, display pixels more than 16 codes apart over the whole
window, the decision in the determined blocks only; the console's captured decision (g2) / g3's rule on the right
previous frame: capture 1 2263 / 0, 2 16238 / 1616, 3 0 / 0, 5 507 / 0, 6 1113 / 0, 9 3687 / 0. In run65-2-crop's strip
(x 176 to 656) 6675 / 28; the crop with g3's rule shows the posts without the smudge. Capture 3's six weak blocks change
no pixel by more than 16 codes with either rule. The remaining railing fires of capture 2 lie at four places (block
columns 7 to 8, 24 to 26, 38 to 40, 160 to 163), w up to 0.71. Capture 1's three blocks (column 6, at the left edge)
have w 0.04.

The target was 80% fewer railing fires in captures 1 and 2: capture 2 has 81% fewer (150 to 28), capture 1 63% fewer
(8 to 3), three weak blocks that change no pixel by more than 16 codes.

Shadow zone mean of the six drives (run 62, SDR), and blocks fired in the zone / outside it:

| drive | g2 | g3 | fired g2 | fired g3 | far >4 / >24, g2 | g3 |
|---|---|---|---|---|---|---|
| 1 | 1.59 | 1.90 | 545 / 459 | 544 / 405 | 10334 / 2725 | 6199 / 1987 |
| 2 | 8.55 | 9.18 | 803 / 763 | 782 / 746 | 19452 / 19427 | 19452 / 19427 |
| 3 | 6.38 | 6.38 | 739 / 582 | 739 / 578 | 346 / 284 | 345 / 283 |
| 4 | 4.89 | 4.93 | 474 / 625 | 474 / 617 | 1942 / 1366 | 1933 / 1365 |
| 5 | 2.28 | 2.28 | 569 / 642 | 569 / 638 | 2781 / 732 | 2758 / 706 |
| 6 | 5.86 | 5.89 | 375 / 495 | 374 / 451 | 4769 / 1831 | 943 / 363 |

All within 25% of g2
(drive-1 +19%, drive-2 +7%). drive-6's far changes over 24 codes, the railing posts of the bridge, fall from 1831 to
363.

The synthetic third-person scenes (tp.py), mean error of the whole frame, g1 (`FSR_STILL`) / g2 / g3:

- unchanged against g1: h7, h20, walk, nf20, nfp60, nfn40, nfp30v, near20; h120 4.19 / - / 4.19, d43 2.21 / - / 2.21;
- h61 3.18 / 3.28 / 3.22 (the band beside the character over 24 codes 7869 / 11892 / 10388); near61 3.17 / - / 3.22;
  nf36 2.85 / 3.05 / 2.98 ("only one frame shows it" over 24 codes 62303 / 76025 / 72988). g2's losses, smaller, not
  gone: **this part of the target (no worse than g1) is not met**;
- the shadow scenes, shadow region mean: sh20 2.88 / 2.61 / 2.81, sh61 7.51 / 6.83 / 6.82 (its rest 2.89 / 3.02 /
  2.94), sh120 9.51 / 7.09 / 7.10, shv60 (vertical, 60 px) 6.28 / 2.80 / 2.86. A diagonal variant (42.4, 42.4)
  10.01 / 8.97 / 9.32.

On foot, far changes over 4 / 24 codes against g1: walk 1154 / 0 (g2 1218 / 0), strafe-l 0 / 0 (61 / 0), the other
six run-52 captures 0 / 0 as before; run38-in6 11380 / 3421 (g2 30700 / 10776), its shadow-measure zone 21.48 (g2
20.29, g1 51.39).

**g3 is the best trade-off found, a candidate: two targets are missed.** Capture 1's railing fires fall by 63%, not
80% (three weak blocks that move no pixel by 16 codes), and h61, near61 and nf36 stay worse than g1 (less than with
g2). The rest holds: capture 2's railing -81% and its smudge gone, the crates and the bollard gone, the drives within
25% of g2, the on-foot captures nearer to g1 than g2 was.

### check-fg's shadow stage

- A block counts as determined only when every dilated vector it and its 3 x 3 neighbours read lies in the capture
  window; the count is printed (4560 in g2i's and g3i's windows).
- New: the luma pairs. The captured `luma_prev_*` and `luma_cur_*` are compared with levels made from the captured
  previous and current frames: equal, or within 1 for an 8-bit capture of a 10-bit frame. Below 99.9% the stage fails
  ("shadow_decide read another frame"). On run 65 (g2i) it passes in captures 1, 3 and 7 and fails in the other eight.
  A new fault `shadowp` (stale previous levels) fails the stage.
- `--selftest` with g3's kernels passes with the default options and with `FG_DM=1 FG_SIL=1 FG_STILL=1 FG_SHADOW=1
  FG_OF=lite` in SDR and `--hdr` (every fault fails its stage, `shadowp` the shadow stage). Through g3i's manifest on
  run62-drive-2 (`--hdr`) the clean capture passes (4560 blocks determined, rule 100%, 257 fired, the luma pairs equal)
  and the three shadow faults fail; the other faults cannot fail there, since g3i captures only `shadow` and `interp`
  and the interp fault's rectangle (display rows 720 to 990) lies outside its window.
- Run 65 judged again: the shadow stage ok in all eleven (rule 99.89% in capture 2, 100% elsewhere).
- **The five blocks of capture 2** (block row 104 to 108, columns 26 to 27) that differ by 3 to 4 codes between console
  and model: consistent with score shifts of +0.004 to +0.035 in their neighbours, all on D's ramp, i.e. D 0.02 to 0.14
  units larger on the console. Not explained; the fetch's or log2's precision would be far smaller.

### The HDR capture of `previous`

A build whose `FSR_CAP` holds no frame item (e.g. `FSR_CAP=ofield`) made the first captured item, `previous`, the
injector's capture image, which stays RGBA8 in HDR: the previous frame arrived in 8 bits and check-fg's field bounds
read 85 to 94%. The fallback now takes the first captured item that is no RGBA8 frame (with `FSR_CAP=ofield`:
`dilated_depth`), else a small image of its own. f1 + `FSR_CAP=ofield` builds, listlint ok, 196 MiB. Not run.

### Builds g3 and g3i (2026-12-02, not run on the console)

v0.2.0 plus `FSR_STILL=1 FSR_SHADOW=1`; g3i adds `FSR_CAP=shadow,interp FSR_WIN=2304x208 FSR_WINY=944 FSR_PROF=1`.
Images 219.9 / 218.4 MiB, lists 2551 / 3587 words (g2 2505), listlint ok, its selftest catches all 14 faults on g3's
lists. The defaults are unchanged (the v0.2.0 command, with `FSR_STILL=1`, `tools/docker-build.sh`). What each run
must show: `out/fsrtest_g3_READY.txt`.

### Not checked (g3)

- The console: `shadow_luma` and the two alias entries (one at an offset inside its image) are new there; the cost of
  `shadow_luma` (64 fetches a thread over 129600 threads, estimated a few hundredths of a millisecond).
- Why the history variant's pyramid was older on the console, and so whether FSR's own optical flow pairs frames two
  apart in every build since the flow came in. g3 removes that from the shadow rule only.
- HDR thresholds: every acceptance number above is from SDR drives and synthetic scenes, the run-65 numbers from HDR
  captures (whose previous frame was captured in 8 bits).
- The new factor's numbers (D / 2, ramp 8) were set on run 65's capture 2 and the drives.

### On the console (run 66, g3i and g3, 2026-12-02; `out/keep/check-fg-run66-*.txt`, `zeroctl-run66-*.txt`, `check-prof-run66-*.txt`)

Two sessions in HDR, on foot: g3i for about 27 minutes (46705 generated frames), g3 for about 12 (21316).

- **Both run.** First log line with `FSR_SHADOW=1`, lists 3587 (g3i) and 2551 (g3) words, the ladder passed, armed at
  t=53 (g3i, the profile build) and t=36 (g3), every line in play all fresh, no failed check; LPZ's menu, a pause and
  Balanced and back recovered in both. So `shadow_luma` (a barrier inside one wave, an R8UI store), two size-0 image
  entries over another image's memory (one at an offset) and a capture image 0 that is not RGBA8 work as built.
- **The capture fix works: `previous` arrives in its 10-bit words, and `interp` is judged strictly in HDR for the
  first time.** Seven captures, all "shadow ok, interp ok": 4560 blocks determined, the shadow rule 99.91 to 100%,
  the four luma pairs equal in 100% of the texels in every capture (so `shadow_luma` reads the previous display
  frame, and its float luma rounds as the PC's), `interp` equal in 99.40 to 99.65% of the pixels, within one code in
  99.95 to 100%, within two in 99.97 to 100%; the worst differences (to 123 codes, single pixels) lie in blocks
  where the rule did not fire, in the window's top and bottom bands, as in run 65. Console and PC weights differ in
  two blocks of one capture by 2 codes and in four of another by 6 to 7; not explained.
- **The railing:** like for like with run 65's capture 2 (a fast turn on the deck, 194 px a frame median), 10 fired
  blocks against 158 in block rows 100 to 117. The smudged copy of a post in a gap is gone; one small light patch in
  a post's dark band is left (2177 pixels of the window differ by more than 16 codes from the picture with the
  decision zeroed; run 65's capture 2 with g2's decision: 16238).
- **New, and not expected: the rule fires in large patches beside the standing character at a fast turn.** Two of
  the four deck captures have 725 and 595 blocks with a weight of 0.1 and more (to 1.0) in the sky and the far shore
  right beside the character's head, shoulders and arm, in five patches (`out/keep/png/run66-1-full.png`). That is the same case as the car: the character stands still on screen while
  the background's vectors move, and behind its edge the background is plain, so the block is "the same in both
  frames" although nothing there is a still thing. Nearly all of it lies above the capture window, so what it does
  to the picture is not judged; in the window's part of it no harm is visible (15 and 521 pixels over 16 codes).
  The PC acceptance had no fast turn around a standing character with plain sky behind it.
- **It fires on the money display** (71 and 230 blocks, two captures while running). The interpolation writes the
  current frame's pixel under the HUD layer whatever the decision says (`ffx-hud.patch` comes first); g3's HUD
  captures read "HUD left alone" twice and "between the limits" once (81 px a frame in a bathroom, the HUD pixels
  100% the current frame).
- **Cost** (standing / turning): `shadow_luma` 0.252 / 0.252 ms, ten times the estimate (64 texture fetches a thread
  from a 4K buffer); `shadow_decide` 0.062 / 0.061 ms; `fi_interpolate` 2.136 / 2.475 ms; the list 6.26 / 6.82 ms.
  With it the option costs about 0.35 ms.
- Not reached: crates, a bollard, a street, sun. Not possible for an agent: driving.

**Where that leaves `FSR_SHADOW`:** it computes on the console what it computes on the PC, and on the PC it cures the
car's shadow. It is not ready to be the default: the patches beside a standing character are unjudged, one light
patch is left at the railing, and `shadow_luma` should take the previous frame's levels from a pyramid that is
already there once the stale pairing is understood (below). g1 (`FSR_STILL` alone) stays the build in the Payload
Manager; g3 is a file for the owner to try while driving.

**Open, and it concerns FSR's own optical flow:** in 8 of run 65's 11 captures the pyramid of the history variant
before held a frame two or three game frames old, and the flow field of those captures is two to three times the
game's vectors (see "Fewer false fires (g3)"). One list is emitted per game frame (`hist` one up per CPU flip, no
skip counted), every variant's own pyramid is the current frame, and the `of` build had the pairing right in four
captures of four. Run 66's seven captures, the same measure (the interpolation's flow field against the game's half
vectors, `out/keep/shadow-scripts-g3/s/ofs.py`): the ratio's median is 0.98 to 1.05 in five, 1.68 with a wide spread
in one (a turn at 378 px a frame at the 90th percentile, where the search gives up), and **3.00 (quartiles 2.89 and
3.03) in one**, running at 24 px a frame. So it is there again, in one or two captures of seven, not in two frames of
three. An age of exactly three frames is what a history counter that went up by two for one executed list gives
(variant h reads the pyramid variant h + 2 wrote three frames ago), an age of two what a list run without the
counter going up gives. Looked at and found clean: `mh_live` raises `hist` once per emitted list, "game only" lists
come only with frame generation off, the two-frame ("late") path needs a fourth buffer the FSR build does not have,
and the injector zeroes `hist` only when a mode starts. Not looked at: whether the game enters its flip submission
twice for one frame when it is late (a list emitted and then dropped), and the GPU's order. The log's ten-second
lines count as many lists as flips. A capture that holds level 4 of all three pyramids beside both frames, and the
list's `hist` in a constant slot, would tell. The flow changes at most 6.6% of a fast turn's pixels on this game;
`FSR_OF=off` (1.2 ms cheaper) is the comparison to make once this is understood.

## Which frames the history variants pair (d1)

LPZ emits one list per game frame in one of three history variants, `h = hist % 3` (`mh_live` in
`lpz/source/mihawk/blob.c`: `slot = idx * 3 + hist % 3`, `hist++` once per emitted list). Variant h writes the optical
flow's luma pyramid `PYR[h]` and reads `PYR[(h + 2) % 3]` as the previous frame's (`sequence.py`). In 8 of run 65's 11
captures and in one of run 66's seven that pyramid held a frame two or three game frames old, and FSR's flow field was 2
to 3 times the game's vectors ("Fewer false fires (g3)", "On the console (run 66 ...)").

### The hypotheses, and what one capture would show

- **H1** `hist` went up by more than one between two lists that ran (a list emitted and not run, a second entry into
  the flip path, a retry): the GPU's list numbers show a variant skipped (n's variant is not the one after n - 1's) and
  the previous pyramid 3 lists old; fewer lists stamped than emitted.
- **H2** lists ran in another order than emitted, or one ran twice: a variant out of turn or repeated, more lists
  stamped than emitted.
- **H3** the game flips the same display buffer twice: the flips' buffer index repeats, and the previous display buffer
  equals no pyramid while the pyramids are right.
- **H4** the capture misleads: the copies made inside the capture list against what the injector dumps 400 ms later.
- **H5** (found while looking, below) the capture's own rebuild of the lists sets `hist` to 0: the capture list is
  variant 0 whatever the turn was and pairs its frame with the pyramid 1 + (hist at the reset % 3) lists old.

### What the existing captures already say: H5, in every capture of runs 65 and 66

`cap_once` in `lpz/source/mihawk/main.c` calls `fsr_up_watch` and then, since the upscaler is called in play, always
`lsfg_rebuild`, whose `pipe_publish` writes `hist = 0` (every capture of run 65 logs `upload tables` / `upload lists`
right before its dump). The `of` build never did: its pipe has no `need_ext` (sequence.py sets it only for the
sequences that read the game's textures; an `FSR_SEQ=of` build's `lsfg_pipe_ft.h` has it 0, checked), and
`lsfg_rebuild` publishes only with it. Run 57's log is not kept.

The copy's control area is dumped with every capture (image 40 of g2i and g3i): 32 CPU records of the last appends,
each with LPZ's `hist` at the append, and `FSR_CP_CAPLIST`, the copy tag the capture list found. In **all 21 captures of
runs 65 and 66** (eleven and ten, B1 to B3 among run 66's) the copy the capture list read was appended at `hist` 0 (n - hist is constant over the
32 records, none has a step): the capture list was the first list after the reset. The age it pairs then follows from
`hist` just before the reset, H, as 1 + H % 3, and H is the number of appends since the reset before (the previous
capture's): in steady play one append, one list and one `hist` a game frame (the records show all three in step).

| capture | appends since the capture before | predicted age | flow / game vectors (`ofs.py`, median) |
|---|---|---|---|
| 65-1 | (first; the arming's reset not recorded) | ? | 0.96 |
| 65-2 | 9935 | 3 | 0.59, p75 2.51 (a turn too fast for the search) |
| 65-3 | 6882 | 1 | 1.03 |
| 65-4 | 3095 | 3 | 0.84 (1275 cells, cos -0.08: not judgeable) |
| 65-5 | 1348 | 2 | 2.13 |
| 65-6 | 1886 | 3 | 2.71 |
| 65-7 | 846 | 1 | 1.05 |
| 65-8 | 704 | 3 | 2.71 |
| 65-9 | 859 | 2 | 2.01 |
| 65-10 | 3247 | 2 | 1.35 (p75 1.67) |
| 65-11 | 842 | 3 | 2.49 |
| 66-1 | (first) | ? | 1.68 (a fast turn) |
| 66-2 | 3042 | 1 | 1.05 |
| 66-3 | 4608 | 1 | 1.03 |
| 66-4 | 1581 | 1 | 0.98 |
| 66-5 | 13236 | 1 | 1.03 |
| 66-6 | 1422 | 1 | 1.02 |
| 66-7 | 1088 | 3 | 3.00 |

Every capture predicted right is 1 (seven), every one predicted stale is above 1.3 where the flow can be judged, and
the run-65 pair test of `luma_prev` ("Fewer false fires") found exactly 2, 4, 5, 6, 8, 9, 10, 11 stale. Run 66's
"one or two of seven" is its gaps' remainders: five of six divisible by three, a 2% chance within one run; over both
runs 7 of 16 (5.3 expected). No mechanism that would favour multiples of three was found. The ages 2
measured as 2.0 to 2.1, the ages 3 as 2.5 to 3.0 (the motion over three frames is not a straight line, or the search
underestimates; not looked at).

**So the stale pairing is a property of the capture, not of play.** Outside a rebuild every list read the pyramid of
the list right before it, as far as the CPU records show (hist + 1 per append in every capture, the copy's watches' lists
in turn). Every rebuild (every capture, the copy's arming in `upinject.h`, a change of the game's textures) makes one
list pair wrongly with probability 2/3. The released builds' optical flow is right in steady play; g2's shadow rule
fired on stale frames only because every look at it was a capture. What the CPU records cannot show is the GPU's side
in steady play: d1 stamps it.

### What d1 adds (`FSR_CAP=pair`)

- `tools/fsr/pair_stamp.comp`, three passes (one a variant, after the FSR passes, before the capture section): a list
  number n kept on the GPU, each pyramid's tag (the n of the list that wrote it), and per list whether the previous
  pyramid was 1, 2, 3 or another number of lists old and whether the list's variant was the one after the last list's.
  State: twelve dwords in a constant slot bound as a storage buffer (as FSR's counters), written by one lane; a ring of
  the last 64 lists' records and a copy of the state in a linear R32UI image (stores through a raw buffer binding).
- In the capture section: levels 3 and 4 of all three pyramids, the same levels made in the capture list from the current
  and from the previous display buffer (`shadow_luma.comp`), and the ring as the capture list left it.
- The injector (`tools/fsr/pairinject.h`, included only when sequence.py names the stamp's slot): every ten seconds
  `fsr: pair: N lists stamped on the GPU, M generated frames, F flip calls; the previous pyramid 1 list old in a, 2 in
  b, 3 in c, other d; out of turn e` and the last odd list; a line at every rebuild with the GPU's list number and
  `hist`; at a capture `/data/lpz/fsr/pair_cpu.txt` (hist, flip calls, generated frames and the stamp's state before
  the capture's rebuild, after it, when the capture list had run and at the last rebuild; the routine's ring of the
  last 32 flips with the display buffer index). Two trigger files: `/data/lpz/fsr_cap_norebuild` leaves the capture's
  rebuild out; `/data/lpz/fsr_keep_hist` makes a rebuild keep `hist` (the cure, under test; `pipe_publish` behind
  `FSR_PAIR_SLOT`). No change to `blob.c`.
- `tools/fsr/check-pair.py <capture> <manifest>` prints the pairing and one verdict line per hypothesis;
  `--selftest` builds four synthetic captures (right; the capture list first after a reset at hist % 3 == 1, two lists
  apart; a variant skipped ten lists earlier; a rebuild that kept hist) and passes.
- d1 = g1 + `FSR_CAP=pair`: images 175.3 MiB + 13.3 MiB of captures, sequence 192 MiB, pool cut 224 MiB, lists 2693
  words, listlint ok. Without `FSR_CAP=pair` every build is byte for byte what it was (the three normal payloads,
  v0.2.0, g1, g3 rebuilt and compared). The procedure: `out/fsrtest_d1_READY.txt`.

### Not tested

- Nothing of d1 has run on the console: the stamp kernel's read-modify-write in a constant slot by one lane (FSR's
  counters ran with atomics), `shadow_luma` on the current display buffer, the reset-free publish.
- Steady play on the GPU side (the point of the ten-second line), and whether anything but a rebuild makes a list
  pair wrongly. The table above rests on the CPU's records and on the flow's scale.
- The cure itself (keep `hist` across a rebuild, or rebuild without publishing) is only a trigger file in d1; no
  release build has it.

### On the console (run 70, d1, HDR, on foot, 490 s)

The first log line ends in `FSR_CAP=pair`, the lists are 2693 words, the ladder passed (armed at t=84: the game waited
on a "controller disconnected" notice), the list takes 5.3 to 6.4 ms once armed (7.45 at most), the game 33.3 to
33.7 ms a frame, a pause menu recovered by itself. No crash, no failed check.

The 48 ten-second `fsr: pair:` lines sum to 17179 lists stamped on the GPU: 17176 with the previous pyramid one list
old, one with it two old, two with it three old, none "other", three out of turn. Each of the three odd lists is list
N + 3 after a rebuild line's GPU list N (not N + 1: two lists were under way), and its age is 1 + hist % 3:

| Odd list | Age | The rebuild before it |
|---|---|---|
| 1992 | 3 | the copy's arming, after GPU list 1989, hist 1991 -> 0 |
| 11714 | 3 | capture A1, after 11711, hist 9722 -> 0 |
| 12414 | 2 | capture A2, after 12411, hist 700 -> 0 |

Captures A3 and A4 had hist % 3 = 0 (549, 516) and no odd list. No odd list stands without a rebuild before it.

| Capture | `check-pair.py` |
|---|---|
| A1, turning, with the rebuild | H5 confirmed: the previous pyramid 3 lists old, as 1 + 9722 % 3 predicts |
| A2, turning, with the rebuild | H5 confirmed: 2 lists old, as 1 + 700 % 3 predicts |
| A3, turning, with the rebuild | paired right; H5 confirmed with age 1 (549 % 3 = 0) |
| A4, standing, with the rebuild | paired right; H5 confirmed with age 1 (516 % 3 = 0) |
| B1, B2, `fsr_cap_norebuild` | paired right (PYR[2], PYR[0]); no rebuild before it |
| C1, C2, `fsr_keep_hist` | paired right; the rebuild kept hist (1652 and 2197: both would have paired wrongly) |

H1 to H4 read "not seen" in all eight. B2 and C1 had no camera shift although the stick was held; their verdicts rest
on the pyramids' equality with the display buffers' luma. p1 in the same run (274 s): 9969 lists, 9967 one list old,
the two others after the arming (age 2, hist 430) and after its one capture with the rebuild (age 3, hist 6827).

So the history variants pair right in play, and what runs 65 and 66 saw is the capture's own reset. What follows for
the work: a capture of any stage that reads a history variant (the flow, `ofield`, `FSR_SHADOW`'s decision, the kept
previous frame) is to be taken without the reset; the two trigger files exist only in builds with this stage's
injector code. Whether the reset-free publish should become the rule for every FSR build is not decided: it ran in
two captures.

## The previous frame's depth and vectors kept (FSR_PREVZ)

This chain has no previous-frame depth or vectors: FSR's "reconstructed previous depth" is the current depth scattered
along the current vectors, so `fi_disocclusion_mask`'s previous-frame test compares a surface with itself ("The car's
rear on the road"). ps5-mvfg v0.7 (`native/m3b3/fsr3/fi_resolve.comp`) keeps each frame's depth and vectors in a ring
and tests the previous sample against the real previous frame. `FSR_PREVZ=1` is the plumbing for that, no rule yet.

### What it does

- `tools/fsr/prevz_keep.comp`, one pass a history variant after the FSR passes: this list's dilated depth and dilated
  vectors at half the render size (1152 x 648), RGBA16F: per 2 x 2 render texels the vector (UV, to the previous frame,
  as FSR's dilated vectors) of the nearest texel, the nearest depth and the farthest. Variant h writes `KEPT[h]`; the
  next list finds it as `KEPT[(h + 2) % 3]`, as the luma pyramids. The list stamp of `FSR_CAP=pair` runs with it: the
  stamp's tag of `PYR[h]` is the kept image's tag, so a reader can tell "written by the list right before" on the GPU
  (n - tag == 1) and need not trust `hist` (it is reset at every rebuild: "Which frames the history variants pair").
- Formats and forms: textures of R32F and RG16F and a store to a tiled RGBA16F image, all as FSR's own kernels on the
  console; one wave a group (8 x 4); no loop. On lavapipe the kernel equals `check-prevz.py`'s model with the depths
  rounded towards zero (an odd render size, ties included).
- `FSR_CAP=prevz`: in the capture list the kept image the list reads (`prevz_prev`) and the one it wrote (`prevz_cur`),
  whole, linear. `tools/fsr/check-prevz.py` (and `check-fg.py` when the manifest has them): every moving kept texel p
  (2 kept texels a frame or more) carried by its vector to q = p + v agrees with the previous image when its nearest
  depth is within 3% and its vector within 1 + 0.2 |v| kept texels; the same at p + 2 v (one more frame's motion).
  "Plausible": 2000 texels or more, 70% or more at p + v and 15 points more than at p + 2 v. (That rule was replaced
  after run 70: "What the kept image is (run 70, the repaired check)".) check-fg.py's hook ran on
  a folder of synthetic kept images under p1's manifest (the right one plausible, an older one not). Selftest, synthetic kept
  images (a structured background panning 9 kept texels a frame, a nearer box moving the other way): the right
  previous frame 99.7% / 24.6%, one a frame older 24.8% / 99.5% ("agrees better one frame further"), zeros 0%.
- Nothing of FSR's reads the kept images.

### Memory

Three kept images are 17.1 MiB. The chain of g1 with them is 192.4 MiB of images, and g1's default HUD capture (the
game's vectors and depth and a window of at least 512 rows) no longer fits in the 220 MiB a 256 MiB cut holds (128 rows
left; sequence.py says so and asks for another `FSR_CAP`). p1 (d1 + `FSR_PREVZ=1 FSR_CAP=pair,prevz`): images 193.9
MiB + captures 24.8 MiB = 218.7 MiB, sequence 222 MiB, the 256 MiB cut, lists 2831 words, listlint ok. For a release
with a rule and the HUD capture: two images instead of three would do (the reader needs only the one before; the third
exists because the variants are three), or a third of the size (768 x 432, 2.5 MiB each), or a 288 MiB cut (not tried;
480 took the console down once in a build with a known bug).

### What it would buy: an estimate on a model (`tools/fsr/prevz-model.py`)

Not FSR's kernels and not the game's frames: one screen column of the chase camera at render resolution. The car's
rear stands nearly still on screen (sliding s render rows a frame), the road below it moves down V rows a frame and is
nearer to the camera than the rear above it. In the generated frame the band below the car where the road's previous
sample (along its half vector) lands on the car in the previous frame is (V - s) / 2 rows high; every row of it taken
from the previous frame is a row of the car's copy on the road. Rows of the band still taken:

| V | s | band | stock | `FSR_STILL` | a velocity test on the kept previous frame |
|---|---|---|---|---|---|
| 16 | -4 / 0 / +4 | 14 / 8 / 2 | 14 / 8 / 2 | 14 / 0 / 2 | 0 / 0 / 0 |
| 32 | -8 / -2 / 0 / +8 | 28 / 19 / 16 / 4 | the same | 28 / 2 / 0 / 4 | 0 |
| 64 | -8 / 0 / +8 | 44 / 32 / 20 | the same | 8 / 0 / 0 | 0 |
| 128 | -8 / 0 / +8 | 76 / 64 / 52 | the same | 8 / 0 / 0 | 0 |

The velocity test: reject where the kept previous frame's vector at the sample differs from the texel's by more than
max(4, 0.25 V) render texels (ps5-mvfg's idea, the numbers ours). In the model it takes no row of the copy and rejects
no row of road (0 "loss" in every case). `FSR_STILL` reads the CURRENT frame's vector at the sample, so it misses
the |s| rows where the car has moved off the sample position (the car moving up the screen, s < 0) and the whole band
when |s| is 0.15 V or more (the length ratio). That fits run 68's faint plate at an intersection (the car slowing,
sliding on screen), as a suspect, not shown. What the model leaves out: the kept image's half resolution at the car's
lower edge (in the model the edge falls on a kept texel's border), a car that moves with the road (V close to s), the
shadow (its vectors are the road's: kept vectors do not change that) and the car's lower rim drawn as road (stock).
For the mask in general (beside a near object that the background passes) nothing was estimated.

### Not tested

- p1 on the console. The estimate is a model's, not a run of a patched `fi_disocclusion_mask` on lavapipe: that needs
  the rule as a kernel (ffx patch) reading `KEPT`, which this task left out.
- `check-prevz.py`'s thresholds on real frames (camera motion changes depth between frames; 3% may be tight in a fast
  forward walk).

### On the console (run 70, p1, HDR, on foot, 274 s)

It runs: the first log line ends in `FSR_PREVZ=1, the list stamp`, lists 2831 words, armed at t=36, the list 5.7 to
6.4 ms (7.05 at most), every ten-second line fresh, no crash. The game's late frames were 31 to 57% during the
captures at a place other than d1's, with the list no longer than d1's: not attributable to the keep pass.

`check-prevz.py` reads "NOT the previous frame" in all six captures, five of them taken with `fsr_cap_norebuild` and
paired right by `check-pair.py`:

| Capture | moving texels | agrees at p + v | at p + 2 v |
|---|---|---|---|
| 1, fast turn | 631114 | 58.8% | 30.2% |
| 2, fast turn | 599947 | 44.2% | 18.8% |
| 3, walking (the character alone moves) | 4827 | 6.1% | 4.2% |
| 4, standing | 3279 | 67.1% | 50.1% |
| 5, with the rebuild (pairs wrongly, age 3) | 624178 | 0.0% | 0.0% |
| 6, moderate turn | 313214 | 81.7% | 73.6% |

Looked at on those files (`out/keep/prevz-scan-run70-p1.txt`): at the fast turns the depth term is what fails (58 and
47% of the texels pass it, 92 and 77% pass the vector term), and it fails more the farther a texel lies from the
centre column (91% down to 26%, 76% down to 2%): a camera turn changes a point's view depth, and the test allows 3%.
In capture 3 the vector term fails on the walking character (6.3%) while depth passes (99.6%). So the test's model is
too simple for this game, and **that the kept image is the previous frame is not shown**; what speaks for it is the
construction (the image is indexed like the pyramids, which the stamp shows paired right) and capture 5, where a
pairing known to be wrong reads 0%. The check needs the depth change of a turn in its model, and a selftest with a
rotating camera, before the kept image is used by any pass. (Done after the run: "What the kept image is (run 70, the
repaired check)" below.)


### What the kept image is (run 70, the repaired check)

Done on the PC, on the six p1 captures. A capture holds: `prevz_prev` (P, the kept image the capture list read) and
`prevz_cur` (C, the one it wrote); the pair stage's luma at levels 3 and 4 (the current and the previous display buffer,
made in the capture list, and the three pyramids `PYR[0..2]`); no depth and no dilated vectors of the current list at
render size. `early_vectors.0.rg16f` is not one of the list's inputs: it is the live copy image, which the list's last
`vg_clear` zeroes and the injector dumps about 400 ms later (its median is 0 even at the fast turns). So C is the only
current frame there is, and every test has to work from C and P alone, or from the luma.

The pass order makes age 0 impossible by construction: the keep pass of variant h (passes 82 to 84 of p1) runs after
every FSR pass and writes `KEPT[h]`; the capture copies (95 to 100) come after it and copy `KEPT[(h + 2) % 3]`, which no
pass of the list writes. Captures 1, 2 and 6 have h = 1, 0 and 2, so each of the three kept images was seen once as the
previous frame.

**Two tests, each independent of the other:**

- **Geometry** (`check-prevz.py`). For each age k = 0..3, where the point at C's texel p was k frames ago and how deep it
  was there, from C alone. Where: k steps of the point's own motion (p + v, then the same velocity plus how the camera's
  part of the motion changes on the way, from a homography fitted to C's vectors). How deep: a camera turn keeps a point's
  distance from the camera, so its view depth goes with 1 / |ray|, |ray| = sqrt(1 + (x / f)^2 + (y / f)^2) from the centre,
  and reversed depth d at q_k is d(p) |ray(q_k)| / |ray(p)|. The focal length is the one for which C's homography is
  closest to a rotation: a vertical field of view of 0.95 and 0.92 rad at the two fast turns (the game's range is 0.46 to
  0.97), 0.9 assumed below a turn of 1 degree (the turn from the rotation's antisymmetric part). Counted: texels with depth above 0, at least 1 kept texel of motion, every
  q_k inside, and C's own depth changing by more than 3% within one frame's motion of p (only there can a wrong age show).
  The first form scaled depth by the homography's z ratio; it missed the character at the fast turn of capture 2
  (1 m away, the camera orbiting it: a contiguous block of 100% misses) and was replaced by the distance, which a point
  that moves with the camera keeps too. Controls on captures 1 and 2 (the old form, age 1, all moving texels): with the
  depth factor 85.7 / 73.5% agree, without it 51.4 / 40.4%, with it inverted 28.5 / 22.0%; the outermost columns go from
  1% to 95 and 92%. The distance form: 87.5 / 88.7%, every column band 68 to 99%. The 68% band holds the character in the
  previous frame: where it misses, P's depth is about 7.8 times C's prediction, a point about 0.9 m away, the character's
  distance (the background it hid then).
- **Luma**: `KEPT[j]` and `PYR[j]` are written by the same list. The normalised correlation of edge strength of log depth
  (kept image, sky and three texels around it left out) and of log luma (level 3) says which luma frame a kept image was
  made from, with no motion model.

| Capture | texels | as age 0 | 1 | 2 | 3 | geometry's verdict | luma: P best (P against the previous / the current buffer) | `check-pair.py` |
|---|---|---|---|---|---|---|---|---|
| 1, fast turn (4.2 deg) | 359678 | 39.5% | **81.9%** | 29.2% | 20.0% | previous frame, 42.3 points ahead | previous buffer (0.129 / 0.058) | age 1 |
| 2, fast turn (5.8 deg) | 368049 | 35.9% | **84.2%** | 30.1% | 20.1% | previous frame, 48.3 points | previous buffer (0.175 / 0.050) | age 1 |
| 3, walking, the character alone moves | 1977 | 61.1% | 60.5% | 47.1% | 42.7% | undecided (0.6 points) | undecided (0.151 / 0.145, PYR[2] 0.153) | age 1 |
| 4, standing | 8434 | 56.7% | 59.6% | 45.4% | 42.2% | undecided (2.9 points) | undecided (0.285 / 0.278) | age 1 |
| 5, with the rebuild | 19995 | 54.2% | 59.9% | **76.4%** | 50.6% | NOT: fits 2 frames of the current motion, 16.5 points | PYR[2] (0.141; previous buffer 0.124, current 0.091) | age 3 |
| 6, moderate turn | 92853 | 45.1% | **69.7%** | 42.4% | 34.8% | previous frame, 24.7 points | previous buffer (0.284 / 0.224) | age 1 |

C, the other way round, matches the current buffer in every capture but 3 (0.147, 0.183, 0.287, 0.142, 0.280).

The information line (not part of the verdict) on the other channels at age 1, over every moving texel: the farthest
depth agrees in 83.7, 85.9 and 88.4% (captures 1, 2, 6), P's vector with the same steady motion in 91.0, 93.0 and 88.4%;
in capture 5 the vector in 0.3% (P's median motion 1.2 kept texels a frame against C's 3.1: the camera turned slower three
lists before). Captures 1 and 2 with P and C swapped, a known-wrong pair at a fast turn, read "NOT ... fits the current
frame itself" (14.7 and 15.2 points ahead).

**So the kept image is the previous frame, shown for captures 1, 2 and 6** (both tests, each kept image once). The
verdict reads the nearest depth; the vectors and the farthest depth are the same store's other channels and agree as the
information line says, which is what a velocity test would read. Shown wrong for 5, as it must be: the geometry gives
"2 frames of the current motion" because the camera turned slower three lists before (age 3 is the stamp's), and the luma
ordering is consistent with that: P matches the age-3 pyramid best, though by 0.017 only (in capture 3 the same measure
picks the wrong buffer for C by 0.003, so small leads mean little). Undecided for 3 and 4: with nothing but a walking character or some foliage moving 2 to 5 texels, every
age agrees about equally (a rigid synthetic walker is told apart; the real one is a few hundred texels at the edges of
limbs that do not move rigidly). Nothing was found wrong with the keep pass, its variant indexing or the capture copy.

**The repaired rule** (`check-prevz.py`; the first output line keeps its form, with the other ages added before the
verdict; a `luma:` line follows when the pair stage is in the capture): all-zero P: NOT; fewer than 500 counted texels:
inconclusive; the best age less than 10 points ahead of the second: inconclusive; age 1 best with 50% or more: plausible;
otherwise NOT, naming the age it fits. Constants: 3% (half floats 0.05%; a camera walking 5 cm a frame changes the depth
of a point 10 m away by 0.5%, 1.7 m away by 3%), 500 texels (the binomial error of an agreement at most 2.3 points), 10
points, 50%: written down before the test first ran on a capture and not changed after. Chosen after seeing the captures:
the assumed field of view of 0.9 rad (the two fast turns' fit), the 1-degree switch to it and the 1-texel minimum of
motion; the depth model was changed after (above), and the stepping for k of 2 and more once more after the selftest's walker failed with C's field at the
intermediate point (the walker's own velocity now). Selftest: `prevz_keep` on lavapipe as before, then kept images rendered
from a 3D scene (a far wall with relief, pillars 2 to 15 m away, a ledge; a camera with a field of view of 0.6 rad that
turns about its own centre; vectors and depth projected, half floats): the fit finds 0.60 rad at the fast turn, the
moderate turn keeps its verdicts with the wrongly assumed 0.9; fast turn (4.6 deg a frame) right / age 0 / age 2, moderate turn (0.34 deg) right /
age 2, a rigid walker before a still background right / age 0 / age 2, standing, an accelerating turn three frames old,
zeros: all eleven get the verdict they should (plausible, NOT, NOT, plausible, NOT, plausible, NOT, NOT, inconclusive,
NOT, NOT).

`check-fg.py` (lines 1017 to 1020) calls `judge(*load(...))[0]` and prints FAIL for anything but "plausible", so an
undecided capture (3, 4) reads FAIL there; that file is not changed here.

Not shown: the camera translating (walking forward, driving): the model has rotation only, and a translation of more
than a few percent of a point's distance shows as misses; the car's chase camera, where a kept image would be used, has
not been captured with p1. The kept image's use by any pass is still to come.

## A per-pixel hold (`FSR_HOLD=1`, g4 and g4b; `FSR_STILL=2`)

### The idea and its source

The screen-stationary shadow hold of Swordpdf/ps5-mvfg's `fi_resolve.comp` (arctco, PR #128): where the picture stands
still on screen while the game's vectors move (the car's shadow on the road in a chase camera), keep what stands still
instead of the samples the vectors pick. Reimplemented here inside FSR's `fi_interpolate` (`tools/fsr/ffx-hold.patch`),
no line copied. Different from ps5-mvfg: the decision uses FSR's own visibility (the disocclusion mask after
`FSR_STILL`), covers its four cases (both samples accepted, one, the other, neither), and runs per display pixel, not
per block as `FSR_SHADOW` does; it reads no pyramid. Needs `FSR_DM=1 FSR_SIL=1 FSR_STILL=1` (or 2) and `FSR_HUDFALL=1`;
not with `FSR_SHADOW`; works with `FSR_OF=off`.

### The gate

- In `fi_disocclusion_mask` (`*_hold`): the field entry is a primary one, its view depth (decoded from the high
  priority) nearer than 24 m, and the current dilated depth at the texel within 0.82 to 1.22 of it (- 0.1 m, + 0.25 m).
  One bit per render texel into a buffer (words of 8 x 4 texels, gathered in LDS per group). The mask itself is
  unchanged (bit for bit on the drives). On the console the buffer lies in `F2[0]`, the flow image no list uses (an
  image of its own with `FSR_OF=off`), so g1's options with the hold keep 219.7 MiB of images and 2459 list words.
- In `fi_interpolate` (`*_hold`, binding 11 as a structured buffer): the bit, motion over 16 display px, not on the
  previous frame's HUD (the HUD rules come first; with a synthetic layer over the minimap on drive-2, 0 pixels inside
  the layer change). Then, in codes of 255 of the stored signal, the same numbers in SDR and HDR (HDR is untested on a
  shadow): the frames at the pixel differ by under 32 on 3 x 3 means (2 px apart) and under 12 pixel by pixel (mean of
  the same 9); the frames compared along the whole vector (previous at p + v, current at p - v, against the other frame
  at p) differ by over 32 (g4b only); the used sample's own 3 x 3 mean differs from that still content by over 12 (one
  sample accepted, or none) or the two samples by over 16 (both), with the frames at p under 0.4 of that. Held: the
  sample nearer the still content (both accepted), else the frames' own pixel (their blend under 10, the current one
  above). Not inpainted.

### Numbers (PC, lavapipe; g1 = `FSR_STILL=1`, g3 = g1 + `FSR_SHADOW=1`)

| | drive-1 | drive-2 | drive-3 | drive-4 | drive-5 | drive-6 |
|---|---|---|---|---|---|---|
| shadow zone mean, g1 | 16.17 | 59.97 | 97.44 | 90.01 | 78.76 | 110.03 |
| g3 | 1.90 | 9.18 | 6.38 | 4.93 | 2.28 | 5.89 |
| g4 | 2.25 | 4.60 | 2.45 | 2.90 | 2.21 | 1.59 |
| g4b | 2.61 | 7.55 | 2.82 | 2.95 | 2.22 | 1.99 |
| changed > 24 codes, > 64 px from the shadow, g3 | 1987 | 19427 | 283 | 1365 | 706 | 363 |
| g4 | 31742 | 18244 | 15366 | 13741 | 15700 | 10255 |
| g4b | 11712 | 8460 | 2943 | 5865 | 8633 | 5537 |

The oracle floor of the zone measure is 0.25. g4b misses "within 25% of g3" on drive-1 (+37%).

Synthetic scenes (`tp.py`, true mid frame), whole-frame mean error g1 / g4 / g4b: h61 3.18 / 11.44 / 3.80, d43
2.21 / 7.01 / 2.53, walk 1.60 / 4.20 / 1.73, nf36 2.85 / 6.06 / 3.24, sh61 3.29 / 10.39 / 3.97, sh20 1.21 / 1.12 / 1.12,
sh120 4.33 / 3.97 / 3.97; with g4 also near61 3.17 / 11.43, shv60 3.15 / 7.60, nfn40 4.53 / 5.03, h120 4.19 / 4.13, the
rest unchanged. g4 held the moving fence whose slats agree at the pixel by their regularity ("fenceedge" 19.13 -> 78.88
on h61); the motion-compensated test of g4b removes most of that. What g4b still loses lies in the band beside the still
character ("near" on h61 5.65 -> 16.83). **"No worse than g1" is not met.**

On foot (no truth), pixels changed by more than 24 codes against g1, g4 / g4b: railing-2 28353 / 9351, run38-in6 30248 /
9274, sky-r2 7947 / 3107. The negative (g3 in plain sky beside a standing character, run 66): on the PC g3's rule fires at
sky depth in run 69's sky-r1 (372 of 624 fired blocks), sky-l1 (69 of 224), sky-r2 (26 of 218) and in run38-in1..3; the
hold changes 308, 529 and 808 pixels by more than 24 codes inside g3's fired blocks of sky-r1, sky-l1, sky-r2 (g3 7323, 3186,
659), and its fire maps show nothing in the sky.

What did not work, on the way: requiring the rejected sample to stand still (both frames agree there) removed the cure
(drive-1 2.11 -> 8.29: under the bumper the rejected previous sample does not stand still); deviations on 3 x 3 means
alone hardly reduced the fires in moving foliage; the pixel-by-pixel test (12) did (drive-1 far changes 134402 ->
31742) and the motion-compensated one (32) did for the fence.

`FSR_STILL=2` (`ffx-still2.patch`): the still occluder told by the projection of the sample's vector on the texel's motion
(after ps5-mvfg's velocity check, arctco) instead of `|s| < 0.15 |h|`. On the six drive captures it changes 0 to 30 pixels
against `FSR_STILL=1`; on a reconstructed sideways slide of drive-1 (the car 20 render px sideways) `FSR_STILL=1` keeps the
previous frame in 77% of the ghost zone, `FSR_STILL=2` in 1.9%. Whether that is run 68's plate copy is not shown (no
capture of it); on foot it changes 58 to 4367 pixels by more than 4 codes, unjudged.

### Builds (2026-12-02, not run on the console)

g4 (`1308d019...`, g1 + `FSR_HOLD=1`, the first rule) and g4b (`4eead5f9...`, the rule above), both 219.7 MiB of images,
2459 list words, listlint ok; g5 (g4's rule with `FSR_STILL=2`) built, not delivered. Capture stage `FSR_CAP=hold`
(the gate words, rule "gate": equal in 99.5%); the self-test fault `hold` fails it, alone.

### Not shown

The 17 synthetic scenes for g4b in full; any capture of water; HDR on a shadow; the plate copy at low speed; cost on the
console (estimate: `fi_interpolate` 45 more texel loads on gated moving pixels, 0.1 to 0.4 ms at a fast turn).

## The owner's sessions with g4, and the flip rate (runs 71 to 73)

### What the recordings hold (runs 71 and 72, g4, HDR)

Six recordings of one session (`out/keep/rec/owner-c/c1` to `c6`; the log `out/keep/mihawk-run72-g4-owner.txt`), read
with `tools/media/clipstat.py`: per second the number of new frames, the motion, and for the softer half of the frames
(the generated ones) their sharpness against the neighbours and their distance from the neighbours' mean.

| clip | what | new frames a second | generated frames | state by the log |
|---|---|---|---|---|
| c1 | car on grass, turning | 60 | sharpness 0.71 to 0.91, 0.2 of the motion from the mean: a mix | before the copy was armed (t < 41) |
| c2 to 19 s | the same | 60 | the same | the same |
| c2 from 20 s, c3 | road | 60 | 0.93 to 0.99, as far from the mean as a real frame | armed, all fresh |
| c4 | on foot | 60 | 0.97 to 0.99 | armed |
| c5 | on foot | 30 | every flip shown for two refreshes | from t=265: submissions 66.7 ms apart |
| c6 | car | 30 | the same | the same |

- c2 at 12 s and c3 at 8 s: the shadow below the bumper is the same in eight frames in a row (`out/keep/png/run71-*`).
  With g1 it was sunlit road in every generated frame (run 68).
- The mix of the first minute is zero vectors: the copy image is cleared and no copy is appended before the ladder has
  passed. FSR then reprojects nothing and the flow adds little. g1 and v0.2.0 do the same; the owner had not recorded
  that early before. Not changed here. What could be: no generated frame until the copy is armed.
- The 30 new frames a second are not the game's load. The log from t=265: `pace` 66.0 to 67.3 ms, `flips/submission` 2
  throughout, `ms between shown flips` 66.7 where it reads 33.3 in every other log, and the same on the game's
  "controller disconnected" screen with a list of 3.8 ms. In the recording a new frame comes every second refresh, evenly. So a flip takes two
  refreshes: the display's flip rate is 30 Hz while `rate_mode` says 60. The routine (`blob.c`) calls
  `sceVideoOutSetFlipRate` only when `rate_mode` differs from what `fg_on` asks for.
- The proof on the running console (the owner away, the game on its "controller disconnected" screen, then in play):
  LPZ's menu opened and closed (`l1+r1+right` for 800 ms; 300 ms is under the combination's 400 ms), and the next
  lines read 34.0 and 33.4 ms.
- The cause of the change is open. Before it: `229 with a fresh copy, 86 without` (about 3 s without a call of the
  upscaler), then 53.5 ms, then 66.6. Between c4 and c5 the game's time of day goes from afternoon to evening.

### The watch (`fsr_rate_tick`, injector, behind `LPZ_FSR`)

Once a second, with stage 5, frame generation on, `rate_mode` 1 and the menu closed: the last 16 intervals of the
ring of submissions. All of them 60 to 73 ms and two flips each: `rate_mode` is cleared (one four-byte write), the
routine's next flip sets 60 Hz again. Three seconds later a line says what the pace is now. At most once in 5 s; after
three tries without effect once a minute (a game that really runs at 15 is asked for 60 Hz it already has).
`/data/lpz/fsr_rate_stuck`: `fg_on` 0 until the routine has set 30 Hz (`rate_mode` 2), then `fg_on` and `rate_mode` 1
in one eight-byte write. Nothing in the game's code changes; the routine has no room to grow (4425 bytes at
0x936A600, the copy's hook at 0x936B750).

Builds (`out/`): g1r `b9e33c9a...` (g1's options and manifest `34c37c5a...`), g4br `2bb74b83...` (g4b's options,
manifest `40ad1576...`, both hold kernels byte for byte g4b's). Lists 2459 words, list lint ok. The three payloads
without the define: `097ef177...`, `a47e9215...`, `2f2c94fc...`.

### On the console (run 73, g4br, HDR, on foot, to t=475)

- Armed at t=36, the ladder's seven stages passed, 41 of 44 ten-second lines all fresh (the arming, LPZ's menu, and
  one line with 26 of 315 lists without a copy and no menu open: not looked into).
- Three minutes of walking, running, turning, the pause menu and LPZ's menu: no `flip rate:` line.
- The made state, three times: `test at t=246: 30 Hz left in place ... (the routine set it after 20 ms)`, `t=248: 16
  submissions 66.7 ms apart, two flips each ...: 60 Hz asked again (time 1)`, `t=251: 33.3 ms between submissions now
  (rc 0): cured`; the same at t=269 / 271 / 274 and t=310 / 312 / 315 (33.6 ms). The ten-second line over each round
  reads 37.0 to 37.7 ms, the next 33.3 to 35.2.
- g4br: the list 6.6 to 8.5 ms after arming, the game 33.3 to 36.4 ms a frame, late 3 to 74% (the last two minutes in
  dense trees: 35.5 to 37.3 ms between frames, 41 to 74% late, no `flip rate:` line, as it should be).
- Two captures at 280 and 133 display pixels a frame: border repaired, the HUD not judged (no HUD on screen in the
  whole session; why is not known).

Not shown: the watch against the real cause (not met again), SDR, and the picture of g4br by eye.

## Below the vehicle on the console's captures (run 75)

Six captures of g4brm (g4b's kernels, `FSR_CAP` with the window on the car's rear) taken by the owner while driving in
sun, HDR, all in one pickup on one road. Every stage of `fi_interpolate` was run again on the PC from the console's own
inputs (mask, field, frames, HUD layer), with g4b's kernel (it reproduces the console's picture where the samples stay
inside the window), with a debug copy of it that writes which branch made each pixel, and with other kernels.

### What the branch map shows

- **The dither** is g4b's hold: a hard per-pixel decision, so neighbouring pixels under the car alternate between the
  held game sample and the current-only sample.
- **The dark fragments and broken lane markings** are `FSR_STILL`'s success: the previous frame is rejected in a
  car-shaped region below the bumper, the current frame's sample at p - h is then taken alone, and it lies farther down
  the road, in sun; the field's 8 x 8 blocks give the patches their edges. In g1 this is the sunlit band with the car's
  outline the owner saw in run 68.
- **A legible plate copy** (hypothesis A of the brief) is in none of the six captures with `FSR_STILL`; it is there with
  v0.2.0's mask (the previous frame accepted below the bumper). Whether it comes back at another camera distance these
  captures cannot say.

### The rule (`FSR_SHADE=1`, `ffx-shade.patch`, on `fi_interpolate_atlas_hudfall`)

Where the mask rejects exactly one frame, the HUD rules have not decided the pixel, it was not inpainted and the game's
motion is over 16 display pixels, a weight is the product of
- the frames agree at p: their 3 x 3 box means (at a 2-pixel step) differ by 12 codes or less (full) to 24 (none);
- the used frame's sample moved: that frame a whole vector further on its side differs from the other frame at p by 24
  codes or more (full) down to 12 (none), so content that moves with the vectors (a fence, a railing) is left alone;
- the sample's surroundings are flat (range 24 to 48 codes; no effect on the captures).

The output is the sample scaled channel by channel by the ratio of the box means of the frames here and there (clamped
to 1/4 .. 4), mixed in by the weight. The shade keeps its brightness and takes the sample's texture. No constant of a
vehicle's size, position, depth or camera distance; the rule assumes that what is still on screen while the vectors move
has the same texture as the place the sample comes from, only another light (shade, shadow).

### Numbers (PC; judged: the frames agree over 3 x 3 within 16 codes, game motion over 16 px, both samples inside the window)

| capture | pixels | g1 >32 / >96 | g4b >32 / >96 | z1 >32 / >96 | mean g1 / g4b / z1 | speckle g1 / g4b / z1 |
|---|---|---|---|---|---|---|
| 1 | 80125 | 16035 / 2377 | 7227 / 247 | 7579 / 248 | 22.7 / 13.7 / 14.6 | 3.45 / 3.28 / 3.07 |
| 2 | 74489 | 30340 / 16200 | 21983 / 13696 | 14047 / 6294 | 50.3 / 40.1 / 26.4 | 3.75 / 4.23 / 3.50 |
| 3 | 53649 | 13822 / 6621 | 3827 / 77 | 6551 / 1174 | 36.9 / 12.8 / 18.5 | 3.19 / 2.90 / 3.22 |
| 4 | 133274 | 36593 / 553 | 18340 / 109 | 18742 / 27 | 23.8 / 14.7 / 15.2 | 2.74 / 2.99 / 2.54 |
| 5 | 88075 | 26508 / 9844 | 6461 / 17 | 5556 / 648 | 34.8 / 11.7 / 13.1 | 3.48 / 2.93 / 3.45 |
| 6 | 320588 | 4639 / 927 | 4577 / 927 | 4610 / 927 | 5.6 / 5.6 / 5.5 | 1.64 / 1.62 / 1.63 |

"Off" is against the mean of the two frames, a stand-in for a true mid frame that holds only where they agree. Speckle
is the mean of the error's high-pass (5 x 5). Crops: `out/keep/png/z-run75-capN-*.png` (not in the repository).

Synthetic scenes (whole-frame mean error against the true mid frame): h61 g1 3.18, g4b 3.80, z1 3.28; sh61 3.29 / 3.97
/ 3.41; nf36 (a still near picket fence, the background moving) 2.85 / 3.24 / **5.57**; the chase scene with a shadow at
100 px a frame 1.22 / 0.98 / 1.11, at 30 px 0.52 / 0.47 / 0.51. A first version without the moving-sample test was
better on captures 2 and 4 and tripled the error at fences.

### Builds (2026-12-02, not run on the console)

z1 (`2379090d...`, g1 + `FSR_SHADE=1`) and z1m (`afef2fbb...`, + `FSR_CAP=pair,disocc,interp FSR_WIN=1152x288
FSR_WINY=944`): 219.7 / 215.8 MiB of images, 2459 / 3463 list words, listlint ok; the kernel 9400 bytes, 15 bindings.

### Not shown

Any other road, light, vehicle or camera distance (all six captures are one pickup); water; the cost on the console
(about 45 more texel loads on one-sided moving pixels, no new pass); the nf36 regression's cure; why `check-fg.py` reads
"interp FAIL" on run 75's captures 2 to 4; `check-fg.py --selftest` has no fault for the shade kernel.
`ffx-prevz.patch` (the previous frame's kept depth and vectors read by the mask, `FSR_PREVZ=2`) builds and runs in
`fichain.py` but is not plumbed into the sequence; on the chase scene it does not cure the ghost (test a alone) or helps
little.

## z1 on the console, and the edge the picture leaves through (run 76)

z1m (`afef2fbb...`, z1 plus `FSR_CAP=pair,disocc,interp FSR_WIN=1152x288 FSR_WINY=944`), HDR, 2026-12-02, the owner
driving the same pickup in sun; six captures while he drove (taken with `fsr_cap_norebuild`, `out/keep/cap/run76-z1m-*`)
and two recordings (`out/keep/rec/owner-e/e1`, `e2`, both 60 new frames a second and armed).

- **It runs.** Armed at t=36, lists 3495 words, 5.7 to 7.1 ms; the game held 33.3 to 37 ms a frame. `check-fg.py --hdr`:
  the mask equals the still-occluder kernel in 100% of the texels where it differs from the one before (28430 to 43213 a
  capture), interp ok in five of six (99.90 to 100% within one code), FAIL in capture 4 (99.79%, worst 123; as in run
  75's captures 2 to 4, not looked into). So the console computes what the PC computes.
- **It does not cure what the owner sees.** Every generated frame of `e2` at 9 s holds, below and beside the car, a
  horizontal tear across the lower screen, a dark speckled strip (the shadow drawn again lower down) and flat lighter
  rectangles; the real frames are clean. The captures show the same: a band right below the bumper whose upper edge
  has the car's lower outline (captures 1 and 2), and lower down a displaced strip with a smear in the plate's colours
  (capture 4).

What the captures say, two mechanisms; neither needs a property of the vehicle:

- **The edge the picture leaves through.** While driving, the road leaves through the bottom of the screen. The game
  vector field holds primary entries (scattered from the current frame) only down to the row the bottom row's pixels
  scatter to, 1296 - |half vector of the bottom row|; below that, every entry is a secondary one (written by
  `fi_game_motion_vector_field`'s loop along the vector, high priority 1023 minus the primary's), whose half vector is
  about the co-located one. In capture 4 the primary half vector grows from -86 to -113 render pixels down to render
  row 1174 (perspective), and from row 1182 on the secondaries hold -88 to -100: the vector jumps by about 25 render
  pixels (42 display pixels) there. Below that row both frames are sampled with a vector that is too short, in
  opposite directions, until the current frame's sample leaves the screen: a displaced, doubled strip with a seam.
  The mask rejects nothing there, so `FSR_STILL`, the hold and `FSR_SHADE` never act on it. The first secondary row
  is 1182, 1186, 1196 and 1227 in captures 4, 6, 2 and 1 (none inside the window in 3 and 5), display rows 1965 to
  1995 in the fast ones, where the tear starts in capture 4 and in `e2`. **Every earlier judgement was blind to this
  band:** the capture window ended at render row 1232, and the PC's score of run 75 counted only pixels with both
  samples inside the window. The same mechanism is a candidate for "blocky patches at the edge the picture leaves
  through" at a turn (the release build). ps5-mvfg puts the co-located vector into the field's holes there (arctco's
  PR #128); here the secondaries already carry about that, so what is missing is a half vector that continues the
  primary one across that row.
- **The car's outline below the bumper.** With `FSR_STILL` the mask rejects the previous frame in a region shaped like
  the car's lower outline (bumper, exhaust tabs) moved down by the half vector; inside it the current sample alone is
  used, outside it both are blended. Under a shadow that stands still on screen the two samples carry different light,
  so the border between the one-sided and the two-sided region is a hard edge in the car's outline: what the owner
  calls the mirror image, though no pixel of the car is copied there. `FSR_SHADE` does not act in that band: in
  capture 1 (display rows 1868 to 1938) its weight is above 0.5 in 3% of the pixels; its "moved" term is 0.13 on average
  there (the shadow reaches far down, so the current frame a whole vector further is still shade), "still" 0.62,
  "flat" 1.0. Its 3 x 3 box two pixels apart is also far smaller than the grain of sunlit asphalt.

z1 is not a candidate. Next: a half vector continuous across the leaving edge, then the light of the place for every
sample (or a smooth hold), judged on whole frames down to the bottom of the screen, with a capture window that reaches
it (`FSR_WINY=1008`). Scripts and crops of this run: `out/keep/run76-*.py`, `out/keep/png/run76-*` (not in the
repository).

## The edge the picture leaves through (FSR_EDGEFIELD=1)

z1 ran on the console in run 76 and did not cure what the owner sees (`e2`). Two things are in that picture; this
section is the first, the tear across the lower screen while driving.

### Cause (stock FSR)

`fi_game_motion_vector_field` writes a current pixel's half vector as a primary entry where it lands half way, p + v/2.
While driving the picture leaves through the bottom edge: the band from the edge to |v/2| inside it is reached by no
current pixel (its content is off screen now). The field holds only secondaries there, which carry about the
co-located vector, so the half vector jumps where the primaries end (row A: render rows 1182 to 1227 on run 76's
captures 1, 2, 4 and 6; 1179 to 1217 on run 62's six whole-frame drive captures) and both frames are sampled with a
vector too short below it: a horizontal step in the road, a crack that breaks, the HUD-less scene doubled across it.
`fi_interpolate` uses the field's vector whether it is primary or not, and the mask rejects nothing there.

### The rule (`ffx-edgefield.patch`, on `fi_game_motion_vector_field`)

A current pixel on a screen edge whose motion points out of the screen goes on outward as virtual pixels along its own
motion (0.75 render pixels apart; along the motion, not the edge's normal: a first version along the normal left a
corner of the band without entries when the motion is diagonal, as on drive-6 with a half vector of (-102, -70)). Each
virtual pixel carries the edge pixel's half vector extrapolated by its gradient along that line (against the pixel 16
render pixels inside, when that one is within 10% of its depth; the change at most half the vector) and writes primary
entries where it lands, with the edge pixel's depth priority and low priority 0, so a real primary of the same depth
wins. It stops where the landing point leaves the screen. The band is as wide as the motion makes it: no constant of a
scene, a vehicle or a screen region (ps5-mvfg's #145 uses a band of 600 to 900 pixels; not adopted).

### Numbers (PC, run 62's six SDR `in` captures while driving, the whole chain from the console's inputs)

| capture | g1: render rows where over 200 columns' half vector jumps by > 8 px (worst row, columns) | edgefield | primaries in the last 60 rows, g1 / edgefield |
|---|---|---|---|
| drive-1 | 4 (1217, 814) | 0 (worst 119 columns) | 0 / 100% |
| drive-2 | 4 (1194, 541) | 0 (94) | 0 / 100% |
| drive-3 | 1 (1204, 2022) | 0 (98) | 0 / 100% |
| drive-4 | 4 (1179, 720) | 0 (160) | 0 / 100% |
| drive-5 | 2 (1213, 232) | 0 (84) | 0 / 100% |
| drive-6 | 4 (1212, 1009) | 0 (98) | 0 / 100% |

The output's rows with a vertical luma step more than 6 codes above both frames' (bottom 400 display rows): g1 0 / 1 /
2 / 2 / 1 / 3, edgefield 0 / 0 / 1 / 0 / 0 / 1 (the one left on drive-3 and drive-6 is a road edge, there in g1 at the
same row). Crops (prev / g1 / edgefield / cur, bottom 400 display rows at half size): `out/keep/png/z2a-run62-dN-bottom.png`
(not in the repository).

Negatives (pixels changed by more than 24 codes against g1, whole frames; crops `z2a-run69-*-edge.png`): the
continuation acts at every edge the picture leaves through, so at a fast turn the side edges change. run 69 sky-r2 62186
(left edge), sky-l1 32242 (right edge), beach-1 33393, water-1 18232, railing-1 4734, sky-r1 3516, railing-2 926, run-1
372, railing-still 2; in the crops the leaving edge is about as good as g1's (fronds reach the edge, a few blocky gaps in
a frond at sky-l1's right edge where g1 has holes too). Synthetic h61 3.178 (g1 3.179), nf36 2.852 (2.852), sh61 3.285
(3.285): unchanged.

**It does not remove most of `e2`'s artefact.** The road is continuous now, but below the bumper the second thing
stays: the shadow, which stands still on screen while the game's vectors move, is drawn displaced down by the half
vector, and with the band's samples now taken with the full-length vector the previous frame copies the shadow down
into the band (a dark strip below it, like `e2`). That is the next section's subject.

### Builds (2026-12-02, not run on the console)

z2a (`0c89bf00...`, g1 + `FSR_EDGEFIELD=1`) and z2am (`6a2d0370...`, + `FSR_CAP=pair,disocc,interp FSR_WIN=1152x288
FSR_WINY=1008`, the window down to the render's last row): 219.7 / 215.4 MiB of images, 2459 / 3463 list words, listlint
ok; the kernel 3692 bytes, 9 bindings (as stock), accepted. Cost: one more loop only in the edge pixels whose motion
leaves the screen (one row or column of 2304 x 1296), up to |v/2| / 0.75 iterations of four atomics each; not measured.

## The light of the place (FSR_LIGHT=1)

The second thing in `e2`, and what is left with `FSR_EDGEFIELD`: below the vehicle the shadow stands still on screen
while the game's vectors are the road's. Each game sample at p ± v/2 carries the light of another place: g1 draws the
whole shadow displaced down by the half vector and leaves a sunlit band with the car's outline under the bumper (with
`FSR_STILL` the current frame's sample alone paints it); with `FSR_EDGEFIELD` the band's previous-frame samples also copy
the shadow down into it. Seen on all six of run 62's drive captures and in run 76's windows (HDR).

### The rule (`light.comp`, `ffx-light.patch`, on `fi_interpolate_atlas_hudfall`)

`light.comp` writes both frames' mean luma of every 16 x 16 display block (64 of its pixels, two 16-bit floats a word,
138 KiB, in the unused flow image F2[0]); `fi_interpolate` reads it bilinearly (binding 11, a buffer: the table has no
texture slot left, 16 bindings). Where the game's motion is 8 display pixels or more:
- **still**: the mean over the path of the motion towards the painted samples (here, half and a whole half vector away,
  on screen) of |ln| of the frames' light ratio, ramp 0.1 (still) to 0.25;
- **margin**: |ln| of the light at the painted samples' places against each other (both painted), or of the one painted
  sample against the light here, exceeds the still measure by 0.1 (nothing) to 0.3 (full).
The weight is their product. There the sample whose light is nearer this pixel's is taken (both painted: blended towards
it by the distances), by how much nearer relative to the contrast present; where none is near, the current frame's pixel.
Where neither is painted and the weight is 0.5 or more, the current pixel and no inpainting. No constant of a vehicle,
screen region or camera; the thresholds are on log ratios, so they hold for PQ as for sRGB (run 76's windows: the light's
5th to 95th percentile |ln| contrast 0.9 to 1.1 in HDR, about 1.5 to 2 in SDR, both well above the margin). The idea of
holding light that stands still on screen under moving vectors is ps5-mvfg's (arctco, PRs #128 and #145); the rule and
code are this repository's own. #145's band at the leaving edge is not adopted.

### What did not work, on the way

- **Scaling the sample by the light ratio** (here / there, up to 4): the brightened shadow samples are noisy and blue (d3).
- **Linear relative thresholds** on the light: moving asphalt changes a block's light by tens of percent: speckle.
- **Stillness at the pixel alone, 8 x 8 blocks**: blocky where the dark shade's light is noisy; **strict** stillness
  (0.08/0.2) cured foliage and brought speckle back under the car; stillness over 3 x 3 blocks: blocky too.
- **Stillness at the worst point of the whole path**: holes, since the path to the previous sample crosses the car's own
  edge, which slides a little on screen.
- **Less inpainting by the weight** where neither sample is painted: a blurred copy of the plate in drive-4's band.

### Numbers (PC, the whole chain from the console's inputs)

Run 62's six SDR drive captures, bottom 400 display rows (`out/keep/png/z2-run62-dN-bottom.png`: prev / g1 /
edgefield / edgefield + light / cur): the shadow stays where it is in all six, no sunlit band, no outline, no copy below;
rows with a vertical luma step more than 6 codes above both frames' 0 in all six (g1 0 / 1 / 2 / 2 / 1 / 3). Left: in
drive-4 a smeared strip where both samples are rejected (inpainting, as with `FSR_EDGEFIELD` alone) and dark specks below
it; a lane dash through the shadow broken in drive-3 (one block).

Run 76's windows (HDR, captures 1, 2, 4 and 6; the console's field and mask, light from the captured frames;
`z2-run76-capN.png`: prev / g1 / light / cur, greyed where a sample or the light's path leaves the 480-row window and
reads its zero fill): judgeable are 387k to 567k of 952k pixels a capture, there 55k to 78k change by more than 32
codes. Below the bumper g1 repeats the bumper's lower edge and loses the exhausts; with the light the exhausts and the
shade stand where they are. The tear at row A stays there: the console's field had no `FSR_EDGEFIELD`. Captures 3 and 5
and run 75's were not run.

Synthetic chase scene (pzscene, the true mid frame), mean error: at 100 px a frame g1 1.18, edgefield 0.81, + light 0.60
(shadow region 9.70 -> 3.19, ghost 6.53 -> 2.04, below 6.40 -> 2.97); at 30 px 0.52 / 0.51 / 0.46 (shadow 4.29 -> 1.76).

Negatives (pixels changed by more than 24 codes, edgefield + light against edgefield alone; maps
`z2-run69-*-changed.png`): run 69 sky-r2 55997 (frond pieces at a 140 px a frame turn, `z2-run69-sky-r2-palm.png`; the
trunk is intact, `-trunk.png`), sky-r1 6255, sky-l1 20015, railing-1 3645, railing-2 14002 (no visible harm,
`z2-run69-railing-2.png`), railing-still 0, beach-1 18394, run-1 240, water-1 7782. Synthetic, whole-frame mean error
against the true mid frame, g1 / edgefield / + light: nf36 2.85 / 2.85 / 3.05 (z1 5.57); **h61 3.18 / 3.18 / 8.37, sh61
3.29 / 3.29 / 7.85** (sh61's shadow region 7.51 -> 10.95: worse in the rule's own case there): the fence in those
scenes has a period of 70 px and moves 61.3 px a frame, nearly one period, so its 16-pixel light stands still while the
background in the gaps has other vectors, and the rule fills the gaps with slats (`z2-h61.png`). The same scene at 25,
40 and 90 px a frame: g1 0.925 / 1.652 / 3.705, + light 0.930 / 1.681 / 3.776. So a near-stroboscopic case; the real
railings of run 69 do not show it, but a railing whose bars move about one gap a frame would.

### Builds (2026-12-02, not run on the console)

z2 (`f7989669...`, g1 + `FSR_EDGEFIELD=1 FSR_LIGHT=1`) and z2m (`3947ed76...`, + `FSR_CAP=pair,disocc,light,interp
FSR_WIN=1152x288 FSR_WINY=1008`): 219.7 / 215.6 MiB of images, 2505 / 3555 list words, listlint ok; light 332 bytes,
3 bindings, six push dwords; fi_interpolate_atlas_hudfall_light 9692 bytes, 16 bindings. **Cost unmeasured, and it may
exceed the +0.5 ms allowed**: light.comp reads half a texel per display pixel of the two frames (shadow_luma, one texel
per pixel of one frame, took 0.25 ms), and fi_interpolate up to seven bilinear reads of the light buffer (28 loads) on
every pixel that moves 8 pixels or more, which while driving is every pixel. z2p (`e8186fa2...`, z2 + `FSR_PROF=1`)
measures it. Stage 'light' of check-fg.py compares the buffer (two 16-bit floats within two steps); interp is judged with
the PC's fi_interpolate_light (no HUD).

### Not shown

The HUD: neither `FSR_EDGEFIELD` nor `FSR_LIGHT` ran with a HUD layer on the PC (light.comp averages frames that hold the
HUD; the edge continuation lengthens the band's vectors where the minimap sits): `check-hud.py --hdr` on the first
console capture. The console kernel itself (only its PC twin without HUD ran). Any vehicle but the pickup, water, night.
The chase scene was used as it was (its road leaves through the bottom edge already). beach-1, sky-l1 and water-1 were
judged by counts only.

### The cost, and the band where neither frame is painted (z3, 2026-12-02)

**The cost on the console** (z2p, run 78, HDR, on foot at the deck house): the list 8.09 ms standing, 9.00 turning
(g1 5.1 to 6.9); `light` 2.08 ms, `fi_interpolate_atlas_hudfall_light` 2.32 / 2.76, the edge field 0.50 / 0.82.
light.comp ran one thread a block, the 64 texels of each frame one after another. Three changes, each exact or within a code:

- light.comp: one group of 32 threads a block (240 x 135 groups), two texels of each frame a thread, the sums added in
  LDS. The same texels; drive-4's output differs in 53 pixels by one code (the order of the sums).
- ffx-light.patch reads in the order of the cost: the two sample places' light first (8 loads); the light here only
  where the margin can still be met (both painted: their lights differ by more than its start); the path only where its
  mean can still stay under the limits (it is at least a fifth of the term here). Each test is exact (drive-4's output
  the same bit for bit). Share of the frame (run 62's six drives / run 69's six captures): moving 48 to 75% / 46 to
  100%, reading the light here 17 to 31% / 3 to 26%, the path 7 to 16% / 1 to 10% (before: every moving pixel all 28
  loads).
- ffx-edgefield.patch: the virtual pixels one render pixel apart, not 0.75. The field's jump stays gone on the six drives;
  the output changes by more than 24 codes in 26 to 2493 pixels, stretched grass at a turn in both.

z3c (z2 + those + `FSR_PROF=1`, run 81, the same spot, a gentler turn): the list 6.02 ms standing, 6.21 turning;
`light` 0.167, fi_interpolate 2.09 / 2.33, the edge field 0.45 / 0.50, inpainting 0.17 / 0.15.

**The band where neither frame is painted.** drive-4 (the car slides a little on screen) showed flat grey rectangles in
the plate's and exhausts' shapes, low on the screen. A branch map: there the current sample is off screen and the mask
rejects the previous one (`FSR_STILL`: it lands on the car), so stock FSR inpaints; B did not fire because its margin
compared the light of the previous sample's place (the plate, bright as sunlit road) with the light here. Where neither
frame is painted the choice is the pixel's own or inpainting, so B asks only that the light stand still here (no margin,
no path). The rectangles are gone; sky-r2's changed pixels stay at 60k (z2 59k) because the case needs a sample off screen.

**Tried and dropped**: a finer stillness test (five pixels of each frame here) gave dark specks on the road and did not
touch the palm; tighter still limits (0.06 / 0.15) took sky-r2 from 60k to 23k changed pixels but broke drive-4's shadow
into fragments (the car slides: its shadow is still only to about 0.15); a test that both painted samples disagree in
colour changed nothing (the palm's pixels have one frame painted).

**Open.** sky-r2's palm and the h61 / sh61 fence (8.40 / 7.88, z2 8.37 / 7.84) are the same case: one frame painted,
the other rejected beside an occluder, and the light here still by coincidence (the thin trunk in the previous frame
and the thick one in the current at the same place; a fence moving nearly one period). B then paints the current
frame's pixel, which is the occluder. Geometrically it is the car's case (a still occluder, the background moving), so
no test on the light or the samples' colours tells them apart on these captures; the current frame's depth here would
(the trunk is near, the sky far; the shadow is on the road), and fi_interpolate has no binding left. drive-3's lane dash
breaks below the shadow where B takes the shadow's sample for the bright dash. drive-4 keeps thin dark lines at the
plate's and exhausts' lower edges and a dark blob at the right of the band. nf36 3.05, chase c100 0.60 and c30 0.46 as z2.

Builds z3 (`df1894a4...`) and z3m (`7002d3a3...`, + `FSR_CAP=pair,disocc,light,interp FSR_WIN=1152x288 FSR_WINY=1008`):
2505 / 3555 list words, listlint ok, 219.7 / 215.6 MiB of images; light 548 bytes, 32 x 1 x 1, LDS.

## The combined build on the console (runs 77 to 81)

HDR, on foot at the deck house, 2026-12-02. Each build one change against one that ran; the logs are in `out/keep/`.

- **run 77, z2m** (`FSR_EDGEFIELD=1 FSR_LIGHT=1` with `FSR_CAP=pair,disocc,light,interp`, window to the screen bottom):
  `check-fg.py --hdr` "disocc ok, light ok, interp ok" (the light buffer within the rule in 100% of the 5138
  comparable texels, interp equal in 99.47% and within one code in 99.94%, the inpainting mask 100%).
- **run 78, z2p** (z2 with `FSR_PROF=1`): the list 8.09 ms standing, 9.00 turning; `light` 2.09 ms (one thread a
  16 x 16 block walking its 64 texels), `fi_interpolate` 2.76 turning, the game field with the edge continuation 0.82.
- **run 79, int1** (g1 + `FSR_EDGEFIELD=1 FSR_LIGHT=1 FSR_WAIT=1 FSR_GATE=1`, with the close safety and the flip-rate
  hook of LPZ-Framegen; two sessions). The flip-rate hook "112 bytes at 0x9369380 (its usual place; other patches'
  pieces in use in the stretch: none) ... installed" in both. `fsr: wait: t=0: frame generation held off`, then
  `t=36: frame generation on: the copy is armed`. In a pause menu the gate ran on every list and showed the current
  frame on all without a fresh copy (223 of 342 in the line the menu opened in, then 327 of 327), and fresh again by
  itself afterwards. The close: `game closing (stat=2 flag=0x10006000): its memory is no longer touched`,
  `injector: session ended (rc=0)`, and the next start's first line "previous session: ended normally". The list
  7.4 to 7.9 ms standing, 8.1 to 9.1 turning (2551 words); the game 34.5 to 36.3 ms a frame, 43 to 68% late.
  **The cut probe**: the game's idle camera (it starts after a while without input and cuts between fixed views) gave
  one call with the reset byte (+0x3d) 0x1 at every cut, the field of view jumping on the same call (0.785 -> 0.663,
  0.663 -> 0.559, 0.559 -> 0.785, ...): 14 jumps, each with the byte on the same call, and once the byte without a
  jump (call 2115 of int1's first session, field of view 0.785 both sides: a cut between two views of the same field of
  view, or another reset). So the byte marks the game's camera cuts, as ps5-mvfg read it; the gate does not use it yet.
- **run 80, int2** (int1 + `FSR_BARRIER=lean`, 2147 words): the ladder passed, armed at t=36, no failed check, every
  line in play all fresh. The list 6.95 to 7.11 ms standing (int1 7.4 to 7.9); the game 34.3 to 35.0 ms a frame, 25 to
  50% late. **No turn was measured in runs 80 and 81:** after the ps5 MCP server's restart its `ps5_stick` takes
  `right_x`, `duration_ms` and so on, and the calls of those runs passed `stick`, `x`, `duration`, which it ignores (300
  ms of a centred stick each). Their "turning" lines (7.46 to 7.47 here) are the idle camera. Turns again from run 82.
- **run 81, z3c** (z2p with the cheaper `light.comp` and `ffx-light.patch` of 1cec669, normal barriers): `light`
  0.167 ms in place of 2.09, the list 6.02 ms standing and 6.21 in the idle camera (z2p 8.09 standing, 9.00 turning),
  `fi_interpolate` 2.09 / 2.33. So `FSR_LIGHT` with `FSR_EDGEFIELD` now costs about 0.5 ms over g1 standing (5.3 to 6.4
  ms in earlier runs); a turn of z3c's kind was measured in int4 (run 82).
- **The console went down** right after int3m (int2's defines with 1cec669 and `FSR_CAP=pair,disocc,light,interp`) was
  sent and the game launched. The session closed before it was z3c's, built on a branch without the close safety (its
  launcher killed before the close, its injector ending by itself: "game closed after 237 s"); then the process list
  (only RemoteEye left), a log download and a folder listing (the time not taken), then the send. int1's and int2's
  closes, with the port, were clean; runs 59 and 63 were before the port. That points at a close without the port (an
  injector copying into a game that is exiting), not proven: about sixty such closes went well. The send's kernel log shows the payload's start and
  "No heart beat of Shell UI has been observed for 1007 msec" (seen before without harm); `ps5_launch` then timed out
  and nothing answered (no ping). The third time at a payload's start (runs 59, 63); the cause is not known. After the
  owner's restart and jailbreak the logs show that int3m's code never ran: `auto.txt` and `boot3.txt` were still z3c's
  (the new launcher renames them to `_prev` first thing), and z3c's `mihawk.txt` lacked its last 550 bytes against the
  copy downloaded before the send (z3c's log was not synced). So the console went down while the loader started the
  payload or before, not in anything int3m does.

## Camera cuts (`FSR_CUT=1`, int4)

At a camera cut of the game (a cutscene, the idle camera) frames k - 1 and k are two unrelated pictures, and FSR
interpolates between them: one generated frame of both, a flash. The list at that flip has a fresh copy, so `FSR_GATE`'s
rule lets FSR's picture through. Runs 79 and 80 showed what marks the cut: the upscaler's input byte +0x3d is 0x1 on the
call of every cut (14 field-of-view jumps, each on the same call; once without a jump), on no other call. `FSR_CUT=1`
(with `FSR_GATE=1`) hands that byte to the gate, which then shows the current frame in that list as well.

### The way to the gate

- **The copy routine** (`uphook.c`, `ins`, `-DFSR_CUT`): every append's record (`struct fsr_cp_rec`, record n % 32 in
  the control area) keeps the input's qword +0x38 in `pad[0]`; byte 5 of it is +0x3d. The value is `fsr_pub.in[7]`, the
  copy `fsr_apply` published for this call right before `copied` runs. 14 bytes of code (the load and the store, and an
  `sfence`): the routine is 1192 bytes, from 0x936B750 to 0x936BBF8, 8 bytes before boot3's routine at 0x936BC00.
  Without `FSR_CUT` it is the 1178 bytes it was, byte for byte.
- **Why not the input itself:** reading `c + 0x38` in `copied` and handing it to `ins` makes the routine 1218 or 1219
  bytes (two forms compiled), over the 1200. The published copy is shared by every thread that calls apply: another
  worker's call could overwrite it while this call's apply runs. The calls come once a game frame (33 ms apart) and apply
  records 97 dwords, so not seen and not expected; if it happened, one list would be cut, or not cut, wrongly.
- **Why not a flag the block writes on the GPU** (its order to the tag would then hold by construction): the routine
  patches only n into the block; one more dword of the input patched into it compiles to 1210 bytes (without the
  `sfence`), and the block, the ladder's word checks and `check-copy.py` would change. The record leaves the block as it
  is.
- **The order:** the routine writes the record (n 0 first, then the fields, `pad[0]`, the `sfence`, n last) before it
  returns to the game. The game hands its buffer to the GPU only after that (the words ran 1.3 to 7 ms before LPZ's next
  list in the marker runs), and the block writes its tag after the copy's dispatch and a wait. So the record of a copy is
  complete before the tag that makes the copy fresh. The `sfence` is `blob.c`'s for list words the GPU reads from LPZ's
  allocation, written in the same way as the menu text the GPU reads every frame. Every list begins with GL2 written back
  and invalidated (`barrier()` at the start of `lp_build_stream`, also with `FSR_BARRIER=lean`), so no line of an older
  record is left in GL2 when the gate reads.
- **The gate** (`gate_copy_cut`: `gate_copy.comp` built with `GATE_CUT`, `HC_VARIANTS` in `build.py`): n is the newest
  valid tag, the one the fresh rule already finds; record n % 32 must hold that n (a record not yet complete reads n 0, one
  32 appends old another n), and then byte 5 of its `pad[0]` not zero is a cut: the current frame, bit for bit, as in a
  list without a fresh copy. A third counter at `FSR_CP_GATE + 8` counts the lists cut so. The record's place is fixed in
  the kernel (no push dword is left: six, every one used) and asserted against `uphook.h` by `sequence.py` and
  `check-gate.py`. `gate_copy` itself is unchanged (its `.spv` and `.bin` byte for byte); 1536 bytes of code against 1396.
  Without `FSR_CUT` a build is what it was: int3's defines built from this tree give int3's ELF and manifest byte for
  byte.
- **The injector:** `fsr: gate: N lists ran the gate, M of them without a fresh copy: the current frame shown there; K at
  a camera cut (the newest copy's reset byte): the current frame shown there too`, every 10 s. The read-only probe stays
  (`fsr: cut: ... X with the reset byte (+0x3d) set ...`, from the published input, 100 reads a second): over a run K and
  X should agree; X can be lower (the probe misses calls between its reads), K lower where a cut's copy was the newest at
  no list. The first log line names `FSR_CUT=1`.

### Tests (PC)

- `check-gate.py --selftest`: both kernels on lavapipe, 20 cases each at 3840x2160 and 101x37, RGBA8 and 2:10:10:10, the
  records written in every case: a cut (the byte alone, 0x80, every byte set, slot 0 or 1 newest, n across 32, n at the
  wrap) gives the current frame and the third counter one more; the byte in the older copy's record, in the next append's,
  in a record 32 appends old or one not complete (n 0), and every other byte of the qword set with byte 5 zero give FSR's
  picture; a stale list with the byte set counts as stale; `gate_copy` never cuts. 160 runs, PASS. Two wrong kernels fail
  it: the byte read 8 bits too high (36 runs fail), the record's n not checked (8).
- `test-cphook.c`, all three variants (plain, `-DTEST_FEED`, with `-DFSR_FG_WAIT`), each with the routine built with and
  without `FSR_CUT`: every check as before (the ladder, every register the game's again, the watches); with `FSR_CUT` the
  record of a cut's call holds the qword with the byte, the 32 appends after it hold the byte clear and the 32nd writes that
  record again; without it every `pad` stays 0; on the simulated GPU, whenever a block writes its tag, record n % 32 holds
  that n and the qword (5680 tags in the plain variant). The report's third counter. The simulated GPU runs a worker's
  words after the call returned, as the console does: it shows the routine's order, not the console's timing.
- The list lint (int4: 2147 words a list, as int2) and its 20 injected faults. `test-uphook.c` and `test-mkhook.c`
  pass (their routines are byte for byte as before).

### Not shown

- Anything on the console. That the GPU reads the record the CPU wrote in time rests on the menu text and the order above;
  a record not seen reads as "no cut", the behaviour without `FSR_CUT`.
- That the newest copy at a list is the call of the frame the list shows as current: so in the marker runs' steady state
  (599 of 604 markers first in the next flip's list). Where a copy comes a list late, the gate cuts the list after the cut,
  or none.
- That the byte is on the first frame of the new view: runs 79 and 80 saw it on the call whose field of view had jumped.
  The one byte without a jump (int1) cuts that list too: a frame without interpolation.
- FSR's passes run in the cut's list as well (only its output is replaced), so what the next list reads as the previous
  frame's (the luma pyramid, the kept HUD coverage) is the cut frame's, of the new view. FSR's own reset (its constant,
  its counters) is not set; whether a pass carries anything older across the cut is not looked at.

## The light rule gated by depth (FSR_LIGHTZ=1, z4)

2026-12-02, PC only (lavapipe; no console run). z3 left open what its section names: sky-r2's palm and the h61 / sh61
fence, where one frame's sample is rejected beside an occluder and the light here stands still by coincidence, so
`FSR_LIGHT`'s rule paints the current frame's pixel, the occluder. fi_interpolate has 16 of 16 bindings.

### The rule (`ffx-lightz.patch`, on `fi_disocclusion_mask_atlas_dm_sil_still` and `fi_interpolate_atlas_hudfall_light`)

- **A depth gate, from the mask pass.** `fi_disocclusion_mask` has both depths. Per render texel one bit: the current
  frame's dilated depth here within log ratios -0.25 and +0.5 of the view depth the field entry's high priority encodes
  (`P = 1023 / (1 + z^0.33)`, so `z = (1023 / (P + 0.5) - 1)^(1 / 0.33)`; `UnpackVectorFieldEntries` already turns a
  secondary entry's priority back). An empty or inpainted entry sets the bit. Gathered per 8 x 8 group in LDS and stored
  in `FSR_HOLD`'s layout (words of 8 x 4 texels, rows of ceil(render width / 8) words) behind light.comp's words in the
  same buffer, which fi_interpolate already binds (`r_light`): no binding more. The buffer is 34560 + 93312 words at
  4K, rounded to 500 rows of 256 words (500 KiB), in `F2[0]` (768 KiB) as before.
- **The same light over the whole vector, in fi_interpolate.** Only where the rule would act (`fLightSel > 0`) and at
  least one frame is painted: side A compares the current frame's light here with the previous frame's a whole vector
  away (where this content was), side B the previous frame's light here with the current frame's a whole vector back. A
  side is evidence where its place is on screen and the field there holds about the same vector (within a quarter of its
  length and a pixel); it says "the same light" at |ln| 0.05 or less. The rule goes where both sides are evidence and
  say so, or, where the mask keeps one frame only, where one side is and says so and the other's place is on screen on
  another motion (the occluder the rejected sample lands on). Two field words and two bilinear reads of the light
  buffer.
- No constant of a vehicle, a screen region or a camera: the bounds are ratios of depths, of vectors and of light. All
  of them were chosen on the PC after seeing the scenes below; only the fence at 25, 40 and 90 px a frame was held out
  entirely (the chase at 60, 150, 200 and -100 px was held out from the light test, but its depth ratios were looked at
  when the bounds were widened).

### How it was chosen (each step after a failure on these sets)

- **Where z3's rule acts against ef** (`FSR_EDGEFIELD` alone), by ln(depth here / entry depth) at its changed pixels
  (> 24 codes): the drives q5 to q95 -0.01 to 0.17 (all entries valid and primary; per drive and bin of |half vector| 60
  to 400 px, q95 0.10 to 0.17, q99 at most 0.17 above 60 px); sky-r2 52% at -0.15 or below (about -10: the trunk here,
  a sky entry), 15% about +10, 33% the same depth; h61 22% at -0.35 (the fence at 4.2 m here, the foliage entry at
  6 m), 76% at 0, 1.7% at +0.36. So depth alone cannot take most of h61: there the current sample is rejected and lands
  on the still character, and both frames' content at the pixel is the same fence. The reconstructed interpolated depth
  is cleared in the drives' bands (no use there).
- Depth alone, bounds (-0.15, +0.25) (z4a, committed as 9829917): sky-r2's changed pixels 59632 -> 19725, h61 8.40 ->
  7.26. Wider bounds moved the drives by under 1% and gave back 10 to 30% of the negatives.
- The light along the whole vector, one side enough (z4b): h61 3.61, but on drive-2 a black patch below the shadow's
  lower edge: side A lands a whole road vector above, on the pickup's body, whose light matches sunlit road by chance,
  and side B is off screen. Hence the field check at the place (z4c). Run 76's capture 2 (HDR, a bridge shadow, both
  frames painted) then lost 5656 of z3's 56973 changed pixels to a flat strip: side A on the pickup again (another
  motion), side B inside the bridge's large shadow, where the light a whole vector back is the same whether the content
  moves or not (ln light here -1.05 in both frames, -1.04 a vector back). Hence one-sided evidence only where the mask
  keeps one frame (z4f), and nothing where neither frame is painted (z4e). Limits 0.02 / 0.03 / 0.05 / 0.10 were
  emulated: 0.05 kept 91 to 99% of the drives' change with the one-sided rule of the time, 0.10 lost more and gained
  little.
- **The bounds widened to (-0.25, +0.5)** (z4g, the build): on the synthetic chase the ratio at the rule's pixels grows
  with the speed (q95 0.04 at 60 px a frame, 0.065 at 100, 0.098 at 150, 0.13 at 200; -0.05 reversing at 100), and the
  drives reach 0.17 against the old 0.25. Against z4f it costs sky-r2 1721 changed pixels more (17607 against 15886) and
  h61 3.66 against 3.57, and gains d1 (96.6% of z3's change kept against 96.0%); the other drives and the chase up to
  200 px are equal. **Run after that choice, the chase at 400 and 700 px a frame decides it**: at 400 z4f loses the
  whole cure (shadow 47.85, g1 47.87, z3 30.34; below 34.41, z3 18.26) and z4g equals z3; at 700 z4g keeps most of it
  (shadow 16.0, z3 8.9, g1 56.4; its pixels off the mid frame by more than 24 codes 22.5% of the shadow, z3 10.1%, g1
  93.2%: the shadow's upper part is road there, no seam inside it) and z4f none (56.1). The chase's ratio fits
  -ln(1 - k * speed) with k about 6.2e-4 per pixel of speed, as if the entry's road point lay a share of its distance
  nearer that grows with the speed (inferred: half a frame's travel); by that fit -0.15 / +0.25 holds to about 355 px a
  frame on that scene and -0.25 / +0.5 to about 630 (a share of 22% and 39%). The game's drives reached 0.17 (a share of
  16%). At 700 px the car's lower body is wrong in every variant, g1 and edgefield alone included (mean error 68.7 in
  its box): stock FSR at that speed.

### Numbers (PC, the whole chain from the console's inputs; g1, z3 = g1 + `FSR_EDGEFIELD=1 FSR_LIGHT=1`, z4 = z3 + `FSR_LIGHTZ=1`)

Run 62's six SDR drive captures, the whole frame: pixels off g1 by more than 24 codes, and the share of z3's change
(z3 against edgefield alone, > 24 codes) z4 keeps within 8 codes. The bottom 400 display rows of z4 equal z3's in all six
(0 pixels > 24 codes; the whole frame 381 to 3467); rows with a vertical luma step more than 6 codes above both frames' 0
in all six (g1 0 / 1 / 2 / 2 / 1 / 3).

| drive | z3 vs g1 | z4 vs g1 | z4 keeps |
|---|---|---|---|
| 1 | 304666 | 301693 | 96.6% |
| 2 | 371794 | 371179 | 99.8% |
| 3 | 321484 | 320515 | 99.7% |
| 4 | 415593 | 414659 | 99.7% |
| 5 | 272830 | 272442 | 99.8% |
| 6 | 179971 | 179580 | 99.5% |

What d1 loses is roadside foliage and the top branches, where z3's rule fired beside thin occluders as at the palm.

Run 76's windows (HDR, the console's field and mask, light and gate from the captured frames; pixels > 32 codes where
both samples, the path and the whole vector lie inside the 480-row window, so z4 reads nothing of the zero fill):
z3 against g1 44171 / 94 / 205 / 13 / 860 / 381 (captures 1 to 6), z4 against z3 0 / 0 / 0 / 1 / 16 / 33. Without the
whole-vector condition (z4 then reads zeros beyond the window, which makes a side "another motion"): z3 against g1
78246 / 56973 / 205 / 59260 / 1018 / 55474, z4 against z3 0 / 0 / 0 / 9 / 16 / 961.

Run 69's negatives (SDR, on foot): pixels off edgefield alone by more than 24 codes, z3 / z4 (z4 keeps of z3's change):
sky-r2 59632 / 17607 (29%), sky-r1 6477 / 1607 (25%), sky-l1 21044 / 6014 (29%), railing-1 3650 / 1647 (45%),
railing-2 14335 / 6657 (47%), railing-still 0 / 0, beach-1 21449 / 12428 (57%), run-1 296 / 241 (81%), water-1
8167 / 6776 (83%). sky-r2's palm (crops prev / cur / z3 / z4 / g1 / edgefield): the trunk is intact in all, z3's frond
pieces in the sky are fewer with z4, some remain (g1 and edgefield alone have pieces of their own there).

Synthetic scenes against the true mid frame, mean error g1 / z3 / z4 (regions as zfull names them: "onlyone" the pixels
where the mask keeps one frame, "fenceedge" the fence's edges, "shadow" and "below" the chase car's):

| scene | region | g1 | z3 | z4 |
|---|---|---|---|---|
| h61 (fence 61.3 px a frame) | all | 3.18 | 8.40 | 3.66 |
| | onlyone | 5.56 | 17.98 | 15.71 |
| | fenceedge | 19.13 | 55.64 | 20.44 |
| sh61 (h61 with a shadow) | all | 3.29 | 7.88 | 3.79 |
| | shadow | 7.51 | 10.95 | 6.91 |
| | onlyone | 5.55 | 17.98 | 15.71 |
| nf36 (near fence) | all | 2.85 | 3.05 | 2.99 |
| chase 100 px | all / shadow / below | 1.18 / 9.70 / 6.40 | 0.60 / 3.19 / 2.97 | 0.60 / 3.19 / 2.97 |
| chase 30 px | all / shadow | 0.52 / 4.29 | 0.46 / 1.76 | 0.46 / 1.76 |
| *held out:* chase 60 px | all / shadow | 0.73 / 5.02 | 0.51 / 2.51 | 0.51 / 2.52 |
| chase 150 px | all / shadow | 2.07 / 38.90 | 0.76 / 4.91 | 0.76 / 4.91 |
| chase 200 px | all / shadow | 3.08 / 50.75 | 1.05 / 5.91 | 1.05 / 5.91 |
| chase -100 px (reversing) | all / shadow | 0.62 / 8.18 | 0.56 / 3.75 | 0.56 / 3.75 |
| fence 25 px | all / onlyone | 0.92 / 1.81 | 0.93 / 2.21 | 0.93 / 2.14 |
| fence 40 px | all / onlyone | 1.65 / 3.93 | 1.68 / 4.61 | 1.66 / 4.46 |
| fence 90 px | all / onlyone | 3.70 / 7.06 | 3.86 / 8.03 | 3.84 / 7.73 |
| *run after the choice:* chase 400 px | all / shadow | 6.95 / 47.87 | 3.35 / 30.34 | 3.35 / 30.34 |
| chase 700 px | all / shadow | 13.68 / 56.44 | 6.96 / 8.93 | 7.08 / 16.00 |

So: the drives and the chase keep z3's cure (the shadow, the band, the seam), the fence's edges are back near g1 (20.44
against 19.13; z3 55.64) and h61 / sh61 as a whole near it (3.66 / 3.79 against 3.18 / 3.29; sh61's shadow better than
g1). **Not back to g1:** the strip where the mask keeps one frame beside the still character (onlyone 15.71 against g1's
5.56; z3 17.98). Inferred, no branch map: there both sides' places are the fence and the light over the whole vector is
the same, but where side A or B lands on the character its field holds another motion, the place is not evidence, and
the rule stays. The palm is better, not cured. drive-3's lane dash and drive-4's thin dark lines are as in z3 (both
inside the rows where z4 equals z3).

### Builds (2026-12-02, not run on the console)

z4 (`12cc8a0d...`, `out/lpz_framegen_fsrtest_z4.elf`) = `FSR_SEQ=fg FSR_HOOK=copy FSR_MV=copy FSR_HUD=layer FSR_DM=1
FSR_BORDER=repair FSR_OF=lite FSR_HUDPREV=1 FSR_HUDFALL=1 FSR_SIL=1 FSR_STILL=1 FSR_EDGEFIELD=1 FSR_LIGHT=1 FSR_WAIT=1
FSR_GATE=1 FSR_BARRIER=lean FSR_LIGHTZ=1` (int3 + `FSR_LIGHTZ=1`), and z4m (`0fcbd421...`, +
`FSR_CAP=pair,disocc,light,interp FSR_WIN=1152x288 FSR_WINY=1008`): 2157 / 3366 list words (int3 2147 / 3356), 219.7 /
215.9 MiB of images, a 256 MiB cut, listlint ok and its 20 faults caught.
`fi_disocclusion_mask_atlas_dm_sil_still_lightz` 5888 bytes (5164 without the gate; `FSR_HOLD`'s mask with the same
gather 5872), 12 bindings, LDS; `fi_interpolate_atlas_hudfall_lightz` 11168 bytes (9808), 16 bindings. Every other
kernel equals int3's byte for byte, and without `FSR_LIGHTZ` the tree builds int3's ELF and manifest byte for byte
(`8d77883e...`, `a65ff60a...`). The barrier plan has one lean barrier more a list, after the mask: the mask now writes
`F2[0]`, which light.comp writes as well (the planner takes the image as one resource; the words do not overlap).
`check-fg.py --hdr` on a z4m capture judges the stage `lightz` (the gate words, rule "gate") from the `disocc` and
`light` items, `light` on light.comp's rows, and `interp` with fi_interpolate_lightz (no HUD).

**Cost, estimated, not measured:** the mask's per-texel decode, the LDS gather and 373 KB of stores, about as
`FSR_HOLD`'s gate or `FSR_STILL` (0.03 to 0.04 ms on the mask, run 64): +0.02 to 0.05 ms; fi_interpolate's two field
words, two bilinear reads and the gate word only where the rule would act (inside the 17 to 31% of the frame where z3
reads the light here on the drives): +0.01 to 0.04 ms; the barrier between the mask and light.comp, which int3 let
overlap (run 81's profile build ran them one after the other, 0.33 and 0.17 ms): a few hundredths. About +0.05 to 0.1 ms
on run 81's 6.2 ms: the top of the estimate is the 0.1 ms the task allowed. A build with `FSR_PROF=1` measures it;
light.comp could also move in front of an existing barrier before the mask (it reads only the two frames).

### Not shown

No console run: neither kernel ran on the console, and no capture of z4m exists. The HUD: the PC has no HUD variant of
fi_interpolate_lightz (as for z3); the patch's hunk only clears `fLightSel` after ffx-light.patch has computed it, and
the HUD's branches are untouched. The onlyone strip beside a still character and the palm's remaining pieces (above).
A capture while driving barely exercises the new branch: in run 76's 480-row windows z3's changed pixels with the whole
vector inside are 44171 in capture 1 and 13 to 860 in the others, and z4 differs from z3 in 0 to 33 of them (z4m's window
is 288 rows); a capture on foot at a fast turn past thin occluders (palms against the sky, a railing) exercises it.
Any vehicle but the pickup; reversing and a road streaming away only in the synthetic chase; night, rain, water.

## int4, int5m and int5 on the console (runs 82 to 84)

HDR, on foot at the deck house, 2026-12-02, after the owner restarted the console and jailbroke it again. Each build of
`hdr-frame-generation` (with the close safety); each close clean (`game closing (stat=2 flag=0x10006000): its memory is
no longer touched`, `injector: session ended (rc=0)`, the next start "previous session: ended normally"); no failed
check, no crash line in the kernel log. Logs `out/keep/mihawk-run82-int4.txt`, `-run83-int5m.txt`, `-run84-int5.txt`.

- **run 82, int4** (int3 + `FSR_CUT=1`): armed at t=40 (`fsr: wait`). In the game's idle camera every call the probe
  saw with the reset byte after the copy was armed gave exactly one list at a camera cut (six resets, six cut lists; in
  every ten-second line the gate's count equals the probe's, 0 where there was none), the field-of-view jump on the same
  call in four of them (0.572 -> 0.785, 0.785 -> 0.663, 0.663 -> 0.559, ...; once 0.785 both sides); one reset before the
  arming, while frame generation was held off. The list 5.8 to 6.1 ms standing, 6.6 to 6.8 turning
  (int1 7.4 to 7.9 and 8.1 to 9.1); the game 33.3 ms a frame standing, 34.2 to 35.0 turning. One HUD capture at a
  fast turn (266 display pixels a frame), `check-hud.py --hdr`: "HUD left alone" (inside the layer 100.00% the current
  frame, ghost 0.36), the kept coverage equal to hud_keep's rule, the current frame's border repaired. The edge-line
  measure read 51% against the current frame's 38% on that capture.
- **run 83, int5m** (int5 + `FSR_CAP=pair,disocc,light,interp FSR_WIN=1152x288 FSR_WINY=1008`, 3366 words): two
  captures at a fast turn, `check-fg.py --hdr` "disocc ok, lightz ok, light ok, interp ok" in both: the mask equal in
  100% (where the lightz kernel differs from the one without it, 1083 and 250 texels, the console equals it in 100%),
  the depth bits equal in 100% (310525 and 265461 set, the same count on the PC), the light within the rule in 100%,
  interp equal in 99.64 / 99.55% and within one code in 100.00 / 99.9994%. So `FSR_BARRIER=lean`'s lists give the
  PC's picture, and `FSR_LIGHTZ`'s two kernels run as on the PC.
- **run 84, int5** (all of it: g1 + `FSR_EDGEFIELD=1 FSR_LIGHT=1 FSR_LIGHTZ=1 FSR_WAIT=1 FSR_GATE=1 FSR_CUT=1
  FSR_BARRIER=lean`, 2157 words): armed at t=36, the list 5.8 to 6.0 ms standing and 6.8 turning; three lists at camera cuts of
  the intro camera shown as the current frame (the probe, which samples, saw two of the resets). A HUD capture at 376 px a frame: "HUD left alone" (100.00% inside, ghost
  0.36), the edge line 1% of the rows. The game 34.6 to 35.1 ms a frame while turning at the deck house (46 to 55% late;
  int1's session there 34.5 to 36.3). int5 is the build in the Payload Manager since (the g1 it replaced is kept in
  `out/keep/pldmgr-backup-2026-12-02/`).
- Not judged: driving (the owner), any vehicle, water, night; the moving picture by eye.

## The owner's drive with int5, and a slide of the still light (run 85, FSR_SLIDE=1)

**Run 85** (2026-12-02/03, HDR, the owner driving int5 in sun; recordings `out/keep/rec/owner-f/f1` to `f5`, log
`out/keep/mihawk-run85-int5-owner.txt`): "not really fixed". Below the car in many generated frames: dark bars and
fragments on the road about half the road's motion below the shadow, and sunlit patches inside the shadow under the bumper.
Not a fault of the gate: its lists "without a fresh copy" in that log are the Create menu's (the game does not call its
upscaler while it is open). The orange block in `f3` at 8 s is road content: it is found again in the next real frame
moved with the road.

### Cause (the light rule's path, at a shadow that slides with the car)

On the PC with int5's kernels, run 62's `drive-4` and `drive-5` show the same: in drive-4 the car's own vector is
(-0.2, +3.9) render pixels, so the car and its shadow slide about 6.5 display pixels down the screen between the frames.
At the shadow's edges a 16 x 16 block's light then differs between the frames by far more than `FSR_LIGHT`'s still
threshold (|ln| 0.25), wherever the edge crosses the block. The rule's stillness is the mean over the pixel and the path
towards each painted sample (half and a whole half vector away), and that path crosses the shadow's lower edge for every
pixel whose sample lands near it. There the weight fell to 0 (a debug kernel: `fLightSel`, `fStill` and the margin per
pixel, `out/keep/run86/lightdbg.patch`), and stock FSR painted what the samples hold: the previous frame's shadow below the
shadow where the current sample is off screen (the bars), and sunlit road from below the shadow under the bumper where
the previous sample lands on the car (the patches). Between the bars and patches the rule held.

### The rule (`ffx-slide.patch`, on `fi_interpolate_atlas_hudfall_lightz`; `FSR_SLIDE=1`)

Each point's stillness term (the pixel's own and the path's) is the smallest of the frames' difference in place and with
the current frame's light moved by 5 display pixels along either axis (four more bilinear reads of the light buffer a
point, only where the rule reads the path). The margin and `FSR_LIGHTZ`'s gate are unchanged. No constant of a vehicle,
screen region or camera.

Second part (af942c4, "s2" or "rel35" below): the still thresholds grow with the contrast the rule has to correct. With
`fAlong` the light's difference along the vector (the quantity the margin already reads), the stillness counts as none
above max(0.25, 0.35 fAlong) and as full below max(0.1, 0.175 fAlong); not where neither frame is painted (`bNeither`,
z3's case keeps its thresholds). Found on drive-2: a lane marking's dash end moving through a block beside the shadow
changes that block's light by 0.3 to 0.6 in |ln|, so the rule let go at a shadow whose contrast to the sunlit road is
far larger (the bottom 460 rows' block light spans 1.1 to 1.6 in ln between its 5th and 95th percentile on the six drives,
and a step over two blocks reaches 1.1 to 1.4 at the 99th), and the previous frame's shaded marking was painted below the
shadow. A path that differs by
little against a large correction is still "still enough" now; at low contrast (fences, foliage) nothing changes. 0.5
(`rel5`) in place of 0.35: nearly the same on the drives (drive-5 24, drive-2 4 blocks over 0.3) and a little worse at
fences (shv60's fence edges 15.54 -> 15.71, h61's silhouette band 22.29 -> 22.48).

### Numbers (PC, the whole chain from the console's inputs as int5 runs it: `FSR_BORDER=repair`, `FSR_OF=lite`)

Light error below the car: 16 x 16 display blocks of the bottom 460 rows where the two frames' light agrees within |ln|
0.1 (light standing still there), the output's block light against the frames' geometric mean; blocks off by more than
0.15 / 0.3, and the mean |ln| (`out/keep/png/s1-run62-dN-bottom.png`: prev / int5 / s1 / cur):

| run 62 | blocks | int5 | s1 | s2 (af942c4) |
|---|---|---|---|---|
| drive-1 | 4092 | 410 / 82 / 0.062 | 362 / 66 / 0.059 | 355 / 64 / 0.058 |
| drive-2 | 5716 | 142 / 21 / 0.039 | 111 / 9 / 0.037 | 108 / 6 / 0.037 |
| drive-3 | 6357 | 29 / 4 / 0.029 | 18 / 0 / 0.028 | 18 / 0 / 0.028 |
| drive-4 | 5263 | 216 / 98 / 0.051 | 101 / 11 / 0.040 | 78 / 6 / 0.039 |
| drive-5 | 5650 | 214 / 59 / 0.045 | 164 / 29 / 0.040 | 157 / 27 / 0.040 |
| drive-6 | 5852 | 284 / 24 / 0.043 | 262 / 24 / 0.042 | 262 / 23 / 0.042 |

In drive-4 the bars are gone and the shadow is whole; in drive-5 the shadow under the bumper is nearly the real frame's;
with s2 drive-2's marking runs through the shadow's edge unbroken (s1 still broke it).
Synthetic third-person scenes with a true mid frame (`tp.py`, mean of the max channel error; the shadow zone):

| scene | int5 all | s1 all | s2 all | int5 shadow | s1 shadow | s2 shadow |
|---|---|---|---|---|---|---|
| h61 (still character, fence at 61 px) | 3.66 | 3.89 | 3.89 | | | |
| nf36 (near fence, background at 36 px) | 2.99 | 3.24 | 3.24 | | | |
| sh61 (+ a still shadow) | 3.79 | 4.03 | 4.03 | 6.91 | 6.85 | 6.83 |
| sh120 | 4.18 | 4.12 | 4.09 | 8.03 | 6.99 | 6.58 |
| shv60 (diagonal) | 3.13 | 3.16 | 3.14 | 9.15 | 8.18 | 7.96 |

With the shadow sliding (`SHSLIDE`, the kernel with the same slide built beside `FSR_NEITHER`'s hunk, which is inert on
these scenes): at 120 px of background motion the shadow zone 7.76 -> 6.70 (slide 4 px down), 8.22 -> 7.14 (8 px), 8.45
-> 7.43 (12 px), 8.55 -> 7.92 (8 px across), 8.91 -> 8.22 (6, 6); at 61 px it is unchanged or a little worse (7.29 ->
7.70 at 4 px, 7.44 -> 7.41 at 8 px across). The cost is beside a still silhouette (h61's band 18.6 -> 22.2) and at a near
fence (nf36 +0.25). On foot (run 69, int5 against s1): `sky-r2` 14093 display pixels change by more than 24 codes, half of
them in the 400 columns at the edge the picture leaves through (frond pieces there a little more opaque); `railing-1`
2303, nothing visible. s2 against int5: `sky-r2` 15323, `railing-1` 2478.

### What did not work, on the way

- **No path at all** (`FFX_FRAMEINTERPOLATION_LIGHT_PATH=0`): drive-4 cleaner, but fences much worse (shv60's fence
  edges 15.1 -> 26.1, all 3.13 -> 4.76).
- **A slide of 8 px**: drives a little better than 5 (drive-4 8, drive-5 26 blocks over 0.3), every synthetic cost a
  little higher and sky-r2 21259 pixels; **the slide on the path only**: between the two.
- **The path's least still point left out** (a trimmed mean): drives better again (drive-4 7, drive-1 54), but sh120's
  fence edges 21.7 -> 28.2 and sky-r2 35854 pixels.
- **The current frame where unsure** (one-sided samples held as the current pixel): worse on every synthetic scene.
- **`FSR_NEITHER`** (the current pixel where neither frame is usable at the leaving edge, the depth gate permitting):
  equal to int5 on every score; dropped.
- **`FSR_PREVZ=2`'s velocity test on `FSR_LIGHTZ`'s mask**: small; the kept image is empty below the car's previous
  footprint, where it would have to act.
- A thin dark line across the road in the PC runs was the PC run's own: it ran without `FSR_BORDER=repair`, and the
  current sample reached the frames' dark bottom rows. With the repair (as on the console) no such row in any drive.

### Left (int5, s1 and s2 alike)

- drive-6: a red marker on the ground that stands still on screen behind the car is drawn twice (the second, faint, about
  half the road's motion lower): too small for 16-pixel blocks.
- On foot, sky-r2's frond pieces at the edge the picture leaves through (z4 already).

## int6m and int6 on the console (run 86)

int6 is int5 + `FSR_SLIDE=1` in its first form (the slide alone, e72bd50); int6m adds
`FSR_CAP=pair,disocc,light,interp FSR_WIN=1152x288 FSR_WINY=1008` (the window down to the screen's bottom). Both
2026-12-03, HDR, on foot at the deck house by day (agents cannot drive). Logs `out/keep/mihawk-run86-int6m.txt`,
`mihawk-run86-int6.txt`; captures `out/keep/cap/run86-*`.

- **int6m**: three captures at a fast turn, taken with `fsr_cap_norebuild` (the pair right in all three by `fsr: pair:`).
  `disocc`, `lightz` (the gate bits equal in 100%, 287113 to 315439 set) and `light` (the rule in 100%) ok in all three.
  `interp`: ok in captures 1 and 3, and **where the slide kernel and int5's differ (17040 and 6470 display pixels) the
  console equals the slide kernel in 100%**. Capture 2 failed `interp` in 21140 pixels, all in the screen's bottom 30 rows:
  the idle camera's letterbox bars were retracting (the character had stood idle for about three minutes), and the HUD
  layer covered a full-width strip there in this frame and the one before; `check-fg.py` runs the kernel without the HUD
  layer, the console with it. With the covered pixels left out, 98.3% equal and 98.7% within two codes, the rest in the
  rows right above the strip (not looked into further; no HUD in the windows of 1 and 3). Capture 1 read the SPD counter
  at 144 at the dump (0 in 2 and 3): the general check's FAIL, not the passes'.
- **int6**: armed at t=36, 541 s, no failed check, a clean close (`game closing ... generated=17479`, `injector: session
  ended (rc=0)`). One camera cut of the idle camera (the reset byte and a field-of-view jump together) gave one list with
  the current frame. One capture with the HUD layer: "HUD left alone" at 279 px a frame (median half vector), the border
  repaired, the edge line in 2% of the rows.
- **Time.** The list 5.8 to 6.2 ms standing, 6.3 to 6.7 turning (8.5 at most). The game with frame generation off (the
  first 36 s, standing): 33.3 ms a frame, **21 to 28% of its frames late** already. With it on, standing: 33.3 to 33.7 ms,
  23 to 32% late; while the agent turned the camera in bursts: 34.5 to 35.5 ms, 44 to 67% late. Whether that is the list's
  GPU time or the game's own cost of turning (it streams more) is the question of run 87.

## The optical flow's cost against the game's frame time (run 87, int6p and int6o)

2026-12-03, HDR, on foot at the deck house, the same spot and starting view in both sessions; int6p is int6 +
`FSR_PROF=1`, int6o is int6 with `FSR_OF=off` (no optical flow; a 224 MiB pool cut in place of 256). One protocol in both:
30 s standing, four 8-second turns, then after frame generation came on (t=36 in both) 60 s standing, eight 8-second
turns, 30 s standing. Logs `out/keep/mihawk-run87-int6{p,o}.txt`, the snapshots at each phase boundary in
`out/keep/run87/`, profiles `out/keep/prof-run87-int6p-{standing,turning}.labelled.txt`.

| | int6p (flow lite) | int6o (no flow) |
|---|---|---|
| GPU our list, standing (normal camera) | 6.12 ms, max 6.26 | 4.97 ms, max 5.11 |
| GPU our list, turning | 6.84 to 6.90 ms, max 7.58 | 5.62 to 5.66 ms, max 6.38 |
| game time, turning (the one line wholly inside the turns) | 35.1 ms, max 42.9, 53.6% late | 35.3 ms, max 44.3, 54.7% late |
| game time, standing (normal camera) | 33.3 ms, 24.0% late | 33.3 ms, 27.8% late |

**1.2 ms less GPU time a list did not change the game's frame time while turning.** The flow costs 1.1 to 1.25 ms (as
`FSR_OF=lite`'s profile says: of 6.91 ms turning, 1.13 the flow and 5.22 the interpolation, `fi_interpolate` alone 2.64,
the game vector field with `FSR_EDGEFIELD` 0.79, the disocclusion mask 0.49, inpainting 0.35; lean barriers, so a figure is
a barrier group's). What this does not show: whether the game turns at 35 ms without frame generation at all. In both
sessions frame generation came on during the second or third turn before the "off" phase ended, so there is no turning
line with it off; standing with it off the game was already 21 to 31% late at 33.3 ms. Run 88 measures off / on / off in
one session.

What weakens the comparison: session A loaded at night, B by day (same place); the whole 60 s of standing ran in the
game's idle camera in both (it starts after about 45 s without input; different shots); with identical holds A ended
facing the water, B facing the house. In the idle camera's slowest shot (field of view 0.559) int6p's frames were 35.0
to 36.2 ms apart, int6o's 33.6 to 34.8; the other shots 33.3 to 34.5 in both. No failed check, no crash, a clean close.

So `FSR_OF=lite` stays: across these two sessions dropping the flow bought no measurable frame rate while turning, and
against run 88's int7 (by day, the same spot: 35.6 to 35.7 ms turning, 33.4 with frame generation off) int6o's 35.3 by
day recovers about 0.3 of the 2.2 ms the list costs (another session, so a rough figure); it costs quality in what the
game's vectors do not describe (shadows, water, smoke: 3 to 8% mean error on the PC, "A cheaper optical flow" in
CLAUDE.md).

## int7m and int7 on the console, and frame generation off / on / off in one session (run 88)

int7 is int6 with af942c4's `ffx-slide.patch` (the still thresholds that grow with the contrast to correct); int7m adds
int6m's capture section. Their log lines and manifests are int6's byte for byte, so the ELF's sha256 was checked before
every send (int7 a98edc4f..., int7m 197ba254...) and the captures were judged with `FSR_VARIANT_DIR=out/fsr-int6m`
(`check-fg.py`'s new interp_variant: where the two builds' `fi_interpolate` differ by more than one code, which one the
console is within one code of). 2026-12-03, HDR, on foot. Logs `out/keep/mihawk-run88-int7m{,-b}.txt`,
`mihawk-run88-int7.txt`, `out/keep/run88/`; captures `out/keep/cap/run88-*`.

- **The new kernel runs and equals the PC.** At the deck railing at dusk (captures 6 to 8): where int7m's and int6m's
  kernels differ (4188, 3030 and 16183 pixels) the console is within one code of int7m's in 100.00 / 98.45 / 100.00% and
  of int6m's in 0.00% each; `disocc`, `lightz`, `light`, `interp` ok in all three. Capture 7 has one patch of 636 pixels
  beyond two codes (display rows 2055 to 2094, columns 1100 to 1151, no HUD there), not looked into further. Five captures
  in a kitchen before (the save loaded indoors): 0 to 12 differing pixels each (not told apart: indoors the light
  rule's contrast rarely reaches the new thresholds), interp ok in four; capture 2 failed on the game's "fridge"
  prompt, which the HUD layer covers (18401 of its 19087 mismatching pixels; there the console shows the current frame,
  as the HUD variant must; `check-fg.py` runs the kernel without the layer).
- **int7**: a HUD capture at 413 px a frame "HUD left alone" (in the layer the current frame in 100.00%), the border
  repaired. No failed check in any of the three sessions, each closed cleanly.
- **Frame generation off / on / off in one session** (int7, by day on the deck; `/data/lpz/fsr_copy_em_teste` before the
  start held it off, `fsr_copy_auto` armed it at t=278, `fsr_copy_off` ended it at t=578; each phase 100 s standing with
  a nudge of the right stick every 25 s against the idle camera, twelve 8-second turns, 40 s standing). Lines wholly
  inside a part:

  | | stand | turn |
  |---|---|---|
  | OFF1 game time | 33.4 ms, 23.7 / 27.0% late | 33.3 to 33.4 ms, 17.0 / 19.8% late |
  | ON game time | 33.3 to 33.4 ms, 26.4 / 26.7% late | 35.6 to 35.7 ms, 54.8 / 54.9% late (stumbles 8 to 11%) |
  | ON GPU our list | 6.12 to 6.14 ms, max 6.27 | 6.89 to 6.95 ms, max 7.60 |
  | OFF2 game time | 33.3 ms, 27.9 / 28.0% late | 33.4 ms, 20.0 / 23.6% late |

  **Standing, the list costs the game nothing measurable; turning, it costs about 2.2 ms a frame** (35.6 against 33.4, the
  late share 55% against 17 to 24%). The off phases on both sides agree, so the game's clock (16 minutes of its day) did
  not move the baseline. Read with run 87 (1.2 ms less list turned into no measurable gain across two sessions, night
  against day): the game itself is near its budget while turning, and how much of the list's time shows in its frame time
  is not linear in the list's time; a within-session comparison of two lists has not been made (a build has one list).

What the second part of `FSR_SLIDE` sees in HDR. Its thresholds move only where the light differs along the vector by
more than about 0.71 in ln (0.35 x that above the fixed 0.25). The block light's contrast as `light.comp` reads it (luma of
the stored values, ln(l + 0.02), 16 x 16 display blocks): on run 62's six SDR drives the step over two blocks reaches
1.08 to 1.39 at the 99th percentile; on the twelve HDR driving windows of runs 75 and 76 (PQ codes, sun) 0.67 to 1.09
(maximum 0.94 to 1.58). So in HDR the part acts at the hardest shadow edges, less often than on the SDR captures it was
scored on; the slide itself has no such threshold. On foot (run 88, captures 6 to 8, a near railing at dusk at a fast
turn, `out/keep/png/run88-int7m-8-wide.png`: previous / int6 / int7 with the differing pixels outlined / current) the two
kernels differ in a few patches of sky between the posts, both pictures there are inpainted guesses, and neither is
visibly better; the railing's torn posts and doubled fragments at that speed are the same in both (not compared with
stock FSR or a build without the light rule and the edge field here). The 5-pixel slide and the 0.35 were chosen on the six SDR captures of one vehicle they are
scored on.

## Vehicles with a true mid frame, and the car's rim (FSR_STILLFIELD=1)

2026-12-03, PC only (the console was off). Every driving number so far came from captures of one pickup without a true
mid frame. `out/keep/run89/tpv.py` (not in the repository) is a chase-camera scene with an exact mid frame: tp.py's
machinery with a vehicle standing still on screen in place of the character (a textured rounded box: body, plate, two rear
lamps, a bumper), its own shadow (factor 0.35, extending below and beside it) and a road in place of the fence (asphalt
grain, a dashed centre line, a solid edge line, a verge). The vehicle is a little farther than the road (device depth 0.011
against 0.012), as the car's rear is against the road scattered from below in the game (run 62: 4.40 against 4.00 m).
Four shapes (display px, centre and half sizes): car 1920,1150 / 430 x 230, motorbike 1920,1250 / 120 x 320, truck
1920,1000 / 820 x 420, a boat-like hull 1920,1450 / 620 x 170; three motions (60 and 140 px a frame towards the camera,
and 40 x -100 diagonal); three slides of vehicle and shadow together (none, 6 px down, 4 x -3). 36 scenes; the score is
tp.score's (pixels off the true mid frame by more than 24 codes, mean of the max channel error).

int7 against int5 and g1, the mean over each shape's nine scenes (all / below the vehicle (silband) / shadow):

| shape | g1 | int5 | int7 |
|---|---|---|---|
| car | 44621 / 11473 / 9501 | 26559 / 6280 / 1920 | 24074 / 5675 / 1693 |
| motorbike | 28389 / 4629 / 13590 | 12674 / 2653 / 4737 | 11133 / 2463 / 3931 |
| truck | 102402 / 15095 / 17839 | 48729 / 9440 / 4722 | 43949 / 8610 / 4594 |
| hull | 72760 / 25317 / 27142 | 38061 / 9354 / 5336 | 34414 / 8376 / 4064 |

int7 is the best of the three for every shape and region (and in the mean error, not shown). What is left, in a debug map of
the light rule (`out/keep/run86/lightdbg2.patch` on af942c4) and per region (`out/keep/run89/errreg.py`, the car at 140 px a
frame with a 6 px slide): most of it is not below the car but in it. The bottom of the car, half the road's motion high, is
drawn as road (the lane marking runs over the bumper): 23598 pixels beyond 24 codes there (mean 31), against 1706 in the
band below the car and 1378 at the shadow's lower edge. A lane dash that runs through the shadow's lower edge still breaks
up into dark fragments there (the light rule lets go in the dash's column: the dash moving through the 16 x 16 blocks reads
as light that moves; block light at a fixed place cannot tell moving paint from standing light).

### The cause of the rim

`fi_game_motion_vector_field` scatters each current pixel half way along its vector, with its current depth as the
priority. The road that comes out from under the car lands half way inside the car's outline, and its current depth is
nearer than the car's rear (the road comes towards the camera by the car's travel each frame), so it wins there and
`fi_interpolate` samples road for the car's bottom. In run 62's notes this was "the car's lower rim drawn as road (stock)",
left open since g1. A depth rule alone would also cut a near thing that really passes in front of the still one (a pole
before the character, only a little nearer).

### The rule (`ffx-stillfield.patch`, on `fi_game_motion_vector_field_edgefield`; `FSR_STILLFIELD=1`, needs `FSR_EDGEFIELD=1`)

A primary entry is not written at a target texel where the current frame shows something standing still (its dilated
vector shorter than 0.15 of this pixel's and more than 4 render pixels different: FSR_STILL's rule) and not clearly farther
(view depth at most 1.25 times this pixel's), and only if this pixel's surface came out from behind: the previous frame's
colour at its vector (FSR's own sample for the low priority) differs from its own by more than 0.06 in a channel. A pole
passing in front shows itself in the previous frame and is written as before. Same bindings, 4284 bytes; no constant of a
vehicle.

### Numbers (PC)

The 36 vehicle scenes, int7 against int7 + `FSR_STILLFIELD` (all / below / shadow, the mean over nine scenes):

| shape | int7 | + stillfield | the vehicle itself (char), int7 -> stillfield |
|---|---|---|---|
| car | 24074 / 5675 / 1693 | 12370 / 4941 / 1693 | 17068 -> 6098 |
| motorbike | 11134 / 2463 / 3931 | 8838 / 2259 / 3930 | 4805 -> 2712 |
| truck | 43950 / 8610 / 4595 | 34590 / 7712 / 4594 | 30823 -> 22361 |
| hull | 34414 / 8376 / 4064 | 15176 / 6850 / 4064 | 22840 -> 5129 |

The whole frame and the vehicle itself are better in every one of the 36 scenes (pixels over 24 codes and the mean
error). Not every region: with the sideways slide (4 x -3 px) the area away from the shadow is worse by up to 298 pixels
over 24 codes (truck; motorbike 290, car 80, hull 41) and the vehicle's outline by up to 158 (motorbike and truck at
140 px), against thousands gained on the vehicle; in the scenes without that slide a region is worse by at most 4 pixels.
The worse pixels are a line about one pixel wide along the flank the vehicle slides away from (truck at 60 px: 559 of the
565 pixels the rule makes worse than 24 codes, against 15612 it makes good, nearly all below the vehicle;
`out/keep/png/run89-tsx-worse.png`): the road that comes out there is kept off the vehicle's still flank cells, where the
mid frame shows it. The flank firings on runs 75 and 76 (three captures) are most likely the same. (int7's numbers were run again
for the vehicle region and equal the first run's in every region.) The car at 140 px with a 6 px slide: the rim 23598 -> 4932 pixels beyond
24 codes (mean 31.1 -> 5.1), the whole frame 32745 -> 10243 (`out/keep/png/run89-c140s6-sf.png`: mid / int7 / stillfield /
cur). With the vehicle nearer than the road (0.014, car and hull at 140 px): identical to int7. A pole 1.5 m before the
still character (1.67 m), moving 1.3 times the fence's 61 px either way (`out/keep/run89/tpp.py`): the pole over the
character 9.63 -> 8.84 and 14.76 -> 13.72 (better, not cut). tp.py's on-foot scenes (h61, sh61, nf36, sh120, shv60):
equal or better by at most 0.03. Run 62's six real drives: 0 to 5465 display pixels change by more than 24 codes, all in
rows 1567 to 1884 across the car's width; drive-4 (`out/keep/png/run89-d4-sf.png`: prev / int7 / stillfield / cur): with
int7 the lower half of the plate and the bumper's lower edge are smeared with road, with the rule they are whole. The light
error below the car (lighterr.py) is unchanged (d2 6 -> 5 blocks, the others equal). Run 69's on-foot captures: 0 to 98
pixels change.

Build int8 = int7 + `FSR_STILLFIELD=1` and int8m (+ `FSR_CAP=pair,gfield,disocc,light,interp`), `out/fsrtest_int8_READY.txt`:
lists 2157 / 3366 words as int7's, listlint ok; the log's variant line names `FSR_STILLFIELD=1`. **Not run on the console.**
A dry run of the first int8m's check (window at render row 1008, its capture section int7m's) on run 88's capture 8:
`gfield` passes only by gfield_model (99.99%; the rule against lavapipe 92.6% with edgefield), which `check-fg.py` reads as
"inconclusive" on 10-bit frames.

Left: the lane dash broken at the shadow's lower edge (the light rule's block light), the band below the vehicle and the
shadow's lower edge (each about a tenth of what the rim was).

### The rule in HDR, and telling the two field kernels apart

Neither test of the gfield stage can tell int8's field kernel from int7's: the rule against lavapipe and gfield_model
both allow per-cell differences of a few percent (lavapipe's filter moves the low priorities), and the rule changes a few
thousand cells at most; gfield_model, which models stock FSR, would even count those cells against a console that ran
the rule. `check-fg.py`'s `field_variant` (with `FSR_VARIANT_DUMP` for a look) runs the kernel without the build's last
option on the same inputs and, in the determined cells where the two hold different entries (a primary entry against
none, or vectors more than 2 render pixels apart), asks which of the two the console agrees with (the primary bit, and
the vector within one render pixel; the low priority is left out). Those cells are taken out of gfield_model when the
manifest's kernel has the option.

Run 75's and 76's twelve HDR captures while the owner drove the pickup in sun (`out/keep/cap/run75-g4brm-*`,
`run76-z1m-*`; their consoles ran stock FSR's field kernel) were judged with a manifest naming FSR_EDGEFIELD and
FSR_STILLFIELD (`out/keep/run89/fv/`, not in the repository): the two kernels differ in 334 to 8003 determined cells in
ten of the twelve (0 in two), at render rows 978 to 1165, and the console agrees with the kernel without the rule in 100%
of them and with the rule's in 0%: "the console ran the other one", as it should. With the console's field replaced in
those cells by the PC's FSR_STILLFIELD output (run 76 capture 6, run 75 capture 2) it reads 100% and 0% the other way.
That the console's own entries agree with the PC's kernel in 100% of those cells says the criterion does not see the
filters' difference there. The check's self-test passes as before.

So the rule fires in HDR while driving, on PQ-coded frames with the 0.06 colour step (`out/keep/png/run89-sf-run76-*.png`,
`run89-sf-run75-*.png`, `run89-sf-montage.png`: the current frame's window and the cells tinted): on the exhausts in nine
captures, in four of them on the bumper's lower edge and the plate's too, along a flank in three, and in run 75's capture 6
(a bridge) only along the car's left flank (428 cells, the road's vector either way, 61 against 59 render pixels).
Where it fires, the field holds a half vector of 0.4 to 3.6 render pixels (median, the car's) in place of the road's 50 to
93. In run 76's capture 3 the road barely moves (half vectors of 2 render pixels); in capture 5 the car itself slides on
screen in a turn, 22 render pixels a frame against the road's 56, so it is not "still" by FSR_STILL's ratio of 0.15 and
the rule stays off: int7's field there. There was nothing to fix in that field, though: the car is nearer than the road
that comes out from behind it (view depth 4.1 against 5.0 m where the rule's other conditions hold), so stock FSR keeps
the car's entries at its rim (below, "In a turn"). The picture that gives in HDR is not computed: the PC chain would need int8's
other kernels on captures of builds without them. On foot (run 88's int7m captures 3 and 8, with the first int8m's
manifest) the two kernels differ in no determined cell.

The positive direction on a console's own option: run 88's eight int7m captures (their console ran FSR_EDGEFIELD's
kernel), judged with int7m's manifest and the stage gfield added: in four the edgefield and the stock kernel differ, in
386 to 7100 determined cells at render rows 1284 to 1295 (the band at the bottom the picture leaves through while walking
forward), and the console agrees with the edgefield kernel in 100% of them, with stock in 0%; in the other four they
differ in 0 or 51 cells (not told apart); no gfield verdict there is a FAIL. The filters: with the frames given uniform
noise of one or two 10-bit codes a texel before the FSR_STILLFIELD kernel runs (24000 to 80000 entries of the field then
change), the rule's cells on runs 75 and 76 still agree with the kernel in 99.4 to 100% (one code) and 98.8 to 100% (two
codes): the colour step at a vehicle's rim is far from 0.06.

A window must hold the rim with room above it: a cell is determined only if every block that can land there is in the
window, so its top |v|/2 rows (50 to 90 render rows while driving) are not judged. int8m's first build had its window at
render row 1008 (as int7m's, for the band at the screen's bottom); the rim lay at rows 978 to 1165 in runs 75 and 76, so
int8m is built again with `FSR_WINY=944` (as runs 75 and 76; the window ends at row 1232): images 216.3 MiB, the sequence
220 MiB in the 256 MiB cut, lists and listlint as before, its kernels equal the first int8m's. Its capture section has had
no dry run: no capture with its layout exists.

### In a turn: two tries, not taken

Sixteen more chase scenes (2026-12-03, `out/keep/run89/turn-*`; set before any was run): the road at 90 display pixels a
frame, the vehicle and its shadow sliding by (36, 0), (-20, 10) or (0, -30) a frame (a turn, a turn with braking, the car
pulling away), or not at all, for each of the four shapes. In the twelve sliding scenes int8 equals int7 in every count
(the rule is off), in the four others it is int8's gain as before. Pixels more than 24 codes off the mid frame:

- **FSR_STILL=2 with FSR_LIGHTZ** (the mask's still occluder by the projection of its vector, ffx-still2.patch, never
  judged against a true mid frame before; a group `fisilstill2lz` was built for it): worse than int8 in seven of the
  twelve (truck at (-20, 10) 57277 -> 74086, hull 18944 -> 38308, car 27588 -> 29849), better in one (motorbike
  18312 -> 18094), equal in the four with the car pulling away. Not taken.
- **The covering pixel along its own vector** (a second form of ffx-stillfield.patch: the thing at the target found at
  t - h(t) and accepted when its vector agrees, with no length ratio): better than int8 in all twelve (hull at (-20, 10)
  18944 -> 12367, car 27588 -> 21163, truck 57277 -> 52586), equal in the four others. On run 75's and 76's HDR drive
  captures (the field kernel on the PC, `check-fg.py`'s field_variant) it fired on the road itself, up to 34218 cells (run
  76 capture 4): the road's own motion differs by about a fifth between rows near the camera, which the synthetic road,
  moving uniformly, never shows. Bounded so (the cover's motion more than half the writer's half vector apart), it fires
  where FSR_STILLFIELD=1 does on those captures but misses 10 to 25% of its rim cells (run 76 capture 6: 918 of 7986; run
  75 capture 3: 801 of 3038), where the lookup along the car's small vector lands on road just below the car's edge. And
  the one real turn capture (run 76 capture 5) has no rim fault in the field (above: the car nearer than the road behind
  it), where the synthetic scene always puts the vehicle behind the road. Not taken; the code is in
  `out/keep/run89/sf2-experiment.diff` (not in the repository).

What the turn scenes do show: the vehicle itself in a turn is still drawn partly as road where it is farther than the road
coming out from under it (car at (36, 0): 12753 pixels of the car), and whether the game's geometry gives that in a turn
is open (one capture, where it did not).


## The light of the place per pixel (FSR_PXLIGHT=1, int9), after the owner's drive with int8 (runs 90 and 91)

2026-12-03. The owner drove int8m in HDR (run 90, recording `out/keep/rec/owner-g/g1.webm`, nine captures below the car):
still not fixed in his eyes, worst in turns. On the PC with int8's kernels, on run 62's drives and the synthetic chase
scenes: in straight driving `FSR_LIGHT` and `FSR_STILL` are what keep the plate's copy and the sunlit blocks away (each one
removed brings its fault back). What is left is where FSR keeps both samples (the previous frame at x + f, the current one
at x - f, f the field's half vector) and they lie on either side of a light step that does not move with the ground: the
shadow's edge under a vehicle that stands or slides on screen. The blend draws the edge twice at half strength, and the
block rules (16 x 16) draw it in blocks or let go.

Tried on the PC and dropped: motion-compensated candidates (one motion per pixel cannot describe a shadow standing over
ground that moves), and a one-sided correction that scales a sample's colour by the light ratio (worse on foot: nf36 3.08
-> 5.10 mean error, h25 0.94 -> 1.95).

### The rule (`pxl_mean.comp`, `pxl_apply.comp`, after `fi_inpainting`)

`pxl_mean` keeps both frames' light per 4 x 4 display pixels (ln of the mean of 0.25 r + 0.5 g + 0.25 b, plus 0.02),
read bilinearly by `pxl_apply`. Where FSR's mask keeps both frames, the field has an entry and every sample of the whole
vector is on screen, `pxl_apply` takes a = L_cur(x - f) - L_prev(x + f), the light step between FSR's two samples. Over
0.10 it also takes b = L_cur(x) - L_prev(x + 2f) and c = L_cur(x - 2f) - L_prev(x): a ground point seen now and one
vector before, so its albedo cancels, and b equals a when x is on the current sample's side of the step (0 when not), c
when x is on the previous sample's. The pixel becomes the blend of FSR's own two samples with tC = (b/a + 1 - c/a) / 2 of
the current one, mixed in by clamp((|a| - 0.10) / 0.15) and by how well b and c agree (1 - |b/a + c/a - 1|: a single edge
makes them agree, a place where the game's vectors do not hold does not, and the pixel stays FSR's). No colour from any
other place than FSR's two samples, so nothing can be copied or mirrored. Not on the HUD layer (`pxl_apply_hud`). The
generated frame is read and written through the display buffer's descriptor, as `border_repair.comp` does. 2 MiB more.

### Numbers (PC)

Pixels more than 8 / more than 24 codes off the true mid frame, and the shadow zone's mean error, int8 against int9
(`out/keep/run90/mc/lpi-v1.txt`, the scenes of `out/keep/run89/tpv.py` at 140 px a frame; car140tl a turn):

| scene | int8 | int9 |
|---|---|---|
| car140tl | 46610 / 6165, shadow 4.09 | 22986 / 4341, shadow 2.20 |
| car140 | 14247 / 4757, shadow 2.42 | 9280 / 2270, shadow 1.41 |
| car140cm | 16204 / 5682, shadow 2.52 | 9633 / 2308, shadow 1.40 |
| truck140 | 36486 / 2122, shadow 1.87 | 2326 / 190, shadow 0.18 |
| bike140 | 8126 / 1956, shadow 1.76 | 3610 / 1598, shadow 0.94 |
| h61 (on foot) | 595811 / 435124 | 595553 / 434737 |
| nf36 (near fence) | 595839 / 303943 | 595926 / 304158 |
| sh61 (still shadow) | 597905 / 413539 | 582799 / 399068 |
| h25 | 178097 / 60090 | 178320 / 59764 |

The GPU kernels equal the numpy model on lavapipe. In HDR the light is that of PQ codes: a shadow's step in ln of the code
is about half that in SDR, so the 0.10 threshold acts only on the harder steps there; not tuned on HDR captures.

### On the console (run 91, int9m, HDR, on foot at the deck house)

int9m is int8m's defines plus `FSR_PXLIGHT=1`, `FSR_CAP=pair,gfield,disocc,light,interp,pxlmean,pxl`, window 1152 x 224 at
render row 952 (218.5 MiB; 288 rows did not fit). Armed at t=44, no failed check, every list in play fresh. Three captures
while turning: `pxlmean` equal in 99.99%, `pxl` equal in 99.99% and within one code in 99.998 to 100%, `interp`, `disocc`,
`lightz`, `light` ok; `gfield` FAIL once and inconclusive twice, because gfield_model leaves out a margin of the largest
half vector plus 2 rows at each window edge inside the image, which eats most of 224 rows at a fast turn (the field
kernel is int8's, ok in run 90's nine captures). On foot `pxl_apply` changes 1.5 to 2.2% of the window's pixels by more
than 4 codes, 0.1 to 0.3% by more than 64: at the character's silhouette against the railing, where FSR's blend lets the
railing show through the shirt, less of it with the rule (`out/keep/png/run91-pxl-cap0-zoom.png`). The list 6.84 to 7.13
ms there (int5 at the same place 5.8 to 6.0 standing, 6.8 turning, runs 82 to 84); per pass not measured.

### At night in HDR, and the plain-blend guard (int10, runs 91 and 92)

On run 90's nine HDR captures below the car (int8m's inputs, the rule run on the PC, `out/keep/run91/pxlvar.py`), int9's
rule misfires at night: below the plate the lamp's glow on the road is a smooth light gradient, not a step, and the
single-step model reads it as one and brightens a band about as wide as the plate (capture 3). Measure on window captures,
where no true frame exists: places where both frames agree within 8 codes over 9 x 9 pixels, and among them the pixels the
rule moves more than 16 codes away from the current frame while FSR's picture was within ("made off"). int9's rule: 0 to
1253 a capture (capture 3 1253, captures 1 and 4 447 and 232).

The guard: the rule mixes in only where FSR's picture is the plain blend of its two samples, w *= clamp(1 - max_c|O - (P +
C) / 2| / (0.5 max_c|P - C| + 0.004)). Where FSR's own rules chose something else (`FSR_LIGHT`'s sample, `FSR_STILL`'s
rejection, inpainting) this one does not overrule them. Made off then 0 to 244, capture 3 70, as single pixels scattered
over the glow. On the run 75 and 76 day captures it changes the shadow's doubled edge to one (run76-z1m-1: 28263 pixels by
over 16 codes, `out/keep/run91/hdr/z1m1z.png`) and nothing where both frames agree (made off 0 to 8). On the scenes with a
true mid frame (pixels over 8 / over 24 codes):

| scene | int8 | int9 | int10 |
|---|---|---|---|
| car140tl (a turn) | 46610 / 6165 | 22986 / 4341 | 30284 / 5338 |
| car140 | 14247 / 4757 | 9280 / 2270 | 6432 / 2217 |
| car140cm | 16204 / 5682 | 9633 / 2308 | 7739 / 2597 |
| truck140 | 36486 / 2122 | 2326 / 190 | 14412 / 648 |
| bike140 | 8126 / 1956 | 3610 / 1598 | 3398 / 1649 |
| h61, nf36, sh61, h25 (on foot) | 595811, 595839, 597905, 178097 | | 595643, 595934, 597446, 177781 |

(int9's column is the earlier model's; the port's own int9 gives 23815 / 10064 / 10411 / 4438 / 3989.) The truck and the
turn keep less of int9's gain (there FSR's own rules had chosen a sample and int9 overruled them, mostly
for the better on these scenes); safety at night wins. The kernel on lavapipe gives 6434 where the port gives 6432 (car140).
Tried on the same set and dropped: a bound on the raw ratios b/a and c/a (no effect), the samples' own luma ratio as the
step (no effect), a fade towards places where the rule cannot act (no effect), and a one-sided form where FSR keeps one
frame (harm on foot).

Not cured by it, int8's own: at night right below the plate blocky bright patches, where the field holds the car's small
vector (3.5 px) on road texels beside the plate's edge, and one-sided regions whose current sample comes from 66 to 79 px
away under another light. The rule does not touch them.

On the console (run 92, int10m, HDR, on foot at the deck house at night): armed at t=36, the list 6.8 ms (mean of 98
frames), one capture while turning with every stage ok (`pxl` 100% equal to int10's kernel, 99.996% to int9's: the console
ran the guarded kernel).

G swept on the same set (pixels over 8 codes; night: made off on captures 3 / 1): 0.5 car 6432, turn 30284, truck 14412,
night 70 / 244; 0.75 5842, 25121, 9179, 125 / 290; 1.0 5672, 22502, 5587, 522 / 325. At 0.75 capture 3 already shows a faint
band below the plate again: the price of the night fix was the guard's form, not one value of it.

### Per pass, and pxl_mean made cheap (int10mp, int11, run 92)

int10mp is int10m with `FSR_PROF=1` (on foot at the deck at night, lean barriers, so per-pass figures are a group's where
no barrier ends a pass). Lists 6.96 ms standing (the idle camera), 8.02 ms turning: `fi_interpolate` 2.11 / 2.66,
`pxl_mean` 0.64 / 0.73, the mask 0.53 / 0.49, the game vector field 0.46 / 0.81, inpainting 0.32 / 0.43, `pxl_apply`
0.28 / 0.27, the game field's pyramid 0.28 / 0.26, reconstruct and dilate 0.25 / 0.24, the colour pyramid 0.22 / 0.23, the
optical flow 1.09 / 1.12 a list (level 1's search 0.53 in a third of them), `light` 0.17, clears 0.20. `pxl_mean` looped
over its block size from the push constants and waited on each of its 32 fetches in turn; with the block a compile-time 4
the fetches are unrolled and in flight together (112 VGPRs, the same sums in the same order: on run 92's capture the new
kernel equals the console's old one as the old kernel does). int11m at the same place: the list 6.2 ms against int10m's
6.76 (`GPU our list`, means of about 320 frames).

### The guards by what FSR's picture is (int12, run 92)

Where int10's guard costs: on the turn scene's pixels that int9's unguarded rule got right and int10 does not, FSR's
picture was a blend a little off centre (|O - (P + C) / 2| at 0.2 to 0.34 of the samples' difference, so the guard took
half the weight), and behind the truck FSR had taken the sample of the wrong side. On capture 3's night band FSR had taken
the current sample (1248 of 1253 pixels) and the rule, agreeing on the side (tC 0.83 to 0.92), pulled it 13% towards the
bright previous sample, with b / a 0.77 and c / a 0.03: a smooth light only roughly fits one step. `pxl_apply` now:
(1) the single-step fit within KC: w factor clamp(1 - |t1 + t2 - 1| / 0.5) in place of (1 - |t1 + t2 - 1|); (2) FSR's
picture on the segment between its two samples, within 0.5 of their difference (in place of near its middle); (3) where
FSR's picture lies beyond 0.7 of the way to one sample and tC is on that sample's side, the weight goes to 0 (smoothly,
by 2 * 4 (t_O - 0.5)(tC - 0.5)). Pixels over 8 / over 24 codes off the true mid frame, int10 -> int12:

| scene | int10 | int12 |
|---|---|---|
| car140tl (a turn) | 30284 / 5338 | 25202 / 4155 |
| car140 | 6432 / 2217 | 5744 / 2138 |
| car140cm | 7739 / 2597 | 6468 / 2195 |
| truck140 | 14412 / 648 | 10583 / 221 |
| bike140 | 3398 / 1649 | 3215 / 1607 |
| h61, sh61, nf36, h25 | 595643, 597446, 595934, 177781 | 595509, 589438, 595854, 177802 |

Night (made off on captures 3 / 1 / 4): 70 / 244 / 231 -> 70 / 344 / 232; capture 1's extra pixels are moved 13 codes
(median) in int8's own dark patch, no band, the mean error against the current frame where both frames agree 3.82 either
way. The day captures of runs 75 and 76: made off equal (0 to 8); on z1m-1 the shadow's doubled edge is single and even.
KC = 0.25 made it blotchy there (the fit toggling with the ground's texture), and the first form of (3) (any O on the
rule's side of the middle) lost the turn and the truck (44056, 33335). The kernel on lavapipe 5745 where the port gives
5744 (car140). On the console (int12m, HDR, at the deck at night): armed at t=36, the list 6.2 to 6.4 ms, one capture
while turning with `pxl` equal to int12's kernel in 99.997% (int11's 99.03%), the other stages ok (`gfield` inconclusive
by the window's margin, as in run 91).

### Held-out checks of int12, and the night metric corrected (run 92, PC)

The night measure counted pixels moved off by float rounding: X is rounded to a code, so a pixel 16 codes off stayed at
16.00000002 and counted as "made off" (capture 4's 231 to 232 in every variant: at 229 of them |X - O| was 0). With half
a code of margin, made off on run 90's night captures: int9 1150 (capture 3) and 193 (capture 1); int10 0 and 4; int12 0
and 95, every other night capture 0 or 1, every day capture 0. The figures above ("70", "244", "344") are the old count.

Vehicle scenes int12's constants were not chosen on (`tpv.py` with the vehicle farther, D2 0.011, and the shadow sliding
with it; `out/keep/run92/heldout.sh`), pixels over 8 / over 24 codes, int8 -> int10 -> int12:

| scene | int8 | int10 | int12 |
|---|---|---|---|
| boat, 140 px, still | 30065 / 8149 | 22338 / 6815 | 18551 / 6510 |
| boat in a turn (-20, 10 slide) | 108315 / 18944 | 107573 / 20865 | 108160 / 21944 |
| car, 60 px, sliding 6 px | 42282 / 21082 | 38375 / 19942 | 37706 / 20885 |
| car, diagonal, sliding 4, -3 | 30899 / 12880 | 25900 / 12632 | 25837 / 12696 |
| car in a turn (36 px slide) | 95291 / 26775 | 86284 / 27345 | 82105 / 27538 |
| truck, diagonal, sliding | 87946 / 42666 | 75201 / 40507 | 74930 / 40032 |
| truck in a turn | 166484 / 63497 | 152905 / 59806 | 149390 / 58612 |
| motorbike, diagonal, sliding 6 px | 29913 / 14524 | 22462 / 8953 | 19905 / 9210 |

Over 8 codes int12 is the best of the three everywhere but the boat in a turn (int10 by 0.5%); over 24 codes it gives
back up to 950 pixels against int10 in four scenes. Without the overrule where FSR took the other side's sample (GX):
the boat in a turn 103836 / 21233, truck140 10698 / 328 (int12 10583 / 221), the rest within 0.3%. On run 69's eight on-foot
captures and run 62's six drives (int8's chain output, `negpxl.py`; no true frame) int12 changes more pixels by over 64
codes than int10 (railing-2 539 against 0, beach-1 200 against 18; GX 317 and 63), in places where the picture is already
FSR's own mess (a railing at a fast turn, foliage), no change visible in the crops; drive-1's largest change is on the
minimap, which the PC chain has no HUD layer for. Not changed on the console: GX is the candidate if the owner sees
something at a railing or in foliage.

A one-sided form (`ONE`, where FSR keeps one frame, the sample's colour scaled by the frames' light ratio between the
pixel and the sample, both frames agreeing) brought back 3240 / 1305 / 620 pixels of int8's own night patches (captures 1,
3, 4) and fewer made off, but cost 3% on the on-foot scenes (h61 595509 -> 612340, sh61, nf36 alike, at the fence edges
and the silhouette); a gate on the current depth at the pixel and at the sample (log ratio 0.15 or 0.05) did not change
that harm at all. Dropped.

### FSR_OF=lite2: level 1's search left out too (PC only, not taken)

The profile's largest flow pass is level 1's search (0.53 ms in the lists that run it, every list running one history
variant's flow). `FSR_OF=lite2` stops the descent after level 2: level 2's scale pass writes level 1's search image, and
level 1's scale pass runs on that, neither searched nor filtered, into the flow FSR reads (`fichain.py` of='lite2',
`sequence.py`, `build-test.sh`; int13 / int13m built, lists 2159 / 3530 words, listlint ok; not run on the console). int8's
chain with lite against lite2, pixels over 8 / over 24 codes off the true mid frame: car140 14247 / 4757 -> 13322 / 4821,
car140tl 46610 / 6165 -> 46630 / 6241, truck in a turn 166484 / 63497 -> 167788 / 63581, h61, nf36 equal, sh61 +0.2%, h25
+0.3%, **the boat in a turn 108315 / 18944 -> 110905 / 22663** (its wake and hull edge move with the flow, not the game's
vectors). The owner has shown the fault below boats, so lite stays the default; lite2 is there if a heavy scene needs the
half millisecond.

Run 62's six whole drive captures (SDR, sun, a pickup, straight; int8's chain output with int12's pxl_apply port,
`out/keep/run92/drivecrop.py`): below the car no copy of the plate or the bumper in int8 or int12, the shadow in place with a
single edge; int12 changes 69 to 1162 pixels of the zone by over 16 codes against int8, none by over 64 in the shadow crops.
Left in both: a faint 16-pixel block step inside the shadow where the previous frame has tyre dust (drive-4) and a faint
corner line in the shadow (drive-5). No turn is among these captures.

### The owner's own drive captures of run 90 with int12's rule, and a fragment in a turn (PC)

int12's pxl_apply port on run 90's nine int8m captures (HDR, the owner driving, partly in turns), the densest changes
(`out/keep/run92/t0.png`, `t7.png`, `t6.png`): foliage at night (capture 0, 1301 pixels changed by over 16 codes, 84 by over
64) and the bumper's shadow edge (captures 6 and 7) change a little, nothing visible gets worse. Capture 7 holds a pale
fragment of the bumper's corner on the road beside it (948 pixels brighter than both frames at the pixel), int8's and
int12's alike. There FSR's mask keeps both frames, and FSR's picture lies on the segment between its two samples at 0.54 to
0.70 of the way to the current one (within 1 code), the previous sample being bumper-coloured (luma 456 against the road's
366). The game's vectors: the car about 25 display pixels a frame, the road beside it 190 to 290 (a turn, the car sliding on
screen). `out/keep/run92/oracle.py` runs check-fg.py's interp stage on the capture's own inputs with the mask's previous-frame
channel forced to 0 in a 160 x 140 box around it: the fragment is gone and the road is clean, no one-sided bar. So a
rejection of the previous frame there is the right lever. `FSR_STILL` does not give it: it reads the current frame's vector
at the previous sample, and there the car has already moved off (the sample lands in the strip the car left behind,
current frame road).

### The previous frame's own vector at the sample (FSR_PREVZ=4, 5 and 6; int14, int15, int16)

What capture 7's oracle asks for (above): reject the previous frame where its sample lands on something that is not the
surface of this texel's field entry. The kept image of `FSR_PREVZ=1` (prevz_keep.comp: the previous list's dilated vectors and
depth at half the render size) has what the previous frame showed there. `ffx-prevz.patch`'s test b (the velocity check of
Swordpdf/ps5-mvfg's fi_resolve.comp, arctco, PR #128, reimplemented on FSR's mask and the kept image, no code taken): the kept
vector where the previous sample lands (x + f, f the entry's half vector) against the texel's full motion 2 f; more than
max(4 render px, 0.25 |2 f|) apart, and the kept 2 x 2 block not possibly holding a farther surface of this texel, rejects
the previous frame. Behind `FSR_LIGHTZ=1`'s mask (the kernels `*_lightz_prevz[hvk]`); the pass binds the kept image of the
list before (variant h reads `KEPT[(h + 2) % 3]`). Memory: the kept images take 17.1 MiB, so with `FSR_PREVZ=4` and up the
capture of the texture as read at the flip (`flip_vectors`) is left out.

- `FSR_PREVZ=4` (`*_prevzh`): only where FSR keeps the current frame (`fDisocclusionMask.y > 0`), so the test never makes a
  texel with neither frame. `FSR_PREVZ=5` (`*_prevzv`, int15): and only where the texel's own dilated vector agrees with the
  entry within the same bound (not on a vehicle's lower rim, where the entry is the road scattered into the outline).
- On the PC (stand-in kept image on run 90's captures: the window's dilated depth and vectors moved to where their vectors
  say they were; `out/keep/run92/capz.py`): both remove capture 7's fragment and the arc of the car's outline beside it, and
  change nothing visible on the eight other drive captures and the three on-foot ones. On the 32 turn scenes with a true mid
  frame (`out/keep/run92/pzscore.py`, the kept image from the scene one frame earlier, exact): with the vehicle nearer than the
  road (D2 0.013, as in the real turn captures) within half a percent of int12; farther (0.011) and sliding, fewer pixels over
  8 codes and over 24 codes mixed, worst boat-t20 18944 -> 26313 for `*_prevzv`: it removes the car-coloured copies and leaves a
  blocky dark strip on the side the vehicle slides away from.
- **int15m on the console (run 93, HDR, on foot; `FSR_CAP=pair,prevz,disocc FSR_WIN=1152x160 FSR_WINY=984`):** it runs (the
  first log line names `FSR_PREVZ=5`, lists 3095 words, armed at t=36, the list 6.29 to 6.41 ms against int12m's 6.17; the
  pair stamps one list old in 323 of 323), and the mask equals the PC's in 100% of 160485 texels at a fast turn (10.8 degrees a
  frame), where the two kernels differ the console equals `*_prevzv` in 100%. **But it rejects the previous frame where it
  must not:** 8993 texels of the window (5.6%) that int12's kernel keeps, a band of plain ground near the camera's orbit
  centre, one surface (kept depth 0.0214 against 0.0218 here), moving 18 render px a frame while its kept vector says 22.5:
  the camera's turn changed its rate by 27% between the two frames, just over the bound. A turn's start or stop changes it by
  up to 100%. Over whole frames (`out/keep/run93/pzrule.py`, prevz_cur's vector as the motion, an estimate) int15's rule
  rejects 6 to 12% of the moving texels in run 70's and 93's fast turns, and **46.5% in run 70's capture after a rebuild**
  (kept image three lists old, kept / motion 0.39). Not a candidate.
- The kept image is the previous frame there, though `check-prevz.py` read "inconclusive": at 10.8 degrees a frame its own
  homography put the field of view at 1.08 rad and the ages tie (38.4% against 42.9% for age 0); with the field of view fixed
  age 1 leads at every value from 0.5 to 0.95 rad, by 31 points at 0.80 (picked by scanning for the best lead, so not a
  measurement of the field of view). `check-pair.py`: every list read the pyramid of the list right before it.
- **`FSR_PREVZ=6` (`*_prevzk`, int16): the jump gate.** A change of the camera's motion moves the whole kept field alike; the
  car a chase camera follows is a jump in it. So the test also needs the kept vector at the landing to differ from the kept
  vector at the texel's own place (nothing kept there: FSR's tests decide), and the relative bound is 0.35
  (`FFX_FRAMEINTERPOLATION_PREVZ_REL`, overridable; `FFX_FRAMEINTERPOLATION_PREVZ_HERE=3`; the kernels of 4 and 5 are byte for
  byte what they were). The bound was chosen after seeing these numbers: on one surface (kept depth at the landing within 3%
  of the depth here and of the kept depth at the own place; `out/keep/run93/pzdist.py`) in the real captures of runs 70 and 93
  the gate's ratio min(|kept@landing - motion|, |kept@landing - kept@own|) / |motion| has its 99.9th percentile at 0.25 to
  0.45 (above 0.35: 0.00 to 0.17% of those texels, run 70's slow capture 4 aside: 2252 texels at 5 px, where the 4-px floor
  holds), the velocity test alone is above 0.25 in 2.8 to 100% of them; the cure's ratio is 0.92 at capture 7 (kept 14 px at the
  landing, 200 at the own place, motion 170) and 0.67 to 1.08 in the synthetic slides. On run 93's turn (the console's inputs,
  the kernel on the PC) `*_prevzk` rejects 28 texels int12 keeps (`*_prevzj`, the gate with 0.25: 1226, a thin line along a
  rail's edge; int15: 8993), on the slow captures none. Whole frames: run 70's capture after a rebuild 46.5% -> 0.01%.
  Turn scenes: with the vehicle nearer than the road equal to int12 (boat-t20 +72 pixels over 24 codes, the largest change);
  farther and sliding better than int12 in every scene, over 24 codes boat-t20 18944 -> 17469, car-t20 27588 -> 25936,
  truck-t20 57277 -> 55570 (`*_prevzv` 26313, 27590, 59603); straight ahead exactly int12 (`*_prevzv` was a little better
  there). Capture 7 with the stand-in: where the warp filled the texel's own place the gate rejects as `*_prevzv` does (kept
  14 px at the landing, 196 to 225 at the own place); 5265 of the 13231 texels it lets go have a hole there (the stand-in is
  only the window, the real kept image is whole), the other 7966 lie on the car (motion 17 px) where the stand-in put road over
  the car's previous place, so the stand-in cannot tell whether the fragment goes on the console. That needs the owner's drive.
- **int16m on the console (run 93, HDR, on foot in a room of the house; `FSR_CAP=pair,prevz,disocc FSR_WIN=1152x160
  FSR_WINY=984`):** the first log line names `FSR_PREVZ=6`, lists 3095 words, armed at t=36, every ten-second line in play
  all fresh, the pair stamps one list old in 601 of 601, the list 6.4 to 6.7 ms (int15m 6.3 to 6.4, int12m 6.2: the kept images'
  pass and the capture section). Three captures, the mask equal to the PC's `*_prevzk` in 100% of 150543 to 174944 texels each,
  the kept image the previous frame in all three (`check-prevz.py`: plausible, 23 to 30 points ahead), and the previous frame
  rejected where int12's kernel keeps it in 58 texels at a fast turn (114 render px a frame; a broken line on a depth edge), 57
  running and 20 with the stick pulsed (0.01 to 0.04%). The pulsed capture caught a change of the turn's rate (kept at the
  landing / motion 0.63 over the whole frame): int15's rule would reject 70.6% of the moving texels there, the gate 1.8% (whole
  frame, estimate), 20 texels more than int12 in the window. The first capture's SPD counter read 756 (`check-fg.py`: MISMATCH
  by that line alone, the next two 0): consts.bin is read from the live sequence while the next lists run, so a pyramid pass
  in flight at the dump; not seen before in any capture.

### At night under street lights, and the band rule (FSR_PXBAND=1, int17)

- **The owner's night drives with int16** (run 93, 2026-12-03, HDR; recordings `out/keep/rec/owner-h/` and run 93's `h1` to `h4`):
  the copy of the car's rear is gone. Left, in his words: the cars drag a black bar behind them under street lights, in
  turns and with long shadows, and sometimes red light from the lamps trails the car. The fps box flickers with frame
  generation (a separate item, not looked into).
- **What the console paints there** (int16n: int16 with `FSR_CAP=interp,light,pxl FSR_WIN=1152x160 FSR_WINY=1136`, six
  captures while he drove at night, `n1` to `n6`; branch maps `out/keep/run93/anal.py`, the light rule ported to numpy
  `lrule.py`). A street light behind the car throws the car's shadow far ahead of it, and that shadow slides 20 to 50 display
  px a frame on screen while the road under it moves by 150 to 270. At the bottom of the screen the road leaves the picture:
  there the current frame's sample `x - f` is off screen and FSR (with `FSR_EDGEFIELD`) paints from the previous frame alone,
  at `x + f`, which carries the shadow, or a lamp's glow, half the road's motion down. The bar is that: the band of the
  shadow's lower edge drawn lower (n1, n5), a yellow piece of a reflector's glow (n2). int16's light rule does not stop it:
  its stillness gate needs the 16 x 16 block light to stand still along the vector, and a sliding shadow's edge does not;
  the glow differs from the road in colour much more than in luma, and the rule reads luma.
- **`FSR_PXBAND=1`** (`pxl_mean_rgb`: `pxl_mean.comp` with `PXL_RGB`, the 4 x 4 means per colour channel as well, RGBA16F, two
  texels a block; `pxl_apply_band`: `pxl_apply.comp` with `PXL_BAND`; with the HUD layer `pxl_apply_band_hud`). Only where
  one of FSR's two samples lies off screen. Per colour channel the foreign light `a` = the sample's light at its place
  against the mean of both frames' light here, over the 4 x 4 blocks and over a 3 x 3 grid of them 8 px apart (a shadow's or
  a lamp's light is wide, a lane marking is not); it must stand still at the sample's place (the other frame's light there
  within 0.25 to 0.5 of `|a|`), and the road's own motion must not explain the frames (the other frame's light here and at
  the sample's place against the sample frame's one whole vector further along, with the field's own vector at the sample's
  place). Where all three hold, the pixel becomes the medoid of the sample, the current frame's own pixel and the previous
  frame's own pixel by their light: a real frame's pixel where the sample is the odd one out. Where neither frame is usable
  at such an edge (the other sample rejected), the current frame's own pixel where the light here stands still. Needs
  `FSR_PXLIGHT=1`; the plain kernels are byte for byte what they were.
- **On the console's own inputs** (the kernels on lavapipe over each capture's window, `kbar.py`; equal to the numpy model
  `csim.py` where the model is defined): of the pixels where the sample is far darker than the current frame here (the
  bar), the rule changes 82.7% in n1, 25.1% in n2, 42.2% in n3, 66.9% in n4, 93.0% in n5; in the rest of the band 8.7, 37.7,
  32.1, 16.3 and 35.1% (in n5 the dark line across the road and the lighter patch; n2 has 46062 pixels where neither frame is
  usable). Not run on the console yet.
- **On synthetic night scenes with an exact mid frame** (`out/keep/run93/tpn.py`: `tpv.py`'s chase with a long street-light
  shadow down to the screen's edge, sliding or not, a tail lamp's red glow on the road attached to the vehicle, reflectors and
  light pools moving with the road; `bscore.py`, int16 against int17, pixels over 8 / over 24 codes in the whole frame): carw3
  (by day) 66793 / 10903 -> 80611 / 9641, night1 156663 / 49319 -> 170488 / 47537, pool 112965 / 41103 -> 125420 / 38658, n3
  without a slide 160082 / 25641 -> 168127 / 23128, without a shadow 200875 / 39858 -> 213959 / 38622, h61 and nf36 equal (rest
  1396 -> 1185 and 48 -> 266 over 8, none over 24). The strong errors fall, and in every walking scene 9000 to 14000 more
  pixels are off by more than 8: the band then shows a real frame's own road, the right light but the texture where that
  frame had it. **Worse with the shadow sliding** (n3 with 40 px a frame: 176805 / 52102 -> 190148 / 56341): between the
  mid frame's edge and the previous frame's, two of the three candidates are in shadow and the medoid picks the shadow.
- **Tried and dropped:** the sample relit by the ratio of the 4 x 4 light here to the light at its place (worse in every
  scene, carw3 107087 / 23309, night1 239906 / 79829: block means are not light where the road has texture at their scale; z1
  met the same), and no fire where the light here changes between the frames (n1's bar from 92.7% covered to 38 to 48%: the
  shadow slides across most of it).
- **Not found on the console yet:** int16 draws the still red glow twice in the middle of the synthetic scene (the glow region
  10.6 codes mean error without a shadow, int17 the same: the band rule does not act there). Run 90's night captures (the
  plate lamp's glow below the bumper) show it single, no capture covers the screen above the band at night while driving, and
  the h3 clip's most red frames (12.1 s) are a passing vehicle's lamps.

## The counter box without a restore (FSR_OVCLEAN=1)

LPZ's FPS counter (and its menu, when open) flickers with FSR's frame generation: in the owner's recording 17 to 25% of the
frames show no box, once a torn one. The cause is LPZ's own list. Its tail saves the clean pixels under the two rectangles
of the current frame (`SAVE_OV`, `SAVE_MN`), then draws the counter and the menu onto that frame. The next list runs while
that frame is on screen as the previous one (`GAME_PREV`). It first copies the saves back into it (the restore, so that the
generator reads a clean frame) and draws the box again only at its end. The FSR list takes 6 to 7 ms, so every refresh that
scans the rectangles' rows in between shows the frame without the box, or half of it.

### Two designs

- **A, taken: no restore.** LPZ's rectangles in the frame on screen are no longer written. (int16's border repair still
  rewrites that frame's outer two rows and columns, with the values the repair one list before gave them.) FSR reads the
  frame with the box in it, and every pass that reads the previous frame is made to leave the box out. That takes two passes more, five kernels swapped and one SDK patch, and no
  image.
- **B, not taken: a clean copy.** The tail would copy the whole current frame before drawing the box, and FSR would read the
  copy. That is exact and simple, but a 4K RGBA8 image is 31.9 MiB. Under the 256 MiB cut the images may take 220 MiB, and
  int16's take 198.2 (21.75 MiB of headroom). So B needs a 288 MiB cut, which has never run on the console: 256 is the
  largest proven, and a build with a 480 MiB cut once took the console down at a close (that cut or the SDK's
  whole-page fault, never told apart). B also costs a full-screen copy every list in
  place of two small ones.

### How A works

- `mklsfg.py`: `PREV_OVERLAY` (default `True`, the upstream list) leaves out the second drawing of counter and menu on
  `GAME_PREV`. `sequence.py` sets it to `False` with `FSR_OVCLEAN=1` and leaves out the restore at the list's start.
- `ov_mark.comp`, two passes (one per rectangle) before FSR's passes. Where any display pixel of a 2 x 2 block inside the
  rectangle differs from its save (both read through a descriptor of the display's format), the pass writes 0.75 (191) into
  the kept HUD coverage (`HUD_KEPT`, `FSR_HUDPREV`'s image). The list before wrote that image for exactly this frame. The
  game's HUD there is 1.0, so a reader can tell the two apart. With the counter off and the menu closed nothing is marked.
- The readers of the previous frame:
  - `fi_interpolate_*_hudprev` leaves out the previous frame's taps on a mark, as it does on that frame's HUD (above 0.5;
    no change).
  - `pxl_apply[_band]_hud_ov` (`pxl_apply.comp`, `PXL_OV`) leaves a pixel alone whose previous-frame sample (its bilinear
    footprint) touches a mark, 0.6 < v < 0.9.
  - `light_ov`, `pxl_mean_ov` and `pxl_mean_rgb_ov` read the previous frame inside the rectangles from the saves. Only a
    block or tile that touches a rectangle takes that path, a branch the whole group takes alike; everywhere else they run
    the plain code. The sums are the same, in the same order.
  - `fi_game_motion_vector_field_edgefield_stillfield_ov` and `fi_optical_flow_vector_field_ov` (`ffx-ovclean.patch`, build
    groups `fiefsov` and `fiov`). Their one read of the previous frame, `SamplePreviousBackbuffer` (an entry's luma priority,
    `FSR_STILLFIELD`'s colour test), computes the bilinear filter in the shader from clean texels (inside a rectangle the save,
    elsewhere the frame), but only where one of its four taps lies on a mark. The rectangles are tested first, by arithmetic.
    Everywhere else it is the texture filter as before. Registers as before: 48 and 64 VGPRs.
- The rectangles are compiled in (`build.py`'s `OV_RECTS`, because `light` and `pxl_mean` use all six push dwords).
  `sequence.py` asserts that they equal `mklsfg.py`'s `OVX, OVY, OVW_, OVH_` and `MNX, MNY, MNW_, MNH_`, and that no 32 x 32
  tile touches both.
- `FSR_OVCLEAN=1` needs `FSR_HUDPREV=1` (the marks' image) and `FSR_EDGEFIELD=1 FSR_STILLFIELD=1` (the field kernel is built
  for int16's variant only). It is not built with `FSR_HOLD`, `FSR_SHADOW` or `FSR_SHADE`, whose `fi_interpolate` reads the
  previous frame's own pixels unchecked against the marks.

### The proof on the PC (`check-ovclean.py --selftest`, lavapipe, 3 minutes)

The whole of int16 at 4K: synthetic textured scenes moving 48 to 240 display pixels a frame, the game's HUD layer (a static
frame and a moving icon), the counter as `overlay.comp` draws it and the menu as `menu.comp` draws it. Six cases:

1. left
2. right and down
3. menu and counter with a nearer object under the menu
4. an object standing still on screen across the counter
5. the same object across the counter's right edge, with the scene moving right
6. a fast turn with int17's band rule (`FSR_PXBAND`)

Each case runs `oracle` (clean previous frame, the option off), `neg` (the box left in, no restore, no marks), `ov` (the
option), `twin` (the clean frame with `ov`'s marks and saves) and `nobox` (the clean frame, no marks, the option on).

- `neg` shows the box outside the rectangles in every case: 2698 / 2686 / 21177 / 2651 / 712 / 5458 pixels off by more than
  16 of 255.
- **`ov` equals `twin` at every pass, bit for bit, in all six cases.** That is 29 snapshots of 15 passes (digests), the
  generated frame included; only the border repair of the previous frame, which writes that frame itself, is left out of
  the comparison. So no pixel of the box is read anywhere.
- `light_ov` and `pxl_mean_ov` on the boxed frame are `light` and `pxl_mean` on the clean frame, bit for bit.
- `nobox` equals `oracle` bit for bit in all six cases: without a box the option changes nothing.
- **The cost**, `ov` against `oracle`, is the previous frame's taps on the box left out (the current frame alone there) and
  the shader's own filter where a tap is marked. It is never more than twice the half vector plus 4 pixels from a rectangle:

  | case | pixels over 16 | inside the rectangles | largest | differ at all |
  |---|---|---|---|---|
  | 1 | 0 | 0 | 1 | 139 |
  | 2 | 0 | 0 | 1 | 374 |
  | 3 | 5488 | 3814 | 181 | 113605 |
  | 4 | 20 | 20 | 33 | 202 |
  | 5 | 2060 | 2060 | 163 | 2581 |
  | 6 | 13294 | 7949 | 190 | 13440 |

- **Stale saves** (case 1, the current frame's pixels as saves, so both rectangles are marked whole): every pass equals
  `twin` with those saves pasted into the clean frame, so the box is still never read. The picture differs from `oracle` in
  593574 pixels, 586477 of them inside the rectangles, all within 52 pixels of one.
- `pxl_apply` without its guard leaves 782 pixels over 16 in all cases: the guard is needed.
- The proof is 8-bit only. The 10-bit path in HDR is untested on the PC: the saves as 2:10:10:10 and `ov_mark`'s
  comparison through the display's format.
- What the field passes carried before `ffx-ovclean.patch` (an earlier run of the proof, with twin's result of each
  deciding pass given to `ov` in turn to name the carrier): `fi_game_motion_vector_field` read the box for an entry's
  priority and `FSR_STILLFIELD`'s test, and wrote the entry half the motion away. In case 4, 237 pixels differed from `twin`
  (largest 169); in case 5, 796 (largest 122), 62 of them outside the rectangle. With twin's field given to `ov`, both went
  to 0. `fi_optical_flow_vector_field` has the same read and is patched the same way.

### The build (int16 + `FSR_OVCLEAN=1`, ov2)

- Without the option every build is byte for byte what it was. int16 (its defines with `FSR_CAP=pair`) is 5ac37d81... on
  this tree and on 4ed8702, the manifest is equal, all 101 kernels are equal (two new ones beside them), and the normal
  build is f5df9d52.
- ov2: lists 2394 words against int16's 2453 (the restore's two copies and the two redraws gone, two `ov_mark` passes
  added), 113 passes against 115, images 198.2 MiB, the sequence 202 MiB, the cut 256 MiB. listlint and its selftest (20
  faults) pass, and `access.py` sees the new reads.
- With `FSR_PXBAND=1` (ov2b): the sequence is 208 MiB.
- ov2m, the capture sibling (`FSR_CAP=pair,gfield,ofield,light,pxlmean,pxl FSR_WIN=1152x160 FSR_WINY=880`): 3300 words, the
  sequence 218 MiB. The window, display (960, 1456) to (2880, 1744), lies over the menu rectangle's lower 168 rows. There
  `light_ov` and `pxl_mean_ov` read the saves, so a capture judges that a save equals the frame when nothing is drawn.
- Code: 101204 bytes against 92756.
- GPU time is not measured. `ov_mark` reads the two rectangles once (the restore copied them), and the field passes add a
  rectangle test per sample away from the boxes.
- `check-fg.py` judges an ov2m capture with the kernels without the option. These compute the same where nothing is marked,
  so take captures with the counter off and the menu closed.

### On the console (not run)

- The first log line names `FSR_OVCLEAN=1`, and "LSFG lists:" says 2394 words.
- Record at 60 Hz with the counter on (the console's recorder). The box should be in every frame, untorn. Do the same with
  the menu open, then step through the menu.
- Both HDR and SDR.
- No failed check: the copy's ladder and every ten-second line in play all fresh.
- "GPU our list" against int16's, standing and turning.
- Captures with ov2m: counter off, menu closed, `check-fg.py --hdr`. `light` and `pxlmean` must pass inside the menu
  rectangle too.
- With the counter off and the menu closed, the dumped `hud_previous` must hold no 191. If it does, a save and the frame
  differ when nothing is drawn (the copy's round trip, HDR's format), and the previous frame's taps are dropped under both
  rectangles in every list.
- The log's skipped lists, `skip(space= bad= idx= wait=)` in the per-second line, and the stumbles of the 30-second report:
  the list after each is one with stale saves, which the proof says stays local.
- The owner looks at the screen's left band at a fast turn with `FSR_PXBAND=1` (ov2b), where the previous frame's sample
  lies under the counter.

### On the console (int18, run 94, 2026-12-03, SDR)

int18 is int17 + `FSR_OVCLEAN=1` with the English counter (`overlay_fsr.comp`, "FPS" / "GEN") and the launcher's wait for the
old game to leave the kernel. The console came up in SDR after its restart, so this run is SDR only.

- The first log line names `FSR_OVCLEAN=1`, the lists are 2460 words (int17 2552), armed at t=36, every ten-second line
  fresh, no failed check, the list 6.68 to 6.74 ms (int17g in the same session before it: 6.52 to 6.85 ms).
- 28 screenshots of the counter in a row with frame generation on (an indoor scene with the game's TV running, the game
  at 28 to 29 frames a second): the box whole in all 28. With int17g about one frame in five had no box (17 to 25% in the
  owner's recordings), so 28 in a row would come out in about 0.2% of tries.
- The menu opens and closes as before; frame generation pauses while it is open (upstream's rule), so the menu shows no
  flicker either way.
- Not done: HDR, the ov2m captures (`light` and `pxlmean` inside the menu box, `hud_previous` without 191), a recording.
- **Per pass** (int18p = int18 + `FSR_PROF=1`, the same session's indoor scene, about 225 lists each; `out/keep/run93/prof18-*.txt`
  with `check-prof.py`; lean barriers, so a group's passes share their clock): the list 6.72 ms standing, 7.68 ms turning.
  `fi_interpolate` (with HUDFALL, LIGHTZ, SLIDE) 2.34 / 2.62 ms, the game vector field 0.49 / 0.67, `pxl_apply_band_hud_ov`
  0.47 / 0.74 (128 VGPRs over the whole 4K picture: the band rule and the counter's guard on top of the light rule), the mask
  0.43 / 0.54, the game field's pyramid 0.28 / 0.25, `pxl_mean_rgb_ov` 0.22 / 0.21, the colour pyramid 0.22, dilate 0.20 /
  0.24, `light_ov` 0.18, inpainting 0.18 / 0.23, the previous depth 0.14 / 0.17; the optical flow 1.06 / 1.09 (its level-1
  search 0.53, prepare luma 0.13); clears 0.21; everything of LPZ's own 0.07. The game ran at 34.5 to 35 ms a frame there
  with frame generation on and 33.4 ms with it off.


## Three consecutive frames for the lab (FSR_SEQ=tri)

The lab (`~/ps5-framegen-testlab`, README "Step 5") scores a method against a real truth with skip-frame scenes: frames
k-1 and k+1 in, the game's own frame k as the truth. `FSR_SEQ=tri` captures that from the game: three consecutive frames
whole, the vectors and depth of k and k+1, and the proof that they are consecutive. No FSR pass runs; the generated frame
is a copy of the current one, as with `in`. **SDR only**: the vectors are the scan's (-20) through `rawmvf`, the depth
-21 through `rawdpf`, and in HDR the scan's vectors are gone at the flip (the early copy is not built for `tri`). The
manifest's `tri` entry says so (`vectors: "scan"`).

### How it works (`sequence.py`'s `tri` branch, `tri_stamp.comp`)

- **A one-slot ring**, written at the end of every frame generation list (mode 2): the list's previous display frame
  (`tri_ring_frame`), the scan's vectors and depth (`tri_ring_vectors`, `tri_ring_depth`), rows 1072 to 1087 of its current
  frame (`tri_ring_strip`, before LPZ's boxes are drawn on it) and the strip it held before (`tri_ring_strip_older`).
- **The capture section** (the capture list, at the flip of k+1, before its own ring write) copies the previous and current
  frame (k, k+1), the scan's vectors and depth (of k+1), and the ring: frame k-1, the vectors and depth of k, the strips of
  lists k and k-1. The vectors and depth images are capture images, so they stay RGBA8 words in HDR too; the frames and the
  strips have the display's format, so a strip is compared with its frame bit for bit.
- **List numbers on the GPU.** `tri_stamp.comp` (one lane; a model and a lavapipe test in `check-tri.py`) counts every list
  first thing, frame generation lists and "game only" lists (mode 4: LPZ's menu open, frame generation paused) alike, in a
  constant slot bound as a storage buffer. The ring write moves the ring's two numbers along, kept in the stamps image, not
  the slot: a re-upload of the constants (a mode switch) restarts the count at 1 while the ring keeps its numbers. The
  capture writes the record the PC reads (row 0 of `tri_stamps`): k, k+1, k-1, both list counts, a tag, the strip's place.
- **What `bin/lab convert tri` requires**: the tag and strip place; numbers k-1, k, k+1 in a row and none 0; the strip of
  list k equal to frame k's rows and the strip of list k-1 equal to frame k-1's; `check-mv.py` calling `game_vectors` a
  vector field with the texture's convention (it now takes a `tri` manifest); the vectors of k and k+1 not the same words;
  the three frames pairwise different; SDR.
- **What it does not catch:** a flip at which the routine runs no list at all (`mh_live` skips: no stamp moves) is seen only
  by the strips, and only where rows 1072 to 1087 change between the frames. Evenly spaced flips (run 72's 66.7 ms state)
  are not checked. The menu's box restore after such a skipped flip leaves an older frame's rectangle in frame k-1: the
  older strip sees that too. `check-mv.py` judges only `game_vectors` (k+1's, against frames k and k+1); the vectors of k
  rest on the ring's number and strip, they are not tested against frames k-1 and k.
- **Rebuilds.** In this build every capture rebuilds the lists (`/data/lpz/fsr_cap_norebuild` is read only by `FSR_CAP=pair`
  builds, so it is ignored here and harmless). A rebuild rewrites the tables and lists and resets `hist`; images and
  constants stay, so the ring survives it, and the ring is one set of images for every history variant. Nor does a flip
  go without a list while it runs: `lsfg_rebuild`, `upload` and `pipe_publish` (`main.c`) leave `stage` at 5 and never set
  `req_stop`, and the routine copies each uploaded piece at a flip (`mh_copy`) and runs that flip's list all the same
  (`mh_flip` in `blob.c`). Only a mode switch (`pipe_switch`) stops the routine, and it frees the images with it: the count
  starts again, which `convert tri` refuses.
- **Memory**: ring 55.1 MiB, captures 141.4 MiB, 203.4 MiB of images, a 206 MiB sequence, the 256 MiB cut. Lists 1429
  words (the game only list 309), 37 passes. The dump is about 205 MB.

### The proof on the PC (2026-12-03)

- The existing builds are unchanged: int18 rebuilt (sha256 d862d6cf..., the same), the normal build (f5df9d52..., the
  same), int18's manifest and its list lint and lint selftest output the same. `listlint.py` on the `tri` build: ok, and its
  `--selftest` catches 13 of 13 faults (the COPY_DATA fault is left out: a `tri` list has no COPY_DATA).
- `check-tri.py --selftest out/fsr-tri`: `tri_stamp` on lavapipe equals its model after each of 28 random ops; the build's
  own pass table (`lsfg_pipe_ft.h`) replayed in numpy over synthetic frames (boxcopy, rawmvf, rawdpf, tri_stamp exactly; the
  counter and menu draw junk into their boxes) gives frames k-1, k, k+1 and the vectors and depth of k and k+1 exactly,
  stamps 6, 7, 8; with a "game only" list between k and k+1 a gap (5, 6, 8); with a flip without a list before k+1 the
  numbers in a row and strip k wrong; with one before k strip k-1 wrong.
- `check-tri.py --replay out/fsr-tri <folder> [--fault F] [--hdr]` writes such a replay as `fsr_dump` would. `bin/lab
  convert tri` took the clean one (stamps 6, 7, 8; check-mv: a vector field, best scale (+1/w, +1/h) of the texture) and
  refused the others: "not consecutive lists: ring stamp 6, capture stamp 8", the strip of list k, the older strip, and the
  HDR replay. The scene it made runs in the lab (blend 46.2 mean error, stock FSR 18.5, on uneven synthetic steps).

### On the console (not run)

1. The console in SDR. `/data/lpz/modo_em_teste` deleted. Send `out/lpz_framegen_fsrtest_tri.elf` with the game closed and
   start the game; wait for frame generation (the toast; `mihawk.txt`).
2. While the picture moves (the owner driving), create `/data/lpz/capturar`. LPZ's menu closed.
3. Download `/data/lpz/fsr/` to `out/keep/cap/<name>/`, then delete it on the console (game frames; about 205 MB).
4. `bin/lab convert tri ~/ps5fgandus/out/keep/cap/<name> --manifest ~/ps5fgandus/out/fsrtest_tri_manifest.json` in the lab.
   The scene refers to the capture's files and copies nothing: keep the folder. The `skip(space= bad= idx= wait=)` counters of
   `mihawk.txt` (cumulative) on the lines before and after the capture tell whether a flip went without a list.

### On the console (run 95, 2026-12-03, SDR)

The console's HDR switched to Off ("On When Supported" before), `fps_na_tela=0` in the config (the counter is drawn into
the frames otherwise). The tri payload (c8d7f1fb) ran 15 minutes: the mode guard passed, `skip(...)` 0 from start to end,
the list 0.7 to 1.1 ms. A capture is written about 25 s after `capturar` and downloads in seconds; one every 40 s while
the owner drove. Five captures, four accepted by `bin/lab convert tri` (lists in a row, both strips equal, check-mv a
vector field with the texture's convention): `tri-foot1` (on foot at the deck house, a stick turn, 28.8% of the frames'
difference left), `tri-d01` (a pickup from behind on a bridge, night and rain, tail lights on wet road, 74.7%),
`tri-d02` (an on-ramp curve at dusk, 66.4%), `tri-d03` (a parking garage under strip lights: a hard shadow below the
pickup and a lane dash passing under it, 48.4%). The fifth was the pause menu, refused ("the vectors of k and k+1 are the
same words"). The money display is in every frame and the minimap in the driving ones: a score must leave both out (tri
captures no HUD layer). Captures under `out/keep/cap/tri-*` (game frames, not in the repository).

## A cheaper list (FSR_PXSPLIT=1, FSR_HUDCOARSE=1)

int18p's profile (above) puts `fi_interpolate` at 2.34 / 2.62 ms (standing / turning) and `pxl_apply_band_hud_ov` at
0.47 / 0.74 ms, the latter at 128 VGPRs over the whole 4K picture. Two options make the list cheaper and leave every pixel
of the picture as it was, bit for bit: the same expressions run, only moved into their own pass or behind a branch whose
skipped side is proven to change nothing. Neither is in int18, and without them every build is byte for byte what it was.

### FSR_PXSPLIT=1: the band rule in a pass of its own

`pxl_apply_band_hud_ov` is the step rule (every pixel, 64 VGPRs on its own) with the band rule on top (only where exactly one
of FSR's two samples lies off screen, a few percent of the picture). The band rule's 3 x 3 grids of the mean image and its
medoid push the whole kernel to 128 VGPRs, so every wave of the 4K picture runs at 8 waves a SIMD. The option runs it as two
passes from the same source (`pxl_apply.comp`):

- `pxl_apply_rgb_hud_ov`: the step rule alone on `pxl_mean_rgb`'s image (the band rule's code left out). 64 VGPRs.
- `pxl_band_hud_ov` (`PXL_BAND_ONLY`): the band rule alone. Its two weights are products of ramps (the light step's size,
  the road's factor), so a pixel whose product is 0 at every one of the 3 x 3 points leaves the output as it is: the kernel
  returns there after the cheap factors, and reads the light of the 3 x 3 points (`light_wide`) only where a factor can
  still be above 0. 80 VGPRs, and most waves return after the band test.

Exact because the two rules write disjoint pixels: the step rule's edge test returns on every band pixel, and both kernels
read and write `rw_output` only at their own pixel. The lean barrier plan adds one barrier between them (they share the
output image).

### FSR_HUDCOARSE=1: fi_interpolate's HUD tests only near the HUD

With the HUD layer and the previous frame's coverage, `fi_interpolate` tests each tap of its four bilinear samples against
the layer (16 fetches a pixel) and the previous frame's taps against the kept coverage too (8 more), and the pixel itself
(1 more): 25 fetches against the 16 of the frames' colour, almost all of them false. `hud_coarse.comp` runs before the mask
and writes two bits a cell of 8 x 8 display pixels into the light buffer, behind the depth gate's bits
(`fichain.hud_coarse_base`; `fi_interpolate` has no binding left): bit 0 where `IsHudPixel` holds anywhere in the cell's
range, 8 c to 8 c + 8 in either axis, clamped to the display; bit 1 where `IsPreviousHudPixel` does. The range is one
pixel wider than the cell, so a 2 x 2 footprint whose first tap lies in the cell lies in its range; the cell index is
clamped to the grid as the tests clamp the pixel. `ffx-hudcoarse.patch` reads one word a sample. Where the footprint's
bit is clear (bit 0 for the current frame's samples, either for the previous frame's) it runs the tap loop without HUD
tests, the colour code the same text; elsewhere the loop as before. The pixel's own test runs only where its cell's bit
0 is set. `hud_coarse` uses the same fetches through the same descriptors and the same comparisons as the tests it
stands for. On the console it reads the game's layer (-22) and the kept coverage after `ov_mark`, and writes 8100 words
at 4K behind the gate's rows in F2[0] (544912 of its 786432 bytes in all).

### Static counts (RADV 25.2.8, ACO's statistics; `tools/fsr/kstats.py`)

| kernel | VGPRs | waves a SIMD | code bytes | VMEM | instructions |
|---|---|---|---|---|---|
| `pxl_apply_band_hud_ov` (int18) | 128 | 8 | 11556 | 223 | 2249 |
| `pxl_apply_rgb_hud_ov` | 64 | 16 | 2512 | 42 | 485 |
| `pxl_band_hud_ov` | 80 | 12 | 5908 | 72 | 1128 |
| `fi_interpolate_atlas_hudfall_lightz_slide` (int18) | 64 | 16 | 11664 | 124 | 2220 |
| `fi_interpolate_atlas_hudfall_lightz_slide_hc` | 64 | 16 | 13876 | 145 | 2663 |
| `hud_coarse` | 64 (10 before scheduling) | 16 | 788 | 3 | 147 |

The `_hc` kernel holds both tap loops, so its totals grow; what runs where no HUD is near (the listing without the blocks
the exec-zero branches around the layer's fetches skip, `tools/fsr/kstats.py --skip 0x200`) is 2052 instructions, 1216
VALU and 104 VMEM against int18's 2220, 1284 and 124 (int18's kernel fetches the layer on every path, so its whole listing
runs): 20 fetches fewer a pixel, and the VGPRs unchanged. A wave of `pxl_band_hud_ov` none of whose pixels lies in the
band leaves after 67 of its 1128 instructions and two fetches (the field's two words).

### The proof: the same bytes (`tools/fsr/check-same.py`, lavapipe)

The old pass and the new passes run on the same inputs, and every texel they write is compared byte for byte; each
subject has negative controls, kernels with one threshold or test changed, which must differ somewhere.

- FSR_PXSPLIT: 42 fuzz cases (14 per kernel variant `pxl_apply_band`, `_hud`, `_hud_ov`; 1920 x 1080 and 3840 x 2160, SDR
  and HDR, motion 8 to 700 pixels; 124.4 million pixels) and the lab's 60 scenes (every console capture and synthetic
  scene but the six composed variants, whose inputs are their sources'; int18's whole chain run on each with a HUD, its kept coverage and LPZ's counter box; 34.7 million band pixels,
  2.26 million changed by the band rule and 3.61 million by the step rule): every output texel equal. Four controls (each
  early exit too eager, the step rule's full weight at 0.26, the band rule's HUD threshold at 0.024) each caught.
- FSR_HUDCOARSE: the same 60 scenes, each with the chain's own HUD and the bits the chain wrote, and with four more layers
  and kept coverages made to find a wrong bit (texels on cell borders and the display's edges, values either side of
  both thresholds, LPZ's marks, lines, rectangles): 300 cases, 2.49 billion pixels, 24.1 million HUD texels, the picture
  and the inpainting mask equal in every pixel. Four controls (a cell's range without its extra pixel, the layer's
  threshold at 0.024, the kept coverage's at 0.75, the layer's last column and row left out) differ in 4617, 22619, 5509
  and 158 pixels.

lavapipe runs the variants with a mip chain, as fichain does; the atlas kernel the console runs
(`fi_interpolate_atlas_hudfall_lightz_slide_hc`) has not run anywhere yet (`check-atlas.py` has no pair for it, nor for
int18's own atlas kernel): perf1n's capture is its first test, as it was for int18's. What this cannot show either is that
RADV's code rounds the same in both kernels; the new kernels evaluate the old expressions unchanged, only moved behind
branches or into another pass, so ACO compiles the same arithmetic. The console's captures (below) are that test.

The proof runs fichain's order; the console runs the injector's lists (`lsfg_pipe_ft.h`), checked by hand for perf1,
perf1m and perf1n: `hud_coarse` after `ov_mark` (its box marks are in the kept coverage) and before the mask, the gate's
pass and `hud_keep`; `pxl_band_hud_ov` right behind `pxl_apply_rgb_hud_ov` and before `gate_copy_cut` (at a camera cut the
current frame, bit for bit); no other pass binds the memory of the coarse words (F2[0]) but the mask, `light_ov`,
`fi_interpolate` and, in perf1n, the capture's copy of the light rows and its second run of `fi_interpolate`; the capture
sections run `_hc` (perf1n) and both pxl passes (perf1m) again.

### Looked at, not changed

- The mask (`fi_disocclusion_mask_atlas_dm_sil_still_lightz_prevzk`, 0.43 / 0.54 ms): 48 VGPRs, 16 waves a SIMD already, 31
  fetches in all; its patches' extra fetches (the kept image, the gate's word) run where their tests need them. Nothing to
  move behind a branch.
- `pxl_mean_rgb_ov` (0.22 ms, 112 VGPRs, 9 waves) and `light_ov` (0.18 ms, 32 VGPRs): each reads both 4K frames once, 66
  MB, so at 0.2 ms they run at 300 to 370 GB/s, near the memory's limit; their registers do not decide. One pass for both
  would read the frames once, but light's 16 x 16 sums and pxl_mean's 4 x 4 means are rounded in another order then: not
  bit for bit.
- `fi_interpolate`'s light rule (FSR_LIGHT, FSR_LIGHTZ, FSR_SLIDE): its reads of the light buffer sit behind its own tests
  already (the motion over its threshold and not both samples off screen, then FSR's choice of samples; made exact in z3).
  In a turn those tests hold at most pixels, and no cheaper test that is exact was found; looked at at that level only.
- The clears (0.21 ms): each zeroes an image that FSR's scatter passes then write with atomics (FSR's own order,
  `ffx_frameinterpolation.cpp`), and the copy image's clear is what keeps stale vectors out. All needed as they are.

### FSR_OF=lite2 on int18's chain (the frame generation lab; picture-changing, not taken)

The lab's 35 synthetic scenes with an exact mid frame (chase, on foot, run 93's night scenes, the plane), int18's kernels
with lite against lite2, pixels more than 8 / 24 codes off: in all 5996173 / 3304258 against 6001843 / 3301554, so
equal in sum. Worse: n93-night1-stand 25528 / 2665 -> 29700 / 3292 (+16%), the boat in a turn 33812 -> 35044 (+3.6%),
n93-truck140 +4.3%, night-car-140 +3.0%, chase-car-140 +2.4%, the truck at 30 degrees 40881 -> 43444 over 24; better:
n93-car140 -4.9%, night-car-60 -2.0%; the on-foot scenes within 0.3%. As on int8's chain: what the game's vectors do not
describe (a boat's wake, a lamp's glow on a standing scene) loses, and lite stays the default. It saves level 1's search
and filter (the search alone 0.53 ms in int18p's profile; perf1l2's lists are 66 words and 6 passes shorter); perf1l2 is built for the owner to judge if a heavy scene needs it.

### Builds (out/; perf1p ran in run 95, below)

Each is int18's defines with the ones named (`FSR_CAP=pair` unless another is named). Every one passed listlint and its
selftest (20 faults caught), the sequence is 208 MiB (222 with a capture) in a 256 MiB cut; int18's defines alone
gave int18's ELF again, and the normal build stayed f5df9d5217e7.

| ELF (`out/lpz_framegen_fsrtest_*.elf`) | defines added | sha256 (first 12) | list words |
|---|---|---|---|
| int18c | none: int18 rebuilt, the same ELF | d862d6cfabc7 | 2460 |
| pxs | `FSR_PXSPLIT=1` | a3b8220af2f4 | 2499 |
| hc | `FSR_HUDCOARSE=1` | 9733974aa1e1 | 2489 |
| perf1 | `FSR_PXSPLIT=1 FSR_HUDCOARSE=1` | f192c6f97774 | 2528 |
| perf1p | perf1 + `FSR_PROF=1` | 3de27d772949 | 2976 |
| perf1n | perf1 + `FSR_CAP=pair,interp FSR_WIN=1152x160 FSR_WINY=1136` | a66a99b82530 | 3272 |
| perf1m | perf1 + `FSR_CAP=pair,pxlmean,pxl FSR_WIN=1152x96 FSR_WINY=1200` | b03e1c68983e | 3164 |
| perf1h | perf1 without `FSR_PREVZ=6`, `FSR_CAP=hud` (the kept image and the HUD capture do not fit together) | 91447b271aa5 | 2300 |
| perf1l2 | perf1 + `FSR_OF=lite2` | 710172558c6c | 2462 |

The first log line names `FSR_PXSPLIT=1`, `FSR_HUDCOARSE=1` and `FSR_OF=lite2` (`main.c`; lite2 was not named before).
`check-fg.py` on a capture of these: `interp` is judged with the kernel without HUD tests (as for every build with the HUD
layer, it needs a window without HUD), `pxl` runs both of FSR_PXSPLIT's passes. Shown on the PC with the chain of perf1n's
and perf1m's own manifests on run 62's drive-1 (a capture written as the injector writes one): `interp` 100% equal,
`pxlmean` ok, `pxl` ok at 99.997% equal and at most 5 codes (the same with the old single pass in the chain: the check's
unknown inputs at the window's edge), and a block of 4 codes in `interpolated` or `pxlout` fails that stage and only
that.

### On the console (run 95, 2026-12-03, HDR, on foot at the deck house)

perf1p and int18p one after the other at the same place, the game closed in between, armed at t=58 (perf1p) and t=36 (int18p), every list in
play with a fresh copy, no failed check in either. `FSR_PROF=1`, about 200 lists a profile, standing and turning
(`right_x=1` for 10 s):

| | list standing (mean / max) | list turning (mean / max) | `fi_interpolate` standing / turning | the band rule standing / turning |
|---|---|---|---|---|
| int18p | 6.81 / 7.00 ms | 8.08 / 8.92 ms | 2.09 / 2.65 ms | 0.43 / 0.75 ms (`pxl_apply_band_hud_ov`) |
| perf1p | **6.35 / 6.53 ms** | **7.20 / 8.08 ms** | **1.50 / 1.85 ms** (`_hc`) | 0.25 + 0.12 / 0.32 + 0.25 ms (`pxl_apply_rgb_hud_ov` + `pxl_band_hud_ov`) |

`hud_coarse` costs 0.16 ms. So the list is 0.46 ms cheaper standing and 0.88 ms turning, more than the estimate below; the
pictures were not captured in this run (perf1n, perf1m and perf1h not run). The merged branch rebuilds int18 (d862d6cf),
perf1 (f192c6f9), perf1p (3de27d77) and tri (c8d7f1fb) byte for byte, and the normal build (f5df9d52).

perf1h (91447b27, `FSR_CAP=hud`, the only build whose captures test `hud_coarse`'s bits) in the same run, HDR, at the deck
house at dusk: armed at t=36, no failed check, every list in play with a fresh copy, the list 5.9 to 6.1 ms (without
`FSR_PREVZ=6`). Two HUD captures at fast turns (`check-hud.py --hdr`): right turn, 432 display px a frame: inside the mask
100.00% the current frame, ghost 1.79 ("between the limits"); left turn, 140 px: 100.00%, ghost 0.33 ("no more HUD colour
next to the HUD than elsewhere"); the kept coverage equal to `hud_keep`'s rule in both. The counter box whole in four
screenshots (FSR_OVCLEAN's marks go through `hud_coarse`'s bit 1), the money display sharp.

### On the console (left to do before run 95)

- perf1 against int18 in one session, standing and turning: the first log line, armed and fresh, no failed check, and
  "GPU our list" (int18: 6.7 / 7.7 ms). Expected from the static counts: `fi_interpolate` 20 fetches fewer a pixel
  outside the HUD (perhaps 0.2 to 0.4 ms of its 2.3 / 2.6), `hud_coarse` adds one read of the layer (perhaps 0.05 to 0.1
  ms), the step rule at 64 VGPRs and the band rule mostly returning after two fetches (perhaps 0.1 to 0.3 ms of
  `pxl_apply_band_hud_ov`'s 0.47 / 0.74). Estimates, not measurements.
- perf1p: the passes' own times (`check-prof.py`): `hud_coarse`, `fi_interpolate_*_hc`, `pxl_apply_rgb_hud_ov`,
  `pxl_band_hud_ov`.
- perf1n and perf1m captures at a fast turn and while driving (`check-fg.py`: `interp`, `pxlmean`, `pxl` ok), with no HUD
  element in the window (bottom centre). They exercise the path without HUD tests only; the coarse words are in no
  capture.
- perf1h is the only build that tests `hud_coarse`'s bits on the console, by the picture at the HUD.
- perf1h: HUD captures at a fast turn (`check-hud.py`: the HUD left alone, as in c5) and screenshots of the minimap and the
  money display; the counter box whole (FSR_OVCLEAN's marks go through `hud_coarse`'s bit 1).
- perf1l2 only if the owner wants the half millisecond at the price above.

## The band where neither frame is painted: its fill (FSR_NFILL)

2026-12-03, PC only (no console build takes it yet). Below a vehicle in a chase camera the road leaves the screen through its
bottom edge: there the current frame's sample lies off screen, and the previous frame's lands on the vehicle, which the mask
rejects. No frame shows that road. int18 writes the current frame's own pixel there; on run 95's capture 3 (a car at 300
display pixels a frame) that strip has a step at its top border, where the picture above shows the current frame's sample.
`FSR_NFILL` chooses that fill and nothing else.

### The branch, exactly

The fill of int18 (int17 + `FSR_OVCLEAN`; the same picture without LPZ's box) comes from two kernels:

- `fi_interpolate` (ffx-light.patch's rule, both parts): the whole vector at least 8 display pixels and not both samples off
  screen; `bPrevUsed` = the previous sample on screen and the mask keeping the previous frame (`fDisocclusionFactor.x > 0`),
  `bCurrUsed` likewise; `bNeither = !bPrevUsed && !bCurrUsed && (bPosOutside || bNegOutside)`: exactly one sample off screen
  and the other rejected. There the rule's weight `fLightSel` is the stillness of the light here alone (the frames' 16 x 16
  block light at the pixel, |ln| of their ratio 0.1 full, 0.25 none; no margin, no path, no whole-vector test), cleared
  where `FSR_LIGHTZ`'s depth bit is not set. Where it is at least 0.5 and FSR paints neither sample (`!bP && !bC`), the
  inpainting weight goes to 0 and the picture becomes lerp(FSR's, the own pixel, `fLightSel`).
- `pxl_apply_band` (`FSR_PXBAND`), after `fi_inpainting`: with the field's half vector at the nearest render texel, exactly
  one sample off screen and the mask rejecting the other, outside the HUD layer: mix(the picture, the own pixel, `wn`),
  `wn` 1 where the 4 x 4 light here changes between the frames by up to 0.3 (|ln|, the largest channel), 0 from 0.6.

`FSR_NFILL` replaces "the own pixel" in both by the chosen fill. The light rule's other fallback (both samples on screen
and rejected) is unchanged.

### The variants

`fichain.py`'s `nfill=` ('own', 'blend', 'inpaint') and `nramp=` (0, 8, 16); `build.py`'s groups `filightzsnf<f>[r<r>]`
(the PC's kernel), `fihmflightzsnf..` and `fihflightzsnf..` (the console's, on the mip chain and on the atlas) and `hcnf`
(`pxl_apply_band[_hud[_ov]]_nf..`), from `ffx-nfill.patch` (`FFX_FRAMEINTERPOLATION_NEITHER_FILL`, `..._RAMP`) and
`pxl_apply.comp` (`PXL_NFILL`, `PXL_NRAMP`). Not with `FSR_PXSPLIT` or `FSR_HUDCOARSE` yet.

- 1 own: the current frame's own pixel (int18).
- 2 blend: the mean of both frames' own pixels here (the previous one's left out where its kept HUD coverage, or LPZ's box,
  is set).
- 3 inpaint: FSR's own inpainting (`fi_interpolate` leaves the inpainting weight at 1, `pxl_apply` leaves FSR's picture).
- ramp r (8 or 16 display pixels): within r pixels of the screen's edge, measured at the off-screen sample, the fill is mixed
  from the off-screen frame's edge pixel (the sample clamped to the screen) to the fill, **weighted by how well that pixel's
  light matches the light here** (|ln| 0.1 full, 0.25 none; in `fi_interpolate` the 16 x 16 light it has already read, in
  `pxl_apply` the 4 x 4 light per channel). The picture just above the band's border shows the edge pixel only where the
  light rule kept the sample there.

Inert without the defines: int18 rebuilt from this tree is byte for byte d862d6cf (with `pxl_apply.comp` changed), and with
`ffx-nfill.patch` applied but not defined, int18's three `fi_interpolate` kernels (`_lightz_slide`,
`_hudfall_lightz_slide`, `_atlas_hudfall_lightz_slide`) equal its own in SPIR-V and in code. Every variant passes
`build.py`'s checks; the console's `fi_interpolate` stays at 16 bindings, 11860 to 12192 bytes (11664 without),
`pxl_apply_band_hud_ov` 11452 to 12196 (11556).

### On run 95's captures (int18m, HDR, the owner driving)

The PC chain on each capture's inputs (int18's `fi_interpolate` on the PC equal to the console's within one code in 99.9993
to 100% of the window), measures on the band (where any variant's picture differs from int18's), in 10-bit codes: the step
across its top, bottom and side borders (the largest channel, mean over the border's pixel pairs), the texture inside
(mean neighbour step) and the light (8 x 8 blocks against the mean of both frames' own pixels, which the blend is by
construction). The floor is the same measure on the current frame.

- **Captures 1, 2 and 4: nothing changes.** 228, 98 and 176 pixels of the window lie in the branch's geometry (the numpy
  model of the game path), but the light rule does not fire there (`fi_interpolate`'s picture is nowhere the own pixel, and
  the inpainting variant's is int18's): FSR inpaints them in every variant.
- **Capture 3** (a car; 12959 pixels change, display rows about 2010 to 2060, 11706 judged) and **capture 5** (a truck;
  3303 pixels, a strip at the window's bottom and a column at its left):

| capture 3 | top | bottom | side | texture | light |
|---|---|---|---|---|---|
| int18 (own) | 24.1 | 73.3 | 29.4 | 6.70 | 10.1 |
| own, ramp 8 / 16 | 2.8 / 2.5 | 71.5 / 70.9 | 29.2 / 27.8 | 6.54 / 6.14 | 11.0 / 11.7 |
| blend | 21.0 | 70.3 | 31.2 | 4.83 | 3.1 |
| blend, ramp 8 / 16 | 2.7 / 2.5 | 69.4 / 68.9 | 31.5 / 30.8 | 4.86 / 4.64 | 4.7 / 6.0 |
| inpaint | 9.7 | 20.3 | 14.4 | 2.03 | 24.4 |
| inpaint, ramp 8 / 16 | 2.3 / 2.3 | 21.4 / 23.0 | 14.5 / 14.9 | 2.36 / 2.52 | 24.4 / 23.2 |
| floor | 6.8 | 7.0 | 6.1 | 6.66 | |

| capture 5 | top | bottom | side | texture |
|---|---|---|---|---|
| int18 (own) | 10.6 | 20.5 | 28.2 | 4.41 |
| own, ramp 16 | 9.0 | 13.3 | 18.6 | 4.37 |
| blend | 13.4 | 23.3 | 21.0 | 3.64 |
| blend, ramp 16 | 11.9 | 11.5 | 15.5 | 3.62 |
| inpaint | 17.6 | 8.3 | 12.0 | 1.79 |
| floor | 9.9 | 1.3 | 8.7 | 4.41 |

The inpainting variants read the colour pyramid's coarse levels, which reach beyond the captured window: in capture 3 their
picture moves by 35 to 37 codes on average with the fill of the unknown texels (1.8 in capture 5), so their numbers there
are approximate. The bottom step of capture 3 is not the fill's: below the band FSR paints the previous frame's sample alone
(the current one off screen, the previous one beside the car), and that picture is about 70 codes darker than both frames'
own pixels there (the car's shadow, displaced); the band is at the frames' own level in every variant but the inpainting
ones, which pull it towards the dark. **What the ramp costs:** over its rows the off-screen frame's edge row is stretched
into vertical streaks (capture 3 at 4x, `cap3_top_zoom4.png`): the seam goes, a short smear of streaks takes its place. A top
step under the floor (2.5 against 6.8) is that smoothing, not texture. Crops: `out/keep/run95/neither/cap3_band*.png`,
`cap3_top_zoom4.png`, `cap5_band*.png` (not in the repository).

### On synthetic chase scenes with an exact mid frame

The lab's chase scenes (twelve: `chase-*`, `n93-*`, `night-*`) have no such band: their vehicles end near display row 1400,
and the inpainting variant gives int18's picture in every one. So the scenes were made in memory with the lab's generator
(`lab.synth.chase`, read only; `out/keep/run95/neither/nf_synth.py`), the vehicle lowered to capture 3's geometry (its bottom
near display row 1910, the road 300 display pixels a frame, the band rows 2010 to 2060; at 200 a frame there is none), with
the vehicle's shadow (the lab's default, standing still on screen below it) and without (`-ns`: the band's top border on lit
road, capture 3's case); the chain is int18's (the lab's int17 preset, `FSR_PREVZ`'s kept image the real one). Mean of the
largest channel's error against the truth over the band, 8-bit codes:

| scene | band px | int18 | own r16 | blend | blend r8 | blend r16 | inpaint | top step: int18 / blend r16 / truth |
|---|---|---|---|---|---|---|---|---|
| car | 39364 | 9.03 | 9.03 | 8.66 | 8.66 | **8.66** | 17.13 | 2.4 / 2.7 / 1.4 |
| car, sliding 6 px | 43609 | 11.76 | 11.76 | 10.14 | 10.14 | **10.14** | 22.03 | 2.4 / 2.7 / 1.4 |
| car, diagonal | 39367 | 10.39 | 10.39 | 8.60 | 8.60 | **8.60** | 18.59 | 2.3 / 2.9 / 1.5 |
| car, driving forward | 47326 | 9.11 | 9.11 | 8.26 | 8.26 | **8.26** | 25.92 | 1.0 / 2.1 / 1.7 |
| truck | 76319 | 4.92 | 4.92 | 4.67 | 4.67 | **4.67** | 9.92 | 1.9 / 2.3 / 1.5 |
| motorbike | 10838 | 10.23 | 10.23 | 9.79 | 9.79 | **9.79** | 17.76 | 5.1 / 5.5 / 1.3 |
| boat hull | 58320 | 12.78 | 12.67 | 12.20 | 12.20 | **12.11** | 41.21 | 2.0 / 2.6 / 1.5 |
| car, no shadow | 39207 | 15.36 | 14.59 | 14.76 | 14.40 | **14.06** | 15.16 | 12.8 / 4.4 / 3.7 |
| truck, no shadow | 76348 | 13.36 | 12.59 | 12.81 | 12.43 | **12.10** | 13.06 | 12.5 / 3.9 / 3.8 |
| car forward, no shadow | 48149 | 13.87 | 13.32 | 12.53 | 12.36 | **12.21** | 12.53 | 9.9 / 2.6 / 4.2 |

The blend with the 16-pixel ramp has the smallest error in every scene (tied with the plain blend in six of the seven with a
shadow, where the guard keeps the ramp off); the pixels more than 24 codes off in the whole frame
fall with it too (car 15596 -> 15229, car without shadow 6183 -> 5052, truck without shadow 8244 -> 6052). The gain is small
where the shadow lies at the border (the blend of two textures that both miss the truth), larger where the ramp acts. The
inpainting fill is a smear (texture 0.2 to 0.6 of the surroundings') and the worst in the seven scenes with a shadow. What
no fill restores: a lane marking that runs through the band (no frame shows it there).

**In HDR** (the same generator's 2:10:10:10 PQ frames, the SDR white at 203 cd/m2; 10-bit codes; int18, own r16, blend,
blend r16, inpaint): car 21.12 / 21.12 / 19.82 / **19.82** / 42.03, truck 15.34 / 15.34 / 14.41 / **14.41** / 33.37, car
without shadow 28.59 / 26.28 / 26.68 / **24.85** / 32.95, the last one's top step 29.5 -> 2.3 (truth 7.2). PQ flattens the
shadow's contrast, and still the guard keeps the ramp off in both shadow scenes (the picture equal to the plain blend's).

### The ramp without the light match (first form, dropped)

The ramp first mixed from the edge pixel unconditionally. On capture 3 the same cure (top step 2.4 / 2.1 for own r8 /
blend r8). But wherever the vehicle's shadow lies at the band's top border, the picture just above is the own pixel (the
light rule held it: the shadow stands still on screen, the edge pixel is sunlit road), and the ramp drew a lit line into the
shadow: top step 2.4 -> 57 to 59 (truth 1.4), error 9.03 -> 13.56 / 17.83 (own r8 / r16) on the car, 4.92 -> 9.36 / 13.59
on the truck, 11.76 -> 15.87 / 19.75 with the slide. On the outputs, at the band's top border, |ln| of the edge pixel's light
against the own pixel's (16-pixel means) was under 0.1 in 98% of capture 3's border pixels and in 0 to 3% of the shadow
scenes' (median 1.0): the match separates the two. With it the ramp gives exactly the picture without a ramp in six of the
seven shadow scenes (in the boat's, ramp 16 is a little better) and keeps capture 3's cure (2.8 / 2.7 against 2.4 / 2.1).
The match was added after those shadow scenes had shown the fault; its thresholds are the light rule's own (0.1 / 0.25), not
tuned, and the scenes without a shadow and the HDR ones were run only after it was fixed.

### The earlier `FSR_NEITHER`

`FSR_NEITHER` (int5's time, "Tried and dropped" in "The owner's drive with int5, and a slide of the still light") changed the same place before
`FSR_PXBAND` existed: the current pixel where the depth gate permitted, else inpainting, never the rejected sample. It was
equal to int5 on every score; it did not have the blend, the ramp or `pxl_apply`'s fallback.

### Recommendation

The blend with the guarded 16-pixel ramp (`nfill='blend', nramp=16`; `FFX_FRAMEINTERPOLATION_NEITHER_FILL=2`,
`..._RAMP=16`, `PXL_NFILL=2`, `PXL_NRAMP=16`): it removes capture 3's top seam (24.1 -> 2.5, floor 6.8), is the best variant
against the truth in all thirteen synthetic scenes (ten SDR, three HDR; tied with the plain blend where a shadow lies at the
border), and where the light does not match it is the plain blend. The gain is small (0.25 to 1.8 codes of mean error
against int18 with a shadow, 1.3 to 1.7 without; in HDR 0.9 to 1.3 and 3.7 10-bit codes), and the ramp trades the seam for a
short smear of streaks: which of
the two shows less in motion needs the owner's eye on the console; the plain blend (`nfill='blend'`) is the choice without
the ramp. It costs a few hundred bytes of code in each of the two kernels and one more light read in `pxl_apply`'s fallback,
in the band only.
Not done: a console build (a `build-test.sh` define, `sequence.py`'s kernel names, `FSR_PXSPLIT`'s and `FSR_HUDCOARSE`'s
kernels), and the side borders (capture 3's 29 to 31, floor 6), which none of these fills touches.

## The light of the place below the vehicle (FSR_PLACE=1)

2026-12-03, PC and build only (int19 and int19m built, not run on the console). The owner's complaint with int18: below a
chase-camera vehicle the shadow vanishes or is drawn displaced, lit patches and rectangles appear, a lane dash breaks as it
passes under the car, and parts of the rear are copied onto the road. The shadow stands about still on screen while the
game's vectors are the road's, so FSR paints each pixel from two road points whose light came from other places. The same
holds for a character's shadow on foot. `FSR_PLACE=1` acts on the light only: where FSR's samples cannot be trusted for the
light, FSR's picture keeps its texture and takes the light of the place. Nothing is copied from another place, so nothing
new can be mirrored, and the copies already in FSR's texture stay.

### The rule (`tools/fsr/pxl_place.comp`, two passes after `pxl_apply`)

- **`pxl_place_mean`**, one group of 16 x 16 threads a 16 x 16 display block. For the previous, current and generated
  frame it keeps ln(mean luma + 0.02) per 4 x 4 and per 16 x 16 block (luma 0.25 r + 0.5 g + 0.25 b of the stored
  frames, as `pxl_mean.comp`). The mean counts only the surface layer: pixels whose dilated vector is at least 0.15 of the
  block's largest one (FSR_STILL's ratio), all pixels where that largest one is under 8 render px. So a still vehicle's or
  character's own pixels stay out of the road's light. With the HUD layer the kept HUD coverage (`hud_prev`, the previous
  frame's HUD and LPZ's box) is left out too. Output: `place4` (960 x 540) and `place16` (240 x 135), RGBA16F, w = 1
  where no pixel counts.
- **`pxl_place`**, per display pixel x with a game vector field entry (f the half vector, v = 2f), mixed in by a weight
  that needs all of:
  1. **The zone.** FSR_STILL's test at x + k f, k = 1..4: the dilated vector there is shorter than 0.15 |v| and more than
     8 render px different from v. Content that stands still on screen lies along x's motion within two vectors.
  2. **FSR's branch.** Not both samples kept (one off screen, or the mask rejects one), or the 16 x 16 light of FSR's two
     sample places differs by more than 0.3.
  3. **The road's motion does not explain the light here.** er, the smallest light difference along the vector's
     correspondences on screen (FSR's two sample places; x now against x + v before; x before against x - v now), at
     least 0.15 (full from 0.3).
  4. **The light here stands still.** s0 = |ln| between the two frames' 16 x 16 light at x under er (none from 2 er), or
     FSR's light lies outside the interval the two frames span at x (by 0.1 to 0.25).
  5. **FSR's light differs from the place's** at the 4 x 4 scale (|ln| 0.05 to 0.15).
  6. **Depth.** The still content found in (1) is not nearer than x's own surface: ln of the two dilated depths
     (reversed) under 0.15, none from 0.3.

  The relight is FSR's colour times exp(place light - FSR's light) at 4 x 4, the place light being the mean of both real
  frames'. HUD-layer pixels are left alone.
- Images: 4.9 MiB tiled. With `FSR_PXBAND=1` they lie in `pxl_mean`'s memory, which nothing reads between `pxl_apply` and
  the next list's `pxl_mean` (`sequence.py`'s `PLACE_IN_PXL`; the barrier plan and listlint take an alias as its host).
  They get images of their own when a capture stage reads `pxl_mean` (`pxlmean`, `pxl`, `FSR_CAP`'s default `all`).
  Without the alias int19m did not fit (224.3 MiB against 220).

### Measured in the frame generation lab

The lab's skip-frame scenes from run 95's `FSR_SEQ=tri` captures, with a real truth (frame k between k-1 and k+1; the
motion is twice a console frame's). The synthetic scenes have an exact mid frame. Measures: mean of the largest channel's
error (full) and the same on 8 x 8 block means (low-pass, the light), against int17's picture. int18 is int17 plus
`FSR_OVCLEAN`, which changes no picture without LPZ's box.

- **Tuned on:** tri-d01, tri-d03, tri-foot1, foot-h61, chase-car-60-s0, chase-truck-60-sx.
- **Held out:** tri-d02, the other on-foot scenes, the other chase scenes, night-car-* and n93-*.
- **The depth gate (6)** was added after the held-out foot-nf36 got 16% worse without it. Its bounds come from the tuning
  scenes: below the vehicles ln(ds / dx) is -1.5 to +0.13 at the 90th percentile, on foot 0.38 and more at the 10th. So
  nf36 and d43 no longer count as held out for it.
- **The ceiling:** relighting every pixel of the box below the vehicle takes the low-pass error 9.19 / 7.88 / 22.50 to
  6.27 / 5.95 / 14.09 (d01 / d02 / d03; -32 / -25 / -38%). The target of a third is out of reach for d02 by any relight
  of this kind.

Below the vehicle (`below`, the box under the bumper to the screen's bottom) and the whole frame:

| scene | int17 below (full / low-pass) | int19 below | change | int19 whole frame (full / low-pass) |
|---|---|---|---|---|
| tri-d01 (tuned) | 10.36 / 9.19 | 8.67 / 7.28 | -16.3 / -20.8% | -1.6 / -2.4% |
| tri-d02 (held out) | 9.85 / 7.88 | 8.33 / 6.19 | -15.4 / -21.4% | -2.0 / -3.1% |
| tri-d03 (tuned) | 24.77 / 22.50 | 18.15 / 15.29 | -26.7 / -32.0% | -16.7 / -18.7% |
| tri-d01 in PQ | 9.68 / 8.61 | 8.02 / 6.76 | -17.1 / -21.5% | -1.6 / -2.5% |
| tri-d02 in PQ | 7.35 / 5.42 | 6.81 / 4.86 | -7.4 / -10.3% | -0.9 / -1.6% |
| tri-d03 in PQ | 11.65 / 10.58 | 10.00 / 8.91 | -14.2 / -15.8% | -10.0 / -11.1% |

"In PQ": the same frames through the lab's `synth.to_pq` (the SDR white at 203 cd/m2), scored in 10-bit codes / 4.
No HDR drive with a truth exists; the game's own HDR grade is brighter in the highlights. The rule's thresholds are ln
ratios of stored codes, which PQ compresses, so it acts less there. In the two n93 HDR scenes, with the depth gate off,
it fires on 0.09 to 0.17% of the pixels against 0.58% in their SDR versions.

**On foot** (all eight scenes, int19 against int17): at most 0.01% of the pixels change (tri-foot1 426 pixels,
foot-pole61's character -0.1%), every region within 0.0%. Without the depth gate (k1, the same kernel otherwise):

| scene | whole frame | silband | onlyone |
|---|---|---|---|
| tri-foot1 (tuned) | +0.3% | | |
| foot-h61 (tuned) | +0.2% | +0.6% | +2.2% |
| foot-nf36 (held out) | +16.2% | +24.7% | +36.4% |
| foot-d43 (held out) | +2.2% | +10.0% | +22.8% |
| foot-h20 (held out) | +0.7% | +3.5% | +39.4% |

In nf36 it fired in the gaps of a near still fence, where the background moves behind it. The background's 16 x 16 light
is a moving texture's that happens to stay the same, and FSR's error there is small-scale, so a low-frequency relight
makes it worse. Every such case has the still content nearer than the pixel. Below a followed vehicle the road on screen
is nearer than the vehicle or as near.

**Synthetic chase scenes** (errors of 0.05 to 0.4 codes; int17 leaves little to gain):
- **Tuned.** chase-car-60-s0: whole -1.2%, vehicle -2.0%. chase-truck-60-sx: -0.3%.
- **Held out, better.** chase-car-140-s6: whole -5.6%, vehicle -23%, shadow -3.5%. chase-bike-140-s0: whole -3.9%,
  shadow -7.6%, but `onlyone` +33% (0.030 -> 0.040).
- **Held out, worse.** chase-boat-diag-s6: shadow +1.1%, `onlyone` +120% (0.26 -> 0.57). chase-car-diag-sx: shadow
  +1.6%, `onlyone` +45% (0.23 -> 0.34).
- **Held out, unchanged.** chase-car-t36, chase-truck-tv30, night-car-60, night-car-140.

**The n93 night scenes** are unchanged by int19. Their road is one flat layer behind the car (ln(ds / dx) = 0.92
everywhere, the value the on-foot scenes have), so the depth gate keeps the rule off. Without it the glow got 2 to 7%
better (n93-night3: glow -6.6%, shadow -3.7%). The real drives' depth is not like that.

### Tried and dropped

- **Photometric gates alone.** The light standing still here; the interval clamp (FSR's light into the span of the two
  frames' light, no stillness test); same-surface tests along the vector. Little gain, or a high cost on foot.
- **A scale test.** FSR's 4 x 4 light error required at 16 x 16 in the same direction: kept 69% of nf36's gain and 95% of
  its loss.
- **The 4 x 4 light still between the frames.** The good and bad pixels' distributions overlap: medians 0.30 / 0.23 on
  d01, 0.03 / 0.34 on nf36.
- **Loosening the gates.** Every gate blocks relatively more loss than gain: together they keep 57 to 67% of the ceiling's
  gain at 21 to 55% of its loss.
- **The HUD layer in `pxl_place_mean`.** A 4K read for every pixel; the kept coverage (half size, R8) is used instead.

### What is left (crops in `out/keep/run95/place/`, not in the repository: int17 | int19 | truth | green better, red worse)

- **The copies in FSR's texture stay.** tri-d03: a dark copy of the bumper's lower edge and the hitch on the road. The
  shadow's light is right around them.
- **Two red seams.** A thin one at the lower edge of the shadow band, and the lane dash's edge where it enters the shadow.
- **Not reached.** Pixels whose still content lies more than four half vectors away, and a vehicle that slides on screen
  faster than 0.15 of the road (the zone's test fails).
- **A turn.** chase-car-t36 is unchanged.

### Cost (estimated, not measured)

- **`pxl_place_mean_hud`** (64 VGPRs, 16 waves): per display pixel three frame texels, one dilated vector and one kept
  coverage texel, about 115 MB a list. `pxl_mean_rgb_ov` and `light_ov` read both 4K frames (66 MB) in 0.18 to 0.22 ms
  (run 95), 300 to 370 GB/s, so about 0.31 to 0.38 ms.
- **`pxl_place_hud`** (48 VGPRs, 16 waves): every pixel two field texels and up to four dilated vectors along its motion,
  24 to 60 MB, about 0.1 to 0.15 ms. In the zone it adds about 30 fetches from the block images (5 MiB), the mask, two
  depths, the HUD layer and the output.
- **Together** about 0.4 to 0.55 ms a list, 6 to 8% of int18's 6.8 ms standing. `FSR_PROF=1` would measure it; no such
  build is made.

### Builds (out/; int20p ran in run 96, below)

Each is int18's defines plus `FSR_PLACE=1`. The first log line names it (`main.c`, behind `FSR_SEQ_PLACE`). int18's
defines alone give int18's ELF again (`out/lpz_framegen_fsrtest_int18r.elf`, d862d6cfabc7).

| ELF (`out/lpz_framegen_fsrtest_*.elf`) | `FSR_CAP` | sha256 (first 12) | list words | images | listlint |
|---|---|---|---|---|---|
| int19 | pair | 92a23f909aaa | 2538 | 202.3 MiB, sequence 208 MiB | ok, 20 faults caught |
| int19m | pair,gfield,disocc,interp, `FSR_WIN=768x176 FSR_WINY=1120` | 2ddc54d9ae99 | 3498 | 219.5 MiB, sequence 222 MiB | ok, 20 faults caught |

int19m's captures judge FSR's stages below the vehicle, not the place passes: no capture stage holds `place4`,
`place16` or the picture after `pxl_place`. Scripts: `out/keep/run95/build19.sh`, `build19m.sh`, `build18r.sh`.

### Checked after the build

- **The committed tree gives the same ELFs.** int18 d862d6cfabc7, the normal build f5df9d5217e7, int19 92a23f909aaa,
  int19m 2ddc54d9ae99; listlint ok on each.
- **The kernels the console runs equal the ones the lab scored.** int19 runs `pxl_place_mean_hud` and `pxl_place_hud`;
  the lab scores the non-HUD pair, its scenes having no HUD layer. The lab's `bin/lab placecheck` (lavapipe, int19's
  kernel folder) runs on int17's picture of chase-car-140-s6, tri-d01 and tri-d03 (int18 makes the same picture):
  - the non-HUD pair reproduces the preset int19 bit for bit;
  - the HUD pair with an empty layer and coverage gives the same output and block images;
  - a HUD-layer rectangle leaves its pixels untouched and nothing else changes;
  - a kept-coverage rectangle makes its blocks invalid and no other 4 x 4 block changes.
- **`check-fg.py --selftest` and `check-ovclean.py --selftest` pass.** `check-fg.py` names `FSR_PLACE` in its log. It
  cannot judge an int19m capture as built: with `FSR_PREVZ=6` and the stage `disocc` it asks for `FSR_CAP=prevz`, the
  kept images (12 MiB), which do not fit beside this window. int18m's current capture plan has the same limit. The
  captures are for the branch map of `out/keep/run95/analysis/`, as int18m's were.
- **Near LPZ's box.** With `FSR_OVCLEAN=1`, `pxl_place_mean_hud` leaves the box's marked pixels out of the light instead
  of reading the clean saves. So `check-ovclean.py`'s "every pass equal to a run without the box" does not extend to the
  place passes: blocks under the box are invalid, and the rule does not act where its light reads them.

### How far this goes

- **The target of a third is met on tri-d03 only** (-32%). tri-d01 and tri-d02 are at -21%, and relighting every pixel of
  d02's box would give only -25%.
- **The synthetic chase scenes:** their shadow regions are not clearly lower, and `onlyone` is worse on three held-out
  ones (at errors under 0.6 codes).
- **One vehicle.** The three drives with a real truth show the same pickup (the same plate), by night and by day. The
  synthetic chase scenes have car, truck, motorbike and hull, but almost no error left below them.
- **The held-out evidence is thinner than the table's labels.**
  - Thresholds (1) to (5) were set before tri-d02 was looked at, and d02 scores the same with and without the depth gate,
    so its -21.4% is held out for them.
  - The gate's bounds were chosen with every on-foot scene's and d02's depth ratios on screen.
- **On foot the rule does not act.** A character's shadow on the ground is not handled in any lab scene.
- **The n93 night scenes:** the gate cost their 2 to 7% glow gain, because their road is a flat layer.
- **HDR** is judged only on the PQ versions of SDR frames.
- **The cost** of 0.4 to 0.55 ms adds to a list that already costs frames in turns (run 88: 35.6 ms a frame turning
  with the list on, 33.4 without).

### In HDR (int19h, 841d34d)

In HDR the display buffers hold PQ codes, which compress light ratios to about 0.4 of what the SDR frames' sRGB codes
show, so int19's thresholds (ln ratios of stored codes, tuned on SDR) acted far less: below the vehicle -21.5 / -10.3 /
-15.8% (d01 / d02 / d03 in PQ) against -21 / -21 / -32% in SDR. Both place kernels now bind LPZ's UI buffer (`mklsfg.py`'s
-11, as `menu_glass` does) and read word 2, which `ui_build` sets from `g_hdr` (the injector's "display format 24") and
`ui_push` writes when the lists are published. With the word set, `pxl_place_mean` decodes each pixel's luma of the
stored codes from PQ, divides it by the SDR white of 203 cd/m2 and encodes it as sRGB (the inverse of the lab's
`synth.to_pq`), and `pxl_place` relights the pixel channel by channel in those codes and encodes it back to PQ, with no
clamp at the SDR white. With the word clear both kernels are int19's operation for operation: the lab's `placecheck` finds
the output and both block images equal to int19's bit for bit on PQ frames, and the HUD pair as before.

The lab's PQ versions of the drives (`bin/lab convert pq [--white W]`: the SDR frames through `synth.to_pq` with the SDR
white at W cd/m2), int17 -> int19h, 8 x 8 low-pass error below the vehicle (full error in brackets):

| scene | white 100 | white 203 | white 400 | int19 in PQ (203) | SDR (int19 = int19h) |
|---|---|---|---|---|---|
| tri-d01 (tuned) | -29.8% (-23.0%) | -31.8% (-24.7%) | -32.4% (-25.4%) | -21.5% | -20.8% |
| tri-d02 (held out) | -15.8% (-11.2%) | -15.7% (-11.0%) | -15.2% (-10.8%) | -10.3% | -21.4% |
| tri-d03 (tuned) | -33.4% (-28.2%) | -32.7% (-27.7%) | -31.9% (-27.0%) | -15.8% | -32.0% |

- The SDR white of the game's own HDR grade is not known: the gain hardly depends on it between 100 and 400 cd/m2.
- d02 held out gains half of what SDR gains; the others reach SDR's figures.
- **On foot** (tri-foot1, h61, nf36, d43, h20, sh61, walk, pole61 in PQ; 100, 203 and 400 where made): every region within
  0.0%, at most 1004 pixels changed (pole61).
- **The synthetic chase and night scenes in PQ**: whole frame -0.5 to -4.1% (chase-car-140-s6 -4.1%, as -5.6% in SDR),
  t36, tv30 and the night cars unchanged; n93 night1 / night3 (`-hdr` and PQ) unchanged (the depth gate, as in SDR).
- Crops: `out/keep/run95/place-hdr/` (not in the repository).
- Builds: int19h (int19 + this; sha256 1a6420edef2e, 2538 list words, listlint ok); int18 and the normal build rebuilt
  with it unchanged (d862d6cfabc7, f5df9d5217e7).

### Cost on the console (run 96, int20p, HDR, on foot, night at the deck house)

int20p = int18's defines + `FSR_PXSPLIT=1 FSR_HUDCOARSE=1 FSR_PLACE=1 FSR_PROF=1` (int19's kernels, before int19h;
ab9369719b30, 3070 list words). Armed at t=88 (the game sat at "controller disconnected" until a button was pressed), no
failed check, every list in play with a fresh copy. `FSR_PROF=1`, about 220 lists a profile:

| | list (mean / max) | `pxl_place_mean_hud` | `pxl_place_hud` | `fi_interpolate_*_hc` |
|---|---|---|---|---|
| standing | 7.10 / 7.48 ms | 0.62 ms (max 1.01) | 0.40 ms (max 0.79) | 1.64 ms |
| turning (`right_x=1`) | 8.28 / 9.11 ms | 0.61 ms | 0.39 ms | 1.90 ms |

So the two passes cost about 1.0 ms a list, twice the estimate, on foot, where the depth gate keeps the rule from acting.
The game ran 33.4 to 36.9 ms a frame there (23 to 85% late); run 95's perf1p at the same place by day: 6.35 / 7.20 ms.

## The place passes captured (FSR_CAP=placemean,place; int20, int20m)

2026-12-04, PC only. Until now no capture held `place4`, `place16` or the picture before and after `pxl_place`, so a
console capture could not show that the console computes what the PC computes for `FSR_PLACE=1`'s two passes. The rule
acts only below a followed vehicle, so these captures are for the owner's drives, with the window below the vehicle.

### The stages

- **`placemean`** is `pxl_place_mean`, **`place`** is `pxl_place` (`tools/fsr/fgcap.py`, `PLACEMEAN_STAGE`,
  `PLACE_STAGE`). The picture they read in the frame is gone by the capture section, so the section computes it again, as
  it does for `interp` and `pxl`: the game field's pyramid and `fi_interpolate` again, then `pxl_mean` (only when `place4`
  and `place16` lie in its memory, which `pxl_place_mean` has overwritten), `pxl_apply` and `pxl_band`, then a copy of that
  picture (`placein`), `pxl_place_mean` (copies of `place4`: the window's 4 x 4 blocks and one more around them;
  `place16`: whole, 0.25 MiB), `pxl_place` and a copy of its picture (`placeout`). The capture frame's generated frame then
  stays without inpainting, as with `interp`.
- **Rules** (`check-fg.py`): `place4` and `place16` by "block": the three ln of block means (16-bit floats) within two
  16-bit steps and the flag w equal, in 99% of the compared blocks (log() is the GPU's on the console and llvmpipe's on the
  PC, the console truncates float-to-half, lavapipe rounds); `placeout` by "unorm". A block counts only when every pixel of
  it and its dilated vector are in the capture, a pixel of `placeout` only when every read is (`place_determined`: the
  field, mask and depth at its texel, the dilated vectors and depths of the walk along the half vector, up to four half
  vectors towards the vehicle, and the block light at the five points it reads). The check prints how many compared pixels
  the rule changed against `placein`, on both sides: none means only its early returns were compared.
- **HUD.** Both are judged with the kernels without the HUD layer (the console runs `pxl_place_mean_hud`, `pxl_place_hud`).
  They compute the same where the window holds no HUD and none of LPZ's boxes. A HUD element in the window would show as
  failed blocks (its coverage is left out of the light on the console) and, where the rule fires on it, failed pixels.
- **Bindings.** The check asserts that every binding of the two passes is an item of its stage: a binding added to
  `pxl_place.comp` later (an HDR flag, say) fails the check loudly instead of being read as zeros. The capture section
  re-dispatches the recorded passes with their own bindings, so such a change needs only a rebuild there.
- Without `placemean` or `place` in `FSR_CAP` the lists are what they were: int18, int19, int19m and int20p rebuild byte
  for byte (below). With `pxl` or `pxlmean` in `FSR_CAP`, `place4` and `place16` get images of their own, as before.

### Order and barriers in pxl_mean's memory (FSR_PXSPLIT=1)

int20m's list h0, passes that touch pxl_mean's memory (barrier.py's access model, `out/keep/capbar.py`):

| pass | kernel | pxl_mean's memory | barrier after |
|---|---|---|---|
| 82 | `pxl_mean_rgb_ov` | write | lean |
| 83, 84 | `pxl_apply_rgb_hud_ov`, `pxl_band_hud_ov` | read | lean, lean |
| 85 | `pxl_place_mean_hud` | write (`place4`, `place16`) | lean |
| 86 | `pxl_place_hud` | read | lean |
| 104 (capture) | `pxl_mean_rgb_ov` | write | full |
| 105, 106 (capture) | `pxl_apply_rgb_hud_ov`, `pxl_band_hud_ov` | read | full |
| 108 (capture) | `pxl_place_mean_hud` | write | full |
| 109, 110 (capture) | boxcopy of `place4`, `place16` | read | full |
| 111 (capture) | `pxl_place_hud` | read | full |

Every pair of these with a write has a barrier between (0 pairs without), the frame's `pxl_place` and the capture's
`pxl_mean` included; listlint's replay of the list with its capture section is clean. `place4` lies at pxl_mean's base
(0x96c0000 in int20m: 960 x 540 tiled RGBA16F, 72 blocks of 64 KiB), `place16` 0x480000 behind it (240 x 135, 6 blocks),
inside its 8640 KiB. Both bases are on 64 KiB, as `IMG` places every image (sizes in 64 KiB from a 2 MiB-aligned area,
the block of `SW_64KB_R_X`); sequence.py asserts it since this change.

### The window

The test build's images may take 220 MiB (a 256 MiB cut). int20's chain takes 202.3 MiB and `pair` 1.9, which leaves
15.8 MiB for these stages. With `interp` the capture at 768 x 288 needs 23.9 MiB instead of 14.1, and `pxl` or `pxlmean`
need pxl_mean whole (7.9 MiB): neither fits beside a window of useful height, so int20m captures `pair,placemean,place` only. The rule's walk reads up to four
half vectors above the pixel, so the window's height decides what can be judged. The tallest window reaching the screen
bottom per width, and on run 62's six SDR drive captures (int20's chain without the HUD layer, `out/keep/winchoice.py`)
the pixels the rule changes that the window determines:

| render window (top row) | display window | drive-1 | drive-2 | drive-3 | drive-4 | drive-5 | drive-6 | sum |
|---|---|---|---|---|---|---|---|---|
| 768 x 320 (976) | 1280 x 544 at 1280, 1616 | 111824 | 107856 | 55993 | 86256 | 103855 | 60253 | 526037 |
| **704 x 344 (952)** | **1184 x 576 at 1328, 1584** | 107102 | 102003 | **56526** | 123849 | 101199 | 62381 | **553060** |
| 640 x 384 (912) | 1088 x 640 at 1376, 1520 | 102419 | 95121 | 51457 | 125501 | 96842 | 60227 | 531567 |
| 576 x 424 (872) | 960 x 720 at 1440, 1440 | 94809 | 89176 | 45310 | 113943 | 91531 | 55033 | 489801 |
| 512 x 464 (832) | 864 x 784 at 1488, 1376 | 84636 | 78929 | 39710 | 98775 | 83080 | 47608 | 432738 |

704 x 344 has the largest sum and the best worst case (drive-3). It holds 64 to 91% of all the pixels the rule changes in
these frames (142919 / 160475 / 75744 / 196579 / 111428 / 75406), and determines 90 to 99.7% of those it holds. A capture of `place`
alone (no previous and current frame) would fit 704 x 528 (top row 768); `placemean` then goes unjudged.

### Builds (out/ of the worktree, not run on the console)

int20 is int18's defines plus `FSR_PXSPLIT=1 FSR_HUDCOARSE=1 FSR_PLACE=1`. Scripts: `out/keep/build20.sh`,
`build18x.sh`.

| ELF (`out/lpz_framegen_fsrtest_*.elf`) | `FSR_CAP` | sha256 (first 12) | list words | images | listlint |
|---|---|---|---|---|---|
| int20 | pair | 351eb084f49c | 2606 | 204.2 MiB (captures 1.9), sequence 208 MiB | ok, 20 faults caught |
| int20m | pair,placemean,place, `FSR_WIN=704x344 FSR_WINY=952` | f85c868ddbd6 | 3566 | 220.0 MiB (captures 17.6), sequence 222 MiB | ok, 20 faults caught |
| int20p | int20 + `FSR_PROF=1` | ab9369719b30 | 3070 | as int20 | ok, 20 faults caught |

From the committed tree (c0d919b) int18 (`FSR_CAP=pair`) gives d862d6cfabc7, int19 92a23f909aaa, int19m 2ddc54d9ae99 and
the normal build f5df9d5217e7 again, listlint ok on each. int20m's list 0 equals int20's packet for packet up to pass 95,
the first of the capture section (listlint `--diff`).

### On the PC

- **Self-tests** (`check-fg.py --selftest`, the synthetic scene): `FG_PLACE=1` in SDR and `--hdr`, with
  `FG_PXLIGHT=1 FG_PXBAND=1 FG_PXSPLIT=1` too, and without them: the clean capture passes every stage and each fault fails
  its own stage. Its scene has no followed vehicle, so there the rule changes no pixel.
- **Run 62's drives through int20m's manifest** (`check-fg.py --selftest <capture> fsrtest_in3_manifest.json
  fsrtest_int20m_manifest.json`, a capture written as the injector writes one, the console's float-to-half truncation
  simulated):

| capture | place4 / place16 compared, rule | placeout compared | equal | the rule changed |
|---|---|---|---|---|
| drive-4 | 40608 / 2244, 100% / 100% | 575642 | 100% | 123243 |
| drive-4, `--hdr` | 40608 / 2244, 100% / 100% | 575484 | 100% | 141093 |
| drive-1 | 40608 / 2244, 100% / 100% | 623318 | 100% | 107076 |
| drive-3 | 40608 / 2244, 100% / 100% | 600426 | 100% | 56079 |

  Faults on drive-4, one a run: 3% of `pxl_place`'s pixels three codes off fails `place` only (97.03% equal, also in
  HDR); 5% of `place4`'s texels three 16-bit steps off fails `placemean` only (rule 96.55%); the flag of 3% of `place16`'s
  texels flipped fails `placemean` only (rule 96.70%). `place` stays ok under a `placemean` fault: each stage is judged
  on the console's own inputs.
- Not shown: anything on the console; the HUD layer inside the window while driving (the kernels without it are judged).
- **After the merge with int19h's HDR kernels** (dfaf2a5): the place kernels bind LPZ's UI buffer, which `check-fg.py`
  takes as held (fichain sets word 2 by `--hdr`, as `g_hdr` does on the console). int20 865ada9655dc (2606 list words) and
  int20m 79f0ddfc6298 (3566, 220.0 MiB) rebuilt from it, listlint ok. drive-4 `--hdr` through int20m's manifest: `place4`
  and `place16` by the rule 100% (40608 / 2244), `placeout` 100% equal on 574499 pixels; the `placemean`, `placeflag` and
  `place` faults fail their own stage. The selftest's `ofodd` fault fails no stage with this capture plan (no `flow`
  stage is captured), so the selftest as a whole reports it.

## Another cheaper list (FSR_PERF2=1)

int20p's profile (run 96: int18 with `FSR_PXSPLIT=1 FSR_HUDCOARSE=1 FSR_PLACE=1`, ms a list standing / turning) puts the
optical flow's search at 0.53 (level 1) and 0.13 (level 2), the mask at 0.41 / 0.54, `fi_reconstruct_previous_depth` at
0.14 / 0.17 and `hud_coarse` at 0.16. `FSR_PERF2=1` changes those four passes and leaves every value they write as it
was, bit for bit, as `FSR_PXSPLIT` and `FSR_HUDCOARSE` do: the same arithmetic on fewer instructions or fewer waits. It
swaps kernels only (`sequence.py`'s `OF_SEARCH`, `perf2_kernel`, `hud_coarse_pass`): the passes, their bindings,
constants and barriers are the same, so a list has the same words as without it (perf1 and perf2: 2528). `fichain.py`
stays with the stock kernels, so `check-fg.py` judges a capture of these builds with them. Not in int18 or perf1;
without it every build is byte for byte what it was.

### The search on the masked SAD instruction (`ffx-msad.patch`, `of_compute_optical_flow_advanced_v5_msad`)

glslang has no `msad4`, so FSR's search sums the absolute differences of its 8 x 8 block's bytes one by one: each thread
computes 16 QSads a block (four windows of four bytes against one pixel word) for four blocks, about 56 instructions a
QSad. RADV has the hardware's masked QSad: Mesa folds the open-coded masked SAD of vkd3d-proton's DXIL translation
(`nir_opt_algebraic`'s `vkd3d_proton_msad`: the absolute difference of each byte, left out where the reference byte is
0) into `msad_4x8`, and `nir_opt_mqsad` folds four of them over windows shifted by 0, 8, 16 and 24 bits into one
`v_mqsad_u32_u8`. The patch writes the search's sums that way. FSR's own `msad4` path makes every luma at least 1 so
the mask never acts, which changes the sums; here the plain sum is kept: where a pixel word of the block has a zero
byte, the masked sum leaves `|0 - src| = src` out there, and `SadCorrection` adds it back as `255 * (zero bytes) -
msad(z, src)`, with z 0xff at those bytes. All integers, so the sums, the minimum and the stored vectors are the stock
kernel's. The block's pixel words are the same for every thread, so a group runs the correction branch everywhere or
nowhere; in the lab's 12 scenes 111 of 2074620 blocks have a zero byte (night scenes included), so in play it runs
almost never.

The console kernel (RADV 25.2.8): 32 `v_mqsad_u32_u8`, 16 on the main path (S0 the 64-bit window from `searchBuffer`, S1
the block's pixel word from one `ds_read_b128` of `pixels`, S2 the accumulator) and 16 in the correction branch (S1 the
zero mask in an SGPR, the group's words being uniform). The compiler unrolls differently: the stock kernel unrolls the
loop over the four blocks and keeps the eight-row loop, the msad kernel keeps the block loop and unrolls the rows.
ACO's own estimate (`kstats.py`) assumes every loop runs 8 times and every uniform branch half the time, so it rates the
msad kernel slower (latency 32359 against 13070); with the real trip counts (four blocks, eight rows, the search buffer
loaded in 2.5 rounds a wave, `v_mqsad_u32_u8` a quarter-rate instruction as in ACO's table) a wave's work is:

| kernel | VGPRs | waves a SIMD | code bytes | VALU cycles a wave | LDS ops | VMEM |
|---|---|---|---|---|---|---|
| `of_compute_optical_flow_advanced_v5` (int18) | 64 | 16 | 8176 | 5201 | 142 | 58 |
| `..._msad`, no zero byte in the block | 80 | 12 | 4376 | 1356 | 126 | 58 |
| `..._msad`, a zero byte in every word | 80 | 12 | 4376 | 2124 | 126 | 58 |

(VALU cycles: issue cycles of a wave32, quarter-rate instructions 4. The counts come from the listings with the blocks
weighted by those trip counts; the barriers and the reductions are the same in both.)

### The distortion field as the constant it is (`ffx-nodist.patch`, `*_nd`)

FSR samples `r_input_distortion_field` (a lens-distortion offset in UV) before it loads depth or vectors: once a texel in
`fi_reconstruct_previous_depth`, and in the mask once for each of `ComputeDepthClip`'s eight depth taps, each load waiting
for its sample. LPZ binds its black image there (`distortion_field=NULL`; only ever read: as this texture and as the
scene change result, which the search and scale passes only load), so every sample is 0 and the offset
`FfxInt32x2(0 * RenderSize())` is (0, 0). `FFX_FRAMEINTERPOLATION_NO_DISTORTION_FIELD` returns that 0 without the
sample; the texture stays declared, so the bindings and the descriptor tables are unchanged. That the console's black
image reads 0 is what every console capture of `recon` and `disocc` shows already: those stages run the PC's kernels with
a zero image there and equal the console's. `fi_game_motion_vector_field` samples the field too and keeps its sample: its
output depends on the order in which its atomics land (a texel's secondary loop stops at the fourth primary entry an
atomic returns to it), so no comparison could tell a change of the kernel from a change of that order.

| kernel | VGPRs | code bytes | VMEM | instructions | ACO latency |
|---|---|---|---|---|---|
| `fi_reconstruct_previous_depth` | 16 | 480 | 7 | 88 | 1255 |
| `fi_reconstruct_previous_depth_nd` | 16 | 432 | 6 | 79 | 861 |
| `fi_disocclusion_mask_atlas_dm_sil_still_lightz_prevzk` (int18) | 48 | 6284 | 31 | 1291 | 16255 |
| `..._nd` | 48 | 5692 | 23 | 1163 | 14209 |

### hud_coarse's fetches in batches (`hud_coarse_batch`, `HC_BATCH`)

`hud_coarse` reads its cell's range of the HUD layer (129 x 9 texels a group of 64 threads, 19 rounds) and of the kept
coverage (65 x 5, 6 rounds) in two loops, each round a fetch and its wait before the comparison: 25 round trips to
memory a wave. With `HC_BATCH` the loops are unrolled (`GL_EXT_control_flow_attributes`) and each batch of 10, 9 and 6
fetches is issued before its first comparison: 3 waits. The same fetches through the same descriptors and the same
comparisons; a position past a span fetches the thread's first position again and adds nothing to the bits (an OR). 64
VGPRs either way (16 waves a SIMD), 788 -> 6348 code bytes. The pass reads the 33 MB layer once, about 0.08 ms at the
memory's rate, so that is its floor.

### The proof (`tools/fsr/check-same.py`, lavapipe)

- msad: lavapipe's waves are 8 or 16 lanes and the search reduces across 32, so `build.py` builds test kernels of both
  (`*_ldsr`, `*_msad_ldsr`, `FFX_OPTICALFLOW_TEST_LDS_REDUCE`) whose block sum and minimum go through LDS (an integer sum
  or minimum is the same in any order); the console's kernels are the same source without it. Both run on every level
  of 10 synthetic luma pictures (texture, dark with a zero byte in every block from level 2 down, binary 0 / 255,
  speckle, all zero; 1920 x 1080 and 1000 x 604), 18 runs with the hints of the chain's own levels or random ones, and of 12 lab scenes
  (run 62's drives 2, 4 and 6, run 69's sky-r2, water-1 and railing-1, run 52's strafe, run 93's night scenes in SDR and
  HDR, chase-car-140-s6, foot-nf36) with fichain's luma and hints: 210 level runs, 2578755 blocks, 371366 with a zero
  byte, every stored vector equal; the stock test kernel equals `check-of.py`'s model on every block it dispatches.
  Four controls (the correction's full byte 254, the correction left out, the second word's correction on the first
  word's window, the zero mask 0xfe) are each caught. What lavapipe cannot show: that `v_mqsad_u32_u8` masks the operand
  NIR's `msad_4x8` masks. The main path runs in every block, so any `FSR_SEQ=of` capture of the build (`check-of.py`)
  tests the instruction's sums; the correction branch only where the current frame's level has a zero luma byte, which
  `check-of.py` counts for a capture of an `FSR_PERF2` build (it says so where there is none: capture a dark scene).
- nodist: `fi_reconstruct_previous_depth`, the mask and its console (atlas) variant against their `_nd` kernels on int18's
  chain of 39 scenes (run 38's six `in` captures, run 52's ten, run 62's six drives, run 69's nine, eight synthetic chase
  scenes): every output equal. The control (the field at (1/255, 0) in place of the black image) makes both kernels differ.
- hcbatch: 10 cases (the layer and the kept coverage made to find a wrong bit at 3840 x 2160, 1920 x 1080, 1000 x 604
  and 1928 x 1090, none and everywhere), the output buffer filled with a pattern first: every word equal (46961 words,
  212303 cells with bit 0, 185719 with bit 1). Three controls (the layer's last nine texels of a span left out, the kept
  coverage's threshold at 0.75, the coverage's span 64 texels a row) are each caught.

### What it should save (estimates from the kernels, not measured)

- The search: level 1 and 2 take 0.66 ms (int20p) and their VALU work falls to a quarter; LDS, barriers and the loads
  stay. Perhaps 0.3 to 0.45 ms. The full flow (`FSR_OF=full`, level 0's search about 2 ms in c7c's profile) would gain
  the same share there; whether that makes the full flow affordable is a picture question (lite differs from full in
  0.004 to 0.4% of the pixels).
- The mask: 8 dependent fetches fewer a texel, perhaps 0.05 to 0.15 ms of its 0.41 / 0.54. `fi_reconstruct_previous_depth`:
  one, perhaps 0.02 to 0.05 of 0.14 / 0.17.
- `hud_coarse`: from latency-bound towards its 0.08 ms floor, perhaps 0.05 to 0.08 of its 0.16.
- Together perhaps 0.4 to 0.7 ms a list.

### Looked at, not changed

- `fi_interpolate` (1.64 / 1.90 ms): its largest part is the optical flow's colour and its mix into the game vectors'
  one. The weight of that mix is computed from the same colours (a similarity through `NormalizedDot3`), so it is not
  known before they are fetched, and where it saturates is not provably exact (the normalised dot product can round
  past 1). Not taken. Its HUD tests are `FSR_HUDCOARSE`'s already.
- `fi_game_motion_vector_field` (0.50 / 0.83): its result depends on the order of its atomics (above), so no change to it
  can be proven equal on lavapipe.
- The clears: `vg_clear` writes at about 530 GB/s by the profile's clocks, at the memory's rate.
- `light_ov`, `pxl_mean_rgb_ov`: each reads both frames once near the memory's rate ("A cheaper list", above).
- The scale passes and the upper levels' searches: tens of microseconds each, mostly the dispatch and its barrier.

### Builds (out/; of2 and int21mp ran in run 96, below)

int18's defines with `FSR_PXSPLIT=1 FSR_HUDCOARSE=1` (perf1) and the ones named, `FSR_CAP=pair` unless another is named.
Each passed listlint and its selftest (20 faults caught), 208 MiB in a 256 MiB cut. int18's defines alone gave int18's
ELF again (d862d6cfabc7), and the normal build stayed f5df9d5217e7.

| ELF (`out/lpz_framegen_fsrtest_*.elf` of the worktree) | defines | sha256 (first 12) | list words |
|---|---|---|---|
| perf1c | perf1, rebuilt: perf1's ELF | f192c6f97774 | 2528 |
| perf2 | perf1 + `FSR_PERF2=1` | 16adae393c8c | 2528 |
| perf2p | perf2 + `FSR_PROF=1` | 16ccb2f46e35 | 2976 |

perf2m (a capture sibling) and of2 (`FSR_SEQ=of` with it) were not built: the agent that made these was stopped by the
machine running out of memory.

On the console: perf2 against perf1 in one session (the first log line names `FSR_PERF2=1`, "GPU our list" standing and
turning); perf2p for the passes' own times (`check-prof.py`); perf2m's captures at a fast turn with `fsr_cap_norebuild`
(`check-fg.py`: `recon` and `disocc` equal, judged with the stock kernels); of2's captures (`check-of.py`: every stage
equal to the model, the full flow with level 0), at least one of a dark picture whose census shows blocks with a zero
luma byte, which is the only test of the correction branch on the hardware.

### On the console (run 96: of2 and int21mp, HDR, by day at the deck house, on foot)

perf2m was not built; of2 (`FSR_SEQ=of FSR_PERF2=1`, the full flow with level 0) and int21mp (int20m with `FSR_PERF2=1
FSR_PROF=1`: `FSR_CAP=pair,placemean,place FSR_WIN=704x344 FSR_WINY=952`) took its place, each in its own session after
a clean close (the launcher killed first, 90 s, only RemoteEye left).

- **of2**: lists of 2871 words, "GPU our list" 2.01 ms mean (1.86 to 2.03), 2.14 to 2.19 at most, for the full flow;
  o1 (the same passes with the stock search, other days) took 3.5 to 3.8. Three captures, `check-of.py` every stage equal
  to the model in every texel: a slow one (5% of the blocks moving), a fast turn (99.4% moving, vectors to 351 px, median
  218) and the pause menu fading in (96.2%, median 5 px). **No zero luma byte in any of them** (luma 2 to 174, in the
  menu 2 to 160): the correction branch did not run on the hardware. Nor would it in HDR: the luma pyramids' level 3 in
  the 27 HDR captures of runs 75, 76, 90 and 93 (drives by day and at night, on foot) never reads below 2 either,
  so 2 is this game's floor in HDR. In SDR a pixel can read 0, and there the branch is proven on lavapipe only.
- **int21mp**: armed at t=36, every list fresh, no failed check. The list ("GPU our list", with the profile's clocks)
  6.49 to 6.57 ms standing. Per pass (`check-prof.py`, against int20p of the same run, which stood at the same deck by
  night, so the scene is not the same):

| ms a list | int20p standing | int21mp standing |
|---|---|---|
| list total (profile) | 7.095 | 6.568 |
| list total turning | 8.284 | 7.819 |
| the search, all levels | 0.76 | 0.31 |
| of that level 1 | 0.53 | 0.19 |
| `hud_coarse` / `_batch` | 0.161 | 0.111 |
| `fi_reconstruct_previous_depth` / `_nd` | 0.144 | 0.155 |
| the mask / `_nd` | 0.409 | 0.446 |

  So the masked SAD instruction does what the estimate said and more (the search 0.45 ms cheaper), `hud_coarse` 0.05;
  the two `_nd` kernels show no gain in these figures (with `FSR_BARRIER=lean` the clocks of a group overlap, and the
  scenes differ: not resolved). The list 0.47 to 0.53 ms cheaper in all. One capture at a fast turn, `check-fg.py
  --hdr`: `placemean` ok (place4 96.0% equal, 99.97% by the rule; place16 97.0% / 100%), `place` ok (636054 pixels,
  99.9992% equal, all within one code; the rule changed 258 of them on the console and the same 258 on the PC).

## The licence plate (FSR_LIGHTMV=1)

The owner drove int18 in HDR behind the pickup (chase camera) and saw the licence plate flicker in the generated frames.
Measured on the PC (2026-12-04), nothing run on the console. Three parts, of which `FSR_LIGHTMV=1` removes the first:
block light that takes the plate's own content for light that stands still (strong in SDR, in HDR a thin bar at the
plate's edge); the plate's lower rim and the road under it drawn wrong, stock FSR's fault that int17's rules cure on run
62's pairs but that is still in run 90's fast HDR captures of int8 (int18 not captured there); a generated plate a few
per cent softer than both real frames around it (every chain, stock included). FSR_LIGHTMV costs where the road under a
vehicle moves slower than 32 px a frame: a candidate, not a default ("What is left").

### Where and how it was measured

- **The lab's skip-frame drives** `tri-tri-d01..d03` (SDR, and their PQ versions from `bin/lab convert pq`, white 203):
  frames k-1, k, k+1 with k as the truth. Their vehicle is not the owner's pickup: a car whose plate sits in a dark
  recess of the bumper. Three pairings each: F (k-1 and k+1, the plate 2 to 20 px apart, the truth between), A (k-1 ->
  k) and B (k -> k+1). A and B have the console's spacing; with no truth between, their reference is both neighbours
  moved half way along the plate's own measured shift (the plate taken as rigid). The plate's rect by Otsu in a box
  around it; the lab's region `plate` is that rect plus 12 px (written into the three scenes' `regions.npz`).
- **run 62's six console pairs** (`cap-run62-drive-1..6`, SDR, whole frames: the owner's pickup, its plate hanging below
  the chrome bumper right above the road and the shadow), the same reference.
- **The console's HDR captures while the owner drove the pickup** (run 90 int8m, run 75 g4brm, run 76 z1m; their window,
  1920 x 496 display pixels from row 1568, holds the plate): what the console's `fi_interpolate` drew, against the same
  half-way reference. `inpainting_mask` is 0 at every plate, so nothing there is a hole.
- The measures at the plate: its gradient energy against the reference's (sharpness), its mean light, the mean error and
  the pixels more than 8 codes off, the shift that best fits the reference, and the same in a 12-px ring and in a band
  24 px high across its lower edge. The scripts are in `out/keep/run96/plate/scripts/` (not in the repository).

**Position and mean light.** No chain moves the plate. At the console's spacing every generated plate sits within 0.6 px
of the half-way reference: the drives' A and B pairs within 0.05 px (SDR and PQ), run 62's six pairs within 0.56 px, the
fifteen HDR windows within 0.51 px (their reference from a shift search 40 px wide, for the three fastest). Its mean
light there: int17 and FSR_LIGHTMV within 1.2 codes of the reference on run 62's pairs, the console's builds within 1.4
in fourteen HDR windows; off where part 2 acts: run 75's capture 2 -6.7 codes, on drives 1 and 4 stock -2.0 and -2.7, g1
-5.1 and -7.9, int17 without `FSR_STILLFIELD` -3.4 and -10.2. In the F pairs every chain alike is off the truth by what
the game's own motion does between the three frames: d02's plate 1.65 px to the left (horizontally it moved 1.1 px from
k-1 to k and 4.4 px from k to k+1, so k is not half way), d01 and d03 within 0.1 px; the mean light within 2 codes
(int17 -3.2 on d03, the slide's bars; with FSR_LIGHTMV -1.9, stock -1.8). So the flicker is not the plate jumping, nor
the whole plate brightening: it is parts of it (1 to 3 below) changing from frame to frame.

### 1. Light that "stands still" on the plate

`light.comp`'s 16 x 16 block light and `pxl_mean`'s 4 x 4 means are fixed on the screen. A plate that moves a few to
twenty pixels a frame changes the light of the blocks under its edges and letters from frame to frame, as light moving
over a still surface would. Two rules take that for light: `FSR_SLIDE`'s 5-pixel slide and its thresholds of at least
0.35 of the contrast let the light rule paint one frame's pixel along the plate's vertical edges (bars about half the
motion wide), and `pxl_apply`'s step rule, which has no motion gate, blends FSR's two samples by a "step" that is the
letters' own contrast (spots on the letters and the sticker). On the lab's car the light rule without the slide does
nothing at the plate (its pixels equal with and without the whole rule). On the drives (rms of the mean-free luma error
at the plate; F against the truth):

| pairing | int17 | without the slide | without pxl_apply | stock | g1 | int17 + FSR_LIGHTMV |
|---|---|---|---|---|---|---|
| d03 F (19.5 px) | 11.49 | 5.93 | 11.51 | 5.97 | 5.98 | 6.04 |
| d03 A (9.8 px) | 2.33 | 1.49 | 2.02 | 0.90 | 0.95 | 0.95 |
| d02 F | 14.80 | 12.92 | 14.71 | 12.01 | 12.03 | 12.80 |

d03 A in plate pixels more than 8 codes off: int17 108 (58 of them in the ring), without the slide 54, without
`pxl_apply` 62, stock 0, g1 8, with FSR_LIGHTMV 8 (0 in the ring). d02 B: `pxl_apply` changes 154 plate pixels, with
FSR_LIGHTMV none (equal to g1). d01: small everywhere; there `pxl_apply` gains a little in F (pixels over 8 codes 516 ->
486), which FSR_LIGHTMV gives back.

**In the PQ versions the same rules hardly act at the console's spacing**: in A and B int17 differs from stock in 0 to 5
plate pixels by more than two codes (d03-pq A 5, B 0; d02-pq A 0, B 0), in F in 38 (d03-pq) and 624 (d02-pq, mean error
5.83 against stock's 5.48, with FSR_LIGHTMV 5.63). The block light's contrast in PQ codes is smaller, so the relative
thresholds act less. On run 90's HDR captures of the owner's pickup (int8's `fi_interpolate`, which has the slide, on
the console's own inputs, against the same kernel with FSR_LIGHTMV: `check-fg.py`'s interp_variant with
`FSR_VARIANT_DIR`, the console equal to int8's kernel in 100% of the pixels where the two differ) it changes 284 pixels
of the window in capture 7 (a turn, the plate 27 px a frame), all of them in the plate, a bar along its left edge, where
the mean error to the reference falls from 9.2 to 6.5 codes (164 pixels better, 33 worse); 136 in capture 3 (at night,
14 px), 97 of them in the plate along its upper edge, 4.1 -> 0.4 (none worse); 61 in capture 6 and none in capture 1,
none of them near the plate (`h_variant.png`). So in HDR this part is there, but small: a thin bar at the plate's edge
in some generated frames, 1 to 2% of the plate.

### 2. The plate's lower rim and the road under it

On the owner's pickup the plate hangs below the chrome bumper, its lower edge right above the road and the car's shadow,
where the rules for the area below a vehicle act. Stock FSR draws that area wrong: the road coming out from under the
car takes the previous frame's sample, which is the car, and the plate's lower rim is drawn as road. On run 62's six
console pairs (SDR, the plate 2.3 to 7.1 px a frame) the mean error at the plate / in its ring / in the band across its
lower edge:

| drive (plate px a frame) | stock | g1 | g1 + field rules | int17 without FSR_STILLFIELD | int17 | int17 + FSR_LIGHTMV |
|---|---|---|---|---|---|---|
| 4 (6.3) | 12.0 / 54.4 / 79.3 | 18.6 / 56.9 / 90.2 | 4.1 / 51.1 / 72.1 | 16.5 / 5.7 / 24.0 | 3.4 / 4.1 / 4.6 | 3.4 / 4.1 / 4.6 |
| 1 (7.1) | 4.8 / 10.6 / 16.5 | 8.2 / 11.4 / 26.4 | 3.8 / 11.3 / 14.9 | 6.2 / 10.4 / 19.8 | 4.0 / 10.4 / 14.3 | 4.0 / 10.4 / 14.3 |
| 5 (4.9) | 3.2 / 4.2 / 7.7 | 3.2 / 4.8 / 8.5 | 3.2 / 4.8 / 8.5 | 3.3 / 3.9 / 7.1 | 3.3 / 3.9 / 7.1 | 3.3 / 3.9 / 7.1 |
| 2 (4.1) | 2.7 / 7.7 / 8.5 | 2.7 / 6.2 / 6.4 | 2.7 / 6.1 / 6.2 | 2.7 / 6.7 / 7.0 | 2.7 / 6.7 / 7.1 | 2.7 / 6.7 / 7.1 |
| 6 (2.9) | 5.1 / 29.9 / 46.4 | 5.5 / 54.1 / 82.0 | 5.5 / 54.1 / 82.0 | 4.1 / 2.8 / 4.8 | 4.1 / 2.8 / 4.8 | 4.0 / 2.8 / 4.8 |
| 3 (2.3) | 6.7 / 26.9 / 38.9 | 6.7 / 32.8 / 47.5 | 6.7 / 32.4 / 46.8 | 6.4 / 4.3 / 5.5 | 6.3 / 4.3 / 5.4 | 6.3 / 4.3 / 5.4 |

("g1 + field rules" is g1 with `FSR_EDGEFIELD=1 FSR_STILLFIELD=1`.) At these speeds int17's stack cures it: without
`FSR_STILLFIELD` drive 4's plate is 10 codes too dark (its lower part drawn as road, `d62_4.png`); without the light
rule (the column "g1 + field rules") the ring and the lower band of drives 3, 4 and 6 are 7 to 19 times worse, the
sunlit road drawn into the shadow under the plate; without the slide drive 4's ring is 15.4 and drive 6's 4.4. So on the
pickup the slide helps. FSR_LIGHTMV leaves all of it as it is (drives 5 and 6 a little better, where `pxl_apply` had
touched the plate).

**On the console's HDR captures it is not cured everywhere.** There the plate slides 0.3 to 34 px a frame (median 5). In
run 90's captures 6 and 7 (int8, which has `FSR_STILLFIELD`; the plate 18 and 27 px a frame, the road 50 to 100 px below
it 185 and 219, so the vehicle at 0.10 and 0.12 of the road, under the rule's 0.15: the rule applies) the generated
plate's lower edge is stepped, a block of another shade sits below it and its lowest line of text is lost
(`h_console.png`). Runs 75 and 76 (g4br, z1: no `FSR_STILLFIELD`) have it at any speed (run 75 capture 2, the plate 2.8
px a frame, is the worst at a mean error of 9.6), and their fastest capture is clean (run 76 capture 5, 34 px, 0.32 of
the road, 0.55: the car nearer than the road behind it, as in "In a turn: two tries, not taken" above). So it is not
simply the speed. Run 92 looked at run 90's capture 7 ("The owner's own drive captures of run 90 with int12's rule, and
a fragment in a turn"): a fragment of the bumper's corner where FSR's mask keeps both frames and the previous sample is
the bumper; `FSR_PREVZ=6` (int16, in int18) was built for that and removes it on the PC with a stand-in kept image. No
capture of int16 or later holds the plate while driving, so whether int18 still draws the plate's lower edge wrong is
not shown.

### 3. Softer than both real frames

Every chain's generated plate has less detail than both real frames around it. On the console's HDR captures the
gradient energy of the generated plate is 0.90 to 0.94 of the mean of its two neighbours' where nothing else is wrong
(run 90 captures 1 and 3, run 76 capture 3: mean error 0.2 to 0.5 codes; 15 captures: median 0.96); in the drives' F
pairs stock's plate has 0.88 to 0.96 of the truth's. `fi_interpolate` samples both frames bilinearly at a fraction of a
pixel and blends them, and a vector a fraction of a pixel off blurs the blend once more. Shown on the screen at 60 Hz
that is a plate a few per cent sharper and softer in turn, at 30 Hz. The game's own frames differ too (by up to 15%
between k-1 and k on d03), but not every other frame.

### The change: FSR_LIGHTMV=1

Both rules are ramped in with the pixel's own motion: the whole game vector at the pixel, none below 16 display pixels
and fully from 32 (`build.py`'s `LIGHTMV_RAMP`). In `fi_interpolate` (`ffx-lightmv.patch` on top of `ffx-slide.patch`)
the slide and the relative still thresholds are scaled by that weight, so a slow pixel gets the light rule of
`FSR_LIGHTZ` without the slide; in `pxl_apply.comp` (`PXL_MV`) the step rule's weight is multiplied by it and a pixel
below 16 px leaves at once. The road under a followed vehicle's shadow, which the rules are for, moves 50 to 300 pixels
a frame on the drives. Kernels `fi_interpolate*_lightz_slide_mv[_hc]` and `pxl_apply*_mv` (groups `filightzsmv`,
`fihmflightzsmv`, `fihflightzsmv`, `fihflightzsmvc`, `fihmflightzsmvc`, `hcmv`); `fichain.py`'s `lightmv=`, the lab's
flag `lightmv`, `sequence.py`'s `FSR_LIGHTMV=1` (needs `FSR_SLIDE=1`), `check-fg.py` through `record_options`. Without
it every build is byte for byte what it was.

### Scored in the lab

The drives' F pairs against the truth, int17 -> int17 + FSR_LIGHTMV (pixels more than 8 codes off / mean error; the
whole frame by its mean error):

| scene | plate | vehicle | below the vehicle | whole frame |
|---|---|---|---|---|
| tri-tri-d01 | 502 / 2.77 -> 532 / 2.78 | 11221 / 1.67 -> 11176 / 1.66 | 144973 / 10.36 -> same | 4.350 -> 4.334 |
| tri-tri-d01-pq | 249 / 2.27 -> 259 / 2.28 | 20729 / 2.09 -> 20661 / 2.09 | 154973 / 9.68 -> 154963 / 9.68 | 3.410 -> 3.408 |
| tri-tri-d02 (held out) | 3530 / 7.59 -> 3202 / 6.77 | 40940 / 2.72 -> 40037 / 2.67 | 124134 / 9.85 -> 124135 / 9.85 | 3.237 -> 3.228 |
| tri-tri-d02-pq (held out) | 2072 / 4.47 -> 1960 / 4.34 | 52743 / 2.92 -> 51963 / 2.90 | 108104 / 7.35 -> same | 2.626 -> 2.622 |
| tri-tri-d03 | 2707 / 6.17 -> 2536 / 5.32 | 93486 / 5.78 -> 89682 / 5.62 | 299767 / 24.77 -> same | 14.929 -> 14.912 |
| tri-tri-d03-pq | 479 / 2.41 -> 478 / 2.40 | 46676 / 3.59 -> 45635 / 3.56 | 199079 / 11.65 -> same | 7.464 -> 7.462 |

The ramp was chosen on d03 and d01 and held out on d02. Of 12:24, 16:32 and 24:48, 12:24 keeps part of d03's bars (plate
mean error 5.79) and 24:48 gains a little more there (5.27 against 5.32); all three are equal on d01's and d02's plates.
24:48 was not taken: it costs where the road under a vehicle moves 60 px a frame (chase-truck-60-sx-composed-plain 2811
more pixels over 8 codes, 986 over 24; chase-car-60-s0 118 more over 24), where 16:32 is within ±60 of int17. d01's
plate loses 30 pixels over 8 codes in F (in PQ 10), where `pxl_apply`'s small gain goes; its A and B pairs are equal.

Every other scene with a truth (46: the chase scenes, on foot, n93, night, plane, tri-tri-foot1), whole frame, int17 ->
FSR_LIGHTMV in pixels more than 8 / 24 codes off: 15 scenes equal in every region (all n93 scenes, the turn t36,
foot-d43); better on foot where content moves slowly (tri-tri-foot1 -1341 / -561, foot-walk -977 / -357, foot-nf36 -618
/ -660, foot-h20 -341 / -468); worse by at most 69 / 7 (foot-h61-composed-plain +69 / -58,
chase-car-60-s0-composed-plain +43 / -50, chase-truck-60-sx-composed-plain +40 / +1, night-car-60 +14 / 0, the others
within ±6). In the lab's smaller regions the largest loss is 56 / 4 at foot-h20's fence edge (its mean error lower) and
46 / 0 in chase-car-60-s0-composed-plain's shadow. Summed over the 46 scenes: -5462 / -3054.

The 31 console captures without a truth (`cap-run38-*`, `cap-run52-*`, `cap-run62-*`, `cap-run69-*`, all 8-bit), int17
against int17 + FSR_LIGHTMV: 150 to 41681 pixels a frame change by more than 2 codes, 39 to 18325 by more than 8 (the
still railing 39, the slow turn 47, the drives 570 to 4643). By construction it changes only pixels whose own vector is
under 32 px. Where most change (`cap_changes.png`, the densest 64 x 64 tile of eight captures): a strand of hair against
a door, an arm against a dark wall, foliage above the edge of a box while walking, the strip beside a still character's
nose at a fast turn. There int17's light rules (the slide, `pxl_apply`'s step) left speckles and stepped bars, and
FSR_LIGHTMV leaves FSR's blend; by eye the same or cleaner in each of the eight tiles, worse in none. The densest tiles
of run 38's in4 and run 62's drive 5 lie on the HUD, which the lab's chain interpolates as scene (no layer; on the
console `FSR_HUD=layer` leaves it alone).

**Where the road under the vehicle is slow, FSR_LIGHTMV costs.** No scene above had the road under a vehicle inside the
ramp (the chase scenes 60 px a frame and more, the drives' F pairs 180 to 400). Five more from `lab.synth`'s presets
with another road speed (written to the worktree's `out/scenes-slow/`, not into the lab's scenes): pixels more than 8 /
24 codes off the exact mid frame in the shadow region, and the whole frame's change against int17:

| scene (road a frame) | stock | int17 | int17 + FSR_LIGHTMV | whole frame, FSR_LIGHTMV - int17 |
|---|---|---|---|---|
| chase-car-12-s0 (12 px) | 15755 / 4014 | 1160 / 39 | 5077 / 800 | +6613 / +1336 |
| chase-car-24-s0 (24 px) | 33895 / 12188 | 2199 / 30 | 3291 / 149 | +1165 / +118 |
| chase-truck-30-sx (30 px, sliding) | 69489 / 22834 | 8293 / 154 | 8864 / 152 | +648 / -39 |
| night-car-30 (30 px) | 43172 / 16481 | 8291 / 83 | 7842 / 84 | -452 / +1 |
| chase-car-40-s0 (40 px) | 51479 / 2141 | 1586 / 6 | 1586 / 6 | +2 / +5 |

Below 32 px a frame the ramp gives back part of what the slide and the step rule do for a shadow standing still on a
slow road: at 12 px, where both are off, the shadow's pixels over 8 codes go from int17's 1160 to 5077 (stock 15755),
and its silhouette band and the rest of the road lose as well. A ramp on the pixel's own motion cannot tell a plate that
moves 20 px with its vehicle from a road that moves 20 px under it. A road that slow is a vehicle starting, stopping or
crawling; on the drives it moves 180 to 400 px a frame. With the ramp 12:24 (`out/fsr-lmv12_24`) chase-car-24-s0 and
chase-truck-30-sx equal int17 in every region and chase-car-12-s0 is as with 16:32; on d03's plate it keeps more of the
bars (F 5.79 against 5.32, int17 6.17).

In PQ the cost is the same (chase-car-12-s0 through `bin/lab convert pq`: the shadow's pixels over 8 codes int17 2283,
FSR_LIGHTMV 8094, stock 13354). **The step rule carries the slow road, the slide does not:** on chase-car-12-s0 int17
without the slide is int17 (the shadow 1144 / 41 against 1160 / 39; in PQ 2283 both), without `pxl_apply` it is
FSR_LIGHTMV (5001 / 769; PQ 7856). So the ramp on the slide alone (`out/var-slideonly`: the `_mv` `fi_interpolate`,
`pxl_apply` without the ramp) costs nothing there: chase-car-24-s0 9552 / 3705 in the whole frame (int17 9571 / 3709),
chase-truck-30-sx 43880 / 12484 (43825 / 12537), chase-car-12-s0 in SDR and PQ as int17 without the slide. At the plate
it keeps the slide's share: d03 F rms 6.02 (FSR_LIGHTMV 6.04, int17 11.49), d02 F 12.92 (12.80, 14.80), and in HDR all
of the bar (run 90's variant test is `fi_interpolate`'s). It leaves `pxl_apply`'s spots at the console's spacing: d03 A
54 plate pixels over 8 codes (FSR_LIGHTMV 8, int17 108), d02 B 7 (0, 7). Not built as a define, and not scored on the
other 46 scenes.

### Builds (out/ of the worktree, not run on the console)

- int18 rebuilt from the tree with FSR_LIGHTMV wired in (not set): `d862d6cfabc7...`, int18 byte for byte; the normal
  build `f5df9d5217e7...`, byte for byte; int20 rebuilt `865ada9655dc...`, int20 byte for byte.
- **int20lmv** (int18 + `FSR_PXSPLIT=1 FSR_HUDCOARSE=1 FSR_PLACE=1 FSR_LIGHTMV=1`, `FSR_CAP=pair`): `294c7aaf4753...`,
  lists 2606 words (int20's), its kernels `fi_interpolate_atlas_hudfall_lightz_slide_mv_hc` and
  `pxl_apply_rgb_hud_ov_mv`, listlint ok (20 faults injected, each caught). `out/lpz_framegen_fsrtest_int20lmv.elf`,
  `out/fsrtest_int20lmv_manifest.json`, kernels `out/fsr-int20lmv/`.
- The kernels the lab scored (`fi_interpolate_lightz_slide_mv`, `pxl_apply_band_mv` of the tuning build) are the merged
  tree's, SPIR-V byte for byte. Run with `LSFG_FSR_DIR` on a copy of int20lmv's kernels where each `_mv` kernel stands
  under the name the check runs, `check-same.py pxsplit` (18 fuzz cases, tri-tri-d03 and cap-run52-walk) shows the
  console's split `pxl_apply_rgb_hud_ov_mv` and `pxl_band_hud_ov` equal to `pxl_apply_band_hud_ov_mv`, and `hudcoarse`
  (the same two scenes, the chain's HUD and one more) `fi_interpolate_hudfall_lightz_slide_mv_hc` behind `hud_coarse`
  equal to `fi_interpolate_hudfall_lightz_slide_mv`: IDENTICAL in every case (the step rule changed 0 to 104 pixels in
  the 8-px fuzz cases, 3.4 million in the fuzz). Those two `fi_interpolate` kernels are the PC's, without the atlas, as
  in int20's own proof; the console runs the `_atlas_` ones. `check-fg.py`'s path with `lightmv` has judged no console
  capture; on int20lmv's manifest its record and chain options both name it and the kernels they record are in the
  build's folder.

- After the merge of 647ee94 (`FSR_PERF3`): int22 (int18 + `FSR_PXSPLIT=1 FSR_HUDCOARSE=1 FSR_PLACE=1 FSR_PERF2=1
  FSR_PERF3=1`, `FSR_CAP=pair`) rebuilt `436cd52b11a4`, int22 byte for byte; int18 `d862d6cfabc7` and the normal build
  `f5df9d5217e7` again.

| ELF (`out/lpz_framegen_fsrtest_*.elf`) | on int22's defines | sha256 (first 12) | list words | sequence | listlint |
|---|---|---|---|---|---|
| int22lmv | `FSR_LIGHTMV=1 FSR_CAP=pair` | d77100249210 | 2606 (int22's) | 208 MiB | ok, 20 faults caught |
| int22lmvm | `FSR_LIGHTMV=1 FSR_CAP=pair,interp FSR_WIN=576x288 FSR_WINY=944` | f7b4d88ef961 | 3350 | 222 MiB | ok, 20 faults caught |
| int22plate | `FSR_CAP=pair,interp FSR_WIN=576x288 FSR_WINY=944` | c74b993712e2 | 3350 | 222 MiB | ok, 20 faults caught |
| int22placef | `FSR_CAP=pair,place FSR_WIN=576x288 FSR_WINY=944` | 70309e544530 | 3458 | 214 MiB | ok, 20 faults caught |

The plate window: render (864, 944) 576 x 288, display (1440, 1568) 960 x 496, which holds every plate of runs 75, 76
and 90 (display x 1560 to 2260) and the road below it. Run 90's window (1152 x 288) does not fit beside `FSR_PLACE`:
231.9 MiB of images with `disocc` captured, 226.6 without, 220 the limit. And with `FSR_PREVZ=6` check-fg judges the
stage `disocc` only with `FSR_CAP=prevz`; `interp` captures the mask it reads as an input. `interp` is
`fi_interpolate`'s picture, before `pxl_apply`, `pxl_band` and `pxl_place`, which act where part 2 is; `place` holds the
picture before `pxl_place` (`placein`) and the final one (`placeout`), what the screen shows at the plate. Both together
do not fit (`interp,place` 224.5 MiB at 576 x 288, 220.6 still at 480 x 232), nor does `pxl` (it adds 5 MiB to the
chain: 226.2 MiB with `pair,pxl`). Manifests `out/fsrtest_<build>_manifest.json`, kernels `out/fsr-<build>/`.

- `check-fg.py --selftest` through int22lmvm's manifest on run 69's run-1 and sky-l1 (`in` captures, SDR) and on run-1
  with `--hdr`: the clean capture passes (`interp` 100% equal). With `FSR_VARIANT_DIR` on a folder holding int22's
  `fi_interpolate_lightz_slide` under the `_mv` name (`out/var-int22-as-mv`) it tells the kernels apart: where they
  differ (2870 and 544 pixels of the window) the capture equals the `_mv` kernel in 100% and int22's in 0% (HDR: 5022
  pixels, the same). Through int22plate's manifest the other way round (`out/var-mv16`, the `_mv` kernel under int22's
  name): 2870 pixels, int22's 100%. The selftest's fault for `interp` lies at display rows 720 to 990, outside this
  window, so it is not caught there. Through int22placef's manifest, SDR and `--hdr`: the clean capture passes
  (`placeout` 100% equal) and the fault for `place` fails its stage. On the owner's capture of either build check-fg
  says which kernel the console ran and dumps what the other would have drawn on the same inputs (`FSR_VARIANT_DUMP`).

### What is left, and what it would need

- **The plate's lower edge while driving** (part 2) is shown on int8's and older builds' HDR captures only; in run 90's
  fast ones it is in the generated frame, and it is the same with FSR_LIGHTMV (`h_variant.png`, the block at the plate's
  lower right). What settles it for int22: int22placef's captures (the final picture at the plate) while the owner
  drives and turns behind the pickup, taken with `/data/lpz/fsr_cap_norebuild`, LPZ's counter off and its menu closed;
  int22plate's (or int22lmvm's) for `fi_interpolate`'s picture and the kernel comparison. If it is still there, the
  lever run 92 found is a rejection of the previous frame there (its oracle on capture 7); `FSR_STILLFIELD` in a form
  for turns was tried ("In a turn") and fired on the road. Whole-frame captures (`FSR_SEQ=in` or `tri`) of such a drive
  would make it a lab scene.
- **The softness** (part 3) is stock FSR's. A sharper colour fetch in `fi_interpolate` (a 4 x 4 Catmull-Rom on both
  frames in place of one bilinear tap each, on a pass of 2.1 to 2.7 ms), or a sharpening of the generated frame where
  FSR keeps both samples (LPZ's `rcas.comp`, FSR 1's RCAS, already sharpens MihawkGen's frames), aimed at the mean
  sharpness of the two real frames. **Measured on the PC and dropped** (2026-12-04, numpy on the lab's saved int17
  outputs, no build; scripts and tables in `out/keep/run96/sharp/`, not in the repository): RCAS ported from
  `rcas.comp` and an unsharp mask, strengths swept, everywhere or only where FSR keeps both samples and the pixel moves,
  in SDR and PQ, 13 scenes and 38 variants. No variant lowers the error against the true mid frame by more than 0.003
  of the whole frame's mean error (the plate's at most 0.015, d03, 0.2%); every strength that makes the plate visibly
  sharper raises it, more the stronger. RCAS sharpness 2 (scale 0.25), gated: plate +0.02 / +0.07 / -0.00, whole frame
  +0.006 to +0.012 (d01 / d02 / d03), PQ +0.02 to +0.03, on foot +0.01 to +0.04. Sharpness 1, which brings the plate to
  the truth's gradient energy (0.93 -> 1.02): the whole frame 0.7 to 3.7% worse on the drives, 4.4 to 5.5% on foot,
  fence edges +0.56 to +0.64. Even with the plate aligned perfectly the 50/50 blend stays 3 to 9% softer than the true
  frame: about half of that is the bilinear fetch (a Catmull-Rom fetch closes it and does not lower the error either),
  the rest is detail the two real frames do not share, which a sharpening cannot bring back, only energy. On the
  console's fifteen HDR windows a mild fixed strength narrows the generated plate's distance to its neighbours' mean
  (0.048 -> 0.038) but not the spread between captures (0.91 to 1.06); it also oversharpens the HUD by 2 to 15%, and in
  PQ the same strength acts several times more than in SDR. Cost not measured (estimated 0.15 to 0.3 ms at 4K, plus an
  image or a copy, since FSR writes the display buffer in place). Not built.
- **FSR_LIGHTMV is a trade, not a default.** In HDR it removes a thin bar at the plate's edge in some generated frames
  (1 to 2% of the plate in run 90's captures) and leaves parts 2 and 3 as they are. Where the road under the vehicle
  moves less than 32 px a frame (starting, stopping, crawling) it gives back part of int17's cure of the still shadow:
  at 12 px the shadow's pixels over 8 codes four times int17's, still a third of stock's, in SDR and in PQ. In SDR, and
  for a plate in a dark recess as on the lab's car, it removes most of what the light rules did to the plate. Its cost
  on the GPU: the same registers (64 VGPRs), 24 and 44 bytes more code in `fi_interpolate` and `pxl_apply`, no binding
  and no list word more; not measured, and not run on the console. The next candidate is the ramp on the slide alone
  ("Scored in the lab"): in the lab it keeps the HDR gain and costs nothing on the slow roads; it needs its define
  (`fichain.py`, `sequence.py`: `fi_interpolate*_mv` with `pxl_apply` as it is) and a run over every scene.
- One vehicle with a truth (the lab's car, three triples) and one with console pairs (the pickup, six SDR pairs and
  fifteen HDR windows).

## Cheaper place passes (FSR_PERF3=1)

Run 96's profile (int20p, HDR, on foot at night) puts `pxl_place_mean_hud` at 0.62 ms a list (1.01 at most) and
`pxl_place_hud` at 0.39 to 0.40: about 1.0 ms where the rule never acts, because on foot its depth test (6) keeps it off.
The estimate had been 0.4 to 0.55 for both.

`FSR_PERF3=1` (with `FSR_PLACE=1`) runs both passes as their `*_fast` kernels (`pxl_place.comp`'s `PLACE_FAST`:
`pxl_place_mean[_hud]_fast`, `pxl_place[_hud]_fast`). Every value they write is the old kernels', bit for bit, as with
`FSR_PERF2`.

- It swaps kernels only (`sequence.py`'s `own_pass`, in the capture section too). The passes, bindings, push constants
  and barriers are the same, so a list has the same words (int22p 3070, as int20p).
- `fichain.py` stays with the old kernels, so `check-fg.py` judges a capture of these builds with them.
- Not in any earlier build. Without it every build is byte for byte what it was: int20 rebuilt gives 865ada9655dc, the
  normal build f5df9d5217e7.
- Not run on the console.

### What was slow

Read from RADV's listings (`out/fsr/*.txt`).

**`pxl_place_mean[_hud]`** runs one group of 256 threads per 16 x 16 block.

- Each thread fetches its three frames, waits, and writes their lumas to LDS behind the HDR branch. Only then does it
  fetch its vector and the kept coverage: two memory round trips in a row.
- Then 16 threads each walk their 4 x 4 block's 16 pixels one by one. ACO keeps that loop as 16 steps, each a
  `ds_read_b32` of the pixel's vector length, a branch on it, and three more `ds_read_b32`. That is 32 dependent LDS
  round trips in one wave, while the group's other seven waves wait at the barrier.
- Then thread 0 alone adds 16 vec4.
- At 64 VGPRs a CU holds four such groups. 4K has 32400 groups, so on 36 CUs each group slot runs about 225 of them,
  a few microseconds each and nearly all of it latency. That makes about 0.6 ms, which is what the profile shows. The
  arithmetic itself is small.

**`pxl_place[_hud]`**: every pixel with a field entry walks (1)'s four places one by one.

- Each step loads a descriptor, fetches the dilated vector at the place and waits, before the pixel knows whether any
  place holds.
- Where the vector is short no place holds (|dq| < 0.15 |v| fails at v = 0). The pixel still walks all four places:
  5 round trips (the field and four vectors) for nothing.
- Where (1) holds, as beside the standing character on foot, (2) to (5)'s light reads come in two to four dependent
  batches before (6), and (6)'s depths come last. (6) then returns only after up to 12 round trips.

### What changed

**`pxl_place_mean[_hud]_fast`:**

- All five fetches are issued before the first wait: one round trip.
- The pixels lie in LDS block by block (k = 16 b + j), so a thread reads its block's 16 values with four
  `ds_read_b128`.
- The largest vector of each 4 x 4 block is still computed by 16 threads, as before.
- The sums then run in 128 threads at once, one per (4 x 4 block, channel, 4 x 4 or 16 x 16 mean). The channels are
  the three lights and the count. Each thread adds its block's 16 values in the old order j = 0..15, under the old test.
- The 16 x 16 block's largest vector is the max of the 16 block maxima; a max is the same in any order.
- The 16 x 16 sum adds the 16 blocks' partial sums in the order b = 0..15, as old thread 0 did. Here thread 32 does
  it, in the second wave.

Why this is exact:

- A float sum's rounding depends only on its terms and their order.
- A pixel left out adds nothing in both kernels: the terms are non-negative, so a sum is never -0.
- The per-pixel arithmetic (luma, the HDR code) is the old text.

**`pxl_place[_hud]_fast`:**

- **Early return.** (1) cannot hold at any place when |v| max(rs) (1 + STILL) <= APART, because
  |(v - dq) rs| <= max(rs) (|v| + |dq|) and |dq| < STILL |v|. The kernel returns when |v| max(rs) 1.25 <= 8.
  - The margin is 1.25 against 1.15, about 8%.
  - The roundings in the lengths, the products and the difference are a few float steps, under 1e-6 relative.
  - ACO computes the product as (|v| 1.25) max(rs). That reassociation moves the bound by one step at most.
  - A NaN or an infinity fails the comparison (`v_cmpx_nge`), so such a vector takes the full test.
- **The zone.** The four places' vectors are fetched together and the test is evaluated at each. The still texel is
  the first place where the test holds, provided no earlier place lies off screen
  (`!o1 && (s1 || !o2 && (s2 || ...))`). That is what the old loop finds, from the same expressions.
- **(6) first.** The HUD texel and both depths are fetched together after the zone. The kernel returns where (6)'s
  factor 1 - ramp(dz) is 0.
  - The factor is still multiplied into w where (6) stood, so w is the same product in the same order.
  - In the old kernel w (in [0, 1] for finite block light) times 0 returned too. The block light `pxl_place_mean`
    writes is finite, at most about 5.3 in HDR.
  - With finite block light and finite depth no NaN arrives here (the depth goes through `max(z, 1e-9)` before its
    log). The kernels still agree where one would.
    - The early test is written `== 0` (`v_cmpx_neq`), so a NaN factor goes on.
    - The old kernel compiled its w tests after (5) and (6) as `0 < w5` (a NaN returns) and `!(0 >= w6)` (a NaN goes
      on).
    - The new kernel fuses the two into `0 < min(w5, w6)`. `v_min_f32` returns the other operand when one is NaN, so
      a NaN factor alone goes on and a NaN w5 returns, as before.
- **(2) to (5).** Their five 16 x 16 light reads go out in one batch with the mask, with no branch around them.

lavapipe runs the SPIR-V and cannot show how RADV fuses or reorders, so the float operations of the old and the new
listing were compared as well:

- **The zone's places:** x + f is an add, x + 2f is exact, x + 3f and x + 4f are fmas, as the old `fma(f, k, x)` made
  them.
- **The lengths:** the same `sqrt(fma(a, a, b * b))` form.
- **(6):** the same `fmaak` / `fma` / `mul` / `sub` sequence.
- **The mean:** the per-pixel HDR code, the lumas and `block_light` are the same. The sums are the same ordered adds
  per channel: old a branch and an add, new a select and an add, with the first term a select of 0 in both.

### The proof (`tools/fsr/check-same.py placefast`, lavapipe)

- **Fuzz:** 18 cases for each kernel pair.
  - Sizes: 12 at 1920 x 1080 and 1000 x 604, 6 at 3840 x 2160.
  - Kinds in turn: the field's motion up to 8, 60, 250 and 700 px with still patches; the whole vector at the early
    return's bound with still texels anti-parallel; a followed vehicle with its depth on both sides of (6)'s bounds.
  - SDR and HDR in turn (LPZ's UI word 2); the HUD layer and the kept coverage with texels on both sides of their
    thresholds.
  - The place images are filled with a pattern first, so a texel left unwritten shows.
  - Result: both passes of both pairs, 72 comparisons, every texel equal.
  - The old pass relit 4556948 pixels. 69788 of them have |v| max(rs) in (8 / 1.15, 8], where a bound of 1 would have
    returned too early. 22224998 pixels with a field entry return at the bound.
- **Lab scenes:** int18's chain with `FSR_PLACE=1` (its synthetic HUD, kept coverage and LPZ's box) ran on 28 scenes.
  The inputs it gave `pxl_place_mean_hud` and `pxl_place_hud` then went through both kernel pairs; the pair without
  the HUD took the same inputs.
  - Run one 4K scene per process: each takes about 0.86 GB, and one process over twelve grew past a 3 GB container
    limit.
  - Run 62's six drives, and the three tri drives in SDR and in their PQ versions in HDR: 73094 to 1324060 pixels
    relit a scene.
  - Five synthetic chases: car, truck, bike, boat, and the car in a turn. 0 to 24551 relit.
  - Nights in SDR and HDR (run 93's, the synthetic car): 0 relit.
  - On foot (h61, nf36, walk, tri-foot1, run 69's sky-r2 and railing-1, run 52's strafe): 0 to 426 relit.
  - Every texel equal.
- **Negative controls:** seven, each caught:
  - the block sums in the order j = 15..0 (only the rounding changes);
  - the 16 x 16 sum over the blocks in the order 15..0 (only the rounding changes);
  - the 16 x 16 maximum without the last block;
  - the early return with a bound of 1;
  - the second place's still texel taken before the first's;
  - (6)'s return below 0.5;
  - the zone's walk continued past an off-screen second place.
- **The tools after it:**
  - `check-fg.py --selftest` (the synthetic scene) passes plain, and with `FG_DM=1 FG_PXLIGHT=1 FG_PXBAND=1
    FG_PXSPLIT=1 FG_PLACE=1` in SDR and with `--hdr`.
  - Run 62's drive-4 through int22mp's manifest, in SDR and with `--hdr`, as for int20m:
    - `place4` / `place16` 100% by the rule (40608 / 2244 texels);
    - `placeout` 100% equal (575642 / 574499 pixels);
    - the `placemean`, `placeflag` and `place` faults each fail their own stage;
    - `ofodd` fails no stage with this capture plan (no `flow` stage), the same as with int20m.
  - `check-prof.py` labels passes by the manifest's kernels, so the `_fast` ones get rows of their own.

### What it should save (estimates from the kernels, not measured)

`kstats.py` gives ACO's figures, with every block counted once:

| kernel | VGPRs (before scheduling) | waves a SIMD | code bytes | instructions | VALU | ACO latency |
|---|---|---|---|---|---|---|
| `pxl_place_mean_hud` | 64 (21) | 16 | 5192 | 926 | 598 | 2273 |
| `pxl_place_mean_hud_fast` | 64 (17) | 16 | 2852 | 501 | 330 | 1319 |
| `pxl_place_hud` | 48 (38) | 16 | 3516 | 644 | 457 | 3297 |
| `pxl_place_hud_fast` | 64 (40) | 16 | 3964 | 734 | 550 | 1192 |

The apply kernel goes from 48 to 64 VGPRs, but both stay at 16 waves a SIMD.

What decides the cost is the chains of waits. Memory round trips per pixel, read from the listings:

| path | `pxl_place_hud` | `pxl_place_hud_fast` |
|---|---|---|
| no field entry | 1 | 1 |
| short vector (standing) | 5 (the field, then four places in a row) | 1 |
| (1) holds nowhere (turning, most pixels) | 2 to 5 | 2 |
| (1) holds and (6) returns (beside the character on foot) | 7 to 12 | 3 |
| relit | 8 to 13 (at least one of (3)'s light batches) | 6 |

| | `pxl_place_mean_hud` | `pxl_place_mean_hud_fast` |
|---|---|---|
| memory round trips a pixel | 2 | 1 |
| LDS after the fetches | 2 barriers; 1 + 32 dependent rounds in one wave; then 16 `ds_read_b128` in thread 0 | 3 barriers; 1 + about 3 rounds in 4 waves; then 16 `ds_read_b128` in thread 32 |

The mean pass reads three 4K frames, the vectors and the kept coverage: about 112 MB a list, or about 0.25 to 0.3 ms at
the memory's rate. That is its floor.

| pass | now | expected |
|---|---|---|
| `pxl_place_mean_hud` | 0.62 ms | 0.3 to 0.4 ms |
| `pxl_place_hud` (the field, the vectors and the depth read about once) | 0.39 ms | 0.15 to 0.25 ms |

Together that saves perhaps 0.35 to 0.55 ms a list on foot. When driving, where the rule acts, a relit pixel takes 6
round trips in place of 8 to 13.

### Builds (out/ of the worktree, not run on the console)

int22 is int18 + `FSR_PXSPLIT=1 FSR_HUDCOARSE=1 FSR_PLACE=1 FSR_PERF2=1 FSR_PERF3=1`. Each build passed listlint and
its selftest (20 faults caught).

| build | defines | sha256 | list words | sequence |
|---|---|---|---|---|
| int22p | int22 + `FSR_CAP=pair FSR_PROF=1` | 879a93bad2db | 3070 | 208 MiB |
| int22mp | int22 + `FSR_CAP=pair,placemean,place FSR_WIN=704x344 FSR_WINY=952 FSR_PROF=1` | 333a592e7e6d | 4030 | 222 MiB |

Reading int22p's profile on the console:

- int22p differs from int20p (run 96) by `FSR_PERF2=1` too, so its list total measures the two options together.
- With `FSR_BARRIER=lean` the profile's clocks of one barrier group overlap. The two place passes can still be compared
  with int20p's pass by pass: the barrier plan is int20's, with a lean barrier after each of them in every history
  variant.

int22mp's stages `placemean` and `place` show whether the console's `_fast` kernels equal the PC's old ones
(`check-fg.py`, as for int20m).

**On the console** (run 96, int22mp, HDR, by day at the deck house, on foot; the same place and session length as
int21mp, which differs by `FSR_PERF3` alone): armed at t=36, no failed check. Per pass (`check-prof.py`, ms a list):

| | int21mp standing | int22mp standing | int21mp turning | int22mp turning |
|---|---|---|---|---|
| list total | 6.568 | 6.445 | 7.819 | 7.142 |
| `pxl_place_mean_hud` / `_fast` | 0.694 | 0.636 | 0.746 | 0.645 |
| `pxl_place_hud` / `_fast` | 0.362 | 0.105 | 0.398 | 0.282 |

The apply does what the estimate said (0.26 ms less standing, 0.12 turning); the mean pass gains only 0.06 to 0.10, so its
time is not the reductions' latency but the reads (three 4K frames, the vectors and the HUD coverage, and in HDR the
conversion of three lumas a pixel): about 0.64 ms where the bandwidth floor was put at 0.25 to 0.3. The turning totals
differ by more than the place passes (the game vector field 0.84 against 0.69, `fi_interpolate` 1.89 against 1.76): two
turns of the same stick are not the same picture. One capture at a fast turn: `placemean` ok (place4 97.66% equal, 100%
by the rule), `place` ok (518488 pixels, every one equal), the rule firing on none of them, so only its early returns
were compared there. What would cut the mean pass further is not computing it where no pixel's zone and depth test can
need it (a map of the blocks the apply reads, from a pass of the apply's first tests); that changes `place4` and
`place16` outside those blocks, so it is not an exact swap of the pass (the picture stays the same): built since as
`FSR_PLACEGATE=1`, "Only the blocks the apply reads" below.

**Frame generation on and off in one session** (int22mp, run 88's method, the same place by day; on first, then
`fsr_copy_off`, which sets the kill switch, so a second on phase needs the payload again). Lines wholly inside a part:

| | stand | turn (twelve 8-second turns) |
|---|---|---|
| ON game time | 33.3 to 33.4 ms, 5 to 23% late | 34.7 ms, 44% late (the list 7.1 to 7.2 ms, with the profile's clocks) |
| OFF game time | 33.3 to 33.4 ms, 23 to 25% late | 33.3 to 33.4 ms, 18 to 22% late |

Standing the list costs the game nothing measurable, as in run 88; turning it costs about 1.3 ms a frame, where int7
cost 2.2 (run 88: 35.6 against 33.4 ms). int22's list is the cheapest of the combined builds so far, and the game is
still at its budget while the camera turns.

## Only the blocks the apply reads (FSR_PLACEGATE=1)

2026-12-04; on the console in run 96 (int23mp, on foot; "On the console" at the end of this section). In run 96 (int22mp, HDR, on foot) `pxl_place_mean_hud_fast` took 0.636 ms a list standing and 0.645
turning, `pxl_place_hud_fast` 0.105 and 0.282. On foot the rule almost never acts, yet the mean pass computes all 32400
16 x 16 blocks of a 4K frame, and its cost is its reads (three frames, the vectors and the kept HUD coverage). The apply
reads the block light only at a pixel that passes its first tests, and then only in a few blocks around it.
`FSR_PLACEGATE=1` (with `FSR_PERF3=1`) computes the block light only in those blocks, and runs the apply only there.
The final picture is the same bit for bit; the block light outside those blocks is not.

### The passes

- **`pxl_place_need[_hud]`** (`pxl_place.comp`'s `PLACE_NEED`) runs before the mean pass, after a `vg_clear` of its
  bitmap. One group of 16 x 16 threads covers one display block.
  - Each pixel runs the apply's own first tests, each loosened (below): a field entry, the bound on |v|, the zone (1),
    the HUD layer and (6).
  - Where a pixel passes, the pass marks every 16 x 16 block the apply's light reads can touch:
    - light16's 2 x 2 texels at x;
    - at x + f and at x - f, where neither lies off screen;
    - at x + v and at x - v, each where it lies on screen;
    - the blocks of light4's 2 x 2 texels at x. These lie inside light16's at x (proven below); they are marked anyway.
  - A 2 x 2 read is marked whole: a texel of weight 0 still enters LIGHT's mix and its maximum over w.
  - The marks go into a bitmap of the whole grid in LDS first. Each wave marks a word once (the wave's smallest word,
    with the OR of the bits of the lanes on it; a lane on another word alone). Then every word that is not 0 goes into
    the list's bitmap by one atomic OR.
- **`pxl_place_mean[_hud]_gate`**: the `_fast` kernel, and a group whose block's bit is clear returns before it reads
  anything (one scalar load of the word).
- **`pxl_place[_hud]_gate`**: the `_fast` kernel, and a group of 8 x 8 pixels (it lies inside one 16 x 16 block) returns
  where its block's bit is clear.
- **The bitmap:** bit x & 31 of word y * 8 + (x >> 5), 8 words a row, up to 136 rows (a display up to 4096 x 2176). As a
  linear R32UI image of rows of 64 words, as a capture copies it: 17 rows at 4K, 4352 bytes.
  - It lies in F1[0]'s memory, which `FSR_OF=lite` and `lite2` never touch (level 0's search and level 1's scale into
    F1[0] do not run). The passes bind F1[0]'s entry raw; a linear R32UI entry over the same memory is what a capture
    copies. Its `vg_clear` zeroes the first 1536 words (three rows of 512; the kernel's bound is its push constants).
  - In int23's and int23mp's six lists (HDR and SDR, decoded by listlint's own reader) only these touch F1[0]'s memory:
    the bitmap's clear, the need pass, the gated mean and apply (in int23mp also their second runs in the capture
    section) and int23mp's capture copy of the bitmap. No pass of the optical flow binds it.
  - With another `FSR_OF` it is an image of its own (64 KiB). int23mp's build would then need 64 KiB more than the
    220 MiB its cut holds: int22mp had exactly 64 KiB left, and the capture adds 64 KiB.
- **What the unmarked blocks hold:** whatever lies in that memory. In int23 `place4` and `place16` share `pxl_mean`'s
  memory, so those are this list's `pxl_mean` texels. No pixel the apply writes reads them.
- **Barriers** (`FSR_BARRIER=lean`): the clear, the need pass, the mean pass and the apply each end with a lean barrier in
  every history variant. `access.py` reads the need pass's atomics as read-write. listlint is clean.
- `fichain.py` records the clear and the need pass and binds `place_need` to the mean pass and the apply, but keeps their
  old kernels. `check-fg.py` judges the console's gated passes against those (below).
- Without `FSR_PLACEGATE=1` every build is byte for byte what it was: int22 rebuilt gives 436cd52b11a4.

### Why the picture is the same

1. **A pixel the apply writes passes the need pass.** The apply writes only past (6). Each of its tests up to there is
   loosened in the need pass:
   - the bound at 1.3 (the apply's 1.25);
   - (1) with STILL 1% larger and APART 1% smaller. The test is evaluated at every place k where no earlier place lies
     surely off screen (0.01 px beyond the edge), not only at the first place where it holds: a loosened test can hold
     at an earlier place than the apply's. The apply's place is among them;
   - (6) at each such place: the apply returns only where dz >= 0.3, the need pass where dz >= 0.303 (a NaN goes on in
     both);
   - the HUD layer's threshold 1% higher.

   The margins are 1 to 4%; the two kernels' roundings of the lengths, the products and the logs are a few float steps
   (under 1e-6 relative). The places' render texels come from the same float operations in both listings: x + f an
   add, x + 2f exact, x + 3f `v_fmamk_f32` and x + 4f `v_fma_f32` with 4.0 in both.
2. **The marks cover the reads.** The read positions are the apply's expressions (x + f is one add, x + v one fused or
   unfused add of an exact 2f: the same float either way), so each mark is the apply's 2 x 2 window exactly. The
   off-screen tests are looser than the apply's (`off_surely` is false wherever `off` is).
3. **Two facts proven for every pixel coordinate** of the sizes used (604, 1000, 1080, 1920, 2160, 3840 along an axis):
   - light4's 2 x 2 at x lie in the 16 x 16 blocks of light16's 2 x 2 at x;
   - x's own block is one of light16's 2 x 2 at x, and the window lies inside the grid.
4. So the gated mean pass computes every block a pixel past (6) reads. A pixel before (6) reads no block light. A
   group whose block's bit is clear has no pixel past (6), since every such pixel marks its own block.

What lavapipe cannot show: how RADV rounds the loosened tests. The margins are there for that.

### The proof (`tools/fsr/check-same.py placegate`, lavapipe)

The ungated chain (`pxl_place_mean*_fast`, `pxl_place*_fast`) against the gated one (`pxl_place_need*`, then
`pxl_place_mean*_gate` and `pxl_place*_gate`).

- The gated mean runs twice, its images first filled with what an unmarked block may hold:
  - NaN, +-65504 and the flag w set, by texel;
  - finite lights from -4 to 1.5 with w = 0, as the pass writes them.
- Compared: the final picture of both chains, every pixel; the marked blocks of `place4` and `place16`.
- **The blocks the apply really reads** at the pixels past (6) are checked against the bitmap. Trace kernels
  (`pxl_place[_hud]_fast` storing a mark right after (6)) give lavapipe's own pixels past (6); their windows are computed
  with the kernel's float operations.

Results:

- **Window proofs:** hold at every coordinate.
- **Fuzz:** placefast's inputs (the same seeds), 18 cases for each kernel set, 12 at 1920 x 1080 and 1000 x 604 and 6 at
  3840 x 2160.
  - The kinds in turn: motion up to 8, 60, 250 and 700 px; the whole vector at the bound; a followed vehicle with its
    depth on both sides of (6)'s bounds.
  - SDR and HDR in turn; the HUD layer and kept coverage with texels on both sides of their thresholds.
  - Results:
    - 36 cases, every picture equal and every read block marked.
    - 4556948 pixels relit and 9977966 past (6), as in placefast.
    - 123282 blocks read, 126676 marked, of 515448.
- **Lab scenes:** int18's chain with `FSR_PLACE=1` on 30 scenes, both kernel sets on its inputs, every picture
  equal and every read block marked:

  | scene | | relit | past (6) | blocks read / marked (HUD kernels) | without the HUD layer |
  |---|---|---|---|---|---|
  | run 62's drive-1 to drive-6 | SDR | 73094 to 193130 | 643274 to 1851566 | 5286 / 5327 to 13105 / 13165 | within 0.8% of those |
  | tri-d01, tri-d02, tri-d03 | SDR | 193003 to 1249796 | 803714 to 3330122 | 10760 / 10923 to 20604 / 20794 | within 1% |
  | the same in PQ | HDR | 251589 to 1324060 | 803987 to 3331700 | 10758 / 10920 to 20608 / 20797 | within 1% |
  | chases: car, truck, bike, boat | SDR | 1335 to 24551 | 70175 to 266776 | 683 / 683 to 2365 / 2365 | the same |
  | the car in a turn (t36), nights (run 93's, SDR and HDR; night-car-60) | both | 0 | 0 | 0 / 0 | the same |
  | on foot: h61, nf36, walk | SDR | 0 | 0 | 0 / 0 | the same |
  | on foot: tri-foot1, run 69's sky-r2 and railing-1, run 52's strafe-r | SDR | 0 to 426 | 19 to 15308 | 55 / 64 to 996 / 998 | the same |

  Of the 32400 blocks of a 4K frame the drives mark 16 to 64% (tri-d01 the most), the chases 2 to 7%, the scenes on foot
  0 to 3%. The marks exceed the blocks read by under 2%.

- **Negative controls** (`--neg`, on the fuzz cases at 1000 x 604): thirteen, twelve kernels with one change each and
  the missing clear; twelve caught, light4's mark not, as proven. A kernel control must make the picture differ or leave
  a read block unmarked.
  - Caught:
    - each of light16's five marks dropped (x, x + f, x - f, x + v, x - v);
    - every 2 x 2 mark shrunk to its upper row;
    - every 2 x 2 mark shrunk to its left column;
    - the zone's still test 1% tighter than the apply's;
    - the bound at 1.0 (on only from |v| max(rs) 8, where the apply goes on from 6.4 and (1) holds from 6.96);
    - the apply's group gate on the block half a block on;
    - the mean's gate on the next block's bit.
  - Not caught, as proven: light4's mark dropped.
  - The list without the bitmap's clear (the second of two cases on the first's bitmap) is caught at the bitmap: it
    differs from the second case's own. A missing clear only adds bits, so the picture cannot show it; it would cost the
    gain, not the picture. `vg_clear` is bounded by its push constants (512 x 3 words), so its one group row clears
    exactly those three rows.

### check-fg.py

- **Stage `placeneed`.** The bitmap (item `placeneed`, whole) is captured with the place stages, and the stage is judged
  whenever `place` is.
  - It runs `pxl_place_need_strict`, a PC-only kernel: the apply's first tests as the apply runs them, with its
    thresholds, (6) only at the first place where (1) holds. The console's need pass is 1% looser and tests (6) at every
    place, so the PC's bitmap lies inside the console's whatever the two round. Like the place stages it runs without the
    HUD layer, so it holds where the window has no HUD.
  - Its field entries are cleared at every render texel one of whose display pixels the capture does not determine
    (`placeneed_alive`: the field, then the dilated vectors and depths at the places up to the zone, a place within
    0.01 px of a texel's edge read on both sides, the walk ending at a place only where (1) holds there by a margin, and
    only a pixel beyond the screen). So its bits come from determined pixels alone.
  - A first form walked as the console's need pass does (every place, the apply's thresholds). On run 62's drive-4
    through int23mp's window it marked nothing: below a vehicle the walk goes on past it and out of the window, so every
    pixel where the rule fires was undetermined.
  - Rule `needbits`: every block it marks must be marked on the console. The console may mark more: pixels outside the
    window mark blocks inside it.
  - No block marked by the PC: inconclusive. On foot the rule never acts, so an on-foot capture can show only that the
    passes ran. **The gate's proof on the console needs a capture while driving, so it needs the owner.**
- **`placemean`** compares only the blocks the captured bitmap marks.
- **`place`** runs `pxl_place_gate` on the captured bitmap, as the console ran it.
- **Self-test** (`FG_PLACEGATE=1`): the simulated console runs the gated passes on block light filled first with finite
  lights. The synthetic scene then has small patches that stand still on screen at the background's depth, so that
  blocks are marked (295 by the PC, 418 on the simulated console). A new fault, 40% of the bitmap's set bits cleared after
  the need pass, must fail `placeneed` only.

- **Results:**
  - The synthetic self-test, SDR and `--hdr`: the clean capture passes every stage, each of the 17 faults fails its own
    stage and only that (`placemean` and the flag fault `placemean`, `place` `place`, `placeneed` `placeneed`).
  - Run 62's drive-4 (an SDR `in` capture) through int23mp's manifest, SDR and `--hdr` (its frames as PQ codes), with the
    faults `placemean`, `placeflag`, `place` and `placeneed`: the clean capture passes, each fault fails its own stage
    and only that.
    - `placeneed`: the PC marks 2792 blocks (2791 in HDR), the simulated console 13213 (40.8% of the grid), none of the
      PC's missing.
    - `placemean`: 41276 of the 41756 determined `place4` blocks marked, every compared one by the rule.
    - `place`: 575708 pixels compared, every one equal; the rule changed 123250 of them (252932 in HDR) on both sides,
      so the gated apply was judged where it acts.
  - With the gate off (int22's options: the synthetic self-test, and drive-4 through int22mp's manifest) every stage
    passes and each fault fails its own stage, as before.

### What it should save (estimates from the kernels, not measured)

`kstats.py` (ACO's figures, every block counted once):

| kernel | VGPRs (before scheduling) | waves a SIMD | code bytes | instructions | VALU | VMEM | ACO latency |
|---|---|---|---|---|---|---|---|
| `pxl_place_mean_hud_fast` | 64 (17) | 16 | 2852 | 501 | 330 | 7 | 1319 |
| `pxl_place_mean_hud_gate` | 64 (17) | 16 | 2896 | 510 | 330 | 7 | 1058 |
| `pxl_place_hud_fast` | 64 (40) | 16 | 3964 | 734 | 550 | 37 | 1192 |
| `pxl_place_hud_gate` | 64 (40) | 16 | 4016 | 745 | 550 | 37 | 994 |
| `pxl_place_need_hud` | 64 (43) | 16 | 8284 | 1459 | 943 | 13 | 2455 |

The need kernel's code is large, but most of it is the marks, which a wave runs only where one of its pixels passes.

Memory round trips a pixel:

| path | `pxl_place_need_hud` | `pxl_place_hud_fast` |
|---|---|---|
| no field entry, or the bound (standing) | 1 | 1 |
| (1) holds nowhere (turning, most pixels) | 2 | 2 |
| (1) holds somewhere | 3, then the marks in LDS | 3 (6 where relit) |

- **The gated passes** add one scalar load of the bitmap's word before anything else. A group whose bit is clear does
  only that.
- **The need pass** has two LDS barriers. A group zeroes and scans 1080 words of LDS at 4K, about 4 per thread each
  way. The zeroing is issued while the field's fetch is in flight.
- **The atomics** are one per non-zero word a group, without return.

| | int22 (measured, run 96) | `FSR_PLACEGATE=1` (estimated) |
|---|---|---|
| on foot, standing | mean 0.636 + apply 0.105 = 0.74 ms | need about 0.1 + gated mean and apply about 0.03 each = 0.16 ms |
| on foot, turning | 0.645 + 0.282 = 0.93 ms | need about 0.25 + 0.06 = 0.31 ms |
| driving (lab drives: 16 to 64% of the blocks marked) | 0.93 ms and more where relit | from about 0.5 to about the same |

- On foot (0 to 3% of the blocks marked) that saves about 0.6 ms a list.
- While driving the gain shrinks with the marked share. At 64% the mean pass still costs about 0.4 ms and the need pass
  0.25, so the list is about as long as int22's.

### Builds

int23 is int22's defines plus `FSR_PLACEGATE=1`. Each build passed listlint and its selftest (20 faults caught); the
blob files were restored afterwards.

| build | defines | sha256 | list words | images | sequence |
|---|---|---|---|---|---|
| int22 (rebuilt) | as in "Cheaper place passes" | 436cd52b11a4 | 2606 | 204.2 MiB | 208 MiB |
| int23 | int22 + `FSR_PLACEGATE=1` | d087edb5917e | 2670 | 204.2 MiB (the bitmap in F1[0]) | 208 MiB |
| int23mp | int22 + `FSR_PLACEGATE=1`, `FSR_CAP=pair,placemean,place FSR_WIN=704x344 FSR_WINY=952 FSR_PROF=1` (int22mp's) | a50fd7a98600 | 4164 | 202.3 + 17.7 MiB of captures: the 220 MiB exactly | 224 MiB (a 256 MiB cut) |

int23's lists are 64 words longer than int22's: the bitmap's clear and the need pass, each with its barrier. int23mp's
capture section also copies the bitmap (64 x 17 words).

### On the console (run 96, int23mp, HDR, on foot at the deck house, evening)

int23mp was sent with the game closed and armed at t=36. It then ran about 5.5 hours by the log, mostly in the game's
idle camera with nobody at the controller:

- 1994 ten-second lines, every one all fresh. No failed check.
- The gate showed the current frame at the idle camera's cuts.
- The list's 10-second means were 5.74 to 6.84 ms (median 6.01).
- The game's 30-second means were 33.3 to 35.8 ms a frame (median 33.9).

Profiles (`check-prof.py`, about 200 lists each), at the same place as int22mp's:

| | int22mp standing | int23mp standing | int22mp turning | int23mp turning |
|---|---|---|---|---|
| list total | 6.445 ms | 6.137 ms | 7.142 ms | 7.128 ms |
| place passes | mean 0.636 + apply 0.105 = 0.74 | need 0.228 + mean 0.062 + apply 0.060 = 0.35 | 0.645 + 0.282 = 0.93 | 0.416 + 0.070 + 0.064 = 0.55 |

- **The place passes are about 0.39 ms cheaper on foot, standing and turning.** The gated passes cost what was
  estimated.
- **The need pass costs about twice its estimate** (0.23 / 0.42 ms against 0.1 / 0.25), so the saving is about 0.4 ms a
  list, not 0.6.
- **The turning list total gained only 0.014 ms.** The two turns differ: `fi_interpolate` took 1.87 ms against 1.76, and
  the game field 0.76 against 0.69. With `FSR_BARRIER=lean` the clocks of one group overlap, so compare list totals
  taken at the same motion.
- **While driving int23 may cost more or less than int22** (not measured). With the need pass at 0.42 ms, at 64% of the
  blocks marked the gated mean pass would take about 0.4 ms and the apply about 0.2: about 1.0 ms against int22's 0.93.
  At 16% it would be about 0.6, so 0.3 ms cheaper.

One capture at a turn (with `fsr_cap_norebuild`; `place` equal everywhere, so no box of LPZ's lay in the window), judged
with `check-fg.py --hdr`:

- **`placeneed` ok.** The bitmap's 32400 texels were compared. The PC marks 20 blocks from the pixels the capture
  determines and the console 808 (2.5% of the grid; pixels outside the window mark blocks inside it). None of the PC's
  blocks is missing on the console.
- **`placemean` inconclusive.** 704 of the 41756 determined `place4` blocks are marked: 98.30% equal, 100% by the rule.
  Of `place16`, 44 blocks are marked, every one equal. That is too few blocks for a verdict.
- **`place` ok.** All 654941 compared pixels are equal. The rule changed none of them (on foot), so only its early
  returns were compared.

So the three kernels run on the console and write what the PC's do on foot. Two things need a capture of int23mp while
the owner drives:

- whether the bitmap holds every block the apply reads where the rule acts;
- what the list costs then.

int22 stays the play build.

### On v1.1.1 (int32g, int32gp; 2026-12-07, PC only)

int32g is v1.1.1 (int31b) plus `FSR_PLACEGATE=1`; int32gp adds `FSR_PROF=1`. The place kernels are int23's, byte for byte,
and one kernel set serves both sequences of `FSR_RES_PCT=toggle`. Not run on the console.

**The bitmap's memory** (`listlint.py`, which decodes every list of both sequences):

- In int32g, F1[0]'s memory (image 24, 480 x 270 `16_16_SINT`, 768 KiB) is touched in each of the six FSR lists, at 60% and
  at 50%, by four passes and nothing else: the bitmap's `vg_clear` (w), the need pass (rw), the gated mean (r) and the gated
  apply (r). No CP packet and neither "game only" list touches it. In int31b nothing touches it.
- `--memory <image>|need` prints that report. `placegate_check` runs in every build with the gate. A list fails unless:
  - those four passes touch the memory once each, in this order and with that access, outside the capture section;
  - the clear covers 8 x ceil(H / 16) words;
  - in the capture section only the gated passes or a capture copy read it.
- The selftest injects five more faults, all caught (25 in all): each of the three barriers between the four passes removed,
  the clear left out, another pass's buffer moved onto the bitmap.
- The clear's third binding is the `DUMMY` buffer every `vg_clear` zeroes 8 words of.
- The images stay 205.4 MiB at 60% and 171.6 MiB at 50%, and the pool cut 256 MiB.

**The block light outside the marked blocks** is the other memory whose contents the gate changes. `--memory 55`
(`pxl_mean`'s memory, which holds `place4` and `place16`) gives the same order in every FSR list at both sizes:

- `pxl_mean_rgb_ov` (w), then `pxl_apply_rgb` (r), `pxl_band` (r), the gated mean (w) and the gated apply (r);
- no "game only" list touches it.

`pxl_mean_rgb` writes every texel of its 1920 x 540 image in every list: 120 x 68 groups of 8 x 8 for 960 x 540 blocks, two
texels each, unconditionally. `place4` and `place16` lie in its 64 KiB blocks 0 to 77 (block rows 0 to 5, inside its 540
rows). So what the gated mean leaves stale is overwritten before any other pass reads it, as in int31b.

**The lists.** Against int31b's, every dispatch of listlint's dumps compared with the memory each binding touches as
image offsets, the push constants and the barrier after it:

- the bitmap's clear and the need pass are added, each with a lean barrier;
- the mean pass and the apply take their `_gate` kernels;
- the barrier after `pxl_band` goes, since the clear does not touch what the band wrote and the clear's own lean barrier
  drains both.

Nothing else changes. The lists are 2933 words (int31b 2869), with 129 passes. The barriers after the passes are 18 none,
47 lean and 12 full (int31b 17 / 46 / 12). listlint is clean at 60%, at 50% and for both `--res`.

**Byte identity.** The tree builds v1.1.1 without `FSR_PLACEGATE` (7b16daa5) and the normal build (86478f3e). The `FSR_PROF`
fix this needed is a4ecdf1 (`g_fsr_prof_state`).

**The picture** (`check-same.py placegate` on lavapipe: the ungated passes against the gated ones, every pixel of the
picture, and the bitmap against the blocks the apply really reads). New options:

- `--chain v111` runs fichain with v1.1.1's options. Those are int18's plus `pxsplit`, `hudcoarse`, `place`, `stillland=3`,
  `straddle=2` and `uimotion`: 41 passes, `fi_interpolate`'s `_straddle2_uim` kernel and `ui_draw`.
- `--render50` resamples a scene's render inputs to half the display size (nearest texel, the vectors scaled).
- `--small50` adds fuzz cases at 1000 x 604 rendered at 500 x 302, a size the negative controls take.

Results:

- **Lab scenes**, v1.1.1's chain, both kernel sets: 13 scenes at 60% and the same 13 at 50%. Every picture is equal and
  every block read is marked. The marked share is of the 32400 blocks, for the HUD kernels; the rows at 50% are the same
  captures resampled.

  | scene | 60%: read / marked | relit | 50%: read / marked | relit |
  |---|---|---|---|---|
  | run 62's drive-1 to drive-6, drive-4 in PQ | 5284 / 5325 (16.4%) to 13099 / 13159 (40.6%) | 72903 to 215155 | 5181 / 5235 (16.2%) to 12999 / 13082 (40.4%) | 71911 to 217831 |
  | tri-d01, tri-d03 | 20602 / 20792 (64.2%), 19214 / 19329 (59.7%) | 280769, 1248979 | 19526 / 19751 (61.0%), 19291 / 19402 (59.9%) | 280311, 1250945 |
  | chases (car, truck), run 69's sky-r2 | 991 / 993 to 1800 / 1800 (3.1 to 5.6%) | 16 to 139 | 978 / 978 to 1798 / 1798 | 24 to 110 |
  | run 93's night1 (HDR) | 0 / 0 | 0 | 0 / 0 | 0 |

- **Fuzz:** placefast's inputs (`--fuzz 12 --big 2 --big50 2 --small50 6`), 22 cases for each kernel set, every picture equal
  and every block read marked. The cases: 6 at 1920 x 1080 and 6 at 1000 x 604 at 60%, 2 at 3840 x 2160 rendered at
  2304 x 1296, 2 at 3840 x 2160 rendered at 1920 x 1080 (31% to 69% of their blocks marked) and 6 at 1000 x 604 rendered at
  500 x 302 (0% to 96%). In all: 4630762 pixels relit, 9560399 past (6), 127230 blocks read and 130263 marked of 414576.
- **Negative controls:** the thirteen of int23, run twice: with the fuzz above, and with `--small50 6` alone, so every
  control meets only 50% cases. Both runs give int23's verdicts: twelve caught; light4's mark not, as proven.
- **The `_fast` kernels at 50%** (`check-same.py placefast --big50 1 --small50 6 --neg`), which v1.1.1 runs and the gated
  ones are built on: 28 cases equal, all 7 negative controls caught.

**What none of this exercises:** a MOVING UI tile. The scenes' synthetic HUD stands still on screen, so `_uim` and
`ui_draw` act as without UI motion. The place kernels bind nothing of the UI motion (their bindings: the field, the
vectors, the depth, the mask, the frames, the picture, the HUD layer, the kept coverage, LPZ's UI words, the block light and
the bitmap). The claim "the same picture" rests on the fuzz, which takes any picture. `ui_draw` runs after the place passes
on the same picture.

**What it should do while driving** (estimated, not measured; it may make the list longer). Only the place passes change.
From run 96's turning profiles (int22mp against int23mp, about 2.5% of the blocks marked):

- the ungated mean and apply together: 0.645 + 0.282 = 0.93 ms;
- the gated mean and apply with almost nothing marked: 0.071 + 0.064 = 0.14 ms;
- the need pass: 0.416 ms.

With a share f of the blocks marked, the gate saves about S(f) = 0.79 (1 - f) - N, where N is the need pass's cost while
driving. N was measured only on foot (0.23 standing, 0.42 turning). While driving its marking path runs for 0.6 to 3.3
million pixels a frame (the lab drives' pixels past (6)), so N is probably larger. Break-even is f = 1 - N / 0.79: 47% at
N = 0.42, 30% at N = 0.55, 11% at N = 0.70.

| marked share | N = 0.42 | N = 0.55 | N = 0.70 |
|---|---|---|---|
| 16% (drive-5) | 0.24 ms saved | 0.11 saved | 0.04 lost |
| 29% (drive-1, drive-3) | 0.14 saved | 0.01 saved | 0.14 lost |
| 40% (drive-2, drive-4) | 0.05 saved | 0.08 lost | 0.23 lost |
| 62% (tri-d01, tri-d03) | 0.12 lost | 0.25 lost | 0.40 lost |

- **At 50%** the place passes cost about the same: they run on display blocks and pixels, and only the vectors and depth
  they read are smaller. The lab's shares come out within 3.2 points of 60%'s. But those are the same captures resampled, one
  vehicle (a pickup), so they say nothing new about other vehicles or roads.
- **On foot** it saved 0.39 ms a list in run 96 (int23mp: 0.74 -> 0.35 standing, 0.93 -> 0.55 turning).
- **While driving** expect between about 0.25 ms saved and 0.4 ms lost, likely near zero on roads like run 62's. That is
  not enough to bring 60% to 33.3 ms while driving.
- **int32gp's profile decides.** Compare the sum of passes 90 to 94 (`pxl_band`, the clear, the need pass, the gated mean
  and apply) with passes 90 to 92 of int32p (v1.1.1 + `FSR_PROF=1`, the same lists otherwise). In int32gp `pxl_band` ends
  without a barrier, so its time lands on the clear's line. Compare list totals only at the same place and motion.

## The plate's lower edge in a turn (FSR_STILLLAND)

2026-12-04; int24 on the console in run 97 with the owner driving ("On the console" at the end of this section). The play build int22 still draws the lower corner of the followed pickup's
licence plate wrong in fast turns: in run 90's HDR captures 6 and 7 (int8m, which has `FSR_STILLFIELD`) the generated
plate's lower edge is stepped and a block of another shade sits below it ("2. The plate's lower rim and the road under
it" under "The licence plate").

### The diagnosis

Stock `fi_game_motion_vector_field` scatters the road that comes out from under the vehicle half way into the vehicle's
outline, with its current depth, which is nearer than the vehicle's rear. So the road's entry is written over the plate's
lower edge. `FSR_STILLFIELD` (`ffx-stillfield.patch`) was made against exactly that. Here it misses for two reasons:

- **(a) The still test looks at the wrong texel.** It asks whether the current frame shows a still thing at the target
  texel. In a turn the vehicle slides on screen by about 0.1 of the road's motion (in captures 6 and 7 the plate moved
  18 and 27 px a frame, the road below it 185 and 219). So at the target texel the current frame already shows road,
  though the vehicle covers it half way.
- **(b) The colour test is absolute.** The road counts as come out from behind the vehicle only where the previous frame
  at the road's vector differs from it by more than 0.06 in a channel. In HDR a shadowed road and the dark underside of
  the car differ by less.

### The change (`ffx-stillland.patch`, `FSR_STILLLAND=1`, `2` or `3`)

`ffx-stillland.patch` goes on top of `ffx-stillfield.patch`. The still thing it reasons about is the one this pixel's
surface came out from behind: the current frame's texel at the place the surface had in the previous frame (the pixel
moved by its vector), with that texel's half vector. It counts as still by `FSR_STILL`'s rule: its half vector is shorter
than 0.15 of the pixel's and more than 4 render pixels different. `FFX_FRAMEINTERPOLATION_STILL_FIELD_LAND` holds two
bits:

- **Bit 1, a landing test (`StillFieldLands`).** No primary entry is written either on a target texel onto which a
  still texel's own half vector lands (within a texel), if that texel is not clearly farther (view depth at most 1.25
  times the pixel's). That keeps the half-way position of a thing that slides slowly on screen.
- **Bit 2, a relative colour test.** Where the absolute test says the surface did not come out from behind, it still
  counts as come out if the previous frame there looks more like the still thing now than like the surface: the
  largest channel difference to the current frame at the place that part of the thing has moved to (by the thing's own
  vector) is smaller than the one to the surface.

`FSR_STILLLAND=3` is both bits; 1 and 2 are one bit each. Same bindings as the kernel without it. The kernels are
`fi_game_motion_vector_field_edgefield_stillfield_land<k>`, and `..._land<k>_ov` with `FSR_OVCLEAN=1` (build.py's groups
`fiefsl<k>` and `fiefsl<k>ov`). Without the define every shader preprocesses to the same text as before.

### Measured on the PC (the prototype's numbers)

All of this is from the PC, on one vehicle (the owner's pickup). The console's captures are from builds before int22, so
int22's chain ran from the field on with the field recomputed in the window, and `FSR_PREVZ=6` read a stand-in kept
image (the window's depth and vectors moved back along their vectors), since those captures hold none.

- **Run 90's HDR captures**, mean error in 10-bit codes against the plate of both real frames moved half way:

  | capture | plate, int22 -> `FSR_STILLLAND=3` | lowest third of the plate |
  |---|---|---|
  | 7 | 4.00 -> 3.73 | 5.43 -> 4.62 |
  | 6 | 2.30 -> 2.23 | 4.81 -> 4.60 |

- **Run 62's SDR drives** (whole inputs), mean error in codes:
  - drive-4 (the plate 6.3 px a frame): the band across the plate's lower edge 4.57 -> 1.33, the lowest third 2.30 ->
    0.61, the plate 3.40 -> 2.85;
  - drive-1 (7.1 px): the band 11.39 -> 8.03, the lowest third 5.12 -> 2.74, the plate 4.02 -> 3.25;
  - drives 2, 3, 5 and 6: unchanged, or within 0.07.
- **Synthetic chase scenes with a true mid frame** (`out/keep/run89/tpv.py`; per shape three motions and three slides
  of the vehicle). Pixels more than 24 codes off, summed over each shape's nine scenes:

  | shape | int22 | `FSR_STILLLAND=3` |
  |---|---|---|
  | car | 105560 | 47399 |
  | motorbike | 50466 | 27028 |
  | truck | 274575 | 73617 |
  | boat | 111820 | 63906 |

- **On foot** nothing changes. h61, sh61, nf36, sh120 and shv60 are bit for bit as before. The pole passing the
  character is a little better: pole61 184 pixels better and 1 worse by more than 24 codes, pole61n 127 and 1. Of run
  69's on-foot captures, sky-r2 changes 84 pixels by more than 24 codes, sky-r1 14, run-1 4, and the railings, the beach
  and the water none.
- **Bit 1 does most of it.** On run 62 bit 1 alone gives bit 3's plate numbers on drives 1 and 4. Bit 2 alone changes
  drives 2 and 3 a little: 137 and 3 pixels by more than 24 codes, the plate's means within 0.07. Of drive 2's 137, the 59
  that move with the plate come nearer the reference in 57; the other 78 lie left of the plate, where nothing is judged.

### Regressions and limits

- **Up to 230 pixels a scene got worse by more than 24 codes**, mostly where the vehicle slides:
  - boat-140-s6 230, an 8-row line along the hull's edge (display rows 1616 to 1623);
  - truck-140-s6 100, car-60-sx 78, car-140-s6 73, truck-60-s6 45;
  - every other scene 0 to 18.
- **Run 62's drive-6 is a wash:** 159 pixels change by more than 24 codes. Of the 76 that move with the plate, 39 come
  nearer the reference and 37 go farther (their error 16.9 -> 17.2); the other 83 lie beside the plate.
- **Most of the error at the plate stays.** In capture 7 the plate is 3.73 codes off, and the lowest third 4.62.
- **The evidence is thin.** One vehicle, a stand-in kept image, HDR captures of older builds with the field recomputed in
  the window (entries scattered from outside it are missing), and synthetic scenes.
- **lavapipe is not deterministic on some captures.** On four HDR captures (run 75's g4brm-2 and -4, run 76's z1m-4 and
  -6) int22's own field kernel gave different fields in two lavapipe runs on the same inputs (461 to 4246 texels of the
  window). On run 90's captures 6 and 7 and on run 75's 1 and 3 two runs agree. Not looked into.

### The proofs (PC)

- **(a) Without the define nothing changes.** int22's defines give int22's ELF again (436cd52b11a4) with the new
  patch, groups and plumbing, and the same manifest and `lsfg_pipe_ft.h`. The patch applies with `ffx-ovclean.patch`
  before or after it.
- **(b) The kernels are the prototype's.** The plain kernels' SPIR-V (`_land1`, `_land2`, `_land3`) is byte for byte
  the prototype's. On lavapipe, through `check-fg.py`'s `run_stage` on run 90's capture 7 and through `fichain` on the
  synthetic car-60-s6, `_land3`, `_land3` again and `_land3_ov` give the prototype's field in all 2985984 texels.
  `_land3_ov` ran on a chain recorded with `FSR_OVCLEAN`, with its marks and saves zero, so no box was involved. With a
  box it is untested. By the code, bit 2 compares the previous frame's colour the field pass already read (in `_ov`
  through `ffx-ovclean.patch`'s clean read) with one new sample of the current frame, which holds no box of LPZ's.
  `_stillfield_ov` equals `_stillfield` too. `_land3` differs from `_stillfield` in 1100 texels on capture 7 and 8312
  on the scene.
- **`check-fg.py`'s `field_variant` tells the two kernels apart.** Run 90's capture 7 was judged through int8m's
  manifest with `"stillland": 3` and the stage gfield alone:
  - as captured (the console ran `_stillfield`), FAIL: in the 1047 determined cells where `_land3` and `_stillfield`
    differ (render rows 1070 to 1118), the console agrees with `_land3` in 0.00% and with `_stillfield` in 100.00%;
  - with those cells set to the PC's `_land3` output, ok: 100.00% and 0.00%.
  - Left out of `gfield_model` are the cells where `_land3` differs from `_stillfield`, and also where it differs from
    `_edgefield` (3132 cells more here), since the model has neither option.
- **(c) listlint passes on both builds,** and its selftest catches 20 faults on each.
- **`check-fg.py`'s old paths are unchanged.** Run 90's capture 7 through int8m's own manifest (no `"stillland"`, stage
  gfield) gives the same lines with the new and the old `check-fg.py`: `_stillfield` against `_edgefield` in 3132 cells
  at 100.00% / 0.00%, and `gfield_model` 99.9730%. The synthetic selftest with the faults `gfield` and `stale` passes.
- **`check-fg.py --selftest` with int24m's manifest** (run 62's drive-4 inputs, `--hdr`): the clean capture passes, its
  kernel variant line at 100.00% / 0.00% in 933 determined cells (render rows 1078 to 1109), and the faults `gfield` and
  `stale` fail `gfield`. Two faults are not caught: `ofodd` and `interp`. That is the capture set and window, not the
  kernel. `ofodd` is judged only on a capture of the optical flow, which int24m does not hold. `interp`'s fault adds three
  codes in display rows 720 to 990 and columns 1280 to 1760, above the window (rows 1600 to 2032). Any build with this
  window would show the same.

### The cost (static figures, not measured)

`kstats.py`:

| kernel | VGPRs (before scheduling) | waves a SIMD | code bytes | instructions | VALU | VMEM | ACO latency | inverse throughput |
|---|---|---|---|---|---|---|---|---|
| `..._stillfield_ov` (int22) | 48 (33) | 16 | 5640 | 990 | 627 | 49 | 10023 | 1536 |
| `..._stillfield_land3_ov` (int24) | 64 (40) | 16 | 6812 | 1229 | 788 | 59 | 12657 | 1795 |
| `..._stillfield_land1_ov` | 64 (40) | 16 | 6720 | 1213 | 777 | 58 | 12011 | 1779 |
| `..._stillfield_land2_ov` | 64 (39) | 16 | 5880 | 1040 | 666 | 51 | 10624 | 1609 |

- **Every pixel** that writes a primary entry fetches one dilated vector more (at the place the surface had). With no
  motion that is its own texel, already in the cache.
- **The landing test** fetches a vector and a depth for each of the four bilinear targets. It runs only where the
  surface came out from behind a still thing and the old still test did not hold, which on foot is almost nowhere.
- **The relative colour test** samples the current frame once, only where the thing behind is still and the absolute
  test said no.
- **Occupancy does not change:** 16 waves a SIMD at 64 VGPRs.
- **Estimate.** int23mp's profile (run 96) has the field pass at 0.52 ms standing and 0.76 turning. The static inverse
  throughput is 17% higher, which as an upper bound gives +0.09 / +0.13 ms. Expected: about +0.03 to 0.09 ms standing
  and +0.05 to 0.15 ms turning or driving.

### Builds

int24 is int22's defines plus `FSR_STILLLAND=3`. int22's defines are int18's plus `FSR_PXSPLIT=1 FSR_HUDCOARSE=1
FSR_PLACE=1 FSR_PERF2=1 FSR_PERF3=1 FSR_CAP=pair` (its log's first line on the console). The blob files were restored
after each build. The first log line ends `..., FSR_STILLFIELD=1, FSR_STILLLAND=3, ...`. Script:
`out/keep/run97/build22.sh <name> [defines]`.

| build | defines | sha256 (first 12) | list words | images | sequence |
|---|---|---|---|---|---|
| int22 (rebuilt) | int22's | 436cd52b11a4 | 2606 | 204.2 MiB | 208 MiB |
| int24 | int22 + `FSR_STILLLAND=3` | 2438b9573eb0 | 2606 | 204.2 MiB | 208 MiB |
| int24m | int24 + `FSR_CAP=pair,gfield,interp FSR_WIN=640x256 FSR_WINY=960` | cec3bb480737 | 3458 | 219.8 MiB | 222 MiB (a 256 MiB cut) |

int24's manifest differs from int22's only in the field kernel's name and `"stillland": 3`. Its barrier plan and list
words are int22's.

int24m's window is render x 832 to 1472 and y 960 to 1216 (display 1088 x 432 at (1376, 1600)). That is the largest
`gfield,interp` window under the 220 MiB. 1152 x 288 (int8m's) needs 229.2 MiB, and 768 x 224 needs 220.2. On the older
drive captures' inputs (int8m's wider window), `_land3` and `_stillfield` differ in render rows 970 to 1207 and columns
805 to 1462, and this window holds only part of that. Counted are the texels more than 93 render pixels inside it (the
road's largest half vector seen, so that a cell's sources lie in the window):

| capture | inside | of |
|---|---|---|
| run 90's 7 | 1091 | 1100 |
| run 90's 6 | 696 | 1337 |
| run 90's 4 | 0 (51 at 64 px) | 274 |
| run 75's 1, 2, 3, 5 | 239, 188, 404, 582 | 251, 4453, 558, 708 |

`check-fg.py` tells the two kernels apart only with at least 100 determined cells where they differ (`dm_min`). A capture
with the vehicle lower or farther to a side may read "not told apart", which is said, not a failure. `disocc` is not
captured, because with `FSR_PREVZ=6` `check-fg.py` judges it only with a capture of the kept image (`FSR_CAP=prevz`), for
which there is no room.

To judge an int24m capture taken while driving in a turn, use `fsr_cap_norebuild`:
`LSFG_FSR_DIR=out/fsr-int24m tools/fsr/check-fg.py <capture folder> out/fsrtest_int24m_manifest.json --hdr` in the
`ps5fg-shaders` image. For `gfield`, the kernel variant line must say the console agrees with `..._land3` in at least
90% of at least 100 determined cells. On foot, or where the vehicle does not slide, the two kernels do not differ:
"not told apart".

### On the console (run 97, int24, HDR, the owner driving in sun)

2026-12-04 afternoon. int24 (sha 2438b9573eb0) was sent by hand with the game closed. The owner drove the pickup for about
seven minutes and made eight recordings (`out/keep/rec/owner-i/i1` to `i8`; the analysis in `ana/`).

- **Log.** Armed at t=36. 44 ten-second lines, no failed check, a clean close (`game closing ... generated=13695`,
  `session ended (rc=0)`). In 16 lines some lists had no fresh copy (7 to 157 of about 320): the console's Create menu,
  opened for the eight recordings' starts and stops. The last two lines (all lists without) are the 20 s before the close.
  The gate showed the current frame there.
- **Cost.** In the 24 lines with every list fresh (driving), the list's mean is 6.3 to 8.3 ms (7.3 on average; standing
  at the start 6.4), its maximum up to 9.9 ms. The last line before the close reads 10.3 ms, with no fresh copy at all.
  The game 33.7 to 36.6 ms a frame with frame generation on, 11 to 84% of its frames late.
- **The owner's verdict.** "im Schatten sieht man noch vereinzelt ghosting/balken/flickern". The shadow as a whole stays in
  place.
- **The clips, frame by frame.** The main artefact is a light wedge cut into the lobe of the cab's shadow beside the
  vehicle ("the notch"). It is in no game frame and flickers at 30 Hz: about 21 events a second, in about 60% of the
  generated frames. Next are lane markings ghosted inside the shadow (about 3.4 a second). A copy of the rim or the
  exhausts below the bumper is rare.

### The notch in the shadow's lobe (PC, run 97)

It is reproduced on run 62's SDR drives 2, 4 and 5 through int24's chain, and on the lab's tri-d01 to d03, in SDR and PQ.
Its shape and place are those of the owner's clips (the same pickup, the cab's shadow lobe). No HDR capture covers the lobe:
the windows of runs 75, 76 and 90 lie behind the vehicle. Scripts and tables are in `out/keep/run97/notch/`.

**Which pass.** Stock FSR's game-vector blend in `fi_interpolate` writes it, and the later passes leave it. On drive-2
(blocks lighter than both frames by more than 8 codes):

| chain | light blocks > 8 | > 16 |
|---|---|---|
| int24, int22 | 1039 | 316 |
| without `FSR_STILLLAND` and `FSR_STILLFIELD` | 1033 | 316 |
| without `FSR_PLACE` | 1247 | 392 |
| without `FSR_LIGHT` | 1804 | 753 |
| without `FSR_LIGHT`, `FSR_PXLIGHT`, `FSR_PLACE` | 3578 | 1940 |
| g1 | 3629 | 1964 |
| stock FSR | 3611 | 1736 |

So `FSR_STILLLAND` neither causes nor touches it, and the options added after g1 remove about two thirds of what stock FSR
draws there. No option removes the notch itself.

**The mechanism.** The lobe is a still shadow that is narrower along the motion than the vector (about 180 pixels a
frame there). Both game samples land on sunlit road on either side of it, and they agree with each other. The light rule
therefore stands down: where both frames are painted with the same light (44% of the pixels there), or with a margin of
about 0, the blend of two sunlit samples is drawn into the shadow. The earlier hypothesis is refuted: the path test does not
fail there (its stillness is about 1), and `FSR_PLACE` plays no part.

**A candidate, not taken ("st6", `FFX_FRAMEINTERPOLATION_LIGHT_STRADDLE=3`).** The light rule in `fi_interpolate` is
extended, with no new pass and no binding. Where both samples are painted, the distance of their light from the still
light here becomes a margin of its own. Three tests on the frames' own pixels confirm it:
- each sample's place is still;
- the pixel's previous place, a whole vector away, differs in light the same way;
- the two frames' own pixels here agree better than the moved pair.

Its patch is kept in `out/keep/run97/notch/work/straddle_st6.diff`.

| scene | int24 → st6 |
|---|---|
| run 62 drive-1 to 6 (notch blocks) | 1320 → 1319, 83 → 26, 130 → 107, 126 → 73, 120 → 110, 80 → 80 |
| tri-d01 / d02 / d03, SDR (pixels over 8 codes better / worse) | 15851 / 3, 5327 / 19, 11043 / 16 |
| the same in PQ | 11605 / 14, 1114 / 13, 9249 / 31 |
| tri-foot1, SDR / PQ | 1 / 54, 0 / 37 |
| synthetic vehicles (16 of the 36 scenes) | none worse at 24 codes |
| synthetic fence at 61 px (h61, sh61, pole61) | about 2800 to 3200 pixels worse by over 24 codes |
| run 69's on-foot captures | up to 392 pixels changed by over 8 codes (railing-2: light slivers on the posts) |

On the drives the plate, the ring, the band and the lowest third stay the same bit for bit.

- **Why it was not taken.** It harms a fence that moves about 0.88 of its period a frame over a background that moves
  otherwise. The synthetic scenes show it, and so does railing-2 on real footage. At those pixels the light looks exactly
  like the cure's (moved difference about 0.47, stillness here about 0.07), so no further light threshold separates them
  without losing drive-5.
- **Repair quality and cost.** The cure is partial, and the repaired edge of the lobe is ragged. Its cost is not shown
  either: the early exit goes, and the light here is read on 58 to 99% of the pixels in place of 14 to 26%. ACO's inverse
  throughput is +11%, the registers and waves unchanged.
- **What could separate the two.** The depth of the surface the current frame shows here, against the field entry's depth:
  ln ratio 0.06 to 0.09 at the drives' cure pixels, 0.36 at h61. That needs a second gate bit from the mask pass. The
  bound would rest on one pickup and one synthetic scene, so it is not built.

**Decision (the owner, 2026-12-04).** int24 is released as v0.3.0 with the notch as a known limit.

## The notch, integrated (FSR_STRADDLE=1 and 2, int25 and int26; runs 99 and 100)

2026-12-04 evening to 2026-12-05. The notch of run 97 (above) wants the light rule to act where both samples are painted
and agree, which st6 did and harmed fences with. The phase-1 work (`out/keep/run99/notch2/REPORT.md`) found the separating
test in the depth: not the ratio of the depth here to the field entry's (the cure needs |ln| up to 0.15 to 0.2, and at
that bound 31 to 100% of the fences' harm passes), but whether the dilated depth lies on one plane along the entry's
vector. The largest distance of the device depth from the chord d(t - h) to d(t + h), at 2K - 1 inner points, relative to
d(t): at K = 4 the drives' cure pixels sit at a p50 of 0.001, h61's harm at a p10 of 0.30.

**FSR_STRADDLE=1** (int25; `ffx-straddle.patch`, variant "g6"): st6's straddle term, gated by a second bit plane that
`fi_disocclusion_mask` writes. A bit is set where the field entry is valid and not inpainted, FSR_LIGHTZ's bit is set, the
dilated depth is above 0, both ends of the segment are on screen and the segment's deviation is at most 0.01 of d(t) at
K = 4; then an AND over cells of 1 x 2 texels. The plane lies behind hud_coarse's words in the light buffer (one word per
8 x 8 render texels; at 3840 x 2160 / 2304 x 1296 words 136256 to 182912 of F2[0]'s 196608), every word written every
list, so no clear and no binding more. Where the bit is clear the picture is int24's bit for bit.

| scene (against int24) | st6 | g6 |
|---|---|---|
| run 62 drives 1 to 6, notch blocks (int24 1320 / 83 / 130 / 126 / 120 / 80) | 1319 / 26 / 107 / 73 / 110 / 80 | 1320 / 26 / 107 / 73 / 110 / 80 |
| h61, sh61, pole61, wz11 to 13 (fences), worse | harm | 0 / 0 |
| wz11k9, wz13k9 (held out), worse > 24 | 1048, 973 | 0 / 0 |
| synthetic diagonal car / bike / truck / boat, better > 24 | 819 / 969 / 701 / 754 | 646 / 619 / 680 / 555, none worse > 24 |
| run 69 on foot, changed > 8 / > 24 (no truth): sky-l1, water-1, railing-2 | 222/93, 202/58, 297/148 | 57/3, 27/7, 3/0 |

"None worse" is not met on every scene with a truth (h90 6 pixels worse > 8, bike-diag-sx 8, tri-d03 16 / 5). On the
lab's tri scenes all of the cure lies inside the minimap box, so the cure's evidence is drives 2 to 5 (one pickup) and the
synthetic vehicles. The two kernels change (`fi_disocclusion_mask_atlas_dm_sil_still_lightz_prevzk_nd_straddle`,
`fi_interpolate_atlas_hudfall_lightz_slide_hc_straddle`), with the same bindings; their SPIR-V equals phase 1's, and int24
rebuilt with the integrated tools is int24 byte for byte. Static estimate +0.1 to 0.25 ms a list, not measured. Capture
stage `straddle` (the plane's words the window determines); int25m's window 768 x 192 at render row 840.

**int25 on the console** (run 99, HDR, the owner driving, about four minutes; `out/keep/run99/console/NOTES.md`): armed at
t=66, no failed check, a clean close; the list 6.86 to 7.65 ms (ten-second means), the game 35.0 and 36.9 ms a frame. The
owner: the notch still shows. run 97's detector on his clip `k1`: 17.0 events a second (int24 in run 97: 21.3), and 7 of 12
random events are a light stripe cut into the side mirror's shadow lobe beside the cab.

**The cause** (`out/keep/run99/notch3/REPORT.md`): g6's "moved" test takes the smaller of its two sides, the pixel's
previous place a whole vector away and its next place. At a shadow with parts a whole vector apart (the mirror's loop
beside the cab's shadow), one side always lands in shadow at both ends and reads 0, and the term is zeroed. On k1's own
frames (PQ codes as light), where the term exceeds 0.2, that test zeroes 49% of the shadow pixels and 100% of the lit ones. Run 62's drives hold no such loop; a
synthetic loop shaped like k1's (m80) reproduces it.

**FSR_STRADDLE=2** (int26; notch3's "mxa"): the larger side, unless the other side changed the opposite way by more than
0.1 (FSR_LIGHT's margin). Only `fi_interpolate` changes (`..._straddle2`, 9 instructions more inside the moved test's
branch). Loop box pixels over 24 codes: m80 4165 -> 969 (int24 5038), at a contrast matched to the console's block light
(SHADOW 0.65) 4821 -> 2587; held out m110 4237 -> 1314 (mx), mdrv 1995 -> 1061 (mx). About half of the loop at the
console's contrast: the 16 x 16 block light flattens 26-pixel arms. Its cost is specks on foot at fast turns, changes
against int24 without a truth, > 8 / > 24 codes: sky-r2 163 / 79 (a palm trunk's base), water-1 167 / 67, railing-1 129 /
24. FSR_WINX (the capture window's left render column) puts int26m's window (576 x 256 at render 1344, 768) on k1's loop.

**int26 on the console** (run 100, HDR, the owner driving; `out/keep/run99/res1080/console-NOTES.md`): armed at t=36, no
failed check. The owner, with PS Patch System's frame-rate unlock and 120 Hz output on: "almost perfect", only the game
"at times clearly under 30 fps". Neither int25m nor int26m was run, so the plane and the straddle kernels are not judged
against the PC on a console capture, and int25's own cost against int24 is still not measured.

## Invalid game vectors (FSR_MVCHECK=1, int25v)

ps5-mvfg saw the game's motion vector texture overwritten by its 1080p HUD target in every frame with the HUD up at a
render size of exactly 1920 x 1080, and at 1116p with the weapon wheel and hits (arctco's PR #153 to ps5-mvfg, then its
commit 6855168: `fi_mv_prep.comp`, `mvfg.comp` pass 0, `docs/fsr3.md`). Not seen here at 2304 x 1296. `mv_check.comp`
reimplements the test on the early copy FSR reads: one pass right before `fi_reconstruct_and_dilate`, 16 groups of 256
threads, every 8th texel at the cell's centre (288 x 162 = 46656 samples; 240 x 135 = 32400 at 50%). A sample is invalid
where either half is NaN or Inf or the vector is longer than 4000 render px; exactly (-10000, -10000), the game's own
marker in letterbox bars, is not counted. NaN and Inf count, unlike ps5-mvfg since 6855168 (PSSR on a PS5 Pro writes NaN
in normal frames; the base PS5's fallback upscaler wrote none in nine SDR and three HDR captures here). Each group
overwrites one word at `FSR_CP_MVCHECK` (no atomics, no clear). `gate_copy[_cut]_mv` sums them after FSR's passes and shows
the current frame, bit for bit, from 52 samples (36 at 50%: ps5-mvfg's 64 of its 320 x 180 cells, the same share); it
counts those lists and keeps the largest count, and the injector prints `fsr: mvcheck:` every 10 s. +29 words and one pass
a list, no image, no barrier.

On the console (run 100) no list reached the threshold, standing, driving and with the HUD up: the largest count of a list
1 to 5 of 46656 at 60% (int26), 2 to 4 of 32400 at 50% (int26r50, int27). So the copy taken right after the upscaler call
is not the HUD target at 1920 x 1080 either.

## The render resolution: 50% and the menu's toggle (FSR_RES_PCT, FSR_DEPTH=hook; run 100)

2026-12-05. The owner on int26 at 60%: almost perfect, but the game at times clearly under 30 frames a second. A 50% render
size (1920 x 1080) takes work from the game, not from the list. Research and implementation: `out/keep/run99/res1080/`
(RESEARCH.md, REPORT.txt), `out/keep/run100/int27/REPORT.txt`; the console's notes in
`out/keep/run99/res1080/console-NOTES.md`.

**FSR_RES_PCT=50** (int26r50): `-DFSR_RES_PCT=50` to all three payloads and to the sequence. boot3 patches TAA2U::Update to
0.5 whatever the config says, the injector pins `res_pct=50`, the menu shows "50% (fixed)". The render-size side (the copy,
the render-size images, the constants, the group counts) is built for 1920 x 1080; the optical flow and the display-size
passes are unchanged. Images 170.4 MiB (60%: 204.2), sequence 174 MiB, the pool cut pinned at 256 MiB. Thresholds in render
pixels are not rescaled: at 50% each covers 1.2 times the display distance it covers at 60%. On the PC, run 62's six drives
resampled to 1080p next to the 60% chain: no NaN or Inf, the same scene, 0.36 to 2.03 codes mean difference (drive-1's
foliage the most).

**The depth at 50%.** The scan's depth at 50% was 0xfb6fdb0000 (1920 x 1080), while the game hands its upscaler
0x105dd80000, also 1920 x 1080 and the scan's other candidate; at 60% the two are the same texture. **FSR_DEPTH=hook**
(int27): once a second the injector compares the upscaler's depth descriptor with the scan's choice; at 50%, after 3 s of
calls with the same descriptor, FSR switches to the scan's 32_FLOAT candidate of the render size at the upscaler's base
(tables and lists rebuilt, at most once in 30 s), and later scans prefer that base. At 60% it only says so. The depth is
still read at the flip, not copied: whether 0x105dd80000 holds this frame's depth at the flip in HDR is not shown (int27m's
`dilate` capture would show it; not run).

**FSR_RES_PCT=toggle** (int27, v0.4.0): both sequences in one payload, the 60% one exactly int26's and the 50% one exactly
int26r50's (`restoggle.py` refuses two that differ in anything but their sizes). The FSR menu's Advanced page flips
"Render resolution" between 60% and 50%; the config is written at once, and the size applies from the next game start,
because boot3 patches it in before the game's first frame. boot3 takes 50 or 60 from the config, without the key 60, any
other value 60 (logged). The injector reads TAA2U::Update's 18 bytes in the game before it asks for the sequence's memory
and runs the sequence for exactly the patch boot3 wrote; anything else sets up the 60% sequence and never arms the copy, so
frame generation stays off for that session. Not live: whether the game reallocates its render targets after a change of
TAA2U's scale is not known.

**On the console** (run 100, HDR, the owner driving; "patches" are PS Patch System's frame-rate unlock and 120 Hz output,
which lift the game's 30 fps cap; ten-second means with frame generation on):

| build | render | patches | game ms a frame | late | the list ms | new frames a second in the clips |
|---|---|---|---|---|---|---|
| int26r50 | 50% | on | 28.6 to 30.7 | 0 to 4.4% | 5.7 to 7.2 | 41 to 58 (120 Hz output) |
| int26 | 60% | on | 31.4 to 35.9 | 28 to 89% | 6.3 to 8.5 | 34 to 52 |
| int26 | 60% | off | 33.4 to 37.5 | 7 to 83% | 6.6 to 8.9 | 49 to 60, mostly 52 to 57 |
| int27 | 50% | off | 33.3 to 33.7 | 4.7 to 16.6% | 6.6 to 7.3 | 58 to 60 in every inner second |

Similar routes, not the same one. With frame generation off right after loading, the patched game took 22.7 / 27.4 ms at
50% and 26.0 / 29.6 ms at 60%. Standing, int26r50's list was 5.9 ms. Every copy armed at t=36 and no session had a failed
check; lists without a fresh copy came in menus (pauses, the console's Create menu for the recordings), where the gate showed
the current frame. In int27 the depth switch came at t=8 (`FSR reads 0x105dd80000 from now on ... the same words ... rebuilt
ok=1`), and int27's session ended with a clean close at t=231. Nothing wrong was seen in the clips' frames at the vehicle at
50%, but no capture judged them.

**The fall at int27's first start.** int27 was sent to a freshly restarted console (only RemoteEye running, config
`res_pct=50`); the launcher's boot3 finished (it saw the third buffer) and the injector was spawned, then the console went
down at the game's logo, before anything of the injector reached the disk (`out/keep/run100/crash-int27/README.txt`). The
cause is not known. int27's boot3 at 50% takes int26r50's path, which ran that morning. The owner asks whether Moonlight
streaming (ProsperoSunshine on the console) was the cause; not shown either way. The second start, without streaming as far
as known, ran. The kernel log at that start shows PS Patch System's patch server loading its PRX into the game even with its
patches off.

**Not shown:** int27's 60% half and a switch in the menu on the console; the depth at 50% at the flip; the owner's verdict
on the shadow at 50%; check-hud's selftest and check-copy at 1080p; the render-pixel thresholds at 50%.

## Floating markers (FSR_UIMOTION=1, int28b, v1.0.0; run 101)

2026-12-05 and 06. With `FSR_HUD=layer` every pixel the game's HUD layer covers is the current frame's pixel, so a marker
the game draws over a place in the world (a shop, a vehicle) stood at the current frame's place in every generated frame
and moved in steps at 30 Hz over a world that moves at 60 Hz. run56-fadeout2's console output also showed a grey patch
where the marker had been in the previous frame. The idea and the classifier are ps5-mvfg's UI motion (PR #163 by
VibePorter, Swordpdf/ps5-mvfg f590735, GPL-3.0-or-later), reimplemented here on the current HUD layer (reference -22), the
previous frame's coverage `hud_keep.comp` keeps (R8, half the display's size) and the copy of the game's vectors FSR reads.
Design: `out/keep/run100/uimotion/DESIGN.md`; implementation and proofs: `out/keep/run101/uimotion/REPORT.txt` (int28, v1)
and `out/keep/run101/uimotion-b/REPORT.txt` (int28b); the builds: `out/fsrtest_int28b_READY.txt`.

**What the console's captures held** (the design's prototype on run 56, 58, 59, 60 and 63's captures, 34 of them, 25 with
HUD): every screen-fixed tile (the minimap, the bars, the money, the weapon wheel, a static marker) is STILL; 280 to 324 of
about 330 UI tiles a capture end at a zero misfit of 0 (the weapon wheel's 1265 all), the rest are minimap tiles, whose
inside turns, STILL by the PR's minimap box. 7 moving markers, each one icon of 60 to 100 display px. In both fast turns the marker moved 27 to 35% less
than the world under it (uniform vectors there, so not parallax; a smoothed camera for the markers would fit, not shown),
which the world's candidates alone cannot bridge: the PR's element motion (the element's own centroid shift) and a local
search find 5 of the 7. The other two (run63-sdr-1 and -3) move against every surface near them and stay held.

**The passes** (`tools/fsr/ui_motion.comp`, one source, four defines; manifest indices of int28b's 60% sequence):

| pass | index | what |
|---|---|---|
| `ui_pack` | 76 | B (the layer's coverage, `hud_keep`'s rule) and A (the kept coverage above 0.9, the game's HUD only) as bit planes at half resolution, only in the 8 x 8 cells `hud_coarse` marks; a flag a tile where `ov_mark` marked the kept image |
| `ui_tiles` | 77 | every 32 x 32 display tile (16 x 16 half-size texels) with UI: STILL where its misfit at zero is 0, in the PR's minimap box, with a mark in its 3 x 3 tiles, or where zero fits within max(4, pop / 8) (new against the PR: a screen-fixed element that changes a little can be matched along its own edges by a shift of the world); else five world candidates from the vectors, then (nothing fitting) the element motion and a 2- and 1-texel search (within pop / 10): MOVING with a motion d (1/16 display px), UNSURE, or HELD by the hold test. 64-thread groups, sums through LDS, no subgroup operations (lavapipe runs it exactly) |
| `ui_vote` | 78, 79 | two rounds, each reading the states the last left (deterministic, unlike the PR's one pass): an UNSURE tile takes a MOVING neighbour's motion where it fits within max(4, pop / 4) and beats zero, or is HELD where the hold test fails at that motion |
| `ui_vote` as `ui_hold` | 80 | the element's hold, then the destination lists (up to 2 x 2 tiles a MOVING tile's pixels land on at t = 1/2) and a MOVING bit a tile behind `FSR_STRADDLE`'s plane in F2[0] |
| `fi_interpolate_..._uim` | 85 | `ffx-uimotion.patch`: a layer pixel of a MOVING tile is no longer held; FSR interpolates the scene there with every tap test as before, without `FSR_LIGHT`'s and `FSR_HUDFALL`'s fills from the pixel itself (it is the icon) |
| `ui_draw` | 93 | after the `pxl_*` passes, before the gate: output(P) = current(P + d/2), the nearest texel, where the layer covers it and P + d/2 lies in a MOVING tile; the twelve counters added to the copy's control area + 0x6280 |

`ui_motion` is a linear R32UI image of 309248 words (1.18 MiB): the planes, the flags, three record arrays (round 1,
round 2, the final states), the lists and the counters, written and read inside one list. Images 205.4 / 171.6 MiB at
60 / 50% (int27 204.2 / 170.4), lists 2869 words (int28 2830), 127 passes, 46 lean barriers. Both of the toggle's sequences get their own push words (the candidates are scaled render -> display per
axis). Without the define every build is what it was: int27 (v0.4.0), int26 and the normal LPZ build rebuild byte for byte.

**The owner's rules** (2026-12-05): a fading icon travels with the world; about 0.1 ms a list is acceptable; anything the
classifier cannot explain stays held ("rather held than wrong"); the minimap's edge icons stay held. v1 (int28) broke the
third in a self-test case ("shared": an icon moving with the world that shares a tile with a still 20 x 20 label moved the
label with it, the label being within the misfit budget pop / 8). int28b adds two rules:
- **The hold test.** A tile that would be MOVING with d is HELD when its 48 x 48-texel misfit window (the tile and 32
  display px around it) holds any texel of UI that d does not explain: still UI (a texel of B that A has at the same place
  and that lies farther than 1 texel from A moved by d/2) or unexplained UI (a texel of B farther than 2 texels from A
  moved by d/2: UI popping in, another element beside it). Applied in `ui_tiles` and wherever the vote adopts a motion, so
  a label-only tile is never taken by the vote. The dilations, not a count, are the tolerance: on the 34 captures every
  MOVING tile of the 5 moved markers has 0 of either (without dilation up to 17 unexplained texels, all within 1), and so has
  every MOVING tile of the synthetic pass cases (the fast-fading icon needs the 2). A count of 4 let a still 4 x 4 px speck
  beside a moving icon move with it and be drawn 75 px away (case "speck").
- **The element's hold.** A MOVING tile is HELD where a HELD tile reaches it through 8-adjacent MOVING tiles whose motions
  differ by at most 16 display px per axis, within 7 tiles (14 steps in LDS over a box of 15 x 15 tiles), so an element is
  moved whole or held whole, never torn. 16 px: the largest difference between adjacent tiles of one element seen is 6 px
  (a slowly lagging icon), 2.6 px on the console; two different elements differ by 170 px and more. 7 tiles: the largest
  moving element on the console spans 4 tiles, the synthetic seam case 8.
A held element is int27's picture bit for bit. On the 34 captures int28b moves the same 5 markers with the same tiles and
motions as int28; none of them has other UI within 32 px.

**The proofs on the PC** (the build's own kernels, `out/fsr-int28b`):
- `tools/fsr/uimotion.py` models the passes in integers, bit for bit. `check-ui.py --lavapipe` on the 34 captures (59 runs,
  25 also with marks, other rules, a count of 2 and garbage in the light buffer) and `--fuzz` (12 scenes at 2304 x 1296, 6
  at 1920 x 1080, with still and popping-in UI beside moving elements and long bars held at one end): every plane bit,
  record of all three arrays, list, MOVING bit, counter and drawn pixel equal.
- `check-ui.py --selftest` (`uiselftest.py`: synthetic scenes with a true mid frame through fichain's whole chain, int26's
  chain against it with the option): 18 cases, 0 failed, 2 failed as known limits; 12 of 13 faults caught, so it exits 1.
  A world-anchored icon at mid: its core 0.00 codes off the truth against int27's 51.95, its old place 0.00 against 67.30
  (SDR; in HDR 0.00 against 208.03 and 270.14; lagging the world by 30%: 1.08 against 88.82). Held whole as they must, each int27's output byte for
  byte: shared, speck, popin-beside, slow-lag, subtitle, minimap-blip, pop-in, ov-mark, A from another frame, A one texel
  off. The fault not caught is `ui_draw` without its own-tile test: with the hold test no picture can separate it (a pixel
  an entry reaches outside its tile lies in that tile's misfit window), so only the model catches it.
- `check-ui.py --fg-selftest` through int28bm's manifest: `check-fg.py`'s stage `ui` (FSR_CAP=ui: the `ui_motion` words,
  the vectors, the layer and both frames in a window of 672 x 336 render texels at the centre) passes the clean captures,
  reads "inconclusive" where nothing in the window is MOVING, and fails all 12 injected faults.
- `check-same.py uimotion`: with screen-fixed HUD only (synthetic pan and turns in SDR and HDR, LPZ's counter on and off,
  five lab scenes), int27's chain and int28b's give the same picture bit for bit on 14 scenes; the control with a moving
  icon differs only at the icon's two places.
- listlint and its 20 faults on both sequences of int28b, int28bp and int28bm; host tests (test-menu, test-res,
  test-cphook on int28b's copy routine, which is int26's byte for byte).

**On the console** (run 101, 2026-12-06, HDR, 60%, int28bp = int28b + `FSR_PROF=1`, the same picture; the owner on foot in
town; `out/keep/run101/console/`): the variant line names `FSR_UIMOTION=1`, lists 3389 words (the clocks included), `fsr:
res:` the 2304x1296 sequence, 208 MiB. The copy armed at t=57, not t=36: the ladder's r1 stage came back incomplete because
the game made no upscaler calls for about a second at a load (a camera cut, the field of view 0.865 -> 0.466), and it was
asked again after 3 s of steady calls; `fsr_copy_em_teste` went after 20 s healthy. No failed check, `fsr: mvcheck:` 0
lists. `fsr: ui:` while playing: up to 96% of a ten-second window's lists with moving UI (314 of 327, 6.35 moving tiles a
list, 0.20 held of which 0.04 by the hold test), 1 to 54% in the other windows that had any, none with no marker in
view; windows with UI on up to all 8160 tiles (full-screen UI) had none moving. The owner: "the markers look
good". The GPU time by `check-prof.py`:

| profile | where | UI motion passes | of that | the list (FSR_PROF's clocks) |
|---|---|---|---|---|
| 1 (208 lists) | no moving marker | 0.071 ms | ui_pack 0.017, ui_tiles 0.020, ui_vote 0.010 / 0.009 / 0.008, ui_draw 0.0065 | 7.89 ms |
| 2 (232 lists) | standing and turning at a marker | 0.112 ms | ui_tiles 0.028, ui_hold 0.020, ui_draw 0.028 | 7.39 ms |

The estimate was 0.08 to 0.19 ms. `fi_interpolate`'s `_uim` kernel took 1.89 and 1.82 ms. The "GPU our list" lines of the
session (ten-second means once armed): 5.7 to 8.1 ms. The game at 60% with frame generation on: 34.1 to 36.7 ms a frame,
17 to 79% late (on foot in town; v0.4.0's release config renders at 50%).

**Known limits:** a fast-fading icon (150 px a frame) tears by about 2 px for one generated frame (the kept coverage of a
half-transparent element is 2 texels narrower than this frame's; a slowly fading one, 13 px a frame, is held whole); a long
element over a zoom stretches by about 1 px (its tiles take the world's motion under them, 0.6 px apart); a marker with
any other UI within 32 display px (a label, a prompt, the minimap's edge) is held for those frames, and the minimap's edge
icons stay held; an element longer than 8 tiles held at one end only is moved beyond the reach (not met); a translucent
icon carries the current frame's background with it. `check-hud.py`, `check-screen.py` and `check-fg.py`'s `interp` and
`hud` stages do not know MOVING tiles.

**Not shown:** int28b itself on the console; int28bm, so stage `ui` has never compared the console's kernels with the PC
on a console capture; anything at 50% on the console (the release config's size); driving, subtitles and prompts in
motion; how often a real marker passes other UI and is held.

## Cheaper interpolation (FSR_PERF4=1)

int32f adds `FSR_PERF4=1` to v1.1.1's defines, and int32fp also enables `FSR_PROF=1`. Both render sizes replace
`fi_interpolate` with its `*_uim_p4` variant (group `fihflightzscst2uimp4`, `ffx-perf4.patch` behind
`FFX_FRAMEINTERPOLATION_PERF4`). Interior HUD-free samples issue four colour reads in one clause and accumulate
in the old order. The weight sum uses `precise` to preserve the separate multiplies and adds. Without it, lavapipe
changed two SDR pixels by one code in the replay of `tri-d02`. ACO emits the original weight arithmetic and colour
multiply and FMAs. Bit-identical flow and game vectors share the game samples, with the final blend still computed.
A clear depth bit skips the long light path, and moving UI pixels skip the light rule. The game colours and flow
vector are computed after the light decision. Passes, bindings, dispatches and barriers match the release.

RADV 25.2.8 at gfx1030 wave32 gives 64 VGPRs, 128 SGPRs, 16 waves a SIMD and 0 LDS in both builds. ACO uses 49
VGPRs before scheduling against 62. The static counts grow from 2841 to 2966 instructions and 151 to 167 VMEM
because both the interior and edge paths are emitted. A plain pixel issues 27 image reads and five coarse reads
in either build with different vectors, or 19 and three in `_p4` with equal vectors. The release kernel is byte
for byte run 101's `_uim` kernel, which took 1.82 and 1.89 ms in its two 60% profiles. The estimated saving is
0.05 to 0.20 ms a list from fewer dependent waits and repeated reads, with no change in occupancy.

`check-same.py perf4 --fuzz 7 --big 6 --big50 6 --neg --trace` matched both output images in 19 fuzz cases, with
all seven faults caught. Four lab scenes (one in PQ) and four SDR console captures (`tri-d01..d03` and `tri-foot1`)
also matched. The ordinary path with two usable game samples, no HUD cell and no rule took 63 to 76% of the pixels
in the driving captures. Exact game/flow vector matches were rare in those captures. The release without the option
reproduces `7b16daa5e5f5` and the normal build `86478f3e0f52`. The two builds passed listlint and its 20 faults at
both resolutions, with the injector's runtime selection checked too.

## A lean list switched by one byte (FSR_LEAN=1)

int33 is int32gf plus `FSR_LEAN=1`. int33p also has `FSR_PROF=1` for the drive. The sequence starts full.
With the game running, the injector consumes `/data/lpz/fsr_lean` or `/data/lpz/fsr_full` on its outer tick.
Full wins when both are present. For each switch in all six FT slots it reads the two words, and only while they
are this build's switch (a NOP header with any count, a zero body) it writes them through the transfer area, as
every write into LPZ's memory goes (`upload()`): the routine in the game copies them in its flip hook (`mh_copy`)
before it copies a list, so no list copy runs during the change. It then reads them back. A failed write or
readback restores full and reports the result; a copy the routine does not take ends the writes at once. List
uploads and rebuilds use the current mode. (The first form wrote the byte with `kernel_proc_copyin` straight into
the GPU memory, which nothing of LPZ does; it was replaced before any console run.)

Each switch is a type-3 NOP and one zero dword in full mode. The packet occupies `count + 2` dwords. With
`span` dwords after the switch, the lean header has `count = span`, so the NOP body covers `1 + span`
dwords and lands on the exit barrier. A count of `1 + span` would land one dword into that barrier. The count
fits in byte 2 of the header, so even a copy that raced the change would see one of the two complete headers. Each combination
of switch states is valid. The blob is 4425 bytes, byte for byte the reference build's.

| Group | Pass indices at 60% and 50% | Kernels |
|---|---|---|
| Pixel light | 88–90 | `pxl_mean_rgb_ov`, `pxl_apply_rgb_hud_ov`, `pxl_band_hud_ov` |
| Place | 91–94 | `vg_clear` of the bitmap, `pxl_place_need_hud`, `pxl_place_mean_hud_gate`, `pxl_place_hud_gate` |

With `FSR_PLACEGATE` off the place switch covers the two place dispatches. Both exit barriers are unconditional
CS partial flushes with ACQUIRE_MEM. The pixel-light exit adds the barrier that the original plan omitted.
The last clock of each group is inside its span, before the unconditional barrier. A skipped pass leaves an
older clock, which the sampler ignores. The profile's comment counts full, lean and partial lists by their
fresh clocks. `check-prof.py` reads the existing pass and total rows.

On the PC, the four reference ELF SHA-256s reproduced. The normal ELF matched after every build.

| ELF | SHA-256 |
|---|---|
| v1.1.1 (int31b) | `7b16daa5e5f5ab3ca961d1d1a355968af7a87b992db0914beeb4e1f601313687` |
| int32p | `d70220deee0c1adee1b38c9cb6111f1cafb43b2947ad059fa008d670682db3b2` |
| int32gf | `697c729c2aa3197ef4ad33de09ebeeb3820968e230fa26122c4b8f9c956a606b` |
| int32gfp | `4efe4ebb0c01cbb5b3bea32891788c68e5c30516f64184c95de0c2917eb97bf8` |
| int33 | `dda42c22a8306a338875f22ec77d06c8058772cf27be68741b087d4a244d2e18` |
| int33p | `3a3896da40ced249fd31e7c0df4529c0bd79dd2df33fb145ec9e72a6e0c107ec` |
| Normal | `86478f3e0f525639b6da1ddbfd40a0b89d1f1df4cdd90c17ed9433a788dca9ad` |

The normalized full-mode diff compares all eight lists at each render size. Strip the two switch packets and
the two exit barriers, and compare every remaining dword with int32gf or int32gfp with its place exit barrier
stripped. The game-only lists and descriptor tables compare directly. The extra words per FT slot are four
switch dwords and ten for the new pixel-light exit barrier.

| Build | Sizes | Full FT dwords per slot | Pixel-light span | Place span |
|---|---|---|---|---|
| int33 | 60%, 50% | 2947 (2933 in int32gf) | 107 | 142 |
| int33p | 60%, 50% | 3483 (3469 in int32gfp) | 131 | 174 |

Both game-only slots are 263 dwords. The spans exclude the two-dword switch and the exit barrier.
With profiling and the two fast place kernels, the ungated sequences have 3393 dwords and spans of
131 and 84 dwords at both sizes. Each passed 48 FT replays and caught 25 of 25 faults.

listlint replays 48 FT cases per render size (six slots, four switch states, two capture states), for each
standalone sequence and again through runtime selection. It also checks both game-only lists. At both sizes
int32gf and int32gfp caught 25 of 25 faults, int33 and int33p 30 of 30. The five added faults cover a landing
inside a packet, an overlap with a blob patch offset, a missing exit barrier, count 256 and a surviving reader
of skipped output. Each surviving dispatch programs its own shader SH state, table, scratch base and push words.

The `--memory 55,need` report shows that passes 88–90 use the block-light image (55), and passes 93–94 use
its place4 and place16 aliases (56 and 57). Only passes 91–94 touch the bitmap in F1[0] (24). The clear
precedes the need pass's atomics, which precede the gated mean and apply. The alias producers run before
their readers on every path that uses them. Inpainting provides the generated image before either switch
and later passes can read that image with either or both groups omitted. The capture replays of the pair
build also pass the producer check. Both modes can be entered on successive lists.

The host test `tools/fsr/test-leaninject.c` uses the real list builder and checks the 12 offsets, the writes
through the transfer area and their readbacks, a foreign word left alone, a refused copy ending the writes, both trigger files and their removal, full precedence, write and readback failure,
rollback retry and rebuilt lean lists at both render sizes.

The profiler accepted synthetic runs of 200 lists each with 200 full, 200 lean, and 66 full / 67 lean / 67
partial, respectively. `check-prof.py` read all three profiles.

**On the console (run 106, 2026-12-07, HDR, 60%, int33p, the owner driving, frame generation on throughout).** Armed at
t=36. Standing, lean took the list from 6.0-6.1 to 5.1 ms (the profile "all lean", passes 88 to 94 absent). Then six
phases of about 90 s while driving, toggled by the agent over FTP. Each of the eight toggles read "12 switches written,
read back ok"; there was no failed check and no crash. The GPU list's 10-s means were 6.85 ms full and 5.68 ms lean; the
profiles while driving read 7.22 and 6.01 ms. The game's 30-s windows with no toggle inside were:

| Mode | Windows (ms a frame) | Mean | Late |
|---|---|---|---|
| full | 34.6, 35.1, 36.9, 36.4, 38.4, 38.1 | 36.58 (sd 1.54) | 74% |
| lean | 36.4, 34.3, 33.3, 34.2, 34.7, 36.6 | 34.92 (sd 1.31) | 47% |

The route varies more than the effect: adjacent phases differ by -0.5 to +4.5 ms. The 1.2 ms cut reaches the game's frame
time, at about its own size; these windows cannot tell 70% from 100%. That differs from run 87's flow-off reading. Lean
alone still misses 33.7 ms in heavy stretches (36.4 and 36.6).

## The automatic lean policy (int34)

int34 uses v1.1.1 with `FSR_PLACEGATE=1 FSR_PERF4=1 FSR_LEAN=1`. int34p adds `FSR_PROF=1` for the
drive. Both start in auto with full lists. The outer tick consumes `/data/lpz/fsr_full`, `/data/lpz/fsr_lean`
and `/data/lpz/fsr_lean_auto` in that priority order. A force request suspends automatic decisions until auto
is selected again.

The injector polls the 32-entry flip ring about every 50 ms. It checks the cursor around the snapshot,
leaves out the entry the flip hook may still be writing and deduplicates by the unsigned cursor. Game
submission intervals come from the ring's TSC timestamps. A policy window spans at least one second of
intervals strictly between 0 and 200 ms, with a minimum of 20 intervals. Only frame generation with the
FT lists, an armed or healthy copy, and fresh list records can contribute. A stale list, pause, copy
watch or ladder, capture, rebuild, rate recovery, or ring gap clears the window and its consecutive
window count. A change of frame generation or list mode also drops the boundary interval.

- In full, two consecutive means at or above 34.2 ms enter lean.
- In lean, hold for at least 20 s initially. With the last three means at or below 33.8 ms, try full
  once the hold has elapsed. Sustained slow submissions in lean keep it there.
- A full trial fails on two consecutive means at or above 34.2 ms in its first 6 s. Return to lean and
  double the hold, up to 160 s. After 60 s in full, the hold returns to 20 s.

The policy uses the window means. A log line at each transition gives the reason and the means behind
an automatic decision. The 30-s game time report splits by frame generation on/off and full/lean. The
10-s GPU list report splits by full/lean. The pair stamp counts completed GPU lists against the submission
count read after a toggle, so samples awaiting a confirmed handover are left out. The 30-s lean summary gives
the policy, elapsed time in each mode, transitions this period and total, and the current hold. The profile's
full/lean/partial list count remains available with its per-pass timings.

One transfer covers the switches, from the first switch in slot 0 to the last switch in slot 5, rounded
outward to eight bytes. The injector rebuilds all six FT slots in the requested mode with `lp_build_stream`.
It compares slot lengths and overlay, RCAS and capture offsets with the live metadata, and reads every
word of the six slots in page-bounded requests. A switch header may have either of this build's two counts.
All other words, including padding between lists, must compare exactly. A mismatch refuses the transfer.
`mh_copy` takes the whole region before `mh_flip` copies a list, so each submitted list uses one mode and
`hist` keeps advancing normally. The region is 164,328 bytes in int34 and 164,424 bytes in int34p at both
render sizes, within the 1 MiB staging area. A successful transfer reads back all twelve headers. If the
write or readback fails, a checked transfer restores full. If the first request is still pending, its staging
bytes stay in place until the flip hook acknowledges it. A failed manual request can be issued again.

`test-leaninject.c` exercises both builds at 60% and 50%. It checks one aligned upload, identical
non-switch words, header readback, refusal on foreign or drifted words and metadata, rollback after
partial writes or a bad readback, deferred rollback while a transfer is pending, and trigger priority.
Synthetic intervals cover steady 33.3 ms, a heavy stretch, a passing trial, repeated failures through
20/40/80/160 s, oscillating load, ineligible periods, gaps, cursor wrap and overrun, undersampled
windows, and lean that stays late. The listlint dumps match int33 and int33p word for word, including
the lists and tables at both render sizes. Both standalone sequences catch all 30 injected faults,
and each selected sequence passes its 48 FT switch and capture replays.

Not run on the console.

### The menu's GPU load row (int35)

The owner asked to choose the mode in LPZ's menu. int35 and int35p are int34 and int34p with one more row on the FSR
menu's Advanced page, below the render resolution: "GPU load", Auto, Slim or Full. Right and X step Auto, Slim, Full;
left steps back. The config file is written at once (inside a watch at its end, as every setting) with the key
`fsr_lean=auto`, `slim` or `full`. A missing key means auto. Any other value means auto too; the log says so once and
the file is written again, as for the other keys the FSR build corrects.

The menu sets a flag; the injector's outer tick takes the choice within a second, through the same path as the trigger
files (`fsr_lean_triggers`), so a transfer is checked and read back as before. A trigger file wins over the menu in the
same second and sets the row as well, so the row always shows what runs; the file gets it at the next save. The session
starts with the config's choice: the lists are built full, and slim takes its first transfer once the FT lists run.
While the menu is open frame generation is paused, so auto makes no decision then; in auto the row says which list
runs ("Auto (slim)", "Auto (full)"), as leaninject.h last confirmed it. The GPU lists are int34's word for word.

`test-menu.c -DFSR_LEAN` covers the config values, an unknown value, five corrections at once, the row in both
directions and by X, the file written at once or owed in a watch, the row's text, and the random walk with the new row
reachable; seven faults injected into the menu code are each caught. `test-leaninject.c` adds the menu's request, a
trigger file beating it, a session starting in slim (one transfer at the first tick) and one starting in full (none).

An independent review of int34 and the row (2026-12-07) found two faults, both in leaninject.h, both fixed in int35:

- A forced slim was lost after one failed transfer. `fsr_lean_tick` dropped the request whatever the result, so after a
  failed write and the restore of full the lists stayed full for the session while the row said "Slim". Now the forced
  slim is asked again once full is back, three times in a row at most ("forced lean given up after 3 failed transfers"
  in the log then); a new choice or a rebuild starts the count again.
- A refusal that saw an unknown switch header left the lists' state unknown, and auto then never decided again (its
  windows need a known state). `lsfg_rebuild` builds every list in `g_fsr_lean_mode`, so after its upload
  `fsr_lean_rebuilt` records that state; a forced choice the rebuilt lists do not match is asked again.

Also: after a refused automatic or restoring transfer no other one is tried for 10 s (a refusal holds until the lists
change, and every try reads 192 KiB and writes log lines); a transfer that went through, a new choice or a rebuild ends
the pause. `test-leaninject.c` covers each case; seven faults injected into these paths are each caught. A trial whose
heavy windows come after its 6 s counts as an ordinary heavy stretch, without backoff, so a borderline scene can change
about every 27 s (20 s hold, 3 light and 2 heavy windows); left as designed.

### On the console (run 107, int35, the owner driving)

2026-12-07, HDR, 60%, int35 (99f49a54), one session; the config without `fsr_lean`, so auto. The copy armed at t=40
and frame generation came on. The owner drove for about 12 minutes (t=40 to about 780), switched the row in the menu,
then left the game in a pause menu. Log in `out/keep/run107/` (not in the repository). No failed check, no refused or
failed transfer, every transfer read back.

- **Auto.** It went lean at t=47 (two windows of 35.39 and 35.86 ms). It tried full six times, each after its hold and
  three windows of 33.0 to 33.6 ms in lean. Four trials failed within about 2 s (the first two full windows 35.3 to 37.7
  ms), and the hold went 20, 40, 80, 160 s as designed. One trial was ended by the menu, and one ran 7 s before two
  heavy windows came, so it counted as an ordinary heavy stretch.
- **The menu.** Slim at t=171, Full at t=228, Auto at t=270; each was applied within a second (`policy ... by menu`,
  `switches read back ok`). Back in auto it went lean 2 s later (35.33, 36.17 ms).
- **Times while driving** (t up to 780, frame generation on; 30-s lines weighted by their intervals):

| list | time in it | game, mean | late | GPU list |
|---|---|---|---|---|
| lean | 718 s | 34.69 ms | 40.3% | 5.68 ms |
| full | 76 s | 34.78 ms | 40.8% | 7.40 ms |

  The two rows do not compare places: full ran in the trials, which start where lean is light, and in the owner's
  forced phase. The trials do compare: at the same place lean held 33.0 to 33.6 ms and full read 35.3 to 37.7 ms within
  the next 2 s. Heavy stretches still miss 33.7 ms in lean, as in run 106.
- **The pause.** From about t=780 the game ran without upscaler calls (the gate showed the current frame on every
  list), so auto had no eligible window and made no decision; lean stayed, 33.4 ms with no late frame. With frame
  generation off the game took 33.4 to 33.5 ms.
- The owner: "passt". Lean's light and fence artefacts (run 106) are accepted.

## Async compute: a label-only ACB (FSR_HOOK=acb, acb1; passed in run 108)

Performance item 4 would move FSR's passes, or part of them, off the game's graphics queue onto an idle hardware compute
queue. Step 1 is a feasibility test that changes nothing of LPZ's lists, the flips or the game's queues: can LPZ submit a
tiny asynchronous compute buffer (ACB) of its own from inside the game process, through the game's own
`sceAgcDriverSubmitAcb`, and does the GPU run it? The test ACB only writes three labels. No PM4 goes into the game's
command buffers.

### What run 108 found (acbprobe, read only)

`sym(pid, "libSceAgcDriver.sprx", "sceAgcDriverSubmitAcb")` resolves, and the game's import slot 0x400000 + 0xa3eb488
holds the same address. The ABI: `int SubmitAcb(uint32_t queue, const struct {uint64_t gpu_addr; uint32_t size_dwords;
uint8_t flag; uint8_t pad[3];} *pkt)`; the game passes flag 0. It returns 0, or 0x8a6d0003 for a rejected queue; a queue
below 0x20 faults the CPU, 0x48..0x57 are gated by a driver flag, and it tail-jumps to `SubmitCommandBuffer`, which takes a
per-queue mutex. The game's queues are 0x20 + 8 (k - 1). The driver's queue table lies at the function + 0x1da90: entry i
(queue 0x20 + i) is 0x90 bytes, +0 the id (u64), +8 0x38, +0xc the id (u32), +0x28 a global sequence, +0x30 the
submissions, +0x48 its own address, +0x60 the ring's GPU address (16 KiB), +0x78 0x0000400000000001, +0x88 the write
offset. All 56 entries exist; the idle ones hold one submission and write offset 8. The game's ACBs are bounded only to
1..0xfffff dwords. The game does not import CreateQueue or AcbResetQueue.

### The routine (`uphook.c`, `FSR_HOOK=acb`)

The marker's place (0x936B800, at most 0x400 bytes; 855 bytes), the input block published as `FSR_HOOK=marker` does it,
and a variant of its own (not with measure, marker or copy; not with `FSR_PROF`, which also uses the mark page from 0x400).
Unarmed or killed it is the default's jump to apply. Armed, it calls apply, then: a compare-and-swap takes the arm
(apply runs on four worker threads in turn, so each arm gives exactly one outcome), and the guards follow, each a
counted refusal by reason: the block's magic, the kill switch, the function (the game's own import slot of SubmitAcb,
read by the routine and called through, must hold the address the injector checked at the start and wrote into the block:
so the call never goes through a pointer only the block holds), the queue (0x21..0x47 and not one of the game's), LPZ live with the FSR sequence (magic, stage 5, no stop request, mode 10), the allocation the
injector published still LPZ's, and the ACB inside it, 128-byte aligned, of 1 to 32 dwords. Then n (an atomic count)
goes into the ACB at the two offsets the injector names, an `sfence`, the record's first half (`n_in`, the CPU flip, the
TSC, `rc` -1), the call, and its second half (the TSC, `rc`, `n_out`). XMM0 and XMM1 are saved around the call: the driver
may use them and apply's caller may read them; the file is otherwise built without vector registers. Execute-only: no
`.rodata`.

### The ACB and where it lives

24 dwords: RELEASE_MEM of the GPU clock to the slot's label +0, RELEASE_MEM of the tag `"AC" << 48 | n` to +8, WRITE_DATA
of n (dst_sel 5, write confirm) to +16, a NOP to 24 dwords. RELEASE_MEM is the marker's exact form, which ran in the
game's graphics command buffer; WRITE_DATA has never run on this console and its encoding is written from memory of
Mesa's `sid.h`, so it comes last: a WRITE_DATA the MEC does not take cannot look like a queue that never ran. Eleven
slots of 0x80 bytes from the mark page + 0x400, the labels (32 bytes a slot) from + 0x980, up to + 0xAE0. That memory is
free: LPZ's lists use the mark page from 0 to 0x217, the only other users from 0x400 (`FSR_PROF`, `FSR_HOOK=marker`) are
excluded at compile time, `lsfg_upload` writes the whole page as zeros at the mode's start and a list rebuild does not
touch it. `listlint.py` now fails any list packet or table buffer in that area (and its `--selftest` injects one
RELEASE_MEM there); the injector reads the area back as zeros before it writes, and writes it once, through `upload()`.

### The injector (`upinject.h`)

`/data/lpz/fsr_acb` (deleted when read) starts the ladder, refused for now (the file may be touched again) when the hook
is not installed, the FSR mode does not run, or the upscaler was called fewer than 3 times in 0.4 s (a menu, loading).
At the start: the function must equal the game's import; the queue's entry and both neighbours must have the shape run 108
found (id, 0x38, id, own address), and the queue must be idle (one submission, write offset 8); the ACB area must be zero.
Each of those, if not met, sets the kill switch. Then the eleven ACBs go in through `upload()` and are read back, and the
routine's block is filled in (all but the arm). From then on one submission a second, each armed alone and confirmed
before the next: a1, then a10. A submission passed when the routine's record shows the call, the call returned 0 within
2 s, the queue's entry counts one submission more (its shape intact), and the slot's labels hold a clock, the tag and n
within 2 s; before each arm the entry must be as the last submission left it and the slot as written. Anything else sets
the kill switch for the session, names what was missing (which of the three labels, a refusal by reason, a call that did
not return), and the ladder never retries. Once the routine has entered the call, every outcome still waits for the
labels and logs which of them arrived, with the queue's entry before the arm and after: a failed return code or an entry
that does not count the submission as run 108's reading says must not hide whether the ACB ran. The game stopping (rest
mode) or closing while a submission is under way ends the ladder INCOMPLETE, never FAILED (the kill switch is set too). No upscaler call within 2 s of the arm submits nothing: the ladder waits, and
the trigger file goes on with the same step. Each passed step logs the call's time, how long after its return the labels
were seen, the CPU flips, the label's GPU clock next to the clocks of LPZ's last list (mark + 0x200 and + 0x210) and the
entry before and after; one summary line ends the ladder (PASSED, FAILED at a step, or INCOMPLETE when LPZ ends first).

### The host test (`tools/fsr/test-acbhook.c`)

The real routine in an execute-only mapping at its address, a fake apply that leaves values in XMM0/XMM1, a fake
SubmitAcb behind a trampoline with the driver's queue table at its + 0x1da90 that clobbers XMM0/XMM1, and a GPU that runs
the ACB's packets; the injector's ladder against a game thread calling the upscaler every 5 ms. It checks the ACB's 24
words; the entry checks; six arguments, RAX:RDX and XMM0/XMM1 through; unarmed nothing; armed for one exactly one call,
with n in the ACB and the record's first half before the call and the rest after it; armed for three, three; 0x8a6d0003
recorded; every refusal by reason, one per arm (the block's magic and the kill switch changed while apply runs among
them); the kill switch; four threads at once armed for 50, 50 calls; the ladder
to PASSED with the ACBs written once through `upload()` and the injector writing nothing else but the routine's block;
the retryable refusals at the start; seven failures at the start (the import, the table shifted, a neighbour's own
address, another queue's id, our queue busy or used, the area not zero) and ten in the ladder (another submitter, a
guard, 0x8a6d0003, no labels, no WRITE_DATA, a wrong tag, the entry not counting it, a call that does not return, the
slot changed, LPZ's allocation moved), each the kill switch with no call after, those after the call with the labels'
line; the game stopping while a submission is in the driver (INCOMPLETE, not FAILED); no calls in the middle (waits, then
goes on to PASSED), and LPZ ending in the middle (INCOMPLETE). Build and run as its header says (about 22 s, 14 PASS
lines). The other hook variants (default, measure, marker, copy with and without `FSR_CUT`) build byte for byte as before,
and `test-mkhook.c`, `test-uphook.c` and `test-cphook.c` pass with the changed headers.

### The build

acb1 = `FSR_HOOK=acb tools/fsr/build-test.sh` (the default sequence, `FSR_SEQ=of`; build-test.sh refuses the variant
with any other sequence, and `FSR_ACB_QUEUE` names another queue, checked against 0x21..0x47 and the game's queues).
On screen it is the `of` sequence: FSR's optical flow runs on every game frame, the generated frame is a copy of the
current one, so the game looks as at 30 frames a second, with LPZ's overlay.

### On the console (run 108, 2026-12-07, HDR, 60%, on foot at night, an agent at the controller)

acb1 (a53eb2d8) sent with the game closed, the save loaded into play, the mode guard passed, the hook installed and
called once a frame. `/data/lpz/fsr_acb` in play: **PASSED, 11 of 11 submissions to queue 0x27** (a1, a10 10/10).
- The start: the resolved SubmitAcb (0x8005669d0) equal to the game's import slot; queues 0x26 and 0x27 idle (1
  submission, write offset 8; sequences 7 and 8, so the driver's set-up submitted to every queue once in order), 0x28 the
  game's (1573 submissions, write offset 0x128, about a minute into the session); the ACB area zero, then written by
  upload().
- Each submission: rc 0; the call 3.7 to 5.5 us of CPU time (mean 4.6); all three labels, WRITE_DATA's included, seen
  0.4 to 1.6 ms after the call returned (the injector polls every millisecond, so that is the polling, not the GPU);
  the arm taken by the next upscaler call 0.6 to 29 ms later (one game frame at most). The label's GPU clock lies 7.4 to 8.7
  ms after the start of LPZ's last list (3.7 to 4.9 ms after its end): the queue ran the ACB within about 1.6 ms of the
  call, while the game's graphics queue was busy with its own frame (not measured beside it yet).
- The driver's entry: one submission more each time (1 -> 12), the write offset 8 bytes more each time (0x8 -> 0x60): a
  ring of 8-byte entries, not of 16-byte INDIRECT_BUFFER packets; the global sequence about 463 more between two
  submissions a second apart (all of the game's queues together, about 15 a game frame).
- The game: 33.3 to 33.4 ms a frame before and after the ladder, LPZ's list 3.6 to 3.8 ms, no failed check; closed
  about a minute later, `injector: session ended (rc=0)`, nothing sent after the close.

So LPZ can submit its own ACB from inside the game, through the game's own import, to an idle hardware compute queue,
and the GPU runs it within a frame. Next (item 4, step 2): a bounded compute dispatch in such an ACB, its result checked,
and its overlap with the game's graphics measured against the same work in LPZ's list.

Open before run 108 (answered there except the last point): whether the hardware queue behind an idle entry is mapped at all (a queue the firmware never scheduled would leave
the labels missing: a FAILED, safe), whether the MEC takes this WRITE_DATA, whether the driver wants another alignment or
size of an ACB, and what a GPU fault on that queue would do to the game. A submission that never ran stays in that
queue's ring and points into LPZ's allocation; LPZ's teardown frees it.

## Standalone Vulkan graphics and compute benchmark

`async-bench.sh` runs an off-screen draw and an independent compute shader in their own Vulkan application. Each
workload writes 1,048,576 words to a separate buffer. After both fences signal, the benchmark compares every word
to a CPU reference, including the warm-up run. Every run starts with complementary values in the buffers so stale
output fails the check.

Run on Linux with Vulkan headers and loader, a C compiler and `glslangValidator`.

```sh
sh tools/fsr/async-bench.sh
```

Pass `--require-split` to make the hardware test fail when the selected device exposes only one usable queue.
Vary `--compute-rounds N` from 1 to 256 (default 32) to compare lighter and heavier compute jobs with
the same graphics job. The shader specialization constant and CPU verifier receive the same value.
The 8, 32 and 64 round checks passed on lavapipe. This tests scheduling and output integrity locally.
The PS5 build still runs its graphics list on the existing queue.

The existing shader container also runs the correctness check on lavapipe.

```sh
docker run --rm -v "$PWD:/repo:ro" -w /repo \
  -e VK_DRIVER_FILES=/usr/share/vulkan/icd.d/lvp_icd.json \
  ps5fg-shaders sh tools/fsr/async-bench.sh
```

Each queue layout runs twice per round. The serial case makes compute wait for graphics using a semaphore.
The independent case removes that wait. With a second timestamped compute queue, the same comparison runs
across queues too. This separates the effect of removing a dependency from the choice of queue.

After warm-up, 21 rounds rotate the mode order. The benchmark reports median and p95 elapsed time from the first
CPU submission until both fences signal. It also reports the median paired difference and counts how many rounds
favoured the second mode. The individual graphics and compute durations use timestamp pairs from their own queues.
Use a GPU profiler timeline to observe overlap directly. [Vulkan queues](https://docs.vulkan.org/guide/latest/queues.html)
[Vulkan timestamp queries](https://docs.vulkan.org/samples/latest/samples/api/timestamp_queries/README.html)

The local lavapipe run passed every output check in both one-queue modes. The required-split test refused this
single-queue device as intended. A second timestamped compute queue is still needed to exercise both split modes.
The experiment is independent of the PS5 build. Its CPU timings cannot establish GPU overlap on the console.

## Development build after v1.3.0 (PC checks only)

### Interpolation

The PERF4 shader now reads the depth bit after the motion and moving-UI tests and before the two endpoint light
samples. A clear bit leaves the light selection at zero, so neither the samples nor the thin-shadow test can affect
the output. The colour and inpainting computations still run. The trace counter `early depth skips` measures eligible
pixels in the reference shader. It does not measure GPU time or account for lanes sharing a wave.

### Render resolution

The toggle build includes 50%, 55% and 60%. The menu saves the percentage for the next game start. A fixed 55%
build uses `FSR_RES_PCT=55`. The output stays at 3840x2160. The 2112x1188 motion check uses 264x148 complete
8x8 cells (39,072 samples), with a threshold of 43 invalid samples. The next centre would land on row 1188, just
outside the image. The interpolation and atlas tests include the last four rows. The actual texture dimensions
and depth choice at 55% still need confirmation on hardware.

### Auto GPU load

Full moves to Slim after two consecutive windows of at least 500 ms and ten samples each. Each window
must average at least 34.2 ms or have at least 25% of its intervals over 36 ms. The latter condition catches
a repeating 29/38 ms cadence that averages 33.5 ms. It also blocks the return trial until pacing stabilizes. At a constant 36 ms the host test switches after 28 intervals (1008 ms). A single 120 ms hitch followed by
healthy intervals and alternating heavy and healthy half-seconds both stay in Full. Slim still requires three
one-second windows of at least 20 intervals averaging at most 33.8 ms and the existing 20 to 160 second hold.
Forced modes, gap handling and the six-second trial period are unchanged.

### Local verification

- `check-same.py perf4 --fuzz 7 --big 4 --big50 4 --big55 6 --neg --trace` plus four recorded SDR scenes
  matched the reference colour and inpainting mask byte for byte. All seven original negative controls were caught.
  On the two driving captures, the early depth test skipped lighting samples at 392,358 and 105,419 of
  8,294,400 pixels. Those counts describe work skipped in the shader. Frame times still need a console test.
- `--render55` on the driving and railing scenes gave two more exact matches using resampled depth and vectors.
  The original captures used 60%. The 55% atlas case and six 2112x1188 HUD fuzz cases passed.
- All three gate self-tests passed. For each size, the combined build reproduced the standalone sequence's
  command lists and tables exactly and the list checker caught all 30 injected faults. The menu, resolution
  and GPU load host tests passed.

### Optional sharpening (FSR_SHARP=1, local tests only)

The two passes run after the optional lighting corrections and before moving markers and the final frame gate.
The first computes a signed luma correction in a separate R8_UINT image. An offset of 128 means no change.
The second only updates pixels with nonzero corrections and limits the equal RGB shifts to preserve channel
differences. The R8 image adds about 8 MiB at 3840x2160. The sequence fits the existing pool at 50%, 55% and 60%.
With Off selected both passes still dispatch, returning before accessing any image.

Run the reference checks in the shaders container after building the development configuration in the README.

```sh
docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$PWD:$PWD" -w "$PWD" ps5fg-shaders \
  python3 -B tools/fsr/check-sharpen.py
```

- Synthetic checks cover SDR and HDR, odd sizes, current and previous HUD coverage across cell and word boundaries,
  stable images, low-amplitude grain, isolated peaks, edges, colour differences, alpha and local luma bounds.
  The HDR reference binding uses RGB10_A2 in Vulkan. RADV emitted identical console code for both formats.
- With `--captures out/keep/cap` on the local archive, Off preserved all 11 sampled HDR outputs from run 60 and
  six 4K SDR inputs from run 62 byte for byte. Low with adaptive sharpening, HUD protection and 50% HDR strength
  changed at most four HDR codes or two SDR codes per channel. All detected current HUD pixels stayed unchanged.
  Run 60 sampled every second display pixel on both axes. Run 62 used its current input as the filter target.
- In the static run60-turn-hud1-static capture the temporal check reduced the number of changed pixels from
  399,285 to 5,603 of 2,073,600 at Low. This measures selectivity. There is no ground-truth middle frame here.
- Console follow-up should compare a build without FSR_SHARP, the compiled filter at Off and then Low at the
  same render size and GPU load. Check the GPU time and missed frames during a slow pan past railings, a fast
  camera turn, a drive at night and a static view with text. Check for alternating edge contrast and grain in
  both SDR and HDR. No console timings for these passes yet.

### Motion and lighting corrections (development build, PC only)

The two sharpening passes also implement three optional corrections with the same R8 scratch image.
All three start off. The first pass looks up the game motion field at render resolution, projects the
midpoint into both display frames and checks visibility. Missing vectors, off-screen footprints and
current or previous HUD coverage are excluded. Single-sided visibility allows a partial blend to move
towards the visible sample. Two aligned samples that agree can stabilize a thin edge. When they disagree
in a dark region, agreement between both frames at the fixed screen position can indicate a displaced
shadow or reflection. The latter is a local brightness correction, with no reconstruction of geometry.

The first version moved some stationary pixels and increased total error in two driving tests.
The revised filter leaves a stable pixel alone and needs support from a real frame at the output pixel
for at least half the shift. It limits the change to 10 SDR or 20 HDR codes per channel and preserves alpha.
These are separate limits from the optional sharpening strength. Sharpening is skipped at corrected pixels.

The original lab check used the v111 chain from check-same.py, with a synthetic HUD. It takes the motion field and
mask at pxl_apply and the generated picture just before ui_draw. After the README build, use
`tools/fsr/check-sharpen.py --scene <scene-directory>` in the shader container, with the lab mounted at
`LAB` and `LAB_SISTER` set to this checkout. Repeat the flag to check more scenes. The capture-only
test above still runs without the lab.

- The eight reference scenes were the four three-frame captures tri-d01, tri-d02, tri-d03 and tri-foot1
  (middle frame withheld, vectors composed with the lab's occlusion rule), and the synthetic foot-h61,
  night-car-60, n93-night1-hdr and n93-night3-hdr. The last two driving captures tri-d02 and tri-d03
  were reserved until after tuning.
- With all three corrections enabled and sharpening off, the sum of absolute RGB code errors decreased
  in each scene. In the recorded replay, 245,584 pixels improved and 103,799 worsened. Running the full
  chain again for tri-d02 gave 6,531 worsened pixels instead of 6,533. Reusing the same saved inputs to
  the correction passes reproduced the counts exactly. Counts compare
  each pixel's sum across the three channels against its reference. No SDR and PQ error magnitudes are
  added across scenes. With sharpening set to Low, adaptive and HUD protection on and HDR at 50%, the
  error increased in foot-h61 versus the unfiltered picture.
- Four further 4K replays used the driving, railing, water and sky captures run62-drive-1, run69-railing-1,
  run69-water-1 and run69-sky-r1. They lack a reference middle frame. Across all twelve replays, current
  HUD pixels and pixels identical in both inputs and the generated frame stayed unchanged.
- Auto uses the existing completed GPU clock samples for the whole frame-generation list. Slim pauses Auto.
  Two successive windows of 16 samples averaging at least 7.5 ms also pause it. Full can restore the effects
  after six windows at or below 6 ms and a cooldown of 10 seconds after overload or 3 seconds after Slim,
  whichever expires later. Night lighting pauses separately at 6.8 ms for two windows. It resumes after
  four windows at or below 6.2 ms with the other corrections available. When all corrections pause,
  the shader initializes scratch until both passes can be skipped together.
  `test-quality.c` exercises the policy on the host. The thresholds are estimates pending console measurements.


### Performance build checks

The optional filter pair has its own switch after the two lighting groups. Its final barrier always runs.
The list verifier replays 96 combinations per resolution (six slots, eight switch combinations, capture on/off).
The host switch test checks all 18 headers and both filter transitions independently of Full/Slim.
The shader also rejects regions where local contrast and brightness rule out every selected correction
before fetching motion and visibility. Sharpening remains available on those pixels when it can have an effect.

The PERF4 interpolation pass avoids the optical-flow lookup and associated colour taps in three
cases. FSR uses the game estimate for the first ten frames after a reset and where the binary
disocclusion mask rejects either sample. The third case has two valid, in-bounds game samples
with identical RGB and full similarity. The optical-flow field itself is still built. The `flow lookup skipped` trace counts eligible pixels, including cases where the
old matching-vector rule would already have avoided the colour taps. An additional negative control
disables flow everywhere to verify that the comparison detects a missing fallback.

`check-stats.py` runs the FPS shader on lavapipe and checks the four modes, individual packed readings
and the 273×112 save area. `test-quality.c` checks the rolling and benchmark timing arithmetic as well
as the two GPU thresholds. The 1% low is 1000 divided by the mean of the slowest ceil(N/100) valid
game submission intervals in milliseconds. Samples across a menu, stale input, capture, or a gap of
at least 200 ms are excluded. Fewer than 100 intervals yield no low reading. The log uses -1 ms for
a missing GPU average. The 7200 interval storage limit bounds a run even if a game exceeds 120 Hz.

The final PERF4 test compared the output and inpainting mask with the earlier reference using
`check-same.py perf4 --fuzz 7 --big 4 --big50 4 --big55 6 --trace --neg` and five further scene
replays. All 26 pairs were byte-identical and all eight negative controls were detected. With the
same synthetic HUD as the earlier lab tests, the instrumented reference counted 1,137,136 and
717,963 eligible pixels out of 8,294,400 on run62-drive-1 and run62-drive-2. The railing and sky
replays counted 367,217 and 347,342, and n93-night1-hdr counted 476,358. The SDR replays use
reprojected stand-ins for the kept image. The HDR scene uses its recorded kept image. GPU waves
can still execute the lookup for neighbouring lanes. These counts do not predict a frame-time gain.

Run `tools/fsr/test-performance.sh` after the development build to check the timing logic, five menu
variants and the three generated list layouts on Linux. For a build in another directory, set
`LSFG_FSR_DIR` to the directory containing `fsr_lean.h` and `lsfg_pipe_ft_res.h`.

The first console startup check used build `badd120b`. Its log confirmed the 3023-word lists, 216 MiB
sequence and successful readback of the filter skip. That startup check never reached an active FSR
frame. The subsequent local build `e0ac9d55` includes the reset and visibility shortcuts above.
Only the PERF4 interpolation binary changed among the generated compute shaders.


### Ultra and frame pacing in the development build

The console session on 12 December used the earlier performance build, with HDR, 60% render
scale and 60 Hz output. A flight segment in Slim averaged about 5.54 ms per GPU list with
602 of 1995 game intervals over 34.5 ms. A later Full segment with sharpening and the three
corrections enabled averaged about 7.6 ms per list, with 83–90% of intervals late. The scenes
and filters changed between measurements. These samples motivated the two-second escalation
from Slim and the longer observation period for failed Full trials. They cannot establish
the savings from either change.

The two command lists remain Full and Slim. Ultra uses the Slim list with bit 10 of UI word
3 set. In a build with sharpening, lean switching and the level-1 search, each 16×16 group
of level-1 luma samples checks the four predictions left by level 2. Each lane compares four
consecutive luma codes at the predicted position. A sum of absolute differences above 16
in any lane forces the entire group to run the original search. Partial groups always run it.
The filter and scale passes still run for all groups. The test costs extra GPU work, and the
net effect depends on scene content. Separate GPU and game timing lines distinguish
`ultra` from `lean`. The latter label means Slim. The list residency summary combines both.

Run `tools/fsr/check-same.py adaptive --trace --scenes DIR ...` in the shader environment
after the development build. With the mode disabled, the reference is the stock search.
With it enabled, a CPU implementation selects the prediction or the stock search result
for each group. The trace also compares final RGB values for Slim and Ultra after inpainting
and HUD compositing, with optional image filters disabled on both paths. The trace uses
the PC interpolation chain with a synthetic HUD. Its reference is Slim, so a difference
alone cannot show which frame looks better. The percentage threshold uses the largest
channel difference at each pixel in encoded RGB, including PQ codes for HDR.

The Ultra development build passed 27 vector comparisons on lavapipe, covering four
synthetic inputs and five scene replays at three UI settings. Each 4K scene has 8160
level-1 search groups. The following differences compare two generated images per pair.

| Replay | Skipped groups | Changed RGB pixels | Pixels differing by over 1% of code range | Peak channel difference |
|---|---:|---:|---:|---:|
| run62-drive-1 | 1133 | 0.154% | 0.0032% | 9.02% |
| run62-drive-2 | 2252 | 0.219% | 0.0090% | 16.86% |
| run69-railing-1 | 2872 | 0.370% | 0.0021% | 5.88% |
| run69-sky-r1 | 4312 | 0.551% | 0.0043% | 19.22% |
| n93-night1-hdr | 1246 | 4.039% | 0.0247% | 9.19% |

Sparse large differences warrant a visual check in motion. For a console comparison, use
the same route and render scale for two 60-second runs, first Slim and then Ultra. Turn
off sharpening and all three corrections in both runs to isolate adaptive flow. Compare
GPU list time, game frame time, 1% low and late frames. Auto can switch tiers during
a run, so reserve it for a separate pacing test.

### Adaptive interpolation and queue control

The development sequence with PERF4, SHARP and LEAN now uses `fi_setup_adaptive` and the
`_uim_p4a` interpolation variant. Setup copies bit 10 from UI word 3 into word 2 of the existing
12-word counter slot. The SDK keeps words 0 and 1. This keeps interpolation at its 16-binding
limit. The original setup kernel remains available for the reference chain.

For Ultra, interpolation reuses the game samples when both sources are valid, the half-vector
is at most 16 display pixels long, the largest channel difference is at most 0.008 and normalized
similarity is at least 0.9985. For half-vectors over 16 and up to 32 display pixels, the
channel limit tightens to 0.0039 and the similarity threshold rises to 0.9995. Both HUD weights and the lighting adjustment must be zero.
The moving HUD fallback stays separate. With both sources visible, the ordinary blend gives
optical flow at most about 0.15% weight in this region. This shortcut changes the blend only
where PERF4 would still fetch the optical-flow field.

Run `python3 tools/fsr/check-interpolation.py [scene directories...]` in the shader environment
after the development build. The test checks the setup words and compares the new interpolation
pass with PERF4 on the same inputs, including the same optical-flow field. The disabled mode
must match byte for byte. Ultra must preserve the inpainting mask and stay within one SDR or
two HDR channel codes. An instrumented variant counts additional skipped lookups. The trace
counts pixels, while the GPU executes groups of lanes. The cost of the new checks and the net
effect on GPU time require a console measurement.

The PC run for build `d874a826` checked eight synthetic cases including resets, plus these
five 4K scene pairs. The table isolates the interpolation change with adaptive optical flow
enabled on both sides. Each pair kept the same inpainting mask. The largest channel difference
was one SDR code. The HDR pair matched exactly. These are individual frames.

| Replay | Additional skipped flow lookups | Pixels with changed RGB |
|---|---:|---:|
| run62-drive-1 | 6.67% | 0.0050% |
| run62-drive-2 | 10.94% | 0.0193% |
| run69-railing-1 | 0.36% | 0.0001% |
| run69-sky-r1 | 0.53% | 0.0001% |
| n93-night1-hdr | 1.37% | 0.0000% |

For the pacing test, keep GPU load fixed and compare Smoother, Lower lag and Auto on the
same route. The existing flip ring supplies display flip counts, queue depth and limiter wait
time. Auto tries a limit of two after three windows of 30 frames meeting all these conditions.

- Mean interval at most 33.7 ms and at most three frames exceeding 34.5 ms.
- At most one interval with a flip count other than two.
- At least three submissions with three or more pending flips and no waits of 4 ms or longer.

A limiter timeout immediately requests three. Two one-flip and two three-flip intervals
within any eight samples at queue depth two also request three, even across a window
boundary. Six intervals of 38 ms or longer in eight, or four intervals both over 34.5 ms
and uneven in twelve, also trigger early recovery. Otherwise the fallback requires one 30-frame
window averaging at least 34.2 ms, eight late intervals, four uneven intervals or five waits
of at least 4 ms. Gaps and invalid samples break the streak. A separate GPU load rule
counts pairs as the smaller of the counts of one-flip and three-flip intervals in a window.
At least two pairs covering at least 20% of intervals count as uneven pacing. The pairs need
not be adjacent. Only Auto GPU load responds. Fixed GPU load and automatic queue depth
can be used together. These interval counts do not measure controller latency.

### Live resolution feasibility

The launch scale sets the allocation size. With `FSR_DRS=1` the injector can also select a
smaller sequence within it. The three generated layouts differ in scratch offsets, texture
sizes and vector validation thresholds.

| Render scale | Input | Sequence allocation | Vector samples | Rejection threshold |
|---|---|---:|---:|---:|
| 60% | 2304×1296 | 216 MiB | 46656 | 52 |
| 55% | 2112×1188 | 202 MiB | 39072 | 43 |
| 50% | 1920×1080 | 182 MiB | 32400 | 36 |

[ViceTuner](https://github.com/HSgod/ViceTuner/blob/3bc72871fa548c7535302b648eb753af2bc5601d/src/vt/vt_bridge.c#L328-L334)
uses the launch scale as a ceiling. Its [dynamic resolution controller](https://github.com/HSgod/ViceTuner/blob/3bc72871fa548c7535302b648eb753af2bc5601d/src/vt/vt_bridge.c#L630-L650)
reduces the internal scale in two percentage point steps and waits longer before raising it.
Its [frame generation code](https://github.com/HSgod/ViceTuner/blob/3bc72871fa548c7535302b648eb753af2bc5601d/src/fg/fg_runtime.c#L493-L535)
reads the motion texture dimensions and checks depth against them. We still need to observe
whether the game changes texture dimensions, the active area within a larger texture, or both
when the scale changes on our build.

AMD sets [maxRenderSize at context creation](https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK/blob/7539ae8b6568ad29ed78a753404351daf3b5cca7/Kits/FidelityFX/framegeneration/fsr3/internal/ffx_frameinterpolation.cpp#L484-L485)
and [renderSize per frame](https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK/blob/7539ae8b6568ad29ed78a753404351daf3b5cca7/Kits/FidelityFX/framegeneration/fsr3/internal/ffx_frameinterpolation.cpp#L1018-L1019).
Our [constant generator](fichain.py#L242-L267) sets both to the same size within each
sequence. Selecting the complete sequence also updates motion scaling, dispatch sizes,
depth history dimensions and vector validation thresholds together.

An offline comparison of the three generated `lsfg_pipe_ft.h` tables found that all 74
owned images fit at the 60% offsets without overlap. All five aliases kept their parent
image and relative offset. The 131 pass entries used identical resource bindings across
scales, but 16 had different dispatch sizes and 21 had different push constants. These
counts include alternative passes. The check covers storage and table entries only.

The experimental [controller](drs.h) samples real game intervals in windows of 30 frames.
A slow window averages at least 35 ms with at least half the frames over 34.5 ms. Three
slow windows request a lower scale. A smooth window averages at most 33.65 ms with at most
two late frames. Raising the scale takes 15 smooth windows, doubling up to 120 if a higher
scale proves too expensive within 20 seconds. A change discards partial measurements and
starts a five-second cooldown. Auto waits for the initial copy guard to pass.

The [transition](drsinject.h) keeps the allocation and display buffers. It stops submitting
our lists and vector copies, waits for queued flips, checks the last copy tag and, in a
pair build, the GPU list count. It then changes a single aligned scale value. Three distinct
upscaler calls must agree on motion and depth descriptors at the requested size. Colour
can match that size, the launch allocation or the 4K display. The injector replaces the sequence prefix and
reads it back, rebuilds the two copy slots and checks fresh GPU tags. The first three
successful lists fill history while the game presents real frames alone.

Host coverage in `tools/fsr/test-performance.sh` includes the generated layouts, a simulated
60% → 55% → 50% → 60% cycle, rollback on mismatched depth, upload failure and missing GPU
copies, and a stopped display or stale list count. A separate fake display exercises the
real flip callback. The first console attempt rolled back (see below). On a 60% start, compare the same
route with Auto off and on. Check `fsr: DRS`, the reported scale and the time without
interpolation. Confirm recovery after the heavy scene and check for visible artifacts.
The host simulation cannot establish whether the game exposes the smaller descriptors.

The benchmark suppresses its next-start resolution hint for
incomplete runs, fewer than 1200 frames, mixed settings, live scale changes, pending
graphics or scale changes, and the 50% minimum. The hint is a
trial recommendation. CPU-bound scenes may gain little from lowering render resolution.

### Coordinated quality and pacing checks

The development controller gives queue recovery priority over changing GPU load or scale. In
Auto GPU mode, a heavy Full window pair pauses remaining Auto corrections. Sustained pressure
then steps through Slim, Ultra and, if enabled, a pause of adaptive sharpening. Only then may
Auto resolution step down. Fixed GPU choices leave the separate resolution control active.
Upward resolution probes remain possible after switching GPU mode below the launch ceiling.
A DRS change invalidates a running benchmark for comparison purposes.

The host suite compares cached descriptor tables byte for byte with tables built separately
for every history slot. It covers all three sizes, display address changes and HDR changes.
Templates are populated on first use per size. Each pass with an external reference is
rebuilt on every visit. During the disarmed handover one verified 64 KiB transfer initializes
the control area, both blocks and their restore tables. The drain, input stability checks,
GPU stamps and history warm-up remain in place. Measure the actual interruption on hardware.

Run `check-stats.py` for overlay bounds and graph packing, and `check-sharpen.py` for synthetic
SDR/HDR edges, exposure, large displacement and transient cases. Captures check code bounds,
HUD protection and stationary pixels. These tests establish neither perceptual quality during
a pan nor GPU cost on the console.

#### Adaptive sharpening replay

Replaying the eight reference inputs listed under motion and lighting corrections with
all three fixes, adaptive Low, HUD protection and 50% HDR strength reduced the sum of
absolute RGB code errors against the unfiltered picture in each scene. Relative to the
previous Low filter, six scenes improved. The earlier filter was closer to the reference
in n93-night1-hdr and n93-night3-hdr. Across the eight comparisons with the unfiltered
picture, 289,334 pixels improved and 163,396 worsened, versus 421,949 and 425,328 with
the previous Low filter. The new filter changes fewer pixels in both directions.

With sharpening off and all three fixes enabled, 244,993 pixels improved and 103,495
worsened relative to the unfiltered picture. All eight scenes had a net reduction in
absolute error. Applying the same damping to corrections as to sharpening lost useful
detail in fast motion, so only adaptive sharpening gets the motion-based gain.
The transient check still applies to repairs. Current HUD and stationary pixels stayed
unchanged across these eight scenes and the four replays without a reference middle
frame. The replay uses the same saved pre-filter inputs across versions. It cannot
establish whether a sequence looks less shimmery in motion.


### Driving test follow-up

The first on-console attempt at 60% → 55% held interpolation, drained the queue and
confirmed the new scale, then timed out waiting for stable inputs. Recovery verified
copies at 60% after 2,205 ms and resumed interpolation. The original log did not
record the texture dimensions. It cannot distinguish late delivery from a different
allocation layout or rotating descriptors.

The new input check waits up to two seconds. It skips reads crossing a publication
boundary and requires three distinct calls with the same valid motion and depth
descriptors. Colour can retain the launch size because the interpolation samples
the 4K display pair. A timeout reports the last sizes, observed calls, read failures,
races, missing inputs, rejected colour or geometry, pair changes and match streak.
The host simulation covers late delivery, fixed launch colour, a rotating pair,
invalid colour and a direct Auto50 round trip. On hardware, check the new
`DRS inputs ready` or `DRS input timeout` line before diagnosing the next attempt.
Auto50 still requires verified depth and motion at 1920×1080.

Two subsequent console tests requested 55% → 50% while keeping the post-processing
output at 2560×1440. Colour, motion and depth stayed at 2112×1188. In the second
test the active viewport also stayed at 2112×1188 across 76 distinct calls in
2,002 ms. Neither test supplied the requested input size. Recovery verified GPU
copies at 55% after 2,756 and 2,750 ms respectively and suspended Auto. The host
suite now simulates this fixed viewport and checks that only recovery uploads a
sequence. Use 50% at launch to test SOLIZ on this configuration.

The short-window controller tests use six slow intervals in eight for queue recovery
and ten in twelve for an earlier GPU load reduction. The coarse-flow path keeps the
predicted vectors during missing updates. `check-same.py adaptive` compares that
choice against a CPU model with both states of the Ultra flag. `check-interpolation.py`
checks output colour, interpolation masks and warm-up. These checks cover synthetic
inputs. The GPU time of the new list and the effect on frame pacing need a console run.

The standalone Vulkan experiment ran 21 rounds per mode with 16 compute rounds.
The software device verified 1,048,576 words for each workload. Only one timestamped
queue was available. The console submission order stays unchanged until hardware
overlap and the dependencies between passes can be verified.

#### Filter replay after the driving test

On the same eight saved inputs with reference frames, all three corrections together reduced
total absolute RGB code error in every scene relative to unfiltered interpolation. This held
with sharpening off (242,431 pixels closer, 102,602 farther) and adaptive Low at 50% HDR
strength (283,984 closer, 158,369 farther). Relative to the preceding build with adaptive Low,
five scenes improved and three regressed. The largest regression was foot-h61. The filter
now leaves even very faint current HUD alpha untouched. The extra headlight rule stays SDR
only after a regression in the first HDR night replay. A separate synthetic test checks that
an isolated fast contour and a contour supported by an adjacent vector take different paths.

The five-tap Ultra filter alone with adaptive Low and HUD protection reduced error in
n93-night1-hdr and increased it in night-car-60. In run62-drive-1 and run69-railing-1,
the largest shift was one SDR code. No reference middle frame was available for those two.
The Stability preset leaves the filter off. These single-frame replays cannot measure
flicker, the appearance of spinning wheels in motion, or the cost on PS5.

#### Intermediate scale probes

Run `python3 tools/fsr/check-atlas.py --probe-scales` in the same shader environment.
The 2016×1134 (52.5%) and 2208×1242 (57.5%) probes passed the atlas and mip-chain
comparisons at 3840×2160 output. The game pyramid uses ten levels in the former case
and eleven in the latter. These probes test synthetic Vulkan inputs only. They do
not establish which texture sizes the game publishes, valid live copy layouts, or
a performance benefit. The selectable sizes remain 50%, 55% and 60%.

#### Ultra+ and session adaptation

The PC comparison in `check-same.py adaptive` matched the CPU model in 32 cases.
At level one, Ultra+ permits a sum of absolute differences up to 24 per group of four
luma samples when both predicted motion components are within four pixels. The
usual limit is 16. The whole block has to qualify. Partial border blocks still refine.
Matching the model checks the decision rule. Its GPU cost on PS5 is unknown.

Run `tools/fsr/test-performance.sh` against the generated headers for each build.
The host tests exercise repeated failed trials, cooldowns, queue recovery, automatic
budget changes and restoring the saved settings after a cancelled or completed A/B run.
For a console comparison, use Triangle on Benchmark with FG enabled. Compare the
two `FSR A/B` lines after four legs. Each mode gets two 15-second samples, with one
second discarded at the start of each leg. Keep the route and camera movement as
consistent as possible. The test suspends automatic scale and queue changes and
disables the filters so they do not obscure the optical flow comparison.

On a regular benchmark, `FSR detail` reports the slowest 0.1% as FPS from the mean
of the longest ceil(n / 1000) intervals, with a minimum of 1,000 intervals. A kept
list requires fresh motion, no cut and no invalid-vector fallback. The count excludes
gaps in observation. A list can pass these checks without reaching the display.
The Vulkan gate tests include overlapping rejection reasons and counter wrap.

For pass timings, use Square on FPS counter in a separate `FSR_PROF=1` build.
Pair the 200-list capture with that build's manifest in `check-prof.py`. Interpret
overlapping passes as groups when ranking their contribution to total time.

#### Filter replay with motion and HDR guards

The two filter settings (448 and 477) were replayed on twelve saved 4K inputs.
For each setting, all eight captures with a reference middle frame had lower total
absolute RGB error than the unfiltered result. Compared with the preceding filter
build, four improved and four regressed. The largest regression was tri-d03.
The four remaining captures had zero changes to pixels marked stable or HUD by
the replay checks. Individual frames cannot establish whether a moving fence
flickers less or whether a particle trail looks better in motion.

#### Session stability and faster pans

In the first two seconds of a Full probe, eight intervals from 35.5 through
60 ms among ten trigger early recovery. In the 36 ms host test the decision
arrives after eight intervals (288 ms). The earlier rule needed 28 intervals
(1,008 ms). This measures the decision only. A handover can take longer. The
test also covers breaks in sampling and isolated stalls. A promotion now
requires at most two uneven intervals and at most 10% late frames per window,
even if the mean and the number of short/long pairs look good.

The Ultra+ interpolation shortcut uses the two colour checks from Ultra with
maximum midpoint travel of 32 and 48 pixels instead of 16 and 32. The stricter
check applies in the outer range. The existing warm-up, HUD, light selection
and visibility checks stay in place. The normal and diagnostic builds passed
the host tests and 30 negative controls for each generated resolution.

Run `python3 tools/fsr/check-interpolation.py` in the shader environment with
optional lab scene directories as arguments. The trace counts individual
pixels and complete 8×8 groups where the second colour lookup can be avoided.
For example, on run62-drive-2 the extra pixel skips with Ultra+ covered 11.85%
of the frame, but only three whole groups qualified. On n93-night3-hdr the
figures were 1.66% and 5,395 groups. The other lanes in a wave can still keep
the branch active. GPU timing requires a console run. In the eight distinct
SDR/HDR replays, the interpolation shortcut alone changed at most one code per
channel. This excludes the optical flow search change and final filters.

For the filters, run `python3 tools/fsr/check-sharpen.py --replay path/to/*.npz`
with saved inputs containing frame, prev, cur, fx, fy, mask, hud, kept and
optionally truth. These are local test data. Relative to build 5495b6a7,
stronger contour correction and asymmetric SDR lighting reduced summed RGB
absolute error in all eight scenes with a middle frame, with and without
adaptive Low. The tests used these scenes during tuning. More individual
pixels moved farther from the reference in some scenes. This test cannot
establish a general quality improvement or judge flicker during play.

For a local session log, use `python3 tools/fsr/check-session.py mihawk.txt --last 2`
or choose a range with `--after 720 --until 780`. Use `--split` for one summary per
window. Use `--scale 55` to select windows at a confirmed 55% scale. A DRS request
alone cannot confirm a change. Transition windows, including rollbacks, are excluded
from that selection. The counters refer to log
markers, not seconds. The script drops partial windows and gaps, separates
game times by FG state and tier, and weights rounded means by sample count.
GPU batches can straddle game window boundaries. Stumbles belong to the
entire window, including any tier change. Cut and invalid-vector counts may
overlap. Use FG kept from the regular benchmark for a direct acceptance count.

#### Temporal sharpening guard

`check-sharpen.py` now tests signed excursions at a fixed pixel, a moving
gradient, and twelve midpoints of a synthetic texture translated at 0.2,
0.8, 1.4 and 2.0 pixels per interval. The test checks a clean midpoint
and a softened one, in SDR and 10-bit HDR, for both adaptive Low paths.
With the old shader (3ca1733f), sharpening sometimes made an excursion
larger even when both input codes agreed. None of the eight new synthetic
pan cases amplified those excursions. Sharpening reduced the total absolute
error of all four deliberately softened inputs. It also changed some
already correct pixels in the clean inputs.

The new lite SDR path requires the midpoint to be inside both the local
range and the interval between the two real samples. It clamps the shift
to that intersection. One SDR code is a larger step than one HDR code.
For HDR the lite path only suppresses sharpening when the two originals
agree within one code. The regular adaptive path rejects a shift away
from agreeing originals. This reuses the existing taps. The console
sharpening kernel grew from 5,856 to 6,024 bytes with unchanged resource
registers, no added pass and no extra image allocation.

With lite Low on the six SDR inputs with a reference, 136,460 shifts in
the previous build moved beyond the range of the two sources. The new
path had zero such shifts. The total additional RGB absolute error from
sharpening fell from 240,685 to 34,109 codes. On the two HDR inputs,
the reduction in error relative to Off fell from 58,927 to 56,420 codes.
The more conservative filter can therefore leave some real detail softer.
These are per-filter replays and include tuning inputs. They cannot establish
the appearance of the final image in motion or GPU time on the console.

#### Benchmark waits and quality changes

With build 3ca1733f, a 60.01 second Auto benchmark in HDR at 60% had 1,782
game intervals. There were 1,278 limiter waits, 42 intervals with a flip
count other than two and eight game intervals of at least 50 ms. The queue
was already at three. The menu recommended three again, while the log
reported steady timing. The old counters do not say how often the waits
and long frames coincided. The 1% low was 20.79 FPS at 29.70 game FPS
overall. A separate three-window segment at 60% in Ultra+ showed a weighted
mean list time of 5.17 ms over 3,005 lists. Most input was camera movement
with brief driving. Neither sample represents a whole driving route.

Use `python3 tools/fsr/check-session.py mihawk.txt --benchmarks` on a local
log to read the completed runs. Add `--last 2` to limit the results.
The `FSR waits` line in newer builds joins each game interval to the
requested sleep after the previous submission. The reader reports rates
of 50 ms or longer intervals separately for requested waits of at least
4 ms and shorter or absent waits. A group with zero samples has no rate.
The duration is unavailable in older logs. The sampled stumble log alone
cannot give these rates because it omits intervals with exactly two flips.

The queue controller still sees limiter waits. The image quality budget
responds to late frames and uneven flips. Auto also checks the first five
seconds after moving to Slim for 32 intervals of 35 to under 50 ms in
the last 40. On a synthetic sequence of 35.4 ms intervals this moved to
Ultra at 1,132.8 ms instead of 2,053.2 ms. A one-second burst of 28 frames
at 36 ms followed by normal intervals did not trigger that shortcut. Pauses,
gaps and tier changes clear the history. This measures the decision time
only. A game FPS benefit depends on the scene and GPU work saved.

#### Confirmed 60 Hz and queue sampling

On c45d3bcc, the 60-second runs counted 341/1794 and 215/1797 game
intervals with other than two flips. Neither recorded a wait of 4 ms
or more or a game interval of 50 ms or more. The flip status at a game
submission contains the timestamp of the last shown flip. A delta of
50.1 ms covering three flips is consistent with steady 60 Hz presentation.
It does not establish that one image stayed on the screen for 50.1 ms.

Two snapshots with timestamps, queue depth and a three-flip interval in
that session supply 60 adjacent observations. All 13 raw exceptions fit
the queue boundary rule. A later driving capture showed the same 1/3
sampling intervals with unlimited queue depth (no waits, pending 4) and
with the Smoother limit, so the classification now uses only the shown
flip interval: at confirmed 60 Hz an interval of 1, 3, 4, 5 or 6 flips
whose shown time is within 1.2 ms of that many 16.67 ms refreshes is a
queue phase crossing (steady presentation). Two flips are timed; a shown
time at least half a refresh too long is delayed; other mismatches remain
unknown. This removes false `Uneven flips` health events and Auto tier
changes from the queue limiter's phase, including with Unlimited or two
pending flips. Invalid or missing samples retain the raw count. Menu
comparisons, queue control, A/B and the legacy `stumbles` line remain
raw. The 30 s report now also prints `pacing: N uneven of M game frames,
D delayed, Q queue phase, W waits >= 4 ms`; only uneven counts the
classified cadence. Actual visible image content and individual refresh
times between samples remain unknown.
