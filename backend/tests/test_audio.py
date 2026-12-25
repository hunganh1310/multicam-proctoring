"""Test giám sát âm thanh: μ-law, gói AUD1, phân tích dB/VAD, luật âm thanh, tạm dừng, thời gian còn lại."""
import time
import wave
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from app.audio import synth
from app.audio.analysis import VoiceDetector, rms_dbfs
from app.audio.buffer import AudioRingBuffer, build_audio_packet, is_audio_packet, parse_audio_packet, write_wav
from app.audio.codec import DECODE_TABLE, mulaw_decode, mulaw_encode
from app.audio.monitor import AudioMonitor, AudioProfile, clamp_profile
from app.streaming.pause import PauseState
from app.utils import remaining_seconds

P = 0.2          # một gói = một mốc lưới 200 ms
N = 1600


# ---------------------------------------------------------------- μ-law
def test_mulaw_roundtrip_all_codes():
    u = np.arange(256, dtype=np.uint8)
    back = np.frombuffer(mulaw_encode(mulaw_decode(u.tobytes())), dtype=np.uint8)
    ok = back == u
    ok[0x7F] = True  # 0x7F ("−0") và 0xFF ("+0") cùng giải mã thành 0 -> mã hoá lại thành 0xFF
    assert ok.all()
    assert DECODE_TABLE[0x00] == -32124 and DECODE_TABLE[0x80] == 32124 and DECODE_TABLE[0xFF] == 0


def test_mulaw_pcm_error_small():
    x = (np.sin(np.linspace(0, 40, 4000)) * 20000).astype(np.int16)
    y = mulaw_decode(mulaw_encode(x))
    err = np.abs(y.astype(int) - x.astype(int))
    assert err.max() <= 0.04 * np.abs(x).max() + 8   # lượng tử hoá log: sai số tương đối nhỏ
    assert abs(rms_dbfs(y) - rms_dbfs(x)) < 0.3


def test_audio_packet_parse_and_reject():
    pcm = synth.silence(N)
    now = time.time()
    pkt = build_audio_packet(7, now, pcm)
    assert is_audio_packet(pkt) and len(pkt) == 20 + N
    c = parse_audio_packet(pkt, recv_ts=now + 0.25)
    assert c.seq == 7 and abs(c.ts - now) < 1e-6 and len(c.pcm) == N and abs(c.duration - 0.2) < 1e-9
    # ts lệch quá 5 s -> dùng thời điểm nhận
    c2 = parse_audio_packet(build_audio_packet(1, now - 100, pcm), recv_ts=now)
    assert abs(c2.ts - (now - 0.2)) < 1e-6
    bad = bytearray(pkt)
    bad[16:18] = (16000).to_bytes(2, "little")  # tần số khác 8000
    with pytest.raises(ValueError):
        parse_audio_packet(bytes(bad))


def test_ring_buffer_render_fills_gaps(tmp_path):
    rb = AudioRingBuffer(12.0)
    t0 = 1000.0
    for k in (0, 1, 3):  # thiếu gói k=2
        rb.push(parse_audio_packet(build_audio_packet(k, t0 + k * P, np.full(N, 1000, np.int16)), recv_ts=t0 + k * P))
    pcm = rb.render(t0 - 5, t0 + 3)
    assert len(pcm) == 4 * N
    assert (pcm[2 * N:3 * N] == 0).all() and pcm[0] != 0 and pcm[-1] != 0
    write_wav(tmp_path / "a.wav", pcm)
    with wave.open(str(tmp_path / "a.wav")) as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()) == (8000, 1, 2, 4 * N)
    assert rb.render(t0 + 20, t0 + 30) is None


# ---------------------------------------------------------------- phân tích
def test_rms_dbfs_values():
    t = np.arange(8000) / 8000
    sine = (np.sin(2 * np.pi * 440 * t) * 32767 * 0.1).astype(np.int16)
    assert abs(rms_dbfs(sine) - (20 * np.log10(0.1 / np.sqrt(2)))) < 0.1   # ≈ −23 dBFS
    assert rms_dbfs(np.zeros(100, np.int16)) == -100.0


