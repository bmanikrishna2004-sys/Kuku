# Finding Promos in Microdrama Screenplays

**Problem 1: Find the Promos** · Show: *I Married a Broken Soldier. He was a Duke* (50 episodes)

## 1. Why I picked this problem
Today an editor watches every episode of every new show to find promo moments by hand, and Kuku releases new shows every week. For 50 episodes of ~2 minutes each, that's about 100 minutes of watching per show before a single promo is cut. Promos are also how new viewers find a show, so a better promo directly means cheaper installs.

I picked this problem because the output can be checked: every promo is a set of timestamps I can verify against the script. That let me measure quality instead of guessing.

## 2. Assumptions
- **Script time = video time.** The screenplay timestamps match the final cut closely enough; an editor can nudge a cut by a second.
- **"First 3 seconds" means the promo's first 3 seconds**, not the episode's, so a promo can start mid-scene.
- **Spoilers are fine.** Microdrama ads on ReelShort and DramaBox often lead with the biggest twist, because the goal is installs.
- **A human approves.** The tool gives the editor a ranked shortlist; it does not post anything on its own.
- **Text only.** I judge from the script, not the video, so acting, music and visuals aren't scored.

## 3. How it works
My main idea: **let the AI judge the drama, but let code own the timestamps.** Language models are good at "is this a shocking moment?" and bad at precise numbers, so I never let the model write a timestamp.

1. **Read the scripts (code).** Each episode becomes a list of numbered lines (dialogue, action, sound), each with its exact start and end time. 50 episodes give 3,727 lines.
2. **Find promos (AI, one call per episode).** The model reads the episode and picks up to 3 promos. It answers with *line numbers* (start line, end line), plus the hook, the cliffhanger and one line on why it works. A promo can join 2–3 pieces of the same episode, and a separate step tries promos that join moments across episodes.
3. **Check the rules (code).** Code converts the line numbers into real timestamps and checks that each line exists and the promo is 20–60 seconds long. If a pick breaks a rule, the model gets one chance to fix it. A made-up timestamp can't get through.
4. **Fresh-viewer test (AI).** A second prompt plays a TikTok user who has **never seen the show**. It reads only the clip and scores: would I stop scrolling? Do I understand it? Do I need to know what happens next? This directly tests "makes sense on its own".
5. **Rank (code).** The fresh-viewer score counts most. Then come simple checks on the actual first and last 3 seconds (a shocking line or action at the start, an open question or an episode-ending beat at the end) and a sensible length. Duplicate picks of the same moment are removed.

**Easy to swap the model:** the tool talks to any OpenAI-compatible API, so moving from Gemini to another model (or one Kuku provides) is a two-line settings change, with no code change.

## 4. Results: which promos I'd post first
The full run on all 50 episodes produced **81 ranked promos in about 8 minutes at zero cost** (Gemini free tier). Top 5:

| # | Promo | Episode and timestamps | Hook (first 3s) | Cliffhanger |
|---|---|---|---|---|
| 1 | Proclaiming the Rightful Duke | Ep42 00:18.00–01:17.50 (60s) | A nobleman orders guards to arrest the "dead" man; they refuse | He turns to the usurper and vows to take back everything |
| 2 | A Wife's Sacrificial Defiance | Ep12 00:44.00–01:27.21 (43s) | Her sister says she wants to see her crawl | She accepts a dangerous task to save her husband |
| 3 | He Won't Let Them Touch Her | Ep15 00:47.40–01:26.00 (39s) | A thug shoves a woman onto the stones; she screams | Her husband faces three armed thugs |
| 4 | Discarded Daughter to Mysterious Bride | Ep3 00:58.30–01:25.40 + 01:59.80–02:25.75 (53s) | A mother orders guards to throw her own daughter out of the church | A scarred stranger kneels and asks for her hand |
| 5 | Discretion Has a Price | Ep50 00:00.00–00:35.00 + 01:10.80–01:18.60 (43s) | A woman seduces a priest | A maid catches them through the door |

**Why this order:** I'd post the promos that sell the show's core fantasy first: an underdog who is humiliated and then protected or restored (#1, #3, #4). They have an instant, physical hook and need no backstory: you see who is cruel and who is wronged within seconds. #2 and #5 are strong but rely more on the dialogue landing. The full list with all 81 promos, scores and reasons is in `report.md`.

## 5. How I know it's good, and where it fails
- **Rules are guaranteed:** every promo has real line numbers and a 20–60s length. 8 picks broke a rule and were fixed after feedback.
- **The model can't grade its own work.** It rated almost all its own picks 9–10/10, so self-scores couldn't separate good from bad. The fresh-viewer test spread scores from 2.7 to 8.3 out of 10, so I rank on that instead.
- **Comparison with a simple rule:** "end on the episode's cliffhanger, start on the strongest line." 7 of my top 10 overlap with that rule's clip, so the AI mostly agrees with common sense and adds better start points and multi-part cuts.

**Where it picks badly** (from checking 20 picks line by line against the scripts):
- **The hook comes late.** Only 11/20 had a strong first 3 seconds; often the shocking moment arrives 3–9 seconds in. I added a fix that moves the start forward to the strongest nearby line (applied to 12 promos).
- **Some endings resolve the tension.** 15/20 ended on a real cliffhanger, but some ended after the payoff (e.g. a hug). These are flagged for the editor.
- **Duplicates.** The model sometimes picked the same moment twice; I now remove clips that overlap or end on the same line.
- **Backstory-heavy clips.** Lines that mention names or objects from earlier episodes confuse a new viewer; the fresh-viewer test pushes these down.
- **Cross-episode promos are weak.** Only 1 survived; the joined pieces were usually too long.
- **Two episodes (36, 39) failed** because the model returned broken output; the tool now recovers from this.

## 6. Scaling to every show
- **Cost and speed:** about 64 AI calls per 50-episode show. That's free on the free tier, or a few cents on a paid API. One show takes ~8 minutes, and shows can run in parallel.
- **Human in the loop:** the editor reviews the top 10 instead of watching 50 episodes (~15 minutes instead of ~100) and approves, nudges or rejects each one. Rejections become examples that improve the next run.
- **How I'd know it works:** editor time per show, the share of the top 10 that editors accept (target above 60%), and, most important, the posted promos' **3-second hold rate, click-through rate and cost per install** compared with hand-picked promos.
- **Next steps:** use the video and audio too (a real slap, a music sting), and learn the ranking weights from actual promo performance.

## 7. AI tools I used, and where they got it wrong
I used **Claude Code** to help build the tool and **Gemini (free tier)** as the model inside it. One place it went wrong: Gemini gave its own picks near-perfect scores, and my first ranking trusted them, so a clip that was never tested by the fresh viewer came out at #1. I caught this by reading the ranked list, and changed the rule so a promo can only rank high if the fresh-viewer test has scored it.
