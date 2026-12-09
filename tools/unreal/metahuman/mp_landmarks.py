"""MediaPipe face landmarks of an image -> JSON {w, h, pts: [[x, y] * 468] px, iris: [[x, y] * 10], yaw, pitch, roll}.
  python mp_landmarks.py <image> <out.json>     (exit code 2 when no face is found)"""
import json, sys
import likeness
img, _ = likeness.load(sys.argv[1])
r = likeness.landmarks(img)
if r is None:
    print("no face in", sys.argv[1]); sys.exit(2)
c = likeness._mp()
json.dump({"w": img.shape[1], "h": img.shape[0], "pts": r["pts"].tolist(), "iris": r["iris"].tolist(), "yaw": r.get("yaw"), "pitch": r.get("pitch"),
           "roll": r.get("roll"), "oval": c["oval_loop"], "regions": c["regions"]}, open(sys.argv[2], "w"))
print("landmarks", sys.argv[2], "yaw %.1f pitch %.1f roll %.1f" % (r.get("yaw", 0), r.get("pitch", 0), r.get("roll", 0)))
