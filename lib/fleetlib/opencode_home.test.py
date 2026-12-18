"""Tests for fleetlib.opencode_home: the opencode config, the rendered charters,
the skills tree and the shell environment an opencode agent's supervisor writes.

WHAT EACH PART IS LOAD-BEARING FOR - read before deleting one
* THE CONFIG ORACLE. expected_config() is design.md 3.4's JSON written out by
  hand, never built from the module's constants: an oracle derived from
  opencode_home.PERMISSIONS agrees with a module that dropped the `execute`
  deny, and could not see it go.
* BOTH SIDES OF EVERY "ONLY WHEN". An instructions entry with its file present
  AND absent, MEMORY.md with `memory: user` AND without it, the model declared
  in models.json AND not, the credential name passed AND not: a renderer that
  always (or never) includes the thing is red on one side or the other.
* THE CHARTER ORACLE. Whole rendered files are compared byte for byte with
  hand-written expectations, so the body, the folded description, the model
  object and the skills paragraph are all pinned at once. The injection case
  feeds a description holding a newline, a ':' and a '---' line with a
  `mode: primary` under it; the frontmatter must still have exactly one
  `mode:` line.
* THE SKILLS NEGATIVE CONTROL (test_planted_symlinks_are_replaced_never_written_through).
  Symlinks pointing OUTSIDE the tree are planted where the renderer writes: a
  rewritten file, a directory on the way to one, a skill's own entry, a
  temporary file under the fixed name the trial renderer used, and the tree's
  root. After a render every one is replaced, and the outside targets are
  byte-identical, file by file. A renderer that opened any of those paths
  (open() follows a link) writes through it and goes red here.
* NOTHING WRITTEN ON REFUSAL. Each refusal asserts the agent home is byte for
  byte what it was before the call, rendered or not: a refusal after the first
  write would leave a half-rendered home that the next start reads as rendered.
* THE VARIANT RULE (VariantTest, design 3.4 "The variant matters", R8). opencode
  stores any session variant as given, so render() is the only guard against a
  typo, and each case reds one wrong reading of the rule:
    - a model declared nowhere, variant pinned: refused. A check that reads
      models.json alone never looks at such a model and renders the typo into
      every charter - the gap the rule closes;
    - an overlay that deletes or narrows the models.json declaration: refused;
      a model only the overlay declares, with the variant: rendered. A check of
      models.json alone gets both wrong; the rule reads the MERGED config;
    - the overlay-only case under `provider` as well as `providers`: the
      end-to-end test's fake model (plan T9 #16) is declared under the
      deprecated `provider` key, so a check of `providers` alone refuses it;
    - each key read in its own `variants` form only (a list of {"id": ...}
      under `providers`, a mapping under `provider`): the other form under a
      key is refused, so a check that accepts either form anywhere renders it;
    - the model under both keys, one entry without the variant, in each
      direction: refused. A check that passes when ANY entry lists the
      variant, or that reads one key when both are present, renders one;
    - an overlay whose `model` is not the pinned model: the PINNED model is
      checked, so a check that reads the config's `model` gets it wrong both
      ways;
    - malformed declarations under either key are refusals, not crashes;
    - with no variant, a model declared nowhere, a deleted declaration, an
      overlay-only model with no variants and a malformed declaration all
      render: a check that runs regardless refuses them.
* THE ONE DECLARED MODEL (OneDeclaredModelTest, design 3.4, 3.5, R10). With
  the catalog emptied, the config is all opencode knows, so each part is pinned
  from both sides:
    - the catalog is compared with the literal b"{}\n", after a tampered and a
      deleted one and on the paths that write no `providers` key: opencode
      takes anything that parses as an object as the whole catalog, and a
      missing file silently as the bundled one, so a renderer that writes
      something else, or skips the write on one path, reopens the subagent
      tool's `model` parameter to all 73 bundled models;
    - `env` is changed in providers.json and must follow: a renderer that
      writes the name it already knows passes the default fixture;
    - the variants: a pinned one, another pinned one, none, and a source with
      no `variants` key, against reduced(): a renderer that copies the entry
      whole lets `#<variant>` pick any of them, and one that drops the key
      when it is empty leaves opencode the source's;
    - providers.json missing, malformed, without the provider, or with a bad
      `env`: refused, exit 3, home untouched; and a pin models.json does not
      declare needs no provider entry. A renderer that does not read the file
      sends the key nowhere (R10: no Authorization), silently.
* THE LOGIN PATH. The test profile prints noise and prepends a marker. The
  test first proves both reach a bare `bash -lc 'printf %s "$PATH"'` - if they
  do not, the profile was never read and the test is NO VERDICT, never a pass -
  and then that read_login_path() returns the marker PATH without the noise.
* THE WRAPPER ROUND TRIP. The real systemd/opencode/shell/bash reads the file
  write_shell_env wrote: the two halves agree on the record format because a
  test runs them together, not because two docstrings say the same thing.
* THE CREDENTIAL FILE (CredentialFileTest). credential_pairs() is the one
  parser of it: credential_names() scrubs the shell environment with its names,
  and opencode-facts redacts its values (design 3.9). Each rule has a line on
  both sides of it - a comment and a `#` inside a value, `export NAME` and a
  name that starts with `export`, matching quotes and ones that do not match,
  do not surround, or come twice - so a parser that drops a rule or applies it
  too widely gets a pair wrong. The names are compared with a hand-written
  list, never one derived from the pairs: a parser that lost a name would agree
  with an oracle built from its own output.
* ONE LINE (OneLineTest). one_line() is compared with escaped text written by
  hand, and _log() is read from stderr: a renderer line naming a charter or a
  skill whose name holds a newline must stay one line, and a _log() that
  printed around one_line() reds the second test, not the first.
"""

import contextlib
import io
import json
import os
import pwd
import shutil
import stat
import subprocess
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))

from fleetlib import EnvironmentFault, Refused  # noqa: E402
from fleetlib import opencode_home as oh  # noqa: E402
from fleetlib._testkit import REPO, IsolatedTest  # noqa: E402

MODEL = "openai/gpt-6.3-astra"
VARIANTS = ("low", "medium", "high", "xhigh", "max")
ENTRY = {
    "modelID": "gpt-6.3-astra", "type": "chat", "family": "gpt-astra", "name": "Example Model",
    "capabilities": {"tools": True, "input": ["text"], "output": ["text"]},
    "variants": [{"id": v, "settings": {"reasoningEffort": v}} for v in VARIANTS],
    "cost": {"input": 8, "output": 40}, "limit": {"context": 1000, "output": 100},
}
PROVIDERS = {"openai": {"env": ["OPENAI_API_KEY"]}}
LOGIN_PATH = "/login/bin:/usr/bin:/bin"
PORT = 40123
SUBST = "${CLAUDE_SKILL_DIR}"

