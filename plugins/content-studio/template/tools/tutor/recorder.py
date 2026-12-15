"""Screen recorder for tutorial takes: ffmpeg Desktop Duplication (ddagrab) -> NVENC H.264.

No OBS needed. `t0` is the perf_counter() time of the recording's first frame, so the driver can log
every click as seconds into the video. Tested on the creator's PC: 1920x1080 primary monitor, 60 fps.
"""
import subprocess
import threading
import time


class Recorder:
    def __init__(self, out_path, monitor=0, fps=60, cq=16):
        self.out, self.monitor, self.fps, self.cq = str(out_path), monitor, fps, cq
        self.proc, self.t0, self._out_time = None, None, 0.0
        self._ready = threading.Event()

    def start(self, timeout=15):
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostats", "-progress", "pipe:1",
               "-f", "lavfi", "-i",
               f"ddagrab=output_idx={self.monitor}:framerate={self.fps}:draw_mouse=1,hwdownload,format=bgra",
               "-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", str(self.cq),
               "-pix_fmt", "yuv420p", "-g", str(self.fps), "-y", self.out]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True, bufsize=1)
        threading.Thread(target=self._read_progress, daemon=True).start()
        if not self._ready.wait(timeout):
            self.stop()
            raise RuntimeError("ffmpeg did not start recording: " + (self.proc.stderr.read() or "")[:400])
        return self.t0

    def _read_progress(self):
        for line in self.proc.stdout:
            if line.startswith("out_time_us="):
                try:
                    us = int(line.split("=", 1)[1])
                except ValueError:
                    continue
                self._out_time = us / 1e6
                # first report with real video in it: back-date to the first frame
                if self._out_time > 0.3 and not self._ready.is_set():
                    self.t0 = time.perf_counter() - self._out_time
                    self._ready.set()

    def now(self):
        """Seconds into the recording."""
        return time.perf_counter() - self.t0

    def stop(self, timeout=20):
        if not self.proc or self.proc.poll() is not None:
            return
        try:
            self.proc.stdin.write("q")
            self.proc.stdin.flush()
        except OSError:
            pass
        try:
            self.proc.wait(timeout)
        except subprocess.TimeoutExpired:
            self.proc.kill()
