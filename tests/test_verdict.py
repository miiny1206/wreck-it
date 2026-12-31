"""Regression suite for verify-gate/scripts/verdict.py.

Every case here is a way the gate was once fooled or once damaged a user's tree. Each builds a tiny git repo
in a temp dir, so the suite needs only git and python3. Run: python3 -m unittest discover -s tests -v
"""
import hashlib
import json
import os
import random
import re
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
            "changes": [{"area": "Parser", "root_cause": "json.loads got an empty string", "fix": "empty input is {}",
                         "behavior_change": "no crash on empty input"}],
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
        self.shot_later()
        return q

    def shot_later(self):
        """The fixture writes its clips before `prove` runs. Dated an hour ahead they count as shot after it, so
        the suite does not fail on a slow machine; the tests about early shots set their own dates."""
        d, t = os.path.join(self.tmp, "qa", "clips"), time.time() + 3600
        for f in os.listdir(d) if os.path.isdir(d) else []:
            os.utime(os.path.join(d, f), (t, t))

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

    def test_two_sessions_on_one_sha_each_ticket_keeps_its_verdict(self):
        """A batch and a single ticket verified on the same merge commit: the later session must not hide the
        earlier one, and `shipped` must mark the session it was given, not just the newest record."""
        self.proven()
        a = self.qa_path
        self.assertEqual(self.record("merge").returncode, 0)
        self.assertEqual(self.record("ready").returncode, 0)
        b_dir = os.path.join(self.tmp, "qa2")
        shutil.copytree(os.path.join(self.tmp, "qa"), b_dir)
        b = os.path.join(b_dir, "qa.json")
        q = json.load(open(b))
        q["tickets"] = [{"id": "APP-2", "kind": "bug", "fixed": "other"}]
        for x in q["proof"]["repro"]:
            x["ticket"] = "APP-2"
        q["proof"]["techniques"][0]["tickets"] = ["APP-2"]
        q["proof"]["log"] = os.path.join(self.tmp, "qa", "proof.log")
        json.dump(q, open(b, "w"))
        for st in ("merge", "ready"):
            r = self.run_v("record", b, "--stage", st, "--verifier", "agent-fresh")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        chk = lambda *x: self.run_v("check", self.head, *x).returncode
        self.assertEqual(chk("--ticket", "APP-1"), 0, "the batch's merge PASS sits under the later session")
        self.assertEqual(chk(), 0)
        self.say("A is on testflight")
        r = self.run_v("shipped", a, "--ref", "TF 1", "--quote", "A is on testflight")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(chk("--for", "resolve", "--ticket", "APP-1"), 0, "shipped marked the wrong session")
        self.assertNotEqual(chk("--for", "resolve", "--ticket", "APP-2"), 0)
        self.assertNotEqual(chk("--for", "resolve"), 0, "without --ticket every ticket on the sha must pass")
        self.say("B is on testflight")
        self.assertEqual(self.run_v("shipped", b, "--ref", "TF 1", "--quote", "B is on testflight").returncode, 0)
        self.assertEqual(chk("--for", "resolve"), 0)
        # recording the same ready PASS again on the same sha keeps it shipped
        self.assertEqual(self.run_v("record", a, "--stage", "ready", "--verifier", "agent-fresh").returncode, 0)
        self.assertEqual(chk("--for", "resolve", "--ticket", "APP-1"), 0, "a re-record withdrew the resolve")
        # a later ISSUES for APP-1 at merge supersedes its older merge PASS
        self.proven_issue = self.run_v("record", a, "--stage", "merge", "--verifier", "agent-writer")
        self.assertNotEqual(self.proven_issue.returncode, 0)
        self.assertNotEqual(chk("--ticket", "APP-1"), 0, "an older PASS must not outlive a later ISSUES")
        self.assertEqual(chk("--ticket", "APP-2"), 0)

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

    def test_question_needs_audience(self):
        self.proven(questions=[{"q": "Should the icon be white?", "owner": "Product"}])
        self.assert_issue(self.record("ready"), "has no audience")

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


class ProofRules(Gate):
    """Proof shapes the gate once took on trust: a repro that waits a fixed time instead of driving the clock, a
    differential with nothing named to differ from, an authz matrix with one actor, a route change with no authz
    matrix at all."""

    def proven(self, test=GOOD_TEST, **over):
        self.std_repo(test)
        self.qa(**over)
        self.assertEqual(self.prove().returncode, 0, self.log())

    def status(self):
        return self.run_v("status", self.qa_path, "--stage", "merge")

    def assert_ok(self, r, needle):
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn(needle, r.stdout + r.stderr)

    def tech(self, **x):
        q = json.load(open(self.qa_path))
        q["proof"]["techniques"].append({"result": "pass", "tickets": ["APP-1"], **x})
        json.dump(q, open(self.qa_path, "w"))

    def test_fixed_sleep_in_repro_is_rejected_until_a_reason_is_given(self):
        self.proven(test="import time\ntime.sleep(0.01)\n" + GOOD_TEST)
        self.assert_issue(self.status(), "test_bug.py:2 waits a fixed time")
        q = json.load(open(self.qa_path))
        q["proof"]["sleep_allowed"] = {"test_bug.py": "waits for a real external process to flush"}
        json.dump(q, open(self.qa_path, "w"))
        self.assert_ok(self.status(), "waits a fixed time")

    def test_fake_timers_and_schedulers_are_not_sleeps(self):
        code = ("FAKE = 'jest.useFakeTimers(); setTimeout(cb, 100); jest.advanceTimersByTime(100); fc.scheduler()'\n"
                "SLEEP_MS = 5  # a constant named sleep is not a call\n"
                "YIELD = 'await asyncio.sleep(0)'\n"
                "# never time.sleep(1) here: a comment is not a call\n")
        self.proven(test=code + GOOD_TEST)
        self.assert_ok(self.status(), "waits a fixed time")

    def test_promise_timeout_and_wait_for_timeout_are_sleeps(self):
        for line in ("await new Promise(r => setTimeout(r, 500))", "await new Promise((resolve) => { setTimeout(resolve, 1)",
                     "await page.waitForTimeout(300)", "cy.wait(1000)", "time.Sleep(10 * time.Millisecond)",
                     "await new Promise<void>(r => setTimeout(r, 10))", "new Promise(function (r) { setTimeout(r, 5)",
                     "await setTimeout(50)", "<-time.After(time.Second)",
                     "await new Promise((resolve, reject) => setTimeout(resolve, ms))"):
            with self.subTest(line=line):
                self.tmp = tempfile.mkdtemp(prefix="vt-")
                self.addCleanup(shutil.rmtree, self.tmp, True)
                os.makedirs(os.path.join(self.tmp, "prove"))
                self.env["WRECKIT_PROVE_DIR"] = os.path.join(self.tmp, "prove")
                self.proven(test=f"X = {line!r}\n" + GOOD_TEST)
                self.assert_issue(self.status(), "test_bug.py:1 waits a fixed time")

    def test_differential_needs_runs_and_what_it_differs_from(self):
        self.proven()
        self.tech(name="differential", runs=2000)
        self.assert_issue(self.status(), "differential test without 'against'")
        q = json.load(open(self.qa_path))
        q["proof"]["techniques"][-1]["against"] = "build.base pricing module"
        json.dump(q, open(self.qa_path, "w"))
        self.assert_ok(self.status(), "differential")

    def test_authz_matrix_needs_two_actors_routes_from_router_and_denied_cells(self):
        self.proven()
        self.tech(name="authz", roles=["admin"])
        r = self.status()
        for needle in ("at least two actors", "needs 'routes'", "needs 'denied'", "needs 'routes_from'"):
            self.assert_issue(r, needle)
        q = json.load(open(self.qa_path))
        q["proof"]["techniques"][-1].update(roles=["anon", "tenantA"], routes=True, denied=1.5, routes_from="router")
        json.dump(q, open(self.qa_path, "w"))
        r = self.status()
        for needle in ("needs 'routes'", "needs 'denied'"):
            self.assert_issue(r, needle)
        q = json.load(open(self.qa_path))
        q["proof"]["techniques"][-1].update(roles=["anon", "tenantA", "tenantB"], routes=12, denied=24,
                                            routes_from="router.stack at the commit")
        json.dump(q, open(self.qa_path, "w"))
        self.assert_ok(self.status(), "authz")

    def test_route_change_needs_an_authz_matrix_when_authz_paths_is_set(self):
        d = os.path.join(self.home, ".config", "wreck-it")
        os.makedirs(d)
        json.dump({"authz_paths": r"(^|/)calc\.py$"}, open(os.path.join(d, "config.json"), "w"))
        self.proven()
        self.assert_issue(self.status(), "config authz_paths")
        self.tech(name="authz", tickets=[])
        self.assert_issue(self.status(), "config authz_paths")
        q = json.load(open(self.qa_path))
        q["proof"]["techniques"][-1].update(tickets=["APP-1"], roles=["anon", "tenantA"], routes=3, denied=4,
                                            routes_from="router")
        json.dump(q, open(self.qa_path, "w"))
        self.assert_ok(self.status(), "authz_paths")
        q["proof"]["techniques"].pop()
        json.dump(q, open(self.qa_path, "w"))
        q = json.load(open(self.qa_path))
        q["proof"]["authz_none"] = "the change renames a local variable in a pure helper; no route or check moved"
        json.dump(q, open(self.qa_path, "w"))
        self.assert_ok(self.status(), "authz_paths")
        json.dump({"authz_paths": r"(^|/)routes/"}, open(os.path.join(d, "config.json"), "w"))
        q["proof"].pop("authz_none")
        json.dump(q, open(self.qa_path, "w"))
        self.assert_ok(self.status(), "authz_paths")
        json.dump({"authz_paths": "(unclosed"}, open(os.path.join(d, "config.json"), "w"))
        self.assert_issue(self.status(), "authz_paths is not a valid regex")

    def test_proof_files_the_gate_can_not_read_are_named(self):
        self.proven()
        q = json.load(open(self.qa_path))
        q["proof"]["techniques"][0]["files"] = ["test_typo.py"]
        q["proof"]["cwd"] = ""
        json.dump(q, open(self.qa_path, "w"))
        self.assert_issue(self.status(), "proof file test_typo.py is not in build.commit")
        q["proof"]["techniques"][0]["files"] = "test_bug.py"
        q["proof"]["sleep_allowed"] = ["test_bug.py"]
        json.dump(q, open(self.qa_path, "w"))
        r = self.status()
        self.assert_issue(r, "must be a list of paths")
        self.assert_issue(r, "sleep_allowed must map")

    def test_only_a_go_file_importing_synctest_may_sleep(self):
        self.proven(test="# mentions testing/synctest only in a comment\nimport time\ntime.sleep(1)\n" + GOOD_TEST)
        self.assert_issue(self.status(), "test_bug.py:3 waits a fixed time")
        go = 'package p\n\nimport (\n\t"testing"\n\t"testing/synctest"\n)\n\nfunc T() { time.Sleep(time.Hour) }\n'
        write(self.repo, {"bubble_test.go": go})
        self.git("add", "-A")
        self.git("commit", "-qm", "go test")
        q = json.load(open(self.qa_path))
        q["build"]["commit"] = self.git("rev-parse", "HEAD")
        q["proof"]["sleep_allowed"] = {"test_bug.py": "checked above"}
        q["proof"]["techniques"][0]["files"] = ["bubble_test.go"]
        json.dump(q, open(self.qa_path, "w"))
        self.assertNotIn("waits a fixed time", self.status().stdout)

    def test_odd_technique_tickets_do_not_crash_the_gate(self):
        d = os.path.join(self.home, ".config", "wreck-it")
        os.makedirs(d)
        json.dump({"authz_paths": r"calc\.py$"}, open(os.path.join(d, "config.json"), "w"))
        self.proven()
        self.tech(name="authz", tickets=[["APP-1"]], roles=["a", "b"], routes=1, denied=1, routes_from="router")
        r = self.status()
        self.assertNotIn("Traceback", r.stderr)
        self.assert_issue(r, "config authz_paths")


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

    def test_fixture_path_with_a_space_is_still_a_fixture(self):
        # db2d1ce1: "__fixtures__/.../Push Notifications/X.swift" split on the space read as a native file
        self.assertEqual(self.ships({"src/__fixtures__/sdk/Push Notifications/X.swift": "x"}), "none")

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



