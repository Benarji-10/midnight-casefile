"""Deterministic engine pieces: psych, disclosure, keypad, audio channel, frames, voices, TwiML, the Chief's commands."""

import asyncio

import pytest

from case_engine import dtmf as keypad
from case_engine.audio import AudioChannel
from case_engine.case_loader import load_case
from case_engine.clock import Clock
from case_engine.disclosure import decide
from case_engine.llm.schemas import Segment
from case_engine.psych import clamp, confrontation_spike, tactic_delta
from case_engine.templates import spoken
from case_engine.turn_analyzer import ChiefAnalyzer
from case_engine.voice_router import VoiceRouter
from settings import Settings
from tests.conftest import make_ctx
from voice_core.relay_protocol import FrameError, config_voice_frame, text_frame, validate_outbound
from voice_core.twiml import LanguageSlot, RelayTwiml, build_relay_twiml

CASE = load_case("vault_breach")


def policy_for(npc, *, stress, trust, topics, refs=(), active=None, broken=(), told=(), told_any=(), elapsed=0.0):
    return decide(
        CASE, npc, stress=stress, trust=trust,
        active_lies=list(CASE.initial_active_lies(npc) if active is None else active), broken_lies=list(broken),
        topics=list(topics), referenced_items=list(refs), disclosed_to_speaker=set(told), disclosed_any=set(told_any),
        elapsed_s=elapsed,
    )


# ---- psych -------------------------------------------------------------------------------------------
def test_officer_style_and_composure_shape_psych() -> None:
    rahul = CASE.char("rahul").psych
    meera = CASE.char("meera").style
    empathy = tactic_delta(rahul, "empathy", meera)
    assert empathy.trust == pytest.approx(7 * 1.4 * 1.4)
    assert empathy.stress < 0
    vikram, nisha = CASE.char("vikram").psych, CASE.char("nisha").psych
    assert tactic_delta(nisha, "pressure", None).stress < tactic_delta(vikram, "pressure", None).stress
    assert tactic_delta(vikram, "evidence", CASE.hero.style).stress > tactic_delta(vikram, "evidence", None).stress
    assert confrontation_spike(rahul) > confrontation_spike(nisha)
    assert clamp(140) == 100 and clamp(-3) == 0


# ---- disclosure ------------------------------------------------------------------------------------------
def test_free_items_need_topic_relevance() -> None:
    assert "F_PIN_HOLDERS" in policy_for("vikram", stress=25, trust=30, topics=["pin"]).policy.allowed
    assert policy_for("vikram", stress=25, trust=30, topics=["scarf"]).policy.allowed == []


def test_guarded_items_open_with_trust_or_stress() -> None:
    low = policy_for("rahul", stress=45, trust=25, topics=["saw"]).policy
    assert "F_R_SIGHTING" not in low.allowed and "saw" in low.evasive_topics
    assert "F_R_SIGHTING" in policy_for("rahul", stress=45, trust=50, topics=["saw"]).policy.allowed
    assert "F_R_SIGHTING" in policy_for("rahul", stress=70, trust=10, topics=["saw"]).policy.allowed


def test_confrontation_breaks_lie_and_forces_admission() -> None:
    dec = policy_for("vikram", stress=40, trust=30, topics=["desk"], refs=["E_ANPR_VIKRAM"])
    assert dec.policy.broken_now == ["L_V_DESK"]
    assert dec.policy.must == ["F_V_NAP"]
    assert "L_V_DESK" in dec.broken_lies and "L_V_DESK" not in dec.active_lies
    assert dec.extra_delta.stress == 20


def test_lie_doubles_down_until_conditions_met() -> None:
    weak = policy_for("rahul", stress=50, trust=50, topics=["badge"], refs=["E_VAULT_LOG"])
    assert weak.policy.doubled_down == ["L_R_BADGE"] and "L_R_BADGE" in weak.policy.assert_lies
    assert "F_R_HOOK" not in weak.policy.allowed
    strong = policy_for("rahul", stress=72, trust=50, topics=["badge"], refs=["E_VAULT_LOG"])
    assert strong.policy.must == ["F_R_HOOK"]


def test_fallback_lie_activates_and_never_breaks() -> None:
    first = policy_for("nisha", stress=30, trust=20, topics=["left", "home"], refs=["E_ANPR_NISHA"])
    assert first.policy.broken_now == ["L_N_LEFT"]
    assert "L_N_CAR" in first.active_lies and "L_N_CAR" in first.policy.assert_lies
    second = policy_for("nisha", stress=99, trust=0, topics=["inside"], refs=["E_CCTV_BACKUP"],
                        active=first.active_lies, broken=first.broken_lies)
    assert second.policy.doubled_down == ["L_N_CAR"] and not second.policy.broken_now
    assert set(second.policy.secrets) >= {"F_N_GUILT", "F_N_REENTRY", "F_N_TOOK_BADGE"}
    assert not set(second.policy.speakable) & set(second.policy.secrets)


