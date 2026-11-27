"""Risk engine: máy trạng thái theo thời gian cho từng luật, kết hợp hai góc camera."""
from __future__ import annotations

import statistics
from collections.abc import Callable
from dataclasses import dataclass, field

from ..cv.types import CameraObservation
from ..streaming.sync import MAIN
from .rules import (
    INSTANT_LABELS,
    MULTI_VIEW_BONUS,
    RULES,
    SEVERITY_WEIGHT,
    Context,
    Evidence,
    Rule,
)


@dataclass
class Alert:
    type: str
    severity: str
    start_ts: float
    alert_ts: float
    end_ts: float | None = None
    cameras: list[str] = field(default_factory=list)
    multi_view: bool = False
    tier: str = "single"          # multi | single | contested | instant
    details: dict = field(default_factory=dict)
    score: float = 0.0
    db_id: int | None = None      # gán sau khi lưu CSDL


def level_of(ev: Evidence, primary: str | None) -> tuple[float, list[str]]:
    pos = [c for c, v in ev.items() if v is True]
    neg = [c for c, v in ev.items() if v is False]
    if primary is not None and primary not in pos:
        return 0.0, []
    if len(pos) >= 2:
        return 2.0, pos
    if len(pos) == 1:
        return (0.5 if neg else 1.0), pos
    return 0.0, []


TIERS = (("multi", 2.0), ("single", 1.0), ("contested", 0.5))


@dataclass
class _Track:
    since: dict[str, float | None] = field(default_factory=lambda: {t: None for t, _ in TIERS})
    last_ok: dict[str, float] = field(default_factory=lambda: {t: -1e18 for t, _ in TIERS})
    episode_start: float | None = None
    last_pos: float = -1e18
    cams_seen: set[str] = field(default_factory=set)
    alert: Alert | None = None
    level: float = 0.0


class RiskEngine:
    def __init__(
        self,
        rules: list[Rule] | None = None,
        on_alert: Callable[[Alert], None] | None = None,
        on_end: Callable[[Alert], None] | None = None,
        baseline_samples: int = 10,
        verify_threshold: float = 0.363,
        verify_fail_needed: int = 2,
    ) -> None:
        self.rules = rules or RULES
        self.tracks = {r.type: _Track() for r in self.rules}
        self.on_alert = on_alert
        self.on_end = on_end
        self.ctx = Context()
        self._pose_samples: list[tuple[float, float]] = []
        self._baseline_n = baseline_samples
        self.verify_threshold = verify_threshold
        self.verify_fail_needed = verify_fail_needed
        self._verify_fails = 0
        self.alerts: list[Alert] = []
        self.last_ts = 0.0

    # ------------------------------------------------------------------
    def set_baseline(self, yaw: float, pitch: float) -> None:
        self.ctx.base_yaw, self.ctx.base_pitch = yaw, pitch

    def _update_baseline(self, obs: dict[str, CameraObservation]) -> None:
        if self.ctx.base_yaw is not None:
            return
        m = obs.get(MAIN)
        if m and m.available and m.pose is not None and "pose" in m.fresh:
            self._pose_samples.append((m.pose.yaw, m.pose.pitch))
            if len(self._pose_samples) >= self._baseline_n:
                self.set_baseline(
                    statistics.median(p[0] for p in self._pose_samples),
                    statistics.median(p[1] for p in self._pose_samples),
                )

    def _fire(self, a: Alert) -> None:
        w = SEVERITY_WEIGHT.get(a.severity, 5.0)
        a.score = round(w * (MULTI_VIEW_BONUS if a.multi_view else 1.0), 1)
        self.alerts.append(a)
        if self.on_alert:
            self.on_alert(a)

    # ------------------------------------------------------------------
    def update(self, ts: float, obs: dict[str, CameraObservation]) -> list[Alert]:
        """Cập nhật với quan sát tại thời điểm ts; trả về các cảnh báo mới phát."""
        self.last_ts = ts
        self._update_baseline(obs)
        fired: list[Alert] = []
        for rule in self.rules:
            ev = rule.evidence(obs, self.ctx)
            lvl, cams = level_of(ev, rule.primary)
            tr = self.tracks[rule.type]
            tr.level = lvl
            if lvl > 0:
                if tr.episode_start is None:
                    tr.episode_start = ts
                tr.last_pos = ts
                tr.cams_seen.update(cams)
            for tier, need in TIERS:
                if lvl >= need:
                    if tr.since[tier] is None:
                        tr.since[tier] = ts
                    tr.last_ok[tier] = ts
                elif ts - tr.last_ok[tier] > rule.gap:
                    tr.since[tier] = None
            # --- kiểm tra ngưỡng thời gian ---
            if tr.alert is None and tr.episode_start is not None:
                thresholds = {"multi": rule.t_multi, "single": rule.t_single, "contested": rule.t_contested}
                for tier, _ in TIERS:
                    t_need = thresholds[tier]
                    s = tr.since[tier]
                    if t_need is not None and s is not None and ts - s >= t_need:
                        a = Alert(
                            rule.type,
                            rule.severity,
                            tr.episode_start,
                            ts,
                            cameras=sorted(tr.cams_seen),
                            multi_view=(tier == "multi"),
                            tier=tier,
                            details={"evidence": {k: v for k, v in ev.items()}},
                        )
                        tr.alert = a
                        self._fire(a)
                        fired.append(a)
                        break
            # --- kết thúc giai đoạn ---
            if tr.episode_start is not None and lvl == 0 and ts - tr.last_pos > rule.gap:
                if tr.alert is not None:
                    tr.alert.end_ts = tr.last_pos
                    tr.alert.cameras = sorted(tr.cams_seen)
                    if self.on_end:
                        self.on_end(tr.alert)
                self.tracks[rule.type] = _Track()
        return fired

    def verification(self, ts: float, sim: float | None) -> Alert | None:
        """Kết quả xác thực khuôn mặt định kỳ (None = không thấy mặt, bỏ qua)."""
        if sim is None:
            return None
        if sim >= self.verify_threshold:
            self._verify_fails = 0
            return None
        self._verify_fails += 1
        if self._verify_fails == self.verify_fail_needed:
            return self.instant("IDENTITY_MISMATCH", ts, {"similarity": round(sim, 3)}, cameras=[MAIN])
        return None

    def instant(self, event_type: str, ts: float, details: dict | None = None, cameras: list[str] | None = None) -> Alert:
        sev = INSTANT_LABELS.get(event_type, (event_type, "low"))[1]
        a = Alert(event_type, sev, ts, ts, ts, cameras or [], False, "instant", details or {})
        self._fire(a)
        return a

    def flush(self) -> None:
        """Đóng các giai đoạn còn mở (khi kết thúc bài thi / hết video)."""
        for typ, tr in self.tracks.items():
            if tr.alert is not None and tr.alert.end_ts is None:
                tr.alert.end_ts = tr.last_pos
                if self.on_end:
                    self.on_end(tr.alert)
            self.tracks[typ] = _Track()

    def live_status(self) -> dict[str, float]:
        return {t: tr.level for t, tr in self.tracks.items() if tr.level > 0}

    @staticmethod
    def risk_score(alerts: list[Alert]) -> float:
        return round(min(100.0, sum(a.score for a in alerts)), 1)
