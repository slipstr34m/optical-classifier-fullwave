# GATE 5 — publishing the interactive page (and showing the slides)

The page is public at https://shresthrana.com/light (published by the human, 2026-11-17). The slides exist as a
private preview that only the owner of the Claude account can open.

## Decided

- **Question 1, 2026-11-17, in chat:** "go to my Obsidian setup on local and set everything up there so that it
  can run and host this solver on that page." That is (a), the human's own website: shresthrana.com, built with
  Obsidian Publish from the vault "thinking". The agent packed the page into that vault (`page/obsidian.py`:
  `assets/ocf-*.png`, the LIGHT DEMO block in `publish.js`), added the note "a block of plastic that reads
  handwriting" (permalink `light`) and a line for it on the home note `me.md`. Publishing is the human's own
  action in Obsidian (Publish changes); the agent has not published anything. Checked against a mock of the site:
  `artifacts/page/obsidian_check.txt`.
- **Published by the human on 2026-11-17:** https://shresthrana.com/light (the note, `me.md`, `publish.js`, the five
  attachments). A layout fix to `publish.js` followed the same day (CHANGELOG, 2026-11-17 21:00).
- Question 2 (the slides, the talk's length) is still open.

## What to look at

1. **The page** (private preview): https://claude.ai/artifact/VptWwUxzekJmT9xcX7N3Ne
   The same page for any web server is the four files `index.html`, `det.bin`, `block.bin`, `planes.bin`
   (22.2 MB together) that `python page/build.py ...` writes to `page/dist/` (see README, "The interactive page").
   For a host that serves no binary files, the same bytes as text: `optical-classifier-fullwave.html`, `det.txt`,
   `block.txt`, `planes.0.txt`, `planes.1.txt`, `planes.2.txt` (29.5 MB together).
   What to try: draw a digit and press Run, or press Example; tap the mini-player in the scene's corner to swap in
   the side view with the light's wave crests; expand the scene; move "Slice the block"; press "Replay the design";
   turn the scene by dragging; open it on a phone.
2. **What the page claims and where each claim comes from**: `artifacts/page/build.json` (which block, which
   sweeps, which commit built it, how the stored fields compare with the full simulation, checksums),
   `artifacts/page/check.txt` (both variants driven in Chrome at desktop and phone width, with reduced motion and
   without WebGL 2), `artifacts/page/drawn.txt` (four digits drawn by scripted mouse strokes).
3. **The slides** (private preview): https://claude.ai/artifact/4mvuJ7BAt7RK6dAC5yM8V3
   Slide 10 says how AI was used. It is a draft of *your* statement to the class: reword it so that it says, in
   your words, what you did and what the agent did, and check it against the course's policy on AI tools.
   Slide 8 has a blank for the page's public address.

## The questions

1. May the page be published where anyone can open it? If yes, where:
   (a) your own website (copy the four files from `page/dist/`);
   (b) GitHub Pages from this repository, once you have made it public (the four files, 22.2 MB, would be
       committed under `docs/page/`);
   (c) not public: share the private preview by hand from its Share menu.
2. Are the slides right for the talk, and how long is the talk? There are 10 slides and 1 spare for questions.

## How to approve

Say so in chat (the agent records it here), or add below a line of its own, starting at the left margin, of the
form shown in `docs/PLAYBOOK.md` section 7, and say which of (a), (b), (c).
