"""Deterministic offline LLM (ARCHITECTURE.md §10.1).

Every caller passes a structured `ctx` alongside its prompt, so the mock never parses prompts and never
sees anything the real model would not see. It is case-agnostic: it works for the classic case and for
generated cases, makes the whole game playable without an API key and keeps tests reproducible.
"""

from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
from typing import Any

SAMPLES_DIR = Path(__file__).resolve().parent.parent / "casegen" / "samples"


class MockLLM:
    def respond(self, purpose: str, ctx: dict[str, Any]) -> dict[str, Any]:
        handler = getattr(self, f"_{purpose}", None)
        if handler is None:
            raise KeyError(f"mock has no handler for {purpose!r}")
        return handler(ctx)

    # ---- NPC reply ------------------------------------------------------------------------
    def _npc_reply(self, ctx: dict[str, Any]) -> dict[str, Any]:
        segs: list[dict[str, Any]] = []
        for m in ctx.get("must", []):
            segs.append({"text": m["spoken"], "items": [m["id"]], "claims": []})
        for a in ctx.get("allowed", [])[:2]:
            segs.append({"text": a["spoken"], "items": [a["id"]], "claims": []})
        for lie in ctx.get("lies", [])[:1]:
            if len(segs) < 3:
                segs.append({"text": lie["spoken"], "items": [], "claims": [lie["id"]]})
        if not segs and ctx.get("repeatable"):
            r = ctx["repeatable"][0]
            segs.append({"text": f"Like I said. {r['spoken']}", "items": [r["id"]], "claims": []})
        if not segs and ctx.get("pending_line"):
            segs.append({"text": ctx["pending_line"], "items": [], "claims": []})
        if not segs:
            segs.append({"text": ctx.get("deflection") or "I don't know anything about that.", "items": [], "claims": []})
        return {"segments": segs[:3], "emotion": ctx.get("emotion", "calm")}

    # ---- officer question -------------------------------------------------------------------
    def _officer_turn(self, ctx: dict[str, Any]) -> dict[str, Any]:
        first = ctx["target_first"]
        history: list[dict[str, Any]] = ctx.get("history", [])
        tactic = ctx.get("style_hint") or (ctx.get("preferred_tactics") or ["neutral"])[0]
        asked = {t for h in history if not h.get("referenced_items") for t in h.get("topics", [])}
        used = Counter(i for h in history for i in h.get("referenced_items", []))
        focus = list(ctx.get("focus_topics") or []) or list(ctx.get("public_topics") or [])
        known = {k["id"]: k for k in ctx.get("known", [])}
        refs = [known[r] for r in ctx.get("refs", []) if r in known]
        intro = ctx.get("intro") if not history else ""
        gentle = tactic in ("empathy", "rapport")

        def say(text: str, t: str, topics: list[str], items: list[str]) -> dict[str, Any]:
            return {"utterance": f"{intro} {text}".strip(), "tactic": t, "topics": topics, "referenced_items": items,
                    "end_conversation": False}

        def confront(k: dict[str, Any]) -> dict[str, Any]:
            topics = [t for t in k["topics"] if t in focus] or k["topics"][:2]
            fact = (k.get("text") or k["title"]).rstrip(".")
            if gentle:
                return say(f"{first}, I know this is hard, but we know this: {fact}. Help me understand it.", "evidence", topics, [k["id"]])
            if tactic == "pressure":
                return say(f"Enough, {first}. {fact}. Explain that, now.", "pressure", topics, [k["id"]])
            return say(f"{first}, here's what we know: {fact}. Explain that.", "evidence", topics, [k["id"]])

        def ask(topic: str) -> dict[str, Any]:
            plain = "neutral" if tactic in ("evidence", "accusation") else tactic
            if topic in ("where", "alibi", "night") and ctx.get("target_kind") == "suspect":
                lead = {"empathy": f"{first}, take your time.", "pressure": f"No games, {first}.",
                        "rapport": f"Just between us, {first}."}.get(tactic, f"{first},")
                return say(f"{lead} Walk me through your night. Where were you when it happened?", plain, [topic], [])
            if ctx.get("target_kind") == "precinct":
                text = f"{first}, what have you got on the {topic}?"
            elif tactic == "empathy":
                text = f"{first}, nobody here is trying to trap you. Tell me about the {topic}."
            elif tactic == "pressure":
                text = f"Let's not waste time, {first}. The {topic}. Talk."
            elif tactic == "rapport":
                text = f"Help me out here, {first}. What's the story with the {topic}?"
            else:
                text = f"What can you tell me about the {topic}, {first}?"
            return say(text, plain, [topic], [])

        open_topics = [t for t in focus if t not in asked]
        warmups = sum(1 for h in history if not h.get("referenced_items"))
        pending_refs = [k for k in refs if used[k["id"]] < 2]
        if pending_refs and (not gentle or warmups >= 2 or not open_topics):
            return confront(pending_refs[0])
        if open_topics:
            return ask(open_topics[0])
        if ctx.get("target_kind") == "suspect":
            focus_set = set(focus)
            cands = [k for k in known.values() if focus_set & set(k["topics"]) and used[k["id"]] < 2 and k.get("kind") != "claim"]
            cands.sort(key=lambda k: -k.get("importance", 1))
            if cands:
                return confront(cands[0])
        return {"utterance": f"Thank you, {first}. That's all for now.", "tactic": "neutral", "topics": [],
                "referenced_items": [], "end_conversation": True, "reason": "nothing left to ask"}

    # ---- debrief (partner -> Aryan, Aryan -> Chief) ----------------------------------------------
    def _debrief(self, ctx: dict[str, Any]) -> dict[str, Any]:
        findings: list[dict[str, Any]] = ctx.get("findings", [])
        target = ctx.get("target_first") or "them"
        opener = ctx.get("opener") or ""
        if not findings:
            return {"headline": f"Nothing new from {target}",
                    "spoken": [{"text": f"{opener} Nothing new from {target}.".strip(), "items": [], "claims": []}], "hunch": ""}
        ordered = sorted(findings, key=lambda f: (f["kind"] == "claim", -f.get("importance", 1)))
        spoken = []
        for i, f in enumerate(ordered[: ctx.get("max_points", 3)]):
            if f["kind"] == "claim":
                text, key = f"{f.get('source_first') or target} claims: {f['text']}", "claims"
            else:
                text, key = f["text"], "items"
            if i == 0 and opener:
                text = f"{opener} {text}"
            spoken.append({"text": text, "items": [], "claims": [], key: [f["id"]]})
        return {"headline": f"{len(findings)} new from {target}", "spoken": spoken, "hunch": ""}

    # ---- planning ----------------------------------------------------------------------------------
    def _plan_choice(self, ctx: dict[str, Any]) -> dict[str, Any]:
        return {"choice": 0, "line": ctx.get("default_line", ""), "rationale": "highest-value lead"}

    # ---- the Chief -----------------------------------------------------------------------------------
    def _chief_intent(self, ctx: dict[str, Any]) -> dict[str, Any]:
        return dict(ctx.get("fallback") or {"intent": "unclear"})

    def _chief_reply(self, ctx: dict[str, Any]) -> dict[str, Any]:
        lines: list[dict[str, Any]] = ctx.get("lines") or []
        if not lines:
            return {"segments": [{"text": ctx.get("empty_line") or "Nothing solid yet.", "items": [], "claims": []}], "mood": "neutral"}
        return {"segments": [{"text": l["text"], "items": l.get("items", []), "claims": l.get("claims", [])} for l in lines[:3]],
                "mood": "serious"}

    def _confession(self, ctx: dict[str, Any]) -> dict[str, Any]:
        lines = ctx.get("fallback") or ["Fine. I did it."]
        segs = [{"text": line, "items": [], "claims": []} for line in lines]
        segs[-1]["items"] = list(ctx.get("must_mention", []))
        return {"segments": segs, "mood": "neutral"}

    # ---- case generation --------------------------------------------------------------------------
    def _case_blueprint(self, ctx: dict[str, Any]) -> dict[str, Any]:
        samples = sorted(SAMPLES_DIR.glob("*.json"))
        if not samples:
            raise KeyError("no sample blueprints available")
        pick = samples[int(ctx.get("seed", 0)) % len(samples)]
        return json.loads(pick.read_text(encoding="utf-8"))
