"""Import-guard for the shared protocol-interpreter helpers.

``openavc/drivers/compiled_protocol.py`` is shared beyond the server runtime —
the device simulator (a separate process) and the driver validator import it
directly — so it must stay importable with nothing but the standard library,
``binary_helpers``, and the logging util: no driver runtime, no transport
stack, no discovery, no YAML. This test imports it in a clean subprocess and
fails if anything outside the allowed closure gets pulled in.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

ALLOWED = {
    "openavc",
    "openavc.drivers",
    "openavc.drivers.compiled_protocol",
    # What a rule's child_set: / child_list: compile to; compile_driver calls
    # it, and it is held to the same closure.
    "openavc.drivers.child_routes",
    # THE reading of a child type's variables (child_variables: its own and
    # the properties every child has), which child_routes types a child's
    # values by. Standard library and spec only.
    "openavc.drivers.declared_names",
    # What a json rule's value spec compiles to, in a flat set: and a child;
    # both of the above call it. Standard library only.
    "openavc.drivers.json_value_spec",
    # THE capture-reference reading: which capture of a match a text rule
    # names; child_routes and compiled_protocol ask it. Standard library only.
    "openavc.drivers.capture_ref",
    # THE reading of a reply rule (its form and the flat mappings it writes),
    # which the driver model holds and the compile reads. Standard library,
    # capture_ref and json_value_spec only.
    "openavc.drivers.reply_rule",
    # THE placeholder fill (safe_substitute, and fill_pattern for a reply
    # pattern), which the compile fills with and re-exports. Standard
    # library and spec only.
    "openavc.drivers.pattern_fill",
    # THE reading of a command's restarts_device_for, whose range the driver
    # model names among its problems. Standard library, spec and
    # usable_number only.
    "openavc.drivers.restart_window",
    # THE IR code rule, whose file-code shape and bridge rule the driver model
    # names among its problems. Standard library, spec, usable_number,
    # command_form and transport_choice only.
    "openavc.drivers.ir_code",
    # The driver contract's constant tables. Stdlib-only (ipaddress + re) and
    # already vendored into openavc-drivers, so it travels everywhere this
    # module does. compiled_protocol needs it for the reserved child props:
    # the child_set: compiler coerces by declared type, and the reserved keys
    # have to coerce by theirs or `online` writes the truthy string "false".
    "openavc.drivers.spec",
    # THE usable-number rule: the seed rule, a conversion and the JSON
    # readers ask it. Standard library only.
    "openavc.drivers.usable_number",
    # THE map lookup every authored map follows (match_key): a reply's,
    # a setting's and a parameter's map ask it. It reads numbers and a
    # value's words through core.value_words; both are standard library only.
    "openavc.core",
    "openavc.core.condition_eval",
    "openavc.core.value_words",
    # THE rule for what a whole value's ``$`` names, which a condition's
    # value follows. Standard library only.
    "openavc.core.value_resolver",
    # THE words that mean true and false: every wire form reads a boolean
    # through it, and the condition rule does too. Standard library and
    # core.value_words only.
    "openavc.drivers.truth_words",
    "openavc.transport",
    "openavc.transport.binary_helpers",
    "openavc.utils",
    "openavc.utils.logger",
    # Pulled in by openavc.utils.logger (same closure inline_protocol has).
    "openavc.utils.log_buffer",
    # Also pulled in by openavc.utils.logger: the credential-redaction filter it
    # installs on every handler. Stdlib-only (logging + re), so it does not
    # widen what the simulator or the validator has to be able to import.
    "openavc.utils.log_redaction",
    # The status values a driver marks as no secret, which the redaction
    # registry holds. Standard library only.
    "openavc.utils.marked_readings",
    # A login written into an address, which log_redaction reads passwords
    # from. Standard library only (re).
    "openavc.utils.typed_login",
    # Asked by log_redaction (which exits may carry a secret). Stdlib only
    # (enum), so it widens nothing either.
    "openavc.utils.secret_audience",
    "openavc.system_config",
    # What system_config does about its file. Standard library and
    # settings_file only.
    "openavc.settings_keeping",
    # The default cloud, which system_config's defaults take from THE cloud
    # address rule. Standard library only (urllib.parse); the package's own
    # __init__ is a docstring.
    "openavc.cloud",
    "openavc.cloud.address",
    # How system_config reads and writes a field whose saved form changed
    # between releases. Standard library only (copy, typing).
    "openavc.settings_across_releases",
    # How system_config reads system.json, and a file that cannot be read.
    "openavc.settings_file",
    # THE durable file write, which system_config saves system.json through.
    # Standard library only.
    "openavc.utils.fileio",
}


def test_compiled_protocol_stays_pure():
    code = (
        "import sys\n"
        "sys.path.insert(0, r'" + str(REPO_ROOT) + "')\n"
        "import openavc.drivers.compiled_protocol\n"
        "names = sorted(m for m in sys.modules if m.startswith('openavc'))\n"
        "if 'yaml' in sys.modules: names.append('yaml')\n"
        "print('\\n'.join(names))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    loaded = [line for line in result.stdout.splitlines() if line]
    assert set(loaded) <= ALLOWED, (
        f"compiled_protocol pulled in modules outside its purity contract: "
        f"{sorted(set(loaded) - ALLOWED)}"
    )


def _openavc_modules_loaded(module: str, *flags: str) -> set[str]:
    """The openavc modules importing ``module`` loads, in a fresh interpreter,
    plus ``third-party:<name>`` for each top-level module outside the standard
    library that the import itself pulls in (the interpreter's own start-up
    modules are left out)."""
    code = (
        "import sys\n"
        "sys.path.insert(0, r'" + str(REPO_ROOT) + "')\n"
        "before = set(sys.modules)\n"
        "import " + module + "\n"
        "names = sorted(m for m in sys.modules if m.startswith('openavc'))\n"
        "names += sorted('third-party:' + m for m in set(sys.modules) - before\n"
        "                if '.' not in m and m != 'openavc' and m not in sys.stdlib_module_names)\n"
        "print('\\n'.join(names))\n"
    )
    result = subprocess.run(
        [sys.executable, *flags, "-c", code],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return {line for line in result.stdout.splitlines() if line}


@pytest.mark.parametrize(
    "module, reads_with",
    [
        ("openavc.simulator.reply_templates", set()),
        # The send-template inversion reads a template's escapes with the
        # transport's own reader, itself a leaf.
        (
            "openavc.simulator.send_templates",
            {"openavc.transport", "openavc.transport.binary_helpers"},
        ),
        ("openavc.simulator.command_names", set()),
    ],
)
def test_the_simulators_template_and_name_readers_stay_leaves(module, reads_with):
    # The reply-text walker, the send-template inversion and the command-name
    # fallback import nothing beyond the standard library and what is named
    # above, so anything that needs them can take them without the
    # simulator's own stack. -I -S leaves only the standard library
    # importable, so a third-party import fails the import itself.
    loaded = _openavc_modules_loaded(module, "-I", "-S")
    assert loaded == {"openavc", "openavc.simulator", module} | reads_with


def test_the_json_value_spec_stays_a_leaf():
    # compiled_protocol and child_routes both read a json rule's value spec
    # through it, so it imports nothing beyond the standard library, which -I
    # -S leaves the only thing importable.
    module = "openavc.drivers.json_value_spec"
    assert _openavc_modules_loaded(module, "-I", "-S") == {"openavc", "openavc.drivers", module}


def test_the_command_form_rule_stays_a_leaf():
    # The runtime, the checker and the simulator ask which form a send takes
    # through command_form, so it reads the contract's table and nothing else.
    module = "openavc.drivers.command_form"
    assert _openavc_modules_loaded(module, "-I", "-S") == {
        "openavc", "openavc.drivers", "openavc.drivers.spec", module,
    }


def test_the_sign_in_reading_and_the_devices_half_stay_leaves():
    # The driver, the simulated device and the checker read an auth: block
    # through auth_block, so it takes the contract's tables and the number rule
    # and nothing else; the device's half adds only the transport rule and the
    # escape encoder.
    assert _openavc_modules_loaded("openavc.drivers.auth_block", "-I", "-S") == {
        "openavc", "openavc.drivers", "openavc.drivers.spec", "openavc.drivers.auth_block",
        "openavc.drivers.usable_number",
    }
    assert _openavc_modules_loaded("openavc.simulator.telnet_sign_in", "-I", "-S") == {
        "openavc", "openavc.drivers", "openavc.drivers.spec", "openavc.drivers.auth_block",
        "openavc.drivers.usable_number",
        "openavc.drivers.transport_choice", "openavc.simulator", "openavc.simulator.telnet_sign_in",
        "openavc.transport", "openavc.transport.binary_helpers",
    }


def test_the_reread_queries_stay_within_the_protocol_closure():
    # The validator imports the then_query / read_back query lists; they read
    # the lines a driver sends through the driver model (pure, the checker's
    # closure) and a query line's placeholders through send_templates, and
    # nothing more: no other openavc module, and nothing outside the standard
    # library (yaml included).
    loaded = _openavc_modules_loaded("openavc.simulator.reread_queries")
    allowed = ALLOWED | {
        "openavc.drivers.command_form",
        "openavc.drivers.driver_model",
        "openavc.drivers.query_entry",
        "openavc.drivers.framing_checks",
        "openavc.drivers.auth_block",
        "openavc.drivers.yaml_text",
        "openavc.drivers.enum_options",
        "openavc.drivers.declared_names",
        "openavc.drivers.tagged_errors",
        "openavc.drivers.transport_choice",
        "openavc.simulator",
        "openavc.simulator.send_templates",
        "openavc.simulator.reread_queries",
        "openavc.transport",
        "openavc.transport.binary_helpers",
    }
    assert loaded <= allowed, sorted(loaded - allowed)
