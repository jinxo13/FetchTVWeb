import io
import threading
import unittest
from unittest.mock import Mock, patch

import config
from streaming import ffmpeg
from streaming.live_buffer import LiveBuffer


def everything(held, size=3):
    result = b""
    while data := held.read(size):
        result += data
    return result


class LiveBufferTests(unittest.TestCase):
    def test_bytes_come_out_in_order_and_read_files_are_deleted(self):
        held = LiveBuffer(1000, segment_size=4)
        for data in (b"abc", b"def", b"ghi", b"j"):
            self.assertTrue(held.write(data))
        self.assertEqual(len(held._segments), 2)
        first = held._segments[0].file
        held.finish()
        self.assertEqual(everything(held), b"abcdefghij")
        self.assertTrue(first.closed)
        self.assertEqual(len(held._segments), 1)
        held.close()
        self.assertEqual(held.read(), b"")

    def test_reading_and_writing_take_turns(self):
        held = LiveBuffer(1000, segment_size=4)
        for data in (b"abcd", b"ef", b"gh", b"i"):
            held.write(data)
            self.assertEqual(held.read(), data)
        held.close()

    def test_a_reader_waits_for_data(self):
        held = LiveBuffer(1000)
        got = []
        reader = threading.Thread(target=lambda: got.append(everything(held)))
        reader.start()
        held.write(b"late")
        held.finish()
        reader.join(5)
        self.assertEqual(got, [b"late"])
        held.close()

    def test_a_full_buffer_makes_the_writer_wait_for_the_reader(self):
        held = LiveBuffer(4)
        held.write(b"abcd")
        done = threading.Event()
        writer = threading.Thread(target=lambda: (held.write(b"ef"), done.set()))
        writer.start()
        self.assertFalse(done.wait(0.05))
        self.assertEqual(held.read(), b"abcd")
        self.assertTrue(done.wait(5))
        self.assertEqual(held.read(), b"ef")
        writer.join(5)
        held.close()

    def test_closing_lets_a_waiting_writer_go(self):
        held = LiveBuffer(1)
        held.write(b"a")
        result = []
        writer = threading.Thread(target=lambda: result.append(held.write(b"b")))
        writer.start()
        held.close()
        writer.join(5)
        self.assertEqual(result, [False])


class FillTests(unittest.TestCase):
    def test_the_output_is_held_without_anyone_reading_it(self):
        held = LiveBuffer(1000000)
        ffmpeg.fill(held, io.BytesIO(b"x" * 200000))
        self.assertEqual(everything(held, 65536), b"x" * 200000)
        held.close()

    def test_filling_stops_when_the_browser_has_gone(self):
        held = LiveBuffer(1000)
        held.close()
        output = Mock()
        output.read1.return_value = b"more"
        ffmpeg.fill(held, output)
        output.read1.assert_called_once()

    def test_a_full_disk_ends_the_stream(self):
        held = LiveBuffer(1000)
        with patch.object(held, "write", side_effect=OSError("No space left")), \
                patch.object(config.logger, "warning") as warning:
            ffmpeg.fill(held, io.BytesIO(b"x"))
        self.assertIn("No space left", str(warning.call_args))
        self.assertEqual(held.read(), b"")
        held.close()


if __name__ == "__main__":
    unittest.main()
