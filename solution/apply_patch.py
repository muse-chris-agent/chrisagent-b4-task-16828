#!/usr/bin/env python3
"""Apply a unified diff with the Python standard library only.

The clean python slim image ships neither the patch binary nor git, so
the solution and audit scripts apply patches through this module. It
handles multi file git style diffs, several hunks per file, creation and
deletion through /dev/null, and the no newline marker. Every context and
removed line must match exactly, and all files are validated in memory
before anything is written, so a failed apply leaves the tree untouched.

Usage:
    python3 solution/apply_patch.py [--root DIR] [--reverse]
                                    [--dry-run] PATCH
    python3 solution/apply_patch.py --check-applied PATCH
"""

import os
import re
import sys

HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


class PatchError(Exception):
    pass


def clean_path(raw):
    path = raw.split("\t", 1)[0].strip()
    if path == "/dev/null":
        return None
    if path.startswith(("a/", "b/")):
        path = path[2:]
    parts = path.split("/")
    if os.path.isabs(path) or ".." in parts or "" in parts:
        raise PatchError("unsafe path in patch: " + path)
    return path


def parse_patch(text):
    lines = text.splitlines(keepends=True)
    files = []
    index = 0
    while index < len(lines):
        if not lines[index].startswith("--- "):
            index += 1
            continue
        if index + 1 >= len(lines) or not lines[index + 1].startswith("+++ "):
            raise PatchError("malformed file header at line {}".format(index + 1))
        entry = {
            "old_path": clean_path(lines[index][4:]),
            "new_path": clean_path(lines[index + 1][4:]),
            "hunks": [],
        }
        index += 2
        while index < len(lines) and lines[index].startswith("@@ "):
            match = HUNK_RE.match(lines[index])
            if not match:
                raise PatchError("malformed hunk header: " + lines[index])
            old_start = int(match.group(1))
            old_count = int(match.group(2) or "1")
            new_start = int(match.group(3))
            new_count = int(match.group(4) or "1")
            index += 1
            body = []
            seen_old = 0
            seen_new = 0
            while index < len(lines) and (seen_old < old_count
                                          or seen_new < new_count):
                line = lines[index]
                if line.startswith("\\"):
                    body.append(line)
                    index += 1
                    continue
                if not line or line[0] not in " +-":
                    raise PatchError("malformed hunk line: " + repr(line))
                body.append(line)
                if line[0] in " -":
                    seen_old += 1
                if line[0] in " +":
                    seen_new += 1
                index += 1
            if index < len(lines) and lines[index].startswith("\\"):
                body.append(lines[index])
                index += 1
            entry["hunks"].append({
                "old_start": old_start, "old_count": old_count,
                "new_start": new_start, "new_count": new_count,
                "body": body,
            })
        if not entry["hunks"]:
            raise PatchError("file entry without hunks")
        files.append(entry)
    if not files:
        raise PatchError("no file entries in patch")
    return files


def apply_hunks(original_lines, hunks, reverse):
    result = []
    cursor = 0
    for hunk in hunks:
        start = (hunk["new_start"] if reverse else hunk["old_start"])
        start_index = start - 1 if start > 0 else 0
        if start_index < cursor:
            raise PatchError("overlapping hunks")
        result.extend(original_lines[cursor:start_index])
        cursor = start_index
        pending_no_newline = False
        for line in hunk["body"]:
            if line.startswith("\\"):
                pending_no_newline = True
                if result and result[-1].endswith("\n"):
                    result[-1] = result[-1][:-1]
                continue
            tag = line[0]
            content = line[1:]
            if pending_no_newline:
                pending_no_newline = False
            if tag == " ":
                if cursor >= len(original_lines) or original_lines[cursor] != content:
                    raise PatchError("context mismatch near: " + content.strip())
                result.append(content)
                cursor += 1
            elif tag == "-" and not reverse:
                if cursor >= len(original_lines) or original_lines[cursor] != content:
                    raise PatchError("removed line mismatch: " + content.strip())
                cursor += 1
            elif tag == "+" and reverse:
                if cursor >= len(original_lines) or original_lines[cursor] != content:
                    raise PatchError("added line mismatch: " + content.strip())
                cursor += 1
            elif tag in "+-":
                result.append(content)
            else:
                raise PatchError("unknown hunk tag: " + tag)
    result.extend(original_lines[cursor:])
    return result


def plan_changes(root, files, reverse):
    changes = []
    for entry in files:
        source_rel = entry["new_path"] if reverse else entry["old_path"]
        target_rel = entry["old_path"] if reverse else entry["new_path"]
        if source_rel is None:
            original = []
        else:
            source_path = os.path.join(root, source_rel)
            if not os.path.exists(source_path):
                raise PatchError("missing file: " + source_rel)
            with open(source_path, "r", encoding="utf-8", newline="") as handle:
                original = handle.readlines()
        updated = apply_hunks(original, entry["hunks"], reverse)
        changes.append((source_rel, target_rel, "".join(updated)))
    return changes


def apply_patch(root, patch_path, reverse=False, dry_run=False):
    with open(patch_path, "r", encoding="utf-8") as handle:
        files = parse_patch(handle.read())
    changes = plan_changes(root, files, reverse)
    if dry_run:
        return changes
    for source_rel, target_rel, content in changes:
        if target_rel is None:
            if source_rel is not None:
                os.remove(os.path.join(root, source_rel))
            continue
        target_path = os.path.join(root, target_rel)
        os.makedirs(os.path.dirname(target_path) or root, exist_ok=True)
        with open(target_path, "w", encoding="utf-8", newline="") as handle:
            handle.write(content)
        if source_rel is not None and source_rel != target_rel:
            os.remove(os.path.join(root, source_rel))
    return changes


def main(argv):
    root = "."
    reverse = False
    dry_run = False
    check_applied = False
    positional = []
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--root":
            index += 1
            root = argv[index]
        elif arg == "--reverse":
            reverse = True
        elif arg == "--dry-run":
            dry_run = True
        elif arg == "--check-applied":
            check_applied = True
        else:
            positional.append(arg)
        index += 1
    if len(positional) != 1:
        sys.stderr.write(__doc__)
        return 2
    try:
        if check_applied:
            apply_patch(root, positional[0], reverse=True, dry_run=True)
            print("already applied")
        else:
            changes = apply_patch(root, positional[0], reverse=reverse,
                                  dry_run=dry_run)
            verb = "would apply" if dry_run else "applied"
            print("{} {} file change(s)".format(verb, len(changes)))
    except (PatchError, OSError) as exc:
        sys.stderr.write("apply_patch failed: {}\n".format(exc))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
