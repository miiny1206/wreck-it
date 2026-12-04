"""Regression suite for verify-gate/scripts/verdict.py.

Every case here is a way the gate was once fooled or once damaged a user's tree. Each builds a tiny git repo
in a temp dir, so the suite needs only git and python3. Run: python3 -m unittest discover -s tests -v
"""
import hashlib
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
VERDICT = os.path.join(HERE, "..", "skills", "verify-gate", "scripts", "verdict.py")

FIXED = "def parse(s):\n    import json\n    return json.loads(s or '{}')\n"
BUGGY = "def parse(s):\n    import json\n    return json.loads(s)\n"
# prints what node prints for JSON.parse(""): a SyntaxError that IS the bug, not a load failure
GOOD_TEST = ("import calc\ntry:\n    assert calc.parse('') == {}\nexcept Exception as e:\n"
             "    print('SyntaxError: Unexpected end of JSON input', e)\n    raise SystemExit(1)\nprint('ok')\n")
BLIND_TEST = "import calc\nassert calc.parse('{}') == {}\nprint('ok')\n"


def sh(*a, cwd=None, check=True):
    return subprocess.run(list(a), cwd=cwd, capture_output=True, text=True, check=check).stdout.strip()


def write(root, files):
    for p, body in files.items():
        f = os.path.join(root, p)
        os.makedirs(os.path.dirname(f), exist_ok=True)
        if body is None:
            if os.path.exists(f):
                os.remove(f)
        else:
            with open(f, "w") as fh:
                fh.write(body)


def snapshot(root):
    """Every file in the tree but .git, with content: what the user would notice if prove touched it."""
    out = {}
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x != ".git"]
        for n in files + [x for x in dirs if os.path.islink(os.path.join(d, x))]:
            p = os.path.join(d, n)
            k = os.path.relpath(p, root)
            out[k] = "link:" + os.readlink(p) if os.path.islink(p) else hashlib.sha256(open(p, "rb").read()).hexdigest()
    return out


