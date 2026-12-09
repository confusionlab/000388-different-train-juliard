"""Grab graded 4K frames from the camera original. usage: grab_frames.py t1 t2 ..."""
import subprocess, sys, numpy as np, cv2
FF = r"C:\Users\Kiha Ahn\code\dt-work\mocap\toyxyz_RGBMocap\tools\bin\ffmpeg.exe"
SRC = r"T:\dt-work\gs\287_0880.MXF"
OUT = r"T:\dt-work\chars\ref"
LUMA = np.array([0.0722, 0.7152, 0.2126], np.float32)
def grade(bgr):
    x = bgr.astype(np.float32) / 255.0
    black = np.array([0.090, 0.108, 0.118], np.float32); white = np.array([0.80, 0.80, 0.80], np.float32)
    y = np.clip((x - black) / (white - black), 0, 1) ** 0.92
    y = y * 0.8 + (y * y * (3 - 2 * y)) * 0.2
    l = (y @ LUMA)[..., None]
    return np.clip(l + (y - l) * 1.18, 0, 1)
for t in sys.argv[1:]:
    raw = subprocess.run([FF, "-v", "error", "-ss", t, "-i", SRC, "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], capture_output=True).stdout
    n = len(raw) // 3
    w = 4096; h = n // w
    f = np.frombuffer(raw, np.uint8).reshape(h, w, 3)
    g = (grade(f) * 255 + 0.5).astype(np.uint8)
    cv2.imwrite(rf"{OUT}\full_{float(t):06.1f}.png", g)
    cv2.imwrite(rf"{OUT}\small_{float(t):06.1f}.jpg", cv2.resize(g, (1920, h * 1920 // w), interpolation=cv2.INTER_AREA))
    print(t, w, h)
