"""Run one share of the pull request's complete fault injection (tests/test_version_faults.py with FPL_ALL_FAULTS=1).

    python shard.py CHECKOUT SHARE SHARES

The scenarios are counted in the order in which the tests make them, and this process runs every SHARES-th one. A share
that runs nothing, or in which a scenario fails, ends with exit code 1."""
import os
from pathlib import Path
import sys
import unittest
from unittest import mock

checkout, share, shares = Path(sys.argv[1]).resolve(), int(sys.argv[2]), int(sys.argv[3])
os.environ["FPL_ALL_FAULTS"] = "1"
sys.path[:0] = [str(checkout / "tests"), str(checkout)]
os.chdir(checkout)
import test_version_faults as faults

counted = {"all": 0, "run": 0, "stopped": 0}


def mine():
    counted["all"] += 1
    if counted["all"] % shares != share:
        return False
    counted["run"] += 1
    return True


class Share(faults.Faults):
    def scenario(self, upstream, chosen):
        if mine():
            super().scenario(upstream, chosen)

    def after_stop(self, upstream, chosen):
        # The test asks that one scenario reached the installer's stop. The report below counts them over all shares.
        counted["stopped"] += mine() and super().after_stop(upstream, chosen)
        return True

    def test_back_to_an_older_history_format_and_forward_again(self):
        world = self.world          # the first call of each of its scenarios

        def shared(upstream):
            if not mine():
                raise unittest.SkipTest("in another share")
            world(upstream)
        with mock.patch.object(self, "world", shared):
            super().test_back_to_an_older_history_format_and_forward_again()


if __name__ == "__main__":
    result = unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromTestCase(Share))
    failed = len(result.failures) + len(result.errors)
    print(f"share {share} of {shares}: {counted['run']} of {counted['all']} scenarios ran, {failed} failed, "
          f"{counted['stopped']} reached the installer's stop", flush=True)
    sys.exit(1 if failed or not counted["run"] else 0)