class ReviewPack(Gate):
    """What a reviewer asked for by hand: root cause, behaviour change, risks with evidence, skipped tests."""
    RISK = {"risk": "old callers", "what": "get {}", "severity": "low", "mitigation": "same type", "evidence": "C1"}

    def status(self, stage="merge", **over):
        self.qa(**over)
        self.prove()
        return self.run_v("status", self.qa_path, "--stage", stage)

    def test_changes_are_required_at_both_stages(self):
        self.std_repo()
        self.assertEqual(self.status().returncode, 0)
        for stage in ("merge", "ready"):
            self.assert_issue(self.status(stage, changes=[]), "changes missing")
        self.assert_issue(self.status(changes__0__root_cause=" "), "'root_cause' missing")
        self.assert_issue(self.status(changes__0__behavior_change=""), "'behavior_change' missing")
        self.assert_issue(self.status(changes__0__ticket="APP-9"), "APP-1: no entry in changes covers it")

    def test_a_risk_needs_severity_mitigation_and_evidence(self):
        self.std_repo()
        r = self.status(risks=[self.RISK])
        self.assertEqual(r.returncode, 0, r.stdout)
        for k in ("severity", "mitigation", "evidence"):
            self.assert_issue(self.status(risks=[{**self.RISK, k: ""}]), k)
        self.assert_issue(self.status(risks=[{**self.RISK, "severity": "scary"}]), "severity must be")

    def test_a_skipped_test_in_a_changed_test_file_needs_a_reason(self):
        head = {"calc.py": FIXED, "test_bug.py": GOOD_TEST, "src/a.test.ts": "// it.skip('in a comment')\nit.skip('x', f)\n"}
        self.make_repo({"calc.py": BUGGY, "src/old.test.ts": "it.skip('not touched', f)\n"}, head)
        r = self.status()
        self.assert_issue(r, "src/a.test.ts has a test that does not run (line 2 it.skip)")
        self.assertNotIn("old.test.ts", r.stdout)
        r = self.status(proof__skipped_tests={"src/a.test.ts": "needs the new runner, APP-7"})
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_skip_markers(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("verdict", VERDICT)
        v = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(v)
        for x in ("it.skip('a')", "test.each([1]).skip", "describe.only('a')", "test.todo('a')", "xit('a')",
                  "@pytest.mark.skip", "@unittest.skipIf(x)", "t.Skip(\"a\")", "test.concurrent.skip('a')", "#[ignore]"):
            self.assertEqual(bool(v.SKIPPED.search(x)), x != "test.each([1]).skip", x)
        for x in ("it('skips the line', f)", "rows.skip(2)", "fit = 3", "submit('a')", "readonly.only", "list.Skip(2)",
                  "iterator.skip(1)", "outfit('a')"):
            self.assertFalse(v.SKIPPED.search(x), x)

    def test_prove_logs_the_toolchain(self):
        self.std_repo()
        self.qa()
        self.prove()
        self.assertRegex(self.log(), r"(?m)^toolchain=python3 \d+\.\d+")


REPORT = os.path.join(HERE, "..", "skills", "wreck-it", "scripts", "report.py")


class Report(Gate):
    """The ticket comment is what QA reads: short, only that ticket's items, only questions for QA."""

    def setUp(self):
        super().setUp()
        self.env["WRECKIT_KIT_URL"] = "https://kit.example"
        self.std_repo()
        self.qa(qa={"hand_tests": [], "setup": ["Use any phone", {"text": "APP-2 setup only", "ticket": "APP-2"}]},
                tickets=[{"id": "APP-1", "kind": "bug", "fixed": ["empty input no longer crashes"],
                          "not_fixed": [{"item": "old cache", "why": "separate"}]},
                         {"id": "APP-2", "kind": "task", "fixed": ["other thing"]}],
                questions=[{"q": "Which device do you test on?", "owner": "QA", "audience": "qa", "ticket": "APP-1"},
                           {"q": "Should the icon be white?", "owner": "Product", "audience": "product", "ticket": "APP-1"},
                           {"q": "APP-2 only question", "owner": "QA", "audience": "qa", "ticket": "APP-2"}],
                dependencies=[{"ticket": "APP-9", "status": "done", "for": "APP-1"}],
                risks=[{"risk": "first tap", "what": "slow", "ticket": "APP-1"}],
                proof__techniques=[{"name": "property", "runs": 200, "result": "pass", "tickets": ["APP-1"]},
                                   {"name": "fuzz", "runs": 50, "result": "pass", "tickets": ["APP-2"]}],
                proof__mutation={"score": 91, "total": 40, "killed": 37})

    def rep(self, *a):
        return subprocess.run([sys.executable, REPORT, *a], capture_output=True, text=True, env=self.env)

    def edit(self, f):
        q = json.load(open(self.qa_path))
        f(q)
        json.dump(q, open(self.qa_path, "w"))

    def comment(self, *a):
        r = self.rep("comment", self.qa_path, *a)
        self.assertEqual(r.returncode, 0, r.stderr)
        return open(r.stdout.strip()).read(), r.stderr

    def test_comment_says_ready_only_after_the_ready_gate(self):
        def verdict(*recs):
            os.makedirs(self.env["WRECKIT_VERDICTS"], exist_ok=True)
            sha = json.load(open(self.qa_path))["build"]["commit"]
            recs = [{"qa": self.qa_path, **r} for r in recs]
            json.dump({**recs[-1], "history": recs[:-1]}, open(os.path.join(self.env["WRECKIT_VERDICTS"], sha + ".json"), "w"))
        draft, ready = "**Draft, not ready for test yet.**", "**Ready for Test.**"
        self.assertIn(draft, self.comment()[0])
        verdict({"stage": "ready", "verdict": "ISSUES"}, {"stage": "merge", "verdict": "PASS"})
        self.assertIn(draft, self.comment()[0], "a merge PASS is not a ready PASS")
        verdict({"stage": "ready", "verdict": "PASS", "qa": "/another/run/qa.json"})
        self.assertIn(draft, self.comment()[0], "another run on the same commit")
        verdict({"stage": "ready", "verdict": "ISSUES"}, {"stage": "ready", "verdict": "PASS"})
        self.assertIn(ready, self.comment()[0])
        self.assertIn("**Reopened.**", self.comment("--status", "Reopened")[0])
        verdict({"stage": "ready", "verdict": "PASS", "tickets": ["APP-1"]})
        self.assertIn(ready, self.comment("--ticket", "APP-1")[0])
        self.assertIn(draft, self.comment("--ticket", "APP-2")[0], "the gate never looked at APP-2")
        verdict({"stage": "waived", "verdict": "WAIVED", "tickets": None, "qa": ""})
        self.assertIn(ready, self.comment()[0], "a waiver names no qa.json")

    def test_only_a_pass_gets_a_tick(self):
        self.edit(lambda q: q["tickets"][0].update(checklist={"a": "", "b": "not done yet", "c": "pass: C1", "d": "fail: C2"}))
        out = self.comment("--ticket", "APP-1")[0]
        self.assertIn("a: not answered; b: not answered (not done yet); c: ✅ (C1); d: not answered (fail: C2)", out)

    def test_local_build_is_named_and_mutation_said_once(self):
        def f(q):
            q["build"].update(channel="local", version="1.2.3", ref="")
            q["build"].pop("qa_build", None)
            q["proof"]["techniques"].append({"name": "mutation", "runs": 40, "result": "pass", "tickets": ["APP-1"]})
        self.edit(f)
        out = self.comment("--ticket", "APP-1")[0]
        self.assertIn(f"1.2.3 (local commit {json.load(open(self.qa_path))['build']['commit'][:10]})", out)
        self.assertEqual(out.count("mutation test"), 1, out)
        self.assertIn("mutation test (37 of 40 mutants killed)", out)
        self.edit(lambda q: q["proof"]["techniques"][-1].update(target="the parser's branches", found="a missing test, added"))
        page = os.path.join(self.tmp, "r.html")
        self.assertEqual(self.rep("html", self.qa_path, "--out", page).returncode, 0)
        out = open(page).read()
        self.assertEqual(out.count('<x-text type="strong">Mutation test</x-text>'), 1)
        for kept in ("the parser", "a missing test, added", "37 killed, 3 left"):
            self.assertIn(kept, out)

    def test_comment_is_lean_and_per_ticket(self):
        self.edit(lambda q: q.update(report_url="https://r.example/x"))
        out, _ = self.comment("--ticket", "APP-1")
        self.assertIn("Fixed: empty input no longer crashes.", out)
        self.assertIn("**Proof:** 1 repro test, property-based test (200 random inputs), mutation test (37 of 40 mutants killed).", out)
        self.assertIn('href="https://r.example/x"', out)
        self.assertIn("| What to do | Watch the videos. Nothing to test by hand |", out)
        self.assertIn("| Question for you | Which device do you test on? |", out)
        self.assertIn("| Before you start | Use any phone |", out)
        self.assertIn("| first tap | Not rated | slow | Nothing yet |", out, "the risk is on the ticket")
        for gone in ("Should the icon be white?", "APP-2 only question", "fuzz", "APP-9", "old cache", "APP-2 setup only"):
            self.assertNotIn(gone, out, gone + " belongs on the report page or another ticket")

    def test_comment_starts_with_the_story_then_before_and_after(self):
        def f(q):
            q["tickets"][0].update(story="As a shopper, I want to send an empty form, so that I can start over.",
                                   summary="An empty form works.", mr="https://g.example/1", other_apps="none: this app only",
                                   user_sees=[{"where": "Form", "before": "The app closes", "after": "The form stays open"}])
            q["cases"][0]["ticket"] = "APP-1"
            q["not_checked"] = [{"what": "real iPhone", "who": "Ann", "why": "none here"}]
            q["risks"] = [{"risk": "small", "severity": "low", "what": "w", "mitigation": "m"},
                          {"risk": "big", "severity": "high", "what": "w", "mitigation": "m"}]
        self.edit(f)
        out, hints = self.comment("--ticket", "APP-1")
        at = [out.index(x) for x in ("**Draft, not ready for test yet.** An empty form works.", "_As a shopper", "| Form | The app closes | The form stays open |",
                                     "| For QA |", "| Case |", "| big | High |", "| small | Low |", "**Cause:** json.loads got an empty string.",
                                     "[Merge request](https://g.example/1)", "**Proof:**")]
        self.assertEqual(at, sorted(at), "the order a reader asks in")
        self.assertIn("| Not checked | real iPhone (Ann does it: none here) |", out)
        self.assertIn("| Other apps | none: this app only |", out)
        for l in [l for l in out.splitlines() if l.startswith("|") and not l.startswith("|---")]:
            self.assertFalse([c for c in l.strip("|").split("|") if c.strip() in ("", "-", "—")], "an empty cell: " + l)
        self.assertEqual(hints, "")

    def test_comment_says_what_to_rewrite(self):
        self.edit(lambda q: q["tickets"][0].update(summary="A robust fix of parseInput " + "word " * 45))
        _, hints = self.comment("--ticket", "APP-1")
        for x in ('"robust" says nothing', '"parseInput" is a code word', "at most 40"):
            self.assertIn(x, hints)
        self.edit(lambda q: q["tickets"][0].update(summary="The list stays on iPhone and iOS."))
        self.assertEqual(self.comment("--ticket", "APP-1")[1], "")

    def test_mr_description_has_the_four_parts_for_one_ticket(self):
        q = json.load(open(self.qa_path))
        q.update(report_url="https://r.example/x", rollout={"target": "main", "plan": "int first"},
                 risks=[{"risk": "a|b", "what": "slow", "severity": "low", "mitigation": "m", "evidence": "C1",
                         "ticket": "APP-1"}, {"risk": "only two", "ticket": "APP-2"}],
                 changes=[{"area": "Parser", "ticket": "APP-1", "root_cause": "rc", "fix": "fx", "behavior_change": "bc"},
                          {"area": "Other", "ticket": "APP-2", "root_cause": "r2", "fix": "f2", "behavior_change": "b2"}])
        q["cases"][0]["ticket"] = "APP-1"
        json.dump(q, open(self.qa_path, "w"))
        self.prove()
        r = self.rep("mr", self.qa_path, "--ticket", "APP-1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.strip().endswith("mr-APP-1.md"))
        out = open(r.stdout.strip()).read()
        heads = [l for l in out.splitlines() if l.startswith("## ")]
        self.assertEqual(heads, ["## 1. What changed", "## 2. How it was tested", "## 3. Risks", "## 4. Report and rollout"])
        for x in ("**Root cause:** rc", "**What a user notices:** bc", "exit 0", "python3 test_bug.py", "base fail, fix pass",
                  "| a\\|b | low | slow | m | C1 |", "https://r.example/x", "Target branch: main", "Plan: int first",
                  "| S1 |"):
            self.assertIn(x, out)
        self.assertRegex(out, r"\*\*Toolchain:\*\* python3 \d")
        for gone in ("r2", "only two", "fuzz", "APP-2"):
            self.assertNotIn(gone, out)
        self.assertNotEqual(self.rep("mr", self.qa_path, "--ticket", "APP-404").returncode, 0)

    def test_mr_says_what_is_not_stated(self):
        q = json.load(open(self.qa_path))
        del q["changes"]
        json.dump(q, open(self.qa_path, "w"))
        out = open(self.rep("mr", self.qa_path).stdout.strip()).read()
        for x in ("Not stated.", "no recorded run", "**Report:** not published", "Rollout: not stated"):
            self.assertIn(x, out)

    def test_summary_and_stills(self):
        q = json.load(open(self.qa_path))
        q["tickets"][0]["summary"] = "Empty input works again."
        q["cases"][0]["stills"] = [{"src": "/api/v3/attachments/1/content", "caption": "zoom"}]
        q["cases"][0]["watch_note"] = "the driver relaunched the app"
        q["cases"][0]["ticket"] = "APP-1"
        json.dump(q, open(self.qa_path, "w"))
        out = open(self.rep("comment", self.qa_path, "--ticket", "APP-1").stdout.strip()).read()
        self.assertIn("**Draft, not ready for test yet.** Empty input works again.", out)
        self.assertNotIn("Fixed: empty input", out)
        row = [l for l in out.splitlines() if l.startswith("| C1 |")]
        self.assertEqual(len(row), 1, "one row per case")
        self.assertIn('href="/api/v3/attachments/1/content" target="_blank" rel="noopener">close-up: zoom</a>', row[0])
        self.assertIn("(note: the driver relaunched the app)", row[0])

    def test_plain_text_for_qa_and_machine_cases_out_of_the_table(self):
        q = json.load(open(self.qa_path))
        q["report_url"] = "https://r.example/x"
        q["cases"][0].update(ticket="APP-1", qa_text="Open the app and type nothing", shows="POST /x with body {}")
        q["cases"].append({"id": "M1", "ticket": "APP-1", "kind": "Machine", "shows": "fuzz the parser", "result": "Pass"})
        json.dump(q, open(self.qa_path, "w"))
        out = open(self.rep("comment", self.qa_path, "--ticket", "APP-1").stdout.strip()).read()
        self.assertIn("Open the app and type nothing", out)
        self.assertNotIn("POST /x", out)
        self.assertNotIn("| M1 |", out)
        self.assertIn("1 more case (regression, smoke, automated): 1 passed, in the report.", out)

    def test_without_a_report_page_nothing_is_lost(self):
        out = open(self.rep("comment", self.qa_path, "--ticket", "APP-1").stdout.strip()).read()
        for kept in ("Should the icon be white?", "APP-9", "first tap", "old cache"):
            self.assertIn(kept, out, kept + " has no report page to live on")
        self.assertNotIn("APP-2 only question", out)

    def page(self, *a):
        out = os.path.join(self.tmp, "r.html")
        r = self.rep("html", self.qa_path, "--out", out, *a)
        self.assertEqual(r.returncode, 0, r.stderr)
        return open(out).read()

    def test_html_renders_per_ticket(self):
        page = self.page("--ticket", "APP-1")
        self.assertIn("Should the icon be white?", page)
        self.assertIn("Property-based test", page)
        self.assertNotIn("Fuzz test", page, "the technique of another ticket")

    def test_report_opens_on_the_numbers_and_names_every_technique(self):
        names = {"property": "Property-based test", "fuzz": "Fuzz test", "model": "Model-based test", "simulation": "Deterministic simulation",
                 "metamorphic": "Metamorphic test", "golden": "Golden master test", "contract": "Contract test",
                 "differential": "Differential test", "authz": "Access matrix test"}
        self.edit(lambda q: (q["proof"].update(suites="app 412/412", techniques=[
            {"name": n, "target": "t", "runs": 1000 + i, "result": "pass", "found": "a freeze" if n == "fuzz" else ""}
            for i, n in enumerate(names)] + [{"name": "fuzz", "target": "u", "runs": 500, "result": "pass"}])))
        self.prove()
        page = self.page()
        tabs = re.findall(r'<x-tab heading="([^"]+)">', page)
        self.assertEqual(tabs, ["Overview", "Screens", "Tests", "Risks", "For QA", "Changes"])
        first, tests = page[page.index('heading="Overview"'):page.index('heading="Screens"')], page[page.index('heading="Tests"'):page.index('heading="Risks"')]
        self.assertLess(first.index("<x-kpi "), first.index("<x-table"), "the numbers come first")
        for n in names.values():
            self.assertIn(f'<x-kpi heading="{n}"', first)
            self.assertIn(n, tests)
        self.assertIn('<x-kpi heading="Fuzz test" value="1,501">inputs in 2 tests', first)
        self.assertIn('<x-kpi heading="Mutants killed" value="37/40">', first)
        self.assertIn('<x-kpi heading="Repro tests" value="1">red before the fix, green after', first)
        self.assertIn('value="412/412"', first)
        self.assertIn("a freeze", tests)

    def test_report_claims_nothing_that_did_not_run(self):
        self.edit(lambda q: (q["proof"].update(mutation=None, techniques=[]), q["cases"][0].update(result="BLOCKED: no test order")))
        page = self.page()
        self.assertNotIn("Mutants killed", page)
        self.assertIn('<x-kpi heading="Repro tests" value="0/1">', page, "prove has not run")
        over = page[page.index('heading="Overview"'):page.index('heading="Screens"')]
        self.assertIn("Blocked", over)
        self.assertIn("no test order", over, "a case that did not pass is on the first tab")
        self.assertIn("1 of 2 cases pass", page)


LEVELS = {
    "diff_needs": "large",
    "large_paths": r"(^|/)native_bits/",
    "levels": {
        "fast": {"rank": -1, "label": "Fast", "platforms": 0, "machine_only": True, "fresh_verifier": False,
                 "video": False, "figma": False, "checklist": []},
        "small": {"rank": 0, "label": "Small", "platforms": 1, "fresh_verifier": False, "video": False, "figma": True,
                  "checklist": []},
        "medium": {"rank": 1, "label": "Medium", "checklist": ["keyboard", "account"]},
        "large": {"rank": 2, "label": "Large", "checklist": "all"},
    },
    "items": {"keyboard": "Keyboard", "account": "Guest / login / logout", "push": "Push fg/bg/killed"},
}


class TeamRules(Gate):
    """config.json rules from the 08/12 dev + QA meeting: a screenshot grid is the default evidence, a video
    only for an interaction and at most N seconds, check levels with a checklist, at most N tickets waiting for
    QA, a JS fix reaches QA as an OTA before the evidence is shot on it, the runtime fingerprint decides OTA
    or binary."""

    def setUp(self):
        super().setUp()
        self.cfg = {"evidence": "grid"}

    def config(self, **kw):
        self.cfg.update(kw)
        d = os.path.join(self.home, ".config", "wreck-it")
        os.makedirs(d, exist_ok=True)
        json.dump(LEVELS, open(os.path.join(d, "levels.json"), "w"))
        json.dump(self.cfg, open(os.path.join(d, "config.json"), "w"))

    def grid(self, name, sha=None, result="Pass", platforms=("ios", "android"), build=None, first_shot=None):
        """A record shaped like grid.py's: the same fields inside the page and beside it."""
        d = os.path.join(self.tmp, "qa", "grids")
        os.makedirs(d, exist_ok=True)
        page = os.path.join(d, name + ".html")
        rec = {"case": name, "build": build or f"OTA upd-1, commit {(sha or self.head)[:7]}", "result": result,
               "rows": ["NL", "BE"], "devices": ["Pixel", "iPhone SE"], "platforms": list(platforms), "shots": 4,
               "first_shot": first_shot or time.time() + 3600, "failed": 0}
        open(page, "w").write(f'<html>grid {name}<script type="application/json" id="grid-record">{json.dumps(rec)}</script></html>')
        rec.update({"composed": time.time(), "page": name + ".html",
                    "sha256": hashlib.sha256(open(page, "rb").read()).hexdigest()})
        json.dump(rec, open(os.path.join(d, name + ".json"), "w"))
        return "grids/" + name + ".json"

    def cases(self, c1=None, s1=None, **c1_extra):
        """Both cases as grids; qa() would otherwise bring back its default cases with clips."""
        return [{"id": "C1", "kind": "Repro", "shows": "empty input", "expected": "no crash", "result": "pass",
                 "grid": self.grid("C1") if c1 is None else c1, **c1_extra},
                {"id": "S1", "kind": "Smoke", "shows": "main journey", "expected": "works", "result": "pass",
                 "grid": self.grid("S1") if s1 is None else s1}]

    def grid_qa(self, **over):
        self.std_repo()
        self.over = over
        self.qa(cases=self.cases(), **over)
        self.assertEqual(self.prove().returncode, 0, self.log())

    def requa(self, **kw):
        self.qa(**{**self.over, **kw})

    def record(self, stage="ready"):
        return self.run_v("record", self.qa_path, "--stage", stage, "--verifier", "agent-fresh")

    def ok(self, r):
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    # ---- evidence
    def test_grid_is_evidence_for_both_platforms(self):
        self.config()
        self.grid_qa()
        self.ok(self.record("merge"))
        self.ok(self.record("ready"))

    def test_grid_page_edited_after_compose(self):
        self.config()
        self.grid_qa()
        with open(os.path.join(self.tmp, "qa", "grids", "C1.html"), "a") as f:
            f.write("x")
        self.assert_issue(self.record("merge"), "grid page changed after grid.py made it")

    def test_grid_of_another_commit(self):
        self.config()
        self.grid_qa()
        self.requa(cases=self.cases(c1=self.grid("C1", sha="abcdef1234567")))
        self.assert_issue(self.record("merge"), "does not name commit")

    def test_grid_on_one_platform_needs_a_note(self):
        self.config()
        self.grid_qa()
        self.requa(cases=self.cases(c1=self.grid("C1", platforms=("android",)), s1=self.grid("S1", platforms=("android",))))
        self.assert_issue(self.record("ready"), "nothing shown on ios")

    def test_grid_with_shots_from_before_the_commit(self):
        """Shot on the old build, composed again after the commit: the page is new, the shots are not."""
        self.config()
        self.grid_qa()
        self.requa(cases=self.cases(c1=self.grid("C1", first_shot=1000.0)))
        self.assert_issue(self.record("merge"), "screenshots taken before the commit")

    def test_shots_may_be_older_than_the_proof_of_the_same_commit(self):
        """Proof and shots run side by side: what counts is the commit, not which of the two ended first."""
        self.config()
        self.grid_qa()
        log = os.path.join(self.tmp, "qa", "proof.log")
        body = open(log).read()
        self.assertRegex(body, r"(?m)^proved_at=\d+$")
        open(log, "w").write(re.sub(r"(?m)^proved_at=\d+$", f"proved_at={int(time.time()) + 7200}", body))
        self.ok(self.record("merge"))

    def test_what_the_comment_must_say_can_depend_on_the_level(self):
        self.config(comment_requires={"small": ["mr"], "*": ["story"]})
        self.grid_qa()
        out = self.record("ready").stdout
        self.assertIn("tickets[].story", out)
        self.assertNotIn("tickets[].mr", out)

    def test_before_shot_on_base_is_kept_and_must_exist(self):
        """The before is shot while reproducing, long before prove: it is not refused for its age."""
        self.config()
        self.grid_qa()
        b = os.path.join(self.tmp, "qa", "grids", "C1-before.png")
        open(b, "wb").write(b"png")
        os.utime(b, (1000, 1000))
        self.requa(cases=self.cases(before="grids/C1-before.png"))
        self.ok(self.record("merge"))
        self.requa(cases=self.cases(before="grids/missing.png"))
        self.assert_issue(self.record("merge"), "before grids/missing.png does not exist")

    def test_grid_record_edited_beside_the_page(self):
        self.config()
        self.grid_qa()
        self.requa(cases=self.cases(c1=self.grid("C1", platforms=("android",))))
        f = os.path.join(self.tmp, "qa", "grids", "C1.json")
        rec = json.load(open(f))
        rec["platforms"] = ["android", "ios"]
        json.dump(rec, open(f, "w"))
        self.assert_issue(self.record("merge"), "grid record field 'platforms' differs from the page")

    def test_ota_ref_in_evidence_only_with_ota_first(self):
        """Without ota_first an OTA ticket's evidence names the commit, as before the team rules."""
        self.config()
        self.grid_qa(build__ships="ota", build__channel="ota", build__ref="upd-9")
        self.assertNotIn("does not name the OTA", self.record("merge").stdout)

    def test_case_without_any_evidence(self):
        self.config()
        self.grid_qa()
        self.requa(cases=self.cases(c1=""))
        self.assert_issue(self.record("merge"), "C1: no evidence")

    def test_video_needs_a_reason_in_grid_mode(self):
        self.config()
        self.grid_qa()
        self.requa(cases=self.cases(ios=self.clip("c1-ios")))
        self.assert_issue(self.record("merge"), "a video needs video_reason")
        self.requa(cases=self.cases(ios=self.clip("c1-ios"), video_reason="the bug is in the swipe"))
        self.ok(self.record("merge"))

    def test_video_longer_than_the_cap(self):
        self.config(video_max_seconds=30)
        self.grid_qa()
        p = self.clip("long")
        meta = os.path.join(self.tmp, "qa", "clips", "long.json")
        m = json.load(open(meta))
        m["seconds"] = 45
        json.dump(m, open(meta, "w"))
        self.requa(cases=self.cases(ios=p, video_reason="swipe"))
        self.assert_issue(self.record("merge"), "video is 45s, at most 30s")

    # ---- levels and checklist
    def levels_cfg(self):
        self.config(levels="levels.json")

    def test_level_is_required(self):
        self.levels_cfg()
        self.grid_qa()
        self.assert_issue(self.record(), "level missing or unknown")

    def test_medium_with_its_checklist_passes(self):
        self.levels_cfg()
        self.grid_qa(tickets=[{"id": "APP-1", "kind": "bug", "fixed": ["x"], "level": "medium",
                               "checklist": {"keyboard": "pass: C1", "account": "n/a: no account data on this screen"}}])
        self.ok(self.record())

    def test_checklist_answers_are_checked(self):
        self.levels_cfg()
        self.grid_qa(tickets=[{"id": "APP-1", "kind": "bug", "fixed": ["x"], "level": "medium",
                               "checklist": {"keyboard": "pass", "account": "n/a", "wifi": "pass: C1"}}])
        r = self.record()
        self.assert_issue(r, "says pass but names no case")
        self.assertIn("checklist 'account' is 'n/a'", r.stdout)
        self.assertIn("checklist item 'wifi' is not one of", r.stdout)

    def test_by_hand_item_names_a_hand_test(self):
        """QA checks the real phone by hand; a grid from emulators does not answer it."""
        d = os.path.join(self.home, ".config", "wreck-it")
        self.levels_cfg()
        json.dump({**LEVELS, "by_hand": ["keyboard"]}, open(os.path.join(d, "levels.json"), "w"))
        t = [{"id": "APP-1", "kind": "bug", "fixed": ["x"], "level": "medium",
              "checklist": {"keyboard": "pass: C1", "account": "n/a: none"}}]
        self.grid_qa(tickets=t)
        self.assert_issue(self.record(), "checklist 'keyboard' is checked by hand")
        self.requa(cases=self.cases(), tickets=[{**t[0], "checklist": {"keyboard": "pass: H1", "account": "n/a: none"}}],
                   qa__hand_tests=[{"id": "H1", "device": "iPhone 15", "steps": "s", "expected": "e", "why": "real phone"}])
        self.assertNotIn("checked by hand", self.record().stdout)
        for answer, says in (("hand: H1", ""), ("hand: H9", "says hand but names no hand test"),
                             ("n/a: not done yet, a person does it in H1", "says n/a, but a person still has to do it"),
                             ("n/a: a person does it in H1.", "says n/a, but a person still has to do it"),
                             ("hand: H1/H2", ""), ("hand: H10", "says hand but names no hand test")):
            self.requa(cases=self.cases(), tickets=[{**t[0], "checklist": {"keyboard": answer, "account": "n/a: none"}}],
                       qa__hand_tests=[{"id": "H1", "device": "iPhone 15", "steps": "s", "expected": "e", "why": "real phone"}])
            out = self.record().stdout
            self.assertIn(says, out) if says else self.assertNotIn("checklist 'keyboard'", out)

    def test_large_needs_every_item(self):
        self.levels_cfg()
        self.grid_qa(tickets=[{"id": "APP-1", "kind": "bug", "fixed": ["x"], "level": "large",
                               "checklist": {"keyboard": "pass: C1", "account": "pass: S1"}}])
        self.assert_issue(self.record(), "checklist 'push' (Push fg/bg/killed) missing")

    def test_small_takes_no_video_and_needs_the_design(self):
        self.levels_cfg()
        self.grid_qa(tickets=[{"id": "APP-1", "kind": "bug", "fixed": ["x"], "level": "small"}])
        self.requa(cases=self.cases(ios=self.clip("c1-ios"), video_reason="swipe"))
        r = self.record()
        self.assert_issue(r, "level small takes no video")
        self.assertIn("tickets[].figma", r.stdout)

    def test_small_on_one_platform_with_figma_passes(self):
        self.levels_cfg()
        t = [{"id": "APP-1", "kind": "bug", "fixed": ["x"], "level": "small", "figma": "https://figma.com/x?node-id=1"}]
        self.grid_qa(tickets=t)
        self.requa(cases=self.cases(c1=self.grid("C1", platforms=("ios",)), s1=self.grid("S1", platforms=("ios",))))
        self.ok(self.record())

    def test_level_with_an_unreadable_diff_is_not_a_pass(self):
        self.levels_cfg()
        t = [{"id": "APP-1", "kind": "bug", "fixed": ["x"], "level": "small", "figma": "none: no design"}]
        self.grid_qa(tickets=t)
        self.requa(tickets=t, build__base="0000000000000000000000000000000000000000")
        self.assert_issue(self.record(), "cannot read the diff")

    def test_batch_case_names_its_ticket(self):
        self.levels_cfg()
        t = [{"id": "APP-1", "kind": "task", "fixed": ["x"], "level": "small", "figma": "none: n"},
             {"id": "APP-2", "kind": "task", "fixed": ["y"], "level": "small", "figma": "none: n"}]
        self.grid_qa(tickets=t)
        self.assert_issue(self.record(), "C1: in a batch each case names its ticket")

    def test_level_lower_than_the_diff_needs(self):
        self.levels_cfg()
        self.make_repo({"calc.py": BUGGY}, {"calc.py": FIXED, "test_bug.py": GOOD_TEST, "native_bits/x.js": "1"})
        t = [{"id": "APP-1", "kind": "bug", "fixed": ["x"], "level": "medium",
              "checklist": {"keyboard": "pass: C1", "account": "pass: C1"}}]
        self.qa(tickets=t, cases=[{"id": "C1", "kind": "Repro", "shows": "s", "expected": "e", "result": "pass", "grid": self.grid("C1")},
                                  {"id": "S1", "kind": "Smoke", "shows": "s", "expected": "e", "result": "pass", "grid": self.grid("S1")}])
        self.assertEqual(self.prove().returncode, 0, self.log())
        self.assert_issue(self.record(), "that needs level large")

    # ---- tickets waiting for QA
    def counter(self, body, code=0):
        f = os.path.join(self.tmp, "count.sh")
        open(f, "w").write(f"#!/bin/sh\nprintf '{body}'\nexit {code}\n")
        os.chmod(f, 0o755)
        return f

    def test_ready_limit(self):
        self.config(ready_limit={"max": 3, "cmd": self.counter("APP-2\\nAPP-3\\nAPP-4\\n")})
        self.grid_qa()
        self.assert_issue(self.record(), "Ready for Test in APP would hold 4 tickets, at most 3")
        self.config(ready_limit={"max": 3, "cmd": self.counter("MD-1\\nAPP-1\\n")})
        self.ok(self.record())

    def test_ready_limit_is_per_project(self):
        self.config(ready_limit={"max": 3, "cmd": self.counter("MD-1\\nMD-2\\nMD-3\\nKS-1\\n")})
        self.grid_qa()
        self.ok(self.record())
        self.requa(tickets=[{"id": "MD-9", "kind": "bug", "fixed": ["x"]}])
        self.assert_issue(self.record(), "Ready for Test in MD would hold 4 tickets")

    def test_ready_limit_unknown_is_not_a_pass(self):
        self.config(ready_limit={"max": 3, "cmd": self.counter("", code=3)})
        self.grid_qa()
        self.assert_issue(self.record(), "cannot tell how many tickets wait for QA")

    # ---- OTA first
    def manifest_server(self, update_id):
        import http.server
        import threading
        body = json.dumps({"id": update_id, "runtimeVersion": "1.0", "extra": {"expoClient": {"extra": {"k": "v"}}}}).encode()

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        return f"http://127.0.0.1:{srv.server_port}/manifest"

    def test_ota_first_shipped_before_ready_then_resolve(self):
        self.config(ota_first=True)
        self.grid_qa(build__ships="ota", build__channel="ota", build__ref="upd-1")
        self.assert_issue(self.record(), "ota_first: no `verdict.py shipped")
        url = self.manifest_server("upd-1")
        r = self.run_v("shipped", self.qa_path, "--", "ota", "--url", url, "--runtime", "1.0", "--platform", "ios")
        self.ok(r)
        self.ok(self.record("merge"))
        self.ok(self.record("ready"))
        self.assertEqual(self.run_v("check", self.head, "--for", "resolve").returncode, 0,
                         "the OTA was out before the ready PASS: the ticket can move at once")

    def test_ota_first_other_update_on_the_channel(self):
        self.config(ota_first=True)
        self.grid_qa(build__ships="ota", build__channel="ota", build__ref="upd-1")
        url = self.manifest_server("upd-2")
        r = self.run_v("shipped", self.qa_path, "--", "ota", "--url", url, "--runtime", "1.0", "--platform", "ios")
        self.assert_issue(r, "the evidence was shot on another update")

    def test_ota_first_evidence_names_the_update(self):
        self.config(ota_first=True)
        self.grid_qa(build__ships="ota", build__channel="ota", build__ref="upd-9")
        self.assert_issue(self.record("merge"), "does not name the OTA upd-9")

    def test_ota_first_evidence_may_name_the_update_by_its_prefix(self):
        self.config(ota_first=True)
        self.grid_qa(build__ships="ota", build__channel="ota", build__ref="1a2b3c4d-0000-4000-8000-000000000000")
        self.requa(cases=self.cases(c1=self.grid("C1", build=f"OTA 1a2b3c, commit {self.head[:7]}"),
                                    s1=self.grid("S1", build=f"OTA 1a2b3c, commit {self.head[:7]}")))
        self.assertNotIn("does not name the OTA", self.record("merge").stdout)

    def test_ota_first_group_with_one_update_per_platform(self):
        """An OTA group publishes one update per platform: build.ref names each, shipped checks the platform's."""
        self.config(ota_first=True)
        refs = {"ios": "aaaaaaaa-1111-4000-8000-000000000001", "android": "bbbbbbbb-2222-4000-8000-000000000002"}
        self.grid_qa(build__ships="ota", build__channel="ota", build__ref=refs)
        for plat, upd in refs.items():
            url = self.manifest_server(upd)
            self.ok(self.run_v("shipped", self.qa_path, "--", "ota", "--url", url, "--runtime", "1.0", "--platform", plat))
        url = self.manifest_server(refs["ios"])
        r = self.run_v("shipped", self.qa_path, "--", "ota", "--url", url, "--runtime", "1.0", "--platform", "android")
        self.assert_issue(r, "the evidence was shot on another update")

    def test_ota_first_group_ref_without_the_platform(self):
        self.config(ota_first=True)
        self.grid_qa(build__ships="ota", build__channel="ota", build__ref={"ios": "aaaaaaaa-1111-4000-8000-000000000001"})
        url = self.manifest_server("cccccccc-3333-4000-8000-000000000003")
        r = self.run_v("shipped", self.qa_path, "--", "ota", "--url", url, "--runtime", "1.0", "--platform", "android")
        self.assert_issue(r, "build.ref names no update for platform android")

    def test_ota_first_evidence_names_every_update_of_the_group(self):
        self.config(ota_first=True)
        refs = {"ios": "aaaaaaaa-1111-4000-8000-000000000001", "android": "bbbbbbbb-2222-4000-8000-000000000002"}
        self.grid_qa(build__ships="ota", build__channel="ota", build__ref=refs)
        self.requa(cases=self.cases(c1=self.grid("C1", build=f"OTA aaaaaa, commit {self.head[:7]}"),
                                    s1=self.grid("S1", build=f"OTA aaaaaa, commit {self.head[:7]}")))
        self.assert_issue(self.record("merge"), "does not name the OTA bbbbbbbb-2222")
        self.requa(cases=self.cases(c1=self.grid("C1", build=f"OTA ios aaaaaa android bbbbbb, commit {self.head[:7]}"),
                                    s1=self.grid("S1", build=f"OTA ios aaaaaa android bbbbbb, commit {self.head[:7]}")))
        self.assertNotIn("does not name the OTA", self.record("merge").stdout)

    def test_ota_first_case_the_ota_does_not_reach_names_only_the_commit(self):
        """A regression case on another app that gets no OTA: its evidence names the commit, not an update id."""
        self.config(ota_first=True)
        self.grid_qa(build__ships="ota", build__channel="ota", build__ref="upd-9")
        local = self.grid("C1", build=f"other app, local release, commit {self.head[:7]}")
        self.requa(cases=self.cases(c1=local, s1=self.grid("S1", build=f"OTA upd-9, commit {self.head[:7]}")))
        self.assert_issue(self.record("merge"), "C1: the grid's --build")
        self.requa(cases=self.cases(c1=local, s1=self.grid("S1", build=f"OTA upd-9, commit {self.head[:7]}"),
                                    no_ota="the other app gets no OTA in this change"))
        self.assertNotIn("does not name the OTA", self.record("merge").stdout)

    def test_side_defect_fixed_in_its_own_commit_needs_no_ticket(self):
        self.config()
        self.grid_qa()
        self.requa(cases=self.cases(), side_defects=[{"what": "typecheck fails on base", "ticket": "", "pre_existing": True}])
        self.assert_issue(self.record("ready"), "has no ticket id and no fixed_in commit")
        self.requa(cases=self.cases(),
                   side_defects=[{"what": "typecheck fails on base", "fixed_in": "4f8dcfd2b", "pre_existing": True}])
        self.assertNotIn("side defect", self.record("ready").stdout)

    def test_grid_of_another_case(self):
        self.config()
        self.grid_qa()
        self.requa(cases=self.cases(c1=self.grid("S1")))
        self.assert_issue(self.record("merge"), "is the grid of S1")

    def test_ota_first_needs_channel_ota(self):
        self.config(ota_first=True)
        self.grid_qa(build__ships="ota")
        self.assert_issue(self.record(), "ota_first: a JS fix reaches QA as an OTA")

    # ---- fingerprint
    def fp_repo(self, head_fp, install="touch installed.txt"):
        pkg = '{"dependencies": {"react-native": "1", "expo": "1", "expo-updates": "1"}}'
        self.make_repo({"package.json": pkg, "fp.txt": "aaa\n", "calc.py": BUGGY},
                       {"package.json": pkg.replace('"1"}', '"2"}'), "fp.txt": head_fp, "calc.py": FIXED, "test_bug.py": GOOD_TEST})
        fp = {"cmd": "cat fp.txt", "platforms": ["ios"]}
        self.config(fingerprint={**fp, "install": install} if install else fp)
        self.qa(build__ships="ota")

    def test_fingerprint_unchanged_lets_a_dependency_bump_go_as_ota(self):
        self.fp_repo("aaa\n")
        r = self.run_v("ships", self.qa_path, "--write")
        self.ok(r)
        self.assertTrue(r.stdout.startswith("ota"), r.stdout)
        fp = json.load(open(self.qa_path))["build"]["fingerprint"]
        self.assertEqual(fp["ios"], {"base": "aaa", "head": "aaa"})
        self.assertTrue(fp["deps_installed"])
        self.assertEqual(fp["commits"], f"{self.base}..{self.head}")
        self.assertEqual(self.prove().returncode, 0, self.log())
        r = self.record()
        self.assertNotIn("diff needs a binary", r.stdout)
        self.assertNotIn("fingerprint", r.stdout)

    def test_unchanged_fingerprint_without_install_does_not_clear_a_dependency(self):
        """Both worktrees get the current checkout's node_modules, so a native SDK bump hashes the same."""
        self.fp_repo("aaa\n", install=None)
        r = self.run_v("ships", self.qa_path, "--write")
        self.assertTrue(r.stdout.startswith("binary"), r.stdout)
        self.assertEqual(self.prove().returncode, 0, self.log())
        self.assert_issue(self.record(), "set fingerprint.install")

    def test_fingerprint_of_another_commit(self):
        self.fp_repo("aaa\n")
        self.ok(self.run_v("ships", self.qa_path, "--write"))
        raw = json.load(open(self.qa_path))
        raw["build"]["fingerprint"]["commits"] = f"{self.base}..{self.base}"
        json.dump(raw, open(self.qa_path, "w"))
        self.assertEqual(self.prove().returncode, 0, self.log())
        self.assert_issue(self.record(), "build.fingerprint was taken on another base or commit")

    def test_unchanged_fingerprint_does_not_clear_a_native_file(self):
        """db2d1ce1 patched ExponeaSDK at pod install through a config plugin; better-update's fingerprint did
        not change. A native file in the diff stays a binary."""
        pkg = '{"dependencies": {"react-native": "1", "expo": "1", "expo-updates": "1"}}'
        self.make_repo({"package.json": pkg, "fp.txt": "aaa\n", "calc.py": BUGGY},
                       {"plugins/withX.js": "x", "fp.txt": "aaa\n", "calc.py": FIXED, "test_bug.py": GOOD_TEST})
        self.config(fingerprint={"cmd": "cat fp.txt", "platforms": ["ios"]})
        self.qa(build__ships="ota")
        r = self.run_v("ships", self.qa_path, "--write")
        self.assertTrue(r.stdout.startswith("binary"), r.stdout)
        self.assertEqual(self.prove().returncode, 0, self.log())
        self.assert_issue(self.record(), "an unchanged fingerprint does not cover plugin or patch files")

    def test_fingerprint_changed_means_binary(self):
        self.fp_repo("bbb\n")
        r = self.run_v("ships", self.qa_path, "--write")
        self.assertTrue(r.stdout.startswith("binary"), r.stdout)
        self.assertEqual(self.prove().returncode, 0, self.log())
        self.assert_issue(self.record(), "runtime fingerprint changed on ios")

    def test_ota_without_fingerprint_when_configured(self):
        self.fp_repo("aaa\n")
        self.assertEqual(self.prove().returncode, 0, self.log())
        self.assert_issue(self.record(), "build.fingerprint missing")

    def test_machine_only_fast_level_passes_without_device_evidence_or_smoke(self):
        self.levels_cfg()
        self.std_repo()
        t = [{"id": "APP-1", "kind": "bug", "fixed": ["empty input handled"], "level": "fast"}]
        m = [{"id": "M1", "kind": "Machine", "shows": "empty input repro", "expected": "returns {}",
              "result": "pass", "covered_by": "python3 test_bug.py"}]
        self.qa(tickets=t, cases=m, build__ships="none")
        self.assertEqual(self.prove().returncode, 0, self.log())
        # Writer can record fast level directly (fresh_verifier=False), and ready PASS settles merge too
        r = self.run_v("record", self.qa_path, "--stage", "ready", "--verifier", "agent-writer")
        self.ok(r)
        self.assertEqual(self.run_v("check", self.head, "--for", "merge").returncode, 0)

    def test_machine_only_fast_level_rejected_on_sensitive_diff_even_at_merge(self):
        self.levels_cfg()
        self.make_repo({"calc.py": BUGGY}, {"calc.py": FIXED, "test_bug.py": GOOD_TEST, "native_bits/x.js": "1"})
        t = [{"id": "APP-1", "kind": "bug", "fixed": ["x"], "level": "fast"}]
        m = [{"id": "M1", "kind": "Machine", "shows": "s", "expected": "e", "result": "pass", "covered_by": "test_bug.py"}]
        self.qa(tickets=t, cases=m, build__ships="none")
        self.assertEqual(self.prove().returncode, 0, self.log())
        r = self.run_v("record", self.qa_path, "--stage", "merge", "--verifier", "agent-writer")
        self.assert_issue(r, "that needs level large")
        self.assertIn("the verifier is the writer", r.stdout)

    def test_small_level_allows_writer_when_fresh_verifier_is_false_but_medium_still_requires_fresh(self):
        self.levels_cfg()
        t_small = [{"id": "APP-1", "kind": "bug", "fixed": ["x"], "level": "small", "figma": "https://figma.com/x?node-id=1"}]
        self.grid_qa(tickets=t_small)
        self.requa(cases=self.cases(c1=self.grid("C1", platforms=("ios",)), s1=self.grid("S1", platforms=("ios",))))
        self.ok(self.run_v("record", self.qa_path, "--stage", "ready", "--verifier", "agent-writer"))
        t_med = [{"id": "APP-1", "kind": "bug", "fixed": ["x"], "level": "medium",
                  "checklist": {"keyboard": "pass: C1", "account": "n/a: none"}}]
        self.requa(tickets=t_med, cases=self.cases())
        self.assert_issue(self.run_v("record", self.qa_path, "--stage", "ready", "--verifier", "agent-writer"),
                          "the verifier is the writer")

    def test_fingerprint_skip_js_only_skips_pure_js(self):
        pkg = '{"dependencies": {"react-native": "1", "expo": "1", "expo-updates": "1"}}'
        self.make_repo({"package.json": pkg, "src/a.js": "1", "calc.py": BUGGY},
                       {"src/a.js": "2", "calc.py": FIXED, "test_bug.py": GOOD_TEST})
        # Deliberately broken cmd: proves fingerprint command is NOT executed for pure-JS diffs
        self.config(fingerprint={"cmd": "exit 99", "platforms": ["ios"], "skip_js_only": True})
        self.qa(cases=self.cases(), build__ships="ota")
        r = self.run_v("ships", self.qa_path, "--write")
        self.ok(r)
        self.assertTrue(r.stdout.startswith("ota"), r.stdout)
        self.assertIn("skip_js_only", r.stdout)
        self.assertEqual(self.prove().returncode, 0, self.log())
        self.ok(self.record("ready"))

    def test_fingerprint_skip_js_only_still_runs_on_dep_change(self):
        self.fp_repo("aaa\n")
        self.config(fingerprint={"cmd": "cat fp.txt", "platforms": ["ios"], "install": "touch installed.txt", "skip_js_only": True})
        self.assertEqual(self.prove().returncode, 0, self.log())
        self.assert_issue(self.record("ready"), "build.fingerprint missing")


GRID = os.path.join(HERE, "..", "skills", "wreck-it", "scripts", "grid.py")
PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                    "1f15c4890000000d49444154789c6360f8cf000000030101006b8a2d6a0000000049454e44ae426082")


class GridScript(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="grid-")
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.shot = os.path.join(self.d, "s.png")
        open(self.shot, "wb").write(PNG)
        self.g = os.path.join(self.d, "grids")

    def g_run(self, *a):
        env = {**os.environ, "WRECKIT_KIT_URL": "https://kit.example/v2"}
        return subprocess.run([sys.executable, GRID, *a], capture_output=True, text=True, env=env)

    def add(self, row, device, plat, *extra):
        r = self.g_run("add", self.g, "C1", "--row", row, "--device", device, "--platform", plat, "--shot", self.shot, *extra)
        self.assertEqual(r.returncode, 0, r.stderr)

    def compose(self, result="Pass"):
        return self.g_run("compose", self.g, "C1", "--shows", "cart", "--expected", "totals", "--result", result,
                          "--build", "OTA u1, commit abc1234", "--row-result", "NL=Pass")

    def test_compose_writes_a_page_and_its_record(self):
        for row in ("NL", "BE"):
            self.add(row, "Figma", "design")
            self.add(row, "Pixel 360dp", "android")
            self.add(row, "iPhone SE", "ios", "--note", "price on one line")
        r = self.compose()
        self.assertEqual(r.returncode, 0, r.stderr)
        rec = json.load(open(os.path.join(self.g, "C1.json")))
        page = open(os.path.join(self.g, "C1.html")).read()
        self.assertEqual(rec["shots"], 4, "design screenshots are not app shots")
        self.assertEqual(rec["platforms"], ["android", "ios"])
        self.assertEqual(rec["rows"], ["NL", "BE"])
        self.assertEqual(rec["sha256"], hashlib.sha256(open(os.path.join(self.g, "C1.html"), "rb").read()).hexdigest())
        self.assertEqual(page.count("data:image/"), 6, "the screenshots are inside the page")
        self.assertLess(page.index(">Pixel 360dp<"), page.index(">Figma<"), "before, after, then the design")
        self.assertIn('href="https://kit.example/v2/kit.css"', page, "the page is drawn with html-kit")
        self.assertIn("price on one line", page)

    def png(self, name, body=b"other"):
        p = os.path.join(self.d, name)
        open(p, "wb").write(PNG + body)
        return p

    def test_before_after_and_design_stand_on_one_line(self):
        self.add("NL", "Figma", "design")
        self.add("NL", "Pixel", "android")
        shot, self.shot = self.shot, self.png("old.png")
        os.utime(self.shot, (1577836800, 1577836800))
        self.add("NL", "Pixel", "android", "--before")
        self.assertEqual(self.compose().returncode, 0)
        rec = json.load(open(os.path.join(self.g, "C1.json")))
        page = open(os.path.join(self.g, "C1.html")).read()
        self.assertEqual((rec["shots"], rec["before"], rec["design"]), (1, 1, ["Figma"]))
        self.assertGreater(rec["first_shot"], 1577836800, "a before shot is as old as the bug")
        at = [page.index(f">{x}</x-chip>") for x in ("Before", "After", "Design")]
        self.assertEqual(at, sorted(at))
        self.assertEqual([p["side"] for p in rec["pictures"]], ["design", "after", "before"])
        r = self.g_run("reset", self.g, "C1")
        self.assertIn("kept 2", r.stdout)
        self.assertNotEqual(self.compose().returncode, 0, "the fix is not shown any more")
        self.shot = shot
        self.add("NL", "Pixel", "android")
        self.assertEqual(self.compose().returncode, 0)

    def test_the_same_picture_before_and_after_needs_a_reason(self):
        self.add("NL", "Pixel", "android", "--before")
        self.add("NL", "Pixel", "android")
        r = self.compose()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("the same picture", r.stderr)

    def test_many_states_are_tabs_and_a_mark_must_fit(self):
        for row in ("A", "B", "C"):
            self.add(row, "Figma", "design")
            self.add(row, "Pixel", "android", "--mark", "0.1,0.1,0.5,0.2")
        self.assertEqual(self.compose().returncode, 0)
        self.assertEqual(open(os.path.join(self.g, "C1.html")).read().count("<x-tab "), 3)
        r = self.g_run("add", self.g, "C1", "--row", "A", "--device", "P", "--platform", "ios", "--shot", self.shot, "--mark", "0.9,0,0.5,1")
        self.assertNotEqual(r.returncode, 0)

    def test_failing_shot_cannot_compose_as_pass(self):
        self.add("NL", "Pixel", "android", "--fail", "--note", "label cut off")
        r = self.compose()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("label cut off", r.stderr)
        self.assertEqual(self.compose(result="Fail").returncode, 1)

    def test_record_is_inside_the_page_and_reset_starts_over(self):
        self.add("NL", "Pixel", "android")
        self.assertEqual(self.compose().returncode, 0)
        page = open(os.path.join(self.g, "C1.html")).read()
        rec = json.load(open(os.path.join(self.g, "C1.json")))
        inner = json.loads(re.search(r'id="grid-record">(.*?)</script>', page, re.S).group(1))
        self.assertEqual(inner["first_shot"], rec["first_shot"])
        self.assertEqual(inner["platforms"], ["android"])
        self.assertEqual(self.g_run("reset", self.g, "C1").returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(self.g, "C1.json")))
        self.assertNotEqual(self.compose().returncode, 0, "no shots after reset")

    def test_an_old_screenshot_added_today_keeps_its_age(self):
        os.utime(self.shot, (1577836800, 1577836800))  # 2020-01-01
        self.add("NL", "Pixel", "android")
        self.assertEqual(self.compose().returncode, 0)
        self.assertEqual(json.load(open(os.path.join(self.g, "C1.json")))["first_shot"], 1577836800)

    def test_shot_changed_after_add(self):
        self.add("NL", "Pixel", "android")
        with open(os.path.join(self.g, "C1", "01.png"), "ab") as f:
            f.write(b"x")
        r = self.compose()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("changed or went missing", r.stderr)


