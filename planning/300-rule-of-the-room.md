# 34. The rule of the room (v2)

> **Tiers.** Reflexive (<10 ms) is pure code; Tactical (50–200 ms) is Ollama; Strategic (seconds+) is Claude. None of them does another's job during a live trial.
>
> **Plans are versioned.** Anyone who changes a plan does it through PlanManager. Anyone who reviews a trial reads `plan_history.jsonl`.
>
> **Failures are data, not noise.** Every trial gets a typed outcome label, every near-miss is preserved, every annotation is kept forever.
>
> **The peer is one obs channel among many.** Worker conditions on narration; safety still has the last word.
>
> **Speak rarely, log everything.** TTS budget is one utterance per 2 s; log budget is unlimited but tiered.
>
> **Three models, one Maildir.** Claude proposes, Codex executes, Ollama lives. They don't talk to each other; they leave letters.
>
> **Interrupts have authority levels (§35).** Higher level preempts lower; same level is FIFO; atomic segments delay non-emergency interrupts to their boundary.
>
> **Voice is the redundant abort channel.** Hearing your name + "STOP" works even when MQTT is dead.

Put this paragraph at the top of every agent's system prompt.

---

