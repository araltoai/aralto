import os
import struct
import tempfile
import unittest
import zlib

from aralto import config as config_mod
from aralto.media import describe, image_size, inspect, kind_of


def tiny_png(path):
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    raw = b"\x00\xff\x00\x00"  # one red pixel
    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw))
           + chunk(b"IEND", b""))
    with open(path, "wb") as fh:
        fh.write(png)


class MediaTest(unittest.TestCase):
    def setUp(self):
        self.config = config_mod.load("/nonexistent")
        self.dir = tempfile.mkdtemp()

    def test_kind_detection(self):
        self.assertEqual(kind_of("foto.JPG"), "image")
        self.assertEqual(kind_of("nota.pdf"), "document")
        self.assertEqual(kind_of("video.mp4"), "video")
        self.assertEqual(kind_of("audio.m4a"), "audio")

    def test_png_dimensions(self):
        path = os.path.join(self.dir, "p.png")
        tiny_png(path)
        self.assertEqual(image_size(path), (1, 1))

    def test_text_document_is_read(self):
        path = os.path.join(self.dir, "nota.txt")
        with open(path, "w") as fh:
            fh.write("linha de teste")
        self.assertIn("linha de teste", describe(path, self.config))

    def test_image_without_vision_model_reports_metadata(self):
        path = os.path.join(self.dir, "p.png")
        tiny_png(path)
        self.assertIn("1x1", describe(path, self.config))

    def test_missing_file_raises(self):
        with self.assertRaises(FileNotFoundError):
            inspect(os.path.join(self.dir, "nada.jpg"))


if __name__ == "__main__":
    unittest.main()
