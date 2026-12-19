"""控制台日志开关：WebUI 子进程只把日志写文件，任务子进程照常继承控制台。"""
import contextlib
import errno
import io
import multiprocessing.util
import os
import sys
import unittest

from module.logger import (
    RichRenderableHandler,
    logger,
    repair_broken_std_streams,
    set_console_logger,
    set_func_logger,
)


class _BrokenEioStream:
    def write(self, _text):
        raise OSError(errno.EIO, "Input/output error")

    def flush(self):
        raise OSError(errno.EIO, "Input/output error")


class ConsoleLoggerTests(unittest.TestCase):
    def tearDown(self):
        set_console_logger(True)
        logger.handlers = [
            h for h in logger.handlers if not isinstance(h, RichRenderableHandler)
        ]

    def test_toggle_console_output(self):
        """关闭后不再写 stdout，重新开启后恢复。"""
        set_console_logger(False)
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            logger.info('MARKOFF')
        self.assertNotIn('MARKOFF', buffer.getvalue())

        set_console_logger(True)
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            logger.info('MARKON')
        self.assertIn('MARKON', buffer.getvalue())

    def test_hr_survives_broken_stdout_and_keeps_web_handler(self):
        """终端 PTY 失效抛出 EIO 时，logger.hr 不中断且 WebUI 渲染回调仍收到输出。"""
        captured = []
        set_func_logger(captured.append)
        original_stdout = sys.stdout
        repaired_stream = None
        try:
            sys.stdout = _BrokenEioStream()
            logger.hr("RESTART", level=0)
            repaired_stream = sys.stdout
            self.assertIsNot(repaired_stream, original_stdout)
            multiprocessing.util._flush_std_streams()
        finally:
            if repaired_stream is not None and repaired_stream is not original_stdout:
                repaired_stream.close()
            sys.stdout = original_stdout
        self.assertTrue(captured)

    def test_repair_broken_std_streams_recovers_flush_for_multiprocessing(self):
        """失效标准流经 repair_broken_std_streams 修复后，multiprocessing 刷新不再抛出 EIO。"""
        original_stdout = sys.stdout
        original_stderr = sys.stderr
        try:
            sys.stdout = _BrokenEioStream()
            sys.stderr = _BrokenEioStream()
            repaired = repair_broken_std_streams()
            self.assertEqual(repaired, ["stdout", "stderr"])
            multiprocessing.util._flush_std_streams()
        finally:
            if sys.stdout is not original_stdout:
                sys.stdout.close()
                sys.stdout = original_stdout
            if sys.stderr is not original_stderr:
                sys.stderr.close()
                sys.stderr = original_stderr

    @unittest.skipIf(os.name == "nt", "PTY 仅适用于 POSIX")
    def test_repair_broken_std_streams_detects_closed_pty_with_empty_buffer(self):
        """缓冲区为空时，POSIX 上也能探测出主端已关闭的 PTY。"""
        import pty

        master, slave = pty.openpty()
        slave_file = os.fdopen(slave, "w", encoding="utf-8")
        os.close(master)
        original_stdout = sys.stdout
        try:
            sys.stdout = slave_file
            repaired = repair_broken_std_streams()
            self.assertEqual(repaired, ["stdout"])
            multiprocessing.util._flush_std_streams()
        finally:
            if sys.stdout is not original_stdout and sys.stdout is not slave_file:
                sys.stdout.close()
            sys.stdout = original_stdout
            slave_file.close()
