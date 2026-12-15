import array
import asyncio
import json
import math

import pytest

from glide.audio import EnergyVAD, FakeSTT, VoicePipeline, read_wav, write_wav
from glide.audio.sources import resample, wav_chunks
from glide.cli import build_parser, main
from glide.decide.fake import FakeDecider

RATE = 16000


def tone(seconds, amp=8000, freq=220):
    n = int(RATE * seconds)
    return array.array("h", (int(amp * math.sin(2 * math.pi * freq * i / RATE)) for i in range(n))).tobytes()


def silence(seconds):
    return b"\x00\x00" * int(RATE * seconds)


def test_vad_finds_one_utterance():
    vad = EnergyVAD(rate=RATE)
    pcm = silence(0.5) + tone(1.0) + silence(1.0)
    events = []
    step = RATE * 30 // 1000 * 2
    for i in range(0, len(pcm), step):
        events += vad.feed(pcm[i : i + step])
    kinds = [e.kind for e in events if e.kind != "speech"]
    assert kinds == ["start", "end"]
    end = [e for e in events if e.kind == "end"][0]
    assert 0.9 < len(end.pcm) / 2 / RATE < 2.0


def test_vad_wav_hangover_uses_actual_samples(tmp_path):
    rate = 22050
    chunk = rate * 30 // 1000  # 661 samples, slightly less than 30 ms
    path = tmp_path / "speech.wav"
    write_wav(path, b"\x00\x20" * (4 * chunk) + bytes(2 * 17 * chunk), rate)
    vad = EnergyVAD(rate=rate)

    async def boundaries():
        events = []
        async for pcm, _ in wav_chunks(path, realtime=False):
            events.extend((e.kind, e.t) for e in vad.feed(pcm) if e.kind != "speech")
        return events

    # Three chunks fall short of 90 ms, but 17 silent chunks exceed 500 ms.
    assert asyncio.run(boundaries()) == [("start", 4 * chunk / rate), ("end", 21 * chunk / rate)]


def test_vad_counts_partial_milliseconds_at_thresholds():
    rate = 44100
    vad = EnergyVAD(rate=rate)
    voiced = b"\x00\x20"
    assert not vad.feed(voiced * 3968)  # One sample short of 90 ms.
    (start,) = vad.feed(voiced)
    assert (start.kind, start.t) == ("start", 0.09)
    (speech,) = vad.feed(bytes(2 * 22049))  # One sample short of 500 ms.
    assert speech.kind == "speech"
    assert [(e.kind, e.t) for e in vad.feed(bytes(2))] == [("speech", 0.59), ("end", 0.59)]


def test_vad_flush_timestamp_includes_idle_samples():
    vad = EnergyVAD(rate=RATE)
    for _ in range(1000):
        vad.feed(bytes(2 * 17))
    vad.feed(tone(0.09))
    (end,) = vad.flush()
    assert end.t == (17000 + 1440) / RATE


def test_wav_roundtrip_and_resample(tmp_path):
    path = tmp_path / "a.wav"
    write_wav(path, tone(0.2), RATE)
    pcm, rate = read_wav(path)
    assert rate == RATE and len(pcm) == len(tone(0.2))
    assert abs(len(resample(pcm, RATE, 24000)) / 2 - 0.2 * 24000) <= 2


def test_voice_pipeline_acts_before_utterance_ends(tmp_path):
    path = tmp_path / "speech.wav"
    write_wav(path, silence(0.3) + tone(2.5) + silence(0.8), RATE)
    intents, finals = [], []
    pipe = VoicePipeline(
        FakeSTT("search for jev in the browser please"),
        FakeDecider({"addressed_to_agent": 0.95, "intent_complete": 0.9}),
        partial_every_s=0.3,
        on_intent=intents.append,
        on_final=finals.append,
    )
    events = asyncio.run(pipe.run(wav_chunks(path, realtime=True, chunk_ms=30)))
    intent = [e for e in events if e.kind == "intent"]
    final = [e for e in events if e.kind == "final"]
    assert intent and final
    assert intent[0].t < final[0].t  # started acting before the final transcript
    assert intents[0] != finals[0]  # the intent came from a partial
    assert finals == ["search for jev in the browser please"]


