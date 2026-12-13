# Witness — 3-minute demo script

**Beats:** problem → type crash location → agent walks Street View live → cameras
with evidence → approve letters → "Swans automated list 1; we built list 2."

---

**0:00 – 0:25 · The problem**

> "A personal-injury firm wins or loses on proving fault — and the crash video that
> settles it sits on somebody else's camera. That footage gets overwritten on the
> owner's schedule, so the firm mails preservation letters to every nearby premises
> as fast as it can. Today a paralegal finds those premises by hand on Street View —
> or the step gets skipped, the footage is overwritten, and the claim is gone."

**0:25 – 0:45 · Type the crash location**

> "This is Witness. One box: the crash location." *(type `29.7966, -95.3985` — the
> Houston Heights residential coordinate — press **Find footage**)* "The map drops
> the crash pin, draws the 100-metre ring, and fills in list 1 — every business
> around it with a mailable address, phone and website. That part's from
> OpenStreetMap, free public data."

**0:45 – 1:45 · The agent walks Street View, live**

> "Now watch the status line. This is the part that didn't exist: a computer-use
> agent is literally walking Street View, frontage by frontage — 'Opening Street
> View at 1420 W 14th… panning…' — and Claude is judging what it sees. Pins flip
> magenta as cameras are confirmed, while the agent is still walking. You can watch
> it work in real time."

**1:45 – 2:15 · Cameras, with receipts**

> "Here's the rule that makes it trustworthy: **a camera only counts if you can see
> it.** Every magenta pin has an evidence screenshot — click it, there's the dome
> camera over the door. Confidence 0.7 or higher with an image, or it doesn't make
> the list. Brazos Dry Cleaners? The agent saw a shape it couldn't confirm — so no
> camera claimed, no letter. We only claim what the evidence shows."

**2:15 – 2:45 · Approve the letters**

> "Click a camera premises and here's the drafted preservation letter — mailable
> address, incident window, where the camera was seen. A human approves each one.
> One click, letter approved, ready to mail. Nothing is sent from the app — a person
> stays in the loop, because these are legal letters."

**2:45 – 3:00 · Close**

> "Swans already automated list 1 — the business list. We built list 2: which
> premises actually have the camera, proven with evidence, letters drafted and
> approved in minutes instead of skipped entirely. Witness — find the footage before
> it's overwritten."

---

### Fallbacks if the demo stumbles

- Street View/agent slow: keep talking over list 1 results, which land first —
  "the businesses are already in while the agent keeps walking."
- `frontend/mock.html` is a static walkthrough of the same flow if live data fails.
- Questions about accuracy: show an evidence image and say the 0.7 rule out loud.
