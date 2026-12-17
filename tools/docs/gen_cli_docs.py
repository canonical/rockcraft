#!/usr/bin/env python3
import argparse
import os
import pathlib
import sys

import craft_cli
from craft_cli.dispatcher import Dispatcher, _CustomArgumentParser

this_dir = pathlib.Path(os.path.split(__file__)[0])
sys.path.insert(0, str((this_dir / ".." / "..").absolute()))

from rockcraft import cli


def command_page_header(cmd, options_str, required_str):
    underline = "~" * len(cmd.name)
    overview = fix_spelling(cmd.overview)
    return f"""
.. _ref_commands_{cmd.name}:

{cmd.name}
{underline}
{overview}

.. rubric:: Usage

``rockcraft {cmd.name}{options_str}{required_str}``

"""


# Temporary fix for spelling checks.
def fix_spelling(t):
    for old, new in [("artifact", "artefact"), ("Initialize", "Initialise")]:
        t = t.replace(old, new)
    return t


def make_sentence(t):
    return t[:1].upper() + t[1:].rstrip(".") + "."


def not_none(*args):
    return [x for x in args if x != None]


def make_section(title, items):
    s = ""
    if items:
        s = f".. rubric:: {title}\n\n"

    for dest, (names, help_str) in sorted(items):
        names = " or ".join([f"``{name}``" for name in names])
        description = make_sentence(fix_spelling(help_str))
        s += f"{names}\n   {description}\n"

    s += "\n"
    return s

def main(docs_dir):
    """Generate reference documentation for the command line interface,
    creating pages in the docs/reference/commands directory and creating the
    directory itself if necessary."""

    # Create the directory for the commands reference.
    commands_ref_dir = docs_dir / "reference" / "commands"
    if not commands_ref_dir.exists():
        commands_ref_dir.mkdir()

    craft_cli.emit.init(
        mode=craft_cli.EmitterMode.BRIEF,
        appname="rockcraft-docs",
        greeting=f"Starting doc generation for Rockcraft.",
    )

    # Create a dispatcher like Rockcraft does to get access to the same options.
    app = cli._create_app()
    command_groups = app.command_groups

    dispatcher = Dispatcher(
        app.app.name,
        command_groups,
        summary=str(app.app.summary),
        extra_global_args=app._global_arguments,
    )

    help_builder = dispatcher._help_builder

    global_options = {}
    for arg in dispatcher.global_arguments:
        opts = not_none(arg.short_option, arg.long_option)
        global_options[arg.name] = (opts, arg.help_message)

    for group in command_groups:
        group_name = group.name.lower() + "-commands" + os.extsep + "rst"
        group_path = commands_ref_dir / group_name
        g = group_path.open("w")

        for cmd_class in sorted(group.commands, key=lambda c: c.name):
            # Hidden commands, such as aliases, aren't shown in the CLI help.
            if cmd_class.hidden:
                continue
            cmd = cmd_class({"app": app.app, "services": app.services})
            p = _CustomArgumentParser(help_builder)
            cmd.fill_parser(p)

            options = {}
            required = []
            usage_args = []
            options_str = " "

            # Keep the parser's order so positional arguments appear in the usage
            # line in the order the command expects them, as in `rockcraft help`.
            for action in p._actions:
                # Options hidden from the CLI help are hidden here too.
                if action.help == argparse.SUPPRESS:
                    continue
                # argparse leaves metavar as None unless the command sets it.
                names = action.option_strings or [action.metavar or action.dest]
                if not action.option_strings:
                    usage_args.append(f"<{names[0]}>")
                if action.required:
                    required.append((action.dest, (names, action.help)))
                elif action.option_strings and action.dest not in global_options:
                    options[action.dest] = (action.option_strings, action.help)

            if options or global_options:
                options_str += "[options]"
            required_str = "".join(f" {arg}" for arg in usage_args)

            g.write(command_page_header(cmd, options_str, required_str))
            g.write(make_section("Required", required))
            g.write(make_section("Options", options.items()))
            g.write(make_section("Global options", global_options.items()))


if __name__ == "__main__":
    if len(sys.argv) == 2:
        main(pathlib.Path(sys.argv[1]))