class Gate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="vt-")
        self.home = os.path.join(self.tmp, "home")
        self.provedir = os.path.join(self.tmp, "prove")
        os.makedirs(self.provedir)
        os.makedirs(os.path.join(self.home, ".claude", "projects", "p"))
        self.env = {**os.environ, "HOME": self.home, "WRECKIT_VERDICTS": os.path.join(self.tmp, "verdicts"),
                    "WRECKIT_PROVE_DIR": self.provedir, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ------------------------------------------------------------ helpers
    def git(self, *a, check=True):
        return subprocess.run(["git", *a], cwd=self.repo, capture_output=True, text=True, check=check,
                              env=self.env).stdout.strip()

    def make_repo(self, base, head, extra_commits=()):
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        self.git("init", "-q", "-b", "main")
        write(self.repo, {".gitignore": "node_modules/\n.env\n", **base})
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        self.base = self.git("rev-parse", "HEAD")
        write(self.repo, head)
        self.git("add", "-A")
        self.git("commit", "-qm", "fix")
        for c in extra_commits:
            write(self.repo, c)
            self.git("add", "-A")
            self.git("commit", "-qm", "more")
        self.head = self.git("rev-parse", "HEAD")
        return self.repo

    def clip(self, name, sha=None, result="pass", body=b"\x00\x00\x00\x18ftypmp42" + b"x" * 2000):
        d = os.path.join(self.tmp, "qa", "clips")
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, name + ".mp4")
        open(p, "wb").write(body)
        meta = {"composed": True, "sha256": hashlib.sha256(body).hexdigest(),
                "build": f"local release {(sha or self.head)[:7]}", "result": result}
        json.dump(meta, open(os.path.join(d, name + ".json"), "w"))
        return "clips/" + name + ".mp4"

    def qa(self, **over):
        q = {
            "tickets": [{"id": "APP-1", "kind": "bug", "fixed": "empty input no longer crashes"}],
            "writer": "agent-writer",
            "headline": "Empty input parses to an empty object.",
            "platforms": ["ios", "android"],
            "build": {"version": "1.0 (1)", "channel": "local", "bundle": "com.x", "commit": self.head,
                      "base": self.base, "ships": "deploy",
                      "same_as": {"env": "ci", "runtime": "1.0", "config": "release", "compare": "SAME",
                                  "env_compare": "SAME (12 keys)"}},
            "proof": {"command": "python3 test_bug.py", "cwd": self.repo,
                      "repro": [{"ticket": "APP-1", "test": "empty input", "command": "python3 test_bug.py",
                                 "files": ["test_bug.py"]}],
                      "techniques": [{"name": "property", "runs": 200, "result": "pass", "tickets": ["APP-1"]}]},
            "cases": [{"id": "C1", "kind": "Repro", "shows": "empty input", "expected": "no crash", "result": "pass",
                       "ios": self.clip("c1-ios"), "android": self.clip("c1-android")},
                      {"id": "S1", "kind": "Smoke", "shows": "main journey", "expected": "works", "result": "pass",
                       "ios": self.clip("s1-ios"), "android": self.clip("s1-android")}],
            "side_defects": [], "questions": [], "dependencies": [], "risks": [],
            "qa": {"hand_tests": [], "setup": []},
        }
        for k, v in over.items():
            cur = q
            *path, last = k.split("__")
            for p in path:
                cur = cur[int(p)] if p.isdigit() else cur[p]
            cur[last] = v
        d = os.path.join(self.tmp, "qa")
        os.makedirs(d, exist_ok=True)
        self.qa_path = os.path.join(d, "qa.json")
        json.dump(q, open(self.qa_path, "w"), indent=1)
        return q

    def run_v(self, *a):
        return subprocess.run([sys.executable, VERDICT, *a], capture_output=True, text=True, env=self.env)

    def prove(self):
        return self.run_v("prove", self.qa_path)

    def log(self):
        return open(os.path.join(self.tmp, "qa", "proof.log")).read()

    def say(self, text):
        f = os.path.join(self.home, ".claude", "projects", "p", "s.jsonl")
        with open(f, "a") as fh:
            fh.write(json.dumps({"type": "user", "message": {"content": text}}) + "\n")

    def assert_issue(self, r, needle):
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(needle, r.stdout + r.stderr)

    def assert_clean_after(self, before):
        self.assertEqual(snapshot(self.repo), before, "prove changed the user's tree")
        wts = self.git("worktree", "list", "--porcelain")
        self.assertEqual(wts.count("worktree "), 1, wts)
        self.assertFalse([x for x in os.listdir(self.provedir) if x.startswith("wreckit-prove-")])

    def std_repo(self, test=GOOD_TEST):
        return self.make_repo({"calc.py": BUGGY}, {"calc.py": FIXED, "test_bug.py": test})