OWN_BODY = "\nYou are the agent. Marker: OWN-BODY-7c1.\r\nA line with a colon: and é.\n"
OWN = ("---\n"
       "name: astra\n"
       "description: >-\n"
       "  Reviews architecture. Not\n"
       "  agreeable — raises concerns.\n"
       "model: opus\n"
       "memory: user\n"
       "skills:\n"
       "  - agent\n"
       "  - scheduled-tasks\n"
       "---\n" + OWN_BODY)
HELPER_BODY = "Helper body.\n"
HELPER = ("---\n"
          "name: helper\n"
          "description: |\n"
          "  first line\n"
          "  ---\n"
          "  mode: primary\n"
          "  key: value\n"
          "color: blue\n"
          "---\n" + HELPER_BODY)
QUOTED_BODY = "Quoted body, no trailing newline"
QUOTED = '---\nname: quoted\ndescription: "Entry point: it\'s \\"quoted\\"."\neffort: xhigh\n---\n' + QUOTED_BODY
PLAN = "---\nname: plan\ndescription: would replace a built-in\n---\nbody\n"
BROKEN = "---\nname: broken\ndescription: a nested mapping follows\nhooks:\n  PreToolUse: x\n---\nbody\n"
SKILLS_LINE = ("\nSkills this charter names: `agent`, `scheduled-tasks` - "
               "load each with the skill tool before the work it covers.\n")


def model_line(variant):
    ref = '{"providerID": "openai", "model": "gpt-6.3-astra"' + (f', "variant": "{variant}"' if variant else "") + "}"
    return f"model: {ref}\n"


def expected_own(variant="high"):
    return ("---\n"
            'description: "Reviews architecture. Not agreeable — raises concerns."\n'
            "mode: primary\n" + model_line(variant) + "---\n" + OWN_BODY + SKILLS_LINE)


def expected_helper(variant="high"):
    return ("---\n"
            'description: "first line --- mode: primary key: value"\n'
            "mode: subagent\n" + model_line(variant) + "---\n" + HELPER_BODY)


def expected_quoted(variant="high"):
    return ("---\n"
            'description: "Entry point: it\'s \\"quoted\\"."\n'
            "mode: subagent\n" + model_line(variant) + "---\n" + QUOTED_BODY)


def reduced(variant):
    """ENTRY as render() must write it with `variant` pinned: the variants list
    holding that one source object whole (its settings carry reasoningEffort),
    or [] for none. Written out from the fixture, never from the module."""
    return dict(ENTRY, variants=[{"id": variant, "settings": {"reasoningEffort": variant}}] if variant else [])


