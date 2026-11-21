# Video helpers for Wan chaining (run with ComfyUI's python).
#   vid.py lastframe <in.mp4> <out.png>
#   vid.py concat <out.mp4> <fps> <in1.mp4> <in2.mp4> ...   (drops the first frame of every clip after the first: it repeats the previous last frame)
#   vid.py frames <in.mp4> <outprefix> <n1,n2,...>
import sys, av

def frames_of(path):
    c = av.open(path)
    for f in c.decode(video=0):
        yield f.to_ndarray(format="rgb24")
    c.close()

cmd = sys.argv[1]
if cmd == "lastframe":
    last = None
    for last in frames_of(sys.argv[2]):
        pass
    from PIL import Image
    Image.fromarray(last).save(sys.argv[3])
    print("saved", sys.argv[3])
elif cmd == "frames":
    want = {int(x) for x in sys.argv[4].split(",")}
    from PIL import Image
    for i, a in enumerate(frames_of(sys.argv[2])):
        if i in want:
            Image.fromarray(a).save("%s_%03d.png" % (sys.argv[3], i))
    print("frames", i + 1)
elif cmd == "concat":
    out, fps, ins = sys.argv[2], int(sys.argv[3]), sys.argv[4:]
    o = av.open(out, "w")
    s = None
    n = 0
    for k, p in enumerate(ins):
        for j, a in enumerate(frames_of(p)):
            if k > 0 and j == 0:
                continue
            if s is None:
                s = o.add_stream("libx264", rate=fps)
                s.height, s.width = a.shape[0], a.shape[1]
                s.pix_fmt = "yuv420p"
                s.options = {"crf": "17"}
            for pkt in s.encode(av.VideoFrame.from_ndarray(a, format="rgb24")):
                o.mux(pkt)
            n += 1
    for pkt in s.encode():
        o.mux(pkt)
    o.close()
    print("concat", n, "frames", round(n / fps, 1), "s ->", out)
