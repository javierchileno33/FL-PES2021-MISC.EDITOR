"""Extract release notes for a given version from CHANGELOG.md."""

import sys


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) < 2:
        print("Release")
        return
    ver = sys.argv[1].strip()
    header = f"## {ver}"
    lines = open("CHANGELOG.md", encoding="utf-8").read().splitlines()
    out = []
    inside = False
    for line in lines:
        if line.strip().startswith("## "):
            if inside:
                break
            if line.strip() == header:
                inside = True
                continue
        elif inside:
            out.append(line)
    print("\n".join(out).strip() or f"EZ MISC. EDITOR {ver}")


if __name__ == "__main__":
    main()