class Prove(Gate):
    def test_happy_path_merge_ready_shipped_resolve(self):
        self.std_repo()
        self.qa()
        r = self.prove()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("repro\tfail\tpass\tpython3 test_bug.py", self.log())
        self.assertIn("isolated=worktree", self.log())
        r = self.run_v("record", self.qa_path, "--stage", "merge", "--verifier", "agent-fresh")
        self.assertEqual(r.returncode, 0, r.stdout)
        r = self.run_v("record", self.qa_path, "--stage", "ready", "--verifier", "agent-fresh")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertNotEqual(self.run_v("check", self.head, "--for", "resolve").returncode, 0,
                            "a ready PASS alone must not move the ticket")
        self.say("ok it is on testflight now")
        r = self.run_v("shipped", self.qa_path, "--ref", "TestFlight 1.0 (1)", "--quote", "it is on testflight now")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.run_v("check", self.head, "--for", "resolve").returncode, 0)

    def test_blind_repro_passes_on_base(self):
        self.std_repo(test=BLIND_TEST)
        self.qa()
        self.assertNotEqual(self.prove().returncode, 0)
        self.assertIn("repro\tpass\tpass", self.log())
        self.assert_issue(self.run_v("record", self.qa_path, "--stage", "merge", "--verifier", "v"),
                          "it must fail on base")

    def test_uncommitted_test_proves_nothing_and_tree_untouched(self):
        self.make_repo({"calc.py": BUGGY}, {"calc.py": FIXED})
        write(self.repo, {"test_bug.py": GOOD_TEST})  # untracked
        before = snapshot(self.repo)
        self.qa()
        r = self.prove()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not part of", r.stdout)
        self.assert_clean_after(before)

    def test_uncommitted_fix_is_not_proven(self):
        self.make_repo({"calc.py": BUGGY}, {"test_bug.py": GOOD_TEST})
        write(self.repo, {"calc.py": FIXED})  # the fix only in the working tree
        before = snapshot(self.repo)
        self.qa()
        self.assertNotEqual(self.prove().returncode, 0)
        self.assertNotIn("repro\tfail\tpass", self.log())
        self.assert_clean_after(before)

    def test_json_syntax_error_is_the_bug_not_a_load_error(self):
        self.std_repo()
        self.qa()
        self.assertEqual(self.prove().returncode, 0)
        self.assertIn("SyntaxError", self.log())
        self.assertIn("repro\tfail\tpass", self.log())

    def test_helper_missing_on_base_is_error(self):
        self.make_repo({"calc.py": BUGGY},
                       {"calc.py": FIXED, "helpers.py": "X = 1\n", "test_bug.py": "import helpers\n" + GOOD_TEST})
        self.qa()  # files lists only test_bug.py: helpers.py is swapped out on base
        self.assertNotEqual(self.prove().returncode, 0)
        self.assertIn("repro\terror\tpass", self.log())

    def test_expect_decides_fail_vs_error(self):
        self.std_repo()
        self.qa(proof__repro=[{"ticket": "APP-1", "test": "t", "command": "python3 test_bug.py",
                               "files": ["test_bug.py"], "expect": "no such text"}])
        self.assertNotEqual(self.prove().returncode, 0)
        self.assertIn("repro\terror\tpass", self.log())

    def test_fix_files_limits_the_swap_in_a_batch(self):
        tb = "import b\nassert b.ok()\n"
        self.make_repo({"calc.py": BUGGY, "b.py": "def ok(): return False\n"},
                       {"calc.py": FIXED, "b.py": "def ok(): return True\n", "test_bug.py": GOOD_TEST, "test_b.py": tb})
        rep = [{"ticket": "APP-1", "test": "a", "command": "python3 test_bug.py", "files": ["test_bug.py"],
                "fix_files": ["calc.py"]},
               {"ticket": "APP-1", "test": "b", "command": "python3 test_b.py", "files": ["test_b.py"],
                "fix_files": ["b.py"]}]
        self.qa(proof__repro=rep, proof__command="python3 test_bug.py && python3 test_b.py")
        r = self.prove()
        self.assertEqual(r.returncode, 0, r.stdout + self.log())
        # a fix_files that the branch did not change is an error, not a silent full swap
        rep[1]["fix_files"] = ["nope.py"]
        self.qa(proof__repro=rep)
        self.assertNotEqual(self.prove().returncode, 0)
        self.assertIn("fix_files not changed since build.base", self.log())

    def test_base_run_does_not_see_what_the_head_run_left(self):
        # a test that caches its own success would pass on base if the head run's file survived
        t = "import os\nif os.path.exists('.cache_ok'):\n    raise SystemExit(0)\n" + GOOD_TEST + "open('.cache_ok','w').write('1')\n"
        self.std_repo(test=t)
        self.qa()
        self.assertEqual(self.prove().returncode, 0, self.log())
        self.assertIn("repro\tfail\tpass", self.log())

    def test_fix_files_keeps_other_tickets_changes_on_base(self):
        # ticket B added b.py; ticket A's test imports it. Taking b.py out too would make A's base run a load error.
        t = "import b\nassert b.ok()\n" + GOOD_TEST
        self.make_repo({"calc.py": BUGGY}, {"calc.py": FIXED, "b.py": "def ok(): return True\n", "test_bug.py": t})
        self.qa(proof__repro=[{"ticket": "APP-1", "test": "a", "command": "python3 test_bug.py",
                               "files": ["test_bug.py"], "fix_files": ["calc.py"]}])
        self.assertEqual(self.prove().returncode, 0, self.log())
        self.assertIn("repro\tfail\tpass", self.log())

    def test_test_writing_tracked_files_leaves_user_tree_alone(self):
        t = "open('data.txt','w').write('changed')\nopen('calc.py','a').write('# x\\n')\n" + GOOD_TEST
        self.make_repo({"calc.py": BUGGY, "data.txt": "orig"}, {"calc.py": FIXED, "test_bug.py": t})
        before = snapshot(self.repo)
        self.qa()
        r = self.prove()
        self.assertEqual(r.returncode, 0, r.stdout + self.log())
        self.assert_clean_after(before)

    def test_absolute_repo_path_in_command_is_refused(self):
        self.std_repo()
        self.qa(proof__command=f"cd {self.repo} && python3 test_bug.py")
        self.assert_issue(self.prove(), "names a path in your tree")
        self.qa(proof__command=f"python3 {os.path.realpath(self.repo)}/test_bug.py")
        self.assert_issue(self.prove(), "names a path in your tree")

    def test_relative_workspace_symlinks_resolve_inside_worktree(self):
        t = ("import os\nreal = os.path.realpath('node_modules/@ws/pkg')\n"
             "assert real.startswith(os.path.realpath(os.getcwd())), real\n"
             "assert open('node_modules/dep/index.txt').read() == 'dep'\n"
             "assert open('.env').read() == 'K=1'\n" + GOOD_TEST)
        self.make_repo({"calc.py": BUGGY, "pkg/index.txt": "ws"}, {"calc.py": FIXED, "test_bug.py": t})
        write(self.repo, {"node_modules/dep/index.txt": "dep", ".env": "K=1"})
        os.makedirs(os.path.join(self.repo, "node_modules", "@ws"))
        os.symlink("../../pkg", os.path.join(self.repo, "node_modules", "@ws", "pkg"))
        before = snapshot(self.repo)
        self.qa()
        r = self.prove()
        self.assertEqual(r.returncode, 0, r.stdout + self.log())
        self.assertIn("cloned=.env,node_modules", self.log())
        self.assert_clean_after(before)

    def test_setup_runs_in_worktree_and_failure_stops(self):
        self.std_repo()
        self.qa(proof__setup="touch built.flag", proof__command="test -f built.flag && python3 test_bug.py")
        before = snapshot(self.repo)
        self.assertEqual(self.prove().returncode, 0, self.log())
        self.assert_clean_after(before)
        self.qa(proof__setup="exit 7")
        r = self.prove()
        self.assert_issue(r, "proof.setup exited 7")
        self.assert_clean_after(before)

    def test_stale_worktree_from_killed_prove_is_swept(self):
        self.std_repo()
        stale = os.path.join(self.provedir, "wreckit-prove-999999-deadbeef00")
        self.git("worktree", "add", "--detach", stale, self.head)
        self.qa()
        self.assertEqual(self.prove().returncode, 0)
        self.assertNotIn("999999", self.git("worktree", "list"))

    def test_proves_build_commit_not_head(self):
        self.std_repo()
        fixed_sha = self.head
        write(self.repo, {"calc.py": BUGGY})  # a later commit breaks it again
        self.git("commit", "-qam", "regress")
        self.head = fixed_sha
        self.qa()
        self.assertEqual(self.prove().returncode, 0)
        self.assertIn(f"sha={fixed_sha}", self.log())

    def test_old_in_place_log_is_rejected(self):
        self.std_repo()
        self.qa()
        open(os.path.join(self.tmp, "qa", "proof.log"), "w").write(
            f"sha={self.head}\nexit=0\ndirty=no\nrepro\tfail\tpass\tpython3 test_bug.py\n")
        self.assert_issue(self.run_v("status", self.qa_path, "--stage", "merge"), "old prove")