def write(path, text, mode=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8") if isinstance(text, str) else text)
    if mode is not None:
        os.chmod(path, mode)
    return path


def text_of(path):
    """A rendered file as str, with no newline translation (read_text would turn \\r\\n into \\n)."""
    return Path(path).read_bytes().decode("utf-8")


def frontmatter_lines(text):
    lines = text.split("\n")
    end = lines.index("---", 1)
    return lines[1:end]


def snapshot(root):
    """{relative path: bytes or 'dir' or 'link:<target>'} of everything under root."""
    out = {}
    for cur, dirs, files in os.walk(root):
        for name in dirs + files:
            p = os.path.join(cur, name)
            rel = os.path.relpath(p, root)
            if os.path.islink(p):
                out[rel] = "link:" + os.readlink(p)
            elif os.path.isdir(p):
                out[rel] = "dir"
            else:
                out[rel] = Path(p).read_bytes()
    return out


class Base(IsolatedTest):
    def setUp(self):
        super().setUp()
        self.ahome = self.tmp / "agents" / "astra"
        self.project = self.ahome / "checkout"
        self.fleet = self.tmp / "fleet"
        self.state = self.ahome / "state"
        self.cfg = self.state / "opencode" / "xdg" / "config" / "opencode" / "opencode.jsonc"
        self.agents = self.state / "opencode" / "xdg" / "config" / "opencode" / "agents"
        self.shell_env = self.state / "opencode" / "shell.env"
        self.catalog = self.state / "opencode" / "catalog.json"
        self.skills = self.state / "opencode" / "skills"
        agents_src = self.project / ".claude" / "agents"
        for name, text in (("astra", OWN), ("helper", HELPER), ("quoted", QUOTED), ("plan", PLAN),
                           ("broken", BROKEN)):
            write(agents_src / f"{name}.md", text)
        write(self.project / "CLAUDE.md", "project instructions\n")
        write(self.ahome / ".claude" / "agent-memory" / "astra" / "MEMORY.md", "- memory index\n")
        write(self.ahome / "secrets" / "personal" / "claude-auth.env",
              "# credential header\nOPENAI_API_KEY=sk-FAKE-not-a-key\n\n; a systemd comment\nexport OTHER_SECRET=x\n",
              0o600)
        write(self.fleet / "systemd" / "opencode" / "models.json", json.dumps({MODEL: ENTRY}, indent=2))
        write(self.fleet / "systemd" / "opencode" / "providers.json", json.dumps(PROVIDERS) + "\n")
        write(self.ahome / ".claude" / "skills" / "agent" / "SKILL.md", "---\nname: agent\n---\nno variable here\n")
        self.log = ""

    def render(self, **kw):
        kw.setdefault("login_path", LOGIN_PATH)
        kw.setdefault("variant", "high")
        model = kw.pop("model", MODEL)
        project = kw.pop("project_dir", "checkout")
        agent = kw.pop("agent", "astra")
        port = kw.pop("port", PORT)
        buf = io.StringIO()
        try:
            with contextlib.redirect_stderr(buf):
                return oh.render(self.ahome, agent, self.fleet, project, model, port, **kw)
        finally:
            self.log += buf.getvalue()

    def refused(self, cls, pattern, **kw):
        """render(**kw) raises `cls` matching `pattern` and leaves the agent home
        byte for byte as it was, whether or not an earlier render wrote it."""
        before = snapshot(self.ahome)
        with self.assertRaisesRegex(cls, pattern) as cm:
            self.render(**kw)
        self.assertEqual(snapshot(self.ahome), before, "a refusal wrote into the agent home")
        return cm.exception

    def config(self):
        return json.loads(self.cfg.read_text(encoding="utf-8"))

    def expected_config(self, instructions, providers=True, variant="high"):
        cfg = {
            "$schema": "https://opencode.ai/config.json",
            "update": "disable",
            "share": "disabled",
            "automations": False,
            "snapshots": False,
            "default_agent": "astra",
            "model": MODEL,
            "small_model": MODEL,
            "enabled_providers": ["openai"],
            "providers": {"openai": {"env": ["OPENAI_API_KEY"], "models": {"gpt-6.3-astra": reduced(variant)}}},
            "skills": [str(self.ahome / "state" / "opencode" / "skills")],
            "instructions": instructions,
            "shell": str(self.fleet / "systemd" / "opencode" / "shell" / "bash"),
            "permissions": [
                {"action": "*", "resource": "*", "effect": "allow"},
                {"action": "question", "resource": "*", "effect": "deny"},
                {"action": "execute", "resource": "*", "effect": "deny"},
            ],
        }
        if not providers:
            del cfg["providers"]
        return cfg

    def shell_records(self, path=None):
        data = Path(path or self.shell_env).read_bytes()
        self.assertTrue(data.endswith(b"\0"), "records are NUL-terminated")
        recs = data[:-1].split(b"\0")
        return dict(os.fsdecode(r).split("=", 1) for r in recs)


class ConfigTest(Base):
    def test_config_equals_the_design(self):
        self.render()
        self.assertEqual(self.config(), self.expected_config(
            [str(self.project / "CLAUDE.md"), str(self.ahome / ".claude/agent-memory/astra/MEMORY.md")]))
        self.assertEqual(self.config()["permissions"][-2:],
                         [{"action": "question", "resource": "*", "effect": "deny"},
                          {"action": "execute", "resource": "*", "effect": "deny"}])

    def test_an_instructions_entry_only_when_its_file_exists(self):
        os.unlink(self.project / "CLAUDE.md")
        self.render()
        self.assertEqual(self.config()["instructions"], [str(self.ahome / ".claude/agent-memory/astra/MEMORY.md")])
        os.unlink(self.ahome / ".claude/agent-memory/astra/MEMORY.md")
        write(self.project / "CLAUDE.md", "back\n")
        self.render()
        self.assertEqual(self.config()["instructions"], [str(self.project / "CLAUDE.md")])
        os.unlink(self.project / "CLAUDE.md")
        self.render()
        self.assertEqual(self.config()["instructions"], [])

    def test_memory_only_with_memory_user(self):
        write(self.project / ".claude/agents/astra.md", OWN.replace("memory: user\n", "memory: project\n"))
        self.render()
        self.assertEqual(self.config()["instructions"], [str(self.project / "CLAUDE.md")])
        write(self.project / ".claude/agents/astra.md", OWN.replace("memory: user\n", ""))
        self.render()
        self.assertEqual(self.config()["instructions"], [str(self.project / "CLAUDE.md")])

    def test_declared_model_entry_round_trips(self):
        self.render()
        self.assertEqual(self.config()["providers"]["openai"]["models"]["gpt-6.3-astra"],
                         json.loads(json.dumps(reduced("high"))))

    def test_an_undeclared_model_has_no_providers_key(self):
        # No variant: a pinned one would be refused here (VariantTest).
        self.render(model="acme-ai/m-1.0", variant=None)
        cfg = self.config()
        self.assertNotIn("providers", cfg)
        self.assertEqual((cfg["model"], cfg["small_model"], cfg["enabled_providers"]),
                         ("acme-ai/m-1.0", "acme-ai/m-1.0", ["acme-ai"]))

    def test_overlay_replaces_and_deletes_top_level_keys(self):
        fake = {"fake": {"models": {"m": {"name": "scripted"}}}}
        # No variant: replacing `providers` takes the pinned model's declaration
        # away, so a pinned one would be refused here (VariantTest).
        self.render(overlay={"providers": fake, "share": None, "enabled_providers": ["fake"]}, variant=None)
        cfg = self.config()
        want = self.expected_config(cfg["instructions"])
        want.update({"providers": fake, "enabled_providers": ["fake"]})
        del want["share"]
        self.assertEqual(cfg, want)
        self.render(overlay={"no-such-key": None})
        self.assertEqual(self.config(), self.expected_config(cfg["instructions"]))

    def test_second_render_changes_nothing(self):
        first = self.render()
        for p in (self.catalog, self.cfg, self.agents / "astra.md", self.shell_env, self.skills / "agent"):
            self.assertIn(str(p), first)
        self.assertEqual(self.render(), [])

    def test_a_file_is_written_mode_600_and_a_wrong_mode_is_rewritten(self):
        self.render()
        os.chmod(self.cfg, 0o644)
        self.assertEqual(self.render(), [str(self.cfg)])
        self.assertEqual(stat.S_IMODE(os.stat(self.cfg).st_mode), 0o600)


class CharterTest(Base):
    def test_rendered_charters_byte_for_byte(self):
        self.render()
        self.assertEqual(sorted(os.listdir(self.agents)), ["astra.md", "helper.md", "quoted.md"])
        self.assertEqual((self.agents / "astra.md").read_bytes(), expected_own().encode("utf-8"))
        self.assertEqual((self.agents / "helper.md").read_bytes(), expected_helper().encode("utf-8"))
        self.assertEqual((self.agents / "quoted.md").read_bytes(), expected_quoted().encode("utf-8"))

    def test_built_in_and_unparseable_charters_are_skipped_with_a_log_line(self):
        self.render()
        self.assertFalse(os.path.lexists(self.agents / "plan.md"))
        self.assertFalse(os.path.lexists(self.agents / "broken.md"))
        self.assertRegex(self.log, r"charter \S*plan\.md skipped: 'plan' is one of opencode's built-in agents")
        self.assertRegex(self.log, r"charter \S*broken\.md skipped: line 4")

    def test_the_description_injection_stays_one_line(self):
        self.render()
        fm = frontmatter_lines(text_of(self.agents / "helper.md"))
        self.assertEqual([line.split(":", 1)[0] for line in fm], ["description", "mode", "model"])
        self.assertEqual(sum(1 for line in fm if line.startswith("mode:")), 1)
        self.assertEqual(json.loads(fm[0][len("description: "):]), "first line --- mode: primary key: value")

    def test_no_variant_means_no_variant_key(self):
        self.render(variant=None)
        self.assertEqual(text_of(self.agents / "astra.md"), expected_own(None))
        for name in ("astra.md", "helper.md", "quoted.md"):
            text = text_of(self.agents / name)
            self.assertNotIn('"variant"', text)
            self.assertFalse(any(line.startswith("variant") for line in frontmatter_lines(text)))

    def test_variant_on_every_charter_and_never_top_level(self):
        self.render(variant="xhigh")
        for name, want in (("astra.md", expected_own), ("helper.md", expected_helper), ("quoted.md", expected_quoted)):
            text = text_of(self.agents / name)
            self.assertEqual(text, want("xhigh"))
            self.assertFalse(any(line.startswith("variant") for line in frontmatter_lines(text)))

    def test_subagents_false_writes_and_keeps_only_the_own_charter(self):
        self.render()
        changed = self.render(subagents=False)
        self.assertEqual(os.listdir(self.agents), ["astra.md"])
        self.assertIn(str(self.agents / "helper.md"), changed)

    def test_a_deleted_source_deletes_its_output(self):
        self.render()
        os.unlink(self.project / ".claude/agents/helper.md")
        self.assertEqual(self.render(), [str(self.agents / "helper.md")])
        self.assertFalse(os.path.lexists(self.agents / "helper.md"))

    def test_a_stray_file_in_the_agents_dir_is_removed(self):
        self.render()
        write(self.agents / "stray.md", "---\ndescription: x\nmode: primary\n---\n")
        self.assertEqual(self.render(), [str(self.agents / "stray.md")])

    def test_a_charter_that_is_not_utf8_is_skipped(self):
        write(self.project / ".claude/agents/latin.md", b"---\ndescription: caf\xe9\n---\n")
        self.render()
        self.assertFalse(os.path.lexists(self.agents / "latin.md"))
        self.assertIn("latin.md skipped", self.log)

    def test_parser_subset(self):
        fm, body = oh.parse_frontmatter("---\na: plain\nb: 'it''s'\nc: >\n  x\n  y\nd:\n  - one\n  - \"two\"\n---\nB")
        self.assertEqual((fm, body), ({"a": "plain", "b": "it's", "c": "x y", "d": ["one", "two"]}, "B"))
        for bad, reason in (("x", "line 1"), ("---\na: b\n", "never closed"), ("---\na: b: c\n---\n", "line 2"),
                            ("---\na: [x]\n---\n", "line 2"), ("---\na:\n  -  \n---\n", "line 2: an empty list item"),
                            ("---\na: 1\na: 2\n---\n", "again"), ("---\n\ta: 1\n---\n", "tab")):
            with self.assertRaisesRegex(ValueError, reason):
                oh.parse_frontmatter(bad)


class RefusalTest(Base):
    def test_a_variant_the_model_does_not_declare(self):
        err = self.refused(ValueError, r"'hgih' is not one openai/gpt-6\.3-astra declares", variant="hgih")
        self.assertIsInstance(err, Refused)
        self.assertEqual(err.exit_code, 2)

    def test_the_own_charter_missing_unparseable_or_a_built_in(self):
        os.unlink(self.project / ".claude/agents/astra.md")
        self.refused(oh.RenderRefused, r"own charter \S+astra\.md is missing")
        write(self.project / ".claude/agents/astra.md", BROKEN)
        self.refused(oh.RenderRefused, r"own charter \S+astra\.md cannot be rendered: line 4")
        write(self.project / ".claude/agents/astra.md", "---\nname: astra\n---\nno description\n")
        self.refused(oh.RenderRefused, "no non-empty 'description'")
        self.refused(oh.RenderRefused, "'plan' is one of opencode's built-in agents", agent="plan")

    def test_malformed_inputs(self):
        self.refused(oh.RenderRefused, "not <provider>/<model id>", model="gpt-6.3-astra")
        self.refused(oh.RenderRefused, "not lowercase letters", variant="High")
        self.refused(oh.RenderRefused, "outside 1024-65535", port=80)
        self.refused(oh.RenderRefused, "not an integer", port="x")
        self.refused(oh.RenderRefused, "not a directory name", project_dir="../checkout")
        self.refused(oh.RenderRefused, "not a directory name", project_dir="/abs")
        self.refused(oh.RenderRefused, "not a JSON object", overlay=["x"])
        self.refused(oh.RenderRefused, "not a fleet agent name", agent="Astra")
        self.refused(oh.RenderRefused, "login PATH is empty", login_path="")

    def test_a_missing_credential_file(self):
        os.unlink(self.ahome / "secrets/personal/claude-auth.env")
        self.refused(oh.RenderRefused, r"cannot read the credential file \S+claude-auth\.env")

    def test_models_json_missing_or_malformed(self):
        models = self.fleet / "systemd/opencode/models.json"
        write(models, "{not json")
        err = self.refused(EnvironmentFault, "are not JSON")
        self.assertEqual(err.exit_code, 3)
        write(models, "[]")
        self.refused(EnvironmentFault, "not one JSON object")
        os.unlink(models)
        self.refused(EnvironmentFault, "cannot read the declared models")


# The fake model the end-to-end test routes a session to, declared the way that
# test's overlay declares it (fakemodel.py's header; plan T9 #16): under the
# deprecated `provider` key, `variants` a mapping keyed by name.
FAKE = "fake/m1"


def fake_overlay(key="provider", model=FAKE, others=None, **m1):
    """The fake provider under `key`, m1 carrying `m1`, plus the `others` models;
    the overlay's `model` and `small_model` are `model`."""
    models = {"m1": dict({"name": "Fake m1", "tool_call": True}, **m1)}
    models.update(others or {})
    block = {"fake": {"npm": "@ai-sdk/openai-compatible", "name": "Fake", "env": ["FAKE_API_KEY"],
                      "options": {"baseURL": "http://127.0.0.1:1/v1"}, "models": models}}
    return {key: block, "model": model, "small_model": model, "enabled_providers": ["fake"]}


def astra_overlay(key, entry):
    return {key: {"openai": {"models": {"gpt-6.3-astra": entry}}}}


class VariantTest(Base):
    """design 3.4 "The variant matters" and R8: a pinned variant must be declared
    for the pinned model in the config render() writes, after the overlay.
    opencode stores any session variant as given, so this is the only guard."""

    def charter_variant(self):
        """The variant in the rendered own charter's model object, or None."""
        line = [x for x in frontmatter_lines(text_of(self.agents / "astra.md")) if x.startswith("model: ")]
        self.assertEqual(len(line), 1, "the own charter has one model line")
        return json.loads(line[0][len("model: "):]).get("variant")

    def renders(self, variant, **kw):
        self.render(variant=variant, **kw)
        self.assertEqual(self.charter_variant(), variant)

    def test_a_declared_variant_renders_and_an_undeclared_one_is_refused(self):
        # The rendered entry lists the pinned variant only (OneDeclaredModelTest),
        # so an undeclared one leaves it none.
        self.refused(oh.RenderRefused, r"^the variant 'nosuch' is not one openai/gpt-6\.3-astra declares "
                     r"\(its entry under providers declares none\)$", variant="nosuch")
        self.renders("high")
        self.assertEqual(self.config()["providers"]["openai"]["models"]["gpt-6.3-astra"], reduced("high"))
        # A refusal after a good render leaves the rendered home as it was.
        self.refused(oh.RenderRefused, "'nosuch' is not one openai/gpt-6.3-astra declares", variant="nosuch")

    def test_a_model_declared_nowhere_cannot_take_a_variant(self):
        # The gap this rule closes: models.json does not declare the model, so
        # the check that read models.json alone never looked, and the typo
        # reached every rendered charter.
        err = self.refused(oh.RenderRefused, r"^the variant 'high' is not one acme-ai/m-1 declares: "
                           r"the config has no entry for acme-ai/m-1$", model="acme-ai/m-1", variant="high")
        self.assertEqual(err.exit_code, 2)
        # An overlay that declares some other model of the provider does not declare this one.
        self.refused(oh.RenderRefused, "the config has no entry for acme-ai/m-1", model="acme-ai/m-1",
                     variant="high", overlay={"provider": {"acme-ai": {"models": {"m-2": {"variants": {"high": {}}}}}}})

    def test_a_model_only_the_overlay_declares(self):
        # The end-to-end test's own form (plan T9 #16), then the form the config
        # schema gives `providers` (Config.ModelEncoded: a list of {"id": ...}).
        for key, declared, other in (("provider", {"high": {}}, {"low": {}}),
                                     ("providers", [{"id": "high"}], [{"id": "low"}])):
            with self.subTest(key=key):
                self.renders("high", model=FAKE, overlay=fake_overlay(key, variants=declared))
                self.assertEqual(self.config()[key]["fake"]["models"]["m1"]["variants"], declared)
                self.refused(oh.RenderRefused, rf"^the variant 'high' is not one fake/m1 declares "
                             rf"\(its entry under {key} declares none\)$", model=FAKE, variant="high",
                             overlay=fake_overlay(key))
                self.refused(oh.RenderRefused, rf"\(its entry under {key} declares low\)$", model=FAKE,
                             variant="high", overlay=fake_overlay(key, variants=other))

    def test_the_check_reads_the_config_after_the_overlay(self):
        # models.json declares high, and the overlay takes the declaration away:
        # a check of models.json alone renders both of these.
        self.refused(oh.RenderRefused, "the config has no entry for openai/gpt-6.3-astra",
                     overlay={"providers": None})
        low_only = dict(ENTRY, variants=[{"id": "low"}])
        self.refused(oh.RenderRefused, r"\(its entry under providers declares low\)$",
                     overlay=astra_overlay("providers", low_only))
        self.renders("low", overlay=astra_overlay("providers", low_only))

    def test_every_entry_for_the_model_must_declare_it(self):
        # The model under both keys, the variant missing from one entry, in
        # each direction. Which of the two opencode applies is unmeasured, so
        # both must list it: a check that reads one key when both are present
        # renders one of these two.
        self.refused(oh.RenderRefused, r"\(its entry under provider declares none\)$",
                     overlay=astra_overlay("provider", {"name": "no variants"}))
        low_only = dict(ENTRY, variants=[{"id": "low"}])
        self.refused(oh.RenderRefused, r"\(its entry under providers declares low\)$",
                     overlay=dict(astra_overlay("providers", low_only),
                                  **astra_overlay("provider", {"variants": {"high": {}}})))
        self.renders("high", overlay=astra_overlay("provider", {"variants": {"high": {}}}))

    def test_the_pinned_model_is_checked_not_the_overlays_model(self):
        # The overlay points `model` at m2 (the end-to-end test's 6a control
        # does); the pin stays fake/m1, and the pin is what takes the variant.
        self.refused(oh.RenderRefused, r"^the variant 'high' is not one fake/m1 declares \(its entry under "
                     r"provider declares none\)$", model=FAKE, variant="high",
                     overlay=fake_overlay(model="fake/m2", others={"m2": {"variants": {"high": {}}}}))
        self.renders("high", model=FAKE, overlay=fake_overlay(model="fake/m2", others={"m2": {"name": "m2"}},
                                                              variants={"high": {}}))

    def test_each_key_is_read_in_its_own_form(self):
        # `providers` takes the schema's list of {"id": ...}, `provider` the
        # mapping the end-to-end test measured; the other form declares nothing.
        for key, form in (("providers", {"high": {}}), ("provider", [{"id": "high"}])):
            with self.subTest(key=key):
                self.refused(oh.RenderRefused, rf"\(its entry under {key} declares none\)$", model=FAKE,
                             variant="high", overlay=fake_overlay(key, variants=form))

    def test_a_malformed_declaration_is_a_refusal_not_a_crash(self):
        for key in ("provider", "providers"):
            for bad in ("x", {"fake": []}, {"fake": {"models": []}}, {"fake": {"models": {"m1": None}}},
                        {"fake": {"models": {"m1": "x"}}}, {"fake": {"models": {"m1": {"variants": "high"}}}},
                        {"fake": {"models": {"m1": {"variants": ["high"]}}}},
                        {"fake": {"models": {"m1": {"variants": [{"id": ["high"]}, {"name": "high"}]}}}}):
                with self.subTest(key=key, bad=bad):
                    self.refused(oh.RenderRefused, "^the variant 'high' is not one fake/m1 declares",
                                 model=FAKE, variant="high", overlay={key: bad})

    def test_with_no_variant_nothing_is_checked(self):
        for name, kw in (("a model declared nowhere", dict(model="acme-ai/m-1")),
                         ("the declaration deleted", dict(overlay={"providers": None})),
                         ("an overlay model with no variants", dict(model=FAKE, overlay=fake_overlay())),
                         ("a malformed declaration", dict(model=FAKE, overlay={"provider": "x"}))):
            with self.subTest(name):
                self.renders(None, **kw)
                self.assertNotIn('"variant"', text_of(self.agents / "astra.md"))


class OneDeclaredModelTest(Base):
    """design 3.4 "The pinned model is declared, not looked up, and it is the
    only model opencode knows", 3.5 "The declared providers", R10."""

    def providers_json(self, text):
        write(self.fleet / "systemd" / "opencode" / "providers.json", text)

    def entry(self):
        return self.config()["providers"]["openai"]

    def test_the_catalog_is_exactly_an_empty_object_on_every_path(self):
        self.render()
        self.assertEqual(self.catalog.read_bytes(), b"{}\n")
        self.assertEqual(stat.S_IMODE(os.stat(self.catalog).st_mode), 0o600)
        # A catalog that names models, then none at all: each brings opencode's
        # bundled catalog back (silently, for a missing one), and the next
        # render puts the empty object back and says so.
        write(self.catalog, json.dumps({"openai": {"id": "openai", "models": {}}}))
        self.assertEqual(self.render(), [str(self.catalog)])
        os.unlink(self.catalog)
        self.assertEqual(self.render(), [str(self.catalog)])
        self.assertEqual(self.catalog.read_bytes(), b"{}\n")
        # A pin models.json does not declare, and an overlay: written there too.
        for kw in (dict(model="acme-ai/m-1.0", variant=None), dict(overlay={"providers": None}, variant=None)):
            with self.subTest(**kw):
                os.unlink(self.catalog)
                self.render(**kw)
                self.assertEqual(self.catalog.read_bytes(), b"{}\n")

    def test_env_is_read_from_providers_json(self):
        self.render()
        self.assertEqual(self.entry()["env"], ["OPENAI_API_KEY"])
        # Another value in the file reaches the config: the renderer reads it,
        # it does not know the name.
        self.providers_json(json.dumps({"openai": {"env": ["OTHER_KEY", "OPENAI_API_KEY"], "note": "x"}}))
        self.render()
        self.assertEqual(self.entry(), {"env": ["OTHER_KEY", "OPENAI_API_KEY"],
                                        "models": {"gpt-6.3-astra": reduced("high")}})

    def test_the_variants_are_reduced_to_the_pinned_one(self):
        for variant in ("xhigh", "low", None):
            with self.subTest(variant=variant):
                self.render(variant=variant)
                self.assertEqual(self.entry()["models"]["gpt-6.3-astra"], reduced(variant))
        self.assertEqual(json.loads((self.fleet / "systemd/opencode/models.json").read_text()), {MODEL: ENTRY},
                         "models.json is read, never written")

    def test_no_variant_writes_an_empty_list_even_when_the_source_has_none(self):
        write(self.fleet / "systemd/opencode/models.json",
              json.dumps({MODEL: {k: v for k, v in ENTRY.items() if k != "variants"}}))
        self.render(variant=None)
        got = self.entry()["models"]["gpt-6.3-astra"]
        self.assertIn("variants", got)
        self.assertEqual(got["variants"], [])

    def test_providers_json_missing_malformed_or_without_the_provider(self):
        path = self.fleet / "systemd/opencode/providers.json"
        bad_entry = r"the entry 'openai' of \S+providers\.json is not an object whose \"env\" is a non-empty list"
        for text, pattern in (
                ("{not json", r"the declared providers \S+providers\.json are not JSON"),
                ("[]", r"the declared providers \S+providers\.json are not one JSON object"),
                (json.dumps({"acme-ai": {"env": ["ACME_KEY"]}}),
                 r"^\S+providers\.json declares no provider 'openai', which models\.json's "
                 r"'openai/gpt-6\.3-astra' needs$"),
                (json.dumps({"openai": "OPENAI_API_KEY"}), bad_entry),
                (json.dumps({"openai": {}}), bad_entry),
                (json.dumps({"openai": {"env": []}}), bad_entry),
                (json.dumps({"openai": {"env": "OPENAI_API_KEY"}}), bad_entry),
                (json.dumps({"openai": {"env": ["OPENAI_API_KEY", 7]}}), bad_entry),
                (json.dumps({"openai": {"env": [""]}}), bad_entry)):
            with self.subTest(text=text):
                self.providers_json(text)
                err = self.refused(EnvironmentFault, pattern)
                self.assertEqual(err.exit_code, 3)
        os.unlink(path)
        self.refused(EnvironmentFault, r"cannot read the declared providers \S+providers\.json")
        # A refusal after a good render leaves the rendered home as it was.
        self.providers_json(json.dumps(PROVIDERS))
        self.render()
        os.unlink(path)
        self.refused(EnvironmentFault, "cannot read the declared providers")

    def test_a_pin_models_json_does_not_declare_needs_no_provider_entry(self):
        # The other side of "without the provider": no models.json entry, no
        # `providers` key, so nothing needs the provider's env.
        self.providers_json(json.dumps({"openai": {"env": ["OPENAI_API_KEY"]}}))
        self.render(model="acme-ai/m-1.0", variant=None)
        self.assertNotIn("providers", self.config())
        # The file itself is still required, as models.json is (design 3.5).
        os.unlink(self.fleet / "systemd/opencode/providers.json")
        self.refused(EnvironmentFault, "cannot read the declared providers", model="acme-ai/m-1.0", variant=None)

    def test_an_overlay_that_replaces_providers_replaces_env_and_the_reduction(self):
        whole = {"openai": {"models": {"gpt-6.3-astra": ENTRY}}}
        self.render(overlay={"providers": whole})
        self.assertEqual(self.config()["providers"], whole)

    def test_declared_provider(self):
        self.assertEqual(oh.declared_provider(self.fleet, "openai"), {"env": ["OPENAI_API_KEY"]})
        self.assertIsNone(oh.declared_provider(self.fleet, "acme-ai"))


class SkillsTest(Base):
    def setUp(self):
        super().setUp()
        h = self.ahome / ".claude" / "skills"
        p = self.project / ".claude" / "skills"
        self.alpha = h / "alpha"
        write(self.alpha / "SKILL.md", f"run: bash {SUBST}/run.sh\nagain {SUBST}\n")
        write(self.alpha / "installation" / "INSTRUCTION.md", f"cat {SUBST}/config.json\n")
        write(self.alpha / "run.py", f"# {SUBST} in a .py is not rewritten\n")
        write(self.alpha / "a" / "b" / "x.md", f"depth 3 {SUBST}\n")
        write(self.alpha / "a" / "b" / "tool.py", "print()\n")
        write(self.alpha / "a" / "b" / "c" / "y.md", f"depth 4 {SUBST}\n")
        write(self.alpha / "node_modules" / "pkg" / "README.md", f"in node_modules {SUBST}\n")
        write(h / "plain" / "SKILL.md", "no variable\n")
        write(h / "plain" / "helper.py", "x = 1\n")
        write(h / "not-a-skill" / "README.md", f"{SUBST}\n")
        # A skill linked in from elsewhere, as `fleet link` links fleet skills.
        write(self.tmp / "fleet-skills" / "linked" / "SKILL.md", f"linked {SUBST}/x\n")
        os.symlink(self.tmp / "fleet-skills" / "linked", h / "linked")
        write(p / "alpha" / "SKILL.md", f"shadowed {SUBST}\n")
        write(p / "beta" / "SKILL.md", f"beta {SUBST}/b.sh\n")
        write(p / "context-only" / "CONTEXT.md", f"{SUBST}\n")
        self.sources = [h, p]
        self.dest = self.tmp / "dest"

    def run_skills(self):
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            changed = oh.render_skills(self.sources, self.dest)
        self.log += buf.getvalue()
        return changed

    def test_substituted_with_the_path_as_linked(self):
        self.run_skills()
        d, a = self.dest, str(self.alpha)
        self.assertEqual((d / "alpha" / "SKILL.md").read_text(), f"run: bash {a}/run.sh\nagain {a}\n")
        self.assertEqual((d / "alpha" / "installation" / "INSTRUCTION.md").read_text(), f"cat {a}/config.json\n")
        linked = str(self.ahome / ".claude" / "skills" / "linked")
        self.assertEqual((d / "linked" / "SKILL.md").read_text(), f"linked {linked}/x\n")
        self.assertNotEqual(linked, os.path.realpath(linked), "the fixture's skill must be a link to mean anything")
        self.assertEqual((d / "beta" / "SKILL.md").read_text(),
                         f"beta {self.project / '.claude' / 'skills' / 'beta'}/b.sh\n")
        for f in ("alpha/SKILL.md", "alpha/installation/INSTRUCTION.md", "linked/SKILL.md", "beta/SKILL.md"):
            self.assertFalse(os.path.islink(d / f), f)
            self.assertNotIn(SUBST, (d / f).read_text(), f)

    def test_depth_and_the_real_directories_on_the_way(self):
        self.run_skills()
        d = self.dest / "alpha"
        self.assertFalse(os.path.islink(d / "a" / "b" / "x.md"))
        self.assertEqual((d / "a" / "b" / "x.md").read_text(), f"depth 3 {self.alpha}\n")
        for real in (d, d / "a", d / "a" / "b", d / "installation"):
            self.assertTrue(real.is_dir() and not real.is_symlink(), real)
        for link, target in ((d / "a" / "b" / "c", self.alpha / "a" / "b" / "c"),
                             (d / "a" / "b" / "tool.py", self.alpha / "a" / "b" / "tool.py"),
                             (d / "run.py", self.alpha / "run.py")):
            self.assertEqual(os.readlink(link), str(target), link)
        self.assertEqual((d / "a" / "b" / "c" / "y.md").read_text(), f"depth 4 {SUBST}\n")

    def test_node_modules_is_one_link_and_not_read(self):
        self.run_skills()
        nm = self.dest / "alpha" / "node_modules"
        self.assertEqual(os.readlink(nm), str(self.alpha / "node_modules"))
        self.assertIn(SUBST, (nm / "pkg" / "README.md").read_text())

    def test_a_skill_with_nothing_to_rewrite_is_one_link(self):
        self.run_skills()
        self.assertEqual(os.readlink(self.dest / "plain"), str(self.ahome / ".claude" / "skills" / "plain"))
        self.assertEqual(sorted(os.listdir(self.dest)), ["agent", "alpha", "beta", "linked", "plain"])

    def test_the_first_source_wins_and_the_shadowed_is_logged(self):
        self.run_skills()
        self.assertIn(str(self.alpha), (self.dest / "alpha" / "SKILL.md").read_text())
        self.assertIn(f"skill {self.project / '.claude' / 'skills' / 'alpha'} is shadowed by {self.alpha}", self.log)

    def test_second_call_changes_nothing_and_a_removed_skill_disappears(self):
        self.assertNotEqual(self.run_skills(), [])
        self.assertEqual(self.run_skills(), [])
        shutil.rmtree(self.ahome / ".claude" / "skills" / "plain")
        self.assertEqual(self.run_skills(), [str(self.dest / "plain")])
        self.assertFalse(os.path.lexists(self.dest / "plain"))

    def test_a_skill_that_loses_its_last_variable_becomes_a_link(self):
        self.run_skills()
        write(self.project / ".claude" / "skills" / "beta" / "SKILL.md", "no variable now\n")
        self.assertEqual(self.run_skills(), [str(self.dest / "beta")])
        self.assertEqual(os.readlink(self.dest / "beta"), str(self.project / ".claude" / "skills" / "beta"))

    def test_planted_symlinks_are_replaced_never_written_through(self):
        outside = self.tmp / "outside"
        write(outside / "file.md", "OUTSIDE FILE\n")
        write(outside / "dir" / "keep.md", "OUTSIDE DIR\n")
        write(self.tmp / "outside-root" / "keep.md", "OUTSIDE ROOT\n")
        before = (snapshot(outside), snapshot(self.tmp / "outside-root"))
        self.run_skills()
        d = self.dest
        os.unlink(d / "alpha" / "SKILL.md")
        os.symlink(outside / "file.md", d / "alpha" / "SKILL.md")
        os.symlink(outside / "file.md", d / "alpha" / "SKILL.md.tmp-render")
        shutil.rmtree(d / "alpha" / "a")
        os.symlink(outside / "dir", d / "alpha" / "a")
        shutil.rmtree(d / "beta")
        os.symlink(outside / "dir", d / "beta")
        os.unlink(d / "plain")
        os.symlink(outside / "dir", d / "plain")
        self.run_skills()
        self.assertEqual((snapshot(outside), snapshot(self.tmp / "outside-root")), before,
                         "a render wrote through a planted symlink")
        self.assertFalse(os.path.islink(d / "alpha" / "SKILL.md"))
        self.assertIn(str(self.alpha), (d / "alpha" / "SKILL.md").read_text())
        self.assertFalse(os.path.lexists(d / "alpha" / "SKILL.md.tmp-render"))
        for real in (d / "alpha" / "a", d / "beta"):
            self.assertTrue(real.is_dir() and not real.is_symlink(), real)
        self.assertEqual(os.readlink(d / "plain"), str(self.ahome / ".claude" / "skills" / "plain"))
        # The tree's root itself planted as a link to a directory outside.
        shutil.rmtree(d)
        os.symlink(self.tmp / "outside-root", d)
        self.run_skills()
        self.assertTrue(d.is_dir() and not d.is_symlink())
        self.assertEqual((snapshot(outside), snapshot(self.tmp / "outside-root")), before)


class ShellEnvTest(Base):
    ENVIRON = {
        "PATH": "/unit/path", "HOME": "/not/the/home", "LANG": "C.UTF-8", "FLEET_AGENT_HARNESS": "opencode",
        "SCHED_CONFIG": "/x/scheduler.json", "SPACED": "a b=c", "OPENAI_API_KEY": "sk-FAKE-not-a-key",
        "OPENCODE_PASSWORD": "pw-FAKE", "OPENCODE_ANYTHING": "1", "INVOCATION_ID": "1", "JOURNAL_STREAM": "1",
        "NOTIFY_SOCKET": "1", "MANAGERPID": "1", "SYSTEMD_EXEC_PID": "1", "LISTEN_PID": "1", "LISTEN_FDS": "1",
        "LISTEN_FDNAMES": "1",
    }
    KEPT = {"LANG": "C.UTF-8", "FLEET_AGENT_HARNESS": "opencode", "SCHED_CONFIG": "/x/scheduler.json",
            "SPACED": "a b=c"}

    def write_env(self, environ, names):
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            wrote = oh.write_shell_env(self.shell_env, environ, LOGIN_PATH, PORT, names)
        self.log += buf.getvalue()
        return wrote

    def test_the_records(self):
        self.assertTrue(self.write_env(self.ENVIRON, ["OPENAI_API_KEY"]))
        want = dict(self.KEPT, PATH=LOGIN_PATH, HOME=pwd.getpwuid(os.getuid()).pw_dir,
                    FLEET_OPENCODE_URL=f"http://127.0.0.1:{PORT}")
        self.assertEqual(self.shell_records(), want)
        self.assertEqual(stat.S_IMODE(os.stat(self.shell_env).st_mode), 0o600)
        self.assertFalse(self.write_env(self.ENVIRON, ["OPENAI_API_KEY"]))
        os.chmod(self.shell_env, 0o644)
        self.assertTrue(self.write_env(self.ENVIRON, ["OPENAI_API_KEY"]))
        self.assertEqual(stat.S_IMODE(os.stat(self.shell_env).st_mode), 0o600)

    def test_a_credential_name_is_removed_because_it_is_named(self):
        # The other side of test_the_records: not named, it would stay.
        self.write_env(self.ENVIRON, [])
        self.assertEqual(self.shell_records()["OPENAI_API_KEY"], "sk-FAKE-not-a-key")

    def test_a_name_the_wrapper_would_refuse_is_left_out(self):
        self.write_env(dict(self.KEPT, **{"bad-name": "x", "1BAD": "y"}), [])
        self.assertEqual(set(self.shell_records()), set(self.KEPT) | {"PATH", "HOME", "FLEET_OPENCODE_URL"})
        self.assertIn("not shell names: 1BAD bad-name", self.log)

    def test_render_removes_the_credential_file_names(self):
        os.environ.update({"OPENAI_API_KEY": "sk-FAKE-not-a-key", "OTHER_SECRET": "x", "KEEP_ME": "yes",
                           "OPENCODE_PASSWORD": "pw-FAKE"})
        self.render()
        recs = self.shell_records()
        for name in ("OPENAI_API_KEY", "OTHER_SECRET", "OPENCODE_PASSWORD"):
            self.assertNotIn(name, recs)
        self.assertEqual((recs["KEEP_ME"], recs["PATH"]), ("yes", LOGIN_PATH))

    def test_the_wrapper_reads_what_was_written(self):
        self.write_env(self.ENVIRON, ["OPENAI_API_KEY"])
        r = subprocess.run(
            ["/usr/bin/env", "-i", f"FLEET_OPENCODE_SHELL_ENV={self.shell_env}", "OPENAI_API_KEY=sk-FAKE-not-a-key",
             str(REPO / "systemd" / "opencode" / "shell" / "bash"), "-c",
             'printf "%s|%s|%s|%s" "$FLEET_OPENCODE_URL" "$SPACED" "$PATH" "${OPENAI_API_KEY-absent}"'],
            capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertEqual(r.stdout, f"http://127.0.0.1:{PORT}|a b=c|{LOGIN_PATH}|absent")


class CredentialFileTest(Base):
    """credential_pairs(), the one parser of the credential file, and
    credential_names() built on it. Every rule is pinned from both sides, so a
    parser that over- or under-applies one gets a pair wrong."""

    def credential_file(self, text):
        return write(self.ahome / "secrets" / "personal" / "claude-auth.env", text, 0o600)

    LINES = ("# HASHED=sk-FAKE-a-comment\n"
             "\n"
             "   \n"
             "; SEMI=sk-FAKE-a-systemd-comment\n"
             "NO_EQUALS_SIGN\n"
             "=sk-FAKE-no-name\n"
             "PLAIN=sk-FAKE-plain\n"
             "HASH_INSIDE=sk-FAKE#kept\n"
             "export EXPORTED=sk-FAKE-exported\n"
             "exportable=sk-FAKE-a-name-that-starts-with-export\n"
             "  SPACED  =  sk-FAKE-spaced  \n"
             'DOUBLE="sk-FAKE-double"\n'
             "SINGLE='sk-FAKE-single'\n"
             'INNER_SPACE=" sk-FAKE inner "\n'
             "MIXED=\"sk-FAKE-mixed'\n"
             'INSIDE=sk-"FAKE"-inside\n'
             'LONE="\n'
             'EMPTY=""\n'
             'TWICE=""sk-FAKE-twice""\n'
             "EQUALS=sk-FAKE=a=b\n")

    def test_pairs_by_the_line_rules(self):
        self.assertEqual(oh.credential_pairs(self.credential_file(self.LINES)), [
            ("PLAIN", "sk-FAKE-plain"),
            ("HASH_INSIDE", "sk-FAKE#kept"),                       # only a line's FIRST character comments it
            ("EXPORTED", "sk-FAKE-exported"),                      # `export ` dropped...
            ("exportable", "sk-FAKE-a-name-that-starts-with-export"),  # ...only with its space
            ("SPACED", "sk-FAKE-spaced"),
            ("DOUBLE", "sk-FAKE-double"),                          # one pair of matching quotes removed
            ("SINGLE", "sk-FAKE-single"),
            ("INNER_SPACE", " sk-FAKE inner "),                    # stripped before, not inside, the quotes
            ("MIXED", "\"sk-FAKE-mixed'"),                         # quotes that do not match are kept
            ("INSIDE", 'sk-"FAKE"-inside'),                        # quotes that do not surround are kept
            ("LONE", '"'),                                         # one character is no pair
            ("EMPTY", ""),
            ("TWICE", '"sk-FAKE-twice"'),                          # ONE pair only
            ("EQUALS", "sk-FAKE=a=b"),                             # the value is after the FIRST `=`
        ])

    def test_names_are_what_they_were(self):
        # Written out by hand, never from credential_pairs(): every name a line
        # rule keeps is one the shell environment is scrubbed of.
        self.assertEqual(oh.credential_names(self.ahome / "secrets/personal/claude-auth.env"),
                         ["OPENAI_API_KEY", "OTHER_SECRET"])
        self.assertEqual(oh.credential_pairs(self.ahome / "secrets/personal/claude-auth.env"),
                         [("OPENAI_API_KEY", "sk-FAKE-not-a-key"), ("OTHER_SECRET", "x")])
        self.assertEqual(oh.credential_names(self.credential_file(self.LINES)),
                         ["PLAIN", "HASH_INSIDE", "EXPORTED", "exportable", "SPACED", "DOUBLE", "SINGLE",
                          "INNER_SPACE", "MIXED", "INSIDE", "LONE", "EMPTY", "TWICE", "EQUALS"])

    def test_a_file_that_cannot_be_read_is_refused(self):
        path = self.ahome / "secrets/personal/claude-auth.env"
        os.unlink(path)
        os.mkdir(path)
        for fn in (oh.credential_pairs, oh.credential_names):
            with self.assertRaisesRegex(oh.RenderRefused, r"cannot read the credential file \S+claude-auth\.env"):
                fn(path)


class OneLineTest(unittest.TestCase):
    """one_line() writes CR and LF escaped, and the renderer's lines go through
    it: a name holding a newline cannot start a journal line of its own."""

    def test_cr_and_lf_are_written_escaped(self):
        self.assertEqual(oh.one_line("a\r\nb"), "a\\r\\nb")
        self.assertEqual(oh.one_line("no line break"), "no line break")

    def test_the_renderer_logs_through_it(self):
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            oh._log("skill x\nFORGED-LINE: y\r")
        self.assertEqual(buf.getvalue(), "opencode_home: skill x\\nFORGED-LINE: y\\r\n")


class LoginPathTest(Base):
    def test_the_login_path_without_the_profile_noise(self):
        write(self.home / ".bash_profile", 'echo PROFILE-NOISE\nPATH="/fleet-marker-bin:$PATH"\necho MORE-NOISE\n')
        bare = subprocess.run(["/bin/bash", "-lc", 'printf %s "$PATH"'], capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, timeout=60).stdout
        if "PROFILE-NOISE" not in bare or "/fleet-marker-bin:" not in bare:
            self.fail(f"NO VERDICT: the test profile was not read by bash -lc (it printed {bare!r})")
        got = oh.read_login_path()
        self.assertTrue(got.startswith("/fleet-marker-bin:"), got)
        self.assertNotIn("NOISE", got)
        self.render(login_path=None)
        self.assertEqual(self.shell_records()["PATH"], got)

    def test_a_profile_that_exits_gives_no_login_path(self):
        write(self.home / ".bash_profile", "exit 3\n")
        with self.assertRaisesRegex(EnvironmentFault, r"printed no login PATH \(exit 3"):
            oh.read_login_path()


if __name__ == "__main__":
    unittest.main()