def test_time_gated_and_requires_broken_items() -> None:
    early = policy_for("farah", stress=10, trust=70, topics=["fibres"], elapsed=10)
    assert early.policy.pending == ["E_FIBERS"] and not early.policy.allowed
    assert policy_for("farah", stress=10, trust=70, topics=["fibres"], elapsed=200).policy.allowed == ["E_FIBERS"]
    assert "F_T_BEEP" not in policy_for("tara", stress=80, trust=80, topics=["beep"]).policy.allowed
    after = policy_for("tara", stress=80, trust=80, topics=["beep"], active=[], broken=["L_T_HOME"])
    assert "F_T_BEEP" in after.policy.allowed


# ---- keypad --------------------------------------------------------------------------------------------
def test_keypad_grammar() -> None:
    m = keypad.DtmfMachine()
    assert m.feed("7") == ([keypad.QuickAction("7")], None)
    assert m.feed("#") == ([keypad.PauseToggle()], None)
    cmds, timer = m.feed("*")
    assert cmds == [keypad.GuessPrompt()] and timer is not None
    assert m.feed("2")[0] == [keypad.GuessRequest("2")]
    assert m.feed("#")[0] == [keypad.GuessConfirm()]
    m.feed("*"), m.feed("3")
    assert m.feed("*")[0] == [keypad.GuessCancel()]
    m.feed("*")
    assert m.feed("9")[0] == [keypad.Invalid("not_a_suspect")]
    assert m.timeout(m.token - 5) == []
    assert m.timeout(m.token) == [keypad.GuessCancel(silent=True)]


# ---- audio channel -------------------------------------------------------------------------------------------
async def test_audio_channel_queues_lines_and_barge_in_cuts_them() -> None:
    channel = AudioChannel(Clock(0.01), tts_start_s=0.5, words_per_s=2.6)
    first = channel.play("one two three four five six")
    second = channel.play("seven eight")
    assert second.start >= first.end
    assert channel.interrupt() == 2
    assert first.done.result() is True and second.interrupted
    third = channel.play("again")
    assert await asyncio.wait_for(third.done, 2) is False
    assert channel.idle()


# ---- frames, voices and TwiML ---------------------------------------------------------------------------------------
def test_strict_encoder_rejects_undocumented_keys() -> None:
    with pytest.raises(FrameError):
        validate_outbound({"type": "text", "token": "hi", "last": True, "speaker": "meera"})
    with pytest.raises(FrameError):
        validate_outbound({"type": "volume", "level": 3})
    assert text_frame("hi", lang="en-GB")["lang"] == "en-GB"
    assert config_voice_frame("en-US", "ElevenLabs", "abc")["language"]["voice"] == "abc"


def _segs(text: str = "Hello there.") -> list[Segment]:
    return [Segment(text=text, tag="nervous")]


def test_voice_router_strategies() -> None:
    settings = Settings(_env_file=None, voice_strategy="config_switch")
    router = VoiceRouter(CASE, settings, "twilio")
    assert [f["type"] for f in router.frames_for("hero", _segs())] == ["text"]
    frames = router.frames_for("vikram", _segs())
    assert [f["type"] for f in frames] == ["config", "text"]
    assert [f["type"] for f in router.frames_for("vikram", _segs())] == ["text"]
    for f in frames:
        validate_outbound(f)

    slots = VoiceRouter(CASE, Settings(_env_file=None, voice_strategy="lang_slots"), "twilio")
    (frame,) = slots.frames_for("nisha", _segs())
    assert frame["lang"] == CASE.char("nisha").voice.lang_slot and "config" not in frame
    assert {s.code for s in slots.twiml_languages()} == {"en-US", "en-GB", "en-AU", "en-IN"}

    sim = VoiceRouter(CASE, settings, "sim")
    (frame,) = sim.frames_for("rahul", _segs(), line_id="7", thread="meera")
    assert frame["speaker"] == "rahul" and frame["thread"] == "meera" and "[" not in frame["token"]


