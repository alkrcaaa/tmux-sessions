"""Workspace profiles, layout snapshots and project discovery. Never replay commands."""

import json
import os
import re
import shutil
from pathlib import Path

from team import CONFIG, HOME, STATE, tm, write


def named(folder, name):
    if not name.strip() or name in (".", "..") or "/" in name or not name.isprintable():
        raise ValueError("Enter a simple name without slashes")
    return folder / (name + ".json")


def portable_path(value):
    path = Path(value)
    if path.is_relative_to(HOME):
        return str(Path("~") / path.relative_to(HOME))
    return str(path)


def project_roots():
    configured = os.getenv("TMUX_PROJECTS", "")
    if configured:
        roots = configured.split(os.pathsep)
    elif (CONFIG / "projects").is_file():
        roots = (CONFIG / "projects").read_text().splitlines()
    else:
        parent = Path(__file__).resolve().parent.parent
        roots = [str(parent if parent.is_relative_to(HOME) else HOME)]
    for raw in roots:
        text = raw.strip()
        if not text or text.startswith("#"):
            continue
        root = Path(text).expanduser()
        yield root if root.is_absolute() else HOME / root


def project_dirs():
    seen = set()
    for root in project_roots():
        try:
            children = sorted(root.iterdir(), key=lambda p: p.name.casefold())
        except OSError:
            continue
        for child in children:
            if child.name.startswith(".") or not child.is_dir() or child.resolve() in seen:
                continue
            seen.add(child.resolve())
            yield child


def project_session(path):
    path = Path(path).expanduser().resolve()
    if not path.is_dir():
        raise ValueError("Directory unavailable")
    name = re.sub(r"[^-\w ]", "_", path.name).strip() or "project"
    name = name.lstrip("-") or "project"
    current = tm("list-sessions", "-F", "#{session_name}\t#{session_path}", check=False)
    existing = dict(line.split("\t", 1) for line in current.splitlines() if "\t" in line)
    base = name
    i = 1
    while name in existing and existing[name] != str(path):
        i += 1
        name = f"{base}-{i}"
    if name not in existing:
        tm("new-session", "-d", "-s", name, "-c", str(path))
    return name


def locations():
    for folder in (CONFIG / "profiles", STATE / "layouts"):
        for path in sorted(folder.glob("*")):
            if path.suffix in (".json", ".yaml", ".yml"):
                yield path


def load_profile(value):
    path = Path(value).expanduser()
    if not path.is_file():
        path = next((p for p in locations() if p.stem == str(value)), None)
    if not path:
        raise ValueError("Profile not found")
    if path.suffix == ".json":
        profile = json.loads(path.read_text())
    else:
        try:
            import yaml
        except ImportError:
            raise ValueError("Install PyYAML for YAML profiles or use JSON")
        try:
            profile = yaml.safe_load(path.read_text())
        except yaml.YAMLError as e:
            raise ValueError(str(e))
    if (
        not isinstance(profile, dict)
        or not isinstance(profile.get("sessions"), list)
        or not profile["sessions"]
    ):
        raise ValueError("A profile needs a sessions list")
    seen = set()
    for s in profile["sessions"]:
        name = s.get("name", "") if isinstance(s, dict) else ""
        if (
            not isinstance(name, str)
            or not name.strip()
            or not name.isprintable()
            or name.startswith("-")
            or re.search(r"[:.]", name)
            or name in seen
        ):
            raise ValueError("Invalid or duplicate session name")
        seen.add(name)
        windows = s.setdefault("windows", [{"panes": [s.get("cwd", "~")]}])
        if not isinstance(windows, list) or not windows:
            raise ValueError("Expected one or more windows")
        for w in windows:
            if not isinstance(w, dict) or not isinstance(w.get("panes"), list) or not w["panes"]:
                raise ValueError("Expected one or more pane directories")
            if any(not isinstance(w.get(field, ""), str) for field in ("name", "layout")):
                raise ValueError("Window names and layouts must be strings")
            focus = w.get("focus", 0)
            if not isinstance(focus, int) or not 0 <= focus < len(w["panes"]):
                raise ValueError("Invalid focused pane")
            dirs = []
            for raw in w["panes"]:
                if not isinstance(raw, str) or not raw.strip():
                    raise ValueError("Invalid pane directory")
                cwd = Path(raw).expanduser()
                if not cwd.is_absolute():
                    cwd = path.parent / cwd
                if not cwd.is_dir():
                    raise ValueError("Missing directory: " + str(cwd))
                dirs.append(str(cwd.resolve()))
            w["panes"] = dirs
    return profile