class Checks(Gate):
    def proven(self, **over):
        self.std_repo()
        self.qa(**over)
        self.assertEqual(self.prove().returncode, 0, self.log())

    def record(self, stage="ready", verifier="agent-fresh"):
        return self.run_v("record", self.qa_path, "--stage", stage, "--verifier", verifier)

    def test_writer_cannot_verify(self):
        self.proven()
        self.assert_issue(self.record(verifier="agent-writer"), "the verifier is the writer")

    def test_empty_clip(self):
        self.proven()
        self.qa(cases__0__ios=self.clip("empty", body=b""))
        self.assert_issue(self.record("merge"), "is empty")

    def test_clip_edited_after_film(self):
        self.proven()
        p = self.clip("edited")
        with open(os.path.join(self.tmp, "qa", p), "ab") as f:
            f.write(b"more")
        self.qa(cases__0__ios=p)
        self.assert_issue(self.record("merge"), "sha256 differs")

    def test_clip_of_another_commit(self):
        self.proven()
        self.qa(cases__0__ios=self.clip("other", sha="abcdef1234567"))
        self.assert_issue(self.record("merge"), "does not name commit")

    def test_clip_result_contradicts_qa(self):
        self.proven()
        self.qa(cases__0__ios=self.clip("failclip", result="fail"))
        self.assert_issue(self.record("merge"), "the clip says fail")

    def test_clip_without_film_record(self):
        self.proven()
        p = self.clip("bare")
        os.remove(os.path.join(self.tmp, "qa", "clips", "bare.json"))
        self.qa(cases__0__ios=p)
        self.assert_issue(self.record("merge"), "no film.py record")

    def test_not_filmed_needs_reason(self):
        self.proven()
        self.qa(cases__0__ios="not filmed")
        self.assert_issue(self.record("merge"), "needs its reason")

    def test_no_smoke(self):
        self.proven()
        q = self.qa()
        q["cases"] = q["cases"][:1]
        json.dump(q, open(self.qa_path, "w"))
        self.assert_issue(self.record("merge"), "no Smoke case")

    def test_vietnamese_text_when_language_is_english(self):
        self.proven(headline="Đã sửa lỗi nhập rỗng")
        self.assert_issue(self.record(), "not English")
        os.makedirs(os.path.join(self.home, ".config", "wreck-it"))
        json.dump({"language": "vi"}, open(os.path.join(self.home, ".config", "wreck-it", "config.json"), "w"))
        self.assertEqual(self.record().returncode, 0)

    def test_made_up_quote_cannot_waive_or_ship(self):
        self.proven()
        self.assertEqual(self.record().returncode, 0)
        self.assertNotEqual(self.run_v("waive", self.head, "--quote", "skip the gate").returncode, 0)
        r = self.run_v("shipped", self.qa_path, "--ref", "TF 1", "--quote", "it is out")
        self.assert_issue(r, "not in any message the user typed")

    def test_shipped_needs_ready_pass(self):
        self.proven()
        self.say("it is out")
        self.assert_issue(self.run_v("shipped", self.qa_path, "--ref", "TF 1", "--quote", "it is out"), "no ready PASS")

    def test_local_build_must_be_release(self):
        self.proven(build__same_as={"env": "ci", "runtime": "1", "config": "debug", "compare": "SAME",
                                    "env_compare": "SAME"})
        self.assert_issue(self.record(), "debug and dev-server builds never count")

    def test_local_build_needs_env_compare(self):
        self.proven(build__same_as={"env": "ci", "runtime": "1", "config": "release", "compare": "SAME"})
        self.assert_issue(self.record(), "env_compare is not SAME")
        r = self.run_v("status", self.qa_path)
        self.assertIn("env_compare.py", r.stdout)

    def test_batch_mixing_native_and_js_is_told_to_split(self):
        self.std_repo()
        self.qa(tickets=[{"id": "APP-1", "kind": "bug", "fixed": "x"}, {"id": "APP-2", "kind": "bug", "fixed": "y"}],
                    proof__repro=[{"ticket": "APP-1", "command": "python3 test_bug.py", "files": ["test_bug.py"],
                                   "fix_files": ["calc.py"]},
                                  {"ticket": "APP-2", "command": "true", "files": ["x"],
                                   "fix_files": ["ios/App/AppDelegate.swift"]}])
        self.assertIn("split the batch: APP-1 change JS only, APP-2 change native", self.run_v("status", self.qa_path).stdout)

    def test_proof_log_names_the_skill_version(self):
        self.proven()
        self.assertRegex(self.log(), r"(?m)^wreckit=\w+")

    def test_bug_without_repro_case(self):
        self.proven()
        q = json.load(open(self.qa_path))
        q["cases"][0]["kind"] = "Feature"
        json.dump(q, open(self.qa_path, "w"))
        self.assert_issue(self.record("merge"), "bug without a Repro case")