@pytest.mark.parametrize("force_energy", [False, True])
def test_vad_silence_vs_speech(force_energy):
    v = VoiceDetector(force_energy=force_energy)
    db, sp, _ = v.analyze(synth.silence(N), 8000, noise_db=-60)
    assert db < -60 and sp is False
    n_speech = sum(v.analyze(synth.speech(N, db=-35, t0=i * P), 8000, noise_db=-60)[1] for i in range(25))
    assert n_speech >= 15, n_speech
    # dưới cổng mức (noise_db + 6) thì không bao giờ là giọng nói
    assert v.analyze(synth.speech(N, db=-62), 8000, noise_db=-60)[1] is False


# ---------------------------------------------------------------- hồ sơ hiệu chỉnh
def test_clamp_profile():
    prof, clamped = clamp_profile(-55, -38)
    assert not clamped and prof.loud_db == -28 + 8 and prof.speech_loud_db == -32  # max(−28, −20) = −20
    prof, clamped = clamp_profile(-5, 0)      # giá trị vô lý -> kẹp
    assert clamped and prof.noise_db == -35 and prof.speech_db == -20 and prof.loud_db == -10
    prof, clamped = clamp_profile(-120, -119)
    assert clamped and prof.noise_db == -90 and prof.speech_db == -87
    assert AudioProfile.from_json(None).loud_db == -20 and AudioProfile.from_json({"noise_db": "x"}).noise_db == -60


# ---------------------------------------------------------------- luật âm thanh
def feed(mon, t, seconds, db, speech=False, face=None, mouth=None):
    """Đưa gói âm thanh vào monitor và áp dụng đề nghị dừng/tiếp tục như bộ xử lý."""
    acts = []
    for _ in range(int(round(seconds / P))):
        new = mon.update(t, P, db, speech, face, mouth)
        t += P
        for a in new:
            if a.kind == "pause":
                assert mon.pause.add(a.type, t)
            elif a.kind == "resume":
                assert mon.pause.clear(t)
        acts += new
    return t, acts


def kinds(acts):
    return [(a.kind, a.type) for a in acts]


def test_loud_noise_pauses_then_auto_resumes():
    mon = AudioMonitor(AudioProfile(-60, -38))   # ngưỡng ồn = max(−28, −20) = −20
    t, acts = feed(mon, 0.0, 1.2, -10)
    assert acts == [] and not mon.pause.paused            # chưa đủ 1,5 s
    t, acts = feed(mon, t, 0.6, -10)
    assert kinds(acts) == [("event", "LOUD_NOISE"), ("pause", "LOUD_NOISE")]
    assert mon.pause.paused and mon.pause.count == 1 and not mon.pause.manual
    assert acts[0].start_ts == 0.0 and acts[0].details["threshold_db"] == -20
    t, acts = feed(mon, t, 3.0, -10)               # vẫn ồn khi đang dừng -> không phát thêm
    assert acts == [] and mon.pause.paused
    t, acts = feed(mon, t, 4.8, -50)               # yên lặng 4,8 s -> chưa tiếp tục
    assert acts == [] and mon.pause.paused
    t, acts = feed(mon, t, 0.2, -50)               # đủ 5 s
    assert kinds(acts) == [("resume", "auto")] and not mon.pause.paused


def test_loud_noise_short_dip_still_continuous():
    mon = AudioMonitor(AudioProfile(-60, -38))
    t, _ = feed(mon, 0.0, 0.8, -10)
    t, _ = feed(mon, t, 0.2, -40)                   # hụt một gói (≤ 0,3 s) vẫn coi là liên tục
    t, acts = feed(mon, t, 0.8, -10)
    assert ("pause", "LOUD_NOISE") in kinds(acts)
    mon2 = AudioMonitor(AudioProfile(-60, -38))
    t, _ = feed(mon2, 0.0, 1.0, -10)
    t, _ = feed(mon2, t, 0.6, -40)                  # nghỉ dài -> bắt đầu lại
    t, acts = feed(mon2, t, 1.0, -10)
    assert acts == []