def snapshot(name):
    sessions = {}
    windows = {}
    fmt = "\t".join(
        "#{" + key + "}"
        for key in (
            "session_name",
            "window_id",
            "window_name",
            "window_layout",
            "window_active",
            "pane_active",
            "pane_current_path",
            "window_width",
            "window_height",
        )
    )
    for line in tm("list-panes", "-a", "-F", fmt).splitlines():
        session, wid, title, layout, active, focus, path, width, height = line.split("\t")
        s = sessions.setdefault(session, {"name": session, "windows": []})
        key = (session, wid)
        if key not in windows:
            windows[key] = {
                "name": title,
                "layout": layout,
                "active": active == "1",
                "width": int(width),
                "height": int(height),
                "panes": [],
            }
            s["windows"].append(windows[key])
        if focus == "1":
            windows[key]["focus"] = len(windows[key]["panes"])
        windows[key]["panes"].append(portable_path(path))
    path = named(STATE / "layouts", name)
    write(path, {"name": name, "sessions": list(sessions.values())})
    return path


def open_profile(value):
    profile = load_profile(value)
    existing = tm("list-sessions", "-F", "#{session_name}", check=False).splitlines()
    for s in profile["sessions"]:
        name = s["name"]
        if name in existing:
            continue
        active = ""
        for idx, w in enumerate(s["windows"]):
            dirs = w["panes"]
            command = (
                ["new-window", "-t", "=" + name + ":"]
                if idx
                else [
                    "new-session",
                    "-s",
                    name,
                    "-x",
                    str(w.get("width", 120)),
                    "-y",
                    str(w.get("height", 36)),
                ]
            )
            if w.get("name"):
                command += ["-n", w["name"]]
            pane = tm(*command, "-d", "-P", "-F", "#{pane_id}", "-c", dirs[0])
            ids = [pane]
            for cwd in dirs[1:]:
                ids.append(tm("split-window", "-h", "-d", "-P", "-F", "#{pane_id}", "-c", cwd, "-t", pane))
                tm("select-layout", "-t", pane, "tiled")
            if w.get("layout") and len(ids) > 1:
                tm("select-layout", "-t", pane, "--", w["layout"])
            tm("select-pane", "-t", ids[w.get("focus", 0)])
            if w.get("active"):
                active = pane
        if active:
            tm("select-window", "-t", active)
    return profile["sessions"][0]["name"]


def doctor():
    import sys

    from team import run

    lines = [
        "Python " + sys.version.split()[0],
        "Profiles  " + str(CONFIG / "profiles"),
        "Projects  " + os.pathsep.join(map(str, project_roots())),
        "History   " + str(STATE),
    ]
    for command in ("tmux", "git", "bash", "notify-send", "osascript", "wl-copy", "xclip", "pbcopy"):
        exe = shutil.which(command)
        lines.append(f"{command:13} {exe or 'missing'}")
    if shutil.which("tmux"):
        lines.append(run("tmux", "-V"))
        for key in ("mouse", "status", "@session_bar"):
            lines.append(f"{key:13} " + (tm("show", "-gv", key, check=False) or "not set"))
    try:
        import yaml

        lines.append("YAML          " + yaml.__version__)
    except ImportError:
        lines.append("YAML          optional, JSON works without it")
    return lines