class Ships(Gate):
    PKG = '{"dependencies": {"react-native": "1", "expo": "1", "expo-updates": "1"}}'

    def ships(self, change):
        self.make_repo({"package.json": self.PKG, "src/a.js": "1"}, change)
        self.qa()
        return self.run_v("ships", self.qa_path).stdout.split("\n")[0]

    def test_js_only_is_ota(self):
        self.assertEqual(self.ships({"src/a.js": "2"}), "ota")

    def test_native_file_is_binary(self):
        self.assertEqual(self.ships({"ios/App/Info.plist": "<plist/>"}), "binary")

    def test_config_plugin_is_binary(self):
        self.assertEqual(self.ships({"packages/expo-plugins/withX.js": "x"}), "binary")

    def test_test_fixture_is_not_native(self):
        self.assertEqual(self.ships({"src/__tests__/fixtures/ios/Podfile": "x"}), "none")

    def test_ota_claim_on_binary_diff_is_an_issue(self):
        self.make_repo({"package.json": self.PKG, "src/a.js": "1", "calc.py": BUGGY},
                       {"app.json": "{}", "calc.py": FIXED, "test_bug.py": GOOD_TEST})
        self.qa(build__ships="ota")
        self.prove()
        self.assert_issue(self.run_v("record", self.qa_path, "--stage", "ready", "--verifier", "v"),
                          "the diff needs a binary")