def test_voice_pipeline_ignores_background_talk(tmp_path):
    path = tmp_path / "talk.wav"
    write_wav(path, tone(0.8) + silence(0.8), RATE)
    intents = []
    pipe = VoicePipeline(
        FakeSTT("yeah see you tomorrow"), FakeDecider({"addressed_to_agent": 0.1}), on_intent=intents.append
    )
    events = asyncio.run(pipe.run(wav_chunks(path, realtime=False)))
    assert intents == [] and [e.kind for e in events][-1] == "ignored"


def test_voice_pipeline_ignores_speech_when_the_decider_fails(tmp_path):
    path = tmp_path / "talk.wav"
    write_wav(path, tone(0.8) + silence(0.8), RATE)

    class Broken(FakeDecider):
        async def decide(self, questions, **kw):
            raise RuntimeError("offline")

    intents, finals = [], []
    pipe = VoicePipeline(FakeSTT("delete the folder"), Broken(), on_intent=intents.append, on_final=finals.append)
    events = asyncio.run(pipe.run(wav_chunks(path, realtime=False)))
    assert intents == [] and finals == [] and [e.kind for e in events][-1] == "ignored"
    # No decider configured still means every utterance is for the agent.
    finals = []
    pipe = VoicePipeline(FakeSTT("open mail"), None, on_final=finals.append)
    asyncio.run(pipe.run(wav_chunks(path, realtime=False)))
    assert finals == ["open mail"]


def test_cli_parser_and_replay(tmp_path, capsys):
    args = build_parser().parse_args(["run", "--text", "x", "--provider", "fake:s"])
    assert args.live is False and args.text == "x"
    run = tmp_path / "r.jsonl"
    lines = [
        {"t": 0, "type": "session", "provider": "fake:s", "decider": "local", "live": False},
        {"t": 0.1, "type": "turn", "turn": 1, "frame_seq": 1},
        {"t": 0.5, "type": "turn_done", "turn": 1, "text": "click 1 1\n"},
        {
            "t": 0.6,
            "type": "timing",
            "turn": 1,
            "index": 1,
            "command": "click 1 1",
            "frame_t": 0.0,
            "request_t": 0.1,
            "headers_t": 0.2,
            "line_start_t": 0.3,
            "line_done_t": 0.35,
            "dispatched_t": 0.4,
            "app_response_t": None,
            "feedback_t": None,
            "extra": {},
        },
        {"t": 0.7, "type": "run_done", "status": "done", "summary": "ok"},
    ]
    run.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
    assert main(["replay", str(run)]) == 0
    out = capsys.readouterr().out
    assert "click 1 1" in out and "done: ok" in out and "400" in out


def test_voice_source_failure_is_reported_not_hung(monkeypatch):
    """A mic source that fails (e.g. sounddevice missing) must end the wait
    with its error instead of hanging the run silently. No real microphone:
    the source is a stub that raises."""
    import types

    from glide import audio, cli
    from glide.config import Config

    async def broken_mic(*_a, **_k):
        raise RuntimeError("live mic needs the voice extra")
        yield  # pragma: no cover - makes this an async generator

    monkeypatch.setattr(audio, "mic_chunks", broken_mic)
    cfg = Config()
    cfg.stt = "fake:hi"
    args = types.SimpleNamespace(voice_file=None)
    brain = types.SimpleNamespace()

    async def go():
        return await asyncio.wait_for(cli._voice_start(args, cfg, FakeDecider(), brain, lambda _line: None), 2)

    with pytest.raises(RuntimeError, match="live mic needs the voice extra"):
        asyncio.run(go())


