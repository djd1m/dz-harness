"""Generate an original 6-second silent demo; no external assets."""
from pathlib import Path
import sys
import av
from PIL import Image, ImageDraw
path = Path(sys.argv[1])
if path.exists():
    raise SystemExit("Refusing to overwrite existing file")
path.parent.mkdir(parents=True, exist_ok=True)
with av.open(str(path), "w") as container:
    stream = container.add_stream("mpeg4", rate=10)
    stream.width, stream.height, stream.pix_fmt = 640, 360, "yuv420p"
    for i in range(60):
        image = Image.new("RGB", (640, 360), "white")
        draw = ImageDraw.Draw(image)
        state = [("1. Initial state", "Count = 0"), ("2. Edit value", "Count = 1 (unsaved)"), ("3. Save result", "Saved: Count = 1")][i // 20]
        draw.text((40, 100), state[0], fill="black", font_size=28)
        draw.text((40, 160), state[1], fill="black", font_size=24)
        for packet in stream.encode(av.VideoFrame.from_image(image)):
            container.mux(packet)
    for packet in stream.encode():
        container.mux(packet)