class Invariant(Gate):
    """Random repos and test behaviours. Whatever happens: the user's tree is byte-identical afterwards, no
    worktree is left, and prove passes exactly when the repro truly fails on base and passes on head."""

    def test_random(self):
        rng = random.Random(int(os.environ.get("SEED", "1206")))
        for i in range(int(os.environ.get("ROUNDS", "14"))):
            with self.subTest(round=i):
                self.tearDown()
                self.setUp()
                bug_real = rng.random() < 0.6
                kind = rng.choice(["good", "good", "blind", "broken"])
                committed = rng.random() < 0.8
                writes = rng.random() < 0.4
                body = {"good": GOOD_TEST, "blind": BLIND_TEST, "broken": "raise SystemExit(1)\n"}[kind]
                if writes:
                    body = "open('calc.py','a').write('#w\\n')\nopen('new.txt','w').write('n')\n" + body
                head = {"calc.py": FIXED if bug_real else BUGGY, "other.py": "x = 2\n"}
                if committed:
                    head["test_bug.py"] = body
                self.make_repo({"calc.py": BUGGY, "other.py": "x = 1\n"}, head)
                if not committed:
                    write(self.repo, {"test_bug.py": body})
                if rng.random() < 0.5:
                    write(self.repo, {"other.py": "x = 'user edit'\n", "scratch.txt": "mine"})
                before = snapshot(self.repo)
                self.qa()
                r = self.prove()
                truth = bug_real and kind == "good" and committed
                self.assertEqual(r.returncode == 0, truth,
                                 f"bug_real={bug_real} kind={kind} committed={committed} writes={writes}\n"
                                 f"{r.stdout}{r.stderr}\n{self.log()[:3000] if os.path.exists(os.path.join(self.tmp, 'qa', 'proof.log')) else ''}")
                self.assert_clean_after(before)


if __name__ == "__main__":
    unittest.main()


ENVC = os.path.join(HERE, "..", "skills", "wreck-it", "scripts", "env_compare.py")


class EnvCompare(unittest.TestCase):
    def run_e(self, a, b, *extra):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        fa, fb = os.path.join(d, "a.env"), os.path.join(d, "b.env")
        with open(fa, "w") as f:
            f.write(a)
        with open(fb, "w") as f:
            f.write(b)
        return subprocess.run([sys.executable, ENVC, fa, fb, *extra], capture_output=True, text=True)

    def test_same(self):
        r = self.run_e("A=1\n# c\nexport B='x y'\n", 'B="x y"\nA=1  # note\n')
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertTrue(r.stdout.startswith("SAME (2 keys)"))

    def test_flag_differs_and_value_is_not_printed(self):
        r = self.run_e("EXPO_PUBLIC_GA4=false\nTOKEN=secret-local\n", "EXPO_PUBLIC_GA4=true\nTOKEN=secret-ci\nNEW=1\n")
        self.assertEqual(r.returncode, 1)
        self.assertIn("EXPO_PUBLIC_GA4", r.stdout)
        self.assertIn("NEW: local missing", r.stdout)
        self.assertNotIn("secret", r.stdout)
        self.assertNotIn("true", r.stdout)

    def test_ignore_and_cmd_source(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        fa = os.path.join(d, "a.env")
        with open(fa, "w") as f:
            f.write("A=1\nBUILD_NUMBER=26\n")
        r = subprocess.run([sys.executable, ENVC, fa, "cmd:printf 'A=1\\nBUILD_NUMBER=27\\n'", "--ignore", "^BUILD_"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