@pytest.mark.parametrize(
    ("setting", "expected"),
    [
        ("", None),
        ('stt_language = ""', None),
        ('stt_language = "fr"', "fr"),
        ('stt-language = "zh"', "zh"),
    ],
)
def test_openai_transcription_language(monkeypatch, tmp_path, setting, expected):
    from email import policy
    from email.parser import BytesParser

    import httpx

    from glide.audio import stt as stt_mod
    from glide.config import load_config

    monkeypatch.delenv("GLIDE_STT_LANGUAGE", raising=False)
    monkeypatch.delenv("GLIDE_OPENAI_BASE_URL", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    config_file = tmp_path / "config.toml"
    config_file.write_text(setting, encoding="utf-8")
    cfg = load_config(config_file)
    pcm = tone(0.1)

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.method == "POST"
        assert str(req.url) == "https://api.openai.com/v1/audio/transcriptions"
        assert req.headers["authorization"] == "Bearer test-key"
        header = f"Content-Type: {req.headers['content-type']}\r\n\r\n".encode("ascii")
        parts = BytesParser(policy=policy.default).parsebytes(header + req.content)
        fields = {part.get_param("name", header="content-disposition"): part for part in parts.iter_parts()}
        assert fields["model"].get_payload(decode=True) == b"gpt-4o-mini-transcribe"
        assert fields["response_format"].get_payload(decode=True) == b"json"
        assert fields["file"].get_filename() == "audio.wav"
        assert fields["file"].get_payload(decode=True) == stt_mod.pcm_to_wav(pcm, RATE)
        if expected is None:
            assert "language" not in fields
        else:
            assert fields["language"].get_payload(decode=True) == expected.encode("ascii")
        return httpx.Response(200, json={"text": " test transcript "})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
            monkeypatch.setattr(stt_mod, "client", lambda _: mock_client)
            rec = stt_mod.make_stt(cfg.stt, cfg)
            assert await rec.transcribe(pcm, RATE) == "test transcript"

    asyncio.run(run())


def test_gemini_stt_mocked(monkeypatch):
    from unittest.mock import patch

    import httpx

    from glide.audio import stt as stt_mod
    from glide.config import Config

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"] = str(req.url)
        seen["key"] = req.headers.get("x-goog-api-key")
        body = json.loads(req.content)
        seen["mime"] = body["contents"][0]["parts"][0]["inline_data"]["mime_type"]
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "open settings"}]}}]})

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        with patch.object(stt_mod, "client", return_value=mock_client):
            rec = stt_mod.make_stt("gemini:gemini-3.5-flash-lite", Config())
            text = asyncio.run(rec.transcribe(tone(0.1), RATE))
    finally:
        asyncio.run(mock_client.aclose())

    assert text == "open settings"
    assert seen["url"].endswith("/models/gemini-3.5-flash-lite:generateContent")
    assert seen["key"] == "test-key"
    assert seen["mime"] == "audio/wav"


