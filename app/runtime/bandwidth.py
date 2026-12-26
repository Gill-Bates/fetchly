#!/usr/bin/env python3
#
# app/runtime/bandwidth.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""Coordinate download workers and bandwidth measurements within the process."""

import threading


class BandwidthGate:
    def __init__(self) -> None:
        self._condition = threading.Condition()
        self._downloads = 0
        self._measuring = False

    def start_download(self, shutdown: threading.Event) -> bool:
        with self._condition:
            while self._measuring and not shutdown.is_set():
                self._condition.wait(timeout=0.25)
            if shutdown.is_set():
                return False
            self._downloads += 1
            return True

    def finish_download(self) -> None:
        with self._condition:
            self._downloads -= 1
            self._condition.notify_all()

    def start_measurement(self) -> bool:
        with self._condition:
            if self._measuring or self._downloads:
                return False
            self._measuring = True
            return True

    def finish_measurement(self) -> None:
        with self._condition:
            self._measuring = False
            self._condition.notify_all()


bandwidth_gate = BandwidthGate()