def test_fourth_pause_needs_proctor():
    mon = AudioMonitor(AudioProfile(-60, -38))
    t = 0.0
    for i in range(1, 4):
        t, acts = feed(mon, t, 1.6, -10)
        assert mon.pause.paused and mon.pause.count == i and not mon.pause.manual
        t, acts = feed(mon, t, 5.0, -50)
        assert kinds(acts)[-1] == ("resume", "auto")
    t, acts = feed(mon, t, 1.6, -10)
    assert mon.pause.count == 4 and mon.pause.manual
    t, acts = feed(mon, t, 30.0, -50)              # yên lặng bao lâu cũng không tự tiếp tục
    assert acts == [] and mon.pause.paused
    assert mon.pause.clear(t) and not mon.pause.paused
    assert not mon.pause.clear(t)                  # không đang dừng


def test_restored_pause_state_from_db():
    mon = AudioMonitor(pause=PauseState(0.0, 0.0, 4, 4, ("LOUD_NOISE",)))
    assert mon.pause.paused and mon.pause.manual
    _, acts = feed(mon, 0.0, 10.0, -50)
    assert acts == []
    mon = AudioMonitor(pause=PauseState(0.0, 0.0, 4, 2, ("LOUD_NOISE",)))   # 4 lần dừng nhưng chỉ 2 lần vì ồn
    _, acts = feed(mon, 0.0, 5.0, -50)
    assert kinds(acts) == [("resume", "auto")]


def test_other_voice_only_when_mouth_still():
    prof = AudioProfile(-60, -38)
    # miệng không mấp máy + thấy mặt + có giọng 2 s -> OTHER_VOICE
    mon = AudioMonitor(prof)
    _, acts = feed(mon, 0.0, 1.8, -40, speech=True, face=True, mouth=False)
    assert acts == []
    _, acts = feed(mon, 1.8, 0.4, -40, speech=True, face=True, mouth=False)
    assert kinds(acts) == [("event", "OTHER_VOICE")]
    # mouth_moving None (không biết) -> không kết luận
    mon = AudioMonitor(prof)
    _, acts = feed(mon, 0.0, 10.0, -40, speech=True, face=True, mouth=None)
    assert acts == []
    # không thấy mặt -> không kết luận (ABSENT do luật hình ảnh lo)
    mon = AudioMonitor(prof)
    _, acts = feed(mon, 0.0, 10.0, -40, speech=True, face=False, mouth=False)
    assert acts == []


def test_whisper_reading_is_allowed():
    """Đọc nhỏ: có giọng + miệng mấp máy + độ to ≤ speech_db + 6 -> không có sự kiện nào."""
    mon = AudioMonitor(AudioProfile(-60, -38))
    _, acts = feed(mon, 0.0, 30.0, -36, speech=True, face=True, mouth=True)
    assert acts == [] and not mon.pause.paused


def test_loud_speech_after_3s():
    mon = AudioMonitor(AudioProfile(-60, -38))      # nói to > −32 dBFS
    _, acts = feed(mon, 0.0, 2.8, -26, speech=True, face=True, mouth=True)
    assert acts == []
    t, acts = feed(mon, 2.8, 0.4, -26, speech=True, face=True, mouth=True)
    assert kinds(acts) == [("event", "LOUD_SPEECH")]
    _, acts = feed(mon, t, 5.0, -26, speech=True, face=True, mouth=True)
    assert acts == []                               # một lần mỗi giai đoạn


