import hashlib
import json
import multiprocessing
import os
import stat
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from trace_atbasar.stage_publish import DurabilityError, IntegrityError, publish, verify


def _save(target, value=b"sample"):
    def write_manifest(table, manifest):
        manifest.write_bytes(b"source=" + table.read_bytes())

    return publish(target, lambda path: path.write_bytes(value), write_manifest)


def _contend(target, value, ready, results):
    def write_manifest(table, manifest):
        manifest.write_bytes(table.read_bytes())
        ready.wait(timeout=10)

    try:
        publish(target, lambda path: path.write_bytes(value), write_manifest)
    except FileExistsError:
        results.put(("collision", value))
    else:
        results.put(("committed", value))


def _die_before_rename(target):
    def interrupted(table, manifest):
        manifest.write_bytes(b"partial")
        os._exit(71)

    publish(target, lambda path: path.write_bytes(b"table"), interrupted)


def _die_after_rename(target):
    original = os.fsync
    parent = target.parent.stat()

    def interrupted(fd):
        info = os.fstat(fd)
        if stat.S_ISDIR(info.st_mode) and os.path.samestat(parent, info):
            os._exit(72)
        original(fd)

    with patch("trace_atbasar.stage_publish.os.fsync", interrupted):
        _save(target)


class PublicationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.target = self.root / "events.parquet"
        self.ctx = multiprocessing.get_context("spawn")

    def _run_child(self, worker, expected):
        proc = self.ctx.Process(target=worker, args=(self.target,))
        proc.start()
        proc.join(timeout=15)
        if proc.is_alive():
            proc.kill()
            proc.join()
            self.fail("child failed to exit")
        self.assertEqual(proc.exitcode, expected)

    def test_index_covers_both_payloads(self):
        result = _save(self.target)
        index = json.loads((result.root / "sha256.json").read_text())
        self.assertEqual(
            index,
            {
                "data/events.parquet": hashlib.sha256(b"sample").hexdigest(),
                "manifest.json": hashlib.sha256(b"source=sample").hexdigest(),
            },
        )
        self.assertEqual(verify(self.target), result)

    def test_tampering_with_either_payload_is_detected(self):
        result = _save(self.target)
        for path in (result.table, result.manifest):
            with self.subTest(path=path):
                original = path.read_bytes()
                path.write_bytes(original + b"x")
                with self.assertRaises(IntegrityError):
                    verify(self.target)
                path.write_bytes(original)

    def test_missing_entry_or_invalid_index_fails(self):
        result = _save(self.target)
        index = result.root / "sha256.json"
        for body in ("{}", "[]", "{"):
            with self.subTest(body=body):
                index.write_text(body)
                with self.assertRaises(IntegrityError):
                    verify(self.target)

    def test_multiple_suffixes_and_reserved_payload_names(self):
        for name in ("events.parquet", "events.csv", "manifest.json", "sha256.json"):
            target = self.root / name
            _save(target, name.encode())
            self.assertEqual(verify(target).table.read_bytes(), name.encode())
        self.assertEqual(len(list(self.root.glob("*.bundle"))), 4)

    def test_existing_destinations_are_preserved(self):
        occupied = self.root / "events.parquet.bundle"
        for kind in ("empty directory", "file", "dangling symlink"):
            with self.subTest(kind=kind):
                if kind == "empty directory":
                    occupied.mkdir()
                elif kind == "file":
                    occupied.write_text("existing")
                else:
                    occupied.symlink_to("absent")
                inode = occupied.lstat().st_ino
                with self.assertRaises(FileExistsError):
                    _save(self.target)
                self.assertEqual(occupied.lstat().st_ino, inode)
                if kind == "empty directory":
                    occupied.rmdir()
                else:
                    occupied.unlink()

    def test_manifest_exception_cleans_staging_and_allows_retry(self):
        def fail(table, manifest):
            manifest.write_bytes(b"unfinished")
            raise RuntimeError("test interruption")

        with self.assertRaises(RuntimeError):
            publish(self.target, lambda path: path.write_bytes(b"table"), fail)
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertEqual(verify_after_save(self.target), b"sample")

    def test_process_death_before_rename_leaves_no_visible_result(self):
        self._run_child(_die_before_rename, 71)
        self.assertEqual(list(self.root.glob("*.bundle")), [])
        self.assertEqual(len(list(self.root.glob(".stage-*"))), 1)
        self.assertEqual(verify_after_save(self.target), b"sample")

    def test_process_death_after_rename_exposes_complete_result(self):
        self._run_child(_die_after_rename, 72)
        self.assertEqual(verify(self.target).manifest.read_bytes(), b"source=sample")
        with self.assertRaises(FileExistsError):
            _save(self.target, b"replacement")

    def test_directory_sync_failure_reports_visible_commit(self):
        original = os.fsync
        parent = self.root.stat()

        def fail_parent_sync(fd):
            if os.path.samestat(parent, os.fstat(fd)):
                raise OSError("test sync failure")
            original(fd)

        with (
            patch("trace_atbasar.stage_publish.os.fsync", fail_parent_sync),
            self.assertRaises(DurabilityError),
        ):
            _save(self.target)
        self.assertEqual(verify(self.target).manifest.read_bytes(), b"source=sample")

    def test_simultaneous_writers_publish_one_matching_pair(self):
        ready = self.ctx.Barrier(2)
        results = self.ctx.Queue()
        writers = [
            self.ctx.Process(target=_contend, args=(self.target, label, ready, results))
            for label in (b"A", b"B")
        ]
        for proc in writers:
            proc.start()
        try:
            for proc in writers:
                proc.join(timeout=15)
                self.assertEqual(proc.exitcode, 0)
            outcomes = dict(results.get(timeout=3) for _ in writers)
            self.assertEqual(set(outcomes), {"committed", "collision"})
            bundle = verify(self.target)
            self.assertEqual(bundle.table.read_bytes(), outcomes["committed"])
            self.assertEqual(bundle.manifest.read_bytes(), outcomes["committed"])
        finally:
            for proc in writers:
                if proc.is_alive():
                    proc.kill()
                    proc.join()
            results.close()


def verify_after_save(target):
    _save(target)
    return verify(target).table.read_bytes()


if __name__ == "__main__":
    unittest.main()
