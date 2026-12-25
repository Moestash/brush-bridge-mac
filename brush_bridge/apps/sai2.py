"""PaintTool SAI Ver.2: detection, brush listing and installation.

Installing copies shapes/textures into the settings folder (safe while SAI2 runs, picked up on the
next start) and registers custom tools in ``custool\\nrm`` (only while SAI2 is closed, because SAI2
rewrites custool when it exits).
"""
from __future__ import annotations

import datetime
import os
import re
import struct
from pathlib import Path
from typing import Optional

from ..core.model import Brush, BrushRef
from ..core.plugin import AppAdapter, AppInstall, InstallResult, register_app
from ..core.system import IS_WINDOWS, file_version, find_programs
from ..formats import sai2 as fmt

EXE = "sai2.exe"
DEFAULT_GROUP = "Import brushes"

_WHERE = {
    "scatter": "Select Scatter and choose a Scatter Shape or use Brush Shape",
    "brshape": "Choose a Brush Shape for the Brush or Watercolor tool",
    "blotmap": "Choose a bleed shape under Brush Shape",
    "bristle": "Choose a bristle shape under Brush Shape",
    "brushtex": "Choose a Brush Texture",
    "papertex": "Choose a Paper Texture in Layer Properties",
}


def history_build(install_dir: Path) -> Optional[str]:
    """Newest build date listed in history.txt (``YYYY-MM-DD版`` headers, newest first)."""
    f = Path(install_dir) / "history.txt"
    try:
        text = fmt.decode_text(f.read_bytes()[:400_000])
    except OSError:
        return None
    dates = re.findall(r"^\s*(20\d\d-\d\d-\d\d)[a-z]?\s*版", text, re.M)
    if not dates:
        dates = re.findall(r"^\s*(20\d\d-\d\d-\d\d)", text, re.M)
    return max(dates) if dates else None


def pe_build(exe: Path) -> Optional[str]:
    """Link date from the PE header (matches the history.txt build date for official builds)."""
    try:
        with open(exe, "rb") as fh:
            head = fh.read(4096)
        pe = struct.unpack_from("<I", head, 0x3C)[0]
        if head[pe:pe + 4] != b"PE\0\0":
            return None
        ts = struct.unpack_from("<I", head, pe + 8)[0]
        d = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc)
        return d.strftime("%Y-%m-%d") if 2010 <= d.year <= 2100 else None
    except (OSError, struct.error, ValueError, OverflowError):
        return None


def _candidate_dirs() -> list[Path]:
    dirs: list[Path] = [p.location for p in find_programs(r"SAI") if p.location]
    roots = [os.environ.get(k, "") for k in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)")]
    roots += [f"{letter}:\\" for letter in "CDEF"]
    for root in roots:
        if not root or not os.path.isdir(root):
            continue
        try:
            for child in Path(root).iterdir():
                if re.search(r"sai", child.name, re.I) and child.is_dir():
                    dirs.append(child)
        except OSError:
            continue
    out, seen = [], set()
    for d in dirs:
        key = str(d).lower().rstrip("\\")
        if key in seen:
            continue
        seen.add(key)
        if (Path(d) / EXE).is_file():
            out.append(Path(d))
    return out


def data_dir_for(install_dir: Path, build: Optional[str]) -> tuple[Path, bool]:
    """(settings folder, legacy layout?) for an install."""
    d = Path(install_dir)
    if fmt.is_settings_root(d / "settings", 2):  # portable packs that keep settings next to the exe
        return d / "settings", False
    legacy = build < fmt.SETTINGS_LAYOUT_BUILD if build else not (d / "init").is_dir()
    if legacy:
        return d, True
    return fmt.default_settings_dir(), False