def test_mic_lost_once_per_loss():
    mon = AudioMonitor()
    assert mon.check_mic(102.0, 100.0, 50.0) == []
    acts = mon.check_mic(103.5, 100.0, 50.0)
    assert kinds(acts) == [("event", "MIC_LOST")]
    assert mon.check_mic(110.0, 100.0, 50.0) == []  # không lặp lại
    mon.update(110.0, P, -50, False)                # có gói trở lại
    assert kinds(mon.check_mic(114.0, 110.2, 50.0)) == [("event", "MIC_LOST")]
    # vừa bắt đầu thi (since) chưa đủ 3 s -> chưa báo
    assert AudioMonitor().check_mic(102.0, None, 100.0) == []


# ---------------------------------------------------------------- thời gian còn lại
def test_remaining_seconds_with_pause():
    start = datetime(2026, 12, 6, 8, 0, tzinfo=timezone.utc)
    now = start + timedelta(minutes=10)
    assert remaining_seconds(1800, None, now) == 1800
    assert remaining_seconds(1800, start, now) == 1200
    # đã dừng tổng 60 s -> hạn nộp lùi 60 s
    assert remaining_seconds(1800, start, now, 60.0) == 1260
    # đang dừng từ 30 s trước -> đồng hồ đứng yên ở thời điểm dừng
    paused_at = now - timedelta(seconds=30)
    r1 = remaining_seconds(1800, start, now, 60.0, paused_at)
    r2 = remaining_seconds(1800, start, now + timedelta(seconds=100), 60.0, paused_at)
    assert r1 == r2 == 1290
    # SQLite trả datetime không tzinfo
    assert remaining_seconds(1800, start.replace(tzinfo=None), now) == 1200
    assert remaining_seconds(60, start, now) == 0.0


# ---------------------------------------------------------------- tích hợp với AttemptProcessor
def test_processor_audio_pipeline_pause_and_wav(monkeypatch):
    from app.config import get_settings
    from app.streaming.processor import AttemptProcessor

    s = get_settings()
    monkeypatch.setattr(s, "clip_after_s", 0.0)
    persisted, notes, emitted, alerts = [], [], [], []
    p = AttemptProcessor(
        424242, s, None,
        emit=emitted.append,
        persist_alert=lambda a, snap: alerts.append(a) or len(alerts),
        persist_update=lambda a: None,
        audio_profile={"noise_db": -60, "speech_db": -38},
        persist_pause=persisted.append,
        notify_candidate=notes.append,
    )
    p.set_connected("main", True)
    p.active = True
    t0 = time.time() - 3.0
    seq = 0
    for i in range(10):  # 2 s ồn lớn
        p.push_audio(parse_audio_packet(build_audio_packet(seq, t0 + seq * P, synth.loud_noise(N)), recv_ts=time.time()))
        seq += 1
    p.process_audio(time.time())
    assert p.pause.paused and p.pause.noise_count == 1
    assert [a.type for a in alerts] == ["LOUD_NOISE"] and alerts[0].cameras == ["mic"]
    assert notes[-1]["type"] == "pause" and notes[-1]["reason"] == "LOUD_NOISE"
    assert persisted[-1].count == 1 and persisted[-1].paused_at
    st = p.status()
    assert st["paused"] and st["pause_count"] == 1 and st["audio"]["db"] > -20 and st["audio"]["speech_db"] == -38
    # WAV bằng chứng được ghi (luồng nền, clip_after_s = 0)
    deadline = time.time() + 5
    while time.time() < deadline and "audio" not in alerts[0].details:
        time.sleep(0.05)
    wav = alerts[0].details.get("audio")
    assert wav and (s.evidence_dir / wav).exists() and wav.endswith(".wav")
    # giám thị cho tiếp tục
    assert p.proctor_resume() is True and not p.pause.paused and p.pause.total_s >= 0
    assert notes[-1]["type"] == "resume" and notes[-1]["by"] == "proctor"
    assert p.proctor_resume() is False
    p.stop()
