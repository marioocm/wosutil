"""Tests for the in-memory log stream."""

import unittest

from wosutil.app.log_buffer import LogBuffer
from wosutil.utils import add_log_observer, instance_log_context, log_message, remove_log_observer


class LogBufferTests(unittest.TestCase):
    """Cover the history kept for late views."""

    def test_ring_buffer_keeps_recent_entries_and_sequence(self):
        """Old lines are dropped and sequence numbers stay monotonic."""
        buffer = LogBuffer(capacity=2)
        buffer.observe("one")
        buffer.observe("two")
        buffer.observe("three")
        entries = buffer.tail(5)
        self.assertEqual([entry["message"] for entry in entries], ["two", "three"])
        self.assertEqual([entry["seq"] for entry in entries], [2, 3])
        self.assertEqual([entry["message"] for entry in buffer.after(2)], ["three"])

    def test_non_positive_limit_returns_no_entries(self):
        """A zero or negative limit must not be treated as a Python slice from zero."""
        buffer = LogBuffer()
        for index in range(3):
            buffer.observe(f"line {index}")
        self.assertEqual(buffer.tail(0), [])
        self.assertEqual(buffer.tail(-1), [])
        self.assertEqual(buffer.after(0, 0), [])
        self.assertEqual(buffer.after(0, -1), [])

    def test_log_message_reaches_registered_observers(self):
        """The logging path notifies views without importing a GUI toolkit."""
        received = []

        def observer(message, level="info"):
            received.append((message, level))

        add_log_observer(observer)
        self.addCleanup(remove_log_observer, observer)

        log_message("hello", "warning")

        self.assertEqual(received[-1], ("hello", "warning"))

    def test_entries_keep_the_worker_instance(self):
        """Per-instance filtering reads the tag instead of the message prefix."""
        buffer = LogBuffer()
        add_log_observer(buffer.observe)
        self.addCleanup(remove_log_observer, buffer.observe)

        with instance_log_context(2):
            log_message("opening emulator", "info")
        log_message("application event", "info")

        entries = buffer.tail(2)
        self.assertEqual([entry["instance"] for entry in entries], [2, None])
        self.assertIn("[2] opening emulator", entries[0]["message"])
