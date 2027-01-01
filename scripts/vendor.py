"""Refresh the small set of browser assets from a built local Vitrine checkout."""
from pathlib import Path
import re
import shutil
import sys

source = Path(sys.argv[1]).resolve()
dest = Path(__file__).resolve().parents[1] / "app" / "static" / "vendor"
dist = source / "dist"
modules = source / "node_modules"
dest.mkdir(parents=True, exist_ok=True)
seen = set()


def copy_module(path):
    if path in seen:
        return
    seen.add(path)
    target = dest / "vitrine" / path.relative_to(dist)
    target.parent.mkdir(parents=True, exist_ok=True)
    js = path.read_text()
    target.write_text(re.sub(r"//# sourceMappingURL=.*", "", js))
    for name in re.findall(r"""["'](\./(?:chunks/)?chunk-[A-Z0-9]+\.js)["']""", js):
        copy_module(path.parent / name)


for component in ("markdown", "tags", "diff"):
    copy_module(dist / "esm" / f"vt-{component}.js")
shutil.copytree(dist / "languages", dest / "vitrine/languages", dirs_exist_ok=True)
for notice in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
    shutil.copyfile(source / notice, dest / "vitrine" / notice)

icons = """
search plus panel-left files star lock-keyhole users folder folder-open chevron-right
chevron-down chevrons-up-down tag x check book-open file-text settings log-out user-plus
ellipsis pencil link download trash-2 arrow-up list-tree menu lock-keyhole-open eye arrow-left
arrow-right image bold italic heading-2 code code-xml quote list list-ordered file-up
columns-2 align-left globe mail copy clock user-round circle-help folder-plus house
notebook-pen library hash sliders-horizontal circle-alert key-round chevron-left shield-check
history rotate-ccw git-compare-arrows file-plus-2 text-search list-filter calendar-days file-pen-line list-checks panel-right
camera
""".split()
lucide = modules / "lucide-static"
with (dest / "icons.svg").open("w") as out:
    print('<svg xmlns="http://www.w3.org/2000/svg">', file=out)
    for name in icons:
        svg = (lucide / "icons" / f"{name}.svg").read_text()
        body = re.search(r"<svg[^>]*>(.*)</svg>", svg, re.S)[1]
        print(f'<symbol viewBox="0 0 24 24" id="{name}">{body}</symbol>', file=out)
    print("</svg>", file=out)
shutil.copyfile(lucide / "LICENSE", dest / "LICENSE-lucide")
for font, weights in (("ibm-plex-sans", (400, 500, 600, 700)), ("jetbrains-mono", (400,))):
    root = modules / "@fontsource" / font
    shutil.copyfile(root / "LICENSE", dest / f"LICENSE-{font}")
    for weight in weights:
        name = f"{font}-latin-{weight}-normal.woff2"
        shutil.copyfile(root / "files" / name, dest / name)
