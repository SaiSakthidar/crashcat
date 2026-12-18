"""Builders for synthetic report files used across engine tests."""


def report(rid, frames, exc="java.lang.IllegalStateException", msg="boom", user="u1",
           time="2026-11-02T09:00:00Z", release="1.0.0", crashed="yes", device="Pixel 8"):
    lines = [f"=== report {rid} ===", f"time: {time}", f"release: {release}"]
    if user is not None:
        lines.append(f"user: {user}")
    lines += [f"device: {device}", f"crashed: {crashed}", "", f"{exc}: {msg}"]
    lines += [f"\tat {f}(X.kt:{10 + i})" for i, f in enumerate(frames)]
    return "\n".join(lines) + "\n\n"


A_FRAMES = ["com.acme.app.insights.MoodChart.drawAverage", "com.acme.app.insights.MoodChart.onDraw",
            "android.view.Choreographer.doFrame"]
B_FRAMES = ["com.acme.app.sync.SyncClient.push", "com.acme.app.sync.SyncWorker.doWork",
            "kotlinx.coroutines.DispatchedTask.run"]


def a(rid, **kw):
    return report(rid, A_FRAMES, exc="java.lang.IllegalArgumentException", msg="Cannot round NaN value.", **kw)


def b(rid, **kw):
    return report(rid, B_FRAMES, exc="java.net.SocketTimeoutException", msg="timeout", **kw)


INVALID = "=== report r_bad ===\ntime: yesterday\nrelease: 1\ndevice: d\ncrashed: yes\n\njava.lang.X: y\n\tat com.acme.app.A.b(A.kt:1)\n\n"