def _stt_capture(monkeypatch, spec, env=None):
    """Transcribe through a mocked endpoint and return (text, headers seen)."""
    from unittest.mock import patch

    import httpx

    from glide.audio import stt as stt_mod
    from glide.config import Config

    for name in ("OPENAI_API_KEY", "OPENAI_COMPATIBLE_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    for name, value in (env or {}).items():
        monkeypatch.setenv(name, value)
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"] = str(req.url)
        seen["auth"] = req.headers.get("authorization")
        return httpx.Response(200, json={"text": "open notes"})

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        with patch.object(stt_mod, "client", return_value=mock_client):
            rec = stt_mod.make_stt(spec, Config())
            text = asyncio.run(rec.transcribe(tone(0.1), RATE))
    finally:
        asyncio.run(mock_client.aclose())
    return text, seen


def test_openai_compatible_stt_works_without_a_key(monkeypatch):
    text, seen = _stt_capture(monkeypatch, "openai-compatible:local-stt")
    assert text == "open notes"
    assert seen["url"] == "http://localhost:8000/v1/audio/transcriptions"
    assert seen["auth"] is None  # no "Bearer None" sent to a keyless server


def test_openai_compatible_stt_sends_a_key_when_set(monkeypatch):
    _, seen = _stt_capture(monkeypatch, "openai-compatible:local-stt", {"OPENAI_COMPATIBLE_API_KEY": "test-key"})
    assert seen["auth"] == "Bearer test-key"


def test_hosted_openai_stt_still_needs_a_key(monkeypatch):
    import pytest

    with pytest.raises(RuntimeError, match="no API key for STT openai:gpt-4o-mini-transcribe"):
        _stt_capture(monkeypatch, "openai:gpt-4o-mini-transcribe")


def test_deepseek_stt_mocked(monkeypatch):
    from unittest.mock import patch

    import httpx
    import pytest

    from glide.audio import stt as stt_mod
    from glide.config import Config

    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        if len(seen) > 1:
            return httpx.Response(429, json={"error": {"message": "slow down"}})
        return httpx.Response(200, json={"request_id": "r", "text": " ouvre les réglages ", "duration_ms": 100})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            with patch.object(stt_mod, "client", return_value=c):
                rec = stt_mod.make_stt("deepseek:asr", Config())
                text = await rec.transcribe(tone(0.1), RATE)
                with pytest.raises(RuntimeError, match="429: slow down"):
                    await rec.transcribe(tone(0.1), RATE)
                return text

    assert asyncio.run(run()) == "ouvre les réglages"
    assert str(seen[0].url) == "https://api.deepseek.com/v1/tools/asr"
    assert seen[0].headers["authorization"] == "Bearer test-key"
    assert b'name="file"' in seen[0].content and b"RIFF" in seen[0].content


def test_deepseek_stt_refuses_audio_over_its_cap_before_sending(monkeypatch):
    from unittest.mock import patch

    import httpx
    import pytest

    from glide.audio import stt as stt_mod
    from glide.config import Config

    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(200, json={"text": "ok"})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            with patch.object(stt_mod, "client", return_value=c):
                rec = stt_mod.make_stt("deepseek:asr", Config())
                assert await rec.transcribe(silence(120), RATE) == "ok"  # exactly the cap is fine
                with pytest.raises(
                    stt_mod.AudioTooLong, match="at most 120 s at a time; this was 121 s, so nothing was sent"
                ):
                    await rec.transcribe(silence(120.5), RATE)

    asyncio.run(run())
    assert len(seen) == 1, "the long one never left the Mac"


def test_mic_chunks_sample_rate_fallback_and_closed_loop(monkeypatch):
    import sys
    from types import SimpleNamespace

    from glide.audio import sources

    class FakePortAudioError(OSError):
        pass

    attempts: list[tuple[int, int]] = []
    captured_cb = []

    class FakeStream:
        def __init__(self, samplerate, callback):
            self.samplerate = samplerate
            self.callback = callback
            self.closed = False

        def __enter__(self):
            captured_cb.append(self.callback)
            self.callback(b"\x01\x02\x03\x04", 2, None, None)
            return self

        def __exit__(self, *_):
            self.closed = True

    def fake_raw_input_stream(*, samplerate, channels, dtype, blocksize, callback):
        assert channels == 1 and dtype == "int16"
        attempts.append((samplerate, blocksize))
        if samplerate == 16000:
            raise FakePortAudioError("Invalid sample rate")
        return FakeStream(samplerate, callback)

    fake_sd = SimpleNamespace(
        PortAudioError=FakePortAudioError,
        query_devices=lambda kind=None: {"name": "Windows Mic", "default_samplerate": 48000.0},
        RawInputStream=fake_raw_input_stream,
    )
    monkeypatch.setitem(sys.modules, "sounddevice", fake_sd)

    async def run():
        aiter = sources.mic_chunks(rate=16000, chunk_ms=40)
        chunk, active_rate = await asyncio.wait_for(anext(aiter), timeout=1.0)
        await aiter.aclose()
        return chunk, active_rate

    chunk, active_rate = asyncio.run(run())
    assert chunk == b"\x01\x02\x03\x04"
    assert active_rate == 48000
    assert attempts[0][0] == 16000
    assert attempts[1] == (48000, 48000 * 40 // 1000)

    # Callback invoked after the event loop has closed must swallow RuntimeError cleanly.
    captured_cb[0](b"\x00\x00", 1, None, None)


def test_bench_closes_capture_backend(monkeypatch, capsys):
    from types import SimpleNamespace

    from PIL import Image

    from glide import cli
    from glide.capture import backends, displays

    closed = []

    class FakeBackend:
        name = "dxcam"

        def grab(self, display, max_edge):
            return Image.new("RGB", (64, 48), color=(0, 0, 0))

        def close(self):
            closed.append(True)

    monkeypatch.setattr(displays, "pick_display", lambda d: SimpleNamespace(index=d))
    monkeypatch.setattr(backends, "make_backend", lambda name, exclude: FakeBackend())

    rc = cli.main(["bench", "--capture-backend", "dxcam", "--display", "1", "-n", "1"])
    out = capsys.readouterr().out
    assert rc == 0
    assert closed == [True]
    assert "capture dxcam: 64x48" in out


def test_load_dotenv_sets_missing_keys_only(tmp_path, monkeypatch):
    import os

    from glide.cli import _load_dotenv

    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comment\n"
        "\n"
        "TEST_GLIDE_A=alpha-123\n"
        'TEST_GLIDE_B="beta-456"\n'
        "export TEST_GLIDE_C='gamma-789'\n"
        "TEST_GLIDE_EMPTY=\n"
        "TEST_GLIDE_EXISTING=from-file\n",
        encoding="utf-8",
    )
    for name in ("TEST_GLIDE_A", "TEST_GLIDE_B", "TEST_GLIDE_C", "TEST_GLIDE_EMPTY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TEST_GLIDE_EXISTING", "from-shell")

    loaded = _load_dotenv([env_file])
    assert loaded == ["TEST_GLIDE_A", "TEST_GLIDE_B", "TEST_GLIDE_C"]
    assert os.environ["TEST_GLIDE_A"] == "alpha-123"
    assert os.environ["TEST_GLIDE_B"] == "beta-456"
    assert os.environ["TEST_GLIDE_C"] == "gamma-789"
    assert "TEST_GLIDE_EMPTY" not in os.environ
    assert os.environ["TEST_GLIDE_EXISTING"] == "from-shell"


def test_resolve_voice_stt_gemini_live_and_missing_openai_error(monkeypatch):
    from types import SimpleNamespace

    from glide.cli import DEFAULT_GEMINI_STT, _resolve_voice_stt
    from glide.config import Config

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("GLIDE_STT", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "test-gem-key")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-or-key")

    notes: list[str] = []
    cfg_live = Config(provider="gemini-live:gemini-4-live", decider="local")
    err = _resolve_voice_stt(SimpleNamespace(stt=None), cfg_live, notes.append)
    assert err is None
    assert cfg_live.stt == DEFAULT_GEMINI_STT
    assert any("GEMINI_API_KEY" in line for line in notes)

    for prov in ("openrouter:google/gemini-3.1-flash-lite", "gemini:gemini-3.5-flash-lite"):
        cfg_other = Config(provider=prov, decider="local")
        msg = _resolve_voice_stt(SimpleNamespace(stt=None), cfg_other, lambda _: None)
        assert msg is not None
        assert "OPENAI_API_KEY" in msg
        assert "gemini-live:" in msg
        assert "--stt whisper-local" in msg


def test_voice_pipeline_abort_phrases_stop_on_partial_and_final(tmp_path):
    from glide.audio import is_abort_phrase

    assert is_abort_phrase("stop")
    assert is_abort_phrase("Glide, STOP!")
    assert is_abort_phrase("cancel.")
    assert is_abort_phrase("abort")
    assert not is_abort_phrase("don't stop the video")
    assert not is_abort_phrase("click the cancel button")

    path = tmp_path / "abort.wav"
    write_wav(path, silence(0.3) + tone(1.5) + silence(0.8), RATE)

    # Partial 1-word abort fires even though len(words) < min_words_for_intent (4),
    # and never triggers on_intent or on_final.
    intents, finals, aborts = [], [], []
    pipe = VoicePipeline(
        FakeSTT("stop"),
        FakeDecider({"addressed_to_agent": 0.99, "intent_complete": 0.99}),
        partial_every_s=0.3,
        on_intent=intents.append,
        on_final=finals.append,
        on_abort=aborts.append,
    )
    events = asyncio.run(pipe.run(wav_chunks(path, realtime=True, chunk_ms=30)))
    assert aborts == ["stop"]
    assert intents == [] and finals == []
    assert any(e.kind == "abort" for e in events)

    # Short utterance with no partial hit still triggers on_abort on final.
    short_path = tmp_path / "cancel.wav"
    write_wav(short_path, tone(0.4) + silence(0.8), RATE)
    intents2, finals2, aborts2 = [], [], []
    pipe2 = VoicePipeline(
        FakeSTT("cancel"),
        FakeDecider({"addressed_to_agent": 0.99}),
        partial_every_s=10.0,
        on_intent=intents2.append,
        on_final=finals2.append,
        on_abort=aborts2.append,
    )
    asyncio.run(pipe2.run(wav_chunks(short_path, realtime=False)))
    assert aborts2 == ["cancel"]
    assert intents2 == [] and finals2 == []


def test_brain_abort_from_voice_stops_active_run_and_releases_keys(monkeypatch):
    from glide.act.events import HeldState
    from glide.act.executor import ExecResult
    from glide.brain import Brain, BrainConfig
    from glide.capture.ring import FrameRing
    from glide.clock import SessionClock
    from glide.providers.base import Frame
    from glide.safety import KillSwitch, SafetyGate

    released_calls = []

    class SlowProvider:
        name = "slow"
        coordinate_space = "pixels"

        async def stream(self, messages, *, images=(), max_tokens=600):
            yield "hold shift\n"
            await asyncio.sleep(5.0)
            yield 'done "late"\n'

    async def scenario():
        executed = asyncio.Event()

        class StubSink:
            def __init__(self, ks):
                self.held = HeldState()
                self.killswitch = ks

            async def execute(self, cmd, frame):
                if cmd.verb == "hold":
                    self.held.keys.append("shift")
                    executed.set()
                return ExecResult(cmd)

            def release_all(self):
                released_calls.append(set(self.held.keys))
                self.held.keys.clear()
                return []

        clock = SessionClock()
        ks = KillSwitch()
        sink = StubSink(ks)
        ring = FrameRing(4)
        ring.push(Frame(jpeg=b"x", width=100, height=100, t=0.0, seq=1))
        brain = Brain(
            provider=SlowProvider(),
            decider=FakeDecider({"risk": 0.0}),
            ring=ring,
            executor=sink,
            gate=SafetyGate(None, mode="off", live=True),
            clock=clock,
            killswitch=ks,
            config=BrainConfig(dry_run=False, max_turns=3),
            printer=lambda _: None,
        )

        async def trigger_stop():
            await executed.wait()
            brain.add_utterance("stop")

        stopper = asyncio.create_task(trigger_stop())
        res = await asyncio.wait_for(brain.run("hold shift forever"), timeout=2.0)
        await stopper
        assert res.status == "stopped"
        assert "voice" in res.summary
        assert ks.stopped
        assert "stop" not in brain.transcript
        assert {"shift"} in released_calls

    asyncio.run(scenario())


def test_continuous_voice_runs_two_tasks_aborts_one_and_exits_on_glide_exit(tmp_path, monkeypatch, capsys):
    import json

    from glide import audio, cli, decide, providers
    from glide.audio import is_exit_phrase
    from test_voice_local import _fake_capture

    assert is_exit_phrase("glide exit")
    assert is_exit_phrase("Glide, quit!")
    assert not is_exit_phrase("exit the browser")

    conf = tmp_path / "c.toml"
    conf.write_text(f"data_dir = {json.dumps(str(tmp_path))}\nruns_dir = {json.dumps(str(tmp_path / 'runs'))}\n")
    _fake_capture(monkeypatch)
    monkeypatch.setenv("GLIDE_FAKE_ANSWERS", json.dumps({"addressed_to_agent": 0.99, "intent_complete": 0.99, "risk": 0.0, "step_done": 0.99}))

    gate_steps: list[asyncio.Event] = []
    utterance_idx = [0]
    transcripts = ["open notepad one", "hold shift forever", "stop", "press return", "glide exit"]

    class SeqProvider:
        name = "seq-fake"
        coordinate_space = "pixels"

        async def stream(self, messages, *, images=(), max_tokens=600):
            user_ctx = messages[-1].content
            if "hold shift forever" in user_ctx:
                yield "hold shift\n"
                if gate_steps:
                    gate_steps[0].set()
                await asyncio.sleep(5.0)
                yield 'done "unreachable"\n'
            else:
                yield "press return\n"
                yield 'done "completed"\n'

    class SeqSTT:
        name = "seq-stt"

        async def transcribe(self, pcm, rate):
            idx = utterance_idx[0]
            utterance_idx[0] += 1
            return transcripts[min(idx, len(transcripts) - 1)]

    async def scripted_mic():
        step_evt = asyncio.Event()
        gate_steps.append(step_evt)
        step = RATE * 30 // 1000 * 2
        utt = tone(0.4) + silence(0.6)
        # Task 1: "open notepad one"
        for i in range(0, len(utt), step):
            yield utt[i : i + step], RATE
            await asyncio.sleep(0)
        await asyncio.sleep(0.05)
        # Task 2: "hold shift forever" -> wait until stream reaches hold shift, then say "stop"
        for i in range(0, len(utt), step):
            yield utt[i : i + step], RATE
            await asyncio.sleep(0)
        await asyncio.wait_for(step_evt.wait(), timeout=2.0)
        for i in range(0, len(utt), step):
            yield utt[i : i + step], RATE
            await asyncio.sleep(0)
        await asyncio.sleep(0.05)
        # Task 3: "press return" (runs after task abort!)
        for i in range(0, len(utt), step):
            yield utt[i : i + step], RATE
            await asyncio.sleep(0)
        await asyncio.sleep(0.05)
        # Session exit: "glide exit"
        for i in range(0, len(utt), step):
            yield utt[i : i + step], RATE
            await asyncio.sleep(0)
        await asyncio.sleep(0.5)

    monkeypatch.setattr(audio, "make_stt", lambda spec, cfg: SeqSTT())
    monkeypatch.setattr(audio, "mic_chunks", scripted_mic)
    monkeypatch.setattr(providers, "get_provider", lambda spec, cfg: SeqProvider())
    monkeypatch.setattr(
        decide,
        "get_decider",
        lambda spec, cfg: FakeDecider(
            {"addressed_to_agent": 0.99, "intent_complete": 0.99, "risk": 0.0, "step_done": 0.99}
        ),
    )

    rc = cli.main(
        [
            "run",
            "--config",
            str(conf),
            "--provider",
            "fake:demo",
            "--decider",
            "fake",
            "--no-tap",
            "--voice",
            "--continuous",
            "--stt",
            "fake",
        ]
    )
    out = capsys.readouterr().out
    assert rc == 0, out
    assert out.count('[ready] listening for next voice command (Esc twice or "glide exit" to quit)') >= 3
    assert "task: open notepad one" in out
    assert "voice abort: 'stop', cancelling active task" in out
    assert "task: press return" in out
    assert "voice exit: 'glide exit', exiting session" in out
    assert "session complete: 3 task(s)" in out


def test_continuous_voice_exits_cleanly_on_escape_twice(tmp_path, monkeypatch, capsys):
    import json

    from glide import audio, cli, providers
    from glide.act import interrupt
    from test_voice_local import _fake_capture

    conf = tmp_path / "c.toml"
    conf.write_text(f"data_dir = {json.dumps(str(tmp_path))}\nruns_dir = {json.dumps(str(tmp_path / 'runs'))}\n")
    _fake_capture(monkeypatch)

    task_done = []

    class DoneProvider:
        name = "done-fake"
        coordinate_space = "pixels"

        async def stream(self, messages, *, images=(), max_tokens=600):
            task_done.append(True)
            yield 'done "ok"\n'

    class OneSTT:
        name = "one-stt"

        async def transcribe(self, pcm, rate):
            return "open notepad"

    class FakeMonitor:
        error = None

        def __init__(self, ks, on_user_input=None, on_kill=None):
            self.ks = ks
            self.on_kill = on_kill

        def start(self):
            async def fire_esc():
                while not task_done:
                    await asyncio.sleep(0.01)
                await asyncio.sleep(0.05)
                assert self.ks.on_escape(1.0) is False
                assert self.ks.on_escape(1.2) is True
                self.on_kill()

            asyncio.get_running_loop().create_task(fire_esc())
            return self

        def idle_for(self):
            return 999.0

        def stop(self):
            pass

    async def idle_mic():
        step = RATE * 30 // 1000 * 2
        utt = tone(0.4) + silence(0.6)
        for i in range(0, len(utt), step):
            yield utt[i : i + step], RATE
            await asyncio.sleep(0)
        while True:
            await asyncio.sleep(0.1)

    monkeypatch.setattr(audio, "make_stt", lambda spec, cfg: OneSTT())
    monkeypatch.setattr(audio, "mic_chunks", idle_mic)
    monkeypatch.setattr(providers, "get_provider", lambda spec, cfg: DoneProvider())
    monkeypatch.setattr(interrupt, "UserInputMonitor", FakeMonitor)

    rc = cli.main(
        [
            "run",
            "--config",
            str(conf),
            "--provider",
            "fake:demo",
            "--decider",
            "local",
            "--voice",
            "--continuous",
            "--stt",
            "fake",
        ]
    )
    out = capsys.readouterr().out
    assert rc == 0, out
    assert "KILL SWITCH: Esc x2, stopping" in out
    assert "session complete: 1 task(s)" in out
    assert "Esc pressed twice" in out