def test_relay_twiml_contents() -> None:
    xml = build_relay_twiml(RelayTwiml(
        ws_url="wss://example.app/ws/relay/S-1", welcome_greeting='Sir, it\'s Aryan & "Kabir".', session_id="S-1",
        voice="abc-v4", hints=["Meera", "Kabir"], languages=[LanguageSlot("en-GB", "ElevenLabs", "def")],
        action_url="https://example.app/twiml/relay-ended?sid=S-1",
    ))
    assert "<ConversationRelay" in xml and 'url="wss://example.app/ws/relay/S-1"' in xml
    assert 'interruptible="any"' in xml and 'dtmfDetection="true"' in xml and 'applicationReconnect="true"' in xml
    assert '<Parameter name="sessionId" value="S-1"/>' in xml
    assert '<Language code="en-GB"' in xml and "&amp;" in xml and 'hints="Meera,Kabir"' in xml


def test_spoken_normalization() -> None:
    assert spoken("Vault opened at 2:16 AM with badge #412.") == "Vault opened at two sixteen A M with badge number four one two."
    assert spoken("Pantry hook 01:40-02:40") == "Pantry hook one forty to two forty"
    assert spoken("Code half is 4-8.") == "Code half is four eight."
    assert spoken("two sixteen A M") == "two sixteen A M"


def test_snapshot_shows_a_line_only_once_it_is_performed() -> None:
    from case_engine.projection import Projection

    ctx = make_ctx()
    scene = ctx.repo.create_conversation(ctx.sid, "interrogation", "meera", ["meera", "tara"], title="Meera with Tara")
    text = "I was in the server bay."
    utt = ctx.repo.add_utterance(ctx.sid, scene["id"], "tara", "reply", text, [{"text": text, "items": [], "claims": []}])
    projection = Projection(ctx)
    assert projection.snapshot({})["scenes"][0]["lines"] == []
    ctx.repo.update_utterance(utt["id"], duration_s=1.5)
    assert [l["text"] for l in projection.snapshot({})["scenes"][0]["lines"]] == [text]


async def test_board_orders_read_like_speech() -> None:
    from case_engine.events import Inbox
    from case_engine.show import Show

    show = Show(make_ctx(), ui=None, inbox=Inbox())  # type: ignore[arg-type]
    assert show.order_text("kabir", "joseph", "Pull the gate camera footage.") == "Kabir, talk to Joseph: pull the gate camera footage."
    assert show.order_text("meera", "tara", "") == "Meera, talk to Tara."
    assert show.order_text("hero", "tara", "CCTV first") == "Aryan, talk to Tara: CCTV first."


# ---- the Chief's commands -------------------------------------------------------------------------------------------
@pytest.mark.parametrize("utterance, phase, intent, extra", [
    ("Aryan, take this case.", "briefing", "start_case", {}),
    ("I think it's Nisha.", "investigation", "guess", {"suspect": "nisha"}),
    ("My money's on Vikram", "investigation", "guess", {"suspect": "vikram"}),
    ("I think Tara is lying, ask her about the cameras.", "investigation", "order", {"target": "tara"}),
    ("Meera, talk to Tara about the cameras. Go easy on her.", "investigation", "order",
     {"officer": "meera", "target": "tara", "tactic": "empathy"}),
    ("Kabir, lean on Vikram about the desk.", "investigation", "order", {"officer": "kabir", "target": "vikram", "tactic": "pressure"}),
    ("Patch me into Kabir.", "investigation", "focus", {"officer": "kabir"}),
    ("Back to Aryan.", "investigation", "focus", {"officer": "hero"}),
    ("Status?", "investigation", "status", {"officer": "hero"}),
    ("Kabir, how's it going?", "investigation", "status", {"officer": "kabir"}),
    ("Kabir, what do you make of Rahul?", "investigation", "question", {"officer": "kabir"}),
    ("Wrap it up and make the arrest.", "investigation", "wrap_up", {}),
    ("Pause.", "investigation", "pause", {}),
    ("Resume.", "investigation", "resume", {}),
    ("Go ahead.", "closing", "proceed", {}),
])
async def test_chief_commands_parse_without_an_llm(utterance, phase, intent, extra) -> None:
    analyzer = ChiefAnalyzer(make_ctx())
    result = await analyzer.analyze(utterance, phase, tip_pending=False)
    assert result.intent == intent, result
    for key, value in extra.items():
        assert getattr(result, key) == value, (key, result)


async def test_tip_forwarding_and_topic_routing() -> None:
    ctx = make_ctx()
    analyzer = ChiefAnalyzer(ctx)
    tip = await analyzer.analyze("Aryan, pass on the tip from my phone.", "investigation", tip_pending=True)
    assert tip.intent == "forward_tip"
    order = await analyzer.analyze("Find out who checked the gate camera footage.", "investigation", tip_pending=False)
    assert order.intent == "order" and order.officer == "hero" and order.target == "joseph"