class ReportGrid(Gate):
    def test_comment_links_the_grid_level_checklist_and_pre_existing(self):
        self.env["WRECKIT_KIT_URL"] = "https://kit.example"
        d = os.path.join(self.home, ".config", "wreck-it")
        os.makedirs(d, exist_ok=True)
        json.dump(LEVELS, open(os.path.join(d, "levels.json"), "w"))
        json.dump({"levels": "levels.json"}, open(os.path.join(d, "config.json"), "w"))
        self.std_repo()
        g = TeamRules.grid(self, "C1")
        self.qa(tickets=[{"id": "APP-1", "kind": "bug", "fixed": ["x"], "level": "medium", "figma": "https://figma.com/n",
                          "checklist": {"keyboard": "pass: C1", "account": "n/a: no account data"}}],
                cases=[{"id": "C1", "kind": "Repro", "shows": "s", "qa_text": "Open the cart", "expected": "e",
                        "result": "Pass", "grid": g}],
                side_defects=[{"what": "Logo blurry", "ticket": "APP-9", "pre_existing": True}],
                links={"C1-grid": "https://h.example/c1"})
        r = subprocess.run([sys.executable, REPORT, "comment", self.qa_path], capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = open(r.stdout.strip()).read()
        self.assertIn("| Check level | Medium. Keyboard: ✅ (C1); Guest / login / logout: N/A (no account data) |", out)
        self.assertIn("| What to do | Look at the screenshots. Nothing to test by hand |", out)
        self.assertIn('| C1 | Open the cart | Pass | ▶ <a href="https://h.example/c1" target="_blank" rel="noopener">4 screenshots</a> |', out)
        self.assertIn('| Design | <a href="https://figma.com/n" target="_blank" rel="noopener">Figma</a> |', out)
        self.assertIn("Logo blurry (APP-9, was there before this change)", out)
        # With a report page the N/A reasons stay there; what a person still has to do gets no tick.
        q = json.load(open(self.qa_path))
        q.update(report_url="https://r.example/x", qa={"setup": [], "hand_tests": [
            {"id": "H1", "steps": "s", "expected": "e", "why": "real phone"}]})
        q["tickets"][0]["checklist"]["keyboard"] = "pass: H1"
        json.dump(q, open(self.qa_path, "w"))
        r = subprocess.run([sys.executable, REPORT, "comment", self.qa_path], capture_output=True, text=True, env=self.env)
        self.assertIn("| Check level | Medium. Keyboard: by hand (H1); 1 more does not apply, reasons in the report |",
                      open(r.stdout.strip()).read())
        page = os.path.join(self.tmp, "r.html")
        r = subprocess.run([sys.executable, REPORT, "html", self.qa_path, "--out", page], capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("screenshots: 2 states × 2 devices", open(page).read())

    def test_platform_the_grid_does_not_cover_says_so(self):
        self.env["WRECKIT_KIT_URL"] = "https://kit.example"
        self.std_repo()
        g = TeamRules.grid(self, "C1", platforms=("android",))
        self.qa(cases=[{"id": "C1", "kind": "Repro", "shows": "s", "qa_text": "Open the cart", "expected": "e",
                        "result": "Pass", "grid": g, "ios": "not filmed: iOS has no such screen"}],
                links={"C1-grid": "https://h.example/c1"})
        r = subprocess.run([sys.executable, REPORT, "comment", self.qa_path], capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("no iOS: iOS has no such screen", open(r.stdout.strip()).read())
        page = os.path.join(self.tmp, "r.html")
        r = subprocess.run([sys.executable, REPORT, "html", self.qa_path, "--out", page], capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        html_ = open(page).read()
        self.assertIn("iOS not filmed: iOS has no such screen", html_)


SCRIPTS = os.path.join(HERE, "..", "skills", "wreck-it", "scripts")
GATE = os.path.join(HERE, "..", "skills", "verify-gate", "scripts")


class Flow(Gate):
    """What costs an hour at the gate is refused when it happens: a shot before the proof, a label of another
    build, a case nobody can run."""

    def setUp(self):
        super().setUp()
        self.env["WRECKIT_KIT_URL"] = "https://kit.example/v2"
        self.std_repo()
        self.qa()
        self.g = os.path.join(self.tmp, "qa", "evidence", "grids")
        self.shot = os.path.join(self.tmp, "s.png")
        open(self.shot, "wb").write(PNG)

    def run_s(self, path, *a):
        return subprocess.run([sys.executable, path, *a], capture_output=True, text=True, env=self.env)

    def add(self, *a, shot=None):
        return self.run_s(GRID, "add", self.g, "C1", "--row", "NL", "--device", "P", "--platform", "ios", "--shot", shot or self.shot, *a)

    def config(self, **c):
        d = os.path.join(self.home, ".config", "wreck-it")
        os.makedirs(d, exist_ok=True)
        json.dump(c, open(os.path.join(d, "config.json"), "w"))

    def edit(self, f):
        q = json.load(open(self.qa_path))
        f(q)
        json.dump(q, open(self.qa_path, "w"))

    def test_a_shot_older_than_the_commit_is_refused_when_it_is_added(self):
        self.assertEqual(self.add().returncode, 0, "the proof may still be running")
        os.utime(self.shot, (1000, 1000))
        self.assert_issue(self.add(), "shows older code")
        self.assertEqual(self.add("--before").returncode, 0, "the bug on base is older than the fix")

    def test_a_failed_proof_is_no_proof(self):
        self.edit(lambda q: q["proof"].update(command="false"))
        self.assertNotEqual(self.prove().returncode, 0)
        self.assert_issue(self.run_v("record", self.qa_path, "--stage", "merge", "--verifier", "agent-fresh"), "exited")

    def test_quick_proves_the_repro_and_counts_for_nothing(self):
        self.edit(lambda q: q["proof"].update(command="touch ran-the-suite && false"))
        r = self.run_v("prove", self.qa_path, "--quick")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("base fail, head pass", r.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "qa", "proof.log")))
        self.assertIn("quick=1", open(os.path.join(self.tmp, "qa", "proof-quick.log")).read())
        self.assertEqual(self.add().returncode, 0, "shots may come before the full prove")
        self.assert_issue(self.run_v("record", self.qa_path, "--stage", "merge", "--verifier", "v"), "proof.log missing")

    def test_the_label_comes_from_qa_json_and_a_wrong_one_is_refused(self):
        self.assertEqual(self.prove().returncode, 0)
        self.add()
        r = self.run_s(GRID, "compose", self.g, "C1", "--result", "Pass", "--build", "commit 1234567")
        self.assert_issue(r, "does not name commit")
        r = self.run_s(GRID, "compose", self.g, "C1", "--result", "Pass")
        self.assertEqual(r.returncode, 0, r.stderr)
        rec = json.load(open(os.path.join(self.g, "C1.json")))
        self.assertIn(self.head[:10], rec["build"])
        self.assertEqual((rec["shows"], rec["expected"]), ("empty input", "no crash"))

    def test_doctor_gives_what_cannot_run_to_a_person(self):
        self.config(needs={"real order": "hand: no test payment", "login": {"cmd": "echo no session; exit 1"}, "phone": "yes"})
        self.assertEqual(self.prove().returncode, 0)
        self.edit(lambda q: q["cases"][0].update(needs=["real order", "phone"]))
        self.edit(lambda q: q["cases"].append({"id": "E1", "kind": "Edge", "shows": "x", "expected": "y", "needs": ["login", "moon"]}))
        r = self.run_s(os.path.join(GATE, "doctor.py"), self.qa_path, "--write")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("NO    login: no session", r.stdout)
        self.assertIn("NO    moon: say how to check it", r.stdout)
        q = json.load(open(self.qa_path))
        self.assertEqual([c["id"] for c in q["cases"]], ["S1", "E1"])
        self.assertEqual((q["qa"]["hand_tests"][0]["id"], q["qa"]["hand_tests"][0]["why"]), ("C1", "no test payment"))
        self.edit(lambda q: q["cases"].pop())
        self.assertEqual(self.run_s(os.path.join(GATE, "doctor.py"), self.qa_path).returncode, 0)
        r = self.run_v("record", self.qa_path, "--stage", "ready", "--verifier", "v")
        self.assertNotIn("without a Repro case", r.stdout, "a person does it, and the repro test shows the bug")

    def test_a_repro_moved_by_hand_without_the_team_saying_so_still_counts_as_missing(self):
        self.assertEqual(self.prove().returncode, 0)
        self.edit(lambda q: (q["cases"].pop(0), q["qa"]["hand_tests"].append(
            {"id": "C1", "kind": "Repro", "need": "real order", "steps": "s", "expected": "e", "why": "w"})))
        self.assert_issue(self.run_v("record", self.qa_path, "--stage", "ready", "--verifier", "v"), "without a Repro case")

    def test_comment_requires(self):
        self.config(comment_requires=["story", "user_sees", "other_apps", "not_checked"])
        self.assertEqual(self.prove().returncode, 0)
        rec = lambda: self.run_v("record", self.qa_path, "--stage", "ready", "--verifier", "v")
        for x in ("tickets[].story", "tickets[].user_sees", "tickets[].other_apps", "not_checked:"):
            self.assert_issue(rec(), x)
        self.edit(lambda q: (q.update(not_checked=[]), q["tickets"][0].update(
            story="As a user, I want x, so that y.", other_apps="none: one app", user_sees=[{"where": "Form", "before": "—", "after": "ok"}])))
        self.assert_issue(rec(), "user_sees")
        self.edit(lambda q: q["tickets"][0]["user_sees"][0].update(before="It closes"))
        self.assertEqual(rec().returncode, 0, rec().stdout)

    def test_reflect_counts_reasons_and_rounds(self):
        self.assertNotEqual(self.run_v("record", self.qa_path, "--stage", "merge", "--verifier", "v").returncode, 0)
        self.assertEqual(self.prove().returncode, 0)
        time.sleep(1.1)  # records are dated to the second
        self.assertEqual(self.run_v("record", self.qa_path, "--stage", "merge", "--verifier", "v").returncode, 0)
        r = self.run_s(os.path.join(GATE, "reflect.py"))
        self.assertIn("1 run(s), 2 gate record(s). First pass on try 1: 0, later: 1, never: 0", r.stdout, r.stderr)
        self.assertIn("| proof |", r.stdout)


@unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
class Design(Gate):
    """The app said something else than the design, the reason stood in a code comment, and nobody was told."""

    FRAMES = [{"id": "1:2", "name": "Alerts", "texts": ["9:41", "New arrivals", "Be the first to know\nabout offers", "\u20ac 12,00"]},
              {"id": "1:3", "name": "Sign in", "texts": ["Log in"]}]

    def setUp(self):
        super().setUp()
        self.env["WRECKIT_KIT_URL"] = "https://kit.example/v2"
        self.std_repo()
        b = os.path.join(self.tmp, "bin")
        write(self.tmp, {"shop.fig": "x", "frames.json": json.dumps(self.FRAMES),
                         "bin/openpencil": f'#!/bin/sh\ncat "{self.tmp}/frames.json"\n'})
        os.chmod(os.path.join(b, "openpencil"), 0o755)
        self.env["PATH"] = b + os.pathsep + self.env["PATH"]
        self.shot = os.path.join(self.tmp, "s.png")
        open(self.shot, "wb").write(PNG)
        self.g = os.path.join(self.tmp, "qa", "grids")
        self.design = {"file": os.path.join(self.tmp, "shop.fig")}
        self.write_qa()
        self.assertEqual(self.prove().returncode, 0)

    def write_qa(self, **design):
        c = TeamRules.cases(self, c1="grids/C1.json", s1=TeamRules.grid(self, "S1"))
        self.qa(tickets=[{"id": "APP-1", "kind": "feature", "fixed": ["x"], "figma": "https://www.figma.com/design/KEY/x?node-id=1-1",
                          "design": {**self.design, **design}}], cases=c)

    def run_s(self, name, *a):
        return subprocess.run([sys.executable, os.path.join(SCRIPTS, name), *a], capture_output=True, text=True, env=self.env)

    def screen(self, row, node, text):
        write(self.tmp, {"dump.txt": text})
        for a in (["--device", "Figma", "--platform", "design", "--node", node],
                  ["--device", "P", "--platform", "ios", "--text", os.path.join(self.tmp, "dump.txt")]):
            r = self.run_s("grid.py", "add", self.g, "C1", "--row", row, "--shot", self.shot, *a)
            self.assertEqual(r.returncode, 0, r.stderr)

    def compose(self):
        r = self.run_s("grid.py", "compose", self.g, "C1", "--result", "Pass", "--shows", "s", "--expected", "e", "--build",
                       f"commit {self.head[:7]}")
        self.assertEqual(r.returncode, 0, r.stderr)

    def check(self):
        return self.run_s("design_check.py", self.qa_path)

    def gate(self):
        return self.run_v("record", self.qa_path, "--stage", "ready", "--verifier", "agent-fresh")

    def test_a_changed_text_and_a_missing_screen_are_named(self):
        self.screen("Alerts", "1:2", "15:29\nNew in\nBe the first to know about\noffers\n\u20ac 99,00\n")
        self.compose()
        r = self.check()
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn('the design says "New arrivals", P shows "New in" (Alerts)', r.stdout)
        self.assertIn("'Sign in' (1:3, \"Log in\") is not shot", r.stdout)
        self.assertEqual(r.stdout.count("- APP-1"), 2, "clocks, prices and other line breaks are no difference:" + r.stdout)
        self.assert_issue(self.gate(), 'the design says "New arrivals"')

    def test_a_reason_opens_the_gate_and_stands_in_the_comment(self):
        self.screen("Alerts", "1:2", "New in\nBe the first to know about offers\n")
        self.compose()
        self.write_qa(differences=[{"text": "New arrivals", "why": "The customer chose this text"}], skip={"1:3": "Not in this ticket"})
        self.assertEqual(self.check().returncode, 0)
        self.assertNotIn("design", self.gate().stdout + self.gate().stderr)
        r = self.run_s("report.py", "comment", self.qa_path)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = open(r.stdout.strip()).read()
        self.assertIn("| Alerts | New arrivals | New in | The customer chose this text |", out)
        self.assertIn("Not in this ticket", out)

    def test_an_empty_reason_is_no_reason(self):
        self.screen("Alerts", "1:2", "New in\nBe the first to know about offers\n")
        self.screen("Sign in", "1:3", "LOG IN\n")
        self.compose()
        self.write_qa(differences=[{"text": "New arrivals", "why": " "}])
        r = self.check()
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout.count("- APP-1"), 1, r.stdout)

    def test_the_gate_wants_the_check_and_wants_it_again_after_new_shots(self):
        self.screen("Alerts", "1:2", "New arrivals\nBe the first to know about offers\n")
        self.screen("Sign in", "1:3", "Log in\n")
        self.compose()
        self.assert_issue(self.gate(), "the design was not compared with the screens")
        self.assertEqual(self.check().returncode, 0)
        self.assertNotIn("design", self.gate().stdout + self.gate().stderr)
        open(self.shot, "wb").write(PNG + b"new")
        self.screen("Sign in", "1:3", "Register\n")
        self.compose()
        self.assert_issue(self.gate(), "the screens changed since the design was compared")

    def test_a_ticket_without_a_design_file_is_left_alone(self):
        self.design = {}
        self.write_qa()
        self.assertEqual(self.check().returncode, 0)
        self.assertNotIn("design", self.gate().stdout + self.gate().stderr)


class Guard(Gate):
    """A merge without a PASS is stopped where it is typed; everything else goes through."""

    def setUp(self):
        super().setUp()
        self.std_repo()
        far = os.path.join(self.tmp, "group", "shop.git")
        subprocess.run(["git", "init", "-q", "--bare", far], check=True)
        self.git("remote", "add", "origin", far)
        self.git("push", "-q", "origin", "HEAD:refs/merge-requests/7/head")
        write(self.home, {".config/wreck-it/config.json": json.dumps({"guard_merge": ["group/shop"]})})

    def hook(self, tool="Bash", **given):
        r = subprocess.run([sys.executable, os.path.join(GATE, "guard.py")], capture_output=True, text=True, env=self.env,
                           input=json.dumps({"tool_name": tool, "tool_input": given, "cwd": self.repo}))
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_every_way_to_merge_is_stopped_without_a_pass(self):
        for given in ({"command": "glab mr merge 7 --yes"}, {"command": "curl -X PUT https://h/api/v4/projects/1/merge_requests/7/merge"},
                      {"command": "for i in 7; do curl -X PUT https://h/merge_requests/$i/merge; done"}):
            self.assertIn('"deny"', self.hook(**given), given)
        self.assertIn('"deny"', self.hook("mcp__x__call", arguments={"method": "PUT", "path": "projects/1/merge_requests/7/merge"}))
        self.assertIn('"deny"', self.hook("mcp__x__pull_request_merge", url="https://h/g/shop/-/merge_requests/7"))

    def test_reading_is_not_merging_and_other_repos_are_free(self):
        for c in ("git status", "curl https://h/merge_requests/7/merge_ref", "grep -r merge_requests/7/merge ."):
            self.assertEqual(self.hook(command=c), "", c)
        write(self.home, {".config/wreck-it/config.json": json.dumps({"guard_merge": ["group/other"]})})
        self.assertEqual(self.hook(command="glab mr merge 7"), "")

    def test_a_pass_opens_it(self):
        os.makedirs(self.env["WRECKIT_VERDICTS"], exist_ok=True)
        json.dump({"verdict": "PASS", "stage": "merge", "sha": self.head, "tickets": ["APP-1"]},
                  open(os.path.join(self.env["WRECKIT_VERDICTS"], self.head + ".json"), "w"))
        self.assertEqual(self.hook(command="glab mr merge 7"), "")


class Film(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="film-")
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)

    def ff(self, out, *parts):
        ins = []
        for src, dur in parts:
            ins += ["-f", "lavfi", "-i", f"{src}s=360x780:r=30:d={dur}"]
        n = len(parts)
        sh("ffmpeg", "-v", "error", *ins, "-filter_complex",
           "".join(f"[{i}]" for i in range(n)) + f"concat=n={n}:v=1,format=yuv420p", "-y", out)

    def test_flash_is_short_and_between_content_a_plain_screen_is_not(self):
        v = os.path.join(self.d, "a.mp4")
        self.ff(v, ("color=c=black:", 0.5), ("testsrc2=", 1), ("color=c=white:", 0.1), ("testsrc2=", 1), ("color=c=white:", 2))
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "visual_watch.py"), v], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertEqual(r.stdout.count("FLASH"), 1, r.stdout)
        self.assertEqual(r.stdout.count("HOLD"), 2, r.stdout)

    def test_white_flash_between_light_screens(self):
        v = os.path.join(self.d, "light.mp4")
        sh("ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=c=0xEEEEEE:s=360x780:r=30:d=1",
           "-f", "lavfi", "-i", "color=c=white:s=360x780:r=30:d=0.1",
           "-f", "lavfi", "-i", f"color=c=0xEEEEEE:s=360x780:r=30:d=1", "-filter_complex",
           "[0]drawbox=x=0:y=300:w=360:h=24:color=black:t=fill[a];[2]drawbox=x=0:y=300:w=360:h=24:color=black:t=fill[c];"
           "[a][1][c]concat=n=3:v=1,format=yuv420p", "-y", v)
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "visual_watch.py"), v], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1, r.stdout)

    def test_static_filter_keeps_api_requests(self):
        # the filter alone, without Pillow: the block between its comment and compose()
        src = open(os.path.join(SCRIPTS, "film.py")).read()
        ns = {"re": __import__("re")}
        exec(src[src.index("# Static files"):src.index("def compose(a):")], ns)
        hide = ns["static_request"]
        for w in [{"method": "GET", "host": "cdn.shopify.com", "path": "/s/files/a.png?v=1"},
                  {"method": "GET", "host": "x.myshopify.com", "path": "/cdn/shop/a.webp"},
                  {"method": "GET", "host": "fonts.gstatic.com", "path": "/s/a"}]:
            self.assertTrue(hide(w), w)
        for w in [{"method": "GET", "host": "d1abc.cloudfront.net", "path": "/api/v1/cart"},
                  {"method": "GET", "host": "api.x.com", "path": "/v1/img?src=a.png"},
                  {"method": "GET", "host": "cdn.jm.com", "path": "/api/config"},
                  {"method": "POST", "host": "api.x.com", "path": "/v1/upload/avatar.jpg"},
                  {"method": "POST", "host": "api.exponea.com", "path": "/track/v2/projects/p/customers/events"},
                  {"method": "POST", "host": "x.myshopify.com", "path": "/api/2025-01/graphql.json"}]:
            self.assertFalse(hide(w), w)

    @unittest.skipUnless(shutil.which("uv"), "needs uv (film.py is a uv script)")
    def test_compose_hides_cdn_requests_and_takes_offset_before_start(self):
        v = os.path.join(self.d, "raw.mp4")
        self.ff(v, ("testsrc2=", 3))
        clips = os.path.join(self.d, "clips")
        os.makedirs(clips)
        t0 = time.time()
        json.dump({"case": "C1", "platform": "ios", "t0": t0}, open(os.path.join(clips, "C1-ios.json"), "w"))
        open(os.path.join(clips, ".current"), "w").write("C1-ios")
        wire = os.path.join(self.d, "wire.jsonl")
        with open(wire, "w") as f:
            # the recording began 1 s before `start`: a request 0.5 s before `start` is at 0.5 s in the video
            f.write(json.dumps({"ts": t0 - 0.5, "method": "POST", "status": 200, "host": "api.x.com", "path": "/e"}) + "\n")
            f.write(json.dumps({"ts": t0 + 0.2, "method": "GET", "status": 200, "host": "cdn.shopify.com",
                                "path": "/s/a.png"}) + "\n")
        r = subprocess.run(["uv", "run", "-q", "--script", os.path.join(SCRIPTS, "film.py"), "compose", clips,
                            "--video", v, "--shows", "s", "--expected", "e", "--result", "Pass", "--build", "b",
                            "--wire", wire, "--offset", "1", "--zoom", "0.1,0.1,0.3,0.1@0.5-2"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        m = json.load(open(os.path.join(clips, "C1-ios.json")))
        self.assertEqual(m["requests"], 1, "the API request is in the clip, the CDN image is not")


    @unittest.skipUnless(shutil.which("uv"), "needs uv (film.py is a uv script)")
    def test_before_plays_beside_the_fix(self):
        after, before = os.path.join(self.d, "a.mp4"), os.path.join(self.d, "b.mp4")
        self.ff(after, ("testsrc2=", 3))
        self.ff(before, ("color=c=red:", 1))  # shorter: it holds its last picture
        clips, sizes = os.path.join(self.d, "clips"), []
        for extra in ([], ["--before", before]):
            os.makedirs(clips, exist_ok=True)
            json.dump({"case": "C1", "platform": "ios", "t0": time.time()}, open(os.path.join(clips, "C1-ios.json"), "w"))
            r = subprocess.run(["uv", "run", "-q", "--script", os.path.join(SCRIPTS, "film.py"), "compose", clips, "--name", "C1-ios",
                                "--video", after, "--shows", "s", "--expected", "e", "--result", "Pass", "--build", "b", *extra],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            clip = os.path.join(clips, "C1-ios.mp4")
            sizes.append([float(x) for x in sh("ffprobe", "-v", "error", "-show_entries", "stream=width:format=duration", "-of", "csv=p=0", clip).split()])
        self.assertGreater(sizes[1][0], sizes[0][0] + 300)
        self.assertAlmostEqual(sizes[1][1], sizes[0][1], delta=0.3)
        px = subprocess.run(["ffmpeg", "-v", "error", "-ss", "2.5", "-i", clip, "-vf", "crop=20:20:200:600,scale=1:1", "-frames:v", "1",
                             "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
        self.assertTrue(px[0] > 200 and px[1] < 60, f"the last picture of before is held: {list(px)}")


ENVC = os.path.join(HERE, "..", "skills", "wreck-it", "scripts", "env_compare.py")


class Council(Gate):
    """Several reviewers, one list of findings."""

    def rev(self, *a):
        return subprocess.run([sys.executable, os.path.join(HERE, "..", "skills", "verify-gate", "scripts", "code_review.py"), *a],
                              capture_output=True, text=True, env=self.env)

    def answer(self, name, comments, files=("lib.py",)):
        p = os.path.join(self.tmp, name + ".md")
        with open(p, "w") as f:
            f.write("Read it.\n```json\n" + json.dumps({"base": self.base_, "head": self.head_, "files_reviewed": list(files),
                                                      "comments": comments}) + "\n```\n")
        return f"{name}={p}"

    def setUp(self):
        super().setUp()
        self.repo_ = os.path.join(self.tmp, "council")
        os.makedirs(self.repo_)
        run = lambda *a: subprocess.run(["git", "-C", self.repo_, "-c", "user.name=t", "-c", "user.email=t@t", *a],
                                        check=True, capture_output=True, text=True).stdout.strip()
        run("init", "-q")
        for text in ("a = 1\n", "a = 2\n"):
            with open(os.path.join(self.repo_, "lib.py"), "w") as f:
                f.write(text)
            run("add", "."), run("commit", "-qm", "c")
        self.base_, self.head_ = run("rev-parse", "HEAD~1"), run("rev-parse", "HEAD")

    def test_same_place_is_one_finding_and_a_lone_one_stays(self):
        c = lambda sev, line, title: {"severity": sev, "path": "lib.py", "line": line, "title": title, "body": "b"}
        out = os.path.join(self.tmp, "out")
        r = self.rev("record", self.repo_, self.base_, self.head_, out,
                     self.answer("one", [c("low", 10, "wrong total"), c("medium", 40, "only one saw it")]),
                     self.answer("two", [c("high", 12, "total is off"), c("low", 90, "only two saw it")]))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("3 findings high=1 medium=1 low=1, 1 made by more than one reviewer", r.stdout)
        d = json.load(open(os.path.join(out, f"review-{self.head_[:12]}.json")))
        self.assertEqual([(x["severity"], x["by"]) for x in d["comments"]],
                         [("high", ["one", "two"]), ("medium", ["one"]), ("low", ["two"])])
        self.assertEqual(d["comments"][0]["also"][0]["title"], "total is off")
        self.assertEqual(len(d["reviews"]), 2)

    def test_an_unread_file_is_named_with_its_reviewer(self):
        r = self.rev("record", self.repo_, self.base_, self.head_, os.path.join(self.tmp, "out"),
                     self.answer("one", []), self.answer("two", [], files=[]))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("two: lib.py", r.stderr)
        self.assertNotIn("one: lib.py", r.stderr)

    def test_brief_names_the_reviewers(self):
        d = os.path.join(self.home, ".config", "wreck-it")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "config.json"), "w") as f:
            json.dump({"reviewers": ["model A", "model B"]}, f)
        out = self.rev("brief", self.repo_, self.base_, self.head_, "x").stdout
        self.assertIn("- model A\n- model B", out)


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

    def test_an_empty_side_is_a_failed_pull_not_a_difference(self):
        r = self.run_e("A=1\n", "Passphrase to unlock:\n")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("nothing was compared", r.stderr)
        self.assertNotIn("DIFFERENT", r.stdout)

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


if __name__ == "__main__":
    unittest.main()
