import sys


def run():
    if sys.argv[1:2] == ["--scanner"]:       # metadata child of the packaged Windows app
        from arclibra.scanner import main
    else:
        from arclibra.app import main
    return main()


if __name__ == "__main__":
    sys.exit(run())
