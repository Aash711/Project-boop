"""Test only: the wall on this computer at port 8099 with PIN 4321, keeping its files in a throwaway folder."""
import io, os, sys, threading
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "wall"))
import board as B
here = sys.argv[1]
B.CONFIG, B.MEDIA, B.FINDS = (os.path.join(here, n) for n in ("config.json", "photos", "finds"))
cfg = B.load()
cfg.update(pin="4321", wifi_name="Our Home", wifi_password="not-a-real-one")
B.save(cfg)
for colour in ((255, 90, 80), (40, 160, 220)):  # two pretend photos
    picture = io.BytesIO()
    B.Image.new("RGB", (96, 96), colour).save(picture, "PNG")
    B.add_photo(picture.getvalue())
board = B.Board(cfg)
board.find_address()
threading.Thread(target=board.director_loop, daemon=True).start()
B.Server(("127.0.0.1", 8099), B.handler(board)).serve_forever()
