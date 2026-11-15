# GATE 5 — publishing the interactive page (and showing the slides)

Nothing has been published beyond this repository. The page and the slides exist as private previews that only
the owner of the Claude account can open.

## What to look at

1. **The page** (private preview): https://claude.ai/artifact/VptWwUxzekJmT9xcX7N3Ne
   The same page for any web server is the four files `index.html`, `det.bin`, `vol.bin`, `block.bin` that
   `python page/build.py ...` writes to `page/dist/` (see README, "The interactive page").
   What to try: let the design replay run, let a test digit go through, draw a digit, turn the scene, open it on
   a phone.
2. **What the page claims and where each claim comes from**: `artifacts/page/build.json` (which block, which
   sweeps, how the stored fields compare with the full simulation), `artifacts/page/check.txt` (the page driven
   in Chrome at desktop and phone width), `artifacts/page/drawn.txt` (four digits drawn by scripted mouse strokes).
3. **The slides** (private preview): https://claude.ai/artifact/4mvuJ7BAt7RK6dAC5yM8V3
   Slide 10 says how AI was used. It is a draft of *your* statement to the class: reword it so that it says, in
   your words, what you did and what the agent did, and check it against the course's policy on AI tools.
   Slide 8 has a blank for the page's public address.

## The questions

1. May the page be published where anyone can open it? If yes, where:
   (a) your own website (copy the four files from `page/dist/`);
   (b) GitHub Pages from this repository, once you have made it public (the four files, 7 MB, would be committed
       under `docs/page/`);
   (c) not public: share the private preview by hand from its Share menu.
2. Are the slides right for the talk, and how long is the talk? There are 10 slides and 1 spare for questions.

## How to approve

Say so in chat (the agent records it here), or add below a line of its own, starting at the left margin, of the
form shown in `docs/PLAYBOOK.md` section 7, and say which of (a), (b), (c).