@register_app
class Sai2Adapter(AppAdapter):
    id = "sai2"
    name = "PaintTool SAI Ver.2"
    native_format = "sai2"
    import_formats = ("sai2",)

    def detect(self) -> list[AppInstall]:
        if not IS_WINDOWS:
            return []
        regs = {str(p.location).lower().rstrip("\\"): p for p in find_programs(r"SAI") if p.location}
        res = []
        for d in _candidate_dirs():
            exe = d / EXE
            hist = history_build(d)
            build = hist or pe_build(exe)
            reg = regs.get(str(d).lower().rstrip("\\"))
            display = reg.version if reg else ""
            saier = "saier" in d.name.lower() or (d / "汉化说明.txt").exists()
            data_dir, legacy = data_dir_for(d, build)
            name = self.name + (" (Saier Chinese edition)" if saier else "")
            res.append(AppInstall(
                app_id=self.id, name=name, version=build or display or file_version(exe), exe=exe,
                data_dir=data_dir, running=self.is_running(AppInstall(self.id, name, "", exe)),
                extra={"build": build or "", "build_source": "history.txt" if hist else "exe",
                       "display_version": display, "legacy_layout": legacy, "localized": "saier" if saier else "",
                       "init_dir": str(d / "init") if (d / "init").is_dir() else "",
                       "settings_exists": fmt.is_settings_root(data_dir)}))
        return res

    def list_brushes(self, inst: AppInstall) -> list[BrushRef]:
        if not inst.data_dir or not Path(inst.data_dir).is_dir():
            return []
        return fmt.list_settings(Path(inst.data_dir))

    def install(self, inst: AppInstall, brushes: list[Brush], **options) -> InstallResult:
        if not brushes:
            return InstallResult(False, "No brushes to install.")
        root = Path(inst.data_dir) if inst.data_dir else None
        legacy = bool(inst.extra.get("legacy_layout"))
        if root is None or not root.is_dir() or (not legacy and not fmt.is_settings_root(root)):
            return InstallResult(False, "SAI2 settings folder missing (Documents/SYSTEMAX Software Development/SAIv2/settings). "
                                        "Start and close SAI2 once to create the folder, then try again.")
        running = self.is_running(inst)
        cat_dir = root / "custool" / "nrm"
        can_tools = options.get("create_tools", True) and not legacy and cat_dir.is_dir()
        make_tools = can_tools and not running
        group = options.get("group_name") or DEFAULT_GROUP
        try:
            res = fmt.export_brushes(brushes, root, tools_dir=cat_dir if make_tools else None,
                                     first_id=fmt.next_tool_id(cat_dir) if make_tools else 1,
                                     prefer_native=options.get("prefer_native", True), legacy=legacy)
        except OSError as e:
            return InstallResult(False, f"Could not write SAI2 settings: {e}")
        files = list(res.files)
        backups: list[Path] = []
        tool_error = ""
        if res.tools:
            try:
                changed, backups = fmt.register_tools(cat_dir, [t[0] for t in res.tools], group)
                files += [p for p in changed if p not in files]
            except Exception as e:  # never leave unregistered tool files behind
                tool_error = str(e)
                for _id, p, _n in res.tools:
                    try:
                        p.unlink()
                    except OSError:
                        pass
                    if p in files:
                        files.remove(p)
                res.tools = []
        wants_tools = any(not (b.source.format == "sai2" and b.source.native.get("sai2_asset_only")) for b in brushes)
        blocked = can_tools and running and wants_tools

        lines: list[str] = []
        if res.tools:
            names = ", ".join(n for _i, _p, n in res.tools[:8]) + (" and others" if len(res.tools) > 8 else "")
            lines.append(f"Added {len(res.tools)} tools to SAI2’s {group} group: {names}. "
                         f"Select the {group} tab above the tool panel.")
        if res.existing:
            names = ", ".join(n for _i, n in res.existing[:8]) + (" and others" if len(res.existing) > 8 else "")
            lines.append(f"Skipped previously installed tools: {names}.")
        by_kind: dict[str, list[str]] = {}
        for kind, name in res.assets:
            if name not in by_kind.setdefault(kind, []):
                by_kind[kind].append(name)
        for kind, names in by_kind.items():
            shown = ", ".join(names[:8]) + (" and others" if len(names) > 8 else "")
            lines.append(f"{fmt.ASSET_LABELS[kind]}: {shown} — {_WHERE[kind]}.")
        if blocked:
            lines.append("Shapes and textures copied. Close SAI2 before installing custom tools "
                         "because it overwrites settings on exit. Then install again.")
        if legacy:
            lines.append("This SAI2 build predates 2020-01-07 and supports only shapes and textures. "
                         "Select them manually in tool settings.")
        if tool_error:
            lines.append(f"Could not create tools. Changes rolled back. {tool_error}")
        if backups:
            lines.append(f"Tool group backup: {backups[0].parent}")
        build = inst.extra.get("build", "")
        feats = set()
        if "scatter" in by_kind:
            feats.add("scatter_shape")
        if "brshape" in by_kind:
            feats.add("scatter_tool")
        if res.tools:
            feats.add("custool")
        need = fmt.required_build(feats)
        if build and need and build < need:
            lines.append(f"Upgrade SAI2 from {build} to {need} or later to use these shapes.")
        for s in res.skipped:
            lines.append(f"Skipped: {s}")
        if not files and not res.assets and not res.existing:
            msg = "\n".join(lines) or "Nothing installed."
            if blocked:
                msg = "Close SAI2 before installation. It overwrites custom tool settings on exit."
            return InstallResult(False, msg, needs_app_closed=blocked)
        lines.append("Restart SAI2 to see the new brushes." if running else "Start SAI2 to use the brushes.")
        return InstallResult(True, "\n".join(lines), files=files, needs_app_closed=blocked,
                             backup=backups[0] if backups else None)

    def install_files(self, inst: AppInstall, files: list[Path]) -> InstallResult:
        """Install a package written by the SAI2 codec, or loose .saitdat / shape BMP(+INI) files."""
        brushes: list[Brush] = []
        loose: list[Path] = []
        for f in map(Path, files):
            if f.is_dir():
                brushes += fmt.read_settings(f, categories=("nrm",))
            elif f.suffix.lower() == ".saitdat":
                b = fmt.brush_from_tool(f)
                if b:
                    brushes.append(b)
            elif f.suffix.lower() == ".bmp":
                loose.append(f)
        used = {(a.kind, a.name) for b in brushes for a in b.source.native.get("sai2_assets", {}).values()}
        for f in loose:
            kind = fmt.asset_kind_of(f)
            if kind and (kind, f.stem) not in used:
                brushes.append(fmt.brush_from_asset(f, kind))
        if not brushes:
            return InstallResult(False, "No brushes in these files can be installed in SAI2.")
        return self.install(inst, brushes)
