"""Every command-line script in pipeline/ and model/ with a main() imports and prints its --help. A script whose
main takes no flags is listed in NO_HELP with what it does instead."""
import contextlib
import importlib
import inspect
import io
import sys
import unittest
from pathlib import Path

import checkout_paths  # noqa: F401  (the checkout root on the import path)

ROOT = Path(__file__).resolve().parents[1]
NO_HELP = {
    "pipeline.auction_prices": "takes a price file path as its first argument and no flags",
    "pipeline.shield_audit": "takes no arguments and reads the combat logs named in constants.yaml",
    "pipeline.step_trace": "takes a manifest path and a script to run, and runs it",
}


def scripts():
    """Module names of the files with a __main__ block and a main function, read without importing them."""
    for folder in ("pipeline", "model"):
        for path in sorted((ROOT / folder).glob("*.py")):
            text = path.read_text(encoding="utf-8")
            if '__name__ == "__main__"' in text and "\ndef main(" in text:
                yield f"{folder}.{path.stem}"


def help_text(name):
    """(exit code, standard output) of the module's main() with --help as its only argument."""
    main = importlib.import_module(name).main
    required = [p for p in inspect.signature(main).parameters.values()
                if p.default is p.empty and p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
    out, argv = io.StringIO(), sys.argv
    sys.argv = [name.rsplit(".", 1)[1] + ".py", "--help"]
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            main(["--help"]) if required else main()
    except SystemExit as exc:
        return exc.code, out.getvalue()
    finally:
        sys.argv = argv
    return "returned", out.getvalue()


class ScriptHelp(unittest.TestCase):
    def test_every_script_prints_its_help(self):
        names = [n for n in scripts() if n not in NO_HELP]
        self.assertGreater(len(names), 40)
        for name in names:
            with self.subTest(script=name):
                code, text = help_text(name)
                self.assertIn(code, (0, None))
                self.assertIn("usage", text.lower())

    def test_no_help_lists_only_scripts(self):
        self.assertLessEqual(set(NO_HELP), set(scripts()))


if __name__ == "__main__":
    unittest.main()
